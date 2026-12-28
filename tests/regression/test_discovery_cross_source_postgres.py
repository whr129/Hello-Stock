"""Synthetic capture diagnostics across two reviewed publishers for one issuer."""

import pytest
from sqlalchemy import Connection, func, select
from test_alert_storage_postgres import URL
from test_discovery_walkthrough_postgres import PACK, conn, day, document  # noqa: F401

from news_agent.discovery import models as db
from news_agent.discovery.coverage import Policy, Roster
from news_agent.discovery.publication import prepare, revoke
from news_agent.discovery.writer import Document, RecordedVector, capture, fingerprint, register

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL fixture required")
TEXT = ["fetch", "store", "index", "quote"]
VECTOR = RecordedVector("fixture", day(9), (1.0,) + (0.0,) * 1535)


def _enroll(connection: Connection, n: int) -> None:
    sources = [
        Policy(
            source=source,
            issuer=issuer,
            publisher=f"Fictional {source}",
            host=f"{source.lower()}.invalid",
            path="/releases/",
            rights_ref="fixture",
            valid_from=day(1),
            expires=day(31),
            uses=[*TEXT, "embed", "model"],
            quote_limit=250,
        )
        for source, issuer in (("A", "A"), ("B", "B"), ("other", "B"), ("news", None))
    ]
    roster = Roster(
        version=f"review-{n}",
        effective=day(n),
        companies=[c for c in PACK["companies"] if c["issuer"] in {"A", "B"}],
        sources=sources,
    )
    register(connection, roster, day(n))


def _article(source: str, order: str, **changes) -> Document:
    return document(1).model_copy(
        update=dict(
            provider_key=order,
            commitment=order,
            url=f"https://{source.lower()}.invalid/releases/{order}",
            **changes,
        )
    )


@pytest.fixture
def original(conn: Connection) -> tuple[Connection, int, str]:  # noqa: F811
    _enroll(conn, 2)
    doc = document(1)
    gen, statuses = capture(
        conn,
        "B",
        [doc],
        now=day(9),
        start=day(8),
        shadow=[],
        embeddings={fingerprint(doc.body): VECTOR},
    )
    assert statuses == ["admitted"]
    return conn, gen, conn.scalar(select(db.events.c.id))


def test_cross_source_copies_paraphrase_and_distinct_order(original) -> None:
    connection, _, anchor = original
    copies = [
        _article("other", "B1").model_copy(update={"provider_key": f"copy-{i}"}) for i in range(10)
    ]
    wording = "A manufacturer was awarded optical equipment worth $12m in Q2 2026."
    separate = _article("other", "B2", body=wording, origin="other")
    independent = _article("other", "B1", body=wording, origin="other")
    packet = [*copies, separate, independent]
    events = select(db.events).order_by(db.events.c.id)
    with connection.begin_nested() as baseline:
        _, expected = capture(connection, "other", packet, now=day(10), start=day(9))
        history = connection.execute(events).all()
        baseline.rollback()
    diagnostics = []
    _, statuses = capture(
        connection,
        "other",
        packet,
        now=day(10),
        start=day(9),
        shadow=diagnostics,
        embeddings={fingerprint(wording): VECTOR},
    )
    assert connection.execute(events).all() == history
    assert statuses == expected == ["reprint"] * 10 + ["admitted", "admitted"]
    assert len(diagnostics) == 12
    assert all(d.match.kind == "copy" and d.match.key == anchor for d in diagnostics[:10])
    distinct, same = (d.match for d in diagnostics[-2:])
    assert distinct.candidates == (anchor,) and not distinct.fallback
    assert distinct.kind == "distinct" and distinct.key is None
    assert same.kind == "same" and same.key == anchor
    # The writer retains its exact-ID history, including the independent account.
    assert connection.scalar(select(func.count()).select_from(db.articles)) == 13
    assert connection.scalar(select(func.count()).select_from(db.events)) == 3
    assert not prepare(connection, "optical", PACK["mechanism"], day(10)).eligibility.eligible
    assert not connection.scalar(select(func.count()).select_from(db.decisions))
    assert not connection.scalar(select(func.count()).select_from(db.notices))


@pytest.mark.parametrize(
    ("version", "change"),
    [
        (2, {"enabled": False}),
        (2, {"expires": day(11)}),
        (2, {"uses": ["fetch", "store", "quote"]}),
        (2, {"quote_limit": 1}),
        (10, {"enabled": False}),
        (10, {"valid_from": day(12)}),
        (10, {"uses": ["fetch", "store", "index"]}),
        (10, {"quote_limit": 1}),
        (10, {"issuer": None}),
        (10, {"issuer": "A"}),
        (10, {"publisher": "Reassigned"}),
        (10, {"path": "/private/"}),
    ],
)
def test_both_source_grants_must_authorize_the_exact_passage(original, version, change) -> None:
    connection, _, _ = original
    _enroll(connection, 10)
    connection.execute(
        db.policies.update()
        .where(db.policies.c.id == fingerprint(f"review-{version}", "B"))
        .values(**change)
    )
    result = []
    doc = _article("other", "B1")
    capture(connection, "other", [doc], now=day(11), start=day(10), shadow=result)
    assert not result[0].match.key and not result[0].match.candidates


@pytest.mark.parametrize(
    "control",
    ["compatible", "old_grant", "new_grant", "incoming", "future", "stale", "model", "extractor"],
)
def test_embedding_rights_and_availability_preserve_text_fallback(original, control) -> None:
    connection, _, anchor = original
    _enroll(connection, 10)
    policies = {"old_grant": (2, "B"), "new_grant": (10, "B"), "incoming": (10, "other")}
    if control in policies:
        version, source = policies[control]
        connection.execute(
            db.policies.update()
            .where(db.policies.c.id == fingerprint(f"review-{version}", source))
            .values(uses=TEXT)
        )
    if control in {"future", "stale"}:
        at = day(12) if control == "future" else day(8)
        connection.execute(db.passages.update().values(embedded_at=at))
    if control == "extractor":
        connection.execute(db.evidence.update().values(extractor="other"))
    if control == "model":
        connection.execute(db.passages.update().values(model="incompatible"))
    doc = _article("other", "B2")
    result = []
    capture(
        connection,
        "other",
        [doc],
        now=day(11),
        start=day(10),
        shadow=result,
        embeddings={fingerprint(doc.body): VECTOR},
    )
    match = result[0].match
    assert match.candidates == (anchor,) and match.kind == "distinct"
    assert match.fallback is (control != "compatible")


@pytest.mark.parametrize(
    "control",
    ["A", "news", "day", "incoming_day", "future", "late", "import", "unverified", "wrong_host"],
)
def test_untrusted_or_mistimed_evidence_cannot_supply_an_exact_match(original, control) -> None:
    connection, gen, _ = original
    changes = {
        "day": dict(precision="day"),
        "future": dict(observed_at=day(12)),
        "import": dict(imported=True),
        "wrong_host": dict(url="https://elsewhere.invalid/releases/B1"),
    }
    if control in changes:
        connection.execute(db.articles.update().values(**changes[control]))
    if control == "late":
        connection.execute(
            db.generations.update().where(db.generations.c.id == gen).values(known_at=day(12))
        )
    if control == "unverified":
        connection.execute(
            db.members.update().where(db.members.c.issuer == "B").values(status="discovery_only")
        )
    source = control if control in {"A", "news"} else "other"
    doc = _article(source, "B1", precision="day" if control == "incoming_day" else "instant")
    result = []
    capture(connection, source, [doc], now=day(11), start=day(10), shadow=result)
    assert not result[0].match.key and not result[0].match.candidates


@pytest.mark.parametrize("withdraw", [True, False])
def test_inaccessible_latest_revision_never_revives_a_superseded_anchor(original, withdraw) -> None:
    connection, gen, anchor = original
    correction = document(3).body
    if not withdraw:
        correction = correction.replace("withdrew", "corrected")
    result = []
    capture(
        connection,
        "other",
        [_article("other", "B1", body=correction, origin="other")],
        now=day(12),
        start=day(10),
        shadow=result,
    )
    assert result[0].match.kind == "update" and result[0].match.key == anchor
    if not withdraw:
        revoke(connection, "other", day(13))
    capture(
        connection,
        "B",
        [_article("B", "B2")],
        now=day(14),
        start=day(9),
        expected=gen,
        shadow=result,
    )
    assert not result[1].match.candidates and not result[1].match.fallback


@pytest.mark.parametrize(
    ("url", "permitted"),
    [
        ("https://b.invalid/%72eleases/B1", True),
        ("HTTPS://b.invalid/releases/B1", True),
        ("https://b.invalid/releases/%2e%2e/private/B1", False),
        ("https://b.invalid/releases/B1?token=x", False),
        ("https://b.invalid/releases/B1#anchor", False),
        ("https://b.invalid/releases/%252e%252e/B1", False),
        ("https://b.invalid/releases/%5cprivate/B1", False),
        ("https://[broken/releases/B1", False),
    ],
)
def test_shadow_rechecks_the_capture_url_policy(
    conn: Connection,  # noqa: F811
    url: str,
    permitted: bool,
) -> None:
    _enroll(conn, 2)
    doc = document(1).model_copy(update={"url": url})
    gen, statuses = capture(conn, "B", [doc], now=day(9), start=day(8))
    assert statuses == (["admitted"] if permitted else ["excluded"])
    if not permitted:
        # Simulate a legacy or damaged URL on an otherwise eligible anchor.
        capture(conn, "B", [document(1)], now=day(10), start=day(9), expected=gen)
        conn.execute(db.articles.update().values(url=url))
    anchor = conn.scalar(select(db.events.c.id))
    results = []
    capture(conn, "other", [_article("other", "B1")], now=day(11), start=day(10), shadow=results)
    match = results[0].match
    if permitted:
        assert match.kind == "copy" and match.key == anchor
    else:
        assert match.key is None and not match.candidates and not match.fallback
