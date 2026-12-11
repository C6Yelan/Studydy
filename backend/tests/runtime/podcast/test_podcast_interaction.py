"""Podcast → exact-revision Voice／Assessment；只用隔離 DB 與合成內容。

對象：runtime.podcast 的互動入口與 runtime.voice、learning_adaptation 的建立流程。
"""

from copy import deepcopy
from backend.tests.qa_fixtures import grounded_answer
from pathlib import Path
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, func
from backend.tests.product_fixtures import closed_loop, seed_study_session
from backend.tests.podcast_test_support import beats, new_head
from runtime.podcast import podcasts, podcast_scenes as scenes, podcast_videos as videos
from runtime.voice import voice
from runtime.api.app import create_app, ApiSettings
from runtime.podcast.podcast_script import digest
from runtime.podcast.podcast_timeline import build_timeline, webvtt
from runtime.podcast.scene_alignment import normalized
from runtime.errors import SourceError
from runtime.storage.tables import Podcast, PodcastScenes, VoiceTurn, AnswerEvent
from runtime.storage.database import database_session
from learning_adaptation.study_sessions import set_current_study_concept


pytestmark = pytest.mark.integration


def context(view):
    episode = view["episodes"][0]
    return {
        "podcast_id": str(view["podcast_id"]),
        "episode_index": 0,
        "script_sha256": digest(episode["script"]),
        "source_refs": [
            {
                "segment_index": 0,
                "turn_index": 0,
                "start": 0,
                "end": len(episode["script"]["segments"][0]["turns"][0]["text"]),
            }
        ],
    }


def test_beats_queue_alignment_and_timeline_without_video(closed_loop):
    owner, _, _, _, dsn, _ = closed_loop
    view = beats(
        closed_loop,
        spoken="堆疊會依後進先出的順序處理。先放入的項目會留在較後面處理，最後放入的項目會先被取出。例如先放入第一個項目，再放入第二個項目，取出時會先得到第二個項目。",
    )
    # 建立時沒勾影片：不生成影片，分鏡對齊與時間軸照常。
    assert (
        videos.read(owner.learner_id, view["podcast_id"], 0, dsn=dsn)["status"]
        == "unprepared"
    )
    state = scenes.claim(dsn=dsn)
    assert state
    spoken = " ".join(
        t["text"] for t in state["episode"]["script"]["segments"][0]["turns"]
    )
    quote = normalized(spoken)[:12]
    alignment = {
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
    }
    from runtime.podcast.podcast_cues import align_captions, caption_units

    turns = [
        t["text"] for s in state["episode"]["script"]["segments"] for t in s["turns"]
    ]
    units = caption_units(turns)
    words = [
        {"word": unit["text"], "start": i / len(units), "end": (i + 0.8) / len(units)}
        for i, unit in enumerate(units)
    ]
    alignment["caption_alignment"] = align_captions(turns, words, 1)
    scenes.finish(state, alignment, dsn=dsn)
    manifest = scenes.read(owner.learner_id, view["podcast_id"], dsn=dsn)["episodes"][
        0
    ]["manifest"]
    timeline = build_timeline(view["podcast_id"], 0, view["episodes"][0], manifest)
    assert timeline["segments"][0]["beat_ids"] == ["beat-0"]
    assert len(timeline["segments"][0]["source_bindings"]) == len(
        view["episodes"][0]["claims"]
    )
    assert timeline["source_resolver"] == view["source_resolver"]
    assert webvtt(timeline).startswith("WEBVTT")
    assert len(timeline["captions"]) > len(timeline["segments"])
    assert webvtt(timeline).count(" --> ") == len(timeline["captions"])
    assert timeline["segments"][0]["source_refs"] == [
        {"segment_index": 0, "turn_index": i, "start": 0, "end": len(text)}
        for i, text in enumerate(turns)
    ]


@pytest.fixture
def timeline_client(closed_loop, monkeypatch):
    import runtime.api.app as api

    monkeypatch.setattr(api, "runtime_binding", lambda _: {})
    _, _, settings, _, dsn, token = closed_loop
    view = beats(
        closed_loop, spoken="堆疊會依後進先出的順序處理。先放入的項目會留在較後面處理。"
    )
    origin = "http://127.0.0.1:4173"
    client = TestClient(
        create_app(
            ApiSettings(
                profile="local",
                public_origin=origin,
                secure_cookie=False,
                local_config=settings,
                dsn=dsn,
            )
        ),
        base_url=origin,
    )
    client.cookies.set("studydy_session", token)
    root = f"/v1/podcasts/{view['podcast_id']}/episodes/0"
    return view, client, root


def test_timeline_api_waits_for_alignment_after_audio_finishes(
    closed_loop, timeline_client
):
    """音訊完成後、對齊寫入前讀時間軸：回可重試的 409，不是 500。"""
    owner, _, _, _, dsn, _ = closed_loop
    view, client, root = timeline_client

    def not_ready(path):
        response = client.get(root + path)
        assert response.status_code == 409
        assert response.json()["reason_code"] == "PODCAST_TIMELINE_NOT_READY"
        assert response.json()["retryable"] is True

    assert view["episodes"][0]["audio"]
    assert (
        scenes.read(owner.learner_id, view["podcast_id"], dsn=dsn)["episodes"][0][
            "status"
        ]
        == "pending"
    )
    not_ready("/timeline")
    not_ready("/subtitles")
    assert client.get(root + "/export/md").json()["reason_code"] == "SCENE_CONFLICT"
    state = scenes.claim(dsn=dsn)
    assert state
    not_ready("/timeline")
    spoken = " ".join(
        t["text"] for t in state["episode"]["script"]["segments"][0]["turns"]
    )
    quote = normalized(spoken)[:12]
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
        },
        dsn=dsn,
    )
    response = client.get(root + "/timeline")
    assert (
        response.status_code == 200
        and response.json()["schema"] == "podcast-transcript-timeline/v1"
    )
    with database_session(dsn) as db:
        row = db.scalar(
            select(PodcastScenes).where(PodcastScenes.podcast_id == view["podcast_id"])
        )
        row.manifest = {**row.manifest, "duration": row.manifest["duration"] + 1}
    response = client.get(root + "/timeline")
    assert response.status_code == 409
    assert response.json()["reason_code"] == "PODCAST_TIMELINE_SOURCE_MISMATCH"
    assert response.json()["retryable"] is False


def test_timeline_api_reports_alignment_that_will_not_finish(
    closed_loop, timeline_client
):
    """對齊失敗或沒有對齊工作（舊版講稿不建工作）不會自行完成：回不可重試的 409。"""
    owner, _, _, _, dsn, _ = closed_loop
    view, client, root = timeline_client

    def unavailable(status):
        assert (
            scenes.read(owner.learner_id, view["podcast_id"], dsn=dsn)["episodes"][0][
                "status"
            ]
            == status
        )
        for path in ("/timeline", "/subtitles"):
            response = client.get(root + path)
            assert response.status_code == 409
            assert response.json()["reason_code"] == "PODCAST_TIMELINE_UNAVAILABLE"
            assert response.json()["retryable"] is False
        assert client.get(root + "/export/md").json()["reason_code"] == "SCENE_CONFLICT"

    state = scenes.claim(dsn=dsn)
    assert state
    scenes.finish(state, error="SCENE_ALIGNMENT_FAILED", dsn=dsn)
    unavailable("failed")
    # 舊版講稿（script.schema != SCHEMA）不建立對齊工作，讀取時就是沒有場景列的 unprepared。
    with database_session(dsn) as db:
        db.execute(
            PodcastScenes.__table__.delete().where(
                PodcastScenes.podcast_id == view["podcast_id"]
            )
        )
    unavailable("unprepared")


def test_voice_old_revision_context_and_assessment_authority(closed_loop):
    learner, source, _, original, dsn, _ = closed_loop
    owner = learner.learner_id
    view = beats(closed_loop)
    locator = context(view)
    updated = new_head(closed_loop)
    conversation = voice.create(
        owner,
        source.material_id,
        "from-podcast",
        revision=original["revision"],
        dsn=dsn,
    )
    cid = conversation["conversation_id"]
    assert (
        voice.create(
            owner,
            source.material_id,
            "from-podcast",
            revision=original["revision"],
            dsn=dsn,
        )
        == conversation
    )
    with pytest.raises(SourceError, match="IDEMPOTENCY_CONFLICT"):
        voice.create(
            owner,
            source.material_id,
            "from-podcast",
            revision=updated["revision"],
            dsn=dsn,
        )
    turn = voice.add_turn(
        owner, cid, "question", "這裡的條件是什麼？", context=locator, dsn=dsn
    )
    assert (
        voice.add_turn(
            owner, cid, "question", "這裡的條件是什麼？", context=locator, dsn=dsn
        )
        == turn
    )
    changed = deepcopy(locator)
    changed["source_refs"][0]["end"] -= 1
    with pytest.raises(SourceError, match="IDEMPOTENCY_CONFLICT"):
        voice.add_turn(
            owner, cid, "question", "這裡的條件是什麼？", context=changed, dsn=dsn
        )
    state = voice.claim(dsn=dsn)
    assert state["revision"] == original["revision"]
    voice.finish(state, grounded_answer(state, dsn, "原版本教材支持的回答。"), dsn=dsn)
    assert voice.claim(dsn=dsn) is None  # 文字問答不再等待或製作 TTS。
    read = voice.read(owner, cid, dsn=dsn)
    assert (
        not read["is_current_revision"]
        and read["source_resolver"] == view["source_resolver"]
    )
    with database_session(dsn) as db:
        stored = db.get(VoiceTurn, turn["turn_id"]).context
        assert set(stored) == {
            "podcast_id",
            "episode_index",
            "script_sha256",
            "source_refs",
            "references",
        }
        assert "text" not in str(stored) and "script" not in {
            k for k in stored if k != "script_sha256"
        }
        assert db.scalar(select(func.count()).select_from(AnswerEvent)) == 0
    concept = view["concept_ids"][0]
    study = seed_study_session(
        learner,
        source.material_id,
        original["revision"],
        "podcast-assessment",
        current_concept_id=concept,
        dsn=dsn,
    )
    same = seed_study_session(
        learner,
        source.material_id,
        original["revision"],
        "podcast-assessment-again",
        current_concept_id=concept,
        dsn=dsn,
    )
    assert (
        same.study_session_id == study.study_session_id
        and same.knowledge_structure_revision == original["revision"]
    )
    with database_session(dsn) as db:
        assert db.scalar(select(func.count()).select_from(AnswerEvent)) == 0
    podcasts.delete_podcast(owner, view["podcast_id"], dsn=dsn)
    assert (
        voice.read(owner, cid, dsn=dsn)["turns"][0]["answer"]
        == read["turns"][0]["answer"]
    )
    with pytest.raises(SourceError, match="VOICE_PODCAST_CONTEXT_INVALID"):
        voice.add_turn(
            owner, cid, "after-delete", "再說一次？", context=locator, dsn=dsn
        )


@pytest.mark.parametrize(
    "change", ["owner", "revision", "hash", "range", "negative", "boolean", "overlap"]
)
def test_context_rejects_forgery(closed_loop, change):
    learner, source, _, document, dsn, _ = closed_loop
    view = beats(closed_loop)
    locator = context(view)
    cid = voice.create(
        learner.learner_id,
        source.material_id,
        "context-rejection",
        revision=document["revision"],
        dsn=dsn,
    )["conversation_id"]
    if change == "revision":
        updated = new_head(closed_loop)
        cid = voice.create(
            learner.learner_id,
            source.material_id,
            "wrong-revision",
            revision=updated["revision"],
            dsn=dsn,
        )["conversation_id"]
    elif change == "hash":
        locator["script_sha256"] = "f" * 64
    elif change == "range":
        locator["source_refs"][0]["end"] = 99999
    elif change == "negative":
        locator["source_refs"][0]["segment_index"] = -1
    elif change == "boolean":
        locator["episode_index"] = False
    elif change == "overlap":
        locator["source_refs"] *= 2
    with pytest.raises(RuntimeError):
        voice.add_turn(
            uuid4() if change == "owner" else learner.learner_id,
            cid,
            "bad",
            "問題",
            context=locator,
            dsn=dsn,
        )
    assert voice.read(learner.learner_id, cid, dsn=dsn)["turns"] == []


def test_recording_context_and_late_answer_after_cancel_or_delete(closed_loop):
    learner, source, _, doc, dsn, _ = closed_loop
    owner = learner.learner_id
    view = beats(closed_loop)
    locator = context(view)
    cid = voice.create(
        owner,
        source.material_id,
        "recording-context",
        revision=doc["revision"],
        dsn=dsn,
    )["conversation_id"]
    turn = voice.add_turn(
        owner, cid, "record", recording=b"synthetic", context=locator, dsn=dsn
    )
    voice.finish(voice.claim(dsn=dsn), {"text": "辨識的問題"}, dsn=dsn)
    state = voice.claim(dsn=dsn)
    assert state["context"]["source_refs"] == locator["source_refs"]
    voice.action(owner, cid, turn["turn_id"], "cancel", dsn=dsn)
    voice.finish(
        state, {"text": "晚到回答", "supported": True, "citations": [0]}, dsn=dsn
    )
    assert voice.read(owner, cid, dsn=dsn)["turns"][0]["answer"] is None
    voice.add_turn(owner, cid, "second", "新問題", context=locator, dsn=dsn)
    state = voice.claim(dsn=dsn)
    podcasts.delete_podcast(owner, view["podcast_id"], dsn=dsn)
    with pytest.raises(SourceError, match="VOICE_PODCAST_CONTEXT_INVALID"):
        voice.finish(
            state,
            {"text": "刪除後不可發布", "supported": True, "citations": [0]},
            dsn=dsn,
        )
    voice.finish(state, error="VOICE_PODCAST_CONTEXT_INVALID", dsn=dsn)
    assert voice.read(owner, cid, dsn=dsn)["turns"][1]["answer"] is None


def test_voice_context_recording_api_validates_owner_revision_and_ranges(
    closed_loop, monkeypatch
):
    import json
    import runtime.api.app as api

    learner, source, settings, document, dsn, token = closed_loop
    view = beats(closed_loop)
    locator = context(view)
    new_head(closed_loop)
    monkeypatch.setattr(api, "runtime_binding", lambda _: {})
    origin = "http://127.0.0.1:4183"
    app = create_app(
        ApiSettings(
            profile="local",
            public_origin=origin,
            secure_cookie=False,
            local_config=settings,
            dsn=dsn,
        )
    )
    client = TestClient(app, base_url=origin)
    headers = {
        "Origin": origin,
        "Idempotency-Key": "api-context",
        "X-Studydy-Browser-Id": str(uuid4()),
    }
    url = f"/v1/materials/{source.material_id}/voice-conversations"
    assert (
        client.post(
            url,
            headers=headers,
            json={"knowledge_structure_revision": document["revision"]},
        ).status_code
        == 401
    )
    client.cookies.set("studydy_session", token)
    assert (
        client.post(
            url, headers=headers, json={"knowledge_structure_revision": ""}
        ).status_code
        == 400
    )
    created = client.post(
        url,
        headers=headers,
        json={"knowledge_structure_revision": document["revision"]},
    )
    assert created.status_code == 201, created.text
    assert created.json()["knowledge_structure_revision"] == document["revision"]
    cid = created.json()["conversation_id"]
    recording_url = f"/v1/voice-conversations/{cid}/recordings"
    malformed = {**locator, "episode_index": False}
    assert (
        client.post(
            recording_url,
            headers={**headers, "X-Studydy-Podcast-Context": json.dumps(malformed)},
            content=b"synthetic",
        ).status_code
        == 400
    )
    wrong = {**locator, "script_sha256": "f" * 64}
    rejected = client.post(
        recording_url,
        headers={**headers, "X-Studydy-Podcast-Context": json.dumps(wrong)},
        content=b"synthetic",
    )
    assert (
        rejected.status_code == 409
        and rejected.json()["reason_code"] == "VOICE_PODCAST_CONTEXT_INVALID"
    )
    recorded = client.post(
        recording_url,
        headers={**headers, "X-Studydy-Podcast-Context": json.dumps(locator)},
        content=b"synthetic",
    )
    assert recorded.status_code == 202, recorded.text
    voice.finish(voice.claim(dsn=dsn), {"text": "錄音辨識的問題"}, dsn=dsn)
    stored = client.get(f"/v1/voice-conversations/{cid}").json()
    assert stored["turns"][0]["context"]["source_refs"] == locator["source_refs"]
    assert stored["source_resolver"] == view["source_resolver"]
    assert (
        stored["turns"][0]["mode"] == "voice"
        and stored["turns"][0]["status"] == "pending"
    )
    assert (
        client.post(
            f"/v1/voice-conversations/{cid}/turns/{recorded.json()['turn_id']}/actions",
            headers={"Origin": origin},
            json={"action": "send", "question": "不應再人工送出"},
        ).status_code
        == 400
    )
    state = voice.claim(dsn=dsn)
    assert (
        state["question"] == "錄音辨識的問題"
        and state["revision"] == document["revision"]
    )
