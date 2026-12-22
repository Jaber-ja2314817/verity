"""Reads an article page whose address was given by someone else (a news API or a redirect).

Such an address could lead into this server's own network. So every request, redirects included,
resolves the host first, refuses it if any address behind it is not public, and connects to the
address that was checked, so a second DNS answer cannot change it. HTTP_PROXY and HTTPS_PROXY are
not used here: a proxy would look the host up again, after the check.
"""

import asyncio
import codecs
import ipaddress
import socket
import zlib
from collections.abc import Awaitable, Callable
from contextlib import aclosing
from html.parser import HTMLParser
from typing import Any

import httpx

from .jsonutil import whole_text

PAGE_TIMEOUT_S = 10  # DNS, redirects, download and reading the text together
CONNECT_TIMEOUT_S = 4  # leaves time to try a second address
PAGE_MAX_BYTES = 1_500_000  # after decompression
MAX_REDIRECTS = 3
MAX_ADDRESSES = 3  # tried per host
WEB_PORTS = (None, 80, 443)  # None: the scheme's own port
INTERNAL_NAMES = (".localhost", ".local", ".internal")
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; VerityFactCheck/1.0)",
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Encoding": "gzip",
}
SKIP_TAGS = frozenset(
    "script style noscript nav footer header aside form svg iframe button select".split()
)
TEXT_TAGS = frozenset("p h1 h2 h3 h4 li blockquote".split())

GLOBAL_UNICAST_V6 = ipaddress.ip_network("2000::/3")
NAT64 = ipaddress.ip_network("64:ff9b::/96")  # an IPv4 address in the last 32 bits
# Refused although is_global accepts some of them (it depends on the Python version): protocol
# assignments, 6to4 and Teredo tunnels, documentation, and the address Azure's own services
# have inside its machines.
NEVER_A_WEBSITE = tuple(
    ipaddress.ip_network(n)
    for n in ("192.0.0.0/24", "192.88.99.0/24", "168.63.129.16/32", "2001::/23", "2002::/16",
              "3fff::/20")
)  # fmt: skip

# host and port -> every address DNS gives for the host
Resolver = Callable[[str, int], Awaitable[list[str]]]


class PageRefused(Exception):
    """The address or the answer is not something we read."""


# ---- the text of a page ----
class _ArticleText(HTMLParser):
    """Collects the text of paragraphs, headings and list items outside page chrome."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0
        self._block = 0
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in SKIP_TAGS:
            self._skip += 1
        elif tag in TEXT_TAGS and not self._skip:
            self._flush()
            self._block += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
        elif tag in TEXT_TAGS and self._block:
            self._block -= 1
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._block and not self._skip:
            self._buf.append(data)

    def _flush(self) -> None:
        text = " ".join("".join(self._buf).split())
        self._buf = []
        if len(text) >= 25:  # drop captions, buttons and one-word menu items
            self.parts.append(text)


def html_to_text(html: str) -> str:
    parser = _ArticleText()
    try:
        parser.feed(html)
        parser.close()
    except Exception:  # noqa: BLE001 - broken markup: keep whatever was collected
        pass
    parser._flush()
    return "\n\n".join(parser.parts)


# ---- what may be requested ----
def is_public_address(address: str) -> bool:
    """Whether this IP address is an ordinary host on the public internet."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif ip in NAT64:
            ip = ipaddress.IPv4Address(ip.packed[-4:])
        elif ip not in GLOBAL_UNICAST_V6:
            return False
    return ip.is_global and not ip.is_multicast and not any(ip in n for n in NEVER_A_WEBSITE)


def parse_page_url(url: str) -> httpx.URL:
    """The URL if it may be requested as far as its text shows; its host is not looked up yet."""
    try:
        parsed = httpx.URL(url.strip())
    except httpx.InvalidURL as e:
        raise PageRefused("not a valid URL") from e
    host = parsed.host.lower().rstrip(".")
    if parsed.scheme not in ("http", "https") or not host:
        raise PageRefused("not a web address")
    if parsed.userinfo:
        raise PageRefused("credentials in the URL")
    if parsed.port not in WEB_PORTS:
        raise PageRefused("not a web port")
    if host == "localhost" or host.endswith(INTERNAL_NAMES):
        raise PageRefused("internal host name")
    return parsed


async def resolve_host(host: str, port: int) -> list[str]:
    found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(entry[4][0]) for entry in found))


# ---- the download ----
class PageReader:
    def __init__(
        self,
        *,
        resolve: Resolver = resolve_host,
        transport: httpx.AsyncBaseTransport | None = None,  # tests: a fake, or local servers
    ):
        self._resolve = resolve
        # A transport and not an httpx client: a client follows redirects unchecked, keeps cookies
        # and uses the proxies in the environment. No connection is kept for later: requests name
        # the address, so another site on that address would get one opened for the first site.
        self._transport = transport or httpx.AsyncHTTPTransport(
            limits=httpx.Limits(max_keepalive_connections=0)
        )

    async def text(self, url: str) -> str:
        """The article text of an HTML page. Raises PageRefused, TimeoutError, OSError (unknown
        host) or httpx.HTTPError when there is none to be had."""
        async with asyncio.timeout(PAGE_TIMEOUT_S):
            html = await self._html(url)
            return await asyncio.to_thread(html_to_text, html)  # big pages take a while

    async def _html(self, url: str) -> str:
        target = parse_page_url(url)
        for _ in range(MAX_REDIRECTS + 1):
            res = await self._get(target)
            try:
                if not res.has_redirect_location:
                    return await _read_html(res)
                location = res.headers["location"]
            finally:
                await res.aclose()
            target = parse_page_url(_join(target, location))
        raise PageRefused("too many redirects")

    async def _get(self, url: httpx.URL) -> httpx.Response:
        """One request, to an address that was checked. The Host header, the TLS server name and
        the certificate check use the host name of the URL."""
        host = url.raw_host.decode("ascii")
        failure: Exception = PageRefused("host not found")
        for address in await self._checked_addresses(url, host):
            request = httpx.Request(
                "GET",
                url.copy_with(host=address),
                headers=HEADERS | {"Host": url.netloc.decode("ascii")},
                extensions={
                    "sni_hostname": host,
                    "timeout": httpx.Timeout(PAGE_TIMEOUT_S, connect=CONNECT_TIMEOUT_S).as_dict(),
                },
            )
            try:
                return await self._transport.handle_async_request(request)
            except (httpx.ConnectError, httpx.ConnectTimeout) as e:
                failure = e
        raise failure

    async def _checked_addresses(self, url: httpx.URL, host: str) -> list[str]:
        addresses = await self._resolve(host, url.port or (443 if url.scheme == "https" else 80))
        if not all(is_public_address(a) for a in addresses):
            raise PageRefused("the host has an address that is not public")
        # IPv4 first: a server without an IPv6 route is common, one without IPv4 is not.
        return sorted(addresses, key=lambda a: ":" in a)[:MAX_ADDRESSES]


def _join(base: httpx.URL, location: str) -> str:
    try:
        return str(base.join(location))
    except httpx.InvalidURL as e:
        raise PageRefused("redirect to an invalid URL") from e


async def _read_html(res: httpx.Response) -> str:
    if not res.is_success:
        raise PageRefused(f"HTTP {res.status_code}")
    if "html" not in res.headers.get("content-type", "").lower():
        raise PageRefused("not HTML")
    encoding = res.headers.get("content-encoding", "").strip().lower()
    if encoding not in (
        "",
        "identity",
        "gzip",
    ):  # only gzip was offered; this also stops "gzip, gzip"
        raise PageRefused("unexpected content encoding")
    # Not aiter_bytes: httpx unpacks each chunk whole, and one can grow a thousandfold.
    unzip = zlib.decompressobj(wbits=zlib.MAX_WBITS | 16) if encoding == "gzip" else None
    body = bytearray()
    async with aclosing(res.aiter_raw()) as chunks:
        async for chunk in chunks:
            body += unzip.decompress(chunk, PAGE_MAX_BYTES - len(body)) if unzip else chunk
            if len(body) >= PAGE_MAX_BYTES or (unzip and unzip.eof):
                break
    return _decode(bytes(body[:PAGE_MAX_BYTES]), res.encoding or "utf-8")


def _decode(body: bytes, charset: str) -> str:
    """`charset` is the page's own claim, already known to be a codec Python has."""
    if codecs.lookup(charset).name in ("idna", "punycode"):  # not for pages, and very slow
        charset = "utf-8"
    return whole_text(body.decode(charset, errors="replace"))  # UTF-7 can spell half characters
