"""Owner-requested company metadata and explicitly labeled discovery hints."""

import re

from sqlalchemy.ext.asyncio import async_sessionmaker

from news_agent.v2.registry import load_registry


async def registry_response(factory: async_sessionmaker, query: str) -> str:
    query = " ".join(query.strip().lstrip("$").split())
    if query and not re.fullmatch(r"[\w .,&+/-]{1,128}", query):
        return "Use /registry, /registry NVDA or /registry memory."
    async with factory() as session:
        registry = await load_registry(session)
    if registry is None:
        return "The company registry is not configured yet."
    if not query:
        official = sorted(c.ticker for c in registry.members if c.official_feed)
        return (
            f"Company registry · {len(registry.members)} companies\n"
            f"Official feeds associated · {len(official)}\n"
            f"Other companies · {len(registry.members) - len(official)}\n"
            f"Official feed tickers · {', '.join(official) or 'None'}\n\n"
            "Use /registry NVDA for a company or /registry memory for discovery hints."
        )
    company = registry.find(query)
    if company is not None:
        return (
            f"{company.ticker} · {company.name}\n"
            f"Industry · {company.industry or 'Unspecified'}\n"
            f"Issuer ID · {company.issuer_id}\n"
            f"Ticker aliases · {', '.join(company.aliases) or 'None'}\n"
            f"News names · {', '.join(company.news_names) or 'None'}\n"
            f"Discovery hints · {', '.join(company.keywords) or 'None'}\n"
            f"Official feed · {company.official_feed or 'None associated'}\n\n"
            "Keywords are discovery hints. Company involvement requires article evidence."
        )
    terms = re.compile(r"(?<!\w)" + re.escape(query) + r"(?!\w)", re.I)
    matches = sorted(
        (
            c
            for c in registry.members
            if any(terms.search(term) for term in [c.industry or "", *c.keywords])
        ),
        key=lambda c: c.ticker,
    )
    if not matches:
        return f"No registry match for {query}. Try a ticker, company name or keyword."
    count = "1 match" if len(matches) == 1 else f"{len(matches)} matches"
    lines = [f"Discovery hints · {query} · {count}"]
    lines.extend(f"{c.ticker} · {c.name}" for c in matches[:10])
    if len(matches) > 10:
        lines.append("Showing the first 10 companies. Use a more specific keyword.")
    lines.append(
        "\nThese matches are research leads. Company involvement requires article evidence."
    )
    return "\n".join(lines)
