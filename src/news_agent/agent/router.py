import re
from dataclasses import dataclass

from news_agent.app.state import AgentName, Capability, Intent

COMMAND_INTENTS: dict[str, Intent] = {
    "/sources": "sources",
    "/addsource": "addsource",
    "/removesource": "removesource",
    "/sourceconfig": "sourceconfig",
    "/sourcefields": "sourcefields",
    "/sourcetest": "sourcetest",
    "/sourcepack": "sourcepack",
    "/refresh": "refresh",
    "/memory": "memory",
    "/forget": "forget",
    "/resetmemory": "resetmemory",
    "/resources": "resources",
    "/runtime": "runtime",
    "/job": "job",
    "/refreshreport": "refreshreport",
    "/trace": "trace",
    "/step": "step",
    "/alerts": "alerts",
    "/research": "research",
    "/candidates": "candidates",
    "/signals": "signals",
    "/researchstatus": "researchstatus",
    "/sourcehealth": "sourcehealth",
    "/skills": "skills",
    "/help": "help",
    "/start": "help",
}

CASHTAG_PATTERN = re.compile(r"\$([A-Za-z]{1,5})(?:\b|$)")
UPPERCASE_TICKER_PATTERN = re.compile(r"\b([A-Z]{1,5})\b")
DIRECT_TICKER_PATTERN = re.compile(r"\b(?:for|of)\s+\$?([A-Za-z]{1,5})(?:\b|$)")
NON_TICKER_WORDS = {
    "A",
    "AI",
    "CEO",
    "CFO",
    "CPA",
    "ETF",
    "FOR",
    "GDP",
    "HBM",
    "I",
    "IPO",
    "LLC",
    "MARKET",
    "PRICE",
    "QUOTE",
    "SEC",
    "STOCK",
    "THE",
    "THIS",
    "USA",
    "V",
}


@dataclass(frozen=True)
class RouteDecision:
    agents: tuple[AgentName, ...]
    capabilities: tuple[Capability, ...]
    fallback_response: str | None = None


def help_response() -> str:
    return (
        "I can help with market-impact research, source management, "
        "runtime inspection, memory, and general web lookups. "
        "Try /skills for the full command list, or ask a general question directly."
    )


def skills_response(*, private_research: bool = False) -> str:
    research = (
        "Research: /research, /company <ticker>, /weekly, /themes, /status, /sourcehealth\n"
        if private_research
        else "Research: /research, /candidates, /signals <ticker>, /researchstatus, /sourcehealth\n"
    )
    return (
        "Commands:\n"
        "\n"
        f"{research}"
        "V2 (when enabled): /changes, /timeline <ticker> [ticker], /themes\n"
        "\n"
        "Sources: /sources, /addsource <provider> <target>, /sourceconfig <id> <key> <value>, "
        "/sourcefields <id> <field> <value>, /sourcetest <id>, /removesource <id>\n"
        "Source packs: /sourcepack [category]\n"
        "\n"
        "Pipelines: /refresh [market_prices|breaking_resources|daily_resources|all]\n"
        "Aliases: /refresh prices, /refresh breaking, /refresh daily\n"
        "\n"
        "Runtime: /runtime, /job <run-id>, /refreshreport [run-id], "
        "/trace <run-id>, /step <run-id> <step-name>, /alerts\n"
        "\n"
        "Memory: /memory, /forget <memory-id>, /resetmemory, /resources\n"
        "\n"
        "Help: /help, /skills"
    )


def parse_message(text: str) -> tuple[str, list[str], Intent]:
    parts = text.strip().split()
    if not parts:
        return "", [], "unknown"

    command = parts[0].lower()
    args = parts[1:]
    if command.startswith("/"):
        return command, args, COMMAND_INTENTS.get(command, "unknown")

    return "", [], "general_chat"


def route_request(
    intent: Intent,
    message_text: str = "",
    command: str = "",
    args: list[str] | None = None,
) -> RouteDecision:
    del command, args
    if intent in {
        "sources",
        "addsource",
        "removesource",
        "sourceconfig",
        "sourcefields",
        "sourcetest",
        "sourcepack",
    }:
        return RouteDecision(agents=("news",), capabilities=("source_admin",))
    if intent == "refresh":
        return RouteDecision(agents=("news",), capabilities=("scheduler_admin",))
    if intent in {"memory", "forget", "resetmemory"}:
        return RouteDecision(agents=("news",), capabilities=("memory_admin",))
    if intent == "resources":
        return RouteDecision(agents=("news",), capabilities=("resource_inventory",))
    if intent in {"runtime", "job", "refreshreport", "trace", "step"}:
        return RouteDecision(agents=("runtime",), capabilities=("runtime_inspection",))
    if intent == "alerts":
        return RouteDecision(agents=("runtime",), capabilities=("runtime_alerts",))
    if intent in {"research", "candidates", "signals", "researchstatus", "sourcehealth"}:
        return RouteDecision(agents=("research",), capabilities=("market_research",))
    if intent == "skills":
        return RouteDecision(agents=("news",), capabilities=("skills",))
    if intent == "help":
        return RouteDecision(agents=("news",), capabilities=("help",))
    if intent == "general_chat":
        if _looks_like_runtime_query(message_text):
            return RouteDecision(agents=("runtime",), capabilities=("runtime_inspection",))
        return RouteDecision(agents=(), capabilities=("general_search",))
    return RouteDecision(agents=(), capabilities=(), fallback_response=help_response())


def extract_stock_symbols(
    text: str,
    *,
    blocked_words: set[str] | None = None,
) -> list[str]:
    blocked = NON_TICKER_WORDS | {
        item.strip().upper() for item in (blocked_words or set()) if item.strip()
    }
    symbols = [
        match.group(1).upper()
        for match in CASHTAG_PATTERN.finditer(text)
        if _looks_like_ticker(match.group(1), blocked)
    ]
    symbols.extend(
        match.group(1).upper()
        for match in UPPERCASE_TICKER_PATTERN.finditer(text)
        if _looks_like_ticker(match.group(1), blocked)
    )
    symbols.extend(
        match.group(1).upper()
        for match in DIRECT_TICKER_PATTERN.finditer(text)
        if _looks_like_ticker(match.group(1), blocked)
    )
    return sorted(dict.fromkeys(symbols))


def _looks_like_ticker(value: str, blocked_words: set[str]) -> bool:
    normalized = value.upper()
    return bool(
        normalized.isalpha()
        and 1 <= len(normalized) <= 5
        and normalized not in blocked_words
    )


def _looks_like_runtime_query(message_text: str) -> bool:
    lowered = message_text.lower()
    if any(
        phrase in lowered
        for phrase in (
            "last refresh",
            "refresh report",
            "during refresh",
            "calling history",
            "call history",
            "debug",
            "which step",
            "runtime",
            "trace",
            "alert",
            "failed source",
        )
    ):
        return True
    return "refresh" in lowered and any(
        term in lowered for term in ("latest", "failed", "failure", "error")
    )
