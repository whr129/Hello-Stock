"""Publisher retrieval uses fictional pages and sockets, with no external calls."""

import gzip
import json
import socket
from datetime import UTC, datetime, timedelta
from email.message import Message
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
    return Policy(
        **(
            dict(
                source="fixture",
                publisher="Fixture",
                host="example.org",
                path="/news/",
                rights_ref="fixture permission",
                valid_from=NOW - timedelta(days=1),
                expires=NOW + timedelta(days=1),
                uses={"fetch", "store"},
                quote_limit=0,
            )
            | changes
        )
    )


def page(*, date=STAMP, title=TITLE, body=BODY, extra=""):
    date_tag = f'<meta property="article:published_time" content="{date}">' if date else ""
    return (
        f"<html><head><title>{title}</title>{date_tag}</head>"
        "<main><article>"
        + "".join(f"<p>{p}</p>" for p in body)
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
    responses.extend(
        [
            (200, "text/plain", b"User-agent: *\nCrawl-delay: 2.5", "utf-8"),
            (
                200,
                "text/html",
                page(extra="<footer><p>Contact publisher@example.org</p></footer>"),
                "utf-8",
            ),
        ]
    )
    result = await reader.download(URL, TITLE, NOW, policy())
    assert result.paragraphs == BODY and result.published_at == NOW
    assert calls == [("example.org", "/robots.txt"), ("example.org", "/news/results")]
    assert delays == [2.5]


async def test_structured_matching_article_date_conflict_still_rejects(transport):
    _, responses, _ = transport
    metadata = dict(
        **{"@type": "NewsArticle"}, headline=TITLE, datePublished="2000-01-01T00:00:00Z"
    )
    responses.extend(
        [
            (404, "text/plain", b"", ""),
            (
                200,
                "text/html",
                page(extra=f'<script type="application/ld+json">{json.dumps(metadata)}</script>'),
                "utf-8",
            ),
        ]
    )
    with pytest.raises(reader.DownloadError, match="ambiguous_date"):
        await reader.download(URL, TITLE, NOW, policy())


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org/news/%252fprivate",
        "https://example.org.evil.test/news/a",
    ],
)
async def test_ambiguous_urls_do_not_touch_network(transport, url):
    calls, _, _ = transport
    with pytest.raises(reader.DownloadError):
        await reader.download(url, TITLE, NOW, policy())
    assert calls == []


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        ((200, "text/plain", b"User-agent: *\nDisallow: /news/", ""), "robots_excluded"),
        ((302, "text/plain", b"", ""), "robots_unconfirmed"),
    ],
)
async def test_robots_rejection_stops_before_article(transport, response, reason):
    calls, responses, _ = transport
    responses.append(response)
    with pytest.raises(reader.DownloadError, match=reason):
        await reader.download(URL, TITLE, NOW, policy())
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        ((200, "text/html", page(extra='"isAccessibleForFree":false'), "utf-8"), "restricted"),
        (
            (200, "text/html", page(date=(NOW + timedelta(seconds=1)).isoformat()), "utf-8"),
            "publication_window",
        ),
    ],
)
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


@pytest.mark.parametrize("address", ["169.254.169.254", "fc00::1"])
def test_nonpublic_resolutions_are_never_connected(monkeypatch, address):
    monkeypatch.setattr(
        reader.socket,
        "getaddrinfo",
        lambda *a, **k: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", (address, 443, 0, 0)),
        ],
    )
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
        status=302,
        headers=Message(),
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
    monkeypatch.setattr(
        reader.socket,
        "getaddrinfo",
        lambda *a, **k: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
        ],
    )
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


async def test_transport_exception_never_exposes_remote_content(monkeypatch):
    def fail(*args):
        raise RuntimeError("Authorization: secret_token")

    monkeypatch.setattr(reader, "get", fail)
    with pytest.raises(reader.DownloadError, match="^network$"):
        await reader.download(URL, TITLE, NOW, policy())
