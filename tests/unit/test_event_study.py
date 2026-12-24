from datetime import date

import pytest

from news_agent.evaluation.event_study import cohort, correlations, load_market, payload, score

URL = "https://ir.amd.com/news-events/press-releases/detail/1/results"
SPLIT = date(2026, 1, 1)


def release():
    return {
        "url": URL,
        "ticker": "AMD",
        "date_only": False,
        "published_at": "2025-12-30T14:15:00Z",
        "title": "Company releases results",
        "text": "Synthetic release with its original reported figures.",
        "kind": "earnings",
        "model": "fixture",
        "prompt": "synthetic",
        "materiality": 1.5,
        "probabilities": {"0": 0.0, "1": 0.5, "2": 0.5, "3": 0.0},
    }


def market(tmp_path):
    days = [
        "2025-12-29",
        "2025-12-30",
        "2025-12-31",
        "2026-01-02",
        "2026-01-05",
        "2026-01-06",
        "2026-01-07",
    ]
    quotes, calendar = tmp_path / "quotes.csv", tmp_path / "sessions.csv"
    calendar.write_text(
        "date,open_utc,close_utc\n" + "".join(f"{d},{d}T14:30:00Z,{d}T21:00:00Z\n" for d in days)
    )
    quotes.write_text(
        "ticker,date,open,close\n" + "".join(f"AMD,{d},100,105\nQQQ,{d},100,102\n" for d in days)
    )
    return load_market(quotes, calendar, "QQQ")


def test_issuer_session_vote_uses_next_open_after_delay_and_purges_cross_split(tmp_path):
    row = release()
    second = {
        **row,
        "url": URL + "-second",
        "kind": "other",
        "published_at": "2025-12-30T22:00:00Z",
        "materiality": 2.0,
        "probabilities": {"0": 0.0, "1": 0.0, "2": 1.0, "3": 0.0},
    }
    result = cohort([row, second], market(tmp_path), SPLIT)
    assert len(result) == 1 and result.iloc[0].session == "2025-12-31"
    assert result.iloc[0].releases == 2 and result.iloc[0].expected == 2
    assert result.iloc[0].day == pytest.approx(0.03)
    assert result.five.isna().all()
    assert result.overnight.isna().all()
    assert correlations(result, "day")["expected"] is None


def test_date_only_does_not_claim_overnight_reaction_or_leak_outcome(tmp_path):
    row = release() | {"date_only": True, "signed_return": 0.37}
    assert payload(row, 1) == payload(row | {"kind": "other", "signed_return": -0.2}, 1)
    assert cohort([row], market(tmp_path), SPLIT).overnight.isna().all()
    with pytest.raises(ValueError, match="distribution"):
        cohort([row | {"materiality": 2.5}], market(tmp_path), SPLIT)
    with pytest.raises(ValueError, match="approved issuer"):
        payload(row | {"url": "https://untrusted.example/page"}, 1)


async def test_score_is_offline_by_default_and_rejects_duplicates(tmp_path):
    import json

    path = tmp_path / "events.jsonl"
    data = json.dumps(release()) + "\n"
    path.write_text(data)
    assert not (await score(path, None))["live"]
    path.write_text(data * 2)
    with pytest.raises(ValueError, match="distinct"):
        await score(path, None)
