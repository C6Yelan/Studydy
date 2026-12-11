"""驗證 runtime.research 的免費網頁搜尋、快取與全文取得。

測試情境：
- 保留網頁結構、技術字面、出處及續頁候選。
- 重查文章身分與授權，處理 CAPTCHA、限流與快取過期。
環境：不需資料庫，使用受控網頁回應。
"""

from copy import deepcopy
from datetime import UTC, datetime
from email.utils import format_datetime
from hashlib import sha256
import json
from urllib.parse import parse_qs

import httpx
import pytest

from backend.tests.research_fixtures import BODY
from runtime.research import research_sources as sources, research_web as web
from runtime.errors import SourceError


@pytest.fixture(autouse=True)
def isolated_state(monkeypatch):
    web._search_cache.clear()
    sources._PUBLIC_CACHE.clear()
    monkeypatch.setattr(web, "_next_search", 0)
    for field in ("_rate_limited_until", "_host_next"):
        monkeypatch.setattr(sources, field, {})
    monkeypatch.setenv("STUDYDY_SEARXNG_URL", "http://search:8080")


def test_search_cache_avoids_repeating_upstream_and_keeps_caller_mutations_private(
    monkeypatch,
):
    requests = []

    def response(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "url": "https://example.org/lesson",
                        "title": "Lesson",
                        "engines": ["yahoo"],
                    }
                ]
            },
        )

    client = httpx.Client
    monkeypatch.setattr(
        web.httpx,
        "Client",
        lambda **kwargs: client(transport=httpx.MockTransport(response), **kwargs),
    )
    first = web._searx("機會成本", 1)
    first["results"][0]["title"] = "caller changed"
    second = web._searx("機會成本", 1)
    assert len(requests) == 1 and second["results"][0]["title"] == "Lesson"
    assert requests[0].method == "POST" and requests[0].url.query == b""
    assert parse_qs(requests[0].content.decode())["language"] == ["zh-TW"]


def test_html_body_preserves_literals_structure_and_provenance(monkeypatch):
    monkeypatch.setattr(
        sources, "public_page", lambda url, **kwargs: (BODY.encode(), url, "text/html")
    )
    doc = web.html_document(BODY.encode(), "https://example.org/lesson", "text/html")
    assert doc["authors"] == "A Teacher" and doc["license"] == "CC-BY-SA-4.0"
    assert "if x < 10:\n    return x != 0" in doc["text"]
    assert "| Code | Meaning |" in doc["text"] and "| 200 | Success |" in doc["text"]
    assert "# A learning example" in doc["text"]
    assert (
        "unrelated navigation" not in doc["text"]
        and "unrelated footer" not in doc["text"]
    )
    candidate = {
        **{k: v for k, v in doc.items() if k != "text"},
        "download_url": doc["url"],
        "eligible": True,
        "kind": "web",
        "id": "stable",
        "version": "web",
    }
    data, media, suffix, metadata = sources.acquire(candidate)
    assert media == "text/plain" and suffix == ".txt" and b"if x < 10:" in data
    assert metadata["original_sha256"] == sha256(BODY.encode()).hexdigest()
    assert metadata["derivative_license"] == "CC-BY-SA-4.0"
    assert (
        "https://example.org/lesson" in data.decode() and "A Teacher" in data.decode()
    )
    # Wikipedia 條目沒有個別作者；頁面 metadata 的作者（實際會誤抓權威控制欄位）改以網站名稱代替。
    wiki = web.html_document(
        BODY.encode(), "https://en.wikipedia.org/wiki/HTTP", "text/html"
    )
    assert wiki["authors"] == "en.wikipedia.org"


@pytest.mark.parametrize(
    "replacement",
    [
        '<a href="https://creativecommons.org/licenses/by/4.0/">A cited source</a>',
        '<link rel="license" href="https://evil.org/licenses/by/4.0/">',
        '<link rel="license" href="https://creativecommons.org/licenses/by-nc-nd/4.0/">',
        '<figure><a rel="license" href="https://creativecommons.org/licenses/by/4.0/">An image</a></figure>',
    ],
)
def test_citation_image_or_unapproved_license_cannot_authorize_the_whole_page(
    monkeypatch, replacement
):
    body = BODY.replace(
        '<link rel="license" href="https://creativecommons.org/licenses/by-sa/4.0/">',
        "",
    ).replace("</article>", replacement + "</article>")
    monkeypatch.setattr(
        sources, "public_page", lambda url, **kwargs: (body.encode(), url, "text/html")
    )
    with pytest.raises(SourceError, match="RESEARCH_LICENSE_UNCONFIRMED"):
        web.acquire_web({"download_url": "https://example.org/lesson"})


def test_acquisition_rechecks_identity_and_license(monkeypatch):
    monkeypatch.setattr(
        sources, "public_page", lambda url, **kwargs: (BODY.encode(), url, "text/html")
    )
    doc = web.html_document(BODY.encode(), "https://example.org/lesson", "text/html")
    row = {**doc, "download_url": doc["url"], "id": "one", "version": "web"}
    changed = {**doc, "page_identity": "different"}
    from runtime.research import research_reading

    monkeypatch.setattr(
        research_reading, "read_public_document", lambda url, **kwargs: changed
    )
    with pytest.raises(SourceError, match="RESEARCH_IDENTITY_UNCONFIRMED"):
        web.acquire_web(row)
    changed.update(page_identity=doc["page_identity"], license="CC-BY-4.0")
    with pytest.raises(SourceError, match="RESEARCH_LICENSE_UNCONFIRMED"):
        web.acquire_web(row)


def test_captcha_page_is_not_treated_as_body_and_does_not_block_other_entries(
    monkeypatch,
):
    body = BODY.replace("A learning example</title>", "Verify you are human</title>")
    monkeypatch.setattr(
        sources, "public_page", lambda url, **kwargs: (body.encode(), url, "text/html")
    )
    with pytest.raises(SourceError, match="RESEARCH_CHALLENGE_REQUIRED"):
        web.html_document(body.encode(), "https://example.org/lesson", "text/html")
    sources._reserve_host("example.org")


def test_web_discovery_preserves_all_candidates_for_background_reading(monkeypatch):
    requests = []
    checked = []

    def search(query, page):
        requests.append((query, page))
        return {
            "results": [
                {
                    "url": f"https://en.wikipedia.org/wiki/Lesson_{i}?utm_source=test",
                    "title": f"Lesson {i}",
                    "engines": ["yahoo"],
                }
                for i in range(20)
            ],
            "unresponsive_engines": [["wikibooks", "timeout"]],
        }

    def document(url, **kwargs):
        checked.append(url)
        pytest.fail("Discovery must not acquire a document")

    monkeypatch.setattr(web, "_searx", search)
    monkeypatch.setattr(sources, "public_page", document)
    rows, next_page, warnings = web.search_wikipedia(["topic tutorial", "主題 教學"], 1)
    assert (
        len(rows) == 20 and len(checked) == 0 and sum(r["eligible"] for r in rows) == 0
    )
    assert next_page == 2 and warnings == ["SearXNG:wikibooks"]
    assert all("utm_" not in row["id"] for row in rows)
    assert requests == [
        ("site:en.wikipedia.org topic tutorial", 1),
        ("site:en.wikipedia.org 主題 教學", 1),
    ]
    assert not any("text" in row for row in rows)


def test_free_web_search_joins_existing_search_and_pagination_without_rewriting_query(
    monkeypatch,
):
    calls = []

    def academic_search(*args):
        pytest.fail("Wikipedia channel must not call academic providers")

    monkeypatch.setattr(sources, "openalex_search", academic_search)
    monkeypatch.setattr(sources, "semantic_scholar_search", academic_search)
    monkeypatch.setenv("STUDYDY_SEMANTIC_SCHOLAR_API_KEY", "test-only")

    def search(queries, page):
        calls.append(("web", queries, page))
        return [], page + 1 if page < 3 else None, ["SearXNG:partial"]

    monkeypatch.setattr(web, "search_wikipedia", search)
    rows, cursor, warnings = sources.search(
        "network tutorial\n網路 教學", channel="wikipedia"
    )
    assert calls == [("web", ["network tutorial", "網路 教學"], 1)]
    assert rows == []
    assert json.loads(cursor) == {"web": 2} and warnings == ["SearXNG:partial"]
    calls.clear()
    sources.search("network tutorial\n網路 教學", cursor, channel="wikipedia")
    assert calls == [("web", ["network tutorial", "網路 教學"], 2)]


def test_retry_after_is_honored_but_plain_403_does_not_block_a_host(monkeypatch):
    now = 1700000000
    monkeypatch.setattr(sources.time, "time", lambda: now)
    future = format_datetime(datetime.fromtimestamp(now + 7200, UTC), usegmt=True)
    assert sources._retry_delay(future, 60) == 7200
    assert sources._retry_delay("7200", 60) == 7200
    assert sources._retry_delay("invalid", 60) == 60
    sources._cooldown("blocked.example", 403)
    sources._reserve_host("blocked.example")
    sources._cooldown("limited.example", 429, future)
    with pytest.raises(SourceError, match="RESEARCH_RATE_LIMITED"):
        sources._reserve_host("limited.example")


def test_queued_request_rechecks_explicit_rate_limit(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(sources.time, "monotonic", lambda: clock[0])
    sources._reserve_host("example.org")

    def sleep(delay):
        assert delay == 2
        sources._cooldown("example.org", 429, "60")
        clock[0] += delay

    monkeypatch.setattr(sources.time, "sleep", sleep)
    with pytest.raises(SourceError, match="RESEARCH_RATE_LIMITED"):
        sources._reserve_host("example.org")


def test_public_page_cache_has_a_ttl_and_does_not_wrap_authenticated_fetches(
    monkeypatch,
):
    calls = []
    clock = [10.0]
    monkeypatch.setattr(sources.time, "monotonic", lambda: clock[0])

    def fetch(url, **kwargs):
        calls.append((url, kwargs))
        return b"public", url, "text/html"

    monkeypatch.setattr(sources, "fetch", fetch)
    sources.public_page("https://example.org/a")
    sources.public_page("https://example.org/a")
    assert len(calls) == 1
    clock[0] += 601
    sources.public_page("https://example.org/a")
    assert len(calls) == 2
    sources.fetch("https://example.org/a", headers={"Authorization": "test-only"})
    assert len(calls) == 3 and calls[-1][1]["headers"] == {"Authorization": "test-only"}


def test_canonical_web_urls_preserve_meaningful_query_and_reject_credentials():
    assert (
        web.canonical_url("http://EXAMPLE.org/中文?utm_source=x&id=3#section")
        == "https://example.org/%E4%B8%AD%E6%96%87?id=3"
    )
    assert web.canonical_url("https://user:secret@example.org/") is None
    assert web.canonical_url("https://example.org:8443/") is None
    assert web.canonical_url("javascript:alert(1)") is None


def test_later_verified_web_result_preserves_id_and_its_identity_binding():
    old = {
        "id": "stable",
        "doi": None,
        "kind": "web",
        "url": "https://example.org/a",
        "title": "Search title",
        "authors": "Unknown",
        "eligible": False,
        "state": "candidate",
        "license": "unknown",
        "license_url": None,
        "download_url": None,
        "version": "web",
        "reason": "not checked",
    }
    new = {
        **old,
        "eligible": True,
        "title": "Actual title",
        "download_url": old["url"],
        "license": "CC-BY-4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "page_identity": "verified",
    }
    result = sources.merge_candidates([old], [new])[0]
    assert result["id"] == "stable" and result["page_identity"] == "verified"
    assert result["eligible"] and result["title"] == "Actual title"
    assert old["eligible"] is False


def test_search_service_retry_time_reaches_the_background_worker(monkeypatch):
    def limited(*args):
        raise sources.SourceAccessError(
            "RESEARCH_RATE_LIMITED", status=429, retry_at=1700007200
        )

    monkeypatch.setattr(web, "_searx", limited)
    with pytest.raises(sources.SourceAccessError) as caught:
        web.search_wikipedia(["generic topic"], 1)
    assert caught.value.retry_at == 1700007200


@pytest.mark.parametrize(
    "title,path,error",
    [
        ("Publication Library Login", "/login", "RESEARCH_AUTH_REQUIRED"),
        ("An agent paper | Conference Library", "/paper", "RESEARCH_BODY_UNAVAILABLE"),
    ],
)
def test_title_only_pages_are_not_article_body(title, path, error):
    html = (
        f"<html><head><title>{title}</title></head><body><h1>{title}</h1></body></html>"
    )
    with pytest.raises(SourceError, match=error):
        web.html_document(html.encode(), f"https://example.org{path}", "text/html")


def test_article_teaching_login_is_still_readable():
    html = BODY.replace("A learning example", "Login with secure sessions")
    doc = web.html_document(html.encode(), "https://example.org/tutorial", "text/html")
    assert "necessary conditions" in doc["text"]


def test_official_linked_policy_must_explicitly_cover_documentation(monkeypatch):
    html = BODY.replace(
        '<link rel="license" href="https://creativecommons.org/licenses/by-sa/4.0/">',
        "",
    ).replace(
        "<footer>unrelated footer</footer>",
        '<footer><a href="/licensing">Content licensing</a></footer>',
    )
    policy = b'<html><p>All documentation is licensed under <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>.</p></html>'
    monkeypatch.setattr(
        sources, "public_page", lambda url, **kwargs: (policy, url, "text/html")
    )
    doc = web.html_document(html.encode(), "https://example.org/lesson", "text/html")
    assert doc["license"] == "CC-BY-4.0"
    assert doc["license_snapshot_sha256"] == sha256(policy).hexdigest()
    assert "https://example.org/licensing" in doc["license_text"]
    unrelated = b'<html><p>Code examples use <a rel="license" href="https://creativecommons.org/licenses/by/4.0/">CC BY</a>.</p></html>'
    monkeypatch.setattr(
        sources, "public_page", lambda url, **kwargs: (unrelated, url, "text/html")
    )
    assert (
        web.html_document(html.encode(), "https://example.org/lesson", "text/html")[
            "license"
        ]
        == "unknown"
    )


def test_later_search_does_not_reactivate_an_exhausted_source():
    old = {
        "id": "same",
        "url": "https://example.org/a",
        "eligible": False,
        "state": "candidate",
        "access": {"status": "unavailable", "exhausted": True},
        "reason": "Unavailable",
    }
    new = {
        **old,
        "eligible": True,
        "reason": "New search result",
        "access": {"status": "not_reviewed"},
    }
    merged = sources.merge_candidates([old], [new])[0]
    assert not merged["eligible"] and merged["access"]["exhausted"]


def test_wikipedia_math_preserves_latex_once_in_reading_order():
    body = BODY.replace(
        "<pre>",
        r'<p>Energy is <span class="mwe-math-element"><math alttext="E=mc^2"><semantics>duplicate MathML</semantics></math><img alt="E=mc^2" src="formula.svg"></span> for this example.</p><p>The next formula is <math alttext="a^2+b^2=c^2"><mi>duplicate</mi></math> with its conditions.</p><pre>',
    )
    doc = web.html_document(
        body.encode(), "https://en.wikipedia.org/wiki/Energy", "text/html"
    )
    assert "Energy is $E=mc^2$ for this example." in doc["text"]
    assert "$a^2+b^2=c^2$" in doc["text"]
    assert doc["text"].count("E=mc^2") == 1
    assert doc["text"].index("$E=mc^2$") < doc["text"].index("$a^2+b^2=c^2$")
    assert doc["original_sha256"] == sha256(body.encode()).hexdigest()


def test_wikipedia_edit_citations_and_bold_preserve_teaching_content():
    body = (
        BODY.replace(
            "<h1>A learning example</h1>",
            '<h1>A learning example<span class="mw-editsection">[edit]</span></h1>',
        )
        .replace(
            "<p>This paragraph",
            "<p><b>Learning</b> uses <strong>examples</strong>"
            '<sup class="reference"><a href="#cite_note-1">[1]</a></sup>'
            '<sup class="noprint Inline-Template">citation needed</sup>'
            "<sup>citation needed</sup>."
            " The value is x<sup>2</sup>.</p><p>This paragraph",
        )
        .replace("return x != 0", "return x ** 2")
    )
    doc = web.html_document(
        body.encode(), "https://en.wikipedia.org/wiki/Learning", "text/html"
    )
    assert "edit" not in doc["text"]
    assert "citation needed" not in doc["text"]
    assert "**Learning**" not in doc["text"] and "**examples**" not in doc["text"]
    assert "Learning" in doc["text"] and "examples" in doc["text"]
    assert (
        "x²" in doc["text"]
        or "x^2" in doc["text"]
        or "x2" in doc["text"]
        or "x<sup>2</sup>" in doc["text"]
    )
    assert "return x ** 2" in doc["text"]


INLINE_FORMULA = r"{\displaystyle P(T)=P(T|G)P(G)+P(T|B)P(B)}"
BLOCK_PREFIX = r"{\displaystyle \log {\mathcal {L}}(\theta"
BLOCK_REMAINDER = r";{\mathbf {x} })=-N\cdot H(p,q_{\theta }).}"
BLOCK_FORMULA = BLOCK_PREFIX + " " + BLOCK_REMAINDER


@pytest.mark.parametrize(
    "article,fragment,formula,once",
    [
        pytest.param(
            "Posterior_probability",
            "<p>By total probability, "
            '<span class="mwe-math-element mwe-math-element-inline">'
            '<span class="mwe-math-mathml-a11y" style="display: none;">'
            f'<math xmlns="http://www.w3.org/1998/Math/MathML" alttext="{INLINE_FORMULA}">'
            "<semantics><mrow><mi>P</mi></mrow>"
            f'<annotation encoding="application/x-tex">{INLINE_FORMULA}</annotation>'
            "</semantics></math></span>"
            f'<img class="mwe-math-fallback-image-inline" aria-hidden="true" alt="{INLINE_FORMULA}" src="math.svg">'
            "</span>, so the evidence probability is 0.8.</p>"
            '<p><img src="unrelated.png" alt="unrelated image description"></p>',
            INLINE_FORMULA,
            (INLINE_FORMULA,),
            id="inline",
        ),
        pytest.param(
            "Cross-entropy",
            "<p>Taking the logarithm gives:</p>"
            '<span class="mwe-math-element mwe-math-element-block">'
            '<span class="mwe-math-mathml-a11y" style="display: none;">'
            f'<math display="block" alttext="{BLOCK_FORMULA}">'
            "<semantics><mrow><mi>L</mi></mrow>"
            f'<annotation encoding="application/x-tex">{BLOCK_PREFIX}</annotation>'
            '</semantics></math><span typeof="mw:DisplaySpace"> </span>'
            f"{BLOCK_REMAINDER}</span>"
            f'<img class="mwe-math-fallback-image-display" alt="{BLOCK_FORMULA}" src="math.svg">'
            "</span> Since the logarithm is monotonic, the maximizing value is unchanged.",
            f"$$\n{BLOCK_FORMULA}\n$$",
            (
                BLOCK_PREFIX,
                BLOCK_REMAINDER,
                "Since the logarithm is monotonic, the maximizing value is unchanged.",
            ),
            id="display",
        ),
    ],
)
def test_wikipedia_prefers_complete_mathml_over_duplicate_images(
    article, fragment, formula, once
):
    raw = BODY.replace("<pre><code>", fragment + "<pre><code>").encode()
    doc = web.html_document(
        raw, f"https://en.wikipedia.org/wiki/{article}", "text/html"
    )
    assert formula in doc["text"]
    assert all(doc["text"].count(text) == 1 for text in once)
    assert doc["original_sha256"] == sha256(raw).hexdigest()
    if article == "Posterior_probability":
        assert "By total probability, " in doc["text"]
        assert ", so the evidence probability is 0.8." in doc["text"]
        assert "unrelated image description" not in doc["text"]
        assert doc["license_snapshot_sha256"] == sha256(raw).hexdigest()
