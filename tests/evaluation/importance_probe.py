"""Offline headline triage. No page downloads, provider calls, DB or delivery."""

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from news_agent.bot.public_evidence import display_evidence
from news_agent.evaluation.discovery.importance import reported_result
from news_agent.ingestion.cleaning import clean_article_text
from news_agent.ingestion.dedupe import normalize_title
from news_agent.v2.models import MarketObservation
from news_agent.v2.pool import _ACTION, _NOISE, _OPINION, _origin, _screen, attributed_leads
from news_agent.v2.registry import DEFAULT_REGISTRY, Registry
from news_agent.v2.theme_candidates import story_matches

EASTERN = ZoneInfo("America/New_York")
QUOTAS = {"high": 12, "review": 12, "extra": 14, "keep": 32}
# Each arm declares which bands go directly to the reading list or to a blind reviewer.
POLICIES = {
    "high": ({"high"}, set()),
    "screen": ({"high", "review"}, set()),
    "screen_tiered": ({"high"}, {"review"}),
    "expanded": ({"high", "review", "extra"}, set()),
    "tiered": ({"high"}, {"review", "extra"}),
    "review_all": (set(), {"high", "review", "extra"}),
}
EXTRA = re.compile(
    r"\b(?:bankrupt\w*|chapter 11|defaulted|insolvency|delist\w*|ransomware|"
    r"resigns?|steps down|appoints?|ousted|clinical trial|fda|fraud|doj|ftc|"
    r"probes?|investigat\w+|sues?|sued|bans?|waivers?|tariffs?|licen[sc]es?|"
    r"fined|settles?|strikes? deal|spin[- ]?off|job cuts?|laying off|"
    r"cancels?|suspends?|recall\w*|halts?|guidance|margin warning|"
    r"capex|write[- ]?down|downgrad\w* debt|profit warnings?|raises? prices?)\b",
    re.I,
)


MEDIA = re.compile(r"\bcancels?\b.{0,60}\b(?:shows?|seasons?|episodes?|series)\b", re.I)


def route(row: dict, *, expanded: bool = False, direct_results: bool = False) -> str:
    """A frozen proposal for comparing policies. A route never grants source rights."""
    title = row["title"]
    baseline = next(_screen([row]), None)
    if baseline and not baseline["supplemental"]:
        if direct_results and reported_result(title):
            return "high"
        specific = _ACTION.search(title) or (baseline["quantified"] and _origin(row)[0])
        if specific and not baseline["tentative"] and not _OPINION.search(title):
            return "high"
        return "review"
    if baseline and expanded:
        return "extra"
    if EXTRA.search(title) and not _NOISE.search(title) and "?" not in title:
        return "extra"
    return "keep"


def daily_titles(raw: list[dict], registry: Registry) -> tuple[list[dict], dict]:
    latest = {}
    for row in raw:
        key = row["key"]
        if key not in latest or row["revision"] > latest[key]["revision"]:
            latest[key] = row
    safe = []
    for row in latest.values():
        display = display_evidence(
            clean_article_text(row["title"]), "https://" + row["host"] + "/" + row["key"]
        )
        if display:
            title, url = display
            safe.append(dict(row, title=title, url=url))
    attributed = attributed_leads(safe, registry.members)
    unique = {}
    for row in sorted(attributed, key=lambda r: (r["observed_at"], int(r["id"]))):
        unique.setdefault((normalize_title(row["title"]), tuple(sorted(row["tickers"]))), row)
    return list(unique.values()), dict(
        raw=len(raw),
        latest=len(latest),
        safe=len(safe),
        attributed=len(attributed),
        unique=len(unique),
    )


def day_leads(raw: list[dict], registry: Registry) -> tuple[list[dict], dict]:
    titles, funnel = daily_titles(raw, registry)
    # The archive has no full URLs, PostgreSQL lexemes or embeddings. Replay the local channel.
    observations = [
        (
            MarketObservation(
                id=int(r["id"]),
                observed_at=r["observed_at"],
                revision=r["revision"],
                title=r["title"],
                url=r["url"],
                metadata_json={"tickers": r["tickers"]},
            ),
            [],
        )
        for r in titles
    ]
    groups, _ = story_matches(observations, {}, registry)
    leads = [r for r in titles if int(r["id"]) not in groups]
    return leads, dict(funnel, leads=len(leads))


def freeze(path: Path, start: date, end: date, folder: Path) -> None:
    registry = Registry.model_validate_json(DEFAULT_REGISTRY.read_bytes())
    days = defaultdict(list)
    seen = set()
    with path.open() as stream:
        meta = json.loads(next(stream))
        if meta["scope_id"] != registry.manifest()["scope_id"]:
            raise ValueError("Registry mismatch")
        cutoff = datetime.fromisoformat(meta["cutoff"])
        if cutoff.utcoffset() is None or set(meta["tickers"]) != {
            m.ticker for m in registry.members
        }:
            raise ValueError("Invalid archive cutoff or tickers")
        cutoff = cutoff.astimezone(EASTERN)
        if not start < end <= cutoff.date():
            raise ValueError("Use completed days only")
        for line in stream:
            row = json.loads(line)
            at = datetime.fromisoformat(row["observed_at"])
            if (
                row["id"] in seen
                or not row["tickers"]
                or at.utcoffset() is None
                or at > cutoff
                or not set(row["tickers"]) <= set(meta["tickers"])
            ):
                raise ValueError("Invalid observation")
            seen.add(row["id"])
            day = at.astimezone(EASTERN).date()
            if start <= day < end:
                days[day].append(dict(row, observed_at=at))
    if len(days) != (end - start).days:
        raise ValueError("Missing dates")
    sample, supplement = [], []
    updated = {}
    for day, raw in sorted(days.items()):
        # Freeze the original strata before new grouping. The v1 vector pass found zero copies.
        leads, funnel = daily_titles(raw, registry)
        surviving, _ = day_leads(raw, registry)
        remaining = {row["id"] for row in surviving}
        strata = defaultdict(list)
        for row in leads:
            digest = hashlib.sha256(("importance-v1/" + row["id"]).encode()).hexdigest()
            strata[route(row)].append((digest, row))
            band = route(row, expanded=True) if row["id"] in remaining else "copy"
            if band == "extra" and MEDIA.search(row["title"]):
                band = "media"
            updated[row["id"]] = band
        print(day, funnel, {k: len(v) for k, v in strata.items()})
        print(day, "after", dict(Counter(updated[r["id"]] for r in leads)))
        for band, cases in strata.items():
            # Complete the candidate census after a syndication burst filled one sample.
            media = [r for _, r in cases if band == "extra" and MEDIA.search(r["title"])]
            if media:
                print(
                    day,
                    "media",
                    len(media),
                    "largest shared title before pipe",
                    max(Counter(r["title"].partition(" | ")[0] for r in media).values()),
                )
            for i, (digest, row) in enumerate(sorted(cases)):
                held = band == "extra" and MEDIA.search(row["title"])
                group = "media" if held else band
                count = len(media) if held else len(cases) - len(media)
                if i < QUOTAS[band]:
                    sample.append((digest, day, group, count, row))
                elif group not in ("keep", "media"):
                    supplement.append((digest, day, group, count, row))
    sample = sorted(sample) + sorted(supplement)
    with (folder / "routes.csv").open("x") as routes:
        print("id,after,reported_result", file=routes)
        for i, (*_, row) in enumerate(sample, 1):
            band = updated[row["id"]]
            direct = band == "review" and route(row, expanded=True, direct_results=True) == "high"
            print(i, band, int(direct), sep=",", file=routes)
    with (folder / "blind.tsv").open("x") as blind, (folder / "design.csv").open("x") as design:
        writer = csv.writer(design, lineterminator="\n")
        writer.writerow(["id", "day", "band", "population"])
        for i, (_, day, band, population, row) in enumerate(sample, 1):
            writer.writerow([i, day, band, population])
            print(i, ",".join(row["tickers"]), row["title"], sep="\t", file=blind)
    print(len(sample), "blind cases", hashlib.sha256(path.read_bytes()).hexdigest())


def score(rows: list[dict]) -> dict:
    """Keep the fully judged candidate census separate from sampled omissions."""
    if not rows or [r["id"] for r in rows] != [str(i + 1) for i in range(len(rows))]:
        raise ValueError("Expected one row per ordered blind ID")
    groups = defaultdict(list)
    for row in rows:
        if (
            row["band"] not in {*QUOTAS, "media"}
            or any(row[k] not in set("MICNU") for k in ("a", "b"))
            or row["proxy"] not in {"Y", "N"}
        ):
            raise ValueError("Invalid band or judgment")
        groups[date.fromisoformat(row["day"]), row["band"]].append(row)
    population = Counter()
    by_day = {}
    skipped_hits = 0
    for (day, band), group in sorted(groups.items()):
        n = int(group[0]["population"])
        if n < len(group) or any(int(row["population"]) != n for row in group):
            raise ValueError("Invalid population")
        if band not in ("media", "keep") and n != len(group):
            raise ValueError("An incomplete candidate census would bias the comparison")
        population[band] += n
        if band == "keep":
            hits = sum(row["a"] == row["b"] == "M" for row in group)
            skipped_hits += n * hits / len(group)
            by_day[day.isoformat()] = (n, len(group), hits)

    methods = {}
    for name, (direct, review) in POLICIES.items():
        selected = [
            r for r in rows if r["band"] in direct or (r["band"] in review and r["proxy"] == "Y")
        ]
        methods[name] = dict(
            review=sum(r["band"] in review for r in rows),
            selected=len(selected),
            both=sum(r["a"] == r["b"] == "M" for r in selected),
            either=sum("M" in (r["a"], r["b"]) for r in selected),
        )
    return dict(
        population=dict(population),
        bands={
            band: {
                "sample": sum(r["band"] == band for r in rows),
                "both": sum(r["band"] == band and r["a"] == r["b"] == "M" for r in rows),
            }
            for band in sorted(population)
        },
        methods=methods,
        agreement=sum((r["a"] == "M") == (r["b"] == "M") for r in rows),
        labels=len(rows),
        skipped_by_day=by_day,
        estimated_skipped_share=round(skipped_hits / population["keep"], 4)
        if population["keep"]
        else None,
    )


def alert_stress(*, expanded: bool = False) -> dict:
    """Fictional severity controls. Delivery classes are not training labels for reading."""
    counts = defaultdict(Counter)
    for path in sorted(Path(__file__).parent.glob("market_alert*cases.jsonl")):
        for line in path.read_text().splitlines():
            case = json.loads(line)
            (evidence,) = case["state"]["evidence"]
            at = datetime.fromisoformat(case["state"]["as_of"])
            row = dict(evidence, id=case["id"], tickers=case["tickers"], observed_at=at)
            counts[case["expected_delivery"]][route(row, expanded=expanded)] += 1
    return counts


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    replay = sub.add_parser("score")
    replay.add_argument("csv", type=Path)
    sample = sub.add_parser("freeze")
    sample.add_argument("archive", type=Path)
    sample.add_argument("start", type=date.fromisoformat)
    sample.add_argument("end", type=date.fromisoformat)
    sample.add_argument("folder", type=Path)
    args = cli.parse_args()
    if args.command == "freeze":
        args.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        freeze(args.archive, args.start, args.end, args.folder)
    else:
        with args.csv.open() as stream:
            print(json.dumps(score(list(csv.DictReader(stream))), indent=2))
        print(json.dumps(alert_stress(), indent=2))
