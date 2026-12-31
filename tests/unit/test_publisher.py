"""Publisher retrieval uses fictional pages and sockets, with no external calls."""

import gzip
import json
import socket
from datetime import UTC, datetime, timedelta
from email.message import Message
from email.utils import format_datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from news_agent.discovery.coverage import Policy
from news_agent.ingestion import publisher as reader

URL = "https://example.org/news/results"
TITLE = "Orion reports quarterly results"
NOW = datetime.now(UTC) - timedelta(minutes=1)
STAMP = NOW.isoformat()
BODY = tuple(
    f"Orion reported quarterly revenue of ${i} million from its semiconductor business. "
    "The published figures include revenue from completed customer deliveries, "
    "and the announcement describes the current quarter in detail."
    for i in (10, 11, 12)
)


def policy(**changes):
    return Policy(**(dict(
        source="fixture", publisher="Fixture", host="example.org", path="/news/",
        rights_ref="fixture permission", valid_from=NOW - timedelta(days=1),
        expires=NOW + timedelta(days=1), uses={"fetch", "store"}, quote_limit=0,
    ) | changes))


def page(*, date=STAMP, title=TITLE, body=BODY, extra=""):
    date_tag = f'<meta property="article:published_time" content="{date}">' if date else ""
    return (
        f"<html><head><title>{title}</title>{date_tag}</head>"
        "<main><article>" + "".join(f"<p>{p}</p>" for p in body)
        + f"</article></main>{extra}</html>"
    ).encode()


@pytest.fixture
def transport(monkeypatch):
    calls, responses, delays = [], [], []

    def get(host, path, limit):
        calls.append((host, path))
        if responses:
            return responses.pop(0)
        return (200, "text/plain", b"User-agent: *\nDisallow:\nCrawl-delay: 2.5", "utf-8")

    monkeypatch.setattr(reader, "get", get)
    monkeypatch.setattr(reader, "sleep", AsyncMock(side_effect=delays.append))
    return calls, responses, delays


async def test_download_keeps_complete_article_paragraphs_and_exact_date(transport):
    calls, responses, delays = transport
    responses.extend([
        (200, "text/plain", b"User-agent: *\nCrawl-delay: 2.5", "utf-8"),
        (200, "text/html", page(extra="<footer><p>Contact publisher@example.org</p></footer>"),
         "utf-8"),
    ])
    result = await reader.download(URL, TITLE, NOW, policy())
    assert result.paragraphs == BODY and result.published_at == NOW
    assert calls == [("example.org", "/robots.txt"), ("example.org", "/news/results")]
    assert delays == [2.5]


@pytest.mark.parametrize("graph", [False, True])
async def test_jsonld_uses_only_matching_article_metadata(transport, graph):
    _, responses, _ = transport
    metadata = [
        {"@type": "NewsArticle", "headline": TITLE, "url": URL, "datePublished": STAMP,
         "relatedLink": {"datePublished": "2000-01-01"}},
        {"@type": "NewsArticle", "headline": "Other company results",
         "url": "https://example.org/news/other", "datePublished": "2001-01-01"},
        {"@type": "Organization", "datePublished": "2002-01-01"},
    ]
    if graph:
        metadata[0]["name"] = metadata[0].pop("headline")
        metadata[0]["mainEntityOfPage"] = {"@id": metadata[0].pop("url")}
    content = json.dumps({"@graph": metadata} if graph else metadata)
    responses.extend([
        (404, "text/plain", b"", ""),
        (200, "text/html", page(
            date="", extra=f'<script type="application/ld+json">{content}</script>'
        ), "utf-8"),
    ])
    result = await reader.download(URL, TITLE, NOW, policy())
    assert result.published_at == NOW and result.paragraphs == BODY


@pytest.mark.parametrize("changes", [
    {"url": "https://example.org/news/other"},
    {"mainEntityOfPage": {"@id": "https://example.org/news/other"}},
    {"headline": "Unrelated company acquisition"},
    {"@type": "Organization"},
])
async def test_unrelated_structured_dates_cannot_supply_a_missing_date(transport, changes):
    _, responses, _ = transport
    metadata = dict(
        {"@type": "NewsArticle", "headline": TITLE, "datePublished": STAMP}, **changes
    )
    responses.extend([
        (404, "text/plain", b"", ""),
        (200, "text/html", page(
            date="", extra=f'<script type="application/ld+json">{json.dumps(metadata)}</script>'
        ), "utf-8"),
    ])
    with pytest.raises(reader.DownloadError, match="missing_date"):
        await reader.download(URL, TITLE, NOW, policy())


async def test_structured_matching_article_date_conflict_still_rejects(transport):
    _, responses, _ = transport
    metadata = dict(
        **{"@type": "NewsArticle"}, headline=TITLE, datePublished="2000-01-01T00:00:00Z"
    )
    responses.extend([
        (404, "text/plain", b"", ""),
        (200, "text/html", page(
            extra=f'<script type="application/ld+json">{json.dumps(metadata)}</script>'
        ), "utf-8"),
    ])
    with pytest.raises(reader.DownloadError, match="ambiguous_date"):
        await reader.download(URL, TITLE, NOW, policy())


async def test_rfc_date_and_declared_publisher_suffix(transport):
    _, responses, _ = transport
    short_title = "Orion revenue rises"
    long_name = "The International Semiconductor Business Journal"
    responses.extend([
        (404, "text/plain", b"", ""),
        (200, "text/html", page(
            date=format_datetime(NOW), title=f"{short_title} | {long_name}",
            extra=f'<meta property="og:site_name" content="{long_name}">',
        ), "utf-8"),
    ])
    result = await reader.download(URL, short_title, NOW, policy())
    assert result.published_at == NOW.replace(microsecond=0)


def test_unrelated_visible_widgets_and_modified_dates_are_excluded():
    html = page(extra="").decode().replace(
        "</article>", '<section class="related-articles"><p>' + BODY[0] + " Related.</p>"
        '</section><div role="complementary"><p>' + BODY[1] + " Side.</p></div>"
        '<time itemprop="dateModified" datetime="2000-01-01T00:00:00Z"></time></article>'
    )
    result = reader._parse(html)
    assert result.paragraphs == list(BODY) and result.dates == [STAMP]


@pytest.mark.parametrize("change", [
    {"enabled": False}, {"uses": {"fetch"}}, {"host": "other.org"},
    {"path": "/elsewhere/"}, {"expires": NOW - timedelta(seconds=1)},
])
async def test_policy_denial_does_not_touch_network(transport, change):
    calls, _, _ = transport
    with pytest.raises(reader.DownloadError, match="policy_denied"):
        await reader.download(URL, TITLE, NOW, policy(**change))
    assert calls == []


@pytest.mark.parametrize("url", [
    "https://name:secret@example.org/news/a", "https://example.org/news/a?x=1",
    "https://example.org/news/a#part", "https://example.org/news/../private",
    "https://example.org/news/%252fprivate", "https://example.org/news/a\n",
    "http://example.org/news/a", "https://example.org.evil.test/news/a",
])
async def test_ambiguous_urls_do_not_touch_network(transport, url):
    calls, _, _ = transport
    with pytest.raises(reader.DownloadError):
        await reader.download(url, TITLE, NOW, policy())
    assert calls == []


@pytest.mark.parametrize(("response", "reason"), [
    ((200, "text/plain", b"User-agent: *\nDisallow: /news/", ""), "robots_excluded"),
    ((200, "text/plain", b"User-agent: *\nCrawl-delay: 16", ""), "robots_excluded"),
    ((200, "text/plain", b"User-agent: *\nCrawl-delay: NaN", ""), "robots_excluded"),
    ((302, "text/plain", b"", ""), "robots_unconfirmed"),
    ((403, "text/plain", b"", ""), "robots_unconfirmed"),
    ((200, "text/html", b"<html>Login</html>", ""), "robots_unconfirmed"),
])
async def test_robots_rejection_stops_before_article(transport, response, reason):
    calls, responses, _ = transport
    responses.append(response)
    with pytest.raises(reader.DownloadError, match=reason):
        await reader.download(URL, TITLE, NOW, policy())
    assert len(calls) == 1


@pytest.mark.parametrize(("response", "reason"), [
    ((302, "text/html", b"", ""), "redirect"),
    ((429, "text/html", b"", ""), "http_error"),
    ((200, "application/pdf", b"", ""), "non_html"),
    ((200, "text/html", page(title="Football results and sports winners"), "utf-8"),
     "different_title"),
    ((200, "text/html", page(body=BODY[:1]), "utf-8"), "thin"),
    ((200, "text/html", page(extra='"isAccessibleForFree":false'), "utf-8"), "restricted"),
    ((200, "text/html", page(date=""), "utf-8"), "missing_date"),
    ((200, "text/html", page(date=NOW.date().isoformat()), "utf-8"), "ambiguous_date"),
    ((200, "text/html", page(date=(NOW - timedelta(days=4)).isoformat()), "utf-8"),
     "publication_window"),
    ((200, "text/html", page(date=(NOW + timedelta(seconds=1)).isoformat()), "utf-8"),
     "publication_window"),
    ((200, "text/html", page(extra='<meta name="pubdate" content="2000-01-01">'), "utf-8"),
     "ambiguous_date"),
    ((200, "text/html", page(extra="<article><p>Another article elsewhere.</p></article>"),
      "utf-8"), "ambiguous_body"),
    ((200, "text/html", page(body=tuple(p + "x" * 22000 for p in BODY)), "utf-8"),
     "text_limit"),
])
async def test_rejected_article_never_returns_body(transport, response, reason):
    _, responses, _ = transport
    responses.extend([(404, "text/plain", b"", ""), response])
    with pytest.raises(reader.DownloadError) as error:
        await reader.download(URL, TITLE, NOW, policy())
    assert str(error.value) == error.value.code == reason


async def test_expired_policy_is_rechecked_after_robots(monkeypatch, transport):
    calls, responses, _ = transport
    responses.append((404, "text/plain", b"", ""))
    admitted = policy()
    original = Policy.admits
    monkeypatch.setattr(
        Policy, "admits", lambda self, url, now: not calls and original(self, url, now)
    )
    with pytest.raises(reader.DownloadError, match="policy_denied"):
        await reader.download(URL, TITLE, NOW, admitted)
    assert len(calls) == 1


def test_parser_discards_hidden_and_unrelated_content():
    parser = reader.Page()
    parser.feed(
        "<main><p>" + BODY[0] + " outside article</p><article><p>" + BODY[0]
        + "</p><div hidden><p>" + BODY[1] + "</p></div>"
        + '<p style="display:none">' + BODY[2] + "</p><form><p>" + BODY[2]
        + "</p></form><p>Contact publisher@example.org with questions about this release.</p>"
        + "</article></main><footer><p>" + BODY[2] + "</p></footer>"
    )
    parser.close()
    assert parser.paragraphs == [BODY[0]]


@pytest.mark.parametrize("address", [
    "127.0.0.1", "169.254.169.254", "::1", "fc00::1", "224.0.0.1", "2002:7f00:1::",
])
def test_nonpublic_resolutions_are_never_connected(monkeypatch, address):
    monkeypatch.setattr(reader.socket, "getaddrinfo", lambda *a, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", (address, 443, 0, 0)),
    ])
    connect = MagicMock()
    monkeypatch.setattr(reader, "HTTPSConnection", connect)
    with pytest.raises(ValueError, match="nonpublic"):
        reader.get("example.org", "/news/a", 1000)
    connect.assert_not_called()


@pytest.mark.parametrize("ipv6", [False, True])
def test_connection_pins_resolved_address_and_keeps_tls_hostname(monkeypatch, ipv6):
    family = socket.AF_INET6 if ipv6 else socket.AF_INET
    address = ("2606:4700:4700::1111", 443, 0, 0) if ipv6 else ("8.8.8.8", 443)
    resolver = MagicMock(return_value=[(family, socket.SOCK_STREAM, 6, "", address)])
    sock = MagicMock()
    monkeypatch.setattr(reader.socket, "getaddrinfo", resolver)
    monkeypatch.setattr(reader.socket, "socket", lambda *args: sock)
    conn = MagicMock()
    conn.getresponse.return_value = SimpleNamespace(
        status=302, headers=Message(),
    )
    conn.request.side_effect = lambda *a, **k: conn._create_connection()
    factory = MagicMock(return_value=conn)
    monkeypatch.setattr(reader, "HTTPSConnection", factory)
    assert reader.get("example.org", "/news/a", 1000)[0] == 302
    factory.assert_called_once_with("example.org", context=reader.TLS, timeout=8)
    resolver.assert_called_once()
    sock.connect.assert_called_once_with(address)
    conn.close.assert_called_once()


def test_gzip_expansion_limit_and_transport_errors_are_bounded(monkeypatch):
    monkeypatch.setattr(reader.socket, "getaddrinfo", lambda *a, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
    ])
    response = MagicMock(status=200, headers=Message())
    response.getheader.side_effect = lambda name, default=None: (
        "gzip" if name == "Content-Encoding" else default
    )
    response.read1.side_effect = [gzip.compress(b"x" * 2000), b""]
    conn = MagicMock()
    conn.getresponse.return_value = response
    monkeypatch.setattr(reader, "HTTPSConnection", lambda *a, **k: conn)
    with pytest.raises(ValueError, match="limit"):
        reader.get("example.org", "/news/a", 1000)
    conn.close.assert_called_once()
    response.getheader.side_effect = lambda name, default=None: (
        "100" if name == "Content-Length" else default
    )
    response.read1.side_effect = [b"partial", b""]
    with pytest.raises(ValueError, match="incomplete"):
        reader.get("example.org", "/news/a", 1000)


def test_wildcard_robots_checks_are_bounded_and_respect_end_markers():
    assert not reader.allowed("User-agent: *\nDisallow: /news/*/private$", "/news/a/private")[0]
    assert reader.allowed("User-agent: *\nDisallow: /news/*/private$", "/news/a/private/public")[0]
    assert not reader.allowed(
        "User-agent: *\nDisallow: /news/*/private", "/news/a/private/public"
    )[0]
    assert reader.allowed("User-agent: *\nDisallow: /*a*a*a*a*a*a*a*X", "/" + "a" * 2000)[0]


async def test_transport_exception_never_exposes_remote_content(monkeypatch):
    def fail(*args):
        raise RuntimeError("Authorization: secret_token")

    monkeypatch.setattr(reader, "get", fail)
    with pytest.raises(reader.DownloadError, match="^network$"):
        await reader.download(URL, TITLE, NOW, policy())
