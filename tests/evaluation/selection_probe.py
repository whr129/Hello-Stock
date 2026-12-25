"""Exercise every placement of two qualifying issuer releases among six unscored items."""

import json
from itertools import combinations

from news_agent.v2.projection import SCORE_VERSION, aggregate_companies


def probe() -> dict:
    members = [{"issuer_id": str(i), "industry": "Test"} for i in range(6)]
    hits, first, trials = 0, 0, 0
    for qualified in combinations(range(6), 2):
        events = [
            {
                "event_id": i + 1,
                "issuer_ids": [str(i)],
                "status": "active",
                "review_eligible": i in qualified,
                "materiality": None,
                "known_timestamp": i,
                "independent_sources": 1,
            }
            for i in range(6)
        ]
        _, industries = aggregate_companies(members, events, checked_ids=set())
        selected = industries[0]["companies"][:2]
        assert len(selected) == 2 and all(c["materiality"] is None for c in selected)
        first += int(selected[0]["issuer_id"]) in qualified
        hits += sum(int(c["issuer_id"]) in qualified for c in selected)
        trials += 1
    return {
        "version": SCORE_VERSION,
        "arrangements": trials,
        "eligible_first": first,
        "eligible_slots": hits,
        "slots": 2 * trials,
    }


if __name__ == "__main__":
    print(json.dumps(probe()))
