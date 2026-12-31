import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from datetime import timedelta
from urllib.parse import urlsplit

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


_PUBLISHER_NAMES = frozenset(
    {
        "ap news",
        "bloomberg",
        "cnbc",
        "nasdaq",
        "reuters",
        "the motley fool",
        "financial times",
        "yahoo finance",
        "marketwatch",
        "benzinga",
    }
)
# Require a station frequency and a full label made up of station names or call signs.
_FREQUENCY = re.compile(
    r"(?<!\d)(?:8[89]|9\d|10[0-8])(?:[.-]\d)?(?!\d)|\b(?:AM)?(?:[5-9]\d0|1[0-6]\d0)\b"
)
_STATION_WORD = re.compile(
    r"[KW][A-Z]{2,3}|[A-Z]{1,2}|"
    r"(?i:radio|newsradio|newstalk|powertalk|station|am|fm|news|talk|real|the|and|"
    r"magic|mix|country|kiss|lite|beat|rock|star|power|sunny|hot|wild|oldies|"
    r"big|bull|fox|wolf|river|eagle|dog|now|hallelujah|jamz|kix|alt|hits|buzz)"
)


def _publisher_credit(label: str, url: str | None) -> bool:
    if normalize_title(label) in _PUBLISHER_NAMES:
        return True
    if not re.fullmatch(r"[A-Za-z0-9.'’&/ |\-]{2,64}", label):
        return False
    if url:
        try:
            host = urlsplit(url).hostname
        except ValueError:
            return False
        if host and "." in label and label.lower() == host.removeprefix("www."):
            return True
        # Some stations use only their brand. Require an exact match to the network subdomain.
        slug = re.sub(r"[^a-z0-9]", "", label.lower())
        if "|" not in label and len(slug) >= 4 and host == f"{slug}.iheart.com":
            return True
    if not _FREQUENCY.search(label):
        return False
    words = re.split(r"[ &/|-]+", _FREQUENCY.sub(" ", label).strip(" &/|-"))
    return len(words) <= 7 and all(_STATION_WORD.fullmatch(word) for word in words)


def syndication_key(title: str, url: str | None = None) -> str | None:
    """Group repeated reading leads while retaining the full, unchanged headline claim."""
    if REVISION.search(title.lower()) or any(mark in title for mark in ("?", "？", "...", "…")):
        return None
    headline, separator, suffix = title.partition(" | ")
    if separator:
        if not _publisher_credit(suffix, url):
            return None
    else:
        # A dash is also ordinary prose. Keep unknown suffixes in the claim.
        parts = re.split(r" [-–—] ", title)
        if len(parts) == 2 and _publisher_credit(parts[1], url):
            headline, separator = parts
    # Short claims need a recognized credit. Repeated bare titles can be independent reports.
    min_chars, min_words = (26, 5) if separator else (50, 8)
    if "|" in headline or len(headline) < min_chars or len(headline.split()) < min_words:
        return None
    return normalize_title(headline)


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
