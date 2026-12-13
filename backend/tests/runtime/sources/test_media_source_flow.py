"""隔離 DB：圖片組、音訊分段上傳、影片音軌與 YouTube 參照的轉換及來源回查。

語音辨識與 YouTube 讀取以替身取代，不連網、不呼叫模型；沙箱轉檔使用真實 PyAV／PyMuPDF。


對象：runtime.sources 的媒體上傳、正規化與 runtime.storage 的發布來源讀取。
"""

import io
import json
import os
import time
from urllib.parse import quote
import zipfile

import av
import psycopg
import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import runtime.api.app as api
from runtime.sources import media_sources
from runtime.sources.source_normalization import (
    create_draft,
    normalize_next,
    read_sources,
)
from runtime.storage.artifacts import open_verified_artifact
from runtime.storage.database import database_session
from runtime.storage.knowledge_reads import resolve_evidence_source
from runtime.storage.tables import Artifact
from backend.tests.media_source_test_support import (
    HEADERS,
    TRANSCRIPT,
    _wave,
    _client,
    _draft,
    _fake_stt,
    _png,
    _youtube,
    _add_youtube,
    _publish,
)
from backend.tests.product_fixtures import closed_loop  # noqa: F401


pytestmark = pytest.mark.integration


def _video(path, seconds=3):
    import numpy

    with av.open(str(path), "w") as output:
        video = output.add_stream("mpeg4", rate=5)
        video.width, video.height, video.pix_fmt = 64, 48, "yuv420p"
        audio = output.add_stream("aac", rate=48000)
        frame = av.AudioFrame(format="fltp", layout="stereo", samples=1024)
        frame.sample_rate = 48000
        for plane in frame.planes:
            plane.update(bytes(plane.buffer_size))
        for index in range(seconds * 48000 // 1024):
            frame.pts = index * 1024
            for packet in audio.encode(frame):
                output.mux(packet)
        for index in range(seconds * 5):
            image = av.VideoFrame.from_ndarray(
                numpy.full((48, 64, 3), index * 10 % 255, numpy.uint8), format="rgb24"
            )
            for packet in video.encode(image):
                output.mux(packet)
        for stream in (video, audio):
            for packet in stream.encode(None):
                output.mux(packet)


def test_chunked_audio_becomes_time_pages_and_plays_from_the_cited_segment(
    closed_loop, monkeypatch, tmp_path
):
    learner, _, _, _, dsn, _ = closed_loop
    owner = learner.learner_id
    client = _client(closed_loop, upload_max_bytes=1024 * 1024)
    material = _draft(client, "lecture-audio")
    data = _wave(200)
    part = 1024 * 1024
    path = f"/v1/materials/{material}/source-parts"

    def send(offset, chunk, key="audio-upload", total=len(data)):
        return client.post(
            path,
            content=chunk,
            headers={
                **HEADERS,
                "Idempotency-Key": key,
                "Content-Type": "audio/wav",
                "X-Material-Name": "lecture.wav",
                "X-Upload-Offset": str(offset),
                "X-Upload-Total": str(total),
            },
        )

    first = send(0, data[:part])
    assert first.status_code == 202 and first.json() == {
        "schema": "source-upload-progress/v1",
        "received_bytes": part,
        "source_id": None,
    }
    skipped = send(2 * part, data[2 * part : 3 * part])
    assert (
        skipped.status_code == 409
        and skipped.json()["reason_code"] == "UPLOAD_OFFSET_MISMATCH"
    )
    assert read_sources(owner, material, dsn=dsn)["sources"] == []
    for offset in range(part, len(data), part):
        response = send(offset, data[offset : offset + part])
        assert response.status_code == 202, response.text
    source_id = response.json()["source_id"]
    assert source_id and response.json()["received_bytes"] == len(data)
    # 回應遺失後重送最後一段：不重複建立來源。
    assert send(offset, data[offset:]).json()["source_id"] == source_id
    assert not list((media_sources.work_root() / "uploads").iterdir())
    too_large = send(0, b"x", key="too-large", total=media_sources.MAX_AUDIO_BYTES + 1)
    assert too_large.status_code == 413

    calls = _fake_stt(monkeypatch)
    assert normalize_next(dsn=dsn)
    (source,) = read_sources(owner, material, dsn=dsn)["sources"]
    assert source["status"] == "ready", source["error_code"]
    assert source["media_type"] == "audio/wav" and source["page_count"] == 2
    assert source["source_kind"] == "audio" and source["duration_seconds"] == 200
    assert source["transcript_display_name"] == "語音辨識"
    transcript_path = (
        f"/v1/materials/{material}/sources/{source['normalization_id']}/transcript"
    )
    transcript = client.get(transcript_path)
    assert transcript.status_code == 200
    assert all(
        segment["text"] in transcript.json()["text"].replace("\n", "")
        for segment in TRANSCRIPT
    )
    assert transcript.headers["cache-control"] == "private, no-store"
    foreign = TestClient(client.app)
    assert foreign.get(transcript_path).status_code == 401
    assert (
        client.get(
            f"/v1/materials/{closed_loop[1].material_id}/sources/{source['normalization_id']}/transcript"
        ).status_code
        == 404
    )

    # 送到 provider 的是沙箱轉好的 Opus，並帶工作 lease 以便取消。
    assert calls[0]["speech"] == b"OggS" and set(calls[0]["job"]) == {
        "job_id",
        "job_token",
    }
    with open_verified_artifact(
        owner, source["normalized_artifact_id"], dsn=dsn
    ) as pdf:
        with pymupdf.open(stream=pdf.file.read(), filetype="pdf") as document:
            assert (
                "後進先出" in document[0].get_text()
                and "先進先出" in document[1].get_text()
            )

    media = client.get(
        f"/v1/artifacts/{source['original_artifact_id']}/media",
        headers={"Range": "bytes=0-99"},
    )
    assert media.status_code == 206 and media.headers["content-type"] == "audio/wav"
    assert media.content == data[:100]
    foreign = TestClient(client.app)
    assert (
        foreign.get(f"/v1/artifacts/{source['original_artifact_id']}/media").status_code
        == 401
    )

    document, published = _publish(
        closed_loop,
        material,
        source["normalization_id"],
        "audio-run",
        monkeypatch,
        tmp_path,
    )
    assert document["input_binding"]["manifest"]["items"][0]["transcript"] == {
        "format": "audio",
        "transcript_source": "whisper",
        "language": "zh",
    }
    assert (
        document["concepts"][0]["claims"][0]["projection"]
        == "spoken_excerpt_meaning/v1"
    )
    second = next(item for item in document["evidence"] if item["page"] == 2)
    resolved = resolve_evidence_source(
        owner, material, published.revision, second["evidence_id"], dsn=dsn
    )
    assert resolved["format"] == "audio" and resolved["normalized_page"] == 2
    assert resolved["label"] == "02:00–03:20（第 2 段逐字稿）"
    assert resolved["playback"] == {
        "kind": "audio",
        "url": f"/v1/artifacts/{source['original_artifact_id']}/media",
        "start_seconds": 120,
        "end_seconds": 200.0,
    }
    api.EvidenceSourceView.model_validate(
        {
            "schema": "evidence-source/v1",
            **{k: v for k, v in resolved.items() if k != "schema"},
        }
    )


def test_video_upload_keeps_only_the_audio_track(closed_loop, tmp_path):
    learner, _, _, _, dsn, _ = closed_loop
    owner = learner.learner_id
    client = _client(closed_loop)
    material = _draft(client, "lecture-video")
    video = tmp_path / "lecture.mp4"
    _video(video)
    response = client.post(
        f"/v1/materials/{material}/sources",
        content=video.read_bytes(),
        headers={
            **HEADERS,
            "Idempotency-Key": "video",
            "Content-Type": "video/mp4",
            "X-Material-Name": "lecture.mp4",
        },
    )
    assert response.status_code == 202, response.text
    (source,) = response.json()["sources"]
    assert (
        source["media_type"] == "video/mp4" and source["original_name"] == "lecture.mp4"
    )
    with database_session(dsn) as session:
        artifact = session.get(Artifact, source["original_artifact_id"])
        assert (
            artifact.media_type == "audio/mp4"
            and artifact.size_bytes < video.stat().st_size
        )
    with open_verified_artifact(owner, artifact.artifact_id, dsn=dsn) as stored:
        with av.open(io.BytesIO(stored.file.read())) as container:
            assert [stream.type for stream in container.streams] == ["audio"]
    download = client.get(f"/v1/artifacts/{source['original_artifact_id']}/download")
    assert (
        download.status_code == 200 and download.headers["content-type"] == "audio/mp4"
    )
    assert download.headers["content-disposition"].endswith("lecture.m4a")
    rejected = client.post(
        f"/v1/materials/{material}/sources",
        content=b"{}",
        headers={
            **HEADERS,
            "Idempotency-Key": "reference",
            "Content-Type": "application/vnd.studydy.youtube+json",
            "X-Material-Name": "x.youtube",
        },
    )
    assert rejected.status_code == 415


def test_image_set_becomes_one_source_with_one_page_per_image(closed_loop):
    learner, _, _, _, dsn, _ = closed_loop
    owner = learner.learner_id
    client = _client(closed_loop)
    material = _draft(client, "slides")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("0001.png", _png("Stack"))
        archive.writestr("0002.png", _png("Queue"))
    response = client.post(
        f"/v1/materials/{material}/sources",
        content=buffer.getvalue(),
        headers={
            **HEADERS,
            "Idempotency-Key": "images",
            "Content-Type": "application/zip",
            "X-Material-Name": quote("Stack 等 2 張圖片.zip"),
        },
    )
    assert response.status_code == 202, response.text
    assert normalize_next(dsn=dsn)
    (source,) = read_sources(owner, material, dsn=dsn)["sources"]
    assert source["status"] == "ready" and source["page_count"] == 2
    assert source["display_name"] == "2 張圖片" and source["image_count"] == 2
    with open_verified_artifact(
        owner, source["normalized_artifact_id"], dsn=dsn
    ) as pdf:
        with pymupdf.open(stream=pdf.file.read(), filetype="pdf") as document:
            assert [len(page.get_images()) for page in document] == [1, 1]


def test_youtube_uses_uploader_subtitles_and_stores_only_reference_and_transcript(
    closed_loop, monkeypatch, tmp_path
):
    learner, _, _, _, dsn, _ = closed_loop
    owner = learner.learner_id
    client = _client(closed_loop)
    material = _draft(client, "youtube-subtitles")
    _youtube(monkeypatch)
    monkeypatch.setattr(
        media_sources, "_subtitle_segments", lambda info, language: TRANSCRIPT
    )
    monkeypatch.setattr(
        media_sources,
        "_download_audio",
        lambda *_: pytest.fail("subtitles must avoid audio download"),
    )
    response = _add_youtube(client, material, "https://youtu.be/iG9CE55wbtY")
    assert response.status_code == 202, response.text
    (source,) = response.json()["sources"]
    assert source["original_name"] == "資料結構／堆疊與佇列.youtube"
    assert normalize_next(dsn=dsn)
    (source,) = read_sources(owner, material, dsn=dsn)["sources"]
    assert source["status"] == "ready" and source["page_count"] == 2
    assert source["display_name"] == "資料結構／堆疊與佇列"
    assert (
        source["duration_seconds"] == 200
        and source["transcript_display_name"] == "YouTube 上傳者字幕"
    )
    with database_session(dsn) as session:
        kinds = sorted(
            (row.kind, row.media_type)
            for row in session.scalars(
                select(Artifact).where(Artifact.material_id == material)
            )
        )
    assert kinds == [
        ("normalized_pdf", "application/pdf"),
        ("original", "application/vnd.studydy.youtube+json"),
        ("source_mapping", "application/json"),
    ]
    with open_verified_artifact(
        owner, source["original_artifact_id"], dsn=dsn
    ) as stored:
        assert json.loads(stored.file.read())["video_id"] == "iG9CE55wbtY"
    document, published = _publish(
        closed_loop,
        material,
        source["normalization_id"],
        "youtube-run",
        monkeypatch,
        tmp_path,
    )
    first = next(item for item in document["evidence"] if item["page"] == 1)
    resolved = resolve_evidence_source(
        owner, material, published.revision, first["evidence_id"], dsn=dsn
    )
    assert (
        resolved["format"] == "youtube"
        and resolved["label"] == "00:00–02:00（第 1 段逐字稿）"
    )
    assert resolved["playback"] == {
        "kind": "youtube",
        "video_id": "iG9CE55wbtY",
        "start_seconds": 0,
        "end_seconds": 120,
    }


def test_youtube_without_uploader_subtitles_transcribes_then_deletes_the_audio(
    closed_loop, monkeypatch
):
    learner, _, _, _, dsn, _ = closed_loop
    owner = learner.learner_id
    client = _client(closed_loop)
    material = _draft(client, "youtube-audio")
    _youtube(
        monkeypatch,
        subtitles={},
        automatic_captions={"zh-TW": [{"ext": "vtt", "url": "x"}]},
    )
    downloaded = []

    def download(video_id, work, check):
        check()
        path = work / "youtube-audio.wav"
        path.write_bytes(_wave(150))
        downloaded.append(path)
        return path

    monkeypatch.setattr(media_sources, "_download_audio", download)
    calls = _fake_stt(monkeypatch)
    assert (
        _add_youtube(
            client, material, "https://www.youtube.com/shorts/iG9CE55wbtY"
        ).status_code
        == 202
    )
    assert normalize_next(dsn=dsn)
    (source,) = read_sources(owner, material, dsn=dsn)["sources"]
    assert source["status"] == "ready", source["error_code"]
    assert len(calls) == 1 and not downloaded[0].exists()
    assert not [
        path for path in media_sources.work_root().iterdir() if path.name != "uploads"
    ]
    with database_session(dsn) as session:
        mapping_id = session.scalar(
            select(Artifact.artifact_id).where(
                Artifact.material_id == material, Artifact.kind == "source_mapping"
            )
        )
    with open_verified_artifact(owner, mapping_id, dsn=dsn) as stored:
        mapping = json.loads(stored.file.read())
    assert (
        mapping["media"]["transcript_source"] == "whisper"
        and mapping["media"]["stt"] == "fake-stt"
    )


@pytest.mark.parametrize(
    "url, changes, status, reason",
    [
        (
            "https://www.youtube.com/playlist?list=PL0123456789",
            {},
            422,
            "YOUTUBE_PLAYLIST_REJECTED",
        ),
        (
            "https://www.youtube.com/watch?v=iG9CE55wbtY",
            {"live_status": "is_live"},
            422,
            "YOUTUBE_LIVE",
        ),
        (
            "https://www.youtube.com/watch?v=iG9CE55wbtY",
            {"availability": "subscriber_only"},
            422,
            "YOUTUBE_MEMBERS_ONLY",
        ),
        (
            "https://www.youtube.com/watch?v=iG9CE55wbtY",
            {"age_limit": 18},
            422,
            "YOUTUBE_AGE_RESTRICTED",
        ),
        (
            "https://www.youtube.com/watch?v=iG9CE55wbtY",
            {"duration": 7300},
            422,
            "MEDIA_TOO_LONG",
        ),
    ],
)
def test_youtube_restrictions_are_rejected_before_creating_a_source(
    closed_loop, monkeypatch, url, changes, status, reason
):
    learner, _, _, _, dsn, _ = closed_loop
    client = _client(closed_loop)
    material = _draft(client, "youtube-rejected")
    _youtube(monkeypatch, **changes)
    response = _add_youtube(client, material, url)
    assert response.status_code == status and response.json()["reason_code"] == reason
    assert read_sources(learner.learner_id, material, dsn=dsn)["sources"] == []


def test_stt_failure_is_recorded_and_retry_uses_the_saved_audio(
    closed_loop, monkeypatch
):
    learner, _, _, _, dsn, _ = closed_loop
    owner = learner.learner_id
    from runtime.sources.source_normalization import retry_normalization, upload_source

    material = create_draft(owner, "retry", "retry-draft", dsn=dsn)
    upload_source(
        owner, material, _wave(10), "short.wav", "audio/wav", "retry-upload", dsn=dsn
    )

    def unavailable(job, speech, check):
        raise media_sources.SourceError("STT_PROVIDER_UNAVAILABLE")

    monkeypatch.setattr(media_sources, "transcribe_speech", unavailable)
    assert normalize_next(dsn=dsn)
    (failed,) = read_sources(owner, material, dsn=dsn)["sources"]
    assert (
        failed["status"] == "failed"
        and failed["error_code"] == "STT_PROVIDER_UNAVAILABLE"
    )
    retry_normalization(owner, material, failed["normalization_id"], dsn=dsn)
    _fake_stt(monkeypatch, [{"start": 1, "end": 2, "text": "重試後的逐字稿內容足夠長"}])
    assert normalize_next(dsn=dsn)
    (ready,) = read_sources(owner, material, dsn=dsn)["sources"]
    assert ready["status"] == "ready" and ready["page_count"] == 1


def test_stale_cleanup_preserves_upload_being_resumed(tmp_path, monkeypatch):
    import fcntl

    monkeypatch.setenv("STUDYDY_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    folder = media_sources.work_root() / "uploads"
    folder.mkdir()
    meta, part = folder / "resume.json", folder / "resume.part"
    meta.write_bytes(b'{"total_bytes": 3}')
    part.write_bytes(b"a")
    old = time.time() - 2 * 24 * 3600
    for path in (meta, part):
        os.utime(path, (old, old))

    with meta.open("r+b") as progress, part.open("ab") as stream:
        fcntl.flock(progress, fcntl.LOCK_EX)
        media_sources.cleanup_stale_uploads()
        stream.write(b"b")
    # 續段已寫入，進度檔仍保留首段的時間。
    media_sources.cleanup_stale_uploads()
    assert part.read_bytes() == b"ab"
    assert json.loads(meta.read_bytes()) == {"total_bytes": 3}


def test_stale_cleanup_continues_past_invalid_upload_entries(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDYDY_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    folder = media_sources.work_root() / "uploads"
    folder.mkdir()
    target = tmp_path / "target"
    target.write_bytes(b"keep")
    (folder / "link.json").symlink_to(target)
    (folder / "directory.json").mkdir()
    for name in ("link.part", "orphan.part", "stale.json", "stale.part", "active.json"):
        (folder / name).write_bytes(b"{}")
    old = time.time() - 2 * 24 * 3600
    for path in folder.iterdir():
        os.utime(path, (old, old), follow_symlinks=False)
    (folder / "active.part").write_bytes(b"new")

    media_sources.cleanup_stale_uploads()

    assert target.read_bytes() == b"keep"
    assert {path.name for path in folder.iterdir()} == {"active.json", "active.part"}
    assert (folder / "active.part").read_bytes() == b"new"


def test_orphan_cleanup_allows_same_key_restart_to_resume(closed_loop, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import fcntl
    from pathlib import Path
    from threading import Event

    learner, _, _, _, dsn, _ = closed_loop
    owner = learner.learner_id
    material = create_draft(owner, "restart", "restart-draft", dsn=dsn)
    part, _ = media_sources._upload_paths(owner, material, "restart")
    part.write_bytes(b"old")
    old = time.time() - 2 * 24 * 3600
    os.utime(part, (old, old))

    def send(offset, chunk):
        return media_sources.receive_chunk(
            owner, material, "restart", "lecture.wav", "audio/wav", 3, offset, chunk, dsn=dsn
        )

    deleting, resume = Event(), Event()
    unlink, flock = Path.unlink, fcntl.flock

    def pause_before_delete(path, *args, **kwargs):
        if path == part and not deleting.is_set():
            deleting.set()
            assert resume.wait(10)
        return unlink(path, *args, **kwargs)

    def signal_blocked_restart(fd, operation):
        if operation == fcntl.LOCK_SH:
            try:
                return flock(fd, operation | fcntl.LOCK_NB)
            except BlockingIOError:
                resume.set()
        return flock(fd, operation)

    with ThreadPoolExecutor(max_workers=1) as pool, monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", pause_before_delete)
        patch.setattr(fcntl, "flock", signal_blocked_restart)
        cleanup = pool.submit(media_sources.cleanup_stale_uploads)
        try:
            # 維護已比對舊檔，等首段被鎖擋住或已獲接受才繼續刪除。
            assert deleting.wait(10)
            assert send(0, b"a")["received_bytes"] == 1
        finally:
            resume.set()
        cleanup.result(timeout=10)
    assert send(1, b"b")["received_bytes"] == 2
    assert part.read_bytes() == b"ab"


def test_stale_uploads_and_interrupted_conversion_files_are_removed(closed_loop):
    root = media_sources.work_root()
    folder = root / "uploads"
    folder.mkdir(exist_ok=True)
    stale, fresh = folder / "stale.part", folder / "fresh.part"
    stale.write_bytes(b"x")
    fresh.write_bytes(b"y")
    # 程序被終止時留下的轉換目錄（原檔副本、YouTube 音軌）與沙箱輸出。
    interrupted = root / "normalize-abc"
    interrupted.mkdir()
    (interrupted / "youtube-audio.m4a").write_bytes(b"audio")
    sandbox = root / "studydy-media-xyz"
    (sandbox / "output").mkdir(parents=True)
    running = root / "normalize-current"
    running.mkdir()
    old = time.time() - 2 * 24 * 3600
    for path in (stale, interrupted, sandbox):
        os.utime(path, (old, old))
    media_sources.cleanup_stale_uploads()
    assert not stale.exists() and fresh.exists()
    assert not interrupted.exists() and not sandbox.exists() and running.exists()
    assert folder.is_dir()


def test_artifact_constraints_allow_larger_audio_originals_only(closed_loop):
    learner, source, _, _, dsn, _ = closed_loop
    from uuid import uuid4

    def insert(kind, media, size):
        with psycopg.connect(dsn) as connection:
            connection.execute(
                """INSERT INTO artifacts (artifact_id,learner_id,material_id,kind,media_type,sha256,size_bytes,created_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,now())""",
                (
                    uuid4(),
                    learner.learner_id,
                    source.material_id,
                    kind,
                    media,
                    bytes(32),
                    size,
                ),
            )

    insert("original", "audio/mpeg", 300 * 1024 * 1024)
    for kind, media, size, constraint in [
        ("original", "audio/mpeg", 300 * 1024 * 1024 + 1, "artifacts_size_bytes_check"),
        (
            "original",
            "application/pdf",
            100 * 1024 * 1024 + 1,
            "artifacts_size_bytes_check",
        ),
        (
            "podcast_audio",
            "audio/flac",
            100 * 1024 * 1024 + 1,
            "artifacts_size_bytes_check",
        ),
        ("original", "video/mp4", 1000, "artifact_role_media"),
        ("source_pdf", "application/pdf", 1, "artifact_role_media"),
    ]:
        with pytest.raises(psycopg.errors.CheckViolation, match=constraint):
            insert(kind, media, size)


@pytest.mark.parametrize(
    "name,title,expected",
    [
        ("YouTube 影片", "影片標題" * 20, ("影片標題" * 20)[:40]),
        ("YouTube 影片", None, "YouTube 影片"),
        ("自己的教材名稱", "影片標題", "自己的教材名稱"),
    ],
    ids=["video-title", "missing-title", "custom-name"],
)
def test_youtube_metadata_names_a_new_default_material(
    closed_loop, monkeypatch, name, title, expected
):
    client = _client(closed_loop)
    draft = client.post(
        "/v1/materials",
        json={"schema": "material-draft-create/v1", "display_name": name},
        headers={**HEADERS, "Idempotency-Key": "youtube-default-name"},
    )
    assert draft.status_code == 201
    material = draft.json()["material_id"]
    _youtube(monkeypatch, title=title)
    response = _add_youtube(client, material, "https://youtu.be/iG9CE55wbtY")
    assert response.status_code == 202
    assert client.get(f"/v1/materials/{material}").json()["display_name"] == expected
    _youtube(monkeypatch, title="後來新增的影片")
    assert (
        _add_youtube(
            client, material, "https://youtu.be/AAAAAAAAAAA", key="second-video"
        ).status_code
        == 202
    )
    assert client.get(f"/v1/materials/{material}").json()["display_name"] == expected
