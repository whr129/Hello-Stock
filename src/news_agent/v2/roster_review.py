"""Review a local roster and its evidence before preparing an import file."""

import argparse
import hashlib
import json
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from news_agent.v2.universe import UniverseInput


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    issuer_id: str = Field(min_length=1)
    valuation_date: date
    listing_date: date
    valuation_basis: Literal["issuer_total_usd", "common_equity_estimate_usd"]
    shares_as_of: date | None = None
    shares_url: str | None = None
    domicile_country: str = Field(pattern=r"^[A-Z]{2}$")
    operating_company: Literal[True]
    valuation_url: str
    listing_url: str
    domicile_url: str
    classification_url: str
    share_class_url: str | None = None

    @field_validator(
        "valuation_url", "listing_url", "domicile_url", "classification_url", "share_class_url",
        "shares_url",
    )
    @classmethod
    def public_reference(cls, value):
        if value is None:
            return value
        url = urlsplit(value)
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            raise ValueError("Evidence requires a public HTTPS reference")
        return value


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    reviewer: str = Field(min_length=1, max_length=128)
    reviewed_at: datetime
    foreign_issuer_policy: Literal["us_domiciled_only"]
    coverage_url: str
    coverage_and_exclusions: str = Field(min_length=1, max_length=4000)
    evidence: list[Evidence]

    @field_validator("reviewed_at")
    @classmethod
    def aware(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Review time requires a timezone")
        return value

    @field_validator("coverage_url")
    @classmethod
    def coverage_reference(cls, value):
        return Evidence.public_reference(value)


def review_roster(candidate: bytes, review: dict | None = None) -> dict:
    """Check recorded review evidence locally; this does not verify linked documents."""
    raw = json.loads(candidate)
    if not isinstance(raw, dict) or not isinstance(raw.get("members"), list):
        raise ValueError("Candidate requires an object with members")
    members = raw["members"]
    if any(not isinstance(member, dict) for member in members):
        raise ValueError("Each member must be an object")
    digest = hashlib.sha256(candidate).hexdigest()
    gaps = []
    flags = Counter(flag for row in members for flag in row.get("review_flags", []))
    result = {
        "candidate_sha256": digest,
        "members": len(members),
        "unique_issuers": len({row.get("issuer_id") for row in members}),
        "share_class_groups": sum(bool(row.get("aliases")) for row in members),
        "review_flags": dict(sorted(flags.items())),
        "gaps": gaps,
        "ready_for_import": False,
        "evidence_checked": "recorded evidence only, links are not fetched",
    }
    if raw.get("status") or any(
        row.get("security_type") != "operating_company" for row in members
    ):
        gaps.append("candidate_requires_reviewed_importer_fields")
    if raw.get("listing_validation_as_of") != raw.get("snapshot_as_of") and raw.get(
        "listing_validation_as_of"
    ):
        gaps.append("listing_date_differs_from_valuation_snapshot")
    try:
        roster = UniverseInput.model_validate(raw)
    except ValueError:
        gaps.append("invalid_universe_payload")
        roster = None
    if roster is not None and len({row["valuation_date"] for row in members}) > 1:
        gaps.append("mixed_valuation_dates")
    if review is None:
        gaps.append("missing_evidence_manifest")
        return result
    manifest = Review.model_validate(review)
    if manifest.candidate_sha256 != digest:
        gaps.append("candidate_changed_since_review")
    if manifest.reviewed_at > datetime.now(UTC):
        gaps.append("review_timestamp_in_future")
    records = {row.issuer_id: row for row in manifest.evidence}
    if len(records) != len(manifest.evidence):
        gaps.append("duplicate_evidence_issuer")
    ids = {row.get("issuer_id") for row in members}
    if set(records) != ids:
        gaps.append("evidence_must_cover_every_input_issuer")
    if roster is None:
        return result
    # Validate all input companies, including those below the selected cutoff.
    for row in members:
        evidence = records.get(row["issuer_id"])
        if evidence is None:
            continue
        prefix = row["issuer_id"] + ":"
        if (
            manifest.foreign_issuer_policy == "us_domiciled_only"
            and evidence.domicile_country != "US"
        ):
            gaps.append(prefix + "outside_domicile_policy")
        if evidence.valuation_date != date.fromisoformat(row["valuation_date"]):
            gaps.append(prefix + "valuation_date_mismatch")
        if evidence.valuation_basis == "common_equity_estimate_usd":
            if roster.focus_size is None:
                gaps.append(prefix + "estimate_cannot_select_top_500")
            if not evidence.shares_url or not evidence.shares_as_of:
                gaps.append(prefix + "missing_share_count_evidence")
            elif evidence.shares_as_of > evidence.valuation_date:
                gaps.append(prefix + "future_share_count")
        if evidence.listing_date != roster.effective_at.date():
            gaps.append(prefix + "listing_not_verified_at_effective_date")
        if row.get("aliases") and not evidence.share_class_url:
            gaps.append(prefix + "share_class_evidence_missing")
        if evidence.valuation_date > manifest.reviewed_at.date():
            gaps.append(prefix + "review_predates_valuation")
        if evidence.listing_date > manifest.reviewed_at.date():
            gaps.append(prefix + "review_predates_listing")
    result["ready_for_import"] = not gaps
    if not gaps:
        result["fingerprint"] = roster.fingerprint()
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--review", type=Path, help="Dated evidence manifest with reviewer")
    parser.add_argument(
        "--output", type=Path, help="Write validated importer JSON if review passes"
    )
    args = parser.parse_args()
    try:
        candidate = args.candidate.read_bytes()
        if len(candidate) > 10_000_000:
            raise ValueError("Candidate exceeds 10 MB")
        review = json.loads(args.review.read_text()) if args.review else None
        report = review_roster(candidate, review)
        print(json.dumps(report, indent=2))
        if args.output:
            if not report["ready_for_import"]:
                parser.exit(2, "Roster still requires evidence review\n")
            roster = UniverseInput.model_validate_json(candidate)
            # Exclusive creation prevents overwriting the reviewed source or a prior export.
            with args.output.open("x") as target:
                target.write(roster.model_dump_json(indent=2) + "\n")
    except (ValueError, OSError):
        parser.exit(2, "Invalid roster, evidence manifest, or output path\n")


if __name__ == "__main__":
    main()
