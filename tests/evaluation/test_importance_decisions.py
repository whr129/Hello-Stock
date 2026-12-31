import csv
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from importance_comparison import (
    REPORTS,
    compare,
    multiday_comparison,
    paired_rows,
    prompt_comparison,
)
from importance_probe import route

from news_agent.discovery.coverage import Policy
from news_agent.evaluation.discovery.importance import (
    OPENAI_DECISION_MODEL,
    assessment,
    probability,
    reading_shortlist,
    reported_result,
    reservation,
    usage_cost,
)
from news_agent.evaluation.discovery.pool import GAL_TERMS
from news_agent.v2.feed_catalog import GAL
from news_agent.v2.pool import attributed_leads, rank_leads
from news_agent.v2.registry import Company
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
    attempt = reservation(packet, "approved")
    assert Decimal("0") < attempt.maximum < Decimal("0.001")
    assert attempt.policy == "importance-20261231-v3"
    assert packet.body["questions"][0]["name"] == "worth_opening"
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
    assert probability(dict(response, answers=[dict(answer, probability=0)])) == 0
    refusal = dict(response, answers=[dict(type="refusal", name="worth_opening")])
    with pytest.raises(ValueError, match="^refusal$"):
        probability(refusal)
    assert usage_cost(refusal) == usage_cost(response)
    for answers in (None, [], [None], [answer, answer]):
        with pytest.raises(ValueError, match="^invalid_answers$"):
            probability(dict(response, answers=answers))
    for value in (False, 1.01, -1, float("nan")):
        with pytest.raises(ValueError, match="^invalid_probability$"):
            probability(dict(response, answers=[dict(answer, probability=value)]))
    incomplete = dict(response, status="incomplete")
    with pytest.raises(ValueError, match="^not_completed$"):
        probability(incomplete)
    assert usage_cost(incomplete) == usage_cost(response)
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


def test_changed_questions_preserve_routes_and_account_for_abstentions():
    trials = prompt_comparison()
    chosen = trials.pop("selected")
    assert all((v["reviews"], v["calls"]) == (274, 268) for v in trials.values())
    assert (chosen["rescued"], chosen["regressions"], chosen["useful"]) == (31, 3, 201)
    assert chosen["calls"] == 263 and chosen["unscored"] == 5
    assert chosen["incidents"] == 127 and chosen["opens"] == 250
    assert trials["v1"]["model_misses"] == 43
    assert trials["v3"]["unscored"] == 5 and trials["v3"]["audit_unscored"] == 7
    assert Decimal(trials["v3"]["audit_usd"]) == Decimal("0.018153")
    for result in (*trials.values(), chosen):
        assert result["useful"] == 173 + result["rescued"] - result["regressions"]
        assert result["rescued"] == sum(result["by_topic"].values())


def test_reported_results_keep_concrete_changes_and_exclude_speculation():
    for title in (
        "Orion beats earnings estimates despite flat shares",
        "Orion reports worse-than-expected sales",
        "Orion revenue fell by 18.5%",
        "Orion declares a dividend of €2",
        "Subscriptions now account for half of Orion revenue",
    ):
        assert reported_result(title)
    for title in (
        "Orion may beat earnings estimates",
        "Orion denies revenue fell by 18.5%",
        "Could Orion announce a dividend of €2?",
        "Orion stock rose 15% ahead of earnings",
        "Five reasons to buy dividend stocks",
    ):
        assert not reported_result(title)
    row = dict(
        id="1",
        title="Orion beats earnings estimates despite flat shares",
        tickers=["OCOR"],
        observed_at=datetime(2026, 12, 31, tzinfo=UTC),
    )
    assert route(row, expanded=True) == "review"
    assert route(row, expanded=True, direct_results=True) == "high"
    assert route(dict(row, tickers=[]), expanded=True, direct_results=True) == "keep"


def test_batch_review_rescues_company_led_claims_without_admitting_them_as_facts():
    company = Company(issuer_id="orion", ticker="OCOR", name="Orion")
    titles = [
        "Orion obtendrá acceso exclusivo al puerto regional",
        "Orion收紧了海外研究团队的使用权限",
        "Orion AI Code Stolen By Hacker | Magic 93.7",
        "Orion AI Code Stolen By Hacker | NewsRadio 600 WMT",
        "Orion reports new quarterly results",
        "Orion launches science fiction drama today",
        "Orion will announce a new policy?",
        "Orion obtendrá acceso exclusivo al puerto...",
        "Orion ofrece trucos para conseguir un descuento",
        "Orion Q1 2019 revenue jumped 60%",
        "An essay about a former manager of Orion",
    ]
    rows = [
        dict(
            id=str(i),
            title=title,
            tickers=["OCOR"],
            observed_at=datetime(2026, 12, 31, tzinfo=UTC),
            url=f"https://example.org/{i}",
        )
        for i, title in enumerate(titles)
    ]
    leads = attributed_leads(rows, [company])
    expected = {"0": "extra", "1": "extra", "3": "extra", "4": "high"}
    assert reading_shortlist(leads) == reading_shortlist(leads[::-1]) == expected
    assert not rank_leads(leads[:2])
    assert not any("topics" in r or "company_led" in r for r in rows)


def test_fresh_decisions_receipts_separate_audit_calls_from_routed_picks():
    with (REPORTS / "headline-importance-fresh-20261231.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == len({r["id"] for r in rows}) == 311
    fresh = [r for r in rows if r["in_window"] == "1"]
    useful = {r["id"] for r in fresh if r["a"] == r["b"] == "M"}
    assert (len(fresh), len(useful)) == (280, 154)
    assert sum(r["route"] == "keep" and r["id"] in useful for r in fresh) == 52
    for version, expected in (("v1", (105, 84, 35, 0, 99952)), ("v3", (113, 91, 34, 5, 110265))):
        picks = []
        for row in rows:
            score = row[f"{version}_p"]
            assert row[f"{version}_result"] == ("ok" if score else "refusal")
            assert not score or 0 <= float(score) <= 1
            review = row["route"] in {"review", "extra"}
            if row["in_window"] == "1" and (
                row["route"] == "high" or (review and score and float(score) >= 0.5)
            ):
                picks.append(row)
        hits = [r for r in picks if r["id"] in useful]
        assert (
            len(picks),
            len(hits),
            len({r["story"] for r in hits}),
            sum(not r[f"{version}_p"] for r in rows),
            sum(int(r[f"{version}_inputs"]) for r in rows),
        ) == expected


def test_multiday_replay_counts_distinct_stories_and_charges_each_live_request_once():
    results = multiday_comparison()
    assert (results["audit_calls"], results["audit_inputs"]) == (1042, 370097)
    for group, before, after, total in (
        ("all", 71, 158, 275),
        ("holdout", 25, 58, 105),
        ("non_english", 9, 73, 172),
    ):
        trial = results[group]
        assert trial["before"]["stories"] == trial["after"]["stories"] == total
        assert (trial["before"]["covered"], trial["after"]["covered"]) == (before, after)
    assert results["all"]["before"]["inputs"] == 28095
    assert results["all"]["after"]["inputs"] == 148595
    assert results["all"]["after"]["refused"] == 8
