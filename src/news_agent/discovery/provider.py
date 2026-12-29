"""Explicitly configured provider boundary. No credentials or runtime activation."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from news_agent.alerts.openai_decision import _usage
from news_agent.discovery.budget import (
    Attempt,
    Environment,
    ProviderBudget,
    reserve_provider,
    settle_provider,
)
from news_agent.discovery.proposal_contracts import (
    Request,
    approval_request,
    decode,
    generation_request,
    parse_proposal,
    parse_vote,
)
from news_agent.v2.scoring import input_digest


@dataclass(frozen=True)
class Pricing:
    model: str
    policy: str
    reviewed_at: datetime
    expires_at: datetime
    input_per_million: Decimal
    output_per_million: Decimal
    cache_write_per_million: Decimal

    def validate(self, request: Request, now: datetime) -> None:
        if (
            any(t.utcoffset() is None for t in (now, self.reviewed_at, self.expires_at))
            or not self.reviewed_at <= now < self.expires_at
            or not self.policy.strip()
            or self.policy.startswith("discovery-fixture")
            or self.model != request.body.get("model")
            or request.path not in {"/v1/responses", "/v1/decisions"}
            or any(
                not v.is_finite() or v < 0
                for v in (
                    self.input_per_million,
                    self.output_per_million,
                    self.cache_write_per_million,
                )
            )
            or self.input_per_million <= 0
        ):
            raise ValueError("Unreviewed provider request or pricing")
        state = decode(request.body["input"])
        builder = generation_request if request.path == "/v1/responses" else approval_request
        if builder(state) != request:
            raise ValueError("Unreviewed provider request contract")

    def attempt(self, request: Request, permissions: str) -> Attempt:
        inputs = len(json.dumps(request.body, allow_nan=False).encode()) + 2048
        if request.path == "/v1/decisions":
            questions = request.body.get("questions")
            if not isinstance(questions, list) or len(questions) != 3:
                raise ValueError("Invalid approval questions")
            inputs *= len(questions)
            outputs = 262144
        else:
            outputs = request.body.get("max_output_tokens")
            if type(outputs) is not int or not 0 < outputs <= 2048:
                raise ValueError("Unbounded generation")
        maximum = (
            inputs * (self.input_per_million + self.cache_write_per_million)
            + outputs * self.output_per_million
        ) / 10**6
        return Attempt(
            "proposal" if request.path == "/v1/responses" else "approval",
            input_digest({"path": request.path, "body": request.body}),
            permissions,
            self.model,
            self.policy,
            maximum,
        )

    def cost(self, payload: dict) -> Decimal:
        usage = _usage(payload.get("usage"))
        if payload.get("model") != self.model or usage.input_tokens <= 0:
            raise ValueError("Missing model or usage")
        details = payload["usage"].get("input_tokens_details") or {}
        charge = (
            usage.input_tokens * self.input_per_million
            + usage.output_tokens * self.output_per_million
            + details.get("cache_write_tokens", 0) * self.cache_write_per_million
        ) / 10**6
        if not charge.is_finite() or charge > Decimal("99999999.99999999"):
            raise ValueError("Unrepresentable charge")
        return charge


@dataclass(frozen=True)
class ProviderResult:
    status: str
    payload: dict | None = None


async def call_provider(
    sessions: async_sessionmaker[AsyncSession],
    *,
    budget: ProviderBudget,
    worker: Environment,
    request: Request,
    pricing: Pricing,
    authorize: Callable[[AsyncSession], Awaitable[str | None]],
    respond: Callable[[Request], Awaitable[bytes]],
    clock: Callable[[], datetime],
) -> ProviderResult:
    """Authorize returns the current evidence, rights and owner-state digest or None.

    The trusted caller must build the bounded request from that same evidence and
    recheck it again when publishing. The injected transport must not retry calls.
    """
    now = clock()
    pricing.validate(request, now)
    async with sessions.begin() as session:
        permissions = await authorize(session)
        if not permissions:
            return ProviderResult("denied")
        attempt = pricing.attempt(request, permissions)
        status = await reserve_provider(session, budget, attempt, worker=worker, now=now)
        if status != "reserved":
            return ProviderResult(status)

    payload, actual, valid = None, None, False
    try:
        async with asyncio.timeout(15):
            payload = decode(await respond(request))
        actual = pricing.cost(payload)
        if request.path == "/v1/decisions":
            parse_vote(payload)
        else:
            state = decode(request.body["input"])
            parse_proposal(payload, state["product"], tuple(state["allowed_changes"]))
        valid = True
    except Exception:
        # Transport exceptions may contain credentials or private response bodies.
        pass
    finally:
        async with sessions.begin() as session:
            status = await settle_provider(session, budget, attempt, actual=actual)
    if status != "settled" or not valid:
        return ProviderResult(status if status != "settled" else "invalid_response")
    async with sessions.begin() as session:
        at = clock()
        if at < now or await authorize(session) != permissions:
            return ProviderResult("stale")
        pricing.validate(request, at)
    return ProviderResult("settled", payload)
