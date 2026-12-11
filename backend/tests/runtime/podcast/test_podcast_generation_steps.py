"""驗證 Podcast 分集在 runtime.podcast 佇列中的生成階段。

測試情境：
- 進度依工作鎖、已保存講稿和已發布成果回報。
- 涵蓋並行分集、恢復講稿與超出內容容量後的省略標記。
環境：需隔離 PostgreSQL，使用合成講稿與音訊。
"""

from copy import deepcopy
from datetime import UTC, datetime
from threading import Lock

import pytest

from backend.tests.product_fixtures import closed_loop
from backend.tests.podcast_test_support import alignment, create, script, wav
from runtime.podcast import podcasts, podcast_scenes, podcast_process
from runtime.storage.database import database_session
from runtime.storage.tables import Podcast, PodcastVideo


pytestmark = pytest.mark.integration


def test_generation_steps_follow_queue_lock_and_published_results(
    closed_loop, monkeypatch
):
    from runtime.podcast import podcast_generation

    owner, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop, video=True)["podcast_id"]

    def view():
        return podcasts.read_podcast(owner.learner_id, identity, dsn=dsn)["generation"][
            "steps"
        ]

    assert [s["status"] for s in view()] == ["queued", "waiting", "waiting", "waiting"]
    state = podcasts.claim_step(dsn=dsn)
    assert view()[0]["status"] == "running" and view()[0]["started_at"]
    metadata = {"job_id": str(identity), "job_token": str(state["token"])}

    # 使用真 provider 工作註冊表，僅替換 HTTP 傳輸。
    def local_progress(jobs):
        values = podcast_process.progress(
            {"jobs": [{"job_id": str(i), "job_token": str(t)} for i, t in jobs if t]}
        )
        return {(j["job_id"], j["job_token"]): j for j in values["jobs"]}

    monkeypatch.setattr(podcast_generation, "live_progress", local_progress)
    with podcast_process.tracked_lock(Lock(), None, metadata, "/script"):
        assert view()[0]["status"] == "running"
    podcasts.finish_step(state, script=script(state), dsn=dsn)
    assert [s["status"] for s in view()] == [
        "completed",
        "queued",
        "waiting",
        "waiting",
    ]
    assert view()[0]["elapsed_seconds"] >= 0
    state = podcasts.claim_step(dsn=dsn)
    podcasts.finish_step(state, audio=wav(), audio_provider="synthetic-test", dsn=dsn)
    assert [s["status"] for s in view()] == [
        "completed",
        "completed",
        "queued",
        "queued",
    ]
    scene = podcast_scenes.claim(dsn=dsn)
    podcast_scenes.save_alignment(scene, alignment(scene), dsn=dsn)
    assert view()[2]["status"] == "completed" and view()[2]["elapsed_seconds"] >= 0
    with database_session(dsn) as db:
        video = db.query(PodcastVideo).filter(PodcastVideo.podcast_id == identity).one()
        video.status = "failed"
        video.started_at = video.finished_at = datetime.now(UTC)
    assert view()[3]["status"] == "failed"
    assert all(s["queue_ahead"] is None for s in view())


def test_omitted_content_survives_script_audio_and_api(closed_loop):
    owner, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop)["podcast_id"]
    state = podcasts.claim_step(dsn=dsn)
    claim = state["episode"]["claims"][0]
    value = {
        "schema": "podcast-script/v2",
        "provider": "synthetic-test",
        "segments": [
            {
                "beat_id": "beat-0",
                "title": "核對通過",
                "turns": [
                    {
                        "speaker": "host",
                        "text": "已核對的內容。",
                        "parts": [
                            {
                                "text": "已核對的內容。",
                                "source_refs": [
                                    {
                                        "source_index": 0,
                                        "evidence_ids": [
                                            e["evidence_id"] for e in claim["evidence"]
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
        ],
        "omitted_content": [
            {"segment_index": 0, "claim_ids": [], "reason": "source_check_failed"}
        ],
    }
    assert podcasts.finish_step(state, script=value, dsn=dsn)
    audio_state = podcasts.claim_step(dsn=dsn)
    assert "omitted_content" not in audio_state["episode"]["script"]
    podcasts.finish_step(
        audio_state, audio=wav(), audio_provider="synthetic-test", dsn=dsn
    )
    episode = podcasts.read_podcast(owner.learner_id, identity, dsn=dsn)["episodes"][0]
    assert episode["omitted_content"] == value["omitted_content"]
    assert episode["script"]["segments"] == value["segments"]


@pytest.fixture
def two_episodes(closed_loop):
    _, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop)["podcast_id"]
    with database_session(dsn) as db:
        row = db.get(Podcast, identity)
        row.episodes = [deepcopy(row.episodes[0]), deepcopy(row.episodes[0])]
    return dsn, identity


def test_parallel_episodes_keep_lease_and_resume_saved_scripts(two_episodes):
    from datetime import timedelta
    from runtime.infra.generation_jobs import check_job

    dsn, identity = two_episodes
    claims = podcasts.claim_step(dsn=dsn, parallel=True)
    assert [c["index"] for c in claims] == [0, 1]
    assert claims[0]["token"] == claims[1]["token"]
    assert podcasts.finish_step(claims[1], script=script(claims[1]), dsn=dsn)
    check_job(Podcast, identity, claims[0]["token"], dsn=dsn)
    assert podcasts.claim_step(dsn=dsn) is None
    # 模擬程序中斷：已保存第二集講稿，未保存第一集；舊 lease 不得再發布。
    with database_session(dsn) as db:
        db.get(Podcast, identity).lease_expires_at = datetime.now(UTC) - timedelta(
            seconds=1
        )
    resumed = podcasts.claim_step(dsn=dsn, parallel=True)
    assert resumed[0]["episode"]["script"] is None
    assert resumed[1]["episode"]["script"] is not None
    assert not podcasts.finish_step(claims[0], script=script(claims[0]), dsn=dsn)
    assert podcasts.finish_step(resumed[0], script=script(resumed[0]), dsn=dsn)
    podcasts.finish_batch(resumed[0], dsn=dsn)
    with database_session(dsn) as db:
        row = db.get(Podcast, identity)
        assert row.status == "pending" and row.lease_token is None
        assert all(e["script"] for e in row.episodes)


def test_worker_produces_episodes_concurrently(two_episodes, monkeypatch):
    from threading import Barrier
    from runtime.podcast import podcast_worker

    dsn, identity = two_episodes
    barrier = Barrier(2)

    def generate(body, **kwargs):
        barrier.wait(timeout=5)
        return script({"episode": body})

    monkeypatch.setattr(podcast_worker, "script", generate)
    monkeypatch.setattr(
        podcast_worker.podcast_titles, "generate", lambda *a, **kw: None
    )
    podcast_worker.step(dsn=dsn, workers=2)
    with database_session(dsn) as db:
        row = db.get(Podcast, identity)
        assert row.status == "pending" and all(e["script"] for e in row.episodes)
