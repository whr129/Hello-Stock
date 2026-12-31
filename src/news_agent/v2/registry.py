"""Dated company identities shared by collection and private research."""

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from news_agent.v2.feed_catalog import ISSUER_FEEDS
from news_agent.v2.models import RegistryVersion, UniverseMember
from news_agent.v2.universe import Name, Ticker

DEFAULT_REGISTRY = Path(__file__).with_name("companies.json")


class Company(BaseModel):
    model_config = ConfigDict(extra="forbid")
    issuer_id: Name
    ticker: Ticker
    # The original headline fingerprint includes the exact stored spelling and spacing.
    name: str = Field(pattern=r"\S", max_length=255)
    aliases: list[Ticker] = Field(default_factory=list, max_length=32)
    news_names: list[Name] = Field(default_factory=list, max_length=32)
    industry: Name | None = None
    keywords: list[Name] = Field(default_factory=list, max_length=32)

    @property
    def official_feed(self) -> str | None:
        for ticker in (self.ticker, *self.aliases):
            feed = ISSUER_FEEDS.get(ticker)
            if feed and feed[2] == self.issuer_id:
                return feed[0]
        return None

    @property
    def identifiers(self) -> tuple[str, ...]:
        return self.ticker, *self.aliases, self.name.strip(), *self.news_names


class Registry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    members: list[Company] = Field(min_length=1, max_length=149)

    @model_validator(mode="after")
    def identities(self) -> Self:
        issuers, names = set(), {}
        for company in self.members:
            if company.issuer_id in issuers:
                raise ValueError("Duplicate issuer")
            issuers.add(company.issuer_id)
            if len({company.ticker, *company.aliases}) != 1 + len(company.aliases):
                raise ValueError("Duplicate ticker or alias")
            for name in company.identifiers:
                if names.setdefault(name.casefold(), company.issuer_id) != company.issuer_id:
                    raise ValueError("Ambiguous company name or symbol")
        self.members.sort(key=lambda m: m.issuer_id)
        return self

    def find(self, query: str) -> Company | None:
        term = query.strip().removeprefix("$").casefold()
        return next(
            (m for m in self.members if any(name.casefold() == term for name in m.identifiers)),
            None,
        )

    def manifest(self) -> dict:
        # Only matching fields define the headline scope. Preserve existing receipt hashes.
        members = [m.model_dump(exclude={"industry", "keywords"}) for m in self.members]
        digest = hashlib.sha256(json.dumps(members, sort_keys=True).encode()).hexdigest()
        return {"members": members, "scope_id": digest}


async def load_registry(session: AsyncSession, at: datetime | None = None) -> Registry | None:
    query = select(RegistryVersion.members)
    if at is not None:
        if at.utcoffset() is None:
            raise ValueError("Company lookup requires a timezone")
        query = query.where(RegistryVersion.registered_at <= at)
    rows = await session.scalar(query.order_by(RegistryVersion.id.desc()).limit(1))
    return Registry(members=rows) if rows is not None else None


async def save_registry(session: AsyncSession, registry: Registry) -> None:
    """The caller holds the collection lock through the associated cursor update."""
    if await load_registry(session) != registry:
        session.add(RegistryVersion(members=registry.model_dump()["members"]))
        await session.flush()
        session.info.pop("capture_members", None)


async def capture_members(
    session: AsyncSession, at: datetime
) -> list[Company] | list[UniverseMember]:
    registry = await load_registry(session, at)
    if registry is not None:
        return registry.members
    # Archives and pre-registry installations keep their dated lookup.
    from news_agent.v2.universe import members_as_of

    return await members_as_of(session, at)
