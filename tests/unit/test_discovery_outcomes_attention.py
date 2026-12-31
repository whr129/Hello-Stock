"""Point-in-time P1 attention comparisons on fictional, uninvestable data."""

from datetime import date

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
