"""Fixed discovery skill catalog and restricted adapter for harness MCP capabilities."""

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from news_agent.harness.config import ExecutionConfig
from news_agent.harness.contracts import CapabilitySpec, ToolCall
from news_agent.harness.executor import Executor
from news_agent.harness.registry import CapabilityRegistry


@dataclass(frozen=True)
class Skill:
    digest: str
    tools: frozenset[str]
    instructions: str = ""


CATALOG = {
    "daily-research": Skill(
        "10dcdd144bf8d90552e776598d8de8ba36689decf9f76ca88af9af29d9464d1c",
        frozenset(("get_changes", "rank_research", "get_events", "search_evidence")),
    ),
    "weekly-review": Skill(
        "0b28345fe0e42b630837987a3476600f84de4635ed2ff43d73d90e825df3e536",
        frozenset(
            ("get_changes", "rank_research", "get_themes", "get_companies", "search_evidence")
        ),
    ),
    "theme-research": Skill(
        "3a516c3ca1faaba58280a12c8f00f38dccd832e4304636f9443973f45a59b93f",
        frozenset(
            ("get_themes", "rank_research", "get_companies", "get_events", "search_evidence")
        ),
    ),
    "company-research": Skill(
        "abc6d3c61b9404784b3e75d16046122e72c60e94a54be39c6875116e87909ca5",
        frozenset(("get_companies", "get_timeline", "get_events", "search_evidence")),
    ),
    "research-followup": Skill(
        "7206a10cd88e66c13b0aeff31a16f14d7b9af71b6e85ccbb9da7157e8f8c42a5",
        frozenset(("search_evidence", "get_changes", "get_timeline")),
    ),
}


def load_skill(name: str, *, root: Path | None = None) -> Skill:
    if name not in CATALOG:
        raise ValueError("unknown discovery skill")
    skill = CATALOG[name]
    directory = root or Path(__file__).resolve().parents[3] / "skills"
    raw = (directory / name / "SKILL.md").read_bytes()
    if hashlib.sha256(raw).hexdigest() != skill.digest:
        raise ValueError("discovery skill digest mismatch")
    declared = set(re.findall(r"`((?:get|rank|search)_\w+)`", raw.decode()))
    if declared != skill.tools:
        raise ValueError("discovery skill tools do not match policy")
    return Skill(skill.digest, skill.tools, raw.decode())


def harness_reader(name: str, principal: str, specs: list[CapabilitySpec]):
    """Build one read-only profile per request from MCPAdapter.capabilities()."""
    allowed = {"mcp.discovery." + tool for tool in load_skill(name).tools}
    selected = [spec for spec in specs if spec.id in allowed]
    if {spec.id for spec in selected} != allowed or any(
        s.kind != "mcp" or s.effect != "read" or s.max_attempts != 1 for s in selected
    ):
        raise ValueError("invalid discovery capabilities")
    registry = CapabilityRegistry()
    registry.register_many(selected)
    executor = Executor(registry, limits=ExecutionConfig(max_calls_per_run=5))
    ctx = executor.context(principal=principal, allowed_capabilities=allowed).model_copy(
        update={"allowed_effects": frozenset({"read"})}
    )

    async def read(tool: str, args: dict[str, Any]) -> dict[str, Any]:
        result = await executor.execute(
            ToolCall(
                id=str(ctx.budget.calls), capability_id="mcp.discovery." + tool, arguments=args
            ),
            ctx,
        )
        if not result.ok or not isinstance(result.data, dict):
            # The generic adapter cannot distinguish authorization from transport errors.
            return {"status": "denied" if result.status == "denied" else "unavailable"}
        return result.data.get("structured_content") or {"status": "unavailable"}

    return read


def period(skill: str, now: datetime, zone: str) -> tuple[datetime, datetime]:
    """Return a local day or trailing seven local dates, preserving DST transitions."""
    if now.utcoffset() is None:
        raise ValueError("need an aware cutoff")
    local = now.astimezone(ZoneInfo(zone))
    days = 6 if skill == "weekly-review" else 0
    start = local.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days)
    return start, local


if __name__ == "__main__":
    for key in CATALOG:
        load_skill(key)
