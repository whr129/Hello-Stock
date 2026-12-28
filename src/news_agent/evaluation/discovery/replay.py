"""Replay dated public disclosures locally. No provider, database or delivery access."""

import argparse
import hashlib
import json
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from math import ceil
from pathlib import Path
from statistics import median
from typing import Literal, Self

from pydantic import AwareDatetime, Field, StrictBool, ValidationError, model_validator

from news_agent.discovery import extraction
from news_agent.discovery.coverage import Contract, Policy

type Key = tuple[str, str, int]
type Identity = tuple[Key, str, str, str, datetime | None]


class Manifest(Contract):
    dataset: Literal["synthetic", "development", "holdout"]
    reviewed_at: AwareDatetime
    cutoffs: tuple[AwareDatetime, ...] = Field(min_length=1)
    policies: tuple[Policy, ...] = Field(min_length=1)
    archive_sha256: str | None = None
    observations_sha256: str | None = None

    @model_validator(mode="after")
    def freeze(self) -> Self:
        if self.cutoffs != tuple(sorted(set(self.cutoffs))) or self.cutoffs[-1] > self.reviewed_at:
            raise ValueError("Expected increasing historical cutoffs")
        if len({p.source for p in self.policies}) != len(self.policies):
            raise ValueError("Ambiguous source permissions")
        if self.dataset == "holdout" and not (self.archive_sha256 and self.observations_sha256):
            raise ValueError("Freeze both inputs before the holdout")
        return self


class Revision(Contract):
    source: str
    provider_key: str
    revision: int = Field(ge=1, strict=True)

    @property
    def key(self) -> Key:
        return self.source, self.provider_key, self.revision


class Observation(Revision):
    url: str
    published_at: AwareDatetime | None
    observed_at: AwareDatetime
    usable_at: AwareDatetime | None = None
    precision: Literal["instant", "day"] = "instant"
    product: str
    body: str = Field(max_length=200_000)
    imported: StrictBool = False
    headline: StrictBool = False
    issuer: str | None = None

    @property
    def identity(self) -> Identity:
        return self.key, self.body, self.url, self.product, self.published_at

    @property
    def available(self) -> datetime:
        return max(self.observed_at, self.usable_at or self.observed_at)


class Fact(Contract):
    action: str
    period: str
    amount: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    currency: str | None = None

    @model_validator(mode="after")
    def validate_fact(self) -> Self:
        if self.action not in extraction.ACTIONS:
            raise ValueError("Unknown action")
        if not extraction.PERIOD.fullmatch(self.period) or self.period != self.period.upper():
            raise ValueError("Invalid period")
        if (self.amount is None) != (self.currency is None):
            raise ValueError("An amount must have a currency")
        return self


class Expected(Revision):
    """One independently inventoried primary revision. An empty tuple is a reviewed negative."""

    published_at: AwareDatetime
    facts: tuple[Fact, ...] | None = None
    retained_published_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def check_revision_clock(self) -> Self:
        if self.retained_published_at and (
            self.revision == 1 or self.retained_published_at >= self.published_at
        ):
            raise ValueError("Invalid retained publication time")
        return self


def _parse[T: Contract](model: type[T], raw: bytes, name: str) -> T:
    try:
        return model.model_validate_json(raw)
    except ValidationError:
        # Validation details can contain full articles, URLs or private identifiers.
        raise ValueError(f"Invalid input at {name}") from None


def _permitted(policy: Policy, published_at: datetime, now: datetime) -> bool:
    return all(policy.allows(at, "fetch", "store", "index", "quote") for at in (published_at, now))


def _reject(row: Observation, policy: Policy | None, now: datetime) -> str | None:
    if row.headline:
        return "headline"
    if row.imported:
        return "import"
    if row.precision != "instant" or not row.published_at:
        return "imprecise_time"
    if row.published_at > row.observed_at or (row.usable_at and row.usable_at < row.observed_at):
        return "invalid_time"
    try:
        admitted = policy and policy.admits(row.url, row.observed_at)
    except ValueError:
        return "policy"
    if (
        not policy
        or not admitted
        or not _permitted(policy, row.published_at, now)
        or not all(
            policy.allows(at, "store", "index", "quote") for at in (row.observed_at, row.available)
        )
    ):
        return "policy"
    if row.issuer and row.issuer != policy.issuer:
        return "issuer_mismatch"
    if not policy.issuer:
        return "reporting"
    return None


def _facts(row: Observation, policy: Policy) -> Counter[Fact]:
    return Counter(
        Fact(
            action=p.action,
            period=p.period,
            amount=p.attributes.get("amount"),
            currency=p.attributes.get("currency"),
        )
        for p in extraction.extract(row.body, product=row.product, limit=policy.quote_limit)
    )


def _score(
    inventory: dict[Key, Expected],
    evidence: dict[Key, Observation],
    claims: dict[Key, Counter[Fact]],
) -> dict:
    # Labels never participate in extraction, time ordering or permission decisions.
    matches = evidence.keys() & inventory.keys()
    clocks = {
        k
        for k in matches
        if evidence[k].published_at
        == (inventory[k].retained_published_at or inventory[k].published_at)
        and evidence[k].observed_at >= inventory[k].published_at
    }
    delays = sorted(
        (evidence[k].observed_at - inventory[k].published_at).total_seconds() for k in clocks
    )
    usable_delays = sorted(
        (evidence[k].available - inventory[k].published_at).total_seconds() for k in clocks
    )
    labelled = {k for k, row in inventory.items() if row.facts is not None}
    predicted = correct = expected = reversals = missed = 0
    for key in labelled:
        gold = Counter(inventory[key].facts)
        actual = claims.get(key, Counter())
        hit = gold & actual if key in clocks else Counter()
        predicted += actual.total()
        correct += hit.total()
        expected += gold.total()
        for fact, count in gold.items():
            if fact.action in extraction.NEGATIVE | {"correction"}:
                reversals += count
                missed += count - hit[fact]
    return {
        "archive_revisions": len(inventory),
        "matched_revisions": len(matches),
        "verified_revisions": len(clocks),
        "capture_recall": len(clocks) / len(inventory) if inventory else None,
        "publication_mismatches": len(matches - clocks),
        "lag_samples": len(delays),
        "lag_seconds_median": median(delays) if delays else None,
        "lag_seconds_p95": delays[ceil(0.95 * len(delays)) - 1] if delays else None,
        "usable_lag_seconds_median": median(usable_delays) if usable_delays else None,
        "usable_lag_seconds_p95": usable_delays[ceil(0.95 * len(usable_delays)) - 1]
        if usable_delays
        else None,
        "labelled_revisions": len(labelled),
        "unlabelled_capture": len(evidence.keys() - labelled),
        "expected_facts": expected,
        "predicted_facts": predicted,
        "correct_facts": correct,
        "fact_precision": correct / predicted if predicted else None,
        "end_to_end_recall": correct / expected if expected else None,
        "required_reversals": reversals,
        "missed_reversals": missed,
    }


def _replay(
    manifest: Manifest,
    rows: list[Observation],
    archive: dict[Key, Expected],
    now: datetime,
) -> list[dict]:
    policies = {p.source: p for p in manifest.policies}
    excluded_labels = {
        k
        for k, label in archive.items()
        if not _permitted(policies[label.source], label.published_at, now)
        or (
            label.retained_published_at
            and not _permitted(policies[label.source], label.retained_published_at, now)
        )
    }
    # A retry can finish first. For each identical release the earliest valid
    # capture necessarily predates its first usability, even if processing stalls.
    first_capture: dict[Identity, datetime] = {}
    for item in rows:
        if (
            item.observed_at <= manifest.cutoffs[-1]
            and _reject(item, policies.get(item.source), now) is None
        ):
            first_capture[item.identity] = min(
                first_capture.get(item.identity, item.observed_at), item.observed_at
            )
    # Release revisions by the time they could actually be used. A correction with
    # an older publication timestamp must still wait for its own observation.
    stream = iter(sorted(rows, key=lambda r: (r.available, r.observed_at, r.key)))
    row = next(stream, None)
    counts: Counter[str] = Counter()
    evidence: dict[Key, Observation] = {}
    claims: dict[Key, Counter[Fact]] = {}
    latest: dict[tuple[str, str], Key] = {}
    results = []
    for cutoff in manifest.cutoffs:
        while row and row.available <= cutoff:
            reason = _reject(row, policies.get(row.source), now)
            if reason:
                counts[reason] += 1
            elif previous := evidence.get(row.key):
                if previous.identity != row.identity:
                    raise ValueError("Conflicting observations under one revision")
                counts["duplicate"] += 1
            else:
                evidence[row.key] = row.model_copy(
                    update={"observed_at": first_capture[row.identity], "usable_at": row.available}
                )
                claims[row.key] = _facts(row, policies[row.source])
                original = row.key[:2]
                if original not in latest or row.revision > latest[original][2]:
                    latest[original] = row.key
            row = next(stream, None)

        visible = {
            k: v
            for k, v in archive.items()
            if k not in excluded_labels and v.published_at <= cutoff
        }
        denied = Counter(k[0] for k in excluded_labels if archive[k].published_at <= cutoff)
        results.append(
            {
                "cutoff": cutoff.astimezone(UTC).isoformat(),
                "excluded": dict(counts),
                "archive_policy_exclusions": denied.total(),
                "captured_revisions": len(evidence),
                "captured_issuers": len({policies[r.source].issuer for r in evidence.values()}),
                "current_documents": len(latest),
                "current_unparsed": sum(not claims[k] for k in latest.values()),
                "current_reversals": sum(
                    any(f.action in extraction.NEGATIVE | {"correction"} for f in claims[k])
                    for k in latest.values()
                ),
                **_score(visible, evidence, claims),
                # Reference the manifest by position. Source IDs stay private.
                "by_primary": [
                    {
                        "policy_index": index,
                        "archive_policy_exclusions": denied[p.source],
                        **_score(
                            {k: v for k, v in visible.items() if k[0] == p.source},
                            {k: v for k, v in evidence.items() if k[0] == p.source},
                            claims,
                        ),
                    }
                    for index, p in enumerate(manifest.policies)
                    if p.issuer
                ],
            }
        )
    return results


def evaluate(
    folder: Path,
    *,
    capture: Callable[[Manifest, datetime], bytes] | None = None,
    check_label: Callable[[Policy, Expected], bool] | None = None,
) -> dict:
    """Score one local data pack. Return aggregate results without source text."""
    digests = {}

    def read(name: str, expected: str | None = None, supplied: bytes | None = None) -> bytes:
        try:
            raw = supplied if supplied is not None else (folder / name).read_bytes()
        except OSError:
            raise ValueError(f"Cannot read {name}") from None
        digests[name] = hashlib.sha256(raw).hexdigest()
        if expected and digests[name] != expected:
            raise ValueError(f"Digest mismatch for {name}")
        return raw

    manifest = _parse(Manifest, read("manifest.json"), "manifest.json")
    now = manifest.reviewed_at if manifest.dataset == "synthetic" else datetime.now(UTC)
    if manifest.reviewed_at > now:
        raise ValueError("Future review time")
    observations = read(
        "observations.jsonl",
        manifest.observations_sha256,
        capture(manifest, now) if capture else None,
    )
    rows = [
        _parse(Observation, line, f"observations.jsonl:{i}")
        for i, line in enumerate(observations.splitlines(), 1)
    ]
    supplied = (folder / "archive.jsonl").exists()
    archive: dict[Key, Expected] = {}
    if supplied or manifest.archive_sha256:
        raw = read("archive.jsonl", manifest.archive_sha256)
        primary = {p.source: p for p in manifest.policies if p.issuer}
        for i, line in enumerate(raw.splitlines(), 1):
            label = _parse(Expected, line, f"archive.jsonl:{i}")
            if label.source not in primary or label.key in archive:
                raise ValueError(f"Unknown primary or duplicate at archive.jsonl:{i}")
            if check_label and not check_label(primary[label.source], label):
                raise ValueError(f"Out-of-scope revision at archive.jsonl:{i}")
            archive[label.key] = label
    return {
        "schema": "discovery-replay-v1",
        "dataset": manifest.dataset,
        "archive_supplied": supplied,
        "sha256": digests,
        "extractor_sha256": hashlib.sha256(Path(extraction.__file__).read_bytes()).hexdigest(),
        "snapshots": _replay(manifest, rows, archive, now),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    try:
        report = evaluate(args.folder)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
