"""R0 frozen V2 output and coverage controls, without providers."""

import hashlib
import json
from pathlib import Path

from news_agent.evaluation.v2_replies import run_suite
from news_agent.v2.ranking import ranked_companies

PACK = Path(__file__).parents[1] / "evaluation/discovery/optical"
MANIFEST = json.loads((PACK / "manifest.json").read_text())


async def test_frozen_v2_outputs():
    for name, digest in MANIFEST["files"].items():
        assert hashlib.sha256((PACK / name).read_bytes()).hexdigest() == digest
    six = json.loads((PACK / "six.json").read_text())
    result = ranked_companies(
        six["members"], six["events"], checked_ids={m["issuer_id"] for m in six["members"]}
    )
    assert json.dumps(result, sort_keys=True) == json.dumps(six["expected"], sort_keys=True)
    cases = (await run_suite())["cases"]
    assert (
        hashlib.sha256(
            json.dumps(cases, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        == MANIFEST["v2_replies"]
    )
