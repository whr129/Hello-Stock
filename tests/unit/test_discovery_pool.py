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


@pytest.mark.parametrize(
    "title,tickers,expected",
    [
        ("Traffic police to launch Facebook group for local reports", ["META"], []),
        ("Acme launches a Facebook page", ["AAA", "META"], ["AAA"]),
        ("Acme launches a Facebook group (NASDAQ: META)", ["AAA", "META"], ["AAA"]),
        ("Acme unveils software for Google Maps", ["AAA", "GOOGL"], ["AAA"]),
        ("Acme launches a product showing how Google ranks products", ["GOOGL"], []),
        ("$200M Nvidia chip heist exposes supply chain weakness", ["NVDA"], []),
        ("Nvidia supplier Acme starts production", ["NVDA", "AAA"], ["AAA"]),
        ("Meta announces launch of Facebook groups", ["META"], ["META"]),
        ("Facebook launches an advertising product", ["META"], ["META"]),
        ("Outage disrupts Facebook and Instagram", ["META"], ["META"]),
        ("Facebook groups suffer worldwide outage", ["META"], ["META"]),
        ("Facebook accounts compromised in data breach", ["META"], ["META"]),
        ("Acme accounts for 30% of vehicle recalls", ["AAA"], ["AAA"]),
        ("Heavy launch of Acme satellite delayed again", ["AAA"], ["AAA"]),
        (
            "Google launches Gemini while Nvidia raises revenue guidance",
            ["GOOGL", "NVDA"],
            ["GOOGL", "NVDA"],
        ),
        ("Nvidia launches chips as Acme cuts jobs", ["NVDA", "AAA"], ["NVDA", "AAA"]),
        ("Regulator files antitrust lawsuit against Google", ["GOOGL"], ["GOOGL"]),
        ("New order from Nvidia boosts Acme production", ["NVDA", "AAA"], ["NVDA", "AAA"]),
        ("Acme launches data center with Google Cloud", ["AAA", "GOOGL"], ["AAA", "GOOGL"]),
        ("Acme launches on Facebook as Facebook reports an outage", ["META"], ["META"]),
        ("Acme sees attacks around the same time as Google breach", ["AAA", "GOOGL"], ["AAA"]),
        ("After Google's AI breach, Acme reports blocked attacks", ["GOOGL", "AAA"], ["AAA"]),
        ("After Google breach, Google reports customer impact", ["GOOGL"], ["GOOGL"]),
        ("After Google's breach, regulator imposes a $10 million fine", ["GOOGL"], ["GOOGL"]),
        ("Following Google's outage, customers sue the company", ["GOOGL"], ["GOOGL"]),
        ("Google faces probe after breach", ["GOOGL"], ["GOOGL"]),
        ("Researchers report data theft at Google", ["GOOGL"], ["GOOGL"]),
        ("Acme shares news on Instagram", ["AAA", "META"], ["AAA"]),
        ("Acme fue adquirida por Google", ["AAA", "GOOGL"], ["AAA", "GOOGL"]),
        ("Envió un mensaje por Instagram", ["META"], []),
        ("Объявил о разводе по Instagram", ["META"], []),
        ("Конкурент Nvidia отримав нове замовлення", ["NVDA"], []),
        ("Nvidia та Acme уклали угоду", ["NVDA", "AAA"], ["NVDA", "AAA"]),
        ("Поліція знайшла украдені чипи на Nvidia", ["NVDA"], []),
        ("Policija zaplijenila Nvidia čipove na granici", ["NVDA"], []),
        ("Έκλεψαν φορτηγό με τσιπ της Nvidia", ["NVDA"], []),
        ("Nvidia investigates stolen data at its factory", ["NVDA"], ["NVDA"]),
        ("Nvidia reports losses after police seized its chips", ["NVDA"], ["NVDA"]),
        ("Estafa en Instagram roba cuentas mediante una vulnerabilidad", ["META"], ["META"]),
        ("Acme alcança milhões de seguidores no Instagram", ["AAA", "META"], ["AAA"]),
        ("Sur Instagram, Acme présente sa nouvelle campagne", ["AAA", "META"], ["AAA"]),
        ("Facebook, Acme sign strategic licensing agreement", ["META", "AAA"], ["META", "AAA"]),
        ("Usuarios denuncian una caída en Instagram", ["META"], ["META"]),
        ("Ad regulator imposes restrictions on Facebook", ["META"], ["META"]),
        ("Acme y su rival Google firman un contrato", ["AAA", "GOOGL"], ["AAA", "GOOGL"]),
        ("$NVDA issues earnings guidance", ["NVDA"], ["NVDA"]),
        ("Unrelated firm announces earnings", ["NVDA"], []),
    ],
)
def test_attribution_filters_individual_mentions_and_preserves_involved_parties(
    title, tickers, expected
):
    names = {
        "META": ["Meta", "Facebook", "Instagram"],
        "GOOGL": ["Google", "Google Cloud"],
        "NVDA": ["Nvidia"],
        "AAA": ["Acme"],
    }
    members = [
        Company(issuer_id=t, ticker=t, name=aliases[0], news_names=aliases[1:])
        for t, aliases in names.items()
    ]
    row = dict(lead(1, title), tickers=tickers)
    matches = attributed_leads([row], members)
    assert [r["tickers"] for r in matches] == ([expected] if expected else [])
    assert row["tickers"] == tickers
    assert bool(attributed_leads([row], members, target="META")) == ("META" in expected)


def test_leads_prioritize_specific_changes_and_diversity_without_promoting_evidence():
    rows = [
        lead(1, "AAA secures $30 million contract"),
        lead(2, "AAA SECURES  $30 million contract"),
        lead(3, "AAA considers $5 billion acquisition"),
        lead(4, "BBB launches new processor", "BBB"),
        dict(lead(5, "AAA lands $30 million order"), url="https://example.com/2"),
    ]
    ordered = rank_leads(rows)
    assert [r["id"] for r in ordered] == ["5", "4", "1", "3"]
    assert rank_leads(rows[::-1], limit=2) == ordered[:2]
    assert ordered[-1]["tentative"] and ordered[-1]["quantified"]
    assert not any(r["eligible"] for r in rows + ordered)


def test_company_boundaries_and_business_events_with_no_english_trigger():
    company = Company(issuer_id="orion", ticker="OCOR", name="Orion")
    titles = [
        "Orionが新たな工場建設を発表",
        "Orion은 반도체 생산 중단을 발표했다",
        "Gericht weist Klage von Orion ab",
        "Orion obtient une licence de télécommunications",
        "Orion employees lose access to a critical service",
        "SubOrionが新たな工場建設を発表",
        "OrionPlus obtient une licence de télécommunications",
        "Orion公布财报？",
    ]
    entries = [dict(title=t, link=f"https://example.org/{i}") for i, t in enumerate(titles)]
    hits = list(matched_headlines(entries, [company.model_dump()]))
    assert [t for t, _, _ in hits] == titles[:5] + titles[-1:]
    rows = [lead(i, t, symbol) for i, (t, _, (symbol,)) in enumerate(hits)]
    selected = rank_leads(attributed_leads(rows, [company]))
    assert {r["title"] for r in selected} == set(titles[:5])


def test_launch_nouns_and_parent_announcements_keep_the_actual_issuer():
    parent = Company(issuer_id="p", ticker="OCOR", name="Orion Holdings", news_names=["Nova"])
    titles = [
        "Orion launches new Nova permissions",
        "Fuel leak halts launch countdown for Nova",
        "Competitor launches a new app for Nova",
        "Police recover stolen Nova chips in truck",
        "Nova reports a theft at its chip factory",
        "Partner, Orion launch new Nova permissions",
    ]
    rows = [lead(i, title, "OCOR") for i, title in enumerate(titles)]
    assert [r["id"] for r in attributed_leads(rows, [parent])] == ["0", "1", "4", "5"]


def test_multilingual_outage_burst_shares_one_reading_slot_and_preserves_updates():
    from news_agent.v2.importance import reading_shortlist

    company = Company(
        issuer_id="p", ticker="OCOR", name="Orion Holdings", news_names=["Nova", "Vela", "Oriel"]
    )
    rows = [
        lead(i, title, "OCOR")
        for i, title in enumerate(
            [
                "Nova, Vela suffer worldwide outage",
                "Vela et Nova hors service",
                "Vela and Nova recover after outage",
                "Update: Nova and Vela outage affects 300 customers",
                "Nova and Oriel experience an outage",
                "Nova and Vela outage confirmed",
                "Correction: Nova and Vela outage",
                "Vela and Nova suffer an outage",
                "Orion issues a statement after Nova and Vela outage",
            ]
        )
    ]
    rows[5]["revision"] = 2
    rows[7]["observed_at"] += timedelta(hours=7)
    leads = attributed_leads(rows, [company])
    assert len(leads) == len(rows)
    expected = {str(i) for i in range(1, len(rows))}
    assert set(reading_shortlist(leads)) == expected
    assert {row["id"] for row in rank_leads(leads)} == expected


def test_ambiguous_cancellation_and_reminiscence_do_not_count_as_business_corrections():
    rows = [
        lead(1, "AAA recalls 40,000 cars over safety concern"),
        lead(2, "I decided to cancel my AAA subscription"),
        lead(3, "AAA cancels its most popular shows"),
        lead(4, "AAA director recalls the past"),
        lead(5, "Why AAA stock is down today after a competitor reported $8B revenue"),
        lead(6, "AAA reports Q1 2022 earnings"),
        lead(7, "AAA cancels supply agreement"),
        lead(8, "BBB wins major contract and reports record earnings despite problems…"),
    ]
    assert {r["id"] for r in rank_leads(rows)} == {"1", "7"}


def test_b2_uses_prior_day_only_for_repeats_and_ignores_future_rows():
    start = lead(0, "")["observed_at"]
    rows = [
        lead(-1, "AAA secures $5 billion contract"),
        lead(1, "BBB secures $5 billion contract", "BBB"),
        lead(2, "AAA secures $5 billion contract"),
        lead(3, "CCC may secure $5 billion contract", "CCC"),
        lead(61, "DDD wins $10 billion contract", "DDD"),
    ]
    now = start + timedelta(hours=1)
    result = rank_leads_b2(rows, since=start, now=now)
    # Repeating a prior headline costs three points, a tentative action costs two.
    assert [r["id"] for r in result] == ["1", "3", "2"]
    assert result == rank_leads_b2(rows[::-1], since=start, now=now)
    assert rank_leads_b2(rows[1:], since=start, now=now)[0]["id"] == "2"
    assert not any("lead_score" in row for row in rows)
    assert all(not row["eligible"] for row in result)


def test_b2_rewards_distinct_reporting_without_counting_reprints_or_reversals():
    base = dict(lead(0, "AAA wins $10 million contract"), url="https://www.reuters.com/a")
    now = base["observed_at"]

    def points(other):
        rows = rank_leads_b2([base, other], since=now, now=now)
        return next(item["lead_score"] for item in rows if item["id"] == "0")

    story = dict(base, id="1", title="AAA wins $10 million supply contract", url="https://ft.com/a")
    comparison = points(dict(story, url="https://reuters.com/other"))
    assert points(story) == comparison + 1
    assert points(dict(story, title=base["title"] + " - Reuters")) == comparison
    assert points(dict(story, title="AAA denies it wins $10 million contract")) == comparison
    assert points(dict(story, title="AAA wins $11 million contract")) == comparison
    assert points(dict(story, url="https://ft.com.example.org/a")) == comparison


def test_b2_normalizes_official_hosts_and_requires_the_matching_ticker():
    official = dict(lead(1, "INTC announces product launch", "INTC"), url="https://www.intc.com/a")
    other = dict(lead(2, "AAA announces product launch", "AAA"), url="https://intc.com/b")
    rows = rank_leads_b2([official, other], since=official["observed_at"], now=other["observed_at"])
    assert [r["id"] for r in rows] == ["1", "2"]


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


@pytest.mark.parametrize("ranking", ["B", "B2"])
def test_historical_syndication_uses_one_slot_without_hiding_revisions(ranking):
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
        if ranking == "B":
            return rank_leads(items)
        return rank_leads_b2(items, since=old["observed_at"], now=other_company["observed_at"])

    result = select(rows)
    assert {r["id"] for r in result} == {"2", "3", "4", "5", "6"}
    assert result == select(list(reversed(rows)))
    assert all("| " in r["title"] for r in result)
    assert len(rows) == 6


def test_syndicated_prior_day_repeat_penalty_does_not_penalize_a_revision():
    title = "AAA Announces New Chip Factory After Winning A $5 Billion Contract"
    old = lead(-1, title + " | Magic 93.7")
    current = lead(1, title + " | CNBC")
    start = lead(0, "")["observed_at"]
    now = current["observed_at"]
    (repeated,) = rank_leads_b2([old, current], since=start, now=now)
    (revision,) = rank_leads_b2([old, dict(current, revision=2)], since=start, now=now)
    assert revision["lead_score"] == repeated["lead_score"] + 3


def test_b2_keeps_original_reporting_and_distinct_revisions():
    title = "AAA Announces New Chip Factory After Winning A Large Contract"
    original = dict(lead(1, title + " | Reuters"), url="https://reuters.com/story")
    mirror = lead(2, title + " | CNBC")
    revision = dict(lead(0, original["title"]), revision=2)
    selected = rank_leads_b2(
        [mirror, original, revision], since=revision["observed_at"], now=mirror["observed_at"]
    )
    assert {r["id"] for r in selected} == {"1", "0"}
