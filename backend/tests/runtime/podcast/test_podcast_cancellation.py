"""隔離 DB → 真 worker／HTTP → 子程序：取消後下一筆工作必須能繼續。

對象：runtime.podcast.podcast_worker 的音訊工作及 runtime.infra.generation_jobs 的取消和租約。
"""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
import sys

import pytest
from sqlalchemy import select

from backend.tests.product_fixtures import closed_loop
from backend.tests.podcast_test_support import complete, create, script, wav
from runtime.podcast import podcasts, podcast_process
from functools import partial
from runtime.podcast.podcast_worker import step
from runtime.workers import BackgroundWorker
from runtime.storage.tables import Podcast, PodcastScenes, PodcastVideo
from runtime.storage.database import database_session
from backend.tests.podcast_process_test_support import (
    provider_server,
    provider,
    wait_until,
    alive,
)
from runtime.infra.generation_jobs import cancellable_job


pytestmark = pytest.mark.integration


# 講稿與集名在後端經 semantic_service 呼叫；以阻塞的模型 HTTP 驗證取消（不需 Gemma，直接走 vLLM 邊界）。
@pytest.mark.parametrize("action", ["cancel", "delete"])
@pytest.mark.parametrize("stage", ["script", "title"])
def test_cancel_or_delete_running_text_job_unblocks_next(
    closed_loop, monkeypatch, action, stage
):
    from runtime.podcast import podcast_worker
    from runtime.infra import semantic_service
    from backend.tests.inference_test_support import blocked_http

    owner, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop)["podcast_id"]
    next_id = create(closed_loop, key="next-job")["podcast_id"]
    blocked = False

    def generate_script(body, **kwargs):
        nonlocal blocked
        assert set(body["hosts"]) == {"host"} and body["series"]["episode_number"] == 1
        if stage == "script" and not blocked:
            blocked = True
            semantic_service.generate("synthetic", {"type": "object"})
        return script({"episode": {"claims": body["claims"]}})

    monkeypatch.setattr(podcast_worker, "script", generate_script)
    original_title = podcast_worker.podcast_titles.generate
    title_started = False

    def generate_title(*args, **kwargs):
        nonlocal title_started
        if stage == "title" and not title_started:
            title_started = True
            return original_title(*args, **kwargs)
        return None

    monkeypatch.setattr(podcast_worker.podcast_titles, "generate", generate_title)
    with blocked_http(monkeypatch) as server:
        worker = BackgroundWorker(
            partial(step, dsn=dsn),
            name="test-podcast",
            error_code="PODCAST_WORKER_FAILED",
        ).start()
        try:
            assert server.entered.wait(5)
            view = podcasts.read_podcast(owner.learner_id, identity, dsn=dsn)
            if action == "cancel":
                podcasts.change_podcast(
                    owner.learner_id, identity, "cancel", view["version"], dsn=dsn
                )
            else:
                podcasts.delete_podcast(owner.learner_id, identity, dsn=dsn)
            # 下一筆的講稿完成即表示 worker 已解鎖；配音不在此案例範圍。
            wait_until(
                lambda: podcasts.read_podcast(owner.learner_id, next_id, dsn=dsn)[
                    "episodes"
                ][0]["script"],
                timeout=8,
            )
            with database_session(dsn) as db:
                row = db.get(Podcast, identity)
                assert row.status == "deleted" and row.lease_token is None
        finally:
            server.release.set()
            worker.stop()
            worker.thread.join(timeout=7)
            assert not worker.thread.is_alive()


@pytest.mark.parametrize("action", ["cancel", "delete"])
def test_cancel_or_delete_running_job_kills_child_and_unblocks_next(
    closed_loop, provider_server, monkeypatch, tmp_path, action
):
    owner, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop)["podcast_id"]
    claimed = podcasts.claim_step(dsn=dsn)
    podcasts.finish_step(claimed, script=script(claimed), dsn=dsn)
    next_id = create(closed_loop, key="next-job")["podcast_id"]
    marker = tmp_path / "started"
    blocked = False

    def generate_audio(body, *, cancelled=None, **kwargs):
        nonlocal blocked
        if not blocked:
            blocked = True
            podcast_process.run(
                [
                    sys.executable,
                    "-c",
                    "import os,time,pathlib,sys;pathlib.Path(sys.argv[1]).write_text(str(os.getpid()));time.sleep(60)",
                    str(marker),
                ],
                timeout=65,
                cancelled=cancelled,
            )
        return wav(), None

    def generate_script(body, **kwargs):
        # 下一筆節目的講稿替身；本案例只阻塞配音。
        return script({"episode": {"claims": body["claims"]}})

    from runtime.podcast import podcast_worker

    monkeypatch.setattr(podcast_worker, "script", generate_script)
    monkeypatch.setattr(podcast_worker.podcast_titles, "generate", lambda *a, **k: None)
    monkeypatch.setattr(provider, "audio", generate_audio)
    worker = BackgroundWorker(
        partial(step, dsn=dsn), name="test-podcast", error_code="PODCAST_WORKER_FAILED"
    ).start()
    try:
        wait_until(lambda: marker.exists() and marker.stat().st_size)
        pid = int(marker.read_text())
        view = podcasts.read_podcast(owner.learner_id, identity, dsn=dsn)
        if action == "cancel":
            podcasts.change_podcast(
                owner.learner_id, identity, "cancel", view["version"], dsn=dsn
            )
        else:
            podcasts.delete_podcast(owner.learner_id, identity, dsn=dsn)
        wait_until(lambda: not alive(pid), timeout=4)
        wait_until(
            lambda: podcasts.read_podcast(owner.learner_id, next_id, dsn=dsn)["status"]
            == "ready",
            timeout=8,
        )
        with database_session(dsn) as db:
            row = db.get(Podcast, identity)
            assert row.status == "deleted"
            assert row.lease_token is None
            assert not any(episode.get("audio") for episode in row.episodes)
    finally:
        with database_session(dsn) as db:
            for row in db.scalars(
                select(Podcast).where(Podcast.status.in_(["pending", "running"]))
            ):
                row.status = "cancelled"
                row.lease_token = row.lease_expires_at = None
        worker.stop()
        worker.thread.join(timeout=7)
        assert not worker.thread.is_alive()


@pytest.mark.parametrize("all_audio_ready", [False, True])
def test_cancel_deletes_completed_media_and_all_child_jobs_but_keeps_material(
    closed_loop, all_audio_ready
):
    owner, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop)["podcast_id"]
    with database_session(dsn) as db:
        row = db.get(Podcast, identity)
        row.episodes = [deepcopy(row.episodes[0]), deepcopy(row.episodes[0])]
    claimed = podcasts.claim_step(dsn=dsn)
    segments = []
    for index, claim in enumerate(claimed["episode"]["claims"]):
        text = claim["text"]
        ref = {
            "source_index": index,
            "evidence_ids": [e["evidence_id"] for e in claim["evidence"]],
        }
        segments.append(
            {
                "beat_id": f"beat-{index}",
                "title": "合成重點",
                "turns": [
                    {
                        "speaker": "host",
                        "text": text,
                        "parts": [{"text": text, "source_refs": [ref]}],
                    }
                ],
            }
        )
    podcasts.finish_step(
        claimed,
        script={
            "schema": "podcast-script/v2",
            "provider": "synthetic",
            "segments": segments,
        },
        dsn=dsn,
    )
    claimed = podcasts.claim_step(dsn=dsn)
    podcasts.finish_step(claimed, audio=wav(), audio_provider="synthetic", dsn=dsn)
    if all_audio_ready:
        complete(dsn)
    view = podcasts.read_podcast(owner.learner_id, identity, dsn=dsn)
    assert view["generation"]["active"] is True
    assert view["generation"]["completed_videos"] == 0
    assert (view["status"] == "ready") is all_audio_ready
    material_id = view["material_id"]
    deleted = podcasts.change_podcast(
        owner.learner_id, identity, "cancel", view["version"], dsn=dsn
    )
    assert deleted == {"schema": "podcast-deleted/v1", "podcast_id": identity}
    with database_session(dsn) as db:
        from runtime.storage.tables import Material, Artifact

        for child in (PodcastScenes, PodcastVideo):
            assert db.scalar(select(child).where(child.podcast_id == identity)) is None
        assert db.get(Material, material_id).discard_requested_at is None
        assert not list(
            db.scalars(
                select(Artifact).where(
                    Artifact.material_id == material_id,
                    Artifact.kind == "podcast_audio",
                )
            )
        )
    assert podcasts.list_podcasts(owner.learner_id, dsn=dsn)["podcasts"] == []


@pytest.mark.parametrize("expired", [False, True])
def test_audio_lease_tracks_worker_liveness_not_generation_duration(
    closed_loop, provider_server, expired
):
    owner, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop)["podcast_id"]
    claimed = podcasts.claim_step(dsn=dsn)
    podcasts.finish_step(claimed, script=script(claimed), dsn=dsn)
    claimed = podcasts.claim_step(dsn=dsn)
    old_expiry = datetime.now(UTC) + timedelta(seconds=-1 if expired else 4)
    with database_session(dsn) as db:
        db.get(Podcast, identity).lease_expires_at = old_expiry

    def read_lease():
        with database_session(dsn) as db:
            row = db.get(Podcast, identity)
            return row.status, row.lease_token, row.lease_expires_at

    with cancellable_job(Podcast, identity, claimed["token"], dsn=dsn) as metadata:
        with podcast_process.job(metadata) as cancelled:
            if expired:
                wait_until(cancelled.is_set)
                assert read_lease()[2] == old_expiry  # 不復活已失去執行權的 worker。
            else:
                wait_until(lambda: read_lease()[2] > old_expiry + timedelta(minutes=10))
                wait_until(lambda: datetime.now(UTC) > old_expiry)
                status, token, expiry = read_lease()
                assert (
                    status == "running"
                    and token == claimed["token"]
                    and expiry > datetime.now(UTC)
                )
                assert not cancelled.is_set()
                podcasts.delete_podcast(owner.learner_id, identity, dsn=dsn)
                wait_until(cancelled.is_set)
                assert read_lease() == ("deleted", None, None)


@pytest.mark.parametrize("model", [PodcastVideo, PodcastScenes])
def test_child_lease_renews_and_delete_still_cancels(
    closed_loop, provider_server, model
):
    from uuid import UUID, uuid4

    owner, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop, video=True)["podcast_id"]
    complete(dsn)
    token = uuid4()
    old_expiry = datetime.now(UTC) + timedelta(seconds=3)
    with database_session(dsn) as db:
        row = db.scalar(select(model).where(model.podcast_id == identity))
        if row is None:
            row = PodcastScenes(
                scene_id=uuid4(),
                podcast_id=identity,
                episode_index=0,
                input_sha256="a" * 64,
                status="pending",
                version=1,
                created_at=datetime.now(UTC),
            )
            db.add(row)
        row.status = "running"
        row.lease_token = token
        row.lease_expires_at = old_expiry
        child_id = getattr(row, model.__mapper__.primary_key[0].name)

    def expiry():
        with database_session(dsn) as db:
            return db.get(model, child_id).lease_expires_at

    with cancellable_job(model, child_id, token, dsn=dsn) as metadata:
        with podcast_process.job(metadata) as cancelled:
            wait_until(lambda: expiry() > old_expiry + timedelta(minutes=10))
            wait_until(lambda: datetime.now(UTC) > old_expiry)
            assert not cancelled.is_set()
            podcasts.delete_podcast(owner.learner_id, identity, dsn=dsn)
            wait_until(cancelled.is_set)


def test_preview_requires_all_media_and_retry_preserves_ready_episodes(closed_loop):
    owner, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop, video=True)["podcast_id"]
    with database_session(dsn) as db:
        row = db.get(Podcast, identity)
        row.episodes = [deepcopy(row.episodes[0]) for _ in range(3)]
    for _ in range(3):
        complete(dsn)
    view = podcasts.read_podcast(owner.learner_id, identity, dsn=dsn)
    original_audio = [e["audio"] for e in view["episodes"]]
    assert view["status"] == "ready" and not view["generation"]["preview_ready"]
    with database_session(dsn) as db:
        rows = list(
            db.scalars(
                select(PodcastVideo)
                .where(PodcastVideo.podcast_id == identity)
                .order_by(PodcastVideo.episode_index)
            )
        )
        rows[0].status = "ready"
        from uuid import UUID

        rows[0].artifact_id = UUID(original_audio[0]["artifact_id"])
        rows[0].manifest = {"synthetic": True}
        rows[1].status = "failed"
        rows[1].error_code = "VIDEO_PROVIDER_UNAVAILABLE"
        rows[2].status = "cancelled"
        ready_version = rows[0].version
    view = podcasts.read_podcast(owner.learner_id, identity, dsn=dsn)
    assert view["generation"]["completed_videos"] == 1
    assert (
        view["generation"]["retryable_videos"]
        and not view["generation"]["preview_ready"]
    )
    podcasts.change_podcast(
        owner.learner_id, identity, "retry", view["version"], dsn=dsn
    )
    with database_session(dsn) as db:
        rows = list(
            db.scalars(
                select(PodcastVideo)
                .where(PodcastVideo.podcast_id == identity)
                .order_by(PodcastVideo.episode_index)
            )
        )
        assert [r.status for r in rows] == ["ready", "pending", "pending"]
        assert rows[0].version == ready_version
        assert [
            e["audio"] for e in db.get(Podcast, identity).episodes
        ] == original_audio
        for row in rows:
            row.status = "ready"
            row.artifact_id = UUID(original_audio[row.episode_index]["artifact_id"])
            row.manifest = {"synthetic": True}
    assert podcasts.read_podcast(owner.learner_id, identity, dsn=dsn)["generation"][
        "preview_ready"
    ]
