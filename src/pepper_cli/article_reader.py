"""``pepper feed show N --read``: fetch an article's page and pull out its readable text.

Pepper keeps only a feed item's title and url, so the CLI fetches the page itself. This is a
plain third-party GET: a browser-like ``User-Agent``, a per-read timeout and an overall
deadline, a redirect cap and a byte cap (a page cut at the cap is reported as truncated,
never presented as complete), only to public internet addresses (a feed item's link
is third-party text, so a link or redirect to loopback, a private network or a link-local
metadata address is refused before anything is sent, each connection dials an address
that passed that check instead of resolving again, and DNS resolution itself runs
inside the overall deadline), and never the Pepper token, cookies or
any other credential, including username or password user information in the link itself or
in a redirect (the client is built here, apart from the API client). Parsing is the
stdlib ``html.parser``: no new dependency, and no attempt at JavaScript or paywalls; a page
that will not read degrades to :attr:`Article.error`, one line.
"""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import ipaddress
import json
import queue
import re
import socket
import threading
import time
from collections.abc import Callable
from html.parser import HTMLParser
from typing import Any

import httpx

from pepper_cli import api_client

MAX_BYTES = 2_000_000
MAX_REDIRECTS = 5
TIMEOUT_SECONDS = 15.0
#: Statuses followed by hand. ``httpx.Response.is_redirect`` is not used because it also
#: requires a ``Location`` header: a redirect without one must become an article error,
#: not fall through and have its body parsed as the page.
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
#: The whole fetch, body included: the per-read timeout alone lets a page that sends a byte
#: every few seconds run on indefinitely.
DEADLINE_SECONDS = 45.0
DEFAULT_PARAGRAPHS = 12
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0 Safari/537.36 pepper-cli"
)

#: Tests inject a ``httpx.MockTransport`` here; production leaves it ``None``.
_transport: httpx.BaseTransport | None = None


class _NotPublic(Exception):
    """The link (or a redirect) names a host that is not on the public internet."""

    def __init__(self, host: str) -> None:
        super().__init__(host)
        self.host = host


class _TooSlow(Exception):
    """The page took longer than :data:`DEADLINE_SECONDS` to arrive."""


class _InsecureRedirect(Exception):
    """The site answered HTTPS with a redirect to HTTP, which would not be protected."""


class _CredentialUrl(Exception):
    """The link (or a redirect) carries username or password user information.

    ``httpx`` turns URL user information into an ``Authorization`` header, and this reader
    never sends credentials to a third-party site, so such a URL is refused outright
    (never stripped and followed). Carries no URL detail, so nothing about the supplied
    credentials can reach an error message.
    """


def _literal(host: str) -> list[str] | None:
    """``[host]`` when ``host`` is an IP address literal, else ``None``."""
    try:
        return [str(ipaddress.ip_address(host))]
    except ValueError:
        return None


def _resolve(host: str) -> list[str]:
    """Every address ``host`` resolves to (an address literal is itself). Tests replace this."""
    return _literal(host) or [
        str(info[4][0]) for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    ]


def _resolve_bounded(host: str, deadline: float) -> list[str]:
    """``_resolve(host)`` bounded by the time remaining to ``deadline``.

    ``socket.getaddrinfo`` cannot be interrupted once running, so it runs on a
    daemon worker thread and the wait gives up at the deadline (:class:`_TooSlow`);
    the abandoned thread finishes whenever the resolver returns and, being a
    daemon, never holds process shutdown (an executor worker would be joined
    by the interpreter at exit). Resolution is part of the overall fetch
    deadline (#416), not a preliminary that can stall past it.
    """
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise _TooSlow
    box: queue.Queue[tuple[bool, Any]] = queue.Queue(maxsize=1)

    def worker() -> None:
        try:
            box.put((True, _resolve(host)))
        except BaseException as exc:  # delivered to the waiter below, re-raised there
            box.put((False, exc))

    threading.Thread(target=worker, daemon=True).start()
    try:
        ok, value = box.get(timeout=remaining)
    except queue.Empty:
        raise _TooSlow from None
    if not ok:
        raise value
    return value


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def _has_credentials(url: httpx.URL) -> bool:
    """Whether ``url`` carries username or password user information."""
    return bool(url.username or url.password)


def _refuse_non_public(
    request: httpx.Request, *, deadline: float, pinned: dict[str, list[str]]
) -> None:
    """``httpx`` request hook, run for the first request and for every redirect.

    Resolves ``host`` inside the deadline, requires every address to be public,
    and pins the validated address list for the transport: the connection then
    dials an address that passed this check instead of resolving again (#387).

    The host is ``url.raw_host`` decoded: the ASCII IDNA2008 form. ``url.host``
    is the decoded Unicode name, and resolving or handing that to TLS would
    re-encode it with IDNA2003 rules, diverging on deviation domains (for
    example straße.de would resolve and verify as strasse.de).
    """
    host = request.url.raw_host.decode("ascii")
    try:
        addresses = _resolve_bounded(host, deadline)
    except (OSError, UnicodeError) as exc:
        raise httpx.ConnectError(f"could not resolve {host}", request=request) from exc
    if not addresses or not all(_is_public(a) for a in addresses):
        raise _NotPublic(host)
    pinned[host] = list(addresses)


class _PinTransport(httpx.BaseTransport):
    """Connects to pinned addresses instead of resolving its host again.

    Only the URL host is rewritten: the original host rides in the ``Host``
    header and the ``sni_hostname`` extension, so TLS SNI and certificate
    verification still name the real host. Addresses are read live from the
    shared ``pinned`` map on every request, so a later hop back to this host
    dials the addresses that hop validated, not a stale list. Each address is
    tried in order with its timeout capped by the time remaining to the fetch
    deadline, falling through on connect failures (raised before any request
    bytes are sent, during connect/TLS), so one unreachable answer does not
    fail a hostname whose other answers work; at the deadline the retry raises
    :class:`_TooSlow` instead of starting another dial, and a timeout from an
    attempt the deadline shortened also surfaces as ``_TooSlow`` so the fetch
    reports the overall deadline rather than the per-request timeout.
    Requests for any other host are passed through untouched.
    """

    def __init__(
        self,
        inner: httpx.BaseTransport,
        host: str,
        pinned: dict[str, list[str]],
        deadline: float,
    ) -> None:
        self._inner = inner
        self._host = host
        self._pinned = pinned
        self._deadline = deadline

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.raw_host.decode("ascii") != self._host:
            return self._inner.handle_request(request)
        headers = httpx.Headers(request.headers)
        if "host" not in headers:
            # The ASCII form: a decoded Unicode host would fail header encoding
            # and would not be the name a virtual host is configured under.
            host_header = f"[{self._host}]" if ":" in self._host else self._host
            if request.url.port is not None:
                host_header += f":{request.url.port}"
            headers["host"] = host_header
        last_error: httpx.HTTPError | None = None
        for ip in self._pinned.get(self._host, []):
            remaining = self._deadline - time.monotonic()
            if remaining <= 0:
                raise _TooSlow
            extensions = {**request.extensions, "sni_hostname": self._host}
            timeout_ext = request.extensions.get("timeout")
            if isinstance(timeout_ext, dict):
                extensions["timeout"] = {
                    key: min(value, remaining) if isinstance(value, (int, float)) else value
                    for key, value in timeout_ext.items()
                }
            pinned = httpx.Request(
                request.method,
                request.url.copy_with(host=ip),
                headers=headers,
                stream=request.stream,
                extensions=extensions,
            )
            try:
                return self._inner.handle_request(pinned)
            except httpx.TimeoutException as exc:
                # A timeout from an attempt this transport shortened to the
                # remaining budget fired at the overall deadline, not after a
                # fresh per-request wait: surface _TooSlow so fetch() reports
                # the deadline (VR-e03a4695). Other timeouts (a read stall on
                # an unshortened attempt) propagate unchanged.
                if remaining < TIMEOUT_SECONDS or self._deadline - time.monotonic() <= 0:
                    raise _TooSlow from exc
                if isinstance(exc, httpx.ConnectTimeout):
                    last_error = exc
                    continue
                raise
            except httpx.ConnectError as exc:
                last_error = exc
        if self._deadline - time.monotonic() <= 0:
            raise _TooSlow
        assert last_error is not None
        raise last_error

    def close(self) -> None:
        self._inner.close()


class _PinnedClient(httpx.Client):
    """An ``httpx.Client`` that dials pinned addresses for validated hosts.

    Pinning applies only when the default transport would be selected: an
    environment proxy mount still wins untouched (the proxy resolves remotely;
    the request hook has still validated the hostname), and transports injected
    through ``_transport`` that are not ``httpx.HTTPTransport`` keep handling
    their own routing (the mock transports in tests). Every pinned host gets
    its own inner transport from ``inner_factory``: httpcore pools connections
    by the rewritten IP origin, so sharing one pool across hosts would let a
    TLS connection established for one hostname be reused for another host
    sharing its address, under the wrong certificate.
    """

    def __init__(
        self,
        pinned: dict[str, list[str]],
        inner_factory: Callable[[], httpx.BaseTransport],
        *,
        deadline: float,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._pinned = pinned
        self._inner_factory = inner_factory
        self._deadline = deadline
        self._pin_transports: dict[str, _PinTransport] = {}
        self._pins_closed = False

    def _transport_for_url(self, url: httpx.URL) -> httpx.BaseTransport:
        transport = super()._transport_for_url(url)
        host = url.raw_host.decode("ascii")
        if transport is not self._transport or host not in self._pinned:
            return transport
        if host not in self._pin_transports:
            self._pin_transports[host] = _PinTransport(
                self._inner_factory(), host, self._pinned, self._deadline
            )
        return self._pin_transports[host]

    def _close_pins(self) -> None:
        if self._pins_closed:
            return
        self._pins_closed = True
        for transport in self._pin_transports.values():
            transport.close()

    def close(self) -> None:
        self._close_pins()
        super().close()

    def __exit__(self, exc_type=None, exc_value=None, traceback=None) -> None:
        # httpx's __exit__ closes the default transport and mounts directly,
        # bypassing close(), so the per-host pin transports need this too.
        self._close_pins()
        super().__exit__(exc_type, exc_value, traceback)


def _redirect_target(base: httpx.URL, location: str) -> str | None:
    """The absolute http(s) address ``location`` names from ``base``, or ``None``.

    A relative reference is legal and resolves against the redirecting page. An explicit
    http(s) target without a host is refused before joining, because joining would give
    it the redirecting page's host and fetch a different page than the header names. A
    target that is not http or https, or still has no host, cannot be fetched.
    """
    # Reject explicit http(s) URLs with no host (e.g., "https://", "https:///other")
    # before joining, as joining would inherit the base host on some platforms.
    if re.match(r"^https?://(?:/|$)", location):
        return None
    try:
        reference = httpx.URL(location)
    except (httpx.InvalidURL, ValueError):
        return None
    if reference.scheme in {"http", "https"} and not reference.host:
        return None
    try:
        target = base.join(reference)
    except (httpx.InvalidURL, ValueError):
        return None
    if target.scheme not in {"http", "https"} or not target.host:
        return None
    return str(target)


def _stash_redirect_location(response: httpx.Response) -> None:
    """Keep ``Location`` for :func:`fetch`, out of httpx's own redirect handling.

    httpx validates and builds a redirect request even with ``follow_redirects=False``,
    so a malformed target raises a transport error before ``fetch`` can turn it into an
    article error. Redirects are followed by hand, so hiding the header only stops that
    unused build; the value stays on the response for the loop.
    """
    if response.status_code not in _REDIRECT_STATUSES:
        return
    location = response.headers.get("location")
    if location is not None:
        response.extensions["pepper_redirect_location"] = location
        del response.headers["location"]


_SKIP = frozenset(
    {"script", "style", "noscript", "nav", "footer", "aside", "form", "svg", "iframe", "template"}
    | {"button", "select"}
)
_MIN_PARAGRAPH = 25  # shorter lines are captions, bylines and buttons
_REFUSED = {
    401: "needs a login",
    402: "is behind a paywall",
    403: "refused the request (a paywall or bot protection)",
    429: "is rate limiting requests",
}


@dataclasses.dataclass
class Article:
    url: str
    final_url: str | None = None
    title: str | None = None
    description: str | None = None
    author: str | None = None
    published: str | None = None
    site: str | None = None
    paragraphs: list[str] = dataclasses.field(default_factory=list)
    error: str | None = None
    #: True when the response body was cut at :data:`MAX_BYTES` before its end, so the
    #: paragraphs (and any metadata) come from a prefix of the page, not the whole page.
    truncated: bool = False

    def as_json(self, *, limit: int | None = None) -> dict[str, Any]:
        shown = self.paragraphs if limit is None else self.paragraphs[:limit]
        return {
            "url": self.url,
            "final_url": self.final_url,
            "title": self.title,
            "description": self.description,
            "author": self.author,
            "published": self.published,
            "site": self.site,
            "paragraphs": shown,
            "paragraph_count": len(self.paragraphs),
            "error": self.error,
            "truncated": self.truncated,
        }


def _clean(text: str) -> str:
    return " ".join(text.split())


class _Page(HTMLParser):
    """Collects meta tags, the title, JSON-LD blocks and paragraphs (article scope first)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.title = ""
        self.jsonld: list[str] = []
        self.scoped: list[str] = []  # paragraphs inside <article>/<main>
        self.loose: list[str] = []  # every paragraph
        self._skip: dict[str, int] = {}
        self._scope = 0
        self._in_title = False
        self._ld = False
        self._ld_buf: list[str] = []
        self._para: list[str] | None = None

    def _skipping(self) -> bool:
        return any(self._skip.values())

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta":
            key = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if key and a.get("content") and key not in self.meta:
                self.meta[key] = _clean(a["content"])
            return
        if tag == "script" and "ld+json" in a.get("type", "").lower():
            self._ld, self._ld_buf = True, []
        if tag == "title":
            self._in_title = True
        if tag in _SKIP:
            self._skip[tag] = self._skip.get(tag, 0) + 1
        if tag in ("article", "main"):
            self._scope += 1
        if tag == "p" and not self._skipping():
            self._flush()
            self._para = []
        if tag == "br" and self._para is not None:
            self._para.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        if tag == "script" and self._ld:
            self._ld = False
            self.jsonld.append("".join(self._ld_buf))
        if tag in _SKIP and self._skip.get(tag):
            self._skip[tag] -= 1
        if tag in ("article", "main") and self._scope:
            self._flush()
            self._scope -= 1
        if tag == "p":
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._ld:
            self._ld_buf.append(data)
        elif self._in_title:
            self.title += data
        elif self._para is not None and not self._skipping():
            self._para.append(data)

    def _flush(self) -> None:
        if self._para is None:
            return
        text = _clean("".join(self._para))
        self._para = None
        if len(text) >= _MIN_PARAGRAPH:
            self.loose.append(text)
            if self._scope:
                self.scoped.append(text)


def _walk(node: Any, key: str) -> Any:
    """The first value under ``key`` anywhere in a JSON-LD structure."""
    # JSON-LD is third-party text. A recursive walk can exceed the interpreter's depth
    # limit on a deeply nested block even after json.loads() accepted it, so use a stack.
    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            if current.get(key):
                return current[key]
            stack.extend(reversed(list(current.values())))
        elif isinstance(current, list):
            stack.extend(reversed(current))
    return None


def _name(value: Any) -> str | None:
    # Author values can nest dicts and lists as deeply as the rest of the JSON-LD block.
    names: list[str] = []
    stack = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, str):
            if name := _clean(current):
                names.append(name)
        elif isinstance(current, dict):
            nested = current.get("name")
            if nested is not None:
                stack.append(nested)
        elif isinstance(current, list):
            stack.extend(reversed(current))
    return ", ".join(names) or None


def parse(url: str, text: str, *, truncated: bool = False) -> Article:
    """An :class:`Article` from page HTML.

    ``truncated`` says the text is a byte-limited prefix of the page. JSON-LD is then
    ignored entirely: a block cut by the limit can look complete while the structured
    data around it is not, so only complete meta tags and the title from the accepted
    bytes are used. A complete document parses JSON-LD exactly as before.
    """
    page = _Page()
    with contextlib.suppress(Exception):  # lenient parser; a bad page must not crash the command
        page.feed(text)
        page.close()
    ld: list[Any] = []
    if not truncated:
        for block in page.jsonld:
            try:
                ld.append(json.loads(block))
            except (ValueError, RecursionError):
                # Malformed or too deeply nested JSON-LD is metadata we cannot use. The page's
                # title and paragraphs do not depend on it.
                continue
    m = page.meta
    author = m.get("author") or m.get("article:author") or m.get("twitter:creator")
    if not author or author.startswith(("http://", "https://")):
        author = _name(_walk(ld, "author")) or author or None
    return Article(
        url=url,
        title=m.get("og:title") or m.get("twitter:title") or _clean(page.title) or None,
        description=m.get("og:description") or m.get("description") or m.get("twitter:description"),
        author=author,
        published=m.get("article:published_time")
        or m.get("datepublished")
        or m.get("date")
        or (_name(_walk(ld, "datePublished"))),
        site=m.get("og:site_name"),
        paragraphs=page.scoped if len(page.scoped) >= 2 else page.loose,
        truncated=truncated,
    )


def _decode(body: bytes, content_type: str) -> str:
    charset = None
    if m := re.search(r"charset=([\w-]+)", content_type, re.IGNORECASE):
        charset = m.group(1)
    elif m := re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", body[:4096], re.IGNORECASE):
        charset = m.group(1).decode("ascii", "replace")
    try:
        return body.decode(charset or "utf-8", errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def fetch(url: str) -> Article:
    """GET ``url`` and read it; failures come back as ``Article.error``, never an exception."""
    art = Article(url=url)
    if not re.match(r"^https?://", url, re.IGNORECASE):
        art.error = "this item's link is not a web page (http or https) I can fetch"
        return art
    deadline = time.monotonic() + DEADLINE_SECONDS
    cut_short = False  # the last request's timeout was the deadline's remainder, not 15 s
    try:
        # Before the first request: URL user information would become an Authorization
        # header to a third-party site, which this reader never sends credentials to.
        if _has_credentials(httpx.URL(url)):
            raise _CredentialUrl
        pinned: dict[str, list[str]] = {}

        def refuse(request: httpx.Request) -> None:
            nonlocal cut_short
            _refuse_non_public(request, deadline=deadline, pinned=pinned)
            # Resolution consumed part of this hop's budget after httpx froze the
            # per-request timeout: deduct it now so the request cannot overrun the
            # deadline, and let the timeout wording follow the same budget.
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _TooSlow
            timeout_ext = request.extensions.get("timeout")
            if isinstance(timeout_ext, dict):
                request.extensions["timeout"] = {
                    key: min(value, remaining) if isinstance(value, (int, float)) else value
                    for key, value in timeout_ext.items()
                }
            if remaining < TIMEOUT_SECONDS:
                cut_short = True

        client_kwargs: dict[str, Any] = {
            "follow_redirects": False,
            "headers": {"User-Agent": USER_AGENT, "Accept": "text/html,*/*;q=0.5"},
            "event_hooks": {
                "request": [refuse],
                "response": [_stash_redirect_location],
            },
        }
        if _transport is None:
            # Real network path: pin validated addresses (see _PinnedClient), each
            # host over its own fresh inner transport so TLS pools never mix hosts.
            # The client is still built through make_http_client, so construction
            # stays serialized against NO_PROXY probing (#419, #521).
            client_cm = api_client.make_http_client(
                timeout=TIMEOUT_SECONDS,
                client_factory=functools.partial(
                    _PinnedClient, pinned, httpx.HTTPTransport, deadline=deadline
                ),
                **client_kwargs,
            )
        elif isinstance(_transport, httpx.HTTPTransport):
            # An injected HTTPTransport (tests): pinning wraps fresh instances of
            # its class per host; the injected instance itself is never used.
            client_cm = api_client.make_http_client(
                timeout=TIMEOUT_SECONDS,
                client_factory=functools.partial(
                    _PinnedClient,
                    pinned,
                    type(_transport),
                    deadline=deadline,
                    transport=_transport,
                ),
                **client_kwargs,
            )
        else:
            # Any other injected transport (the mock transports in tests) keeps
            # handling its own routing; the hook above still validates every hop.
            client_cm = api_client.make_http_client(
                timeout=TIMEOUT_SECONDS, transport=_transport, **client_kwargs
            )
        with client_cm as client:
            current = url
            # Redirects are followed here, not by httpx: httpx reads every redirect response's
            # body in full, outside the byte cap and the deadline. A redirect is read for its
            # headers only, then closed; each hop passes the public-address check again.
            for hop in range(MAX_REDIRECTS + 1):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise _TooSlow
                cut_short = remaining < TIMEOUT_SECONDS
                with client.stream("GET", current, timeout=min(TIMEOUT_SECONDS, remaining)) as resp:
                    if resp.status_code in _REDIRECT_STATUSES:
                        location = resp.extensions.get("pepper_redirect_location", "").strip()
                        # Resolve against the pre-pin URL: resp.url may already carry
                        # the pinned IP, and a relative redirect must keep the hostname.
                        target = (
                            _redirect_target(httpx.URL(current), location) if location else None
                        )
                        if target is None:
                            art.error = (
                                "the site redirected without a usable Location header; "
                                "open the link in a browser"
                            )
                            return art
                        if hop == MAX_REDIRECTS:
                            raise httpx.TooManyRedirects("too many redirects", request=resp.request)
                        target_url = httpx.URL(target)
                        if _has_credentials(target_url):
                            raise _CredentialUrl
                        if resp.url.scheme == "https" and target_url.scheme == "http":
                            raise _InsecureRedirect
                        current = target
                        continue
                    art.final_url = current
                    if resp.status_code >= 400:
                        why = _REFUSED.get(resp.status_code, f"answered {resp.status_code}")
                        art.error = f"the site {why}; open the link in a browser"
                        return art
                    ctype = resp.headers.get("content-type", "")
                    if ctype and not re.search(r"html|xml|text/plain", ctype, re.IGNORECASE):
                        art.error = f"the link is not a web page ({ctype.split(';')[0].strip()})"
                        return art
                    body = bytearray()
                    truncated = False
                    chunks = resp.iter_bytes()
                    for chunk in chunks:
                        body.extend(chunk)
                        if len(body) > MAX_BYTES:
                            # Stop at once: the cap is crossed, and reading further
                            # could only turn a usable prefix into a fetch failure.
                            truncated = True
                            break
                        if len(body) == MAX_BYTES:
                            # Exactly at the cap, one peek decides (a clean end is not
                            # truncated). A failed peek keeps the prefix as truncated.
                            # Past the deadline the peek is not even attempted: the
                            # kept prefix is far more useful than another stall.
                            if time.monotonic() > deadline:
                                truncated = True
                                break
                            try:
                                next(chunks)
                            except StopIteration:
                                pass
                            except httpx.HTTPError:
                                truncated = True
                            else:
                                truncated = True
                            break
                        if time.monotonic() > deadline:
                            raise _TooSlow
                    truncated = truncated or len(body) > MAX_BYTES
                    break
    except _NotPublic as exc:
        art.error = f"the link points at {exc.host}, which is not a public web address"
        return art
    except _TooSlow:
        art.error = f"the site took longer than {DEADLINE_SECONDS:.0f} seconds to send the page"
        return art
    except _InsecureRedirect:
        art.error = (
            "the site redirected from HTTPS to HTTP, which I will not follow; "
            "open the link in a browser"
        )
        return art
    except _CredentialUrl:
        art.error = (
            "the link contains login credentials, which I will not send to a third-party "
            "site; open the link in a browser"
        )
        return art
    except httpx.TooManyRedirects:
        art.error = f"too many redirects (more than {MAX_REDIRECTS})"
        return art
    except httpx.TimeoutException:
        # cut_short covers hops the DNS hook shortened. The deadline check
        # covers body reads: resp.iter_bytes() runs after _PinTransport has
        # returned headers, so a stall there raises outside its translation,
        # but the read timeout it expires on was shortened to the remaining
        # budget and therefore fires at the overall deadline (VR-e03a4695).
        at_deadline = cut_short or time.monotonic() >= deadline
        art.error = (
            f"the site took longer than {DEADLINE_SECONDS:.0f} seconds to send the page"
            if at_deadline
            else f"the site did not answer within {TIMEOUT_SECONDS:.0f} seconds"
        )
        return art
    except (httpx.HTTPError, httpx.InvalidURL, api_client.ProxyEnvironmentError) as exc:
        art.error = f"could not fetch the page ({type(exc).__name__})"
        return art
    parsed = parse(url, _decode(bytes(body[:MAX_BYTES]), ctype), truncated=truncated)
    parsed.final_url = art.final_url
    if not parsed.paragraphs and not parsed.description:
        parsed.error = "no readable text on the page (it may need JavaScript or a login)"
    return parsed
