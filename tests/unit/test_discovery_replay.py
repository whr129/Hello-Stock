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


def test_holdout_requires_frozen_inputs(tmp_path):
    manifest, rows, labels = fixture()
    manifest["dataset"] = "holdout"
    with pytest.raises(ValueError, match="manifest"):
        evaluate(write(tmp_path, manifest, rows, labels))
    manifest.update(observations_sha256="wrong", archive_sha256="wrong")
    manifest["dataset"] = "synthetic"
    with pytest.raises(ValueError, match="Digest mismatch"):
        evaluate(write(tmp_path, manifest, rows, labels))


def test_fast_retry_preserves_first_eligible_capture_and_earliest_usability(tmp_path):
    manifest, rows, labels = fixture()
    original = dict(rows[1], usable_at="2026-05-13T10:00:00Z")
    retry = dict(rows[1], observed_at="2026-05-12T12:01:00Z")
    lead = dict(rows[1], observed_at="2026-05-09T12:00:20Z", headline=True)
    first, pending, last = evaluate(write(tmp_path, manifest, [retry, lead, original], labels[:1]))[
        "snapshots"
    ]
    assert first["captured_revisions"] == 0 and first["lag_seconds_median"] is None
    for result in (pending, last):
        assert result["lag_seconds_median"] == 60
        assert result["usable_lag_seconds_median"] == 3 * 86400 + 60
        assert result["captured_revisions"] == result["correct_facts"] == 1
    assert last["excluded"] == {"headline": 1, "duplicate": 1}
