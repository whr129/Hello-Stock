import json
import math
import sys
from unittest.mock import Mock

import pytest

from news_agent.alerts.decision import JevClient
from news_agent.evaluation import ranking_proxy as proxy


def test_offline_command_compares_all_cases_in_disjoint_groups(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["ranking_proxy"])
    provider = Mock(side_effect=AssertionError("The archive must be sufficient"))
    monkeypatch.setattr(JevClient, "__init__", provider)
    proxy.main()
    report = json.loads(capsys.readouterr().out)
    provider.assert_not_called()
    assert not list(tmp_path.iterdir())
    assert report["offline"] and report["group_size"] == 6
    assert report["model"] == "typesafe/jev-1.14-20261014"
    assert report["prompt_version"] == "market-alert-v2"
    development = report["splits"]["development"]
    holdout = report["splits"]["holdout"]
    for split, groups, urgent, ceiling in ((development, 6, 12, 8), (holdout, 4, 8, 5)):
        assert split["cases"] == 6 * groups
        assert split["groups"] == split["ndcg_groups"] == groups
        assert split["useful"] == 4 * groups and split["urgent"] == urgent
        assert split["max_urgent_caught_at_2"] == ceiling
        assert set(split["strategies"]) == set(proxy.STRATEGIES)
        for result in split["strategies"].values():
            assert result["urgent_caught_at_2"] <= ceiling
            assert result["urgent_caught_at_2"] + result["urgent_misses_at_2"] == urgent
            assert len(set(result["missed_urgent_ids"])) == result["urgent_misses_at_2"]
    expected = development["strategies"]["expected_level"]
    assert expected["precision_at_1"] == 5 / 6
    assert expected["precision_at_2"] == 11 / 12
    assert expected["ndcg_at_2"] == pytest.approx(0.9384882923)
    assert holdout["earnings_title_cases"] == 0
    assert holdout["strategies"]["expected_level"]["urgent_caught_at_2"] == 5
    assert holdout["strategies"]["p2_plus_p3"]["precision_at_2"] == 6 / 8


def _examples():
    filename, stamp, _ = proxy.SPLITS["development"]
    fixtures = proxy.ROOT / "tests/evaluation" / filename
    archive = proxy.ROOT / "reports/eval" / f"market_alert_eval_{stamp}.jsonl"
    return tuple(
        [json.loads(line) for line in path.read_text().splitlines()[:6]]
        for path in (fixtures, archive)
    )


def _load(tmp_path, fixtures, records):
    cases = tmp_path / "cases.jsonl"
    archive = tmp_path / "results.jsonl"
    cases.write_text("\n".join(map(json.dumps, fixtures)))
    archive.write_text("\n".join(map(json.dumps, records)))
    return proxy.load_slots(cases, archive, 6)


def test_archive_join_uses_case_id_and_recomputes_independently_rounded_scores(tmp_path):
    cases, records = _examples()
    slots = _load(tmp_path, cases, records[::-1])
    row = next(s for s in slots if s.case_id == "bankruptcy_primary")
    assert row.scores["expected_level"] == 2.78  # Archived provider score is 2.77.
    assert row.scores["p2_plus_p3"] == 0.98
    assert proxy.summarize(slots) == proxy.summarize(_load(tmp_path, cases[::-1], records))


@pytest.mark.parametrize(
    "change",
    [
        lambda cases, rows: cases[0].update(synthetic=False),
        lambda cases, rows: cases[0]["state"]["evidence"][0].update(text="Changed excerpt"),
        lambda cases, rows: rows.pop(),
        lambda cases, rows: rows[0].update(id=rows[1]["id"]),
        lambda cases, rows: rows[0].update(id="unmatched"),
        lambda cases, rows: rows[0].update(expected_delivery="ignore"),
        lambda cases, rows: rows[0].update(expected_sentiments={}),
        lambda cases, rows: rows[0]["decision"].update(prompt_version="different"),
        lambda cases, rows: rows[0]["decision"].update(model="different"),
        lambda cases, rows: rows[0]["decision"]["probabilities"]["materiality"].pop("0"),
        lambda cases, rows: rows[0]["decision"]["probabilities"]["materiality"].update({"0": -1}),
    ],
)
def test_mismatched_or_invalid_archive_is_rejected_without_dropping_cases(tmp_path, change):
    cases, records = _examples()
    change(cases, records)
    with pytest.raises(ValueError):
        _load(tmp_path, cases, records)


def test_incomplete_probability_mass_rejected_even_if_both_archived_copies_match(tmp_path):
    cases, records = _examples()
    records[0]["decision"]["probabilities"]["materiality"]["0"] = 0
    records[0]["provider_response"]["answers"]["materiality"]["probabilities"]["0"] = 0
    with pytest.raises(ValueError, match="probability mass"):
        _load(tmp_path, cases, records)


def test_split_overlap_is_rejected(monkeypatch):
    monkeypatch.setitem(proxy.SPLITS, "holdout", proxy.SPLITS["development"])
    with pytest.raises(ValueError, match="overlap"):
        proxy.benchmark()


def test_digest_ties_and_zero_relevance_groups_preserve_denominators():
    slots = [
        proxy.Slot(str(i), f"{i:02}", dict.fromkeys(proxy.STRATEGIES, 0), i == 1, i == 1)
        for i in reversed(range(12))
    ]
    summary = proxy.summarize(slots)
    assert summary["groups"] == 2 and summary["ndcg_groups"] == 1
    result = summary["strategies"]["expected_level"]
    assert result["precision_at_1"] == 0 and result["precision_at_2"] == 1 / 4
    assert result["ndcg_at_2"] == pytest.approx(1 / math.log2(3))
    assert result["urgent_caught_at_2"] == 1 and not result["missed_urgent_ids"]
    assert proxy.summarize(slots[:6])["strategies"]["primary_source"]["ndcg_at_2"] is None
    with pytest.raises(ValueError, match="complete groups"):
        proxy.summarize(slots[:5])


def test_sensitivity_matches_exhaustive_selection_and_averages_ties():
    from itertools import combinations

    slots = [
        proxy.Slot(str(i), str(i), {"rank": i, "tied": 0}, i in (1, 3, 7), False)
        for i in range(9)
    ]
    groups = list(combinations(slots, 6))
    expected = sum(s.useful for group in groups for s in group[-2:]) / (2 * len(groups))
    assert proxy.sensitivity(slots, "rank") == pytest.approx(expected)
    assert proxy.sensitivity(slots, "tied") == pytest.approx(3 / 9)
