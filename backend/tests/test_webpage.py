"""Article page downloads: which addresses may be requested, and what is read from them.

LocalNet stands in for the internet: real servers on 127.0.0.1 that answer for the public
addresses given in the test. The code under test does its real address check and never knows.
"""

import asyncio
import gzip
import shutil
import ssl
import subprocess
import time
import zlib
from collections.abc import Callable

import httpx
import pytest

from app import webpage
from app.webpage import (
    PAGE_MAX_BYTES,
    PageReader,
    PageRefused,
    html_to_text,
    is_public_address,
    parse_page_url,
)

NEWS_IP, OTHER_IP, INTERNAL_IP = "93.184.215.14", "93.184.215.15", "10.0.0.5"
DNS = {
    "news.test": [NEWS_IP],
    "other.test": [OTHER_IP],
    "internal.test": [INTERNAL_IP],
    "mixed.test": [NEWS_IP, INTERNAL_IP],
}
SENTENCE = "The wall is far too narrow to be seen from orbit with the naked eye."
PAGE = f"<html><body><p>{SENTENCE}</p></body></html>".encode()
HTML = {"Content-Type": "text/html; charset=utf-8"}

Answer = tuple[int, dict[str, str], bytes]


async def fake_dns(host: str, port: int) -> list[str]:
    return DNS.get(host, [host])  # an address stands for itself, as in getaddrinfo


def response(status: int = 200, headers: dict[str, str] | None = None, body: bytes = PAGE):
    return status, HTML | (headers or {}), body


def redirect(location: str) -> Answer:
    return 302, {"Location": location}, b""


class LocalServer:
    """A real HTTP or HTTPS server on 127.0.0.1 that keeps the requests it got."""

    def __init__(self, answer: Callable[[str], Answer], tls: ssl.SSLContext | None = None):
        self.answer = answer
        self.tls = tls
        self.requests: list[tuple[str, dict[str, str]]] = []
        self.server_names: list[str | None] = []

    async def __aenter__(self) -> "LocalServer":
        if self.tls:
            self.tls.sni_callback = lambda _s, name, _c: self.server_names.append(name)
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0, ssl=self.tls)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_: object) -> None:
        self._server.close()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:  # keeps the connection open, like most sites
                head = (await reader.readuntil(b"\r\n\r\n")).decode()
                first, *lines = head.strip().split("\r\n")
                headers = {k.lower(): v for k, v in (line.split(": ", 1) for line in lines)}
                path = first.split()[1]
                self.requests.append((path, headers))
                status, out, body = self.answer(path)
                out = {"Content-Length": str(len(body))} | out
                writer.write(f"HTTP/1.1 {status} X\r\n".encode())
                writer.write("".join(f"{k}: {v}\r\n" for k, v in out.items()).encode() + b"\r\n")
                writer.write(body)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()


class LocalNet(httpx.AsyncBaseTransport):
    """Connects to local servers in place of the addresses it is given, and keeps those."""

    def __init__(self, servers: dict[str, LocalServer], verify: ssl.SSLContext | bool = True):
        self.servers = servers
        self.addresses: list[str] = []
        self.real = httpx.AsyncHTTPTransport(
            verify=verify, limits=httpx.Limits(max_keepalive_connections=0)
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.addresses.append(request.url.host)
        if request.url.host not in self.servers:
            raise httpx.ConnectError("no such host")
        request.url = request.url.copy_with(
            host="127.0.0.1", port=self.servers[request.url.host].port
        )
        return await self.real.handle_async_request(request)


def page(body: bytes = PAGE) -> httpx.Response:
    """For a mock transport: a response whose body is still to be read, like a real one."""
    return httpx.Response(200, headers=HTML, stream=httpx.ByteStream(body))


def fake_net(handler: Callable[[httpx.Request], httpx.Response], dns=fake_dns) -> PageReader:
    return PageReader(resolve=dns, transport=httpx.MockTransport(handler))


# ---- which addresses are public
@pytest.mark.parametrize(
    "address,public",
    [
        ("93.184.215.14", True),
        ("2606:4700::1111", True),
        ("127.0.0.1", False),
        ("0.0.0.0", False),
        ("10.0.0.5", False),
        ("172.16.0.1", False),
        ("192.168.1.1", False),
        ("169.254.169.254", False),  # cloud metadata
        ("100.64.0.1", False),  # shared address space
        ("100.100.100.200", False),  # cloud metadata
        ("192.0.0.192", False),  # cloud metadata
        ("168.63.129.16", False),  # Azure's internal services
        ("198.18.0.1", False),
        ("224.0.0.1", False),  # multicast
        ("239.1.1.1", False),
        ("240.0.0.1", False),
        ("255.255.255.255", False),
        ("::1", False),
        ("::", False),
        ("::127.0.0.1", False),
        ("::ffff:127.0.0.1", False),  # IPv4 inside IPv6
        ("::ffff:10.0.0.5", False),
        ("::ffff:93.184.215.14", True),
        ("64:ff9b::a00:5", False),  # NAT64 for 10.0.0.5
        ("64:ff9b::a9fe:a9fe", False),
        ("64:ff9b::5db8:d70e", True),
        ("64:ff9b:1::1", False),
        ("2002:a00:5::", False),  # 6to4 for 10.0.0.5
        ("2001:0:a00:5::", False),  # Teredo
        ("fe80::1", False),
        ("fe80::1%eth0", False),
        ("fd00:ec2::254", False),
        ("fec0::1", False),
        ("ff02::1", False),
        ("2001:db8::1", False),
        ("example.com", False),
        ("", False),
    ],
)
def test_is_public_address(address, public):
    assert is_public_address(address) is public


@pytest.mark.parametrize(
    "url,ok",
    [
        ("https://example.com/a", True),
        ("http://example.com:80/a", True),
        ("https://example.com:443/a", True),
        ("https://example.com:8443/a", False),
        ("http://example.com:22/", False),
        ("https://user:pw@example.com/a", False),
        ("https://user@example.com/a", False),
        ("http://example.com\\@internal.test/", False),
        ("http://localhost/x", False),
        ("http://localhost./x", False),
        ("http://metadata.google.internal/x", False),
        ("ftp://example.com/x", False),
        ("file:///etc/passwd", False),
        ("//example.com/x", False),
        ("https:///x", False),
        ("not a url", False),
        ("http://a\r\nX: y/", False),
    ],
)
def test_parse_page_url(url, ok):
    if ok:
        assert parse_page_url(url).host == "example.com"
    else:
        with pytest.raises(PageRefused):
            parse_page_url(url)


# ---- the check before every request
@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://internal.test/",
        "http://mixed.test/",  # one public and one private address
    ],
)
async def test_page_on_an_internal_address_is_never_requested(url):
    seen: list[httpx.Request] = []
    pages = fake_net(lambda r: seen.append(r) or page())
    with pytest.raises(PageRefused):
        await pages.text(url)
    assert seen == []


@pytest.mark.parametrize("host", ["127.1", "2130706433", "0x7f.0.0.1", "0"])
async def test_other_spellings_of_loopback_are_refused(host):
    """The real resolver: it needs no DNS for these."""
    seen: list[httpx.Request] = []
    pages = PageReader(transport=httpx.MockTransport(lambda r: seen.append(r)))
    with pytest.raises((PageRefused, OSError)):
        await pages.text(f"http://{host}/")
    assert seen == []


async def test_request_goes_to_the_checked_address_with_the_name_of_the_site():
    """DNS is asked once per request, so a second, different answer has no effect."""
    answers = [[NEWS_IP], [INTERNAL_IP]]
    seen: list[httpx.Request] = []

    async def changing_dns(host: str, port: int) -> list[str]:
        assert (host, port) == ("news.test", 443)
        return answers.pop(0)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return page()

    pages = fake_net(handler, changing_dns)
    assert await pages.text("https://news.test/a?b=1#c") == SENTENCE
    [request] = seen
    assert request.url.host == NEWS_IP and request.url.raw_path == b"/a?b=1"
    assert request.headers["host"] == "news.test"
    assert request.extensions["sni_hostname"] == "news.test"
    with pytest.raises(PageRefused):
        await pages.text("https://news.test/a")
    assert len(seen) == 1


async def test_second_address_is_tried_when_the_first_does_not_connect():
    tried: list[str] = []

    async def two(host: str, port: int) -> list[str]:
        return ["2606:4700::1111", NEWS_IP, OTHER_IP]

    def handler(request: httpx.Request) -> httpx.Response:
        tried.append(request.url.host)
        if len(tried) == 1:
            raise httpx.ConnectError("refused")
        return page()

    assert await fake_net(handler, two).text("https://news.test/") == SENTENCE
    assert tried == [NEWS_IP, OTHER_IP]  # IPv4 first


async def test_unknown_host_raises():
    async def no_dns(host: str, port: int) -> list[str]:
        raise OSError("Name or service not known")

    with pytest.raises(OSError):
        await fake_net(lambda r: httpx.Response(200), no_dns).text("https://nowhere.test/")


# ---- redirects, against real local servers
@pytest.mark.parametrize(
    "location",
    [
        "http://internal.test/secret",
        f"http://{INTERNAL_IP}/secret",
        "http://mixed.test/secret",
        f"http://[::ffff:{INTERNAL_IP}]/secret",
        "http://news.test:8080/secret",
        "http://u:p@internal.test/secret",
        "file:///etc/passwd",
    ],
)
async def test_redirect_to_an_internal_address_is_never_requested(location):
    async with (
        LocalServer(lambda path: redirect(location)) as news,
        LocalServer(lambda path: response()) as internal,
    ):
        net = LocalNet({NEWS_IP: news, INTERNAL_IP: internal})
        with pytest.raises(PageRefused):
            await PageReader(resolve=fake_dns, transport=net).text("http://news.test/a")
        assert [path for path, _ in news.requests] == ["/a"]
        assert internal.requests == [] and net.addresses == [NEWS_IP]


async def test_the_internal_server_of_these_tests_can_be_reached(monkeypatch):
    """Without the check the same redirect does arrive, so the test above proves something."""
    monkeypatch.setattr(webpage, "is_public_address", lambda _: True)
    async with (
        LocalServer(lambda path: redirect("http://internal.test/secret")) as news,
        LocalServer(lambda path: response()) as internal,
    ):
        net = LocalNet({NEWS_IP: news, INTERNAL_IP: internal})
        assert await PageReader(resolve=fake_dns, transport=net).text("http://news.test/a")
        assert [path for path, _ in internal.requests] == ["/secret"]


async def test_redirects_are_followed_without_cookies():
    steps = {"/a": {"Location": "/b"}, "/b": {"Location": "http://other.test/c"}}
    async with (
        LocalServer(lambda path: (301, steps[path] | {"Set-Cookie": "id=1"}, b"")) as news,
        LocalServer(lambda path: response()) as other,
    ):
        net = LocalNet({NEWS_IP: news, OTHER_IP: other})
        text = await PageReader(resolve=fake_dns, transport=net).text("http://news.test/a")
    assert text == SENTENCE
    assert [path for path, _ in news.requests] == ["/a", "/b"]
    [(path, headers)] = other.requests
    assert path == "/c" and headers["host"] == "other.test"
    assert all("cookie" not in h for _, h in news.requests + other.requests)


async def test_a_redirect_may_have_letters_that_are_not_ascii():
    """Not allowed, but servers send it."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.raw_path.decode())
        location = [(b"Location", "/über?q=ß".encode())]
        return httpx.Response(302, headers=location) if len(seen) == 1 else page()

    assert await fake_net(handler).text("https://news.test/a") == SENTENCE
    assert seen == ["/a", "/%C3%BCber?q=%C3%9F"]


async def test_redirect_loop_stops_after_three_redirects():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(302, headers={"Location": f"/{len(seen)}"})

    with pytest.raises(PageRefused, match="redirects"):
        await fake_net(handler).text("https://news.test/0")
    assert seen == ["/0", "/1", "/2", "/3"]


# ---- TLS
@pytest.fixture(scope="module")
def news_certificate(tmp_path_factory) -> tuple[str, str]:
    """(certificate, key) files for news.test, made on the spot so no key is in the repo."""
    if not shutil.which("openssl"):
        pytest.skip("needs the openssl command")
    folder = tmp_path_factory.mktemp("tls")
    cert, key = str(folder / "cert.pem"), str(folder / "key.pem")
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
         "-nodes", "-days", "2", "-subj", "/CN=news.test",
         "-addext", "subjectAltName=DNS:news.test", "-keyout", key, "-out", cert],
        check=True, capture_output=True,
    )  # fmt: skip
    return cert, key


async def test_tls_uses_the_name_of_the_site_not_the_address(news_certificate):
    cert, key = news_certificate
    server_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_tls.load_cert_chain(cert, key)
    trusting = ssl.create_default_context(cafile=cert)

    async with LocalServer(lambda path: response(), server_tls) as server:
        net = LocalNet({NEWS_IP: server, OTHER_IP: server}, verify=trusting)
        pages = PageReader(resolve=fake_dns, transport=net)
        assert await pages.text("https://news.test/a") == SENTENCE
        assert server.server_names == ["news.test"]
        assert server.requests[0][1]["host"] == "news.test"
        # Another site on the same server: the certificate is not for it, and the connection made
        # for news.test is not used again.
        with pytest.raises(httpx.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
            await pages.text("https://other.test/a")
        assert server.server_names == ["news.test", "other.test"] and len(server.requests) == 1

        untrusting = LocalNet({NEWS_IP: server})
        with pytest.raises(httpx.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
            await PageReader(resolve=fake_dns, transport=untrusting).text("https://news.test/a")


async def test_default_transport_never_reuses_a_connection():
    """Requests name the address, so a kept connection would serve any site on that address."""
    async with LocalServer(lambda path: response()) as server:
        transport = PageReader()._transport
        for _ in range(2):
            res = await transport.handle_async_request(
                httpx.Request("GET", f"http://127.0.0.1:{server.port}/")
            )
            await res.aread()
            await res.aclose()
            assert transport._pool.connections == []


async def test_proxy_in_the_environment_is_not_used(monkeypatch):
    async with (
        LocalServer(lambda path: response()) as news,
        LocalServer(lambda path: response()) as proxy,
    ):
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
            monkeypatch.setenv(name, f"http://127.0.0.1:{proxy.port}")
        for name in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setattr(webpage, "is_public_address", lambda a: a == "127.0.0.1")
        monkeypatch.setattr(webpage, "WEB_PORTS", (news.port,))

        async def loopback(host: str, port: int) -> list[str]:
            return ["127.0.0.1"]

        pages = PageReader(resolve=loopback)  # the real transport of the app
        assert await pages.text(f"http://news.test:{news.port}/a") == SENTENCE
        assert news.requests[0][1]["host"] == f"news.test:{news.port}"
        assert proxy.requests == []


# ---- what is read
async def read(answer: Answer) -> str:
    async with LocalServer(lambda path: answer) as server:
        net = LocalNet({NEWS_IP: server})
        return await PageReader(resolve=fake_dns, transport=net).text("http://news.test/a")


async def test_gzip_page_is_read():
    assert await read(response(headers={"Content-Encoding": "gzip"}, body=gzip.compress(PAGE)))


@pytest.mark.parametrize(
    "answer",
    [
        response(404),
        response(500),
        (302, HTML, PAGE),  # a redirect to nowhere
        response(headers={"Content-Type": "application/pdf"}),
        response(headers={"Content-Type": "application/json"}),
        (200, {}, PAGE),
        response(headers={"Content-Encoding": "br"}),
        response(headers={"Content-Encoding": "gzip, gzip"}),
    ],
)
async def test_answers_that_are_not_an_html_page_are_refused(answer):
    with pytest.raises(PageRefused):
        await read(answer)


async def test_broken_gzip_raises_and_does_not_hang():
    with pytest.raises(zlib.error):
        await read(response(headers={"Content-Encoding": "gzip"}, body=b"not gzip at all"))


async def test_size_cap_counts_unpacked_bytes(monkeypatch):
    sizes: list[int] = []
    monkeypatch.setattr(webpage, "html_to_text", lambda html: sizes.append(len(html)) or "")
    bomb = gzip.compress(b"a" * 100_000_000)  # about 100 kB on the wire
    await read(response(headers={"Content-Encoding": "gzip"}, body=bomb))
    await read(response(body=b"b" * (PAGE_MAX_BYTES + 1000)))
    assert sizes == [PAGE_MAX_BYTES, PAGE_MAX_BYTES]


async def test_unpacking_never_goes_past_the_cap(monkeypatch):
    """The bomb is not unpacked first and cut afterwards."""
    largest = 0
    real = zlib.decompressobj

    class Watched:
        def __init__(self, *args, **kwargs):
            self.inner = real(*args, **kwargs)

        @property
        def eof(self) -> bool:
            return self.inner.eof

        def decompress(self, data: bytes, max_length: int) -> bytes:
            nonlocal largest
            out = self.inner.decompress(data, max_length)
            largest = max(largest, len(out))
            return out

    monkeypatch.setattr(webpage.zlib, "decompressobj", Watched)
    bomb = gzip.compress(b"a" * 100_000_000)
    await read(response(headers={"Content-Encoding": "gzip"}, body=bomb))
    assert 0 < largest <= PAGE_MAX_BYTES


async def test_slow_page_is_given_up(monkeypatch):
    monkeypatch.setattr(webpage, "PAGE_TIMEOUT_S", 0.2)

    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(30)
        raise AssertionError

    started = time.monotonic()
    with pytest.raises(TimeoutError):
        await PageReader(resolve=fake_dns, transport=httpx.MockTransport(slow)).text(
            "https://news.test/"
        )
    assert time.monotonic() - started < 5


async def test_charset_of_the_page_is_used_except_slow_codecs():
    text = "Größe und Höhe der Mauer wurden mehrfach überprüft."
    body = f"<p>{text}</p>".encode("latin-1")
    latin = {"Content-Type": "text/html; charset=latin-1"}
    assert await read(response(headers=latin, body=body)) == text
    big = b"<p>" + b"a9" * 700_000 + b"</p>"
    started = time.monotonic()
    await read(response(headers={"Content-Type": "text/html; charset=punycode"}, body=big))
    assert time.monotonic() - started < 5


async def test_a_page_never_holds_half_a_character():
    body = f"<p>{SENTENCE} +2D0-</p>".encode()  # half an emoji in UTF-7
    text = await read(response(headers={"Content-Type": "text/html; charset=utf-7"}, body=body))
    assert text.startswith(SENTENCE) and text.encode()


def test_html_to_text_keeps_article_paragraphs_only():
    text = html_to_text(
        "<html><head><title>x</title><script>var a = 'ignore me, ignore me';</script></head><body>"
        "<nav><p>Home | World | Sport | Weather and many other menu items</p></nav>"
        f"<article><h1>Wall visible from orbit, claim debunked again</h1><p>{SENTENCE}</p>"
        "</article><footer><p>Copyright notice and long legal text goes here.</p></footer></body>"
    )
    assert text == f"Wall visible from orbit, claim debunked again\n\n{SENTENCE}"
