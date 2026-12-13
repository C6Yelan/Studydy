"""以瀏覽器驗證 Podcast 移除互動入口後，播放功能仍可用。

- 確認播放頁沒有針對目前段落提問或進入既有測驗的按鈕。
- 確認播放器可載入 FLAC，並可讀取原教材版本的逐字稿及播放用的內部字幕。
- 確認沒有 provider 請求，也沒有新增語音對話、題組會話或作答事件。
環境與流程：瀏覽器 → 真實 Podcast API → 隔離的 PostgreSQL 與合成音訊。
"""

import json
from threading import Event, Thread
from sqlalchemy import select, func
import runtime.api.app as api
from runtime.voice import voice
from runtime.podcast import podcast_scenes as scenes, podcast_videos as videos
from runtime.podcast.scene_alignment import normalized
from runtime.storage.tables import (
    VoiceConversation,
    VoiceTurn,
    StudySession,
    AnswerEvent,
)
from runtime.storage.database import database_session
from backend.tests.browser_e2e_runner import browser_app, local_api, main as run_browser
from backend.tests.product_fixtures import closed_loop
from backend.tests.podcast_test_support import beats, new_head, wav
from backend.tests.qa_fixtures import qa_model

import pytest


pytestmark = pytest.mark.integration


def test_podcast_voice_assessment_browser_uses_original_revision(
    closed_loop, monkeypatch
):
    learner, source, settings, document, dsn, _ = closed_loop
    view = beats(
        closed_loop,
        spoken="堆疊會依後進先出的順序處理。先放入的項目會留在較後面處理，最後放入的項目會先被取出。例如先放入第一個項目，再放入第二個項目，取出時會先得到第二個項目。",
    )
    state = scenes.claim(dsn=dsn)
    quote = normalized(
        " ".join(t["text"] for t in state["episode"]["script"]["segments"][0]["turns"])
    )[:12]
    from runtime.podcast.podcast_cues import align_captions, caption_units

    turns = [
        t["text"] for s in state["episode"]["script"]["segments"] for t in s["turns"]
    ]
    units = caption_units(turns)
    words = [
        {"word": unit["text"], "start": i / len(units), "end": (i + 0.8) / len(units)}
        for i, unit in enumerate(units)
    ]
    scenes.finish(
        state,
        {
            "starts": [0],
            "anchors": [
                {
                    "script_offset": 0,
                    "text": quote,
                    "audio_start": 0,
                    "boundary_script_offset": 0,
                    "boundary_text": quote,
                    "boundary_audio_start": 0,
                }
            ],
            "duration": 1,
            "method": "synthetic",
            "producer": "fixture",
            "caption_alignment": align_captions(turns, words, 1),
        },
        dsn=dsn,
    )
    # 建立時沒勾影片：音訊完成即開啟預覽，逐字稿與字幕來自分鏡對齊，播放器直接播 FLAC 音訊。
    assert videos.claim(dsn=dsn) is None
    new_head(closed_loop)
    requests = []

    def provider(path, body):
        requests.append(path)
        if path == "/semantics":
            if "context" in body["request"]:
                assert body["request"]["context"]["turns"]
            return qa_model(body, "這個回答引用原版本教材的必要條件。")
        if path == "/audio":
            return wav()
        raise AssertionError("UNEXPECTED_PROVIDER_REQUEST")

    monkeypatch.setattr(voice, "provider", provider)
    monkeypatch.setattr(api, "runtime_binding", lambda _: {})
    app = browser_app(settings, dsn)
    monkeypatch.setenv("STUDYDY_E2E_PODCAST_INTERACTION", "true")
    monkeypatch.setenv(
        "STUDYDY_E2E_PODCAST_DATA",
        json.dumps(
            {
                "podcast": str(view["podcast_id"]),
                "material": str(source.material_id),
                "revision": document["revision"],
                "run": view["run_id"],
            }
        ),
    )
    stop = Event()
    errors = []

    def worker():
        while not stop.wait(0.05):
            try:
                voice.step(dsn=dsn)
            except Exception as error:
                errors.append(type(error).__name__)
                return

    thread = Thread(target=worker)
    thread.start()
    try:
        with local_api(app):
            assert (
                run_browser("e2e/api/podcasts/podcast-interaction.spec.ts", timeout_seconds=120)
                == 0
            )
    finally:
        stop.set()
        thread.join(timeout=10)
    assert not thread.is_alive() and not errors and requests == []
    with database_session(dsn) as db:
        conversation = db.scalar(select(VoiceConversation))
        turn = db.scalar(select(VoiceTurn))
        study = db.scalar(select(StudySession))
        assert conversation is None and turn is None and study is None
        assert db.scalar(select(func.count()).select_from(AnswerEvent)) == 0
