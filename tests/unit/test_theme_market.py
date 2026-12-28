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


def test_first_strictly_later_open_and_fixed_basket():
    rows = measure([signal()], market(), CUTOFF)
    first = rows[0]
    assert (first["entry"], first["exit"]) == ("2025-05-01", "2025-05-30")
    assert first["basket"] == pytest.approx(0.05)
    assert first["sector_excess"] == pytest.approx(-0.05)
    assert first["benchmark_excess"] == pytest.approx(0.03)
    assert first["signed_sector_vs_benchmark"] == pytest.approx(0.08)
    assert first["direction_hit"]
    assert summarize(rows)[0]["sector_hits"] == 0
    assert [row["status"] for row in rows[1:]] == ["pending", "pending"]


def test_downside_and_mixed_themes_do_not_share_a_denominator():
    rows = measure(
        [
            signal(direction="down"),
            signal(id="unknown", direction="mixed"),
            signal(id="unlinked", members=[]),
        ],
        market(),
        CUTOFF,
    )
    first = summarize(rows)[0]
    assert first["measured"] == first["sector_hits"] == 1
    assert first["unscored"] == 2
    assert first["direction_hits"] == 0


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


def test_first_week_includes_only_matured_prior_month():
    rows = measure([signal()], market(), CUTOFF)
    body = preview(rows, CUTOFF, "VTI")
    assert "2025-05 · outcomes due" in body
    assert "30d · vs sector 0/1" in body
    assert "90d · no measured cases" in body
    assert "outcomes due" not in preview(rows, datetime.fromisoformat("2025-06-09T21:00Z"), "VTI")


def test_weekend_target_waits_until_trading_close():
    s = signal(signal_at="2025-05-01T20:00Z")
    assert measure([s], market(), CUTOFF)[0]["exit"] == "2025-06-02"
    with pytest.raises(ValueError):
        measure([s, s], market(), CUTOFF)
    with pytest.raises(ValueError):
        signal(members=["A", "A"])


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
