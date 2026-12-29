"""Explicit identifiers retain exact evidence without inventing event identity."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from news_agent.discovery.coverage import Policy
from news_agent.discovery.runtime import _document
from news_agent.discovery.writer import Document
from news_agent.v2.pilot_sources import ISSUER_FEEDS


def admission(body: str, **metadata):
    feed, path, issuer = ISSUER_FEEDS["AMD"]
    at = datetime(2026, 12, 29, tzinfo=UTC)
    policy = Policy(
        source=feed,
        issuer=issuer,
        publisher="Fictional fixture",
        host="ir.amd.com",
        path=path,
        rights_ref="fixture-only",
        valid_from=at - timedelta(days=1),
        expires=at + timedelta(days=1),
        uses={"fetch", "store", "index", "quote"},
        quote_limit=250,
    )
    url = "https://ir.amd.com" + path + "1001/fixture"
    row = SimpleNamespace(
        id=1,
        url=url,
        provider_key=url,
        origin=policy.host,
        excerpt=body,
        published_at=at,
        observed_at=at,
        metadata_json={
            "release_id": url,
            "issuer_id": issuer,
            "issuer_ticker": "AMD",
            "event_type": "issuer_release",
            "historical_partial": False,
            "partial_history": False,
            **metadata,
        },
    )
    return _document(row, "AMD", policy, "optical", at)


@pytest.mark.parametrize(
    "label",
    [
        "order #ZX-123",
        "order # ZX-123",
        "order ID ZX-123",
        "order ID: ZX-123",
        "ORDER ID : ZX-123",
        "order number ZX-123",
        "contract number ZX-123",
    ],
)
def test_explicit_identifier_forms_keep_identity_and_original_passage(label):
    body = f"The optical {label} was awarded for Q1 2027."
    result = admission(body)
    assert isinstance(result, Document)
    assert result.commitment == "ZX-123" and result.body == body
    assert result.published_at == result.observed_at
    reversed_body = body.replace("awarded", "withdrawn")
    reversal = admission(reversed_body)
    assert isinstance(reversal, Document)
    assert reversal.commitment == result.commitment and reversal.body == reversed_body


@pytest.mark.parametrize(
    "body",
    [
        "The optical order ZX-123 was awarded for Q1 2027.",
        "The optical order IDZX-123 was awarded for Q1 2027.",
        "The optical order ID: ZX-123/ABC was awarded for Q1 2027.",
        "The optical order number ZX-123_ABC was awarded for Q1 2027.",
        "The optical order ID: ZX-123 might be awarded for Q1 2027.",
        "The optical order number ZX-123 was not awarded for Q1 2027.",
        "The optical order # ZX-123 was awarded, pending approval, for Q1 2027.",
        "The optical order ID: ZX-123 was awarded.",
        "The optical order ID:\nZX-123 was awarded for Q1 2027.",
        "The optical order ID: ZX-123 and order number ZX-124 were awarded for Q1 2027.",
        "Order number ZX-123. The optical orders were awarded for Q1 2027.",
        "The optical order ID: ZX-123 was awarded for Q1 2027. "
        "The optical order number ZX-123 was withdrawn for Q1 2027.",
    ],
)
def test_identifier_variants_do_not_admit_ambiguous_or_unsupported_claims(body):
    assert admission(body) == "unresolved"


@pytest.mark.parametrize(
    "metadata",
    [{"issuer_id": "wrong"}, {"partial_history": True}, {"publication_time_recovered": True}],
)
def test_supported_identifier_does_not_override_source_identity_or_history(metadata):
    assert (
        admission("The optical order ID: ZX-123 was awarded for Q1 2027.", **metadata) == "excluded"
    )
