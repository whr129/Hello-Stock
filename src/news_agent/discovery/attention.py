"""Optional P1 peer context. This module has no ranking, ingestion or approval authority."""

from collections import Counter
from datetime import date
from statistics import median
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

_MIN_PEERS = 5


class Peer(BaseModel):
    """One reviewed issuer snapshot. Counts refer to a forecast and a trailing 30-day feed set.

    Market cap is for the issuer, consolidated across share classes. An evidence reference
    identifies the dated, permitted snapshot used for the measures, not a ticker.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)
    issuer_id: str = Field(min_length=1)
    business: str = Field(min_length=1)
    as_of: date
    market_cap_usd: float | None = Field(gt=0)
    evidence_ref: str = Field(min_length=1)
    forecast: str | None = None
    source_set: str | None = None
    analysts: int | None = Field(default=None, ge=0)
    reports: int | None = Field(default=None, ge=0)
    forecast_current: bool = True
    news_complete: bool = True
    us_operating: bool = True
    split_adjusted: bool = True
    permitted: bool = True
    revision: Literal["up", "down", "flat"] | None = None
    adjusted_relative_return_30d: float | None = None


def _measure(value: int | None, cohort: list[Peer], field: str) -> dict:
    center = median(getattr(row, field) for row in cohort) if cohort else None
    comparison = "unknown"
    if len(cohort) >= _MIN_PEERS and value is not None and center is not None:
        comparison = "below" if value < center else "above" if value > center else "equal"
    return {"value": value, "median": center, "n": len(cohort), "comparison": comparison}


def compare_attention(
    target: Peer, peers: list[Peer], *, as_of: date, improving: bool, verified_exposure: bool
) -> dict:
    """Compare on one common measured cohort. Never force a label on disjoint samples."""
    gaps: list[str] = []
    result = {
        "as_of": as_of.isoformat(),
        "rule": "US operating issuers, same business, 0.5–2x issuer cap, minimum five peers",
        "label": "unknown",
        "analysts": _measure(None, [], "analysts"),
        "reports": _measure(None, [], "reports"),
        "gaps": gaps,
    }
    if not (
        verified_exposure
        and target.permitted
        and target.us_operating
        and target.split_adjusted
        and target.as_of == as_of
        and target.market_cap_usd is not None
    ):
        gaps.append("target or exposure unavailable")
        return result

    # Different records for one issuer cannot be resolved by input order.
    by_id: dict[str, set[Peer]] = {}
    excluded: Counter[str] = Counter()
    for row in peers:
        if row.issuer_id == target.issuer_id:
            continue
        if row.as_of != as_of or not row.permitted:
            continue
        by_id.setdefault(row.issuer_id, set()).add(row)

    analysts: list[Peer] = []
    reports: list[Peer] = []
    common: list[Peer] = []
    for issuer_id in sorted(by_id):
        candidates = by_id[issuer_id]
        if len(candidates) != 1:
            excluded["conflicting issuer records"] += 1
            continue
        row = next(iter(candidates))
        if not (
            row.us_operating
            and row.business == target.business
            and row.split_adjusted
            and row.market_cap_usd is not None
            and target.market_cap_usd / 2 <= row.market_cap_usd <= target.market_cap_usd * 2
        ):
            excluded["incomparable issuer"] += 1
            continue
        forecast_ok = (
            target.forecast
            and target.forecast_current
            and row.forecast_current
            and row.forecast == target.forecast
            and row.analysts is not None
        )
        news_ok = (
            target.source_set
            and target.news_complete
            and row.news_complete
            and row.source_set == target.source_set
            and row.reports is not None
        )
        if forecast_ok:
            analysts.append(row)
        else:
            excluded["missing or incompatible forecast"] += 1
        if news_ok:
            reports.append(row)
        else:
            excluded["missing or incompatible news"] += 1
        if forecast_ok and news_ok:
            common.append(row)

    a = target.analysts if target.forecast_current and target.forecast else None
    r = target.reports if target.news_complete and target.source_set else None
    paired = len(common) >= _MIN_PEERS and a is not None and r is not None
    if paired:
        analysts = reports = common
    else:
        gaps.append("fewer than five common measured peers or incomplete target")
    result.update(
        issuer_id=target.issuer_id,
        analysts=_measure(a, analysts, "analysts"),
        reports=_measure(r, reports, "reports"),
        common_peers=len(common),
        exclusions=dict(excluded),
        target_ref=target.evidence_ref,
        analyst_refs=[p.evidence_ref for p in analysts],
        report_refs=[p.evidence_ref for p in reports],
        forecast=target.forecast if a is not None else None,
        source_set=target.source_set if r is not None else None,
        revision=target.revision if a is not None else None,
        adjusted_relative_return_30d=target.adjusted_relative_return_30d,
    )
    if paired:
        lower = result["analysts"]["comparison"] == result["reports"]["comparison"] == "below"
        result["label"] = "potentially overlooked" if improving and lower else "no combined label"
    return result
