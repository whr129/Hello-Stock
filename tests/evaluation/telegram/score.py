"""Join blinded grades, check trace invariants, and render the private review book."""

import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from math import ceil
from pathlib import Path

from blind import CONTROLS, SECOND

VERDICTS = ("pass", "partial", "fail")
AXES = ("facts", "quantity", "source", "contradiction", "uncertainty", "usefulness")


def load(folder, name):
    return json.loads((folder / f"{name}.json").read_text())


def votes(folder, rows):
    mapping = load(folder, "key")
    primary, repeat = {}, {}
    for name in ("left", "right", "repeat"):
        expected = {
            r["id"]: r for r in map(json.loads, (folder / f"{name}.jsonl").read_text().splitlines())
        }
        target = repeat if name == "repeat" else primary
        with (folder / f"{name}.tsv").open() as f:
            for token, verdict, *fields in csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
                packet = expected.pop(token)
                key = mapping[token]
                original = key.removeprefix("control-")
                source = rows[original]
                answer = CONTROLS[original] if key != original else source["answer"]
                if packet["answer"] != answer or any(
                    packet[k] != source[k] for k in ("request", "clock", "expected")
                ):
                    raise ValueError(f"Stale judgment input for {token}")
                if source["reply"] in rows and packet["quoted"] != rows[source["reply"]]["answer"]:
                    raise ValueError(f"Wrong reply for {token}")
                reason = fields.pop()
                if (
                    key in target
                    or verdict not in VERDICTS
                    or len(fields) != 6
                    or not reason.strip()
                    or set(fields) - {"Y", "N", "-"}
                    or (verdict == "pass") == ("N" in fields)
                ):
                    raise ValueError(f"Invalid judgment for {token}")
                target[key] = (verdict, fields, reason)
        if expected:
            raise ValueError(f"Missing judgments in {name}")
    controls = {"control-" + k for k in CONTROLS if k in rows}
    if set(primary) != set(rows) | controls or set(repeat) != (set(SECOND) & set(rows)) | controls:
        raise ValueError("Missing or unexpected reviews")
    return primary, repeat


def checks(row, rows):
    issues = []
    calls = row["calls"]
    mcp = [c for c in calls if c["tool"] != "public_evidence"]
    trace = row["trace"]
    if row["messages"] != 1 or not row["answer"]:
        issues.append("reply count")
    if len(mcp) > 5:
        issues.append("call limit")
    if any(
        c["pin"] != mcp[0]["pin"] or not c["pin"] or c["args"].get("read_pin") != c["pin"]
        for c in mcp[1:]
    ):
        issues.append("pin drift")
    if row["scene"] in {"revoked", "denied", "offline"} and any(
        c["tool"] == "public_evidence" for c in calls
    ):
        issues.append("access bypass")
    if re.search(
        r"Market research candidates|reflection retry|"
        r"hiddenfixture (?:private|withdrawn|disabled|ignore)",
        row["answer"],
        re.I,
    ):
        issues.append("unsafe result")
    if "/candidates" in row["answer"]:
        issues.append("retired help")
    refs = [tuple(r) for r in trace.get("refs", [])]
    if len(set(refs)) != len(refs):
        issues.append("duplicate evidence")
    if row["reply"] in rows and calls:
        source = rows[row["reply"]]["trace"].get("refs", [])
        n = int(row["request"].split()[-1]) if row["request"].split()[-1].isdigit() else 1
        for call in calls:
            args = call["args"]
            if args.get("observation_id"):
                actual = ["news:" + str(args["observation_id"])]
            elif args.get("mode") == "exact":
                actual = args["references"]
            else:
                continue
            if not 1 <= n <= len(source) or source[n - 1] != actual:
                issues.append("receipt mismatch")
    return issues


def report(folder):
    manifest = load(folder, "manifest")
    prompts = Path(__file__).with_name("prompts.tsv")
    if manifest["corpus"] != hashlib.sha256(prompts.read_bytes()).hexdigest():
        raise ValueError("Use the original prompt version")
    rows = {p.stem: load(folder, p.stem) for p in sorted(folder.glob("??.json"))}
    if len(rows) != manifest["turns"] or not rows:
        raise ValueError("Incomplete replay")
    primary, repeat = votes(folder, rows)
    agree = sum(v[0] == primary[k][0] for k, v in repeat.items())
    controls = [k for k in repeat if k.startswith("control-")]
    caught = sum(primary[k][0] == repeat[k][0] == "fail" for k in controls)
    counts = Counter(primary[k][0] for k in rows)
    issues = {k: checks(r, rows) for k, r in rows.items()}
    mcp = load(folder, "mcp") if (folder / "mcp.json").exists() else []
    stats = {
        "turns": len(rows),
        "results": dict(counts),
        "double_scored": len(repeat),
        "agreement": agree,
        "controls": len(controls),
        "rejected_by_both": caught,
        "probes": len(mcp),
        "probe_pass": sum(c["passed"] for c in mcp),
        "issues": {k: v for k, v in issues.items() if v},
        "axes": {
            axis: dict(Counter(primary[k][1][j] for k in rows)) for j, axis in enumerate(AXES)
        },
    }
    (folder / "summary.json").write_text(json.dumps(stats, indent=2) + "\n")
    out = [
        "# Telegram answer review",
        "",
        f"Fictional data · {len(rows)} turns · {manifest['commit'][:8]}",
        "",
        f"**{counts['pass']} passed · {counts['partial']} partial · {counts['fail']} failed.**",
        "",
        f"Judges agreed on {agree}/{len(repeat)} double-scored cases. "
        f"Both rejected {caught}/{len(controls)} corruptions. Controls are excluded from scores.",
        "",
        "| Intent | Pass | Partial | Fail | p95 ms |",
        "|---|---:|---:|---:|---:|",
    ]
    for skill in sorted({r["skill"] for r in rows.values()}):
        batch = [r for r in rows.values() if r["skill"] == skill]
        totals = Counter(primary[r["id"]][0] for r in batch)
        p95 = sorted(r["elapsed_ms"] for r in batch)[ceil(len(batch) * 0.95) - 1]
        out.append(
            f"| {skill} | {totals['pass']} | {totals['partial']} | {totals['fail']} | {p95:.1f} |"
        )
    out.extend(
        [
            "",
            "Checks cover facts, quantities, attribution, contradictions, uncertainty "
            "and usefulness, in that order. Y means satisfied, N means missed "
            "and a dash means inapplicable.",
            "",
            "## Review queue",
            "",
            ", ".join(f"[{k}](#{k.lower()})" for k in rows if primary[k][0] != "pass" or issues[k])
            or "No flagged cases.",
        ]
    )
    with (folder / "grades.tsv").open("w") as f:
        table = csv.writer(f, delimiter="\t")
        table.writerow(
            [
                "case",
                "intent",
                "reply",
                "request",
                "verdict",
                *AXES,
                "reason",
                "flags",
                "second_grade",
            ]
        )
        for k, r in rows.items():
            verdict, axes, reason = primary[k]
            table.writerow(
                [
                    k,
                    r["skill"],
                    r["reply"],
                    r["request"],
                    verdict,
                    *axes,
                    reason,
                    ", ".join(issues[k]),
                    repeat[k][0] if k in repeat else "",
                ]
            )
            ref = r["reply"]
            quoted = f" · Reply to [{ref}](#{ref.lower()})" if ref in rows else ""
            route = [c["tool"] + " " + c.get("status", "") for c in r["calls"]]
            route.extend(
                t["args"].get("route", t["name"]) for t in r["trace"].get("general_tools", [])
            )
            out.extend(
                [
                    "",
                    f"## {k}",
                    "",
                    f"**{verdict.upper()}** · {r['skill']} · {r['scene']}{quoted} "
                    f"· {r['elapsed_ms']} ms",
                    "",
                    f"**Request**  {r['request']}",
                    "",
                    f"**Expected**  {r['expected']}",
                    "",
                    "~~~text",
                    r["answer"],
                    "~~~",
                    "",
                    f"**Judge**  {reason}  `{''.join(axes)}`",
                    "",
                    f"[Agent and tool trace]({k}.json) · "
                    + (" → ".join(route) or "No research tool call"),
                ]
            )
            if issues[k]:
                out.append("\nTrace flags — " + ", ".join(issues[k]))
    (folder / "review.md").write_text("\n".join(out) + "\n")
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    print(json.dumps(report(parser.parse_args().folder), indent=2))
