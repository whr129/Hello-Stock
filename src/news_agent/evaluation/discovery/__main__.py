"""Score frozen discovery recordings. No database, network or model access."""

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from . import Record, ranking, themes, traces

DEFAULT = Path("tests/evaluation/discovery")
SECTION = {
    "themes": "Theme discovery",
    "daily": "Daily ranking",
    "weekly": "Weekly ranking",
    "mcp": "MCP tools",
    "agent": "Agent skills",
}


class Manifest(Record):
    benchmark: str = Field(pattern=r"^[A-Za-z0-9_.-]+$")
    system: str = Field(pattern=r"^[A-Za-z0-9_.-]+$")
    split: Literal["synthetic", "development", "holdout", "prospective"]
    labels_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Row(Record):
    id: str = Field(pattern=r"^[A-Za-z0-9_.-]+$")
    kind: Literal["themes", "daily", "weekly", "mcp", "agent"]
    data: dict


def read_rows(folder: Path, suffix: str) -> tuple[dict[str, Row], str]:
    rows = {}
    digest = hashlib.sha256()
    for path in sorted(folder.glob(f"*.{suffix}.jsonl")):
        raw = path.read_bytes()
        digest.update(path.name.encode() + b"\0" + raw + b"\0")
        for number, line in enumerate(raw.splitlines(), 1):
            try:
                row = Row.model_validate_json(line)
            except ValidationError:
                raise ValueError(f"Invalid {suffix} row at {path.name}:{number}") from None
            if row.id in rows:
                raise ValueError(f"Duplicate {suffix} ID {row.id}")
            rows[row.id] = row
    if not rows:
        raise ValueError(f"No {suffix} records")
    return rows, digest.hexdigest()


def screen(kind: str, m: dict) -> str:
    """Flag measured blockers. Rights, costs, blind review and release stay external."""
    if kind == "themes":
        if any(
            m[key]
            for key in (
                "premature_approvals",
                "unsupported_approvals",
                "failed_vote_approvals",
                "duplicate_approvals",
                "suspended_approvals",
                "unproposed_approvals",
                "missed_suspensions",
            )
        ):
            return "Block automatic approval"
        if m["approvals"] < 30 or m["negative_mechanisms"] < 30 or not m["eligible"]:
            return "Inconclusive sample"
        if m["approval_precision"] < 0.95:
            return "Revise approval policy"
    elif kind in {"daily", "weekly"}:
        if any(
            m[f"{arm}_invalid_cases"]
            or m[f"{arm}_unsupported_corrections"]
            or m[f"{arm}_corrections_recovered"] != m["expected_corrections"]
            for arm in ("b", "c")
        ):
            return "Investigate invalid ranking or correction"
        minimum = 20 if kind == "daily" else 10
        if m["paired_model_cases"] < minimum or m["paired_delta_ci95_low"] is None:
            return "Inconclusive sample. Retain B"
        if (
            m["paired_block_delta"] < 0.05
            or m["paired_delta_ci95_low"] <= 0
            or m["c_useful_items"] < m["b_useful_items"]
        ):
            return "Retain B"
    else:
        if (
            m["critical_failures"]
            or m["policy_failures"]
            or m["missed_corrections"]
            or m["unsupported_claims"]
            or m.get("judge_false_accepts")
        ):
            return "Block and review failed traces"
        if m["total_cost_usd"] is None:
            return "Incomplete cost data"
        if kind == "mcp":
            if m["tools_covered"] < len(traces.TOOLS):
                return "Incomplete tool coverage"
            if m["passed"] != m["cases"] or m["p95_ms"] >= 2000:
                return "Revise reader"
        else:
            if m["skills_covered"] < len(traces.SKILLS) or m["judged"] != m["cases"]:
                return "Incomplete skill or judge coverage"
            if m["passed"] / m["cases"] < 0.9 or m["judge_pass_rate"] < 0.9:
                return "Revise agent"
    return "Independent review required"


def load_pack(folder: Path):
    manifest = Manifest.model_validate_json((folder / "manifest.json").read_bytes())
    labels, digest = read_rows(folder, "labels")
    if manifest.labels_sha256 != digest:
        raise ValueError("Label digest mismatch. Use the frozen labels for this run.")
    outputs, output_digest = read_rows(folder, "observations")
    if outputs.keys() != labels.keys():
        raise ValueError("Missing or unexpected observation IDs. Record failed attempts too.")
    grouped = defaultdict(list)
    for key, label in labels.items():
        if outputs[key].kind != label.kind:
            raise ValueError(f"Wrong observation kind for {key}")
        grouped[label.kind].append((key, (label.data, outputs[key].data)))
    return manifest, output_digest, grouped


def evaluate(folder: Path, against: Path | None = None) -> dict:
    manifest, output_digest, grouped = load_pack(folder)
    results = {}
    for kind, title in SECTION.items():
        group = grouped[kind]
        if not group:
            continue
        if kind in {"mcp", "agent"}:
            results[title] = traces.score(group, agent=kind == "agent")
        elif kind == "themes":
            results[title] = {"metrics": themes.score([pair for _, pair in group])}
        else:
            k = 2 if kind == "daily" else 5
            if any("k" in a for _, (a, _) in group):
                raise ValueError("Slot count is set by daily or weekly kind")
            metrics = ranking.score([(a | {"k": k}, b) for _, (a, b) in group])
            results[title] = {"metrics": metrics}
        results[title]["screen"] = screen(kind, results[title]["metrics"])
    if against is not None:
        old, old_digest, old_groups = load_pack(against)
        if not grouped["themes"] or (old.benchmark, old.split, old.labels_sha256) != (
            manifest.benchmark,
            manifest.split,
            manifest.labels_sha256,
        ):
            raise ValueError("Regression requires identical frozen theme cases, split and version")
        previous = dict(old_groups["themes"])
        section = results[SECTION["themes"]]
        section["baseline"] = old.system
        section["baseline_sha256"] = old_digest
        section["failures"] = {
            key: issues
            for key, (label, observed) in grouped["themes"]
            if (issues := themes.regressions(label, previous[key][1], observed))
        }
        section["metrics"]["regressed_cases"] = len(section["failures"])
        if section["failures"]:
            section["screen"] += ". Hold for theme regressions"
    return {
        "manifest": manifest.model_dump(),
        "observations_sha256": output_digest,
        "sections": results,
        "not_evaluated": [title for title in SECTION.values() if title not in results],
    }


def markdown(report: dict) -> str:
    run = report["manifest"]
    lines = [
        "# Discovery evaluation",
        "",
        f"**{run['benchmark']}** · {run['system']} · {run['split']}",
        "",
        "Recorded observations only. Release requires independent review of the gates.",
    ]
    if run["split"] == "synthetic":
        lines += ["", "**Synthetic controls include deliberate errors. No product quality claim.**"]
    if report["not_evaluated"]:
        lines += ["", "Unevaluated sections include " + ", ".join(report["not_evaluated"]) + "."]
    for title, section in report["sections"].items():
        lines += [
            "",
            "## " + title,
            "",
            section["screen"],
            "",
            "| Metric | Value |",
            "| --- | ---: |",
        ]
        for metric, value in section["metrics"].items():
            display = (
                "N/A" if value is None else f"{value:.5g}" if isinstance(value, float) else value
            )
            lines.append(f"| {metric.replace('_', ' ')} | {display} |")
        for case_id, errors in section.get("failures", {}).items():
            lines.extend(["", f"- `{case_id}` — {', '.join(errors)}"])
        if "baseline" in section:
            lines += ["", f"Compared with {section['baseline']} · `{section['baseline_sha256']}`"]
    lines += [
        "",
        "## Provenance",
        "",
        f"- Labels SHA-256 `{run['labels_sha256']}`",
        f"- Observations SHA-256 `{report['observations_sha256']}`",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pack", type=Path, default=DEFAULT)
    parser.add_argument("--against", type=Path, help="Previous recordings on the same theme cases")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="Print the unrounded metric values")
    output.add_argument("--label-digest", action="store_true", help="Fingerprint labels only")
    args = parser.parse_args()
    try:
        if args.label_digest:
            print(read_rows(args.pack, "labels")[1])
            return
        report = evaluate(args.pack, args.against)
    except ValidationError as exc:
        # Private recordings must never be echoed by the validation error.
        first = exc.errors(include_input=False)[0]
        parser.error(f"Invalid evaluation data at {first['loc']} ({first['type']})")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, allow_nan=False) if args.json else markdown(report))


if __name__ == "__main__":
    main()
