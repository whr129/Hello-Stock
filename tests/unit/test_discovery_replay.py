import json
import sys
from pathlib import Path

import pytest

from news_agent.evaluation.discovery.replay import evaluate, main

PACK = Path(__file__).parents[1] / "evaluation/discovery/replay"


def fixture() -> tuple[dict, list[dict], list[dict]]:
    def rows(name: str) -> list:
        return [json.loads(line) for line in (PACK / name).read_text().splitlines()]

    manifest = json.loads((PACK / "manifest.json").read_text())
    del manifest["archive_sha256"], manifest["observations_sha256"]
    return manifest, rows("observations.jsonl"), rows("archive.jsonl")


def write(folder: Path, manifest: dict, rows: list, archive: list | None = None) -> Path:
    (folder / "manifest.json").write_text(json.dumps(manifest))
    (folder / "observations.jsonl").write_text("\n".join(map(json.dumps, rows)))
    if archive is not None:
        (folder / "archive.jsonl").write_text("\n".join(map(json.dumps, archive)))
    return folder


def test_cli_replays_blind_cutoffs_and_delayed_withdrawal(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["replay", str(PACK)])
    main()
    output = capsys.readouterr().out
    assert not any(s in output for s in ("a.invalid", "issuer-a", "optical", "orders"))
    report = json.loads(output)
    assert report == evaluate(PACK)
    assert len(report["sha256"]) == 3
    first, pending, last = report["snapshots"]
    assert first["capture_recall"] == first["end_to_end_recall"] == 1 / 2
    assert first["lag_seconds_median"] == 60
    assert first["required_reversals"] == 0
    assert pending["missed_reversals"] == 1 and pending["current_reversals"] == 0
    assert pending["capture_recall"] == 1 / 3
    assert last["current_reversals"] == last["current_documents"] == 1
    assert last["missed_reversals"] == 0
    assert last["lag_seconds_median"] == 90
    assert last["lag_seconds_p95"] == 120
    assert last["usable_lag_seconds_p95"] == 21 * 3600
    assert last["excluded"] == {"duplicate": 1, "headline": 1, "import": 1}
    assert last["fact_precision"] == 1 and last["end_to_end_recall"] == 2 / 3


def test_no_lookahead_or_input_order_dependency(tmp_path):
    manifest, rows, labels = fixture()
    expected = evaluate(PACK)["snapshots"]
    assert evaluate(write(tmp_path, manifest, rows[::-1], labels))["snapshots"] == expected
    rows[0]["body"] = "Unknown"
    current = evaluate(write(tmp_path, manifest, rows, labels))["snapshots"]
    assert current[:2] == expected[:2]
    assert current[-1]["missed_reversals"] == current[-1]["current_unparsed"] == 1


def test_missing_labels_are_unknown_and_explicit_negatives_count(tmp_path):
    manifest, rows, labels = fixture()
    actual = evaluate(write(tmp_path, manifest, rows))
    assert not actual["archive_supplied"]
    last = actual["snapshots"][-1]
    assert last["unlabelled_capture"] == 2 and last["labelled_revisions"] == 0
    for metric in ("capture_recall", "lag_seconds_p95", "fact_precision", "end_to_end_recall"):
        assert last[metric] is None
    labels[0]["facts"] = None
    labels[1]["facts"] = []
    last = evaluate(write(tmp_path, manifest, rows, labels))["snapshots"][-1]
    assert last["unlabelled_capture"] == last["predicted_facts"] == 1
    assert last["fact_precision"] == last["end_to_end_recall"] == 0


def test_identity_amount_currency_and_independent_clock_must_match(tmp_path):
    manifest, rows, labels = fixture()
    labels[0]["facts"][0]["currency"] = "EUR"
    labels[1]["published_at"] = "2026-05-12T12:00:01Z"
    manifest["policies"].append(dict(manifest["policies"][0], issuer="B", source="b"))
    labels.append(dict(labels[0], source="b"))
    last = evaluate(write(tmp_path, manifest, rows, labels))["snapshots"][-1]
    assert last["publication_mismatches"] == last["lag_samples"] == 1
    assert last["capture_recall"] == 1 / 4
    assert last["fact_precision"] == last["end_to_end_recall"] == 0
    assert [p["capture_recall"] for p in last["by_primary"]] == [1 / 3, 0]


@pytest.mark.parametrize(
    "policy,change,reason",
    [
        ({"enabled": False}, {}, "policy"),
        ({"expires": "2026-05-14T00:00:00Z"}, {}, "policy"),
        ({"uses": ["fetch", "store", "quote"]}, {}, "policy"),
        ({"quote_limit": 0}, {}, "policy"),
        ({"issuer": None}, {}, "reporting"),
        ({}, {"issuer": "B"}, "issuer_mismatch"),
        ({}, {"source": "unknown"}, "policy"),
        ({}, {"url": "https://a.invalid/news/%2e./bad"}, "policy"),
        ({}, {"precision": "day"}, "imprecise_time"),
        ({}, {"published_at": None}, "imprecise_time"),
        ({}, {"observed_at": "2026-05-08T12:00:00Z"}, "invalid_time"),
        ({}, {"usable_at": "2026-05-08T12:00:00Z"}, "invalid_time"),
    ],
)
def test_excludes_unverified_records(tmp_path, policy, change, reason):
    manifest, rows, _ = fixture()
    manifest["policies"][0].update(policy)
    last = evaluate(write(tmp_path, manifest, [dict(rows[1], **change)]))["snapshots"][-1]
    assert last["captured_revisions"] == 0
    assert last["excluded"] == {reason: 1}


def test_ambiguous_inputs_cannot_be_scored_or_echoed(tmp_path):
    manifest, rows, labels = fixture()
    with pytest.raises(ValueError, match="duplicate"):
        evaluate(write(tmp_path, manifest, rows, labels + labels))
    rows[2]["body"] = "private"
    with pytest.raises(ValueError, match="Conflicting"):
        evaluate(write(tmp_path, manifest, rows, labels))
    rows[2]["observed_at"] = "2026-01-01"
    with pytest.raises(ValueError, match=r"^Invalid input at observations.jsonl:3$"):
        evaluate(write(tmp_path, manifest, rows, labels))


def test_holdout_requires_frozen_inputs(tmp_path):
    manifest, rows, labels = fixture()
    manifest["dataset"] = "holdout"
    with pytest.raises(ValueError, match="manifest"):
        evaluate(write(tmp_path, manifest, rows, labels))
    manifest.update(observations_sha256="wrong", archive_sha256="wrong")
    manifest["dataset"] = "synthetic"
    with pytest.raises(ValueError, match="Digest mismatch"):
        evaluate(write(tmp_path, manifest, rows, labels))
