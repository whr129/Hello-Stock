from datetime import datetime

import pytest

from news_agent.evaluation.discovery.market import Signal, measure, preview, summarize

CUTOFF = datetime.fromisoformat("2025-06-02T21:00:00Z")


def market():
    sessions = [
        dict(session=d, open_at=f"{d}T13:30:00Z", close_at=f"{d}T20:00:00Z")
        for d in ("2025-04-30", "2025-05-01", "2025-05-30", "2025-06-02")
    ]
    quotes = [
        dict(issuer_id=ticker, session=s["session"], open=100, close=close)
        for ticker, close in (("A", 120), ("B", 90), ("SOXX", 110), ("VTI", 102))
        for s in sessions
    ]
    return dict(sessions=sessions, prices=quotes, benchmark_issuer_id="VTI")


def signal(**changes):
    return Signal.model_validate(
        dict(
            id="optics",
            signal_at="2025-04-30T13:30:00Z",
            members=["A", "B"],
            sector="SOXX",
            direction="up",
        )
        | changes
    )


def test_no_lookahead_or_silent_constituent_loss():
    cutoff = datetime.fromisoformat("2025-05-30T19:59:59Z")
    rows = measure(
        [signal(), signal(id="later", signal_at="2025-06-01T16:00:00Z")], market(), cutoff
    )
    assert len(rows) == 3 and all(r["status"] == "pending" for r in rows)
    data = market()
    data["prices"] = [q for q in data["prices"] if q["issuer_id"] != "B"]
    summary = summarize(measure([signal()], data, CUTOFF))[0]
    assert summary["gaps"] == 1 and summary["measured"] == 0
    assert summary["median_signed_sector_excess"] is None


def test_preview_checks_week_and_month_boundaries():
    from pathlib import Path

    pack = Path(__file__).resolve().parents[1] / "evaluation" / "discovery"
    body = preview([], datetime.fromisoformat("2026-05-18T21:00Z"), "VTI", pack)
    assert "Verified 2 of 6 approvals" in body
    assert "synthetic" in body
    with pytest.raises(ValueError, match="week"):
        preview([], CUTOFF, "VTI", pack)
    jan = preview([], datetime.fromisoformat("2026-01-05T23:00Z"), "VTI")
    assert "2025-12 · outcomes due" in jan


@pytest.mark.parametrize("bad_input", ["signals", "weekly"])
def test_market_cli_keeps_invalid_private_records_out_of_diagnostics(
    bad_input, tmp_path, monkeypatch, capsys
):
    from news_agent.evaluation.discovery import market as cli

    path = tmp_path / "signals.jsonl"
    path.write_text(
        signal(id="private-thesis").model_dump_json()
        if bad_input == "weekly"
        else '{"id":"private-thesis"}'
    )
    (tmp_path / "manifest.json").write_text('{"private":"private-thesis"}')
    monkeypatch.setattr(cli, "load_market", lambda *_: market())
    monkeypatch.setattr(
        "sys.argv",
        [
            "market",
            str(path),
            "prices.csv",
            "sessions.csv",
            "--benchmark",
            "VTI",
            "--as-of",
            CUTOFF.isoformat(),
            "--telegram-preview",
            "--weekly-pack",
            str(tmp_path),
        ],
    )
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2
    output = capsys.readouterr()
    assert not output.out and "private-thesis" not in output.err
