"""為 runtime.sources 的媒體來源測試準備合成音訊、圖片與 YouTube 回應。

主要內容：
- 以測試 API 建立草稿並上傳或加入媒體來源。
- 經過來源處理與發布，讓來源回查測到實際保存結果。
環境：需隔離 PostgreSQL；產生合成媒體不需資料庫。
"""

import io

import av
import pymupdf
from fastapi.testclient import TestClient

import runtime.api.app as api
from backend.tests.product_fixtures import publish_fixture_structure
from runtime.materials.material_processing import (
    claim_next_material_processing_run,
    _record_progress,
)
from runtime.sources import media_sources
from runtime.sources.source_revisions import create_revision
from runtime.sources.source_resolver import _input, bind_structure_input
from runtime.storage.artifacts import open_verified_artifact


HEADERS = {"Origin": "http://127.0.0.1:4173"}


TRANSCRIPT = [
    {"start": 3.0, "end": 9.0, "text": "堆疊遵守後進先出，最後放入的資料最先取出。"},
    {
        "start": 131.0,
        "end": 140.0,
        "text": "佇列遵守先進先出，最早排入的資料最先取出。",
    },
]


def _wave(seconds):
    buffer = io.BytesIO()
    with av.open(buffer, "w", format="wav") as output:
        stream = output.add_stream("pcm_s16le", rate=8000)
        stream.layout = "mono"
        frame = av.AudioFrame(format="s16", layout="mono", samples=8000)
        frame.sample_rate = 8000
        for plane in frame.planes:
            plane.update(bytes(plane.buffer_size))
        for second in range(seconds):
            frame.pts = second * 8000
            for packet in stream.encode(frame):
                output.mux(packet)
        for packet in stream.encode(None):
            output.mux(packet)
    return buffer.getvalue()


def _client(closed_loop, *, upload_max_bytes=api.MAX_FILE_BYTES):
    _, _, settings, _, dsn, token = closed_loop
    app = api.create_app(
        api.ApiSettings(
            profile="local",
            public_origin=HEADERS["Origin"],
            secure_cookie=False,
            local_config=settings,
            dsn=dsn,
            upload_max_bytes=upload_max_bytes,
        )
    )
    client = TestClient(app)
    client.cookies.set("studydy_session", token)
    return client


def _draft(client, key):
    response = client.post(
        "/v1/materials",
        json={"schema": "material-draft-create/v1", "display_name": key},
        headers={**HEADERS, "Idempotency-Key": key},
    )
    assert response.status_code == 201, response.text
    return response.json()["material_id"]


def _fake_stt(monkeypatch, segments=TRANSCRIPT):
    calls = []

    def transcribe(job, speech, check):
        check()
        calls.append({"job": dict(job), "speech": speech[:4]})
        return {
            "segments": segments,
            "language": "zh",
            "provider": "fake-stt",
            "device": "test",
        }

    monkeypatch.setattr(media_sources, "transcribe_speech", transcribe)
    return calls


def _png(text):
    page = pymupdf.open().new_page(width=300, height=200)
    page.insert_text((20, 100), text, fontsize=24)
    return page.get_pixmap().tobytes("png")


def _youtube(monkeypatch, **changes):
    info = {
        "id": "iG9CE55wbtY",
        "title": "資料結構/堆疊與佇列",
        "channel": "公開課程",
        "duration": 200,
        "live_status": "not_live",
        "availability": "public",
        "age_limit": 0,
        "language": "zh-TW",
        "subtitles": {
            "zh-TW": [{"ext": "vtt", "url": "https://example.invalid/zh-TW.vtt"}]
        },
        **changes,
    }
    monkeypatch.setattr(media_sources, "youtube_info", lambda video_id: info)
    return info


def _add_youtube(client, material, url, key="youtube"):
    return client.post(
        f"/v1/materials/{material}/youtube-sources",
        json={"schema": "youtube-source-create/v1", "url": url},
        headers={**HEADERS, "Idempotency-Key": key},
    )


def _publish(closed_loop, material_id, normalization_id, key, monkeypatch, tmp_path):
    """沿正式來源綁定與分析流程發布，語意模型以替身回傳第一個 Evidence。"""
    from pdf_evidence import material_pipeline

    learner, _, settings, _, dsn, _ = closed_loop
    owner = learner.learner_id
    run = create_revision(
        owner, material_id, [normalization_id], key, settings, dsn=dsn
    )
    claim = claim_next_material_processing_run(dsn=dsn)
    assert claim.run.run_id == run.run_id
    for stage in ("evidence", "semantics", "publishing"):
        _record_progress(run.run_id, stage, 1, 1, dsn=dsn)
    monkeypatch.setattr(
        material_pipeline, "material_request_fits", lambda *_, **__: True
    )
    with open_verified_artifact(owner, run.source_artifact_id, dsn=dsn) as pdf:
        source_path = tmp_path / f"{key}.pdf"
        source_path.write_bytes(pdf.file.read())
        source_sha = pdf.sha256

    def semantics(_client, **request):
        payload = request["request"]
        rows = [item for section in payload["sections"] for item in section["evidence"]]
        pages = {
            item["page"]: item["source_id"] for item in payload.get("source_pages", [])
        }
        handles = [
            {"e": item[0], "q": item[3]}
            if pages.get(item[1]) in payload.get("spoken_sources", {})
            else item[0]
            for item in rows
        ]
        return {
            "concepts": [
                {"l": "資料結構", "a": [], "c": [{"m": "堆疊與佇列", "s": handles}]}
            ],
            "relations": [],
        }

    document = material_pipeline.analyze_material(
        [
            {
                "media_type": "application/pdf",
                "source_path": str(source_path),
                "expected_source_sha256": source_sha,
            }
        ],
        _input(owner, run.run_id, dsn=dsn),
        settings,
        run_id=str(run.run_id),
        semantic_call=semantics,
    )
    document = bind_structure_input(owner, run.run_id, document, dsn=dsn)
    return document, publish_fixture_structure(
        owner, material_id, run.run_id, document, dsn=dsn
    )
