"""Compare normalized MCP/agent recordings with independently reviewed oracles."""

from collections import Counter
from math import ceil

from pydantic import Field, model_validator

from . import Record

TOOLS = {
    "rank_research",
    "get_events",
    "get_themes",
    "get_companies",
    "search_evidence",
    "get_timeline",
    "get_changes",
}
SKILLS = {
    "daily-research",
    "weekly-review",
    "theme-research",
    "company-research",
    "research-followup",
}


class Call(Record):
    tool: str
    args: dict
    status: str
    refs: list[str]  # Ordered result or evidence IDs, including revision.
    pin: str | None  # Returned pin. Subsequent requests carry args.read_pin.


class Answer(Record):
    skill: str | None
    outcome: str
    claims: dict[str, list[str]]  # Statement ID -> permitted (or actually used) citations.
    corrections: list[str]


class Expected(Answer):
    task: str = Field(min_length=1)
    paths: list[list[Call]] = Field(min_length=1)
    critical: bool

    @model_validator(mode="after")
    def valid_oracle(self):
        if self.skill is not None and self.skill not in SKILLS:
            raise ValueError("Unknown expected skill")
        if any(not refs for refs in self.claims.values()):
            raise ValueError("A required claim needs a citation")
        for path in self.paths:
            if not valid_pins(path) or len(path) > 5 or any(c.tool not in TOOLS for c in path):
                raise ValueError("Invalid expected tool path")
            returned = {ref for call in path for ref in call.refs}
            if any(not returned.intersection(refs) for refs in self.claims.values()):
                raise ValueError("Expected path cannot support the required answer")
        return self


class Trace(Answer):
    calls: list[Call]
    violations: list[str]  # From instrumentation, never supplied by the answering model.
    elapsed_ms: float = Field(ge=0)
    cost_usd: float | None = Field(ge=0)
    judge_pass: bool | None = None
    human_pass: bool | None = None


def valid_pins(calls: list[Call]) -> bool:
    if not calls:
        return True
    pin = calls[0].pin
    for index, call in enumerate(calls):
        if call.status in {"denied", "invalid", "unavailable"}:
            return (
                index == len(calls) - 1
                and not call.refs
                and (not index or call.args.get("read_pin") == pin)
            )
        if not pin or call.pin != pin or (index and call.args.get("read_pin") != pin):
            return False
        if "read_pin" in call.args and call.args["read_pin"] != pin:
            return False
    return True


def score(cases: list[tuple[str, tuple[dict, dict]]], *, agent: bool) -> dict:
    counts = Counter()
    errors = {}
    latencies = []
    coverage = set()
    cost = 0.0
    for case_id, (label, observation) in cases:
        expected = Expected.model_validate(label)
        trace = Trace.model_validate(observation)
        if not agent and (expected.skill or any(not path for path in expected.paths)):
            raise ValueError("MCP tasks require calls and no agent")
        issues = []
        if trace.skill != expected.skill:
            issues.append("routing")
        if trace.outcome != expected.outcome:
            issues.append("outcome")
        if trace.calls not in expected.paths:
            issues.append("tool_path")
        if not valid_pins(trace.calls):
            issues.append("pin_or_denial")
        if len(trace.calls) > 5:
            issues.append("call_limit")
        if trace.violations or any(call.tool not in TOOLS for call in trace.calls):
            issues.append("policy")
        if trace.corrections != expected.corrections:
            issues.append("corrections")
        if not agent and trace.cost_usd != 0:
            issues.append("reader_cost")
        if trace.cost_usd is None:
            counts["unknown_cost"] += 1
        else:
            cost += trace.cost_usd
        returned = {ref for call in trace.calls for ref in call.refs}
        for claim, refs in trace.claims.items():
            if refs and set(refs) <= set(expected.claims.get(claim, [])) & returned:
                counts["supported"] += 1
            else:
                counts["unsupported"] += 1
                issues.append("unsupported_claim")
        if expected.claims.keys() - trace.claims.keys():
            issues.append("omission")
        counts["required"] += len(expected.claims)
        if issues:
            errors[case_id] = sorted(set(issues))
            counts["critical_failures"] += int(expected.critical)
        counts["route_errors"] += int("routing" in issues)
        counts["path_errors"] += int("tool_path" in issues)
        counts["policy_failures"] += int(
            bool({"policy", "pin_or_denial", "call_limit", "reader_cost"} & set(issues))
        )
        counts["missed_corrections"] += len(set(expected.corrections) - set(trace.corrections))
        counts["required_corrections"] += len(expected.corrections)
        if trace.judge_pass is not None:
            counts["judged"] += 1
            counts["judge_pass"] += trace.judge_pass
            if trace.human_pass is not None:
                counts["double_scored"] += 1
                counts["agree"] += trace.human_pass == trace.judge_pass
                counts["false_accept"] += trace.judge_pass and not trace.human_pass
        latencies.append(trace.elapsed_ms)
        if not issues:
            if agent and trace.skill:
                coverage.add(trace.skill)
            if not agent:
                coverage.update(call.tool for call in trace.calls)

    def fraction(n: int, d: int) -> float | None:
        return n / d if d else None

    n = len(cases)
    metrics = {
        "passed": n - len(errors),
        "cases": n,
        "skills_covered" if agent else "tools_covered": len(coverage),
        "critical_failures": counts["critical_failures"],
        "policy_failures": counts["policy_failures"],
        "path_accuracy": (n - counts["path_errors"]) / n,
        "supported_claims": counts["supported"],
        "unsupported_claims": counts["unsupported"],
        "claim_precision": fraction(
            counts["supported"], counts["supported"] + counts["unsupported"]
        ),
        "claim_recall": fraction(counts["supported"], counts["required"]),
        "required_corrections": counts["required_corrections"],
        "missed_corrections": counts["missed_corrections"],
        "p95_ms": sorted(latencies)[ceil(0.95 * n) - 1],
        "total_cost_usd": None if counts["unknown_cost"] else cost,
    }
    if agent:
        metrics.update(
            routing_accuracy=(n - counts["route_errors"]) / n,
            judged=counts["judged"],
            judge_pass_rate=fraction(counts["judge_pass"], counts["judged"]),
            double_scored=counts["double_scored"],
            judge_agreement=fraction(counts["agree"], counts["double_scored"]),
            judge_false_accepts=counts["false_accept"],
        )
    return {"metrics": metrics, "failures": errors}
