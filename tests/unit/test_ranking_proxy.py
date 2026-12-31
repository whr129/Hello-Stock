import json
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
