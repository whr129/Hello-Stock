"""Bounded Decisions smoke test. Alert routing labels are a proxy, not materiality labels."""

import argparse
import asyncio
import json
from collections import defaultdict
from statistics import mean

from news_agent.alerts.evidence import ArticleEvidence
from news_agent.alerts.openai_decision import OpenAIDecisionClient
from news_agent.evaluation.alerts import ROOT, AlertCase, load_cases
from news_agent.settings import get_settings
from news_agent.v2.models import MarketObservation
from news_agent.v2.scoring import request_reservation, research_payload, validated_materiality

HOLDOUT = ROOT / "tests/evaluation/market_alert_openai_holdout_cases.jsonl"


def case_payload(case: AlertCase) -> dict:
    observations = []
    for index, raw in enumerate(case.state["evidence"][:3], 1):
        row = ArticleEvidence.model_validate(raw)
        observations.append(
            MarketObservation(
                id=index,
                title=row.title,
                excerpt=row.text,
                url=row.url,
                revision=row.revision,
                published_at=row.published_at,
                observed_at=row.first_seen_at,
            )
        )
    return research_payload("news", set(case.tickers), observations)


async def evaluate(live: bool) -> dict:
    cases = load_cases(HOLDOUT, max_cases=24)
    inputs = [case_payload(case) for case in cases]
    reserve = sum(request_reservation(payload, 0) for payload in inputs)
    if reserve > 0.10:
        raise ValueError("Synthetic batch exceeds $0.10 reservation")
    result = {"cases": len(inputs), "live": live, "reserved_usd": float(reserve)}
    if not live:
        return result
    settings = get_settings()
    key = settings.openai_api_key
    if not key:
        raise ValueError("Missing OpenAI credential")
    scores = defaultdict(list)
    cost = 0.0
    async with OpenAIDecisionClient(
        key.get_secret_value() if hasattr(key, "get_secret_value") else str(key)
    ) as client:
        for case, payload in zip(cases, inputs, strict=True):
            if cost + float(request_reservation(payload, 0)) > 0.10:
                raise RuntimeError("Stopped at test budget")
            decision = await client.assess(payload, tickers=())
            score, _ = validated_materiality(decision)
            scores[case.expected_delivery].append(score)
            cost += decision.usage.cost_usd
    result["estimated_usd"] = round(cost, 8)
    result["by_alert_label"] = {
        label: {
            "n": len(values),
            "mean": round(mean(values), 3),
            "at_least_two": sum(v >= 2 for v in values),
        }
        for label, values in scores.items()
    }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    print(json.dumps(asyncio.run(evaluate(parser.parse_args().live)), indent=2))
