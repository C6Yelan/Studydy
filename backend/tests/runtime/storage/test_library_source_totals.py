"""驗證 runtime.storage.materials 讀取教材庫的媒體來源總量。

測試情境：
- 影音保持時間單位，圖片使用張數，未知資料不任意換算。
- 無媒體的教材回傳零。
環境：需隔離 PostgreSQL。
"""

import io
import zipfile

import pymupdf

from backend.tests.product_fixtures import closed_loop
from backend.tests.media_source_test_support import (
    _client,
    _draft,
    _png,
    _wave,
    _fake_stt,
    _youtube,
    _add_youtube,
    TRANSCRIPT,
)
from runtime.sources import media_sources
from runtime.sources.source_normalization import (
    upload_source,
    normalize_next,
    remove_staged_source,
)
from runtime.storage.materials import read_material_library

import pytest


pytestmark = pytest.mark.integration


def test_library_totals_keep_units_and_unknown_media(closed_loop, monkeypatch):
    learner, _, _, _, dsn, _ = closed_loop
    owner = learner.learner_id
    client = _client(closed_loop)
    material = _draft(client, "totals")
    _youtube(monkeypatch)
    monkeypatch.setattr(media_sources, "_subtitle_segments", lambda *_: TRANSCRIPT)
    assert (
        _add_youtube(client, material, "https://youtu.be/iG9CE55wbtY").status_code
        == 202
    )
    assert normalize_next(dsn=dsn)
    _fake_stt(
        monkeypatch,
        [{"start": 0.0, "end": 1.0, "text": "A stack removes the latest item first."}],
    )
    upload_source(
        owner, material, _wave(10), "lecture.wav", "audio/wav", "audio", dsn=dsn
    )
    assert normalize_next(dsn=dsn)
    first = read_material_library(owner, material_id=material, dsn=dsn)[0]
    assert first["source_totals"] == {
        "page_count": 0,
        "image_count": 0,
        "media_seconds": 210,
    }
    with pymupdf.open() as pdf:
        for i in range(3):
            pdf.new_page().insert_text((72, 72), f"Document page {i + 1}.")
        document = pdf.tobytes()
    upload_source(
        owner, material, document, "notes.pdf", "application/pdf", "document", dsn=dsn
    )
    assert normalize_next(dsn=dsn)
    images = io.BytesIO()
    with zipfile.ZipFile(images, "w") as archive:
        archive.writestr("0001.png", _png("Stack"))
        archive.writestr("0002.png", _png("Queue"))
    image_id = upload_source(
        owner,
        material,
        images.getvalue(),
        "images.zip",
        "application/zip",
        "images",
        dsn=dsn,
    )
    assert normalize_next(dsn=dsn)
    mixed = read_material_library(owner, material_id=material, dsn=dsn)[0]
    assert mixed["source_count"] == 4
    assert mixed["source_totals"] == {
        "page_count": 3,
        "image_count": 2,
        "media_seconds": 210,
    }
    response = client.get("/v1/materials")
    assert response.status_code == 200, response.text
    assert (
        next(
            item
            for item in response.json()["materials"]
            if item["material_id"] == str(material)
        )["source_totals"]
        == mixed["source_totals"]
    )
    pending = upload_source(
        owner, material, _wave(2), "unknown.wav", "audio/wav", "unknown", dsn=dsn
    )
    assert read_material_library(owner, material_id=material, dsn=dsn)[0][
        "source_totals"
    ] == {"page_count": 3, "image_count": 2, "media_seconds": None}
    remove_staged_source(owner, material, pending, dsn=dsn)
    remove_staged_source(owner, material, image_id, dsn=dsn)
    assert read_material_library(owner, material_id=material, dsn=dsn)[0][
        "source_totals"
    ] == {"page_count": 3, "image_count": 0, "media_seconds": 210}


def test_library_totals_without_media_are_zero(closed_loop):
    owner, source, _, _, dsn, _ = closed_loop
    item = read_material_library(
        owner.learner_id, material_id=source.material_id, dsn=dsn
    )[0]
    assert item["source_totals"] == {
        "page_count": 1,
        "image_count": 0,
        "media_seconds": 0,
    }
    client = _client(closed_loop)
    empty = _draft(client, "empty-totals")
    assert read_material_library(owner.learner_id, material_id=empty, dsn=dsn)[0][
        "source_totals"
    ] == {"page_count": 0, "image_count": 0, "media_seconds": 0}
