"""Private delivery rehearsal under concurrent claims on the disposable CI database."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import create_async_engine
from test_alert_storage_postgres import URL, safe_url
from test_discovery_walkthrough_postgres import conn as conn

from news_agent.discovery.approval import Theme, Transition
from news_agent.discovery.delivery import PrivateInbox


@pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")
async def test_discovery_outbox_claim_once_and_lose_ack() -> None:
    engine = create_async_engine(safe_url())
    owner = uuid4().int % (2**52) + 1
    inbox = PrivateInbox(owner)
    now = datetime(2026, 5, 10, tzinfo=UTC)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(
                inbox.configure, sender=owner, chat=owner, enabled=frozenset({"approval"})
            )
            theme = Theme("capacity", 1, "approved", "fixture", ("A", "B", "C"))
            await conn.run_sync(
                inbox.notice,
                Transition(theme, "approved", True),
                now=now,
                expires=now + timedelta(days=1),
            )

        async def compete():
            async with engine.begin() as conn:
                return await conn.run_sync(inbox.claim, now, revalidate=lambda _: True)

        first, other = await asyncio.gather(compete(), compete())
        assert (first is None) != (other is None)
        assert await compete() is None
        async with engine.begin() as conn:
            assert await conn.run_sync(inbox.reconcile, first or other, now=now, message=55)
            assert not await conn.run_sync(inbox.reconcile, first or other, now=now, message=56)
    finally:
        await engine.dispose()


@pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")
def test_discovery_confirmed_controls(conn) -> None:
    from dataclasses import replace

    from test_discovery_walkthrough_postgres import MECHANISM, VOTE, approve, day

    from news_agent.discovery.preview_controls import (
        claim_notice,
        issue_control,
        stage_notice,
        use_control,
    )
    from news_agent.discovery.publication import prepare

    owner = PrivateInbox(77)
    auth = {"sender": 77, "chat": 77}
    owner.configure(conn, **auth, enabled=frozenset({"approval"}))
    approve(conn)
    assert stage_notice(conn, owner, MECHANISM, now=day(10), expires=day(11))
    message = claim_notice(conn, owner, day(10))
    assert message
    args = {"message": 999, "now": day(10)}
    with pytest.raises(PermissionError):
        issue_control(conn, owner, **auth, **args, action="revert")
    assert owner.reconcile(conn, message, now=day(10), message=999)
    refs = owner.followup(conn, **auth, message=999, start=day(1), end=day(10))
    assert len(set(refs.references)) == 3
    token = issue_control(conn, owner, **auth, **args, action="revert")
    with pytest.raises(PermissionError):
        use_control(conn, owner, sender=1, chat=77, **args, token=token)
    assert use_control(conn, owner, **auth, **args, token=token) == "revert"
    with pytest.raises(PermissionError):
        use_control(conn, owner, **auth, **args, token=token)
    for action in "pause", "resume":
        token = issue_control(conn, owner, **auth, **args, action=action)
        assert use_control(conn, owner, **auth, **args, token=token) == action
    packet = prepare(conn, "optical", MECHANISM, day(11))
    args.update(now=day(11), packet=packet)
    token = issue_control(conn, owner, **auth, **args, action="restore", vote=VOTE)
    with pytest.raises(ValueError):
        use_control(conn, owner, **auth, **args, token=token, vote=replace(VOTE, confidence=0.1))
    with pytest.raises(ValueError, match="stale"):
        use_control(conn, owner, **auth, **dict(args, now=day(12)), token=token, vote=VOTE)
    assert use_control(conn, owner, **auth, **args, token=token, vote=VOTE) == "restored"
    with pytest.raises(ValueError, match="stale"):
        issue_control(conn, owner, **auth, message=999, now=day(12), action="revert")
    assert not stage_notice(conn, owner, MECHANISM, now=day(12), expires=day(13))


@pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")
def test_discovery_recheck_cancelled_approval_before_claim(conn) -> None:
    from test_discovery_walkthrough_postgres import MECHANISM, approve, day

    from news_agent.discovery.preview_controls import claim_notice, stage_notice
    from news_agent.discovery.publication import revoke

    owner = PrivateInbox(78)
    owner.configure(conn, sender=78, chat=78, enabled=frozenset({"approval"}))
    approve(conn)
    assert stage_notice(conn, owner, MECHANISM, now=day(10), expires=day(12))
    revoke(conn, "B", day(11))
    assert not claim_notice(conn, owner, day(11))
