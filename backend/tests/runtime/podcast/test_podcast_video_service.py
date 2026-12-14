"""影片拆成 provider 對齊切頁、後端生成分鏡、provider 渲染；取消須終止渲染並阻止後續模型請求。不使用真實教材或模型。

對象：runtime.podcast 的影片分工與 provider 呼叫順序。
環境：不需資料庫，對齊、模型與渲染使用受控回應。
"""

import base64
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
from subprocess import CompletedProcess
import sys
from threading import Event, Timer
from uuid import uuid4

import pytest
from backend.tests.podcast_test_support import video_plan, video_sample
from backend.tests.podcast_video_test_support import design

spec = importlib.util.spec_from_file_location(
    "podcast_video_service",
    Path(__file__).resolve().parents[4] / "ops/podcast/video_service.py",
)
service = importlib.util.module_from_spec(spec)
spec.loader.exec_module(service)


def model_design(schema, kind="comparison"):
    page = design(kind, 2)["sections"][0]["pages"][0]
    return {
        "sections": [
            {
                "pages": [
                    {
                        "layout": kind,
                        "title": page["title"],
                        "anchor": "",
                        "nodes": [
                            {
                                "label": n["label"],
                                "text": n["text"],
                                "anchor": "這是第一個",
                                "key_terms": ["必要條件"],
                            }
                            for n in page["nodes"]
                        ],
                        "relations": [],
                    }
                ]
            }
            for _ in range(schema["properties"]["sections"]["minItems"])
        ]
    }


def run(monkeypatch, body, model, align):
    """後端 provider() 實際組裝兩段請求；HTTP 改為同程序呼叫 provider 端的 prepare／render。"""
    from threading import Event, Lock
    from runtime.podcast import podcast_videos
    from runtime.infra import semantic_service

    def call(request):
        if request["stage"] == "prepare":
            return service.prepare(
                request, align=align, asr_lock=Lock(), cancelled=Event()
            )
        return service.render(request, cancelled=Event())

    monkeypatch.setattr(podcast_videos, "_video_call", call)
    monkeypatch.setattr(semantic_service, "generate", model)
    state = {key: body[key] for key in ("episode", "source_context", "source_resolver")}
    state.update(podcast_id="p", index=0, video_id=str(uuid4()), token=str(uuid4()))
    return podcast_videos.provider(state, base64.b64decode(body["audio"]))


def test_cancel_running_renderer_stops_child():
    cancelled = Event()
    timer = Timer(0.3, cancelled.set)
    timer.start()
    try:
        with pytest.raises(ValueError, match="VIDEO_CANCELLED"):
            service._process(
                [sys.executable, "-c", "import time; time.sleep(30)"],
                None,
                cancelled,
            )
    finally:
        timer.cancel()


@pytest.fixture
def video_request(tmp_path, monkeypatch):
    episode, _, alignment = video_sample()
    raw = b"synthetic audio"
    episode["audio"]["sha256"] = sha256(raw).hexdigest()
    monkeypatch.setenv("STUDYDY_VIDEO_PYTHON", sys.executable)
    monkeypatch.setenv("STUDYDY_VIDEO_WORK_DIR", str(tmp_path))
    monkeypatch.setattr(service, "ensure_space", lambda _: None)
    return {
        "episode": episode,
        "audio": base64.b64encode(raw).decode(),
        "source_context": {},
        "podcast_id": "p",
        "episode_index": 0,
        "source_resolver": "/source",
    }, alignment


@pytest.mark.parametrize(
    "kind,failure",
    [
        ("comparison", None),
        ("flow", None),
        ("comparison", "layout"),
        ("comparison", "render"),
    ],
)
def test_one_storyboard_call_without_quality_review_or_rewrite(
    tmp_path, monkeypatch, video_request, kind, failure
):
    body, alignment = video_request
    episode = body["episode"]
    context = body["source_context"]
    for i, claim in enumerate(episode["claims"]):
        claim.update(label=f"觀念 {i}", text=f"來源公式 x={i + 3}，只適用 N>0。")
        context[str(i)] = {
            "source_name": "synthetic.pdf",
            "normalized_page": i + 1,
            "blocks": [
                {
                    "evidence_id": claim["evidence"][0]["evidence_id"],
                    "text": claim["text"],
                }
            ],
        }
    # 同名段落仍依原稿身分分頁，不以文字猜測邊界。
    for beat in episode["script"]["segments"]:
        beat["title"] = "同名標題"
    calls = []
    rendered = []

    def model(prompt, schema, **kwargs):
        assert set(schema["properties"]) == {"sections"}
        assert schema["properties"]["sections"]["minItems"] == 2
        source = json.loads(prompt[prompt.index('{"source":') :])["source"]
        assert set(source) == {"sections", "sources", "page_context"}
        assert [p["blocks"][0]["text"] for p in source["page_context"]] == [
            c["text"] for c in episode["claims"]
        ]
        assert [s["block_indices"] for s in source["sources"]] == [[0], [1]]
        assert '"evidence_id"' not in prompt and all(
            "claim" not in s for s in source["sources"]
        )
        assert "anchor" in prompt and "key_terms" in prompt
        calls.append(prompt)
        return model_design(schema, kind)

    def process(args, *, env, timeout, cancelled, cancel_code):
        assert timeout is None
        result = Path(args[5])
        if args[-1] == "--validate":
            if failure == "layout":
                result.write_text('{"error":"VIDEO_LAYOUT_INVALID:bad bounds"}')
                return CompletedProcess(args, 1)
            from runtime.podcast.podcast_video_layout import compile_layout

            request = json.loads(Path(args[3]).read_text())
            assert all(
                "cue_index" not in n
                for s in request["semantic_plan"]["sections"]
                for p in s["pages"]
                for n in p["nodes"]
            )
            # 合成對齊只核對分頁與 anchor 換算；實際 timeline 驗證由 renderer 測試涵蓋。
            measured = {
                "segments": [
                    {
                        "start": 2 * i,
                        "end": 2 * i + 2,
                        "text": "\n".join(p["text"] for p in c["parts"]),
                    }
                    for i, c in enumerate(request["cues"])
                ]
            }
            value = compile_layout(request["semantic_plan"], request["cues"], measured)
            assert [(p["start_cue"], p["end_cue"]) for p in value["pages"]] == [
                (0, 0),
                (1, 1),
            ]
            assert all(
                ("spotlight" in p) == (kind == "flow")
                and not any(e["kind"] == "arrow" for e in p["elements"])
                for p in value["pages"]
            )
            # 只有逐字出自節點文字的重點詞會留下；第一頁 anchor 對得到，第二頁對不到則退回頁首。
            assert {m["quote"] for p in value["pages"] for m in p["emphasis"]} == {
                "必要條件"
            }
            result.write_text(json.dumps({"valid": True, "plan": value}))
        else:
            if failure == "render":
                return CompletedProcess(args, 1)
            rendered.append(True)
            result.write_text("{}")
            result.with_suffix(".mp4").write_bytes(b"synthetic video")
        return CompletedProcess(args, 0)

    monkeypatch.setattr(service.podcast_process, "run", process)
    align = lambda *a, **k: alignment
    if failure:
        with pytest.raises(
            ValueError,
            match="VIDEO_LAYOUT_INVALID"
            if failure == "layout"
            else "VIDEO_RENDER_FAILED",
        ):
            run(monkeypatch, body, model, align)
        assert not rendered
    else:
        result = run(monkeypatch, body, model, align)
        assert "review" not in result and rendered == [True]
        assert result["model"].endswith(";semantic-layout/v4")
    assert len(calls) == 1 and not list(tmp_path.iterdir())


def test_measured_grouping_reaches_storyboard_and_render_without_dropping_turns(
    monkeypatch, video_request
):
    body, alignment = video_request
    episode = body["episode"]
    for i, claim in enumerate(episode["claims"]):
        claim.update(label=f"觀念 {i}", text=f"有來源的觀念 {i}")
    alignment.update(groups=[[0, 1]], starts=[0], anchors=[alignment["anchors"][0]])

    def model(prompt, schema, **kwargs):
        if "sections" in schema["properties"]:
            assert (
                schema["properties"]["sections"]["minItems"]
                == schema["properties"]["sections"]["maxItems"]
                == 1
            )
            return model_design(schema)
        return {
            k: {"passed": True, "reason": "synthetic"}
            for k in ("correctness", "teaching_quality")
        }

    def process(args, *, env, timeout, cancelled, cancel_code):
        request = json.loads(Path(args[3]).read_text())
        assert len(request["cues"]) == 1 and len(request["cues"][0]["parts"]) == 3
        result = Path(args[5])
        value = video_plan()
        value["pages"][0]["end_cue"] = 0
        value["pages"][0]["elements"][1]["cue_index"] = 0
        value["pages"][0]["motion"]["groups"][1]["start_cue"] = 0
        result.write_text(
            json.dumps({"valid": True, "plan": value})
            if args[-1] == "--validate"
            else "{}"
        )
        if args[-1] != "--validate":
            result.with_suffix(".mp4").write_bytes(b"synthetic")
        return CompletedProcess(args, 0)

    monkeypatch.setattr(service.podcast_process, "run", process)
    result = run(monkeypatch, body, model, lambda *a, **k: alignment)
    assert len(result["cues"]) == 1 and "groups" not in result["alignment"]
