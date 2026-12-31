from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

from news_agent.v2 import replay_export
from news_agent.v2.replay import replay


def snapshot():
    return SimpleNamespace(id=1, list_version="test", cutoff=datetime(2026, 1, 2, tzinfo=UTC),
        payload={"companies": [{"issuer_id": "issuer", "ticker": "STK", "industry": "Chips"}],
                 "events": [{"event_key": "earnings", "revision": 1,
                    "status": "active", "known_at": "2026-01-01T20:00:00Z",
                    "review_eligible": True, "issuer_ids": ["issuer"],
                    "materiality": 2.5, "assessment_status": "completed",
                    "assessment_known_at": "2026-01-01T21:00:00Z",
                    "assessment_cost_usd": 0.01,
                    "evidence": [{"id": 1, "url": "https://example.com/results",
                        "title": "Public results", "published_at": "2026-01-01T19:00:00Z",
                        "observed_at": "2026-01-01T20:00:00Z", "private": "never export"}]}]})


def factory_for(runs):
    session = SimpleNamespace(execute=AsyncMock(), scalars=AsyncMock(return_value=runs),
        get=AsyncMock(return_value=SimpleNamespace(
            effective_at=datetime(2025, 12, 1, tzinfo=UTC),
            imported_at=datetime(2025, 12, 1, tzinfo=UTC),
            activated_at=datetime(2025, 12, 1, tzinfo=UTC))))

    @asynccontextmanager
    async def begin():
        yield session
    return SimpleNamespace(begin=begin), session


async def test_export_pins_membership_eligibility_and_assessment_for_each_cutoff(monkeypatch):
    from datetime import timedelta

    runs = [snapshot() for _ in range(6)]
    for i, run in enumerate(runs):
        run.id = i + 1
        run.cutoff += timedelta(minutes=i * 15)
        run.payload["window_start"] = (run.cutoff - timedelta(hours=12)).isoformat()
        run.payload["events"][0]["assessment_id"] = 42
    runs[0].payload["events"][0]["materiality"] = None
    runs[2].payload["events"][0]["review_eligible"] = False
    runs[3].payload["events"] = []
    runs[5].payload["events"][0].update(status="withdrawn", revision=2, materiality=None)
    factory, _ = factory_for(runs)
    monkeypatch.setattr(
        replay_export, "_permitted", AsyncMock(side_effect=[True] * 4 + [False, True])
    )
    data = await replay_export.export_replay(factory, start=runs[0].cutoff, end=runs[-1].cutoff)
    days = replay(data)["days"]
    assert [bool(day["rankings"]["recorded_materiality"]["items"]) for day in days] == [
        False, True, False, False, False, False
    ]
    assert sum(day["cost_usd"] for day in days) == 0.01
    assert days[1]["window_start"] == runs[1].payload["window_start"]
    assert days[2]["critical_coverage"]["expected"] == 1
    assert days[3]["critical_coverage"]["expected"] == 0
    assert "snapshot_unavailable" in days[4]["gaps"]
    assert days[5]["corrections"][0]["status"] == "withdrawn"
    assert data["snapshots"][1]["references"][0]["assessment_id"] == 42


async def test_published_audit_honors_frozen_display_and_scoring_inputs(monkeypatch):
    run = snapshot()
    event = run.payload["events"][0]
    event.update(event_id=7, score_drivers={"probabilities": [0, 0, 0.5, 0.5]})
    run.payload["events"].append(event | {"event_id": 8, "event_key": "other", "materiality": None})
    run.payload["industries"] = [
        {"industry": "Chips", "companies": [{"issuer_id": "issuer", "event_ids": [8, 7]}]}
    ]
    factory, _ = factory_for([run])
    monkeypatch.setattr(replay_export, "_permitted", AsyncMock(return_value=True))
    data = await replay_export.export_replay(factory, start=run.cutoff, end=run.cutoff)
    result = replay(data, strategies=("published", "upper_probability"))
    rows = result["days"][0]["rankings"]
    assert rows["published"]["items"][0]["event_keys"] == ["other"]
    assert rows["upper_probability"]["items"][0]["event_keys"] == ["earnings"]
    assert "incomplete_recorded_probabilities" in result["days"][0]["gaps"]
