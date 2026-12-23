"""``article_reader``: fetch limits, no credentials, and reading a page's text (mock HTTP only)."""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import ssl
import threading
import time

import httpx
import pytest

from pepper_cli import article_reader

LONG = "This is a sentence long enough to count as a real paragraph of the article."


def _ld_script(payload: object) -> str:
    return f'<script type="application/ld+json">{json.dumps(payload)}</script>'


PAGE = f"""<!doctype html><html><head>
<title>Fallback title</title>
<meta property="og:title" content="The Real Title">
<meta name="description" content="Plain description">
<meta property="og:description" content="Social description">
<meta property="og:site_name" content="Example News">
<meta property="article:published_time" content="2026-10-16T09:00:00Z">
<script type="application/ld+json">
{{"@type": "NewsArticle", "author": [{{"name": "Ada Writer"}}]}}
</script>
<style>p {{ color: red }}</style></head>
<body>
<nav><p>Subscribe to our newsletter now and never miss a story again</p></nav>
<p>An outside paragraph that is long enough but sits outside the article element.</p>
<article>
<h1>Headline</h1>
<p>{LONG} It has <a href="/x">a link</a> and &amp; an entity &#8217;.</p>
<script>var x = "<p>not a paragraph at all, just script text pretending</p>";</script>
<p>Short.</p>
<p>Second paragraph of the article body, again long enough to be kept.</p>
<aside><p>Related: a sidebar paragraph that is long enough to be kept by mistake.</p></aside>
<p>Third paragraph of the article body, again long enough to be kept.</p>
</article>
<footer><p>Copyright notice that is long enough to count as a paragraph.</p></footer>
</body></html>"""


@pytest.fixture
def web(monkeypatch):
    """Route ``fetch`` through a mock transport; ``web.handler`` sets the answer."""
    seen: list[httpx.Request] = []
    state = {
        "handler": lambda req: httpx.Response(200, text=PAGE, headers={"content-type": "text/html"})
    }

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return state["handler"](request)

    monkeypatch.setattr(article_reader, "_transport", httpx.MockTransport(handle))
    # Test hosts resolve to a public documentation address unless a test says otherwise.
    resolved: dict[str, list[str]] = {}
    monkeypatch.setattr(
        article_reader,
        "_resolve",
        lambda host: resolved.get(host) or article_reader._literal(host) or ["93.184.215.14"],
    )
    return type("Web", (), {"seen": seen, "state": state, "resolved": resolved})


def test_reads_title_meta_author_date_and_article_body(web) -> None:
    art = article_reader.fetch("https://news.example/a")
    assert art.error is None
    assert art.title == "The Real Title"
    assert art.description == "Social description"
    assert art.author == "Ada Writer"  # from JSON-LD
    assert art.published == "2026-10-16T09:00:00Z"
    assert art.site == "Example News"
    # article scope wins; nav, aside, footer, script and short lines are out
    assert art.paragraphs == [
        f"{LONG} It has a link and & an entity ’.",
        "Second paragraph of the article body, again long enough to be kept.",
        "Third paragraph of the article body, again long enough to be kept.",
    ]


def test_inline_elements_preserve_literal_whitespace_and_punctuation() -> None:
    art = article_reader.parse(
        "u",
        "<article><p>Hello<strong>world</strong> and <a>linked</a>, "
        "<em>emphasised</em> text.</p>"
        "<p>Read <strong><em>this</em></strong> carefully: "
        "<code>value</code>!</p></article>",
    )
    assert art.paragraphs == [
        "Helloworld and linked, emphasised text.",
        "Read this carefully: value!",
    ]


def test_inline_markup_does_not_split_words_or_add_wbr_whitespace() -> None:
    art = article_reader.parse(
        "u",
        "<article>"
        "<p><span>T</span>he quick brown fox jumps over the lazy dog.</p>"
        "<p>un<strong>believable</strong> words remain together here.</p>"
        "<p>中文<b>字</b>中文中文中文中文中文中文中文中文中文中文中文中文</p>"
        "<p>foo<wbr>bar is a token that remains joined here.</p>"
        "</article>",
    )
    assert art.paragraphs == [
        "The quick brown fox jumps over the lazy dog.",
        "unbelievable words remain together here.",
        "中文字中文中文中文中文中文中文中文中文中文中文中文中文",
        "foobar is a token that remains joined here.",
    ]


def test_without_an_article_element_every_paragraph_counts() -> None:
    art = article_reader.parse(
        "u", f"<html><body><nav><p>{LONG}</p></nav><div><p>{LONG}</p><p>{LONG} more</p></div>"
    )
    assert art.paragraphs == [LONG, f"{LONG} more"]
    assert art.title is None and art.author is None


def test_a_deeply_nested_json_ld_block_is_walked_without_recursion() -> None:
    payload: object = {"author": "Ada Writer"}
    for _ in range(1500):
        payload = {"wrapper": payload}
    art = article_reader.parse(
        "u",
        "<html><head><title>Deep title</title>"
        f"{_ld_script(payload)}</head><body><article>"
        f"<p>{LONG}</p><p>{LONG} More.</p></article></body></html>",
    )
    assert art.author == "Ada Writer"
    assert art.title == "Deep title"
    assert art.paragraphs == [LONG, f"{LONG} More."]


def test_a_deeply_nested_author_name_is_read_without_recursion() -> None:
    name: object = "Ada Writer"
    for _ in range(1500):
        name = {"name": name}
    art = article_reader.parse(
        "u",
        "<html><head><title>Deep author</title>"
        f"{_ld_script({'author': name})}</head><body><article>"
        f"<p>{LONG}</p><p>{LONG} More.</p></article></body></html>",
    )
    assert art.author == "Ada Writer"
    assert art.title == "Deep author"
    assert art.paragraphs == [LONG, f"{LONG} More."]


def test_json_ld_too_deep_to_decode_is_ignored() -> None:
    too_deep = "[" * 10_000 + "]" * 10_000
    art = article_reader.parse(
        "u",
        '<html><head><title>Too deep</title><script type="application/ld+json">'
        f"{too_deep}</script></head><body><article>"
        f"<p>{LONG}</p><p>{LONG} More.</p></article></body></html>",
    )
    assert art.author is None
    assert art.title == "Too deep"
    assert art.paragraphs == [LONG, f"{LONG} More."]


def test_malformed_deep_json_ld_does_not_hide_normal_metadata_or_text() -> None:
    malformed = "[" * 10_000 + "]" * 9_999
    normal = _ld_script({"@type": "NewsArticle", "author": {"name": "Normal Author"}})
    art = article_reader.parse(
        "u",
        "<html><head><title>Normal title</title>"
        '<script type="application/ld+json">'
        f"{malformed}</script>"
        f"{normal}</head><body><article>"
        f"<p>{LONG}</p><p>{LONG} More.</p></article></body></html>",
    )
    assert art.author == "Normal Author"
    assert art.title == "Normal title"
    assert art.paragraphs == [LONG, f"{LONG} More."]


def test_meta_author_wins_over_json_ld_and_title_tag_is_the_fallback() -> None:
    art = article_reader.parse(
        "u",
        '<title> Only   title </title><meta name="author" content="Meta Person">'
        '<script type="application/ld+json">not json</script>',
    )
    assert art.author == "Meta Person" and art.title == "Only title"


def test_sends_a_browser_user_agent_and_no_credentials(web) -> None:
    article_reader.fetch("https://news.example/a")
    req = web.seen[0]
    assert req.headers["user-agent"].startswith("Mozilla/5.0")
    for name in ("authorization", "cookie", "x-api-key"):
        assert name not in req.headers


@pytest.mark.parametrize(
    "url",
    [
        "https://user:secretpass@example.com/article",
        "https://user@example.com/article",
        "https://:secretpass@example.com/article",
    ],
)
def test_a_link_with_login_credentials_is_refused_before_any_request(web, url) -> None:
    art = article_reader.fetch(url)
    assert art.error and "login credentials" in art.error and "\n" not in art.error
    assert web.seen == []  # nothing was sent, so no Authorization header went out either


@pytest.mark.parametrize(
    "location",
    [
        "https://user:secretpass@inner.example/story",
        "https://user@inner.example/story",
        "//user:secretpass@inner.example/story",
    ],
)
def test_a_redirect_carrying_login_credentials_is_not_followed(web, location) -> None:
    web.state["handler"] = lambda req: httpx.Response(302, headers={"location": location})
    art = article_reader.fetch("https://news.example/a")
    assert art.error and "login credentials" in art.error
    # Only the first page was fetched: the credential-bearing destination never got a request.
    assert [str(r.url) for r in web.seen] == ["https://news.example/a"]
    assert all("authorization" not in r.headers for r in web.seen)


def test_a_credential_refusal_echoes_no_credentials(web, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    initial = article_reader.fetch("https://user:secretpass@example.com/article")
    web.state["handler"] = lambda req: httpx.Response(
        302, headers={"location": "https://user:secretpass@inner.example/story"}
    )
    redirected = article_reader.fetch("https://news.example/a")
    for art in (initial, redirected):
        assert art.error and "login credentials" in art.error
        assert "secretpass" not in art.error
        assert "user:" not in art.error
    assert "secretpass" not in caplog.text


def test_credential_free_urls_and_redirects_still_work(web) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/old":
            return httpx.Response(302, headers={"location": "/new"})
        return httpx.Response(200, text=PAGE, headers={"content-type": "text/html"})

    web.state["handler"] = handler
    art = article_reader.fetch("https://news.example/old")
    assert art.error is None
    assert art.final_url == "https://news.example/new"
    assert all("authorization" not in r.headers for r in web.seen)


@pytest.mark.parametrize(
    ("status", "words"),
    [(403, "paywall or bot"), (402, "paywall"), (401, "login"), (429, "rate"), (500, "500")],
)
def test_refusals_are_one_clear_line(web, status, words) -> None:
    web.state["handler"] = lambda req: httpx.Response(status)
    art = article_reader.fetch("https://news.example/a")
    assert art.error and words in art.error and "\n" not in art.error
    assert art.paragraphs == []


def test_non_html_and_non_http_links_are_declined(web) -> None:
    web.state["handler"] = lambda req: httpx.Response(
        200, content=b"%PDF", headers={"content-type": "application/pdf"}
    )
    assert "not a web page" in (article_reader.fetch("https://x.example/a.pdf").error or "")
    assert "not a web page" in (article_reader.fetch("ftp://x.example/a").error or "")
    assert len(web.seen) == 1  # the ftp link never went out


def test_a_page_with_nothing_readable_says_so(web) -> None:
    web.state["handler"] = lambda req: httpx.Response(
        200, text="<html><body><div id=app></div><script>boot()</script></body></html>"
    )
    art = article_reader.fetch("https://spa.example/")
    assert art.error and "no readable text" in art.error


def test_redirects_are_followed_and_capped(web) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/loop":
            return httpx.Response(302, headers={"location": "/loop"})
        if req.url.path == "/old":
            return httpx.Response(301, headers={"location": "/new"})
        return httpx.Response(200, text=PAGE, headers={"content-type": "text/html"})

    web.state["handler"] = handler
    ok = article_reader.fetch("https://news.example/old")
    assert ok.final_url == "https://news.example/new" and ok.error is None
    looped = article_reader.fetch("https://news.example/loop")
    assert looped.error and "redirects" in looped.error


def test_an_https_to_http_redirect_is_refused_before_the_next_request(web) -> None:
    web.state["handler"] = lambda req: httpx.Response(
        302, headers={"location": "http://plain.example/story"}
    )
    art = article_reader.fetch("https://news.example/a")
    assert art.error and "HTTPS to HTTP" in art.error
    assert [str(r.url) for r in web.seen] == ["https://news.example/a"]


def test_a_downgrade_on_a_later_hop_is_refused(web) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "news.example":
            return httpx.Response(302, headers={"location": "https://inner.example/x"})
        return httpx.Response(302, headers={"location": "http://plain.example/x"})

    web.state["handler"] = handler
    art = article_reader.fetch("https://news.example/a")
    assert art.error and "HTTPS to HTTP" in art.error
    assert [str(r.url) for r in web.seen] == [
        "https://news.example/a",
        "https://inner.example/x",
    ]


def test_an_https_to_https_redirect_is_still_followed(web) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "news.example":
            return httpx.Response(301, headers={"location": "https://inner.example/story"})
        return httpx.Response(200, text=PAGE, headers={"content-type": "text/html"})

    web.state["handler"] = handler
    art = article_reader.fetch("https://news.example/a")
    assert art.error is None
    assert art.final_url == "https://inner.example/story"
    assert [str(r.url) for r in web.seen] == [
        "https://news.example/a",
        "https://inner.example/story",
    ]


def test_an_http_origin_page_is_still_read(web) -> None:
    web.state["handler"] = lambda req: httpx.Response(
        200, text=PAGE, headers={"content-type": "text/html"}
    )
    art = article_reader.fetch("http://news.example/a")
    assert art.error is None
    assert [str(r.url) for r in web.seen] == ["http://news.example/a"]


def test_a_bad_proxy_environment_is_a_fetch_error_not_an_exception(web, monkeypatch) -> None:
    """#419: with no injected transport, a malformed NO_PROXY reaches the client
    factory and degrades to a fetch error; nothing is sent."""
    for name in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "[fe80::1]")
    try:
        httpx.Client().close()
    except (httpx.InvalidURL, ValueError):
        pass
    else:
        pytest.skip("this httpx accepts the malformed NO_PROXY entry")
    monkeypatch.setattr(article_reader, "_transport", None)
    art = article_reader.fetch("https://news.example/a")
    assert art.error == "could not fetch the page (ProxyEnvironmentError)"
    assert web.seen == []


def test_an_http_origin_may_redirect_to_http_and_https(web) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/to-http":
            return httpx.Response(302, headers={"location": "http://plain.example/story"})
        if req.url.path == "/to-https":
            return httpx.Response(302, headers={"location": "https://secure.example/story"})
        return httpx.Response(200, text=PAGE, headers={"content-type": "text/html"})

    web.state["handler"] = handler
    plain = article_reader.fetch("http://news.example/to-http")
    assert plain.error is None and plain.final_url == "http://plain.example/story"
    secure = article_reader.fetch("http://news.example/to-https")
    assert secure.error is None and secure.final_url == "https://secure.example/story"
    assert [str(r.url) for r in web.seen] == [
        "http://news.example/to-http",
        "http://plain.example/story",
        "http://news.example/to-https",
        "https://secure.example/story",
    ]


def test_timeouts_and_connection_errors_degrade(web) -> None:
    def boom(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=req)

    web.state["handler"] = boom
    assert "did not answer" in (article_reader.fetch("https://slow.example/").error or "")

    def down(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=req)

    web.state["handler"] = down
    assert "could not fetch" in (article_reader.fetch("https://down.example/").error or "")


def test_body_is_capped(web, monkeypatch) -> None:
    monkeypatch.setattr(article_reader, "MAX_BYTES", 400)
    head = f"<article><p>{LONG}</p><p>Second paragraph, long enough to be kept as one.</p>"
    web.state["handler"] = lambda req: httpx.Response(
        200, text=head + "<p>" + "x" * 5000 + "</p>", headers={"content-type": "text/html"}
    )
    art = article_reader.fetch("https://big.example/")
    assert art.paragraphs[0] == LONG
    assert all(len(p) < 1000 for p in art.paragraphs)
    assert art.truncated is True
    assert art.as_json()["truncated"] is True


def test_truncation_is_reported_and_content_after_the_cap_is_absent(web, monkeypatch) -> None:
    monkeypatch.setattr(article_reader, "MAX_BYTES", 512)
    body = (
        f"<html><head><title>T</title></head><body><article><p>{LONG}</p><p>{LONG}</p>"
        "<p>"
        + "x" * 600
        + "</p><p>CLOSINGMARKER paragraph after the cap.</p>"
        + "</article></body></html>"
    )
    web.state["handler"] = lambda req: httpx.Response(
        200, text=body, headers={"content-type": "text/html"}
    )
    art = article_reader.fetch("https://big.example/")
    assert art.truncated is True
    assert art.as_json()["truncated"] is True
    joined = "\n".join(art.paragraphs)
    assert LONG in joined
    assert "CLOSINGMARKER" not in joined


def test_a_body_ending_exactly_at_the_cap_is_not_truncated(web, monkeypatch) -> None:
    monkeypatch.setattr(article_reader, "MAX_BYTES", 512)
    head = f"<html><head><title>T</title></head><body><article><p>{LONG}</p>"
    tail = "</article></body></html>"
    filler = "x" * (512 - len(head) - len(tail) - len("<!--") - len("-->"))
    body = head + f"<!--{filler}-->" + tail
    assert len(body.encode()) == 512
    web.state["handler"] = lambda req: httpx.Response(
        200, text=body, headers={"content-type": "text/html"}
    )
    art = article_reader.fetch("https://big.example/")
    assert art.truncated is False
    assert art.paragraphs == [LONG]


def test_a_stream_past_the_cap_is_not_read_further(web, monkeypatch) -> None:
    """VR-17b3dc75: crossing the cap stops the read; a stalled next chunk cannot
    turn the already-received prefix into a fetch failure."""
    monkeypatch.setattr(article_reader, "MAX_BYTES", 512)
    pulled: list[bool] = []

    def gen():
        yield (f"<article><p>{LONG}</p><p>" + "x" * 600 + "</p></article>").encode()
        pulled.append(True)
        raise httpx.ReadTimeout("stalled after cap")

    web.state["handler"] = lambda req: httpx.Response(
        200, content=gen(), headers={"content-type": "text/html"}
    )
    art = article_reader.fetch("https://big.example/")
    assert art.error is None
    assert art.truncated is True
    assert LONG in art.paragraphs
    assert pulled == []


def test_a_timed_out_peek_at_the_exact_cap_keeps_the_prefix(web, monkeypatch) -> None:
    """Codex P2 on #494: deciding the exact-cap case must not lose the prefix when
    the deciding read stalls; the kept bytes are reported as truncated instead."""
    monkeypatch.setattr(article_reader, "MAX_BYTES", 512)
    head = f"<html><head><title>T</title></head><body><article><p>{LONG}</p>"
    tail = "</article></body></html>"
    filler = "x" * (512 - len(head) - len(tail) - len("<!--") - len("-->"))
    page = (head + f"<!--{filler}-->" + tail).encode()
    assert len(page) == 512

    def gen():
        yield page
        raise httpx.ReadTimeout("stalled at cap")

    web.state["handler"] = lambda req: httpx.Response(
        200, content=gen(), headers={"content-type": "text/html"}
    )
    art = article_reader.fetch("https://big.example/")
    assert art.error is None
    assert art.truncated is True
    assert art.paragraphs == [LONG]


def test_peek_at_the_exact_cap_is_skipped_once_the_deadline_has_passed(web, monkeypatch) -> None:
    """Greptile P2 on #494: at/past the deadline the exact-cap peek is not attempted;
    the kept prefix is returned as truncated instead of stalling on another read."""
    monkeypatch.setattr(article_reader, "MAX_BYTES", 512)
    head = f"<html><head><title>T</title></head><body><article><p>{LONG}</p>"
    tail = "</article></body></html>"
    filler = "x" * (512 - len(head) - len(tail) - len("<!--") - len("-->"))
    page = (head + f"<!--{filler}-->" + tail).encode()
    assert len(page) == 512
    pulled: list[bool] = []

    def gen():
        yield page
        pulled.append(True)
        yield b"more"

    web.state["handler"] = lambda req: httpx.Response(
        200, content=gen(), headers={"content-type": "text/html"}
    )
    clock = iter([0.0, 0.0, 0.0, 0.0, 100.0])
    monkeypatch.setattr(article_reader.time, "monotonic", lambda: next(clock))
    art = article_reader.fetch("https://big.example/")
    assert art.error is None
    assert art.truncated is True
    assert art.paragraphs == [LONG]
    assert pulled == []


def test_parse_truncated_ignores_json_ld_but_keeps_complete_meta() -> None:
    ld = _ld_script(
        {
            "@type": "NewsArticle",
            "author": [{"name": "LD Author"}],
            "datePublished": "2026-01-02T00:00:00Z",
        }
    )
    with_meta = (
        '<html><head><meta name="author" content="Meta Author">'
        + ld
        + f"</head><body><article><p>{LONG}</p><p>{LONG} More.</p></article></body></html>"
    )
    full = article_reader.parse("u", with_meta)
    assert full.author == "Meta Author" and full.published == "2026-01-02T00:00:00Z"
    assert full.truncated is False
    cut = article_reader.parse("u", with_meta, truncated=True)
    assert cut.truncated is True
    assert cut.author == "Meta Author"  # the complete meta tag still counts
    assert cut.published is None  # JSON-LD-only fields are not treated as complete

    without_meta = with_meta.replace('<meta name="author" content="Meta Author">', "")
    assert article_reader.parse("u", without_meta).author == "LD Author"
    assert article_reader.parse("u", without_meta, truncated=True).author is None


def test_charset_from_header_is_honoured(web) -> None:
    body = f"<article><p>{LONG} café crème</p><p>{LONG}</p></article>".encode("latin-1")
    web.state["handler"] = lambda req: httpx.Response(
        200, content=body, headers={"content-type": "text/html; charset=iso-8859-1"}
    )
    assert "café crème" in article_reader.fetch("https://old.example/").paragraphs[0]


def test_as_json_limits_paragraphs_but_counts_all() -> None:
    art = article_reader.Article(url="u", paragraphs=["a", "b", "c"])
    data = art.as_json(limit=2)
    assert data["paragraphs"] == ["a", "b"] and data["paragraph_count"] == 3
    assert json.loads(json.dumps(art.as_json()))["paragraphs"] == ["a", "b", "c"]


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://100.100.100.100/",
    ],
)
def test_a_link_to_a_non_public_address_is_refused_before_any_request(web, url) -> None:
    art = article_reader.fetch(url)
    assert art.error and "not a public web address" in art.error
    assert web.seen == []


def test_a_host_resolving_to_a_private_address_is_refused(web) -> None:
    web.resolved["router.example"] = ["93.184.215.14", "192.168.1.1"]
    art = article_reader.fetch("https://router.example/")
    assert art.error and "router.example" in art.error and web.seen == []


def test_a_redirect_to_a_private_address_is_refused(web) -> None:
    web.state["handler"] = lambda req: httpx.Response(
        302, headers={"location": "https://127.0.0.1:8080/secret"}
    )
    art = article_reader.fetch("https://news.example/go")
    assert art.error and "127.0.0.1" in art.error
    assert [str(r.url) for r in web.seen] == ["https://news.example/go"]


def test_an_unresolvable_host_is_a_fetch_failure(web, monkeypatch) -> None:
    def gone(host: str) -> list[str]:
        raise OSError("no such host")

    monkeypatch.setattr(article_reader, "_resolve", gone)
    assert "could not fetch" in (article_reader.fetch("https://gone.example/").error or "")


def test_resolve_reads_literals_and_dns(monkeypatch) -> None:
    assert article_reader._resolve("10.1.2.3") == ["10.1.2.3"]
    monkeypatch.setattr(
        article_reader.socket,
        "getaddrinfo",
        lambda host, port, **kw: [(2, 1, 6, "", ("93.184.215.14", 0))],
    )
    assert article_reader._resolve("news.example") == ["93.184.215.14"]


def test_a_page_that_trickles_past_the_deadline_is_cut_off(web, monkeypatch) -> None:
    monkeypatch.setattr(article_reader, "DEADLINE_SECONDS", -1.0)
    web.state["handler"] = lambda req: httpx.Response(
        200, content=iter([b"<p>a</p>", b"<p>b</p>"]), headers={"content-type": "text/html"}
    )
    art = article_reader.fetch("https://slow.example/")
    assert art.error and "took longer than" in art.error


def _unread():
    """A body that fails the test if anyone reads it."""
    raise AssertionError("a redirect body was read")
    yield b""  # pragma: no cover


def test_a_redirect_body_is_never_read(web) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/old":
            return httpx.Response(302, headers={"location": "/new"}, content=_unread())
        return httpx.Response(200, text=PAGE, headers={"content-type": "text/html"})

    web.state["handler"] = handler
    art = article_reader.fetch("https://news.example/old")
    assert art.error is None and art.final_url == "https://news.example/new"


@pytest.mark.parametrize("status", [301, 302, 307])
def test_a_redirect_without_a_location_header_is_an_error(web, status: int) -> None:
    web.state["handler"] = lambda req: httpx.Response(status, content=_unread())
    art = article_reader.fetch("https://news.example/a")
    assert art.error and "Location header" in art.error
    assert art.final_url is None
    assert art.paragraphs == []
    assert len(web.seen) == 1


@pytest.mark.parametrize("status", [301, 302, 307])
@pytest.mark.parametrize("location", ["", "   "])
def test_a_redirect_with_an_empty_location_header_is_an_error(
    web, status: int, location: str
) -> None:
    web.state["handler"] = lambda req: httpx.Response(
        status, headers={"location": location}, content=_unread()
    )
    art = article_reader.fetch("https://news.example/a")
    assert art.error and "Location header" in art.error
    assert art.final_url is None
    assert art.paragraphs == []
    assert len(web.seen) == 1


@pytest.mark.parametrize("status", [301, 302, 307])
@pytest.mark.parametrize(
    "location",
    [
        "http://",
        "https:///other",
        "https://",
        "file:///etc/passwd",
        "mailto:someone@example.com",
        "https://a:b/x",
    ],
)
def test_a_redirect_to_an_invalid_target_is_an_error(web, status: int, location: str) -> None:
    web.state["handler"] = lambda req: httpx.Response(
        status, headers={"location": location}, content=_unread()
    )
    art = article_reader.fetch("https://news.example/a")
    assert art.error and "Location header" in art.error
    assert art.final_url is None
    assert art.paragraphs == []
    assert len(web.seen) == 1


def test_a_redirect_body_is_not_parsed_as_the_article(web) -> None:
    web.state["handler"] = lambda req: httpx.Response(302, text=PAGE)
    art = article_reader.fetch("https://news.example/a")
    assert art.error and "Location header" in art.error
    assert art.title is None
    assert art.paragraphs == []
    assert art.final_url is None


def test_five_hops_are_followed_and_a_sixth_is_refused(web) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        n = int(req.url.path.strip("/") or 0)
        if n < article_reader.MAX_REDIRECTS:
            return httpx.Response(302, headers={"location": f"/{n + 1}"}, content=_unread())
        return httpx.Response(200, text=PAGE, headers={"content-type": "text/html"})

    web.state["handler"] = handler
    assert article_reader.fetch("https://news.example/0").error is None
    assert len(web.seen) == article_reader.MAX_REDIRECTS + 1

    web.seen.clear()
    web.state["handler"] = lambda req: httpx.Response(
        302, headers={"location": f"/{len(web.seen)}"}, content=_unread()
    )
    art = article_reader.fetch("https://news.example/start")
    assert art.error and "too many redirects" in art.error
    assert len(web.seen) == article_reader.MAX_REDIRECTS + 1


def test_a_private_address_on_a_later_hop_is_refused(web) -> None:
    web.resolved["inner.example"] = ["10.0.0.5"]

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "news.example":
            return httpx.Response(302, headers={"location": "https://inner.example/x"})
        return httpx.Response(200, text=PAGE, headers={"content-type": "text/html"})

    web.state["handler"] = handler
    art = article_reader.fetch("https://news.example/a")
    assert art.error and "inner.example" in art.error
    assert [r.url.host for r in web.seen] == ["news.example"]


class _RecordingTransport(httpx.HTTPTransport):
    """An HTTPTransport stand-in that records requests instead of connecting.

    Fresh instances are created per pinned host (see ``_PinnedClient``), so the
    handler and the instance registry live on the class, shared across them.
    """

    handler = staticmethod(
        lambda req: httpx.Response(
            200, text=PAGE, headers={"content-type": "text/html"}, request=req
        )
    )
    instances: list[_RecordingTransport] = []

    def __init__(self) -> None:
        super().__init__()
        self.requests: list[httpx.Request] = []
        self.closed = False
        type(self).instances.append(self)

    def close(self) -> None:
        self.closed = True
        super().close()

    def __exit__(self, *exc: object) -> None:
        self.closed = True
        super().__exit__(*exc)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return type(self).handler(request)

    @classmethod
    def all_requests(cls) -> list[httpx.Request]:
        return [req for inst in cls.instances for req in inst.requests]

    @classmethod
    def reset(cls, handler) -> None:
        cls.instances.clear()
        cls.handler = staticmethod(handler)


def test_the_connection_uses_the_validated_address_not_a_rebinding_answer(web, monkeypatch) -> None:
    """#387: resolution happens once (for validation); the connection dials that
    pinned address even though a second lookup would answer a private address."""
    calls: list[str] = []

    def resolving(host: str) -> list[str]:
        calls.append(host)
        return ["93.184.215.14"] if len(calls) == 1 else ["10.0.0.1"]

    monkeypatch.setattr(article_reader, "_resolve", resolving)
    _RecordingTransport.reset(
        lambda req: httpx.Response(
            200, text=PAGE, headers={"content-type": "text/html"}, request=req
        )
    )
    monkeypatch.setattr(article_reader, "_transport", _RecordingTransport())
    art = article_reader.fetch("https://rebind.example/a")
    assert art.error is None
    assert calls == ["rebind.example"]
    (req,) = _RecordingTransport.all_requests()
    assert req.url.host == "93.184.215.14"
    assert req.headers["host"] == "rebind.example"
    assert req.extensions["sni_hostname"] == "rebind.example"


def _tls_files(tmp_path, san: str):
    """A throwaway CA and a server certificate for ``san`` under ``tmp_path``."""
    crypto = pytest.importorskip("cryptography")
    _ = crypto  # pinned in uv.lock via pyjwt[crypto]; imported for its x509 API below
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    now = dt.datetime.now(dt.UTC)
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "pepper test ca")])
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False
        )
        .sign(ca_key, hashes.SHA256())
    )
    server_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    server_cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, san)]))
        .issuer_name(ca_name)
        .public_key(server_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=30))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(san)]), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    ca_path = tmp_path / "ca.pem"
    cert_path = tmp_path / "server.pem"
    key_path = tmp_path / "server-key.pem"
    ca_path.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    cert_path.write_bytes(server_cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        server_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return ca_path, cert_path, key_path


@contextlib.contextmanager
def _tls_server(tmp_path, san: str):
    """A local HTTPS server whose certificate names ``san``; records SNI and Host."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    ca_path, cert_path, key_path = _tls_files(tmp_path, san)
    seen_sni: list[str | None] = []
    seen_host: list[str | None] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen_host.append(self.headers.get("Host"))
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("content-type", "text/html")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(cert_path), str(key_path))
    context.sni_callback = lambda sock, server_name, initial: seen_sni.append(server_name)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1], ca_path, seen_sni, seen_host
    finally:
        server.shutdown()
        server.server_close()


def test_the_real_transport_verifies_the_certificate_against_the_original_hostname(
    tmp_path,
) -> None:
    """Greptile: through a real HTTPTransport, after the URL host is rewritten
    to the pinned address, TLS SNI still names the original host and the
    certificate is verified against that name: a cert for the original host
    is accepted, a cert for another host is rejected."""
    pinned = {"rebind.example": ["127.0.0.1"]}

    def client_for(ca_path) -> article_reader._PinnedClient:
        context = ssl.create_default_context(cafile=str(ca_path))
        return article_reader._PinnedClient(
            pinned,
            lambda: httpx.HTTPTransport(verify=context),
            deadline=time.monotonic() + 30,
            trust_env=False,
        )

    with _tls_server(tmp_path, "rebind.example") as (port, ca_path, seen_sni, seen_host):
        with client_for(ca_path) as client:
            response = client.get(f"https://rebind.example:{port}/a")
        assert response.status_code == 200
        assert "Headline" in response.text
        assert seen_sni == ["rebind.example"]
        assert seen_host == [f"rebind.example:{port}"]

    with _tls_server(tmp_path, "other.example") as (port, ca_path, seen_sni, seen_host):
        with client_for(ca_path) as client, pytest.raises(httpx.ConnectError):
            client.get(f"https://rebind.example:{port}/a")
        assert seen_sni == ["rebind.example"]


def test_a_redirect_hop_is_pinned_to_its_own_validated_address(web, monkeypatch) -> None:
    """#387/Codex P1: each hop resolves and pins its own host exactly once, over
    its own inner transport, so two hosts sharing one address never share a
    pooled TLS connection."""
    calls: list[str] = []

    def resolving(host: str) -> list[str]:
        calls.append(host)
        return ["93.184.215.14"] if calls.count(host) == 1 else ["10.0.0.1"]

    monkeypatch.setattr(article_reader, "_resolve", resolving)

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/a":
            return httpx.Response(
                302, headers={"location": "https://second.example/story"}, request=req
            )
        return httpx.Response(200, text=PAGE, headers={"content-type": "text/html"}, request=req)

    _RecordingTransport.reset(handler)
    monkeypatch.setattr(article_reader, "_transport", _RecordingTransport())
    art = article_reader.fetch("https://first.example/a")
    assert art.error is None
    assert art.final_url == "https://second.example/story"
    assert calls == ["first.example", "second.example"]
    requests = _RecordingTransport.all_requests()
    assert [r.url.host for r in requests] == ["93.184.215.14", "93.184.215.14"]
    assert requests[1].headers["host"] == "second.example"
    assert requests[1].extensions["sni_hostname"] == "second.example"
    # One fresh inner transport per original hostname, despite the shared address.
    assert len(_RecordingTransport.instances) == 3  # injected one plus one per pinned host


def test_the_pin_transport_retries_the_next_validated_address(web, monkeypatch) -> None:
    """Codex P2: when the first validated address refuses, the next validated
    address for the same host is tried instead of failing the fetch."""
    monkeypatch.setattr(
        article_reader,
        "_resolve",
        lambda host: ["93.184.215.14", "93.184.215.15"],
    )

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "93.184.215.14":
            raise httpx.ConnectError("refused", request=req)
        return httpx.Response(200, text=PAGE, headers={"content-type": "text/html"}, request=req)

    _RecordingTransport.reset(handler)
    monkeypatch.setattr(article_reader, "_transport", _RecordingTransport())
    art = article_reader.fetch("https://rebind.example/a")
    assert art.error is None
    assert [r.url.host for r in _RecordingTransport.all_requests()] == [
        "93.184.215.14",
        "93.184.215.15",
    ]


def test_a_resolver_past_the_deadline_is_cut_off(web, monkeypatch) -> None:
    """#416: resolution runs inside the overall deadline; a stalled resolver
    gives the deadline error promptly, sends nothing, and its abandoned worker
    is a daemon that cannot hold process shutdown."""
    monkeypatch.setattr(article_reader, "DEADLINE_SECONDS", 0.2)
    idents: list[int] = []

    def slow(host: str) -> list[str]:
        idents.append(threading.get_ident())
        time.sleep(2)
        return ["93.184.215.14"]

    monkeypatch.setattr(article_reader, "_resolve", slow)
    started = time.monotonic()
    art = article_reader.fetch("https://slow.example/")
    assert time.monotonic() - started < 1.5
    assert art.error and "took longer than" in art.error
    assert web.seen == []
    workers = [t for t in threading.enumerate() if t.ident == idents[0]]
    assert workers and workers[0].daemon


def test_pin_transport_replaces_only_the_url_host() -> None:
    seen: list[httpx.Request] = []

    class Inner(httpx.BaseTransport):
        def handle_request(self, request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, request=request)

    transport = article_reader._PinTransport(
        Inner(), "example.com", {"example.com": ["93.184.215.14"]}, time.monotonic() + 60
    )
    transport.handle_request(
        httpx.Request("GET", "https://example.com:8443/p?q=1", headers={"x": "1"})
    )
    (sent,) = seen
    assert str(sent.url) == "https://93.184.215.14:8443/p?q=1"
    assert sent.headers["host"] == "example.com:8443"
    assert sent.headers["x"] == "1"
    assert sent.extensions["sni_hostname"] == "example.com"

    transport.handle_request(httpx.Request("GET", "https://other.example/"))
    assert seen[1].url.host == "other.example"
    assert "sni_hostname" not in seen[1].extensions


def test_an_idna_host_pins_and_presents_its_ascii_form(web, monkeypatch) -> None:
    """VR-7e20b5ee: resolution, pinning, Host, and SNI all use the ASCII IDNA2008
    form, from either the punycode or the Unicode spelling of the same host."""
    calls: list[str] = []

    def resolving(host: str) -> list[str]:
        calls.append(host)
        return ["93.184.215.14"]

    monkeypatch.setattr(article_reader, "_resolve", resolving)
    for url in ("https://xn--strae-oqa.de/a", "https://straße.de/a"):
        _RecordingTransport.reset(
            lambda req: httpx.Response(
                200, text=PAGE, headers={"content-type": "text/html"}, request=req
            )
        )
        monkeypatch.setattr(article_reader, "_transport", _RecordingTransport())
        calls.clear()
        art = article_reader.fetch(url)
        assert art.error is None
        assert calls == ["xn--strae-oqa.de"]
        (req,) = _RecordingTransport.all_requests()
        assert req.url.host == "93.184.215.14"
        assert req.headers["host"] == "xn--strae-oqa.de"
        assert req.extensions["sni_hostname"] == "xn--strae-oqa.de"


def test_the_pin_transport_retries_after_a_connect_timeout(web, monkeypatch) -> None:
    """VR-e2b9ae33: ConnectTimeout is a TimeoutException, not a ConnectError, and
    must still fall through to the next validated address."""
    monkeypatch.setattr(
        article_reader,
        "_resolve",
        lambda host: ["93.184.215.14", "93.184.215.15"],
    )

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "93.184.215.14":
            raise httpx.ConnectTimeout("timed out", request=req)
        return httpx.Response(200, text=PAGE, headers={"content-type": "text/html"}, request=req)

    _RecordingTransport.reset(handler)
    monkeypatch.setattr(article_reader, "_transport", _RecordingTransport())
    art = article_reader.fetch("https://rebind.example/a")
    assert art.error is None
    assert [r.url.host for r in _RecordingTransport.all_requests()] == [
        "93.184.215.14",
        "93.184.215.15",
    ]


def test_the_retry_loop_stops_at_the_fetch_deadline(web, monkeypatch) -> None:
    """VR-53295767: retries share the one overall deadline; once it is spent no
    further address is dialed and the deadline error surfaces."""
    clock = [0.0]
    monkeypatch.setattr(article_reader.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        article_reader,
        "_resolve",
        lambda host: ["93.184.215.11", "93.184.215.12", "93.184.215.13", "93.184.215.14"],
    )

    def handler(req: httpx.Request) -> httpx.Response:
        clock[0] += 15.0
        raise httpx.ConnectError("failed", request=req)

    _RecordingTransport.reset(handler)
    monkeypatch.setattr(article_reader, "_transport", _RecordingTransport())
    art = article_reader.fetch("https://slow.example/")
    assert art.error and "took longer than 45 seconds" in art.error
    assert len(_RecordingTransport.all_requests()) == 3


@pytest.mark.parametrize("final_error", [httpx.ConnectTimeout, httpx.ReadTimeout])
def test_the_last_address_timing_out_at_the_deadline_reports_the_deadline(
    web, monkeypatch, final_error
) -> None:
    """VR-e03a4695: when earlier addresses spend most of the budget, the last
    address runs on a timeout shortened to what remains; its timeout must
    report the 45 second deadline, not the 15 second per-request error."""
    clock = [0.0]
    monkeypatch.setattr(article_reader.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        article_reader,
        "_resolve",
        lambda host: ["93.184.215.14", "93.184.215.15"],
    )

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "93.184.215.14":
            clock[0] += 35.0
            raise httpx.ConnectError("dropped", request=req)
        clock[0] += 10.0  # the shortened attempt expires exactly at t=45
        raise final_error("timed out", request=req)

    _RecordingTransport.reset(handler)
    monkeypatch.setattr(article_reader, "_transport", _RecordingTransport())
    art = article_reader.fetch("https://slow.example/")
    assert art.error and "took longer than 45 seconds" in art.error
    assert [r.url.host for r in _RecordingTransport.all_requests()] == [
        "93.184.215.14",
        "93.184.215.15",
    ]


def test_a_body_stall_past_the_deadline_after_retries_reports_the_deadline(
    web, monkeypatch
) -> None:
    """VR-e03a4695 round 4: the first address burns most of the budget, the
    second sends headers then stalls mid-body. The ReadTimeout surfaces from
    resp.iter_bytes(), after _PinTransport has returned, on the read timeout
    shortened to the remaining budget; the error must still name the 45
    second deadline, not the 15 second per-request timeout."""
    clock = [0.0]
    monkeypatch.setattr(article_reader.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        article_reader,
        "_resolve",
        lambda host: ["93.184.215.14", "93.184.215.15"],
    )

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "93.184.215.14":
            clock[0] += 35.0
            raise httpx.ConnectError("dropped", request=req)

        def stalled_body():
            clock[0] += 10.0  # shortened read expires exactly at t=45
            raise httpx.ReadTimeout("stalled", request=req)
            yield  # pragma: no cover - turns this into a generator

        return httpx.Response(
            200,
            content=stalled_body(),
            headers={"content-type": "text/html"},
            request=req,
        )

    _RecordingTransport.reset(handler)
    monkeypatch.setattr(article_reader, "_transport", _RecordingTransport())
    art = article_reader.fetch("https://slow.example/")
    assert art.error and "took longer than 45 seconds" in art.error
    assert [r.url.host for r in _RecordingTransport.all_requests()] == [
        "93.184.215.14",
        "93.184.215.15",
    ]


def test_dns_time_is_deducted_from_the_hop_timeout(web, monkeypatch) -> None:
    """VR-17b3dc75: slow DNS eats the hop budget, so the request timeout shrinks
    to what remains and a stall is reported against the overall deadline."""
    clock = [0.0]
    monkeypatch.setattr(article_reader.time, "monotonic", lambda: clock[0])

    def resolving(host: str) -> list[str]:
        clock[0] += 40.0
        return ["93.184.215.14"]

    monkeypatch.setattr(article_reader, "_resolve", resolving)
    seen_read: list[float] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen_read.append(req.extensions["timeout"]["read"])
        raise httpx.ReadTimeout("stalled", request=req)

    _RecordingTransport.reset(handler)
    monkeypatch.setattr(article_reader, "_transport", _RecordingTransport())
    art = article_reader.fetch("https://slow.example/")
    assert art.error and "took longer than 45 seconds" in art.error
    assert seen_read == [5.0]


def test_pinned_transports_are_closed_when_the_client_closes(web, monkeypatch) -> None:
    """VR-a09cf5d6: per-host inner transports are closed on client exit, not left
    holding keep-alive sockets until garbage collection."""
    _RecordingTransport.reset(
        lambda req: httpx.Response(
            200, text=PAGE, headers={"content-type": "text/html"}, request=req
        )
    )
    monkeypatch.setattr(article_reader, "_transport", _RecordingTransport())
    art = article_reader.fetch("https://rebind.example/a")
    assert art.error is None
    assert len(_RecordingTransport.instances) >= 2
    assert all(inst.closed for inst in _RecordingTransport.instances)


def test_a_revisited_host_uses_freshly_validated_addresses(web, monkeypatch) -> None:
    """VR-1800218a: a same-host redirect hop re-resolves in the hook and dials the
    newly validated address, not the first hop's cached list."""
    calls: list[str] = []

    def resolving(host: str) -> list[str]:
        calls.append(host)
        return ["93.184.215.14"] if len(calls) == 1 else ["93.184.215.15"]

    monkeypatch.setattr(article_reader, "_resolve", resolving)

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/start":
            return httpx.Response(302, headers={"location": "/next"}, request=req)
        if req.url.host == "93.184.215.14":
            raise httpx.ConnectError("stale address", request=req)
        return httpx.Response(200, text=PAGE, headers={"content-type": "text/html"}, request=req)

    _RecordingTransport.reset(handler)
    monkeypatch.setattr(article_reader, "_transport", _RecordingTransport())
    art = article_reader.fetch("https://example.com/start")
    assert art.error is None
    assert calls == ["example.com", "example.com"]
    assert [r.url.host for r in _RecordingTransport.all_requests()] == [
        "93.184.215.14",
        "93.184.215.15",
    ]


def test_the_deadline_covers_every_hop(web, monkeypatch) -> None:
    clock = [0.0]
    monkeypatch.setattr(article_reader.time, "monotonic", lambda: clock[0])

    def handler(req: httpx.Request) -> httpx.Response:
        clock[0] += article_reader.DEADLINE_SECONDS / 2 + 1  # each hop eats over half of it
        return httpx.Response(302, headers={"location": f"/{len(web.seen)}"})

    web.state["handler"] = handler
    art = article_reader.fetch("https://news.example/start")
    assert art.error and "took longer than" in art.error
    assert len(web.seen) == 2


def test_a_timeout_cut_short_by_the_deadline_names_the_deadline(web, monkeypatch) -> None:
    clock = [0.0]
    monkeypatch.setattr(article_reader.time, "monotonic", lambda: clock[0])

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/start":
            clock[0] += article_reader.DEADLINE_SECONDS - 5
            return httpx.Response(302, headers={"location": "/next"})
        assert req.extensions["timeout"]["read"] == 5
        raise httpx.ReadTimeout("slow", request=req)

    web.state["handler"] = handler
    art = article_reader.fetch("https://news.example/start")
    assert art.error and "took longer than 45 seconds" in art.error


def test_a_plain_timeout_names_the_per_request_wait(web) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=req)

    web.state["handler"] = handler
    art = article_reader.fetch("https://news.example/start")
    assert art.error and "within 15 seconds" in art.error
