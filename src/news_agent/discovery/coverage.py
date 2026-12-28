"""Dated company and source admission, independent of evaluation membership."""

from collections import Counter
from datetime import datetime
from typing import Literal, Self
from urllib.parse import unquote, urlsplit

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, model_validator

Use = Literal["fetch", "store", "index", "embed", "model", "quote", "export"]


class Contract(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, str_strip_whitespace=True, str_min_length=1
    )


class Company(Contract):
    issuer: str
    ticker: str = Field(pattern=r"^[A-Z][A-Z0-9.-]{0,14}$")
    aliases: tuple[str, ...] = ()
    name: str
    role: str
    industry: str
    exchange: Literal["NASDAQ", "NYSE"]
    domicile: Literal["US"]
    operating: Literal[True]
    status: Literal["verified", "discovery_only"]
    parent: str | None = None


class Policy(Contract):
    source: str
    publisher: str
    issuer: str | None = None
    host: str = Field(pattern=r"^[a-z0-9.-]+\.[a-z]+$")
    path: str = Field(pattern=r"^/[^?#]*/$|^/$")
    rights_ref: str
    valid_from: AwareDatetime
    expires: AwareDatetime
    uses: frozenset[Use]
    quote_limit: int = Field(ge=0, le=2000)
    enabled: StrictBool = True

    @model_validator(mode="after")
    def dates(self) -> Self:
        if self.valid_from >= self.expires:
            raise ValueError("empty permission interval")
        return self

    def allows(self, at: datetime, *uses: Use) -> bool:
        return (
            self.enabled
            and self.valid_from <= at < self.expires
            and set(uses) <= self.uses
            and ("quote" not in uses or self.quote_limit > 0)
        )

    def admits(self, url: str, at: datetime) -> bool:
        return self.allows(at, "fetch", "store") and matches_source_url(url, self.host, self.path)


def matches_source_url(url: str, host: str, prefix: str) -> bool:
    """Apply the same URL rules at admission and when rechecking stored evidence."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    path = unquote(parts.path)
    return (
        parts.scheme == "https"
        and parts.netloc == host
        and path.startswith(prefix)
        and ".." not in path.split("/")
        and "\\" not in path
        and "%" not in path
        and not parts.query
        and not parts.fragment
    )


class Roster(Contract):
    version: str
    effective: AwareDatetime
    companies: tuple[Company, ...] = Field(min_length=1, max_length=149)
    sources: tuple[Policy, ...]

    @model_validator(mode="after")
    def identities(self) -> Self:
        symbols = set()
        owners = set()
        for c in self.companies:
            if c.issuer in owners:
                raise ValueError("one membership per issuer")
            owners.add(c.issuer)
            for alias in (c.ticker, *c.aliases):
                if alias.casefold() in symbols:
                    raise ValueError("ambiguous ticker or alias")
                symbols.add(alias.casefold())
        if len({p.source for p in self.sources}) != len(self.sources):
            raise ValueError("duplicate source")
        primary = set()
        for p in self.sources:
            if not p.issuer:
                continue
            if p.issuer not in owners:
                raise ValueError("unknown issuer")
            if p.allows(self.effective, "fetch", "store", "quote"):
                primary.add(p.issuer)
        if primary != {c.issuer for c in self.companies if c.status == "verified"}:
            raise ValueError("verified membership requires reviewed primary rights")
        return self

    def audit(self, at: datetime, clean: set[str], *, optical: bool = False) -> dict:
        if at < self.effective:
            raise ValueError("roster not yet effective")
        current = {
            p.issuer
            for p in self.sources
            if p.issuer and p.source in clean and p.allows(at, "fetch", "store", "quote")
        }
        reasons = {
            c.issuer: (
                "no verified source" if c.status == "discovery_only" else "incomplete or expired"
            )
            for c in self.companies
            if c.issuer not in current
        }
        if optical and (
            not 12 <= len(self.companies) <= 20
            or len({c.exchange for c in self.companies}) != 2
            or len({c.role for c in self.companies}) < 2
        ):
            raise ValueError("optical sample needs 12–20 names, two exchanges and multiple roles")
        parents = {c.parent or c.issuer for c in self.companies if c.issuer in current}
        return dict(
            version=self.version,
            screened=len(self.companies),
            membership=dict(Counter(c.status for c in self.companies)),
            checked=len(current),
            gaps=reasons,
            three_possible=len(parents) >= 3,
        )
