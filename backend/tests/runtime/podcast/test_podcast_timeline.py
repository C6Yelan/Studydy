"""驗證 runtime.podcast.podcast_timeline 與時間軸、字幕路由。

測試情境：
- 保留講者、原稿、證據及分段時間，拒絕過期音訊和不合法時間。
- 路由驗證擁有權，補上影片來源範圍時維持原 manifest。
環境：不需資料庫，路由讀取使用測試替身。
"""

from copy import deepcopy
import pytest
from runtime.podcast.podcast_timeline import build_timeline, webvtt


def example():
    episode = {
        "audio": {"sha256": "audio", "duration_seconds": 2.5},
        "script": {
            "schema": "podcast-script/v2",
            "segments": [
                {
                    "beat_id": "beat-0",
                    "turns": [
                        {"speaker": "host", "text": "<b>原稿</b>"},
                        {"speaker": "guest", "text": "補充"},
                    ],
                }
            ],
        },
    }
    manifest = {
        "audio_sha256": "audio",
        "duration": 2.5,
        "input_sha256": "input",
        "alignment_method": "real-asr",
        "alignment_producer": "whisper",
        "source_resolver": "/source",
        "anchors": [],
        "scenes": [
            {
                "index": 0,
                "beat_id": "beat-0",
                "claim_ids": ["claim"],
                "start": 0,
                "end": 2.5,
                "evidence": [{"evidence_id": "evidence", "page_ref": 1}],
                "title": "標題",
            }
        ],
    }
    episode["claims"] = [
        {
            "claim_id": "claim",
            "concept_id": "concept",
            "evidence": deepcopy(manifest["scenes"][0]["evidence"]),
        }
    ]
    return episode, manifest


def test_preserves_transcript_speakers_and_evidence_without_inventing_turn_times():
    episode, manifest = example()
    result = build_timeline("podcast", 0, episode, manifest)
    segment = result["segments"][0]
    assert segment["turns"] == episode["script"]["segments"][0]["turns"]
    assert segment["evidence"] == manifest["scenes"][0]["evidence"]
    assert result["granularity"] == "segment"
    assert "00:00:00.000 --> 00:00:02.500" in webvtt(result)
    assert "&lt;b&gt;原稿&lt;/b&gt;" in webvtt(result)
    original = deepcopy(episode)
    segment["turns"][0]["text"] = "changed"
    assert episode == original


@pytest.mark.parametrize("change", ["audio", "beat", "gap", "nonfinite"])
def test_rejects_stale_sources_or_invalid_times(change):
    episode, manifest = example()
    if change == "audio":
        manifest["audio_sha256"] = "another-audio"
    if change == "beat":
        manifest["scenes"][0]["beat_id"] = "another-beat"
    if change == "gap":
        manifest["scenes"][0]["start"] = 0.1
    if change == "nonfinite":
        manifest["scenes"][0]["end"] = float("nan")
    with pytest.raises(ValueError):
        build_timeline("podcast", 0, episode, manifest)


def test_timeline_api_authorization_and_success(monkeypatch):
    from types import SimpleNamespace
    from uuid import uuid4
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient
    from runtime.api import scene_routes

    episode, manifest = example()
    state = {"index": 0, "status": "ready", "manifest": manifest}

    def trusted(request, settings):
        value = request.cookies.get("owner")
        if value is None:
            raise HTTPException(401)
        return SimpleNamespace(learner_id=value)

    def read(owner, *args, **kwargs):
        if owner != "source-owner":
            raise HTTPException(404)
        return {"episodes": [episode]}

    monkeypatch.setattr(scene_routes.podcasts, "read_podcast", read)
    monkeypatch.setattr(
        scene_routes.podcast_videos, "timeline_manifest", lambda *a, **kw: None
    )
    monkeypatch.setattr(
        scene_routes.podcast_scenes, "read", lambda *a, **kw: {"episodes": [state]}
    )
    monkeypatch.setattr(scene_routes.request_context, "trusted_learner", trusted)
    from runtime.api.app import _error_response

    app = FastAPI()
    # 與正式 app 相同：路由的原因碼經固定錯誤表轉成狀態碼，未登記的會變成 500。
    app.add_exception_handler(
        scene_routes.request_context.ApiFailure,
        lambda _, error: _error_response(error.reason_code),
    )
    scene_routes.install(app, SimpleNamespace(dsn=None))
    url = f"/v1/podcasts/{uuid4()}/episodes/0"
    with TestClient(app) as client:
        assert client.get(url + "/timeline").status_code == 401
        client.cookies.set("owner", "other")
        assert client.get(url + "/subtitles").status_code == 404
        client.cookies.set("owner", "source-owner")
        assert client.get(url + "/timeline").json()["segments"][0]["end"] == 2.5
        assert client.get(url + "/subtitles").text.startswith("WEBVTT")


def test_saved_video_ranges_are_verified_without_rewriting_manifest():
    from copy import deepcopy
    from backend.tests.podcast_test_support import video_sample as sample
    from runtime.podcast.podcast_video_plan import timeline_for_video
    from runtime.podcast.podcast_timeline import with_source_ranges

    episode, cues, alignment = sample()
    timeline = timeline_for_video("p", 0, episode, cues, alignment, "/exact/evidence")
    original = deepcopy(timeline)
    projected = with_source_ranges(timeline, episode)
    assert timeline == original and webvtt(projected) == webvtt(original)
    assert projected["script_sha256"] == original["script_sha256"]
    assert all(
        "start" in ref and "end" in ref
        for cue in projected["segments"]
        for ref in cue["source_refs"]
    )
    broken = deepcopy(timeline)
    broken["segments"][0]["turns"][0]["text"] = "不是保存的原文"
    with pytest.raises(ValueError, match="PODCAST_TIMELINE_SOURCE_MISMATCH"):
        with_source_ranges(broken, episode)
