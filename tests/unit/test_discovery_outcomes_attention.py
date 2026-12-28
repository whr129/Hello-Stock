"""Point-in-time P1 attention comparisons on fictional, uninvestable data."""

from datetime import date

import pytest

from news_agent.discovery.attention import Peer, compare_attention

DAY = date(2026, 5, 8)


def _peer(key, **changes):
    return Peer.model_validate(
        dict(
            issuer_id=key,
            business="optical testing",
            as_of=DAY,
            market_cap_usd=100,
            forecast="FY26-EPS",
            source_set="reviewed-press-v1",
            analysts=9,
            reports=6,
            evidence_ref="ref-" + key,
        )
        | changes
    )


def _compare(peers, **changes):
    return compare_attention(
        _peer("target", **({"analysts": 4, "reports": 2} | changes)),
        peers,
        as_of=DAY,
        improving=True,
        verified_exposure=True,
    )


def test_mixed_attention_preserves_incompatible_indicators():
    peers = [_peer(str(i)) for i in range(5)]
    result = _compare(peers, reports=10)
    assert result["label"] == "no combined label"
    assert result["analysts"] == {"value": 4, "median": 9, "n": 5, "comparison": "below"}
    assert result["reports"] == {"value": 10, "median": 6, "n": 5, "comparison": "above"}
    assert result["adjusted_relative_return_30d"] is None
    assert _compare(peers, reports=6)["label"] == "no combined label"
    assert _compare(peers)["label"] == "potentially overlooked"


def test_reject_different_peers_for_the_combined_label():
    # Enough standalone measurements on different issuers cannot be combined.
    peers = [_peer(f"a{i}", reports=None) for i in range(5)]
    peers += [_peer(f"b{i}", forecast="FY27-EPS") for i in range(5)]
    result = _compare(peers)
    assert result["analysts"]["comparison"] == result["reports"]["comparison"] == "below"
    assert result["common_peers"] == 0 and result["label"] == "unknown"
    assert result["gaps"]
    # The new complete cohort must replace both denominators and both medians.
    peers += [_peer(f"c{i}", analysts=2, reports=1) for i in range(5)]
    paired = _compare(peers)
    assert paired["analysts"]["n"] == paired["reports"]["n"] == 5
    assert paired["analyst_refs"] == paired["report_refs"]
    assert paired["label"] == "no combined label"


@pytest.mark.parametrize(
    "changes",
    [
        {"analysts": None},
        {"reports": None},
        {"forecast_current": False},
        {"news_complete": False},
        {"split_adjusted": False},
        {"as_of": date(2026, 5, 7)},
        {"permitted": False},
        {"market_cap_usd": None},
        {"us_operating": False},
    ],
)
def test_missing_or_stale_data_cannot_earn_a_label(changes):
    peers = [_peer(str(i)) for i in range(5)]
    result = _compare(peers, **changes)
    assert result["label"] == "unknown" and result["gaps"]
    assert result["analysts"]["value"] != 0 and result["reports"]["value"] != 0


def test_peer_filter_consolidates_classes_and_preserves_asof_boundary():
    peers = [_peer(str(i)) for i in range(3)]
    peers += [
        peers[0],
        _peer("target"),
        _peer("future", as_of=date(2026, 5, 9)),
        _peer("hidden", permitted=False),
        _peer("too-big", market_cap_usd=201),
        _peer("small", market_cap_usd=49),
        _peer("other", business="shipbuilding"),
        _peer("conflict", analysts=5),
        _peer("conflict", analysts=1),
    ]
    result = _compare(peers)
    assert result["analysts"]["n"] == 3 and result["label"] == "unknown"
    assert "hidden" not in str(result) and "future" not in str(result)
    peers += [_peer("upper", market_cap_usd=200), _peer("lower", market_cap_usd=50)]
    assert _compare(peers)["common_peers"] == 5
    assert _compare(list(reversed(peers))) == _compare(peers)


def test_attention_requires_exposure_and_improvement():
    peers = [_peer(str(i)) for i in range(5)]
    target = _peer("target", analysts=4, reports=2)
    for improving, exposure in ((True, False), (False, True)):
        result = compare_attention(
            target, peers, as_of=DAY, improving=improving, verified_exposure=exposure
        )
        assert result["label"] != "potentially overlooked"
