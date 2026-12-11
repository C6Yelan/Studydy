"""為 pdf_evidence 分析測試準備合成 PDF 與辨識回應。

主要內容：
- 建立頁面、來源識別與分析請求的測試輸入。
- 以記憶體模擬階段結果保存，讓流程可驗證局部恢復或接續。
環境：不需資料庫。
"""

import hashlib
import json
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

import httpx
import pymupdf

from content_identity import canonical_sha256
from knowledge_map.structure import (
    SemanticState,
    apply_semantic_response,
    build_document_context,
)
from backend.tests.structure_fixtures import _block, _page


class Client:
    def post(self, url, **kwargs):
        assert url.endswith("/tokenize")
        return httpx.Response(
            200,
            json={"count": 100, "max_model_len": 65536},
            request=httpx.Request("POST", url),
        )


def _settings(tmp_path: Path) -> dict:
    lock = json.loads(
        (Path(__file__).parents[2] / "local_ai/runtime-lock.json").read_text()
    )
    lock["material_semantics"]["max_concurrency"] = 1
    return {
        "private_runtime_root": str(tmp_path / "runtime"),
        "runtime_lock": lock,
        "python_executable": str(tmp_path / "ocr/runtime/bin/python3.12"),
        "site_packages": str(tmp_path / "ocr/runtime/lib/python3.12/site-packages"),
        "ocr_model_root": str(tmp_path / "models/unlimited-ocr"),
    }


def _pdf(path: Path, pages: int, *, blank_first: bool = False) -> None:
    document = pymupdf.open()
    for page_number in range(1, pages + 1):
        page = document.new_page(width=612, height=792)
        if not (blank_first and page_number == 1):
            if page_number == 1:
                page.insert_text((72, 72), "Public Algorithms", fontsize=20)
            page.insert_text(
                (72, 120),
                f"Public lesson {page_number} explains a deterministic learning concept with evidence.",
                fontsize=12,
            )
    document.save(path)
    document.close()


def _request(path: Path) -> dict:
    return {
        "media_type": "application/pdf",
        "source_path": str(path),
        "expected_source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def recovery_fixture_data(tmp_path):
    source = tmp_path / "source.pdf"
    _pdf(source, 1)
    original = _block(1, 1, "other", "Repeated table content. " * 200)
    original["source"] = "unlimited_ocr"
    original["evidence_id"] = "evidence:sha256:" + canonical_sha256(
        {
            "page_ref": _page(1, [])["page_ref"],
            "block_id": original["block_id"],
            "kind": original["kind"],
            "source": original["source"],
            "text": original["text"],
            "reading_order": original["reading_order"],
            "region": original["locator"]["region"],
        }
    )
    context = build_document_context(
        [_page(1, [_block(1, 0, "paragraph", "Already parsed."), original])],
        page_count=1,
    )
    state = SemanticState()
    apply_semantic_response(
        {
            "concepts": [
                {"k": "prior", "l": "Prior", "a": [], "c": [{"m": None, "s": [0]}]}
            ],
            "relations": [],
        },
        context=context,
        bundle={"sections": context["sections"], "evidence": context["evidence"][:1]},
        state=state,
    )
    saved = dict(
        context=context,
        state=asdict(state),
        cursor=1,
        semantic_calls=75,
        ocr_calls=1,
        complete=False,
        source_sha256="1" * 64,
        evidence_duration_ms=0,
        semantic_duration_ms=0,
    )
    binding = {
        "source_set_digest": "1" * 64,
        "manifest": {"items": [{"source_id": "source"}]},
        "bundle": {"pages": [{"source_id": "source", "normalized_page": 1, "page": 1}]},
    }
    return source, saved, binding


class RecoveryArchive:
    def __init__(self, saved):
        self.original = deepcopy(saved)
        self.saved = deepcopy(saved)
        self.recoveries = []

    def load_checkpoint(self):
        return deepcopy(self.original)

    def save_checkpoint(self, data):
        self.saved = deepcopy(data)

    def save_ocr_recovery(self, data):
        self.recoveries.append(deepcopy(data))

    def load_block_response(self, *args):
        return None

    def prepare_block_call(self, *args):
        pass

    def save_block_response(self, *args):
        pass

    def complete_block(self, *args):
        pass
