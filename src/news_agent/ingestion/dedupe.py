import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from datetime import timedelta

REWRITE_WINDOW = timedelta(hours=36)


def fuse_ranks[T: (str, int)](*channels: Sequence[T], limit: int) -> list[T]:
    """Reciprocal-rank fusion with a stable identity tie-break."""
    scores: dict[T, float] = defaultdict(float)
    for channel in channels:
        for rank, key in enumerate(channel[:100], 1):
            scores[key] += 1 / (60 + rank)
    return sorted(scores, key=lambda key: (-scores[key], key))[:limit]


# Preserve word order, signs, amounts, qualifiers and punctuation. A bag of words
# cannot distinguish a change in who bought whom or which metric a number describes.
_FINANCIAL_TERMS = {
    "guidance": "outlook",
    "forecast": "outlook",
    "lifts": "raises",
    "increases": "raises",
    "lowers": "cuts",
    "reduces": "cuts",
    "rose": "increased",
    "fell": "decreased",
    "repurchase": "buyback",
}
_TERM = re.compile(r"\b(?:" + "|".join(_FINANCIAL_TERMS) + r")\b")
REVISION = re.compile(r"\b(?:correct\w*|updat\w*|retract\w*|restat\w*|withdraw\w*|amend\w*)\b")


def normalize_title(title: str) -> str:
    return re.sub(r"\s+", " ", title.strip().lower())


def financial_wording(text: str) -> str:
    return _TERM.sub(lambda m: _FINANCIAL_TERMS[m[0]], text)


def content_hash(*parts: str | None) -> str:
    normalized = "|".join(normalize_title(part or "") for part in parts)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def exact_content_key(title: str, text: str | None) -> str | None:
    """Identify verbatim copies independently of URL, never from a headline alone."""
    headline = normalize_title(title)
    body = normalize_title(text or "")
    if not headline or not body or body == headline:
        return None
    payload = json.dumps([headline, body], ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def rewrite_key(
    title: str,
    text: str | None,
    *,
    issuers: Collection[str],
    publisher: str,
    metadata: Mapping,
) -> str | None:
    """A bounded financial paraphrase from one publisher. Compare publication times too."""
    if not publisher or len(issuers) != 1 or not all(issuers) or not title or not text:
        return None
    headline, body = normalize_title(title), normalize_title(text)
    if not headline or headline == body or not re.search(r"\d", body):
        return None
    if metadata.get("withdrawn") or REVISION.search(headline + " " + body):
        return None
    if not re.search(r"\b(?:guidance|outlook|forecast|dividend|repurchase|buyback)\b", headline):
        return None
    fields = (
        "fiscal_period",
        "accession_number",
        "case_number",
        "release_id",
        "counterparty",
        "event_type",
        "filing_form",
        "filing_items",
        "issuer_id",
    )
    context = [metadata.get(field) for field in fields]
    if any(isinstance(value, (dict, list)) for value in context):
        return None
    claims = [financial_wording(s) for s in (headline, body)]
    payload = json.dumps([publisher, sorted(issuers), context, claims], ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()
