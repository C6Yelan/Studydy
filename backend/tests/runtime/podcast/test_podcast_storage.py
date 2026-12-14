"""驗證 Podcast 音訊與影片的保存、轉檔及帳號空間上限。

- 合成 WAV 與 FLAC 的編解碼案例可獨立離線執行。
- 分集播放、選擇是否生成影片、刪除影片與既有 WAV 轉檔使用隔離的 PostgreSQL。
- 帳號用量、分段上傳與超額拒絕也使用隔離的 PostgreSQL。
流程：API 或轉檔工具 → runtime.podcast 的媒體處理與 runtime.accounts.storage_usage 的用量管理 → 資料庫及暫存檔案。
測試使用合成音訊，無須呼叫真實模型。
"""

from copy import deepcopy
from hashlib import sha256
import io
import math
import os
import wave

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import runtime.api.app as api
from backend.tests.media_source_test_support import _youtube
from backend.tests.product_fixtures import closed_loop  # noqa: F401
from backend.tests.podcast_test_support import bundle, complete, create, script
from runtime.sources import media_sources
from runtime.podcast import (
    podcast_audio_flac,
    podcast_progress,
    podcast_scenes as scenes,
    podcast_videos as videos,
    podcasts,
)
from runtime.accounts import storage_usage
from runtime.audio import episode_wav, flac_to_wav, wav_to_flac
from runtime.podcast.podcast_script import SCHEMA
from runtime.podcast.scene_alignment import normalized
from runtime.storage import artifacts
from runtime.storage.database import database_session
from runtime.storage.tables import Artifact, Podcast, PodcastVideo


pytestmark = pytest.mark.integration

ORIGIN = "http://127.0.0.1:4183"


def ffmpeg_wav(seconds=2):
    """與 provider 的 FFmpeg 母帶輸出同形：fmt 之後還有 LIST/INFO 區塊。"""
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(24000)
        audio.writeframes(
            b"".join(
                int(6000 * math.sin(i / 9)).to_bytes(2, "little", signed=True)
                for i in range(24000 * seconds)
            )
        )
    data = output.getvalue()
    info = b"INFOISFT\x0e\x00\x00\x00Lavf61.1.100\x00\x00"
    chunk = b"LIST" + len(info).to_bytes(4, "little") + info
    body = data[12:36] + chunk + data[36:]
    return b"RIFF" + (len(body) + 4).to_bytes(4, "little") + b"WAVE" + body


def client_for(fixture):
    _, _, settings, _, dsn, token = fixture
    client = TestClient(
        api.create_app(
            api.ApiSettings(
                profile="local",
                public_origin=ORIGIN,
                secure_cookie=False,
                local_config=settings,
                dsn=dsn,
            )
        ),
        base_url=ORIGIN,
    )
    client.cookies.set("studydy_session", token)
    return client


def finish_audio(dsn, audio):
    state = podcasts.claim_step(dsn=dsn)
    assert podcasts.finish_step(state, script=script(state), dsn=dsn)
    state = podcasts.claim_step(dsn=dsn)
    assert podcasts.finish_step(
        state, audio=audio, audio_provider="synthetic-test", dsn=dsn
    )


def test_flac_codec_compresses_wav_and_damaged_audio_differs():
    wav = ffmpeg_wav()
    flac = wav_to_flac(wav)
    assert flac[:4] == b"fLaC" and len(flac) < len(wav)
    damaged = bytearray(flac)
    damaged[-40] ^= 0xFF
    assert flac_to_wav(bytes(damaged)) != wav


def test_video_is_opt_in_and_audio_only_episode_plays_flac(closed_loop):
    owner, source, _, document, dsn, _ = closed_loop
    client = client_for(closed_loop)
    body = {
        "schema": "podcast-create/v1",
        "name": "只有音訊",
        "delivery": "solo",
        "knowledge_structure_revision": document["revision"],
        "concept_ids": [c["concept_id"] for c in document["concepts"]],
    }
    url = f"/v1/materials/{source.material_id}/podcasts"
    assert (
        client.post(
            url,
            headers={"Origin": ORIGIN, "Idempotency-Key": "bad"},
            json={**body, "video": "yes"},
        ).status_code
        == 400
    )
    created = client.post(
        url, headers={"Origin": ORIGIN, "Idempotency-Key": "audio-only"}, json=body
    )
    assert created.status_code == 201 and created.json()["video_enabled"] is False
    identity = created.json()["podcast_id"]
    wav = ffmpeg_wav()
    finish_audio(dsn, wav)
    with database_session(dsn) as db:
        assert not db.scalars(
            select(PodcastVideo).where(PodcastVideo.podcast_id == identity)
        ).all()
    view = client.get(f"/v1/podcasts/{identity}").json()
    assert (
        view["generation"]["preview_ready"] is True
        and view["generation"]["completed_videos"] == 0
    )
    assert (
        client.get(f"/v1/podcasts/{identity}/episodes/0/video").json()["status"]
        == "unprepared"
    )
    audio = client.get(
        f"/v1/podcasts/{identity}/episodes/0/audio", headers={"Range": "bytes=0-3"}
    )
    assert audio.status_code == 206 and audio.content == b"fLaC"
    assert audio.headers["content-type"] == "audio/flac"
    # 匯出 MP3 直接解碼 FLAC，不落地暫存。
    mp3 = client.get(f"/v1/podcasts/{identity}/episodes/0/export/mp3")
    assert mp3.status_code == 200 and len(mp3.content) > 1000
    # 收聽進度依分集秒數，不受保存格式影響。
    progress = podcast_progress.save_progress(
        owner.learner_id, identity, 0, 1.5, 1, dsn=dsn
    )
    assert progress["episodes"][0]["position_seconds"] == 1.5
    assert view["generation"]["expected_videos"] == 0
    with pytest.raises(podcasts.PodcastError, match="PODCAST_CONFLICT"):
        podcasts.change_podcast(
            owner.learner_id, identity, "retry", view["version"], dsn=dsn
        )


def test_video_worker_receives_original_wav_and_delete_keeps_audio(
    closed_loop, monkeypatch
):
    owner, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop, video=True)["podcast_id"]
    wav = ffmpeg_wav()
    finish_audio(dsn, wav)
    sent = []

    def provider(state, audio):
        sent.append(audio)
        return bundle(state)

    client = client_for(closed_loop)
    audio_usage = storage(client)
    monkeypatch.setattr(videos, "provider", provider)
    assert videos.step(dsn=dsn)
    assert sent == [wav]
    path = f"/v1/podcasts/{identity}/episodes/0/video"
    ready = client.get(path).json()
    assert (
        ready["status"] == "ready"
        and ready["video"]["audio_sha256"] == sha256(wav).hexdigest()
    )
    artifact_id = ready["video"]["artifact_id"]
    media = client.get(path + "/media")
    assert media.status_code == 200
    usage = storage(client)
    assert usage["breakdown"]["podcast_video_bytes"] == len(media.content)
    assert usage["used_bytes"] == audio_usage["used_bytes"] + len(media.content)
    assert usage["breakdown"]["podcast_audio_bytes"] == audio_usage["breakdown"]["podcast_audio_bytes"]
    before = client.get(f"/v1/podcasts/{identity}").json()
    assert before["generation"]["preview_ready"] is True
    audio_before = client.get(f"/v1/podcasts/{identity}/episodes/0/audio").content
    timeline_before = client.get(f"/v1/podcasts/{identity}/episodes/0/timeline")
    assert timeline_before.status_code == 200

    removed = client.delete(path, headers={"Origin": ORIGIN})
    assert removed.status_code == 200 and removed.json()["status"] == "removed"
    assert storage(client) == audio_usage
    assert (
        client.delete(path, headers={"Origin": ORIGIN}).json()["reason_code"]
        == "VIDEO_CONFLICT"
    )
    with database_session(dsn) as db:
        assert db.get(Artifact, artifact_id) is None
        assert (
            db.scalar(
                select(PodcastVideo.artifact_id).where(
                    PodcastVideo.podcast_id == identity
                )
            )
            is None
        )
    # 舊版講稿的時間軸只在影片 manifest：刪影片後逐字稿時間軸仍相同。
    assert (
        client.get(f"/v1/podcasts/{identity}/episodes/0/timeline").json()
        == timeline_before.json()
    )
    assert (
        client.get(f"/v1/podcasts/{identity}/episodes/0/export/md").status_code == 200
    )
    assert (
        client.get(f"/v1/podcasts/{identity}/episodes/0/export/mp4").status_code == 404
    )
    assert videos.prepare(owner.learner_id, identity, 0, dsn=dsn)["status"] == "removed"
    root = artifacts._root()
    assert not (root / "objects" / artifact_id.replace("-", "")).exists()
    assert not list((root / ".trash").iterdir())
    after = client.get(f"/v1/podcasts/{identity}").json()
    assert after["episodes"] == before["episodes"]
    assert (
        after["generation"]["preview_ready"] is True
        and after["generation"]["retryable_videos"] is False
    )
    assert (
        client.get(f"/v1/podcasts/{identity}/episodes/0/audio").content == audio_before
    )
    assert client.get(path + "/media").status_code == 404
    # 刪掉影片不會被「接續生成」自動重建。
    with pytest.raises(podcasts.PodcastError, match="PODCAST_CONFLICT"):
        podcasts.change_podcast(
            owner.learner_id, identity, "retry", after["version"], dsn=dsn
        )


def test_stream_range_rejects_audio_changed_after_successful_read(closed_loop):
    _, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop)["podcast_id"]
    complete(dsn)
    client = client_for(closed_loop)
    url = f"/v1/podcasts/{identity}/episodes/0/audio"
    assert client.get(url, headers={"Range": "bytes=0-9"}).status_code == 206
    # 先成功播放，再改寫檔案，確認下一次請求會拒絕。
    view = podcasts.read_podcast(closed_loop[0].learner_id, identity, dsn=dsn)
    path = (
        artifacts._root()
        / "objects"
        / view["episodes"][0]["audio"]["artifact_id"].replace("-", "")
    )
    os.chmod(path, 0o600)
    data = bytearray(path.read_bytes())
    data[-1] ^= 0xFF
    path.write_bytes(bytes(data))
    assert client.get(url, headers={"Range": "bytes=0-9"}).status_code == 404


def storage(client):
    return client.get("/v1/account/storage").json()


def upload_part(client, draft, key, offset, chunk, total):
    return client.post(
        f"/v1/materials/{draft}/source-parts",
        content=chunk,
        headers={
            "Origin": ORIGIN,
            "Idempotency-Key": key,
            "Content-Type": "audio/wav",
            "X-Material-Name": "lecture.wav",
            "X-Upload-Offset": str(offset),
            "X-Upload-Total": str(total),
        },
    )


def draft_for(client, key="quota"):
    return client.post(
        "/v1/materials",
        json={"schema": "material-draft-create/v1", "display_name": key},
        headers={"Origin": ORIGIN, "Idempotency-Key": key + "-draft"},
    ).json()["material_id"]


def test_usage_counts_completed_files_and_checks_declared_upload_size(
    closed_loop, monkeypatch
):
    owner, _, _, _, dsn, _ = closed_loop
    client = client_for(closed_loop)
    root = artifacts._root()
    analysis = root / "analysis" / owner.learner_id.hex / "material"
    analysis.mkdir(parents=True)
    (analysis / "checkpoint.json").write_bytes(b"x" * 1000)
    with database_session(dsn) as db:
        stored = sum(
            a.size_bytes
            for a in db.scalars(
                select(Artifact).where(Artifact.learner_id == owner.learner_id)
            )
        )
    usage = storage(client)
    assert usage["schema"] == "account-storage/v3"
    assert (
        usage["used_bytes"],
        usage["limit_bytes"],
        usage["remaining_bytes"],
    ) == (stored + 1000, 5 * 1024**3, 5 * 1024**3 - stored - 1000)
    assert usage["breakdown"] == {
        "material_files_bytes": stored,
        "podcast_audio_bytes": 0,
        "podcast_video_bytes": 0,
        "analysis_bytes": 1000,
    }
    monkeypatch.setattr(
        storage_usage, "ACCOUNT_STORAGE_LIMIT_BYTES", usage["used_bytes"] + 1000
    )
    draft = draft_for(client)
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setparams((1, 2, 8000, 0, "NONE", ""))
        audio.writeframes(bytes(756))
    data = output.getvalue()
    for key in ("first", "second"):
        assert upload_part(client, draft, key, 0, data[:1], 800).status_code == 202
    base = usage["used_bytes"]
    assert storage(client)["used_bytes"] == base
    rejected = upload_part(client, draft, "large", 0, b"x", 1001)
    assert rejected.status_code == 409
    assert rejected.json()["reason_code"] == "STORAGE_QUOTA_EXCEEDED"
    assert rejected.json()["storage"]["used_bytes"] == base
    assert upload_part(client, draft, "first", 1, b"x" * 800, 800).status_code == 400
    finished = upload_part(client, draft, "first", 1, data[1:], 800)
    assert finished.status_code == 202 and finished.json()["source_id"]
    assert storage(client)["used_bytes"] == base + len(data)
    single = {
        "Origin": ORIGIN,
        "Content-Type": "text/plain",
        "X-Material-Name": "note.txt",
    }
    path = f"/v1/materials/{draft}/sources"
    over = client.post(
        path, content=b"a" * 201, headers={**single, "Idempotency-Key": "over"}
    )
    assert over.status_code == 409 and over.json()["reason_code"] == "STORAGE_QUOTA_EXCEEDED"
    assert over.json()["storage"]["used_bytes"] == base + len(data)
    exact = client.post(
        path, content=b"a" * 200, headers={**single, "Idempotency-Key": "exact"}
    )
    assert exact.status_code == 202
    assert storage(client)["used_bytes"] == base + 1000


def test_full_account_blocks_new_files_but_replays_reading_and_deletion_continue(
    closed_loop, monkeypatch
):
    owner, source, _, document, dsn, _ = closed_loop
    client = client_for(closed_loop)
    draft = draft_for(client, "replay")
    single = {
        "Origin": ORIGIN,
        "Content-Type": "text/plain",
        "X-Material-Name": "note.txt",
        "Idempotency-Key": "note",
    }
    first = client.post(
        f"/v1/materials/{draft}/sources", content="一二三四".encode(), headers=single
    )
    assert first.status_code == 202, first.text
    body = {
        "schema": "podcast-create/v1",
        "name": "節目",
        "delivery": "solo",
        "video": True,
        "knowledge_structure_revision": document["revision"],
        "concept_ids": [c["concept_id"] for c in document["concepts"]],
    }
    url = f"/v1/materials/{source.material_id}/podcasts"
    base = storage(client)["used_bytes"]
    estimate = storage_usage.DEFAULT_EPISODE_AUDIO_BYTES + storage_usage.DEFAULT_EPISODE_VIDEO_BYTES
    monkeypatch.setattr(storage_usage, "ACCOUNT_STORAGE_LIMIT_BYTES", base + estimate - 1)
    rejected = client.post(
        url, headers={"Origin": ORIGIN, "Idempotency-Key": "first-podcast"}, json=body
    )
    assert rejected.status_code == 409
    assert rejected.json()["reason_code"] == "STORAGE_QUOTA_EXCEEDED"
    monkeypatch.setattr(storage_usage, "ACCOUNT_STORAGE_LIMIT_BYTES", base + estimate)
    created = client.post(
        url, headers={"Origin": ORIGIN, "Idempotency-Key": "first-podcast"}, json=body
    )
    assert created.status_code == 201
    identity = created.json()["podcast_id"]
    assert storage(client)["used_bytes"] == base
    monkeypatch.setattr(storage_usage, "ACCOUNT_STORAGE_LIMIT_BYTES", base)
    # 冪等重送：先回傳原結果，不因帳號隨後額滿而失敗。
    assert (
        client.post(
            f"/v1/materials/{draft}/sources",
            content="一二三四".encode(),
            headers=single,
        ).json()
        == first.json()
    )
    assert (
        client.post(
            url,
            headers={"Origin": ORIGIN, "Idempotency-Key": "first-podcast"},
            json=body,
        ).json()["podcast_id"]
        == identity
    )
    blocked = client.post(
        url, headers={"Origin": ORIGIN, "Idempotency-Key": "second-podcast"}, json=body
    )
    assert (
        blocked.status_code == 409
        and blocked.json()["reason_code"] == "STORAGE_QUOTA_EXCEEDED"
    )
    other = client.post(
        f"/v1/materials/{draft}/sources",
        content="五六".encode(),
        headers={**single, "Idempotency-Key": "other"},
    )
    assert other.status_code == 409 and other.json()["reason_code"] == "STORAGE_QUOTA_EXCEEDED"
    _youtube(monkeypatch)
    youtube = client.post(
        f"/v1/materials/{draft}/youtube-sources",
        headers={"Origin": ORIGIN, "Idempotency-Key": "youtube"},
        json={"schema": "youtube-source-create/v1", "url": "https://youtu.be/iG9CE55wbtY"},
    )
    assert youtube.status_code == 409 and youtube.json()["reason_code"] == "STORAGE_QUOTA_EXCEEDED"
    complete(dsn)
    usage = storage(client)
    with database_session(dsn) as db:
        audio = db.scalar(
            select(Artifact.size_bytes).where(Artifact.kind == "podcast_audio")
        )
    assert usage["used_bytes"] == base + audio
    assert usage["breakdown"]["podcast_audio_bytes"] == audio
    assert usage["remaining_bytes"] == 0
    video = client.get(f"/v1/podcasts/{identity}/episodes/0/video").json()
    cancelled = client.post(
        f"/v1/podcasts/{identity}/episodes/0/video/actions",
        headers={"Origin": ORIGIN},
        json={"action": "cancel", "expected_version": video["version"]},
    )
    assert cancelled.status_code == 200 and storage(client) == usage
    files = storage(client)["used_bytes"]
    estimate = storage_usage.DEFAULT_EPISODE_VIDEO_BYTES
    monkeypatch.setattr(
        storage_usage, "ACCOUNT_STORAGE_LIMIT_BYTES", files + estimate - 1
    )
    retry = client.post(
        f"/v1/podcasts/{identity}/episodes/0/video/actions",
        headers={"Origin": ORIGIN},
        json={"action": "retry", "expected_version": cancelled.json()["version"]},
    )
    assert retry.status_code == 409 and retry.json()["reason_code"] == "STORAGE_QUOTA_EXCEEDED"
    view = client.get(f"/v1/podcasts/{identity}").json()
    retry_all = client.post(
        f"/v1/podcasts/{identity}/actions",
        headers={"Origin": ORIGIN},
        json={
            "schema": "podcast-action/v1",
            "action": "retry",
            "expected_version": view["version"],
        },
    )
    assert retry_all.status_code == 409 and retry_all.json()["reason_code"] == "STORAGE_QUOTA_EXCEEDED"
    with database_session(dsn) as db:
        db.query(PodcastVideo).filter(PodcastVideo.podcast_id == identity).delete()
    prepared = client.post(
        f"/v1/podcasts/{identity}/episodes/0/video", headers={"Origin": ORIGIN}
    )
    assert prepared.status_code == 409 and prepared.json()["reason_code"] == "STORAGE_QUOTA_EXCEEDED"
    assert audio > 0
    assert client.get(f"/v1/podcasts/{identity}/episodes/0/audio").status_code == 200
    assert client.get("/v1/podcasts").status_code == 200
    assert (
        client.delete(
            f"/v1/podcasts/{identity}", headers={"Origin": ORIGIN}
        ).status_code
        == 200
    )
    assert storage(client)["used_bytes"] < files


def legacy_wav_podcast(fixture, monkeypatch, *, key):
    """以舊版保存方式（audio/wav）建立已完成影片與分鏡對齊的節目。"""
    owner, _, _, _, dsn, _ = fixture
    encode, media = podcasts.wav_to_flac, podcasts.FLAC_MEDIA_TYPE
    monkeypatch.setattr(podcasts, "wav_to_flac", lambda audio: audio)
    monkeypatch.setattr(podcasts, "FLAC_MEDIA_TYPE", "audio/wav")
    identity = create(fixture, video=True, key=key)["podcast_id"]
    wav = ffmpeg_wav()
    while state := podcasts.claim_step(dsn=dsn):
        if not state["episode"]["script"]:
            claims = state["episode"]["claims"]
            turns = [
                {
                    "speaker": "host",
                    "text": c["text"],
                    "parts": [
                        {
                            "text": c["text"],
                            "source_refs": [
                                {
                                    "source_index": i,
                                    "evidence_ids": [
                                        e["evidence_id"] for e in c["evidence"]
                                    ],
                                }
                            ],
                        }
                    ],
                }
                for i, c in enumerate(claims)
            ]
            podcasts.finish_step(
                state,
                script={
                    "schema": SCHEMA,
                    "provider": "synthetic",
                    "segments": [
                        {"beat_id": "beat-0", "title": "整合教學重點", "turns": turns}
                    ],
                    "review": {
                        k: {"passed": True, "reason": "synthetic"}
                        for k in ("correctness", "teaching_quality")
                    },
                },
                dsn=dsn,
            )
        else:
            podcasts.finish_step(state, audio=wav, audio_provider="synthetic", dsn=dsn)
    monkeypatch.setattr(podcasts, "wav_to_flac", encode)
    monkeypatch.setattr(podcasts, "FLAC_MEDIA_TYPE", media)
    monkeypatch.setattr(videos, "provider", lambda state, audio: bundle(state))
    assert videos.step(dsn=dsn)
    state = scenes.claim(dsn=dsn)
    quote = normalized(
        " ".join(t["text"] for t in state["episode"]["script"]["segments"][0]["turns"])
    )[:12]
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
            "duration": 2,
            "method": "synthetic",
            "producer": "fixture",
        },
        dsn=dsn,
    )
    podcast_progress.save_progress(owner.learner_id, identity, 0, 1.25, 1, dsn=dsn)
    return identity, wav


def snapshot(fixture, identity):
    owner, _, _, _, dsn, _ = fixture
    client = client_for(fixture)
    return {
        "podcast": client.get(f"/v1/podcasts/{identity}").json(),
        "video": client.get(f"/v1/podcasts/{identity}/episodes/0/video").json(),
        "timeline": client.get(f"/v1/podcasts/{identity}/episodes/0/timeline").json(),
        "scenes": scenes.read(owner.learner_id, identity, dsn=dsn),
        "progress": podcast_progress.read_progress(owner.learner_id, identity, dsn=dsn),
    }


def test_wav_to_flac_maintenance_keeps_video_alignment_and_progress(
    closed_loop, monkeypatch, tmp_path
):
    owner, _, _, _, dsn, _ = closed_loop
    identity, wav = legacy_wav_podcast(closed_loop, monkeypatch, key="legacy")
    broken, _ = legacy_wav_podcast(closed_loop, monkeypatch, key="legacy-broken")
    episode = podcasts.read_podcast(owner.learner_id, identity, dsn=dsn)["episodes"][0]
    audio_id = episode["audio"]["artifact_id"]
    broken_id = podcasts.read_podcast(owner.learner_id, broken, dsn=dsn)["episodes"][0][
        "audio"
    ]["artifact_id"]
    root = artifacts._root()
    obj = lambda identity: root / "objects" / identity.replace("-", "")
    before = snapshot(closed_loop, identity)
    assert (
        before["video"]["status"] == "ready"
        and before["timeline"]["audio_sha256"] == sha256(wav).hexdigest()
    )
    with database_session(dsn) as db:
        rows = {
            str(a.artifact_id): (a.media_type, bytes(a.sha256), a.size_bytes)
            for a in db.scalars(select(Artifact))
        }
    assert rows[audio_id][0] == "audio/wav"
    # 第二檔的實體檔案損毀：轉檔必須保留原狀並回報。
    os.chmod(obj(broken_id), 0o600)
    damaged = bytearray(obj(broken_id).read_bytes())
    damaged[100] ^= 0xFF
    obj(broken_id).write_bytes(bytes(damaged))

    lines = []
    dry = podcast_audio_flac.convert(dry_run=True, dsn=dsn, report=lines.append)
    assert dry["candidates"] == 2 and dry["converted"] == 1 and dry["failed"] == 1
    assert (
        0 < dry["flac_bytes"] < dry["wav_bytes"]
        and dry["saved_bytes"] == dry["wav_bytes"] - dry["flac_bytes"]
    )
    assert obj(audio_id).read_bytes() == wav
    with database_session(dsn) as db:
        assert {
            str(a.artifact_id): (a.media_type, bytes(a.sha256), a.size_bytes)
            for a in db.scalars(select(Artifact))
        } == rows

    backup = tmp_path / "backup"
    summary = podcast_audio_flac.convert(
        backup_dir=backup, dsn=dsn, report=lines.append
    )
    assert summary["converted"] == 1 and summary["failed"] == 1
    assert [line for line in lines[-3:] if '"failed"' in line and broken_id in line]
    assert (backup / f"{audio_id.replace('-', '')}.wav").read_bytes() == wav
    flac = obj(audio_id).read_bytes()
    assert flac[:4] == b"fLaC" and flac_to_wav(flac) == wav
    with database_session(dsn) as db:
        row = db.get(Artifact, podcasts.UUID(audio_id))
        assert (row.media_type, bytes(row.sha256), row.size_bytes) == (
            "audio/flac",
            sha256(flac).digest(),
            len(flac),
        )
        assert db.get(Artifact, podcasts.UUID(broken_id)).media_type == "audio/wav"
    assert obj(broken_id).read_bytes() == bytes(damaged)
    assert not [
        p for p in (root / ".staging").iterdir() if not p.name.endswith(".pending")
    ]
    # artifact ID 與分集保存的 WAV 雜湊不變：影片、對齊、時間軸與進度照樣有效。
    assert snapshot(closed_loop, identity) == before
    assert episode_wav(owner.learner_id, episode, dsn=dsn) == wav
    played = client_for(closed_loop).get(f"/v1/podcasts/{identity}/episodes/0/audio")
    assert played.headers["content-type"] == "audio/flac" and played.content == flac
    # 已轉換的不再處理；修好的檔案下一輪才轉。
    assert (
        podcast_audio_flac.convert(backup_dir=backup, dsn=dsn, report=lines.append)[
            "converted"
        ]
        == 0
    )


def test_failed_database_update_restores_wav_and_interrupted_run_recovers(
    closed_loop, monkeypatch, tmp_path
):
    owner, _, _, _, dsn, _ = closed_loop
    identity, wav = legacy_wav_podcast(closed_loop, monkeypatch, key="legacy-restore")
    audio_id = podcasts.read_podcast(owner.learner_id, identity, dsn=dsn)["episodes"][
        0
    ]["audio"]["artifact_id"]
    path = artifacts._root() / "objects" / audio_id.replace("-", "")
    before = snapshot(closed_loop, identity)
    # DB 約束拒絕更新（替換已發生）：必須還原原 WAV。
    monkeypatch.setattr(podcast_audio_flac, "FLAC_MEDIA_TYPE", "audio/ogg")
    summary = podcast_audio_flac.convert(
        backup_dir=tmp_path / "backup", dsn=dsn, report=lambda _: None
    )
    assert summary["failed"] == 1 and path.read_bytes() == wav
    monkeypatch.setattr(podcast_audio_flac, "FLAC_MEDIA_TYPE", "audio/flac")
    assert snapshot(closed_loop, identity) == before
    # 模擬程序在替換後、提交前被終止：下次執行先還原，再正常轉換。
    staging = artifacts._root() / ".staging"
    os.link(path, staging / f"{audio_id.replace('-', '')}.wav-before-flac")
    path.unlink()
    path.write_bytes(wav_to_flac(wav))
    summary = podcast_audio_flac.convert(
        backup_dir=tmp_path / "backup", dsn=dsn, report=lambda _: None
    )
    assert summary["recovered"] == 1 and summary["converted"] == 1
    assert flac_to_wav(path.read_bytes()) == wav
    assert snapshot(closed_loop, identity) == before


def test_flac_constraint_is_limited_to_podcast_audio(closed_loop):
    owner, source, _, _, dsn, _ = closed_loop
    with psycopg.connect(dsn) as connection:
        connection.execute(
            "INSERT INTO artifacts (artifact_id,learner_id,material_id,kind,media_type,sha256,size_bytes,created_at) "
            "VALUES (gen_random_uuid(),%s,%s,'podcast_audio','audio/flac',%s,10,now())",
            (owner.learner_id, source.material_id, b"0" * 32),
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        with psycopg.connect(dsn) as connection:
            connection.execute(
                "INSERT INTO artifacts (artifact_id,learner_id,material_id,kind,media_type,sha256,size_bytes,created_at) "
                "VALUES (gen_random_uuid(),%s,%s,'original','audio/flac',%s,10,now())",
                (owner.learner_id, source.material_id, b"0" * 32),
            )


def test_conversion_run_lock_cleans_temporaries_and_checks_peak_space(
    closed_loop, monkeypatch, tmp_path
):
    from types import SimpleNamespace
    from sqlalchemy import text

    owner, _, _, _, dsn, _ = closed_loop
    identity, wav = legacy_wav_podcast(closed_loop, monkeypatch, key="legacy-lock")
    audio_id = podcasts.read_podcast(owner.learner_id, identity, dsn=dsn)["episodes"][
        0
    ]["audio"]["artifact_id"]
    root = artifacts._root()
    path = root / "objects" / audio_id.replace("-", "")
    backup = tmp_path / "backup"
    quiet = lambda _: None
    # 另一個轉檔程序持有執行鎖時不得開始，也不得收尾別人的暫存。
    staging = root / ".staging"
    leftovers = [
        staging / f"{audio_id.replace('-', '')}.old.flac-new",
        staging / f"{audio_id.replace('-', '')}.old.flac-new.old.tmp",
    ]
    for leftover in leftovers:
        leftover.write_bytes(b"partial")
    backup.mkdir()
    (backup / "stale.wav.old.tmp").write_bytes(b"partial")
    with database_session(dsn) as other:
        other.execute(
            text("SELECT pg_advisory_xact_lock(:key)"),
            {"key": podcast_audio_flac._RUN_LOCK},
        )
        with pytest.raises(
            podcast_audio_flac.ConversionError, match="ANOTHER_CONVERSION_RUNNING"
        ):
            podcast_audio_flac.convert(backup_dir=backup, dsn=dsn, report=quiet)
        assert all(leftover.exists() for leftover in leftovers)
    # 峰值空間：同一個檔案系統時備份＋FLAC 暫存合併計算；分開時兩邊各自核對。
    candidates = [(None, None, 500), (None, None, 300)]
    peak = 800 + 500 + podcast_audio_flac._FLAC_OVERHEAD
    monkeypatch.setattr(
        podcast_audio_flac.shutil,
        "disk_usage",
        lambda _: SimpleNamespace(free=peak - 1),
    )
    with pytest.raises(
        podcast_audio_flac.ConversionError, match="DISK_SPACE_INSUFFICIENT"
    ):
        podcast_audio_flac._require_space(root, backup, candidates)
    monkeypatch.setattr(
        podcast_audio_flac.shutil, "disk_usage", lambda _: SimpleNamespace(free=peak)
    )
    podcast_audio_flac._require_space(root, backup, candidates)
    real_stat = os.stat
    monkeypatch.setattr(
        podcast_audio_flac.os,
        "stat",
        lambda p, *a, **k: SimpleNamespace(st_dev=1 if str(p) == str(backup) else 2)
        if str(p) in (str(backup), str(root))
        else real_stat(p, *a, **k),
    )
    free = {str(backup): 800, str(root): 500 + podcast_audio_flac._FLAC_OVERHEAD - 1}
    monkeypatch.setattr(
        podcast_audio_flac.shutil,
        "disk_usage",
        lambda p: SimpleNamespace(free=free[str(p)]),
    )
    with pytest.raises(
        podcast_audio_flac.ConversionError, match="ARTIFACT_SPACE_INSUFFICIENT"
    ):
        podcast_audio_flac._require_space(root, backup, candidates)
    free[str(root)] += 1
    free[str(backup)] -= 1
    with pytest.raises(
        podcast_audio_flac.ConversionError, match="BACKUP_SPACE_INSUFFICIENT"
    ):
        podcast_audio_flac._require_space(root, backup, candidates)
    monkeypatch.undo()
    monkeypatch.setenv("STUDYDY_ARTIFACT_ROOT", str(root))
    # fsync 失敗：該檔保留原狀、不留下 .tmp；下次執行先清掉中斷的暫存再正常轉換。
    real_fsync = os.fsync

    def failing(descriptor):
        # 只讓暫存檔（*.tmp）的 fsync 失敗，目錄同步照常。
        if os.readlink(f"/proc/self/fd/{descriptor}").endswith(".tmp"):
            raise OSError("synthetic fsync failure")
        return real_fsync(descriptor)

    monkeypatch.setattr(podcast_audio_flac.os, "fsync", failing)
    summary = podcast_audio_flac.convert(backup_dir=backup, dsn=dsn, report=quiet)
    assert summary["failed"] == 1 and path.read_bytes() == wav
    assert not list(backup.glob("*.tmp")) and not list(staging.glob("*.tmp"))
    monkeypatch.setattr(podcast_audio_flac.os, "fsync", real_fsync)
    summary = podcast_audio_flac.convert(backup_dir=backup, dsn=dsn, report=quiet)
    assert summary["converted"] == 1 and flac_to_wav(path.read_bytes()) == wav
    assert not any(leftover.exists() for leftover in leftovers)
    assert not list(backup.glob("*.tmp")) and not [
        p for p in staging.iterdir() if not p.name.endswith(".pending")
    ]


def test_slow_upload_allows_another_material_to_finish(closed_loop, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    client = client_for(closed_loop)
    first, second = draft_for(client, "slow"), draft_for(client, "fast")
    started, resume = Event(), Event()
    real = api.upload_source

    def slow(*args, **kwargs):
        if str(args[1]) == first:
            started.set()
            assert resume.wait(30)
        return real(*args, **kwargs)

    monkeypatch.setattr(api, "upload_source", slow)

    def send(draft):
        return client.post(
            f"/v1/materials/{draft}/sources",
            content=b"note",
            headers={
                "Origin": ORIGIN, "Content-Type": "text/plain",
                "X-Material-Name": "note.txt", "Idempotency-Key": draft,
            },
        )

    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(send, first)
        try:
            assert started.wait(10)
            assert send(second).status_code == 202
        finally:
            resume.set()
        assert pending.result(timeout=30).status_code == 202


def test_concurrent_same_key_replays_one_source_or_conflicts(closed_loop, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    client = client_for(closed_loop)
    draft = draft_for(client, "twice")
    base = storage(client)["used_bytes"]
    path = f"/v1/materials/{draft}/sources"
    real = api.upload_source
    barrier = Barrier(2)

    def simultaneous(*args, **kwargs):
        barrier.wait(timeout=10)
        return real(*args, **kwargs)

    def send(key, content):
        return client.post(
            path, content=content,
            headers={
                "Origin": ORIGIN, "Content-Type": "text/plain",
                "X-Material-Name": "note.txt", "Idempotency-Key": key,
            },
        )

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as pool:
        patch.setattr(api, "upload_source", simultaneous)
        first, second = pool.map(lambda data: send("same", data), [b"one", b"one"])
        assert first.status_code == second.status_code == 202
        assert first.json() == second.json() and len(first.json()["sources"]) == 1
        assert storage(client)["used_bytes"] == base + 3
        results = list(pool.map(lambda data: send("different", data), [b"two", b"six"]))
        success, conflict = sorted(results, key=lambda response: response.status_code)
        assert success.status_code == 202 and conflict.status_code == 409
        assert conflict.json()["reason_code"] == "IDEMPOTENCY_CONFLICT"
    assert storage(client)["used_bytes"] == base + 6
    assert send("same", b"one").json() == success.json()
    assert send("same", b"two").json()["reason_code"] == "IDEMPOTENCY_CONFLICT"


def test_retry_checks_unfinished_audio_and_both_new_and_failed_videos(
    closed_loop, monkeypatch
):
    owner, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop, video=True)["podcast_id"]
    with database_session(dsn) as db:
        row = db.get(Podcast, identity)
        row.episodes = [deepcopy(row.episodes[0]) for _ in range(2)]
    # 第一集完成後影片失敗，接續生成應重排同一筆工作。
    complete(dsn)
    state = videos.claim(dsn=dsn)
    assert videos.finish(state, error="VIDEO_RENDER_FAILED", dsn=dsn)
    claim = podcasts.claim_step(dsn=dsn)
    podcasts.finish_step(claim, script=script(claim), dsn=dsn)
    claim = podcasts.claim_step(dsn=dsn)
    podcasts.finish_step(claim, error="PODCAST_PROVIDER_FAILED", dsn=dsn)
    view = podcasts.read_podcast(owner.learner_id, identity, dsn=dsn)
    usage = storage_usage.account_usage(owner.learner_id, dsn=dsn)
    files = usage["used_bytes"]
    # 第一集重排影片，第二集續做音訊及影片。唯一的音訊樣本就是第一集。
    required = usage["breakdown"]["podcast_audio_bytes"] + 2 * storage_usage.DEFAULT_EPISODE_VIDEO_BYTES
    monkeypatch.setattr(storage_usage, "ACCOUNT_STORAGE_LIMIT_BYTES", files + required - 1)
    with pytest.raises(storage_usage.StorageQuotaError):
        podcasts.change_podcast(
            owner.learner_id, identity, "retry", view["version"], dsn=dsn
        )
    assert storage_usage.account_usage(owner.learner_id, dsn=dsn)["used_bytes"] == files
    assert podcasts.read_podcast(owner.learner_id, identity, dsn=dsn)["status"] == "failed"
    assert videos.read(owner.learner_id, identity, 0, dsn=dsn)["status"] == "failed"
    monkeypatch.setattr(storage_usage, "ACCOUNT_STORAGE_LIMIT_BYTES", files + required)
    resumed = podcasts.change_podcast(
        owner.learner_id, identity, "retry", view["version"], dsn=dsn
    )
    assert resumed["status"] == "pending"
    state = videos.read(owner.learner_id, identity, 0, dsn=dsn)
    assert state["status"] == "pending"
    videos.action(owner.learner_id, identity, 0, "cancel", state["version"], dsn=dsn)
    with database_session(dsn) as db:
        row = db.get(Podcast, identity)
        row.status, row.error_code = "cancelled", None
    files = storage_usage.account_usage(owner.learner_id, dsn=dsn)["used_bytes"]
    monkeypatch.setattr(storage_usage, "ACCOUNT_STORAGE_LIMIT_BYTES", files)
    view = podcasts.read_podcast(owner.learner_id, identity, dsn=dsn)
    with pytest.raises(storage_usage.StorageQuotaError):
        podcasts.change_podcast(
            owner.learner_id, identity, "retry", view["version"], dsn=dsn
        )
    assert storage_usage.account_usage(owner.learner_id, dsn=dsn)["used_bytes"] == files
    assert podcasts.read_podcast(owner.learner_id, identity, dsn=dsn)["status"] == "cancelled"
    assert videos.read(owner.learner_id, identity, 0, dsn=dsn)["status"] == "cancelled"


def test_conversion_stops_before_a_flac_that_no_longer_fits(
    closed_loop, monkeypatch, tmp_path
):
    from types import SimpleNamespace

    owner, _, _, _, dsn, _ = closed_loop
    first, wav = legacy_wav_podcast(closed_loop, monkeypatch, key="grow-1")
    second, _ = legacy_wav_podcast(closed_loop, monkeypatch, key="grow-2")
    ids = [
        podcasts.read_podcast(owner.learner_id, p, dsn=dsn)["episodes"][0]["audio"][
            "artifact_id"
        ].replace("-", "")
        for p in (first, second)
    ]
    root = artifacts._root()
    staging = root / ".staging"
    checks = []
    real = podcast_audio_flac.shutil.disk_usage

    def usage(path):
        # 第二檔落地前，artifact 盤只剩不到一份 FLAC 的空間（多檔累積膨脹）。
        if str(path) == str(staging):
            checks.append(path)
            if len(checks) >= 2:
                return SimpleNamespace(free=10)
        return real(path)

    monkeypatch.setattr(podcast_audio_flac.shutil, "disk_usage", usage)
    summary = podcast_audio_flac.convert(
        backup_dir=tmp_path / "backup", dsn=dsn, report=lambda _: None
    )
    assert summary["converted"] == 1 and summary["failed"] == 1
    assert summary["stopped"] == "ARTIFACT_SPACE_INSUFFICIENT"
    assert (root / "objects" / ids[0]).read_bytes()[:4] == b"fLaC"
    assert (root / "objects" / ids[1]).read_bytes() == wav
    with database_session(dsn) as db:
        assert db.get(Artifact, podcasts.UUID(ids[1])).media_type == "audio/wav"
    assert not [p for p in staging.iterdir() if not p.name.endswith(".pending")]


def test_unfinished_chunk_does_not_exempt_single_upload_from_quota(closed_loop, monkeypatch):
    client = client_for(closed_loop)
    draft = draft_for(client, "intent")
    base = storage(client)["used_bytes"]
    monkeypatch.setattr(storage_usage, "ACCOUNT_STORAGE_LIMIT_BYTES", base + 2)
    # Codex 反例：同 key 先開 2 bytes 的分段上傳，再用普通上傳送另一份 1000 bytes，不能被當成重送。
    assert upload_part(client, draft, "K", 0, b"x", 2).status_code == 202
    other = client.post(
        f"/v1/materials/{draft}/sources",
        content=b"a" * 1000,
        headers={
            "Origin": ORIGIN,
            "Content-Type": "text/plain",
            "X-Material-Name": "note.txt",
            "Idempotency-Key": "K",
        },
    )
    assert (
        other.status_code == 409
        and other.json()["reason_code"] == "STORAGE_QUOTA_EXCEEDED"
    )
    assert storage(client)["used_bytes"] == base


def test_rejected_chunked_restart_keeps_the_previous_upload(closed_loop, monkeypatch):
    client = client_for(closed_loop)
    draft = draft_for(client, "restart")
    base = storage(client)["used_bytes"]
    monkeypatch.setattr(storage_usage, "ACCOUNT_STORAGE_LIMIT_BYTES", base + 1000)
    assert upload_part(client, draft, "K", 0, b"x", 800).status_code == 202
    rejected = upload_part(client, draft, "K", 0, b"y", 1100)
    assert (
        rejected.status_code == 409
        and rejected.json()["reason_code"] == "STORAGE_QUOTA_EXCEEDED"
    )
    assert storage(client)["used_bytes"] == base
    assert (
        upload_part(client, draft, "K", 1, b"x" * 10, 800).json()["received_bytes"]
        == 11
    )
    # 核准後的重新開始才移除舊暫存並換成新的宣告。
    restarted = upload_part(client, draft, "K", 0, b"z", 900)
    assert restarted.status_code == 202 and restarted.json()["received_bytes"] == 1
    assert storage(client)["used_bytes"] == base


def test_uploads_to_missing_material_are_not_found(closed_loop):
    from uuid import uuid4

    client = client_for(closed_loop)
    base = storage(client)["used_bytes"]
    missing = uuid4()
    single = client.post(
        f"/v1/materials/{missing}/sources",
        content=b"abc",
        headers={
            "Origin": ORIGIN,
            "Content-Type": "text/plain",
            "X-Material-Name": "note.txt",
            "Idempotency-Key": "m",
        },
    )
    parts = upload_part(client, missing, "p", 0, b"x", 10)
    assert single.status_code == parts.status_code == 404
    assert (
        single.json()["reason_code"]
        == parts.json()["reason_code"]
        == "RESOURCE_NOT_FOUND"
    )
    assert storage(client)["used_bytes"] == base


def test_cancelled_video_prepare_at_full_quota_does_not_requeue(closed_loop, monkeypatch):
    owner, _, _, _, dsn, _ = closed_loop
    identity = create(closed_loop, video=True, key="requeue")["podcast_id"]
    complete(dsn)
    state = videos.read(owner.learner_id, identity, 0, dsn=dsn)
    videos.action(owner.learner_id, identity, 0, "cancel", state["version"], dsn=dsn)
    before = storage_usage.account_usage(owner.learner_id, dsn=dsn)["used_bytes"]
    monkeypatch.setattr(storage_usage, "ACCOUNT_STORAGE_LIMIT_BYTES", before)
    assert (
        videos.prepare(owner.learner_id, identity, 0, dsn=dsn)["status"] == "cancelled"
    )
    assert (
        storage_usage.account_usage(owner.learner_id, dsn=dsn)["used_bytes"] == before
    )


def test_rejected_parallel_chunk_start_preserves_accepted_upload(
    closed_loop, monkeypatch
):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event, local

    owner, _, _, _, dsn, _ = closed_loop
    client = client_for(closed_loop)
    draft = podcasts.UUID(draft_for(client, "parallel-restart"))
    base = storage(client)["used_bytes"]
    monkeypatch.setattr(storage_usage, "ACCOUNT_STORAGE_LIMIT_BYTES", base + 1000)
    opened, resume = Event(), Event()
    request = local()
    real_flock = media_sources.fcntl.flock

    def delayed_lock(descriptor, operation):
        if getattr(request, "pause", False):
            request.pause = False
            opened.set()
            assert resume.wait(10)
        return real_flock(descriptor, operation)

    monkeypatch.setattr(media_sources.fcntl, "flock", delayed_lock)

    def send(total, offset=0, chunk=b"x"):
        return media_sources.receive_chunk(
            owner.learner_id,
            draft,
            "K",
            "lecture.wav",
            "audio/wav",
            total,
            offset,
            chunk,
            dsn=dsn,
        )

    def oversized():
        request.pause = True
        return send(1100)

    with ThreadPoolExecutor(max_workers=1) as pool:
        rejected = pool.submit(oversized)
        try:
            # A 已建立空 metadata、尚未取得鎖；B 先接受並寫入 800-byte 宣告的第一段。
            assert opened.wait(10)
            assert send(800)["received_bytes"] == 1
            resume.set()
            with pytest.raises(storage_usage.StorageQuotaError):
                rejected.result(timeout=10)
        finally:
            resume.set()
    assert storage(client)["used_bytes"] == base
    assert send(800, 1, b"yz")["received_bytes"] == 3
    assert storage(client)["used_bytes"] == base


def test_queued_restart_can_resume_after_failed_final_chunk(closed_loop, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    client = client_for(closed_loop)
    draft = draft_for(client, "queued-restart")
    assert upload_part(client, draft, "K", 0, b"x", 2).status_code == 202
    locked, queued = Event(), Event()
    real_flock = media_sources.fcntl.flock

    def queue_restart(descriptor, operation):
        if locked.is_set():
            queued.set()
            return real_flock(descriptor, operation)
        real_flock(descriptor, operation)
        locked.set()
        # 最後一段持鎖，等重開請求也開啟原進度檔後才讓無效音訊送驗。
        assert queued.wait(10)

    data = ffmpeg_wav()
    with ThreadPoolExecutor(max_workers=1) as pool, monkeypatch.context() as patch:
        patch.setattr(media_sources.fcntl, "flock", queue_restart)
        final = pool.submit(upload_part, client, draft, "K", 1, b"y", 2)
        assert locked.wait(10)
        restart = upload_part(client, draft, "K", 0, data[:1], len(data))
        failed = final.result(timeout=10)
    assert failed.status_code == 422 and failed.json()["reason_code"] == "MEDIA_UNREADABLE"
    assert restart.status_code == 202 and restart.json()["received_bytes"] == 1
    finished = upload_part(client, draft, "K", 1, data[1:], len(data))
    assert finished.status_code == 202 and finished.json()["source_id"]
