"""Validate an explicitly activated theme writer for one caller-owned transaction."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def acquire_lease(
    session: AsyncSession, *, expected_epoch: int, discovery_mode: str, legacy_mode: str
) -> int:
    """Keep the transaction open through derivation/publication; commit releases the lease.

    The operator supplies the epoch when activating a worker. Never automatically
    adopt a newer epoch after a conflict, and never hold this lease across provider I/O.
    Reacquire it before publication with the same expected epoch.
    """
    if discovery_mode not in {"shadow", "private"} or legacy_mode != "off":
        raise ValueError("Discovery requires shadow/private mode and legacy discovery off")
    if type(expected_epoch) is not int or expected_epoch < 1:
        raise ValueError("An explicit activated writer epoch is required")
    return await session.scalar(
        text("SELECT public.acquire_discovery_theme_lease(:epoch, :discovery, :legacy)"),
        {"epoch": expected_epoch, "discovery": discovery_mode, "legacy": legacy_mode},
    )
