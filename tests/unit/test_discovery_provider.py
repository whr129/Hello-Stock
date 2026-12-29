import json
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock

import httpx
import pytest

from news_agent.discovery import automatic_approval, provider
from news_agent.discovery.budget import ProviderBudget
from news_agent.discovery.proposal_contracts import GENERATOR, approval_request, generation_request
from news_agent.discovery.provider import Pricing, call_provider

NOW = datetime(2026, 12, 29, tzinfo=UTC)
REQUEST = generation_request({"product": "optical", "allowed_changes": ["orders"]})
PRICE = Pricing(
    GENERATOR,
    "reviewed-eval-v1",
    NOW,
    NOW + timedelta(days=1),
    Decimal("0.4"),
    Decimal("1.6"),
    Decimal("0"),
)
BUDGET = ProviderBudget("evaluation", Decimal("1"), True, "isolated")
RESPONSE = {
    "model": GENERATOR,
    "status": "completed",
    "usage": {"input_tokens": 100, "output_tokens": 20},
    "output": [
        {
            "type": "message",
            "role": "assistant",
            "content": [{"type": "output_text", "text": '{"proposal":null}'}],
        }
    ],
}


class Sessions:
    active = False

    @asynccontextmanager
    async def begin(self):
        assert not self.active
        self.active = True
        try:
            yield self
        finally:
            self.active = False


@pytest.mark.parametrize("status", [200, 307, 429])
async def test_decisions_transport_is_fixed_and_never_follows_or_retries(monkeypatch, status):
    client = httpx.AsyncClient
    calls = []
    packet = approval_request({"product": "optical"})

    def transport(request):
        calls.append(request.url)
        assert request.method == "POST" and json.loads(request.content) == packet.body
        assert request.headers["Authorization"] == "Bearer fictional"
        return httpx.Response(
            status, headers={"Location": "https://untrusted.invalid"}, content=b"{}"
        )

    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(transport), **kw)
    )
    if status == 200:
        assert await automatic_approval._decide("fictional", packet) == b"{}"
    else:
        with pytest.raises(httpx.HTTPStatusError):
            await automatic_approval._decide("fictional", packet)
    assert calls == ["https://api.openai.com/v1/decisions"]
    with pytest.raises(ValueError):
        await automatic_approval._decide("fictional", REQUEST)


@pytest.mark.parametrize("result", ["reserved", "duplicate", "unreconciled", "disabled"])
async def test_provider_commits_before_call_and_never_retries(monkeypatch, result):
    sessions = Sessions()
    reserve = AsyncMock(return_value=result)
    settle = AsyncMock(return_value="settled")
    monkeypatch.setattr(provider, "reserve_provider", reserve)
    monkeypatch.setattr(provider, "settle_provider", settle)

    async def respond(request):
        assert request == REQUEST and not sessions.active
        return json.dumps(RESPONSE).encode()

    transport = AsyncMock(side_effect=respond)
    actual = await call_provider(
        sessions,
        budget=BUDGET,
        worker="evaluation",
        request=REQUEST,
        pricing=PRICE,
        authorize=AsyncMock(return_value="rights-v1"),
        respond=transport,
        clock=lambda: NOW,
    )
    assert transport.await_count == (result == "reserved")
    if result == "reserved":
        assert actual.payload == RESPONSE
        assert settle.await_args.kwargs["actual"] == Decimal("0.000072")
    else:
        assert actual.status == result and actual.payload is None
        settle.assert_not_called()


@pytest.mark.parametrize("failure", ["timeout", "usage", "body", "rights"])
async def test_failed_or_stale_output_preserves_charge_and_returns_no_payload(monkeypatch, failure):
    reserve = AsyncMock(return_value="reserved")
    settle = AsyncMock(return_value="unknown" if failure in {"timeout", "usage"} else "settled")
    monkeypatch.setattr(provider, "reserve_provider", reserve)
    monkeypatch.setattr(provider, "settle_provider", settle)
    answer = dict(RESPONSE)
    if failure == "usage":
        answer["usage"] = {}
    if failure == "body":
        answer["status"] = "incomplete"
    respond = AsyncMock(return_value=json.dumps(answer).encode())
    if failure == "timeout":
        respond.side_effect = TimeoutError
    rights = AsyncMock(side_effect=["rights-v1", "revoked"] if failure == "rights" else None)
    rights.return_value = "rights-v1"
    result = await call_provider(
        Sessions(),
        budget=BUDGET,
        worker="evaluation",
        request=REQUEST,
        pricing=PRICE,
        authorize=rights,
        respond=respond,
        clock=lambda: NOW,
    )
    assert result.payload is None
    assert settle.await_args.kwargs["actual"] == (
        None if failure in {"timeout", "usage"} else Decimal("0.000072")
    )
    assert (
        result.status
        == {
            "timeout": "unknown",
            "usage": "unknown",
            "body": "invalid_response",
            "rights": "stale",
        }[failure]
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"expires_at": NOW},
        {"model": "unexpected"},
        {"policy": "discovery-fixture-v2"},
        {"input_per_million": Decimal("NaN")},
        {"reviewed_at": NOW + timedelta(seconds=1)},
    ],
)
async def test_unreviewed_pricing_cannot_reserve_or_call(changes):
    sessions, transport = Sessions(), AsyncMock()
    with pytest.raises(ValueError, match="Unreviewed"):
        await call_provider(
            sessions,
            budget=BUDGET,
            worker="evaluation",
            request=REQUEST,
            pricing=replace(PRICE, **changes),
            authorize=AsyncMock(return_value="rights"),
            respond=transport,
            clock=lambda: NOW,
        )
    transport.assert_not_called()
    assert not sessions.active


@pytest.mark.parametrize(
    "usage",
    [
        {"input_tokens": -1, "output_tokens": 20},
        {"input_tokens": 100, "output_tokens": -1},
        {"input_tokens": 100, "output_tokens": 20, "input_tokens_details": {"cached_tokens": -1}},
        {
            "input_tokens": 100,
            "output_tokens": 20,
            "input_tokens_details": {"cache_write_tokens": -1},
        },
    ],
)
def test_negative_usage_never_becomes_a_credit(usage):
    with pytest.raises(ValueError, match="Invalid token count"):
        PRICE.cost({**RESPONSE, "usage": usage})


def test_modified_wire_contract_is_not_authorized_by_pricing():
    modified = replace(REQUEST, body={**REQUEST.body, "store": True})
    with pytest.raises(ValueError, match="request contract"):
        PRICE.validate(modified, NOW)


async def test_transport_diagnostics_are_not_exposed_and_liability_remains(monkeypatch):
    monkeypatch.setattr(provider, "reserve_provider", AsyncMock(return_value="reserved"))
    settle = AsyncMock(return_value="unknown")
    monkeypatch.setattr(provider, "settle_provider", settle)
    result = await call_provider(
        Sessions(),
        budget=BUDGET,
        worker="evaluation",
        request=REQUEST,
        pricing=PRICE,
        authorize=AsyncMock(return_value="rights"),
        respond=AsyncMock(side_effect=RuntimeError("PRIVATE TRANSPORT DIAGNOSTIC")),
        clock=lambda: NOW,
    )
    assert result.status == "unknown" and result.payload is None
    assert settle.await_args.kwargs["actual"] is None
