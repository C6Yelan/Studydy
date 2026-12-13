"""驗證 runtime.podcast 分鏡工作的保存、讀回與重排。

測試情境：
- 重開分集可讀已發布分鏡且保留音訊。
- 過期、刪除、音訊異動和不合格時間點的分鏡不可發布。
環境：需隔離 PostgreSQL，對齊回應由測試提供。
"""

from runtime.errors import PodcastError
from copy import deepcopy
from uuid import uuid4
import pytest
from sqlalchemy import select
from backend.tests.product_fixtures import closed_loop
from backend.tests.podcast_test_support import alignment, create, ready, wav
from runtime.podcast import podcast_scenes as scenes, podcasts
from runtime.podcast.scene_alignment import normalized
from runtime.errors import SourceError
from runtime.storage.tables import PodcastScenes, Podcast
from runtime.storage.database import database_session


pytestmark = pytest.mark.integration


def test_publish_reopen_and_preserve_audio(closed_loop):
    owner, _, _, _, dsn, _ = closed_loop
    identity = ready(closed_loop)
    before = podcasts.read_podcast(owner.learner_id, identity, dsn=dsn)
    state = scenes.claim(dsn=dsn)
    value = alignment(state)
    assert scenes.save_alignment(state, value, dsn=dsn)
    scenes.finish(state, value, dsn=dsn)
    result = scenes.read(owner.learner_id, identity, dsn=dsn)
    manifest = result["episodes"][0]["manifest"]
    assert result["episodes"][0]["status"] == "ready"
    assert manifest["alignment_producer"] == "synthetic-test"
    episode = before["episodes"][0]
    assert [scene["beat_id"] for scene in manifest["scenes"]] == [
        beat["beat_id"] for beat in episode["script"]["segments"]
    ]
    assert [scene["claim_ids"] for scene in manifest["scenes"]] == [
        [claim["claim_id"]] for claim in episode["claims"]
    ]
    after = podcasts.read_podcast(owner.learner_id, identity, dsn=dsn)
    assert (
        next(s for s in after["generation"].pop("steps") if s["step"] == "alignment")[
            "status"
        ]
        == "completed"
    )
    before["generation"].pop("steps")
    assert before["generation"].pop("active") is True
    assert after["generation"].pop("active") is False
    assert after == before
    with pytest.raises(PodcastError, match="RESOURCE_NOT_FOUND"):
        scenes.read(uuid4(), identity, dsn=dsn)


def test_delete_rejects_late_scene_results(closed_loop):
    owner, _, _, _, dsn, _ = closed_loop
    identity = ready(closed_loop)
    state = scenes.claim(dsn=dsn)
    podcasts.delete_podcast(owner.learner_id, identity, dsn=dsn)
    with pytest.raises(PodcastError, match="RESOURCE_NOT_FOUND"):
        scenes.finish(state, alignment(state), dsn=dsn)
    with database_session(dsn) as db:
        assert not db.scalars(select(PodcastScenes)).all()


def test_malformed_timing_and_changed_audio_are_not_published(closed_loop):
    owner, _, _, _, dsn, _ = closed_loop
    identity = ready(closed_loop)
    state = scenes.claim(dsn=dsn)
    invalid = alignment(state)
    invalid["duration"] += 3
    with pytest.raises(SourceError, match="SCENE_ALIGNMENT_INVALID"):
        scenes.save_alignment(state, invalid, dsn=dsn)
    valid = alignment(state)
    with database_session(dsn) as db:
        row = db.get(Podcast, identity)
        episodes = deepcopy(row.episodes)
        episodes[0]["audio"]["sha256"] = "0" * 64
        row.episodes = episodes
    scenes.finish(state, valid, dsn=dsn)
    assert (
        scenes.read(owner.learner_id, identity, dsn=dsn)["episodes"][0]["status"]
        == "unprepared"
    )
    with database_session(dsn) as db:
        assert db.get(PodcastScenes, state["scene_id"]).manifest is None


def test_corrected_audio_requeues_cancelled_scenes_and_rejects_old_result(closed_loop):
    owner, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop)["podcast_id"]
    state = podcasts.claim_step(dsn=dsn)
    claim = state["episode"]["claims"][0]
    text = claim["text"]
    ref = {
        "source_index": 0,
        "evidence_ids": [e["evidence_id"] for e in claim["evidence"]],
    }
    script = {
        "schema": "podcast-script/v2",
        "provider": "synthetic",
        "segments": [
            {
                "beat_id": "beat-0",
                "title": "合成重點",
                "turns": [
                    {
                        "speaker": "host",
                        "text": text,
                        "parts": [{"text": text, "source_refs": [ref]}],
                    }
                ],
            }
        ],
    }
    assert podcasts.finish_step(state, script=script, dsn=dsn)
    assert podcasts.finish_step(
        podcasts.claim_step(dsn=dsn), audio=wav(), audio_provider="synthetic", dsn=dsn
    )
    old = scenes.claim(dsn=dsn)
    with database_session(dsn) as db:
        saved = db.get(PodcastScenes, old["scene_id"])
        saved.status = "cancelled"
        saved.lease_token = saved.lease_expires_at = None
        row = db.get(Podcast, identity)
        episodes = deepcopy(row.episodes)
        episodes[0]["audio"]["sha256"] = "0" * 64
        row.episodes = episodes
        scenes.enqueue(db, row, 0)
    scenes.finish(old, alignment(old), dsn=dsn)
    assert (
        scenes.read(owner.learner_id, identity, dsn=dsn)["episodes"][0]["status"]
        == "pending"
    )
    new = scenes.claim(dsn=dsn)
    assert new["episode"]["audio"]["sha256"] == "0" * 64
    scenes.finish(new, alignment(new), dsn=dsn)
    assert (
        scenes.read(owner.learner_id, identity, dsn=dsn)["episodes"][0]["status"]
        == "ready"
    )


def test_worker_consumes_audio_and_saves_actual_provider_identity(
    closed_loop, monkeypatch
):
    owner, _, _, _, dsn, _ = closed_loop
    identity = ready(closed_loop)
    calls = []

    def provider(path, body):
        assert path == "/align" and body["audio"] and body["texts"]
        calls.append(path)
        n = len(body["texts"])
        starts = [i / n for i in range(n)]
        return {
            "starts": starts,
            "anchors": [
                {
                    "script_offset": 0,
                    "text": normalized(t)[:12],
                    "audio_start": starts[i],
                    "boundary_script_offset": 0,
                    "boundary_text": normalized(t)[:12],
                    "boundary_audio_start": starts[i],
                }
                for i, t in enumerate(body["texts"])
            ],
            "duration": 1,
            "method": "synthetic-test",
            "producer": "synthetic-provider",
        }

    monkeypatch.setattr(scenes, "provider", provider)
    assert scenes.step(dsn=dsn)
    view = scenes.read(owner.learner_id, identity, dsn=dsn)
    assert view["episodes"][0]["status"] == "ready"
    assert view["episodes"][0]["manifest"]["alignment_producer"] == "synthetic-provider"
    assert calls == ["/align"]
