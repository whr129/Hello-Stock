"""Conservative text, URL and within-feed revision normalization."""

import ipaddress
import json
import re
import unicodedata
from calendar import timegm
from collections.abc import Sequence
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import unquote_plus, urlsplit, urlunsplit

_TRACKING = {"fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid"}
_REVERSAL = re.compile(r"\b(?:correct\w*|withdraw\w*|retract\w*|restat\w*|amend\w*)\b", re.I)


def canonical_article_url(value: str) -> str:
    """Remove tracking only. This is an identity helper, never fetch authorization."""
    if not isinstance(value, str) or len(value) > 2048:
        return ""
    if any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in value):
        return ""
    value = value.strip()
    if any(c.isspace() for c in value):
        return ""
    if "\\" in value or re.search(r"%(?:0[0-9a-f]|1[0-9a-f]|7f|5c)", value, re.I):
        return ""
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").rstrip(".").lower()
        port = parts.port
        if port == 0:
            return ""
        if (
            parts.scheme not in {"http", "https"}
            or not host
            or parts.username is not None
            or parts.password is not None
        ):
            return ""
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
            return ""
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            if "." not in host or re.fullmatch(r"[\d.]+", host):
                return ""
            host = host.encode("idna").decode("ascii")
            if len(host) > 253 or any(
                not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                for label in host.split(".")
            ):
                return ""
        else:
            if not address.is_global:
                return ""
            if address.version == 6:
                host = f"[{host}]"
    except (ValueError, UnicodeError):
        return ""
    default_port = 443 if parts.scheme == "https" else 80
    authority = f"{host}:{port}" if port and port != default_port else host
    query = []
    for field in parts.query.split("&"):
        name = unquote_plus(field.partition("=")[0]).lower()
        if not name.startswith("utm_") and name not in _TRACKING:
            query.append(field)
    return urlunsplit((parts.scheme, authority, parts.path, "&".join(query), ""))


class _ArticleText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "template", "noscript", "iframe", "object", "svg"}:
            self.hidden.append(tag)
        if tag in {"p", "div", "br", "li", "td", "tr", "section", "article"}:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.hidden:
            self.hidden = self.hidden[: self.hidden.index(tag)]
        if tag in {"p", "div", "li", "td", "tr", "section", "article"}:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def clean_article_text(value: str) -> str:
    if not isinstance(value, str):
        return ""
    value = "".join(
        char
        for char in unicodedata.normalize("NFC", value)
        if char.isspace() or unicodedata.category(char) not in {"Cc", "Cf", "Cs"}
    )
    parser = _ArticleText()
    parser.feed(value)
    parser.close()
    # Character references can introduce controls after the first filtering pass.
    text = "".join(
        char
        for char in "".join(parser.parts)
        if char.isspace() or unicodedata.category(char) not in {"Cc", "Cf", "Cs"}
    )
    return " ".join(text.split())


def feed_update_time(raw: dict) -> datetime | None:
    value = raw.get("updated")
    if not isinstance(value, str) or not re.search(
        r"\d{2}:\d{2}.*(?:Z|[+-]\d{2}:?\d{2}|UT|UTC|GMT|[ECMP][SD]T)\s*$", value
    ):
        return None
    try:
        return datetime.fromtimestamp(timegm(raw["updated_parsed"]), UTC)
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None


def _revision_time(row: dict, now: datetime) -> datetime | None:
    stamp = row.get("updated_at") or row.get("published_at")
    if not isinstance(stamp, datetime) or stamp.utcoffset() is None or stamp > now:
        return None
    published = row.get("published_at")
    if isinstance(published, datetime) and published.utcoffset() is not None and stamp < published:
        return None
    return stamp


def select_article_revision(items: Sequence[dict], *, now: datetime) -> dict | None:
    """Select one feed entry only when chronology resolves conflicting material text."""
    if not items:
        return None
    if now.utcoffset() is None:
        raise ValueError("Revision selection requires a timezone")
    if len(items) == 1:
        return items[0]

    def content(row: dict) -> tuple:
        return (
            " ".join(row.get("title", "").split()).casefold(),
            " ".join(row.get("text", "").split()).casefold(),
            bool(row.get("withdrawn")),
        )

    def order(row: dict) -> tuple:
        return (
            _revision_time(row, now) or datetime.min.replace(tzinfo=UTC),
            json.dumps({k: v for k, v in row.items() if k != "item"}, sort_keys=True, default=str),
        )

    winner = max(items, key=order)
    different = [row for row in items if content(row) != content(winner)]
    if not different:
        return winner
    latest = _revision_time(winner, now)
    if latest is None or any(
        _revision_time(row, now) is None or _revision_time(row, now) >= latest for row in different
    ):
        return None
    # Publication-only ordering must not silently discard a correction retaining its old date.
    if not winner.get("updated_at") and any(
        row.get("withdrawn") or _REVERSAL.search(row.get("title", "") + " " + row.get("text", ""))
        for row in different
    ):
        return None
    return winner
