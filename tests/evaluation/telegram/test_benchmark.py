"""Small checks for review integrity. The full conversation replay stays opt-in."""

import csv
import json
from collections import Counter
from pathlib import Path

import pytest
from blind import prepare
from score import checks, votes


def test_inventory_and_reply_order():
    with Path(__file__).with_name("prompts.tsv").open() as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    seen = set()
    for r in rows:
        assert r["id"] not in seen and r["reply"] in {"-", "missing"} | seen
        assert r["expected"] and r["request"]
        seen.add(r["id"])
    counts = Counter(r["skill"] for r in rows)
    assert len(rows) == 90
    assert all(counts[k] >= 10 for k in ("daily", "weekly", "company", "theme", "follow"))


def test_grades_must_match_blind_packets_and_all_turns(tmp_path):
    rows = {}
    for k in ("A2", "A3"):
        row = dict(
            id=k,
            request="prompt",
            answer="original",
            expected="truth",
            clock="now",
            reply="-" if k == "A2" else "A2",
            trace={"private": "hidden"},
        )
        rows[k] = row
        (tmp_path / f"{k}.json").write_text(json.dumps(row))
    prepare(tmp_path)
    for file in tmp_path.glob("*.jsonl"):
        lines = file.read_text()
        assert "private" not in lines and "trace" not in lines
        file.with_suffix(".tsv").write_text(
            "".join(
                json.loads(line)["id"] + "\tpass\tY\t-\t-\t-\tY\tY\tFixture.\n"
                for line in lines.splitlines()
            )
        )
    first, second = votes(tmp_path, rows)
    assert set(first) == {"A2", "A3", "control-A3"}
    assert set(second) == {"A2", "control-A3"}
    rows["A3"]["answer"] = "different"
    with pytest.raises(ValueError, match="Stale"):
        votes(tmp_path, rows)
    rows["A3"]["answer"] = "original"
    (tmp_path / "repeat.tsv").write_text("")
    with pytest.raises(ValueError, match="Missing"):
        votes(tmp_path, rows)


def test_unrelated_receipt_and_permission_bypass_are_flagged():
    row = dict(
        messages=1,
        answer="article",
        trace={},
        scene="revoked",
        reply="A2",
        request="evidence 1",
        calls=[dict(tool="public_evidence", args={"observation_id": 42})],
    )
    assert set(checks(row, {"A2": {"trace": {"refs": [["news:41"]]}}})) == {
        "access bypass",
        "receipt mismatch",
    }
