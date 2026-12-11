"""背景研究測試的確定性模型回應；不連線、不代表真實來源品質。

供 runtime.research 的搜尋、閱讀、選取及確認流程共用。
環境：API 工作流程與保存狀態需隔離 PostgreSQL；受控搜尋及模型回應可離線使用。
"""

from copy import deepcopy

from backend.tests.source_revision_test_support import pdf
from runtime.errors import SourceError
from runtime.research import research, topics
from runtime.sources.source_normalization import normalize_next


def review_provider(path, body):
    assert path == "/semantics"
    request = body["request"]
    task = request["task"]
    if task == "plan":
        return {
            "summary": "測試研究計畫",
            "searches": [
                {
                    "query": "queue tutorial",
                    "channel": "wikipedia",
                    "topics": [t["index"] for t in request["topics"]],
                    "reason": "fixture",
                }
            ],
        }
    if task == "source_type":
        return {
            "type": "paper",
            "reason": "Synthetic scholarly article fixture; type response is controlled, not a quality assessment.",
        }
    if task == "find_entries":
        return {"entries": []}
    if task == "screen":
        return {
            "items": [
                {
                    "index": i["index"],
                    "relevance": "direct",
                    "decision": "read",
                    "topics": list(range(len(request["topics"]))),
                    "reason": "fixture topic match",
                }
                for i in request["items"]
            ]
        }
    if task == "locate":
        return {
            "sections": [
                {
                    "index": s["index"],
                    "decision": "read",
                    "reason": "fixture: read the complete source",
                }
                for s in request["sections"]
            ]
        }
    if task == "read":
        return {
            "relevance": "direct",
            "reason": "fixture body match",
            "supports": [
                {"topic": n, "passages": [0]} for n in range(len(request["topics"]))
            ],
        }
    if task == "follow_up":
        return {
            "coverage": [
                {
                    "topic": n,
                    "status": "covered"
                    if any(i["importable"] for i in request["items"])
                    else "missing",
                    "reason": "fixture coverage",
                    "sources": [i["index"] for i in request["items"]],
                }
                for n in request["coverage_topics"]
            ],
            "read_next": [],
            "searches": [],
        }
    raise AssertionError(task)


def search_to_selection(owner, identity, dsn):
    from runtime.research import research

    for _ in range(100):
        view = research.read(owner, identity, dsn=dsn)
        if view["status"] != "searching":
            assert view["status"] == "selecting", view["error_code"]
            return view
        assert research.step(dsn=dsn)
    raise AssertionError("background research did not finish")


def continue_provider(path, body):
    result = review_provider(path, body)
    if body["request"]["task"] == "follow_up":
        result["searches"] = [
            {
                "query": s["query"],
                "channel": "wikipedia",
                "topics": [0],
                "reason": "fixture continuation",
            }
            for s in body["request"]["searched"]
            if s["next_page"]
        ]
    return result


def requested_coverage(body, items):
    """模型的 coverage 回應只包含此請求指定的子題；規劃請求不重算涵蓋。"""
    return [
        item for item in items if item["topic"] in body["request"]["coverage_topics"]
    ]


def create_confirmed_research(owner, material, request, key, *, dsn):
    """來源流程測試從已確認範圍開始；確認前不搜尋由 topics 案例獨立驗證。"""
    from runtime.research import topics, research
    from runtime.storage.tables import TopicScope
    from runtime.storage.database import database_session

    scope = topics.create(owner, request, key, material_id=material, dsn=dsn)
    with database_session(dsn) as db:
        row = db.get(TopicScope, scope["topic_id"])
        if row.status == "pending":
            row.proposal = {
                "title": request,
                "goals": ["理解原理"],
                "topics": ["queue"],
            }
            row.status = "ready"
            row.version += 1
    scope = topics.read(owner, scope["topic_id"], dsn=dsn)
    # 重送已確認的請求要帶確認前看到的版本（確認時版本 +1）。
    expected = (
        scope["version"] - 1 if scope["status"] == "approved" else scope["version"]
    )
    approved = topics.approve(
        owner, scope["topic_id"], expected, scope["proposal"], key + ":approve", dsn=dsn
    )
    return research.read(owner, approved["research_id"], dsn=dsn)


PLAN = {
    "title": "佇列入門",
    "goals": ["理解 FIFO，不討論實作效能最佳化"],
    "topics": ["佇列的資料順序"],
}


CANDIDATE = {
    "id": "paper",
    "kind": "paper",
    "title": "Queue source",
    "authors": "Fixture",
    "year": 2026,
    "description": "A queue removes the first inserted item first.",
    "doi": None,
    "url": "https://example.org/paper",
    "download_url": "https://example.org/paper.pdf",
    "license": "cc-by",
    "license_url": None,
    "version": "publishedVersion",
    "eligible": True,
    "reason": "fixture",
    "state": "candidate",
}


def fixtures(monkeypatch, empty=False):
    calls = []
    data = pdf("A queue removes the first inserted element first.")
    monkeypatch.setattr(topics, "provider", lambda *a, **kwargs: deepcopy(PLAN))
    monkeypatch.setattr(research, "provider", review_provider)

    def search(*a, **kwargs):
        calls.append(a)
        return ([] if empty else [deepcopy(CANDIDATE)]), None, []

    monkeypatch.setattr(research.research_sources, "search", search)
    monkeypatch.setattr(
        research.research_sources,
        "acquire",
        lambda c, **kwargs: (
            data,
            "application/pdf",
            ".pdf",
            {"id": c["id"], "license": "cc-by"},
        ),
    )
    return calls


def candidate(i="paper1"):
    return {
        "id": i,
        "kind": "paper",
        "title": "Synthetic queue",
        "authors": "Fixture author",
        "year": 2026,
        "description": "A queue removes the first inserted item first.",
        "doi": None,
        "url": f"https://example.org/{i}",
        "download_url": f"https://example.org/{i}.pdf",
        "license": "cc-by",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "version": "publishedVersion",
        "eligible": True,
        "reason": "synthetic",
        "state": "candidate",
    }


def mock_search(monkeypatch):
    monkeypatch.setattr(research, "provider", review_provider)
    monkeypatch.setattr(
        research.research_sources,
        "search",
        lambda *a, **kwargs: ([candidate()], None, []),
    )
    from runtime.research import research_reading

    def unavailable(*a, **kw):
        raise SourceError("RESEARCH_DOWNLOAD_FAILED")

    monkeypatch.setattr(research_reading, "read_public_document", unavailable)
    payload = pdf("A queue removes the first inserted item first.")
    monkeypatch.setattr(
        research.research_sources,
        "acquire",
        lambda c, **kwargs: (
            payload,
            "application/pdf",
            ".pdf",
            {"id": c["id"], "license": "cc-by"},
        ),
    )
    return payload


def ready(owner, material, dsn, monkeypatch):
    mock_search(monkeypatch)
    r = create_confirmed_research(owner, material, "補充佇列", "research", dsn=dsn)
    identity = r["research_id"]
    search_to_selection(owner, identity, dsn)
    research.action(owner, identity, "acquire", ["paper1"], dsn=dsn)
    assert research.step(dsn=dsn)
    assert normalize_next(dsn=dsn)
    assert research.step(dsn=dsn)
    assert research.step(dsn=dsn)
    checked = research.read(owner, identity, dsn=dsn)
    assert checked["status"] == "ready", [
        (c["state"], c.get("error_code")) for c in checked["candidates"]
    ]
    return identity


BODY = """<html><head><title>A learning example</title><meta name="author" content="A Teacher">
<link rel="license" href="https://creativecommons.org/licenses/by-sa/4.0/"></head><body>
<nav>unrelated navigation</nav><article><h1>A learning example</h1>
<p>This paragraph explains a learning example and its necessary conditions. Do not omit the conditions or replace them with a summary. It provides enough context for learning.</p>
<pre><code>if x &lt; 10:\n    return x != 0</code></pre>
<table><tr><th>Code</th><th>Meaning</th></tr><tr><td>200</td><td>Success</td></tr></table>
</article><footer>unrelated footer</footer></body></html>"""
