import hashlib
import json
import re


def normalize_title(title: str) -> str:
    return re.sub(r"\s+", " ", title.strip().lower())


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
