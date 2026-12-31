"""Separate disposable rehearsals and explicitly authorized runtime spending.

Fixture functions simulate spending only in the disposable test database. Provider
functions require an explicit database and spending allowance and use separate
ledger namespaces. Neither path activates a scheduler or loads credentials. The
caller commits each reservation before any provider work.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_UP, Decimal
from typing import Literal

from sqlalchemy import func, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from news_agent.discovery.models import reservations
from news_agent.v2.scoring import MONEY_QUANTUM, input_digest

type Environment = Literal["evaluation", "production"]
_CAP = {"evaluation": Decimal(10), "production": Decimal(5)}
_REQUIRED = {"proposal", "approval"}
_OPTIONAL = {"extraction", "assessment", "embedding", "ranking_c"}
_EVAL_ONLY = {"judge", "answer"}


@dataclass(frozen=True)
class Attempt:
    purpose: str
    digest: str
    permissions: str
    model: str
    policy: str
    maximum: Decimal

    def key(self, environment: Environment) -> str:
        return input_digest(
            {
                "environment": environment,
                "purpose": self.purpose,
                "input": self.digest,
                "permissions": self.permissions,
                "model": self.model,
                "policy": self.policy,
            }
        )


@dataclass(frozen=True)
class FixtureBudget:
    environment: Environment
    # No known remaining allowance means even a simulated reservation is held.
    authorized: Decimal | None = None
    launch_approved: bool = False

    def period(self, now: datetime) -> str:
        if self.environment not in _CAP or now.utcoffset() is None:
            raise ValueError("Invalid ledger or timestamp")
        period = (
            now.astimezone(UTC).strftime("%Y-%m") if self.environment == "production" else "all"
        )
        return f"fixture:{self.environment}:{period}"

    def check(
        self, worker: Environment, request: Attempt, *, used: Decimal, uncertain: bool
    ) -> str:
        if worker != self.environment or self.environment not in _CAP:
            return "wrong_worker"
        if self.launch_approved is not True or self.authorized is None:
            return "disabled"
        if not self.authorized.is_finite() or not 0 < self.authorized <= _CAP[self.environment]:
            return "invalid_allowance"
        if uncertain:
            return "unreconciled"
        if not all(
            v.strip() for v in (request.permissions, request.digest, request.policy, request.model)
        ):
            return "incomplete_request"
        purposes = _REQUIRED | _OPTIONAL
        if worker == "evaluation":
            purposes |= _EVAL_ONLY
        if request.purpose not in purposes:
            return "invalid_purpose"
        if not request.maximum.is_finite() or request.maximum <= 0:
            return "unpriced"
        if not used.is_finite() or used < 0 or request.maximum > self.authorized:
            return "limit"
        maximum = request.maximum.quantize(MONEY_QUANTUM, rounding=ROUND_UP)
        if used + maximum > self.authorized:
            return "limit"
        if used >= self.authorized * Decimal("0.80") and request.purpose in _OPTIONAL:
            return "required_only"
        return "available"


async def _lock(session: AsyncSession, environment: Environment) -> None:
    """One lock per parent account, including old months with pending liabilities."""
    database, isolation = (
        await session.execute(
            text("SELECT current_database(), current_setting('transaction_isolation')")
        )
    ).one()
    if database != "news_agent_alert_tests" or isolation != "read committed":
        raise ValueError("Use the disposable discovery fixture in read committed mode")
    await session.execute(
        select(func.pg_advisory_xact_lock(func.hashtext("fixture:discovery:" + environment)))
    )


async def reserve_fixture(
    session: AsyncSession,
    budget: FixtureBudget,
    request: Attempt,
    *,
    worker: Environment,
    now: datetime,
) -> str:
    period = budget.period(now)
    await _lock(session, budget.environment)
    key = request.key(budget.environment)
    account = f"fixture:{budget.environment}:"
    rows = await session.execute(
        select(reservations).where(reservations.c.ledger.startswith(account))
    )
    used, uncertain = Decimal(0), False
    for row in rows.mappings():
        if row["id"] == key:
            return "duplicate"
        if row["status"] == "settled":
            if row["ledger"] == period:
                used += row["actual"]
        elif row["status"] == "reserved" and row["ledger"] == period:
            used += row["maximum"]
        else:
            uncertain = True
    state = budget.check(worker, request, used=used, uncertain=uncertain)
    if state != "available":
        return state
    await session.execute(
        insert(reservations).values(
            id=key,
            ledger=period,
            purpose=request.purpose,
            maximum=request.maximum.quantize(MONEY_QUANTUM, rounding=ROUND_UP),
            status="reserved",
        )
    )
    return "reserved"


async def settle_fixture(
    session: AsyncSession,
    environment: Environment,
    request: Attempt,
    *,
    actual: Decimal | None,
    reconciled: bool = False,
) -> str:
    if environment not in _CAP:
        raise ValueError("Invalid ledger")
    await _lock(session, environment)
    key = request.key(environment)
    old = (
        (await session.execute(select(reservations).where(reservations.c.id == key)))
        .mappings()
        .one()
    )
    if old["status"] != "reserved" and not (old["status"] == "unknown" and reconciled is True):
        return "unchanged"
    status = "unknown"
    charge = None
    if actual is not None:
        if not actual.is_finite() or actual < 0:
            raise ValueError("Invalid actual cost")
        charge = actual.quantize(MONEY_QUANTUM, rounding=ROUND_UP)
        status = "settled" if charge <= old["maximum"] else "overrun"
    await session.execute(
        update(reservations).where(reservations.c.id == key).values(status=status, actual=charge)
    )
    return status


@dataclass(frozen=True)
class ProviderBudget(FixtureBudget):
    """An operator-authorized allowance bound to one database and worker purpose."""

    database: str = ""

    def period(self, now: datetime) -> str:
        return super().period(now).replace("fixture:", "provider:", 1)


async def _provider_lock(session: AsyncSession, budget: ProviderBudget) -> None:
    if not budget.database:
        raise PermissionError("A provider ledger requires an explicit database")
    database, isolation = (
        await session.execute(
            text("SELECT current_database(), current_setting('transaction_isolation')")
        )
    ).one()
    if database != budget.database or isolation != "read committed":
        raise PermissionError("Provider ledger database or isolation mismatch")
    await session.execute(
        select(
            func.pg_advisory_xact_lock(func.hashtext("provider:discovery:" + budget.environment))
        )
    )


def _provider_key(environment: Environment, request: Attempt) -> str:
    return input_digest({"provider": request.key(environment)})


async def reserve_provider(
    session: AsyncSession,
    budget: ProviderBudget,
    request: Attempt,
    *,
    worker: Environment,
    now: datetime,
) -> str:
    """Commit before I/O. Outstanding calls hold the account until accounted for."""
    period = budget.period(now)
    state = budget.check(worker, request, used=Decimal(0), uncertain=False)
    if state != "available":
        return state
    if request.policy.startswith("discovery-fixture"):
        return "fixture_policy"
    await _provider_lock(session, budget)
    key = _provider_key(budget.environment, request)
    account = reservations.c.ledger.startswith(f"provider:{budget.environment}:")
    if await session.scalar(select(reservations.c.id).where(reservations.c.id == key, account)):
        return "duplicate"
    used, uncertain = (
        await session.execute(
            select(
                func.coalesce(
                    func.sum(reservations.c.actual).filter(
                        reservations.c.status == "settled", reservations.c.ledger == period
                    ),
                    Decimal(0),
                ),
                func.coalesce(func.bool_or(reservations.c.status != "settled"), False),
            ).where(account)
        )
    ).one()
    state = budget.check(worker, request, used=used, uncertain=uncertain)
    if state != "available":
        return state
    await session.execute(
        insert(reservations).values(
            id=key,
            ledger=period,
            purpose=request.purpose,
            maximum=request.maximum.quantize(MONEY_QUANTUM, rounding=ROUND_UP),
            status="reserved",
        )
    )
    return "reserved"


async def settle_provider(
    session: AsyncSession,
    budget: ProviderBudget,
    request: Attempt,
    *,
    actual: Decimal | None,
    reconciled: bool = False,
) -> str:
    """Unknown transport outcomes retain their liability, including after rollover."""
    await _provider_lock(session, budget)
    key = _provider_key(budget.environment, request)
    old = (
        (await session.execute(select(reservations).where(reservations.c.id == key)))
        .mappings()
        .one()
    )
    if old["status"] != "reserved" and not (old["status"] == "unknown" and reconciled is True):
        return "unchanged"
    if actual is not None and (not actual.is_finite() or actual < 0):
        raise ValueError("Invalid actual cost")
    charge = None if actual is None else actual.quantize(MONEY_QUANTUM, rounding=ROUND_UP)
    status = "unknown" if charge is None else "settled" if charge <= old["maximum"] else "overrun"
    await session.execute(
        update(reservations).where(reservations.c.id == key).values(status=status, actual=charge)
    )
    return status
