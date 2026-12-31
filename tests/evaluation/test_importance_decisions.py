from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from importance_comparison import compare, paired_rows
from importance_probe import route

from news_agent.discovery.coverage import Policy
from news_agent.evaluation.discovery.importance import (
    OPENAI_DECISION_MODEL,
    assessment,
    probability,
    reservation,
    usage_cost,
)
from news_agent.evaluation.discovery.pool import GAL_TERMS
from news_agent.v2.feed_catalog import GAL
from news_agent.v2.scoring import input_digest


def test_assessment_needs_exact_reviewed_text_hints_and_current_rights():
    at = datetime(2026, 12, 31, tzinfo=UTC)
    policy = Policy(
        source=GAL,
        publisher="GDELT",
        host="data.gdeltproject.org",
        path="/gdeltv3/gal/",
        rights_ref=GAL_TERMS,
        valid_from=at,
        expires=at + timedelta(days=1),
        uses={"fetch", "store", "quote", "model"},
        quote_limit=220,
    )
    lead = dict(scope="test", title="Orion confirma ciberataque", tickers=["OCOR"])
    reviewed = {input_digest(lead)}
    packet = assessment(**lead, reviewed=reviewed, policy=policy, at=at)
    assert packet.path == "/v1/decisions" and len(packet.body["questions"]) == 1
    assert lead["title"] in packet.body["input"] and "scope" not in packet.body["input"]
    assert Decimal("0") < reservation(packet, "approved").maximum < Decimal("0.001")
    for changes in ({"title": "Different headline"}, {"scope": "other"}, {"tickers": ["NEW"]}):
        with pytest.raises(PermissionError):
            assessment(**(lead | changes), reviewed=reviewed, policy=policy, at=at)
    for changes in ({"uses": {"fetch", "store", "quote"}}, {"enabled": False}, {"quote_limit": 5}):
        with pytest.raises(PermissionError):
            assessment(**lead, reviewed=reviewed, policy=policy.model_copy(update=changes), at=at)
    with pytest.raises(PermissionError):
        assessment(**lead, reviewed=reviewed, policy=policy, at=policy.expires)
    row = dict(lead, id="1", url="https://example.org/", observed_at=at)
    assert route(row) == "keep" and route(row, expanded=True) == "extra"


def test_check_usage_separately_even_when_predicate_is_invalid():
    answer = dict(type="predicate", name="worth_opening", probability=0.5)
    details = dict(cached_tokens=100, cache_write_tokens=200)
    usage = dict(input_tokens=1000, output_tokens=0, input_tokens_details=details)
    response = dict(model=OPENAI_DECISION_MODEL, answers=[answer], usage=usage)
    assert probability(response) == 0.5 and usage_cost(response) == Decimal("0.000096")
    for value in (False, 1.01, -1, float("nan")):
        with pytest.raises(ValueError):
            probability(dict(response, answers=[dict(answer, probability=value)]))
    with pytest.raises(ValueError):
        usage_cost(dict(response, usage=dict(usage, input_tokens=299)))


def test_paired_benchmark_keeps_all_misses_and_charges_identical_inputs_once():
    rows = paired_rows()
    result = compare(rows)
    assert result["full_audit"]["calls"] == 512
    assert result["full_audit"]["usd"] == "0.0164181"
    assert all(r["useful"] + r["missed"] == 229 for r in result.values())
    assert (result["before"]["useful"], result["after"]["useful"]) == (160, 173)
    assert result["after"]["multilingual"] == 10
