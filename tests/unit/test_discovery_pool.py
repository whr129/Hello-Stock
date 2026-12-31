"""An observed mention can earn a link, never a confirmed issuer vote."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from news_agent.discovery.coverage import Policy
from news_agent.evaluation.discovery.pool import GAL_TERMS, pool_request
from news_agent.v2.feed_catalog import GAL, matched_headlines
from news_agent.v2.pool import attributed_leads, rank_leads, rank_leads_b2
from news_agent.v2.registry import Company
from news_agent.v2.scoring import input_digest


def lead(key, title, ticker="AAA"):
    return {
        "id": str(key),
        "url": f"https://example.com/{key}",
        "observed_at": datetime(2026, 12, 29, tzinfo=UTC) + timedelta(minutes=key),
        "title": title,
        "tickers": [ticker],
        "eligible": False,
    }


def test_multilingual_leads_through_collection_attribution_and_both_rankers():
    company = Company(issuer_id="orion", ticker="OCOR", name="Orion")
    titles = [
        "厂商Orion暂停生产",
        "传$OCOR获得出口禁令豁免？",
        "Orion bestätigt Cyberangriff",
        "SuperOrion暂停生产",
        "Otra firma confirma la quiebra de OrionPlus",
    ]
    entries = [dict(title=t, link=f"https://example.org/{i}") for i, t in enumerate(titles)]
    hits = list(matched_headlines(entries, [company.model_dump()]))
    assert [t for t, _, _ in hits] == titles[:3]
    rows = [lead(i, t, symbol) for i, (t, _, (symbol,)) in enumerate(hits)]
    leads = attributed_leads(rows, [company])
    assert len(leads) == 3
    for picked in (
        rank_leads(leads),
        rank_leads_b2(leads, since=rows[0]["observed_at"], now=rows[-1]["observed_at"]),
    ):
        assert {r["title"] for r in picked} == {titles[0], titles[2]}
        assert all(r["supplemental"] and not r["eligible"] for r in picked)


def test_company_filter_applies_after_attribution_and_preserves_joint_parties():
    companies = [
        Company(issuer_id="meta", ticker="META", name="Meta", news_names=["Facebook", "Instagram"]),
        Company(issuer_id="aaa", ticker="AAA", name="Acme"),
    ]
    rows = [
        dict(lead(1, "Acme launches a Facebook group (NASDAQ: META)"), tickers=["AAA", "META"]),
        lead(2, "Facebook accounts compromised in data breach", "META"),
        dict(lead(3, "Facebook, Acme sign strategic licensing agreement"), tickers=["META", "AAA"]),
        lead(4, "Acme launches on Facebook as Facebook reports an outage", "META"),
        lead(5, "Unrelated firm announces earnings", "META"),
    ]
    matches = attributed_leads(rows, companies)
    assert {r["id"]: r["tickers"] for r in matches} == {
        "1": ["AAA"], "2": ["META"], "3": ["META", "AAA"], "4": ["META"]
    }
    assert attributed_leads(rows, companies, target="META") == matches[1:]
    assert rows[0]["tickers"] == ["AAA", "META"]


def test_ticker_queries_exclude_supplier_and_background_mentions():
    companies = [
        Company(issuer_id="nvda", ticker="NVDA", name="Nvidia"),
        Company(issuer_id="aaa", ticker="AAA", name="Acme"),
    ]
    rows = [
        lead(1, "Nvidia supplier Acme starts production"),
        lead(2, "After Nvidia's AI breach, Acme reports blocked attacks"),
        lead(3, "Acme sees attacks around the same time as Nvidia breach"),
        lead(4, "Acme unveils software for Nvidia chips"),
        lead(5, "New order from Nvidia boosts Acme production"),
        lead(6, "Nvidia та Acme уклали угоду"),
        lead(7, "Following Nvidia's outage, customers sue the company"),
        lead(8, "Nvidia investigates stolen data at its factory"),
        lead(9, "$NVDA issues earnings guidance"),
    ]
    hints = [dict(row, tickers=["NVDA", "AAA"]) for row in rows]
    nvda = attributed_leads(hints, companies, target="NVDA")
    acme = attributed_leads(hints, companies, target="AAA")
    assert [r["id"] for r in nvda] == ["5", "6", "7", "8", "9"]
    assert [r["id"] for r in acme] == ["1", "2", "3", "4", "5", "6"]


def test_pool_model_packet_binds_exact_gal_title_scope_and_current_permission():
    row = rank_leads([lead(1, "AAA secures $30 million contract")])[0]
    row.update(feed=GAL, scope_id="scope", excerpt="hidden body")
    now = row["observed_at"]
    policy = Policy(
        source=GAL,
        publisher="GDELT",
        host="data.gdeltproject.org",
        path="/gdeltv3/gal/",
        rights_ref=GAL_TERMS,
        valid_from=now,
        expires=now + timedelta(hours=1),
        uses={"fetch", "store", "model", "quote"},
        quote_limit=220,
    )
    reviewed = {"1": input_digest({"scope": "scope", "title": row["title"]})}

    def candidate(item=row, permission=policy, at=now):
        req = pool_request(
            [item], cutoff=now, model="test", at=at, policy=permission, reviewed=reviewed
        )
        assert req.body["store"] is False
        payload = req.body["input"]
        assert "hidden body" not in payload and "example.com" not in payload
        return json.loads(payload)["candidates"][0]

    features = candidate()
    assert features.pop("headline") == row["title"]
    assert candidate(permission=None) == features
    assert candidate(at=policy.expires) == features
    for change in ({"enabled": False}, {"uses": {"store", "fetch", "quote"}}, {"quote_limit": 4}):
        assert candidate(permission=policy.model_copy(update=change)) == features
    for change in ({"feed": "other"}, {"scope_id": "other"}, {"title": "Rewritten title"}):
        assert candidate(dict(row, **change)) == features
    for change in (
        {"topics": ["hidden body"]},
        {"tickers": {"AAA": "hidden body"}},
        {"topics": {"capacity": "hidden body"}},
    ):
        with pytest.raises(ValueError):
            candidate(dict(row, **change), permission=None)


def test_historical_syndication_uses_one_slot_without_hiding_revisions():
    title = "AAA Announces New Chip Factory After Winning A $5 Billion Contract"
    base = lead(1, title + " | Magic 93.7")
    mirror = lead(2, title + " | News/Talk 1130 WISN")
    revision = dict(lead(3, title + " | CNBC"), revision=2)
    amount = lead(4, title.replace("$5", "$6") + " | X101.5")
    other_company = lead(5, title + " | 93.7 NOW", "BBB")
    old = dict(
        lead(6, title + " | KIIX AM 1410"), observed_at=base["observed_at"] - timedelta(hours=37)
    )
    rows = [base, mirror, revision, amount, other_company, old]

    def select(items):
        return rank_leads_b2(items, since=old["observed_at"], now=other_company["observed_at"])

    result = select(rows)
    assert {r["id"] for r in result} == {"2", "3", "4", "5", "6"}
    assert result == select(list(reversed(rows)))
    assert all("| " in r["title"] for r in result)
    assert len(rows) == 6


def test_b2_keeps_original_reporting_and_distinct_revisions():
    title = "AAA Announces New Chip Factory After Winning A Large Contract"
    original = dict(lead(1, title + " | Reuters"), url="https://reuters.com/story")
    mirror = lead(2, title + " | CNBC")
    revision = dict(lead(0, original["title"]), revision=2)
    selected = rank_leads_b2(
        [mirror, original, revision], since=revision["observed_at"], now=mirror["observed_at"]
    )
    assert {r["id"] for r in selected} == {"1", "0"}
