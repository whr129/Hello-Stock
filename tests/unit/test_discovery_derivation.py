"""Negative controls for the pre-vote filter, replay policy and shared spending cap."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from news_agent.discovery.approval import (
    Proposal,
    Support,
    Theme,
    Vote,
    check_support,
    decide,
    passes_vote,
)
from news_agent.discovery.budget import Attempt, FixtureBudget

NOW = datetime(2026, 5, 10, tzinfo=UTC)
MECHANISM = "volume-testing"
A, B, C = [
    Support(f"event-{id_}", id_, f"project-{id_}", f"source-{id_}", MECHANISM, NOW, NOW)
    for id_ in "ABC"
]
APPROVE = Vote("approve", 0.95, 0.90, 0.90, 0.05)


def test_distinct_developments_and_time_boundary() -> None:
    for third in (
        replace(C, commitment_id=A.commitment_id),
        replace(C, origin_id=B.origin_id),
        replace(C, issuer_id=B.issuer_id),
        replace(C, parent_id=B.issuer_id),
        replace(C, known_at=NOW + timedelta(seconds=1)),
        replace(C, published_at=NOW + timedelta(seconds=1)),
        replace(C, published_at=NOW - timedelta(days=30, seconds=1)),
        replace(C, primary=False),
        replace(C, permitted=False),
        replace(C, independent=False),
        replace(C, cited=False),
        replace(C, imported=True),
        replace(C, active=False),
        replace(C, mechanism="other"),
        replace(C, commitment_id=""),
    ):
        assert not check_support(MECHANISM, [A, B, third], NOW).eligible
    assert check_support(
        MECHANISM, [A, B, replace(C, published_at=NOW - timedelta(days=30))], NOW
    ).eligible
    assert not check_support(MECHANISM, [A, B, B, B], NOW).eligible


def test_choose_independent_triple_without_greedy_ordering() -> None:
    collides = replace(A, event_id="0-early", commitment_id=B.commitment_id)
    expected = (A.event_id, B.event_id, C.event_id)
    forward = check_support(MECHANISM, [collides, A, B, C], NOW)
    reverse = check_support(MECHANISM, [C, B, A, collides], NOW)
    assert forward == reverse and forward.event_ids == expected
    retired = replace(C, revision=2, active=False)
    assert not check_support(MECHANISM, [retired, A, B, C], NOW).eligible
    assert not check_support(MECHANISM, [A, B, C, replace(retired, permitted=False)], NOW).eligible
    with pytest.raises(ValueError, match="Conflicting"):
        check_support(MECHANISM, [A, B, C, replace(C, active=False)], NOW)


def test_no_phantom_citations_or_ignored_opposition() -> None:
    packet = [A, B, C]
    proposal = Proposal(MECHANISM, tuple(row.event_id for row in packet))
    assert proposal.check(packet, NOW).eligible
    assert not replace(proposal, supporting=("invented",)).check(packet, NOW).eligible
    opposition = replace(C, event_id="D", contradicts=True, primary=False)
    assert not proposal.check([*packet, opposition], NOW).eligible
    include = replace(proposal, opposing=("D",)).check([*packet, opposition], NOW)
    assert not include.eligible and include.reason == "material_contradiction"


def test_development_vote_floor_and_malformed_responses() -> None:
    assert passes_vote(APPROVE)
    assert not passes_vote(None)
    for fields in (
        {"probability": 0.94999},
        {"confidence": 0.89999},
        {"shared": 0.89999},
        {"contradiction": 0.05001},
        {"shared": float("nan")},
        {"confidence": 1.1},
        {"probability": True},
        {"shared": "yes"},
        {"contradiction": -0.2},
        {"usage_valid": False},
        {"verdict": "hold"},
        {"verdict": "reject"},
        {"model": "wrong"},
    ):
        assert not passes_vote(replace(APPROVE, **fields))


def test_owner_veto_and_revalidation_are_independent_of_global_pause() -> None:
    eligible = check_support(MECHANISM, [A, B, C], NOW)
    candidate = Theme(MECHANISM)
    args = dict(vote=APPROVE, expected_revision=0, expected_digest=eligible.digest)
    assert not decide(candidate, eligible, **args).notice
    first = decide(candidate, eligible, opted_in=True, **args)
    assert first.theme.status == "approved" and first.notice
    args.update(expected_revision=1)
    assert decide(first.theme, eligible, **args).reason == "unchanged"
    for reason in ("owner_revert", "withdrawal"):
        locked = first.theme.suspend(reason)
        stale = decide(locked, eligible, restore=True, **args)
        assert stale.theme == locked and not stale.notice
        args2 = {**args, "expected_revision": locked.revision}
        assert decide(locked, eligible, **args2).reason == "suspension_lock"
        current = check_support(MECHANISM, [A, B, replace(C, revision=2)], NOW)
        assert decide(locked, current, restore=True, **args2).reason == "changed_evidence"
        args2.update(expected_digest=current.digest, restore=True, opted_in=True)
        assert decide(locked, current, paused=True, **args2).theme == locked
        assert decide(locked, current, **{**args2, "vote": None}).theme == locked
        resumed = decide(locked, current, **args2)
        assert resumed.theme.status == "approved" and not resumed.notice
        assert decide(resumed.theme, current, **args2).reason == "stale_candidate"


def test_fixture_budget_is_off_by_default_and_cannot_borrow() -> None:
    request = Attempt("approval", "digest", "rights", "model", "v1", Decimal("1"))
    ledger = FixtureBudget("evaluation")
    amounts = dict(used=Decimal("8"), uncertain=False)
    assert ledger.check("evaluation", request, **amounts) == "disabled"
    ledger = replace(ledger, launch_approved=True, authorized=Decimal("10"))
    assert ledger.period(NOW) == ledger.period(NOW + timedelta(days=365))
    assert ledger.check("production", request, **amounts) == "wrong_worker"
    assert ledger.check("evaluation", request, **amounts) == "available"
    assert (
        ledger.check("evaluation", replace(request, purpose="alert"), **amounts)
        == "invalid_purpose"
    )
    assert ledger.check("evaluation", replace(request, maximum=Decimal("3")), **amounts) == "limit"
    for purpose in ("ranking_c", "extraction", "assessment", "embedding"):
        optional = replace(request, purpose=purpose)
        assert ledger.check("evaluation", optional, **amounts) == "required_only"
    production = replace(ledger, environment="production")
    assert production.check("production", request, **amounts) == "invalid_allowance"
    for amount in ("0", "-1", "NaN", "Infinity"):
        assert (
            ledger.check("evaluation", replace(request, maximum=Decimal(amount)), **amounts)
            == "unpriced"
        )
