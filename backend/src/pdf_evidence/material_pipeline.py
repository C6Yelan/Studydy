"""協調教材的頁面擷取、語意分析與續跑，產生待綁定來源的知識地圖草稿。

- 按來源逐頁整理原生文字或 OCR Evidence，並保存可重用頁面。
- 接續已保存的進度，必要時重辨識 OCR 區塊，再完成語意分析。
關係：由 runtime/material_processing.py 呼叫，擷取交給來源集合與頁面模組，語意批次交給 semantic_blocks.py。
流程位置：來源集合與分析設定 → 擷取、續跑及語意分析 → runtime 綁定來源並發布。
修改時要注意：頁面 ID 的摘要涵蓋 input_binding（含執行設定摘要），續跑會依整份保存內容核對 ID。
"""

from __future__ import annotations

from runtime.material_runtime import MaterialAnalysisError, validate_runtime_lock

import base64
from functools import partial
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from dataclasses import asdict
from datetime import UTC, datetime
import fcntl
import os
from pathlib import Path
import tempfile
import time
from typing import Any, Callable
from uuid import uuid4

import httpx
import pymupdf

from knowledge_map.structure import (
    SemanticState,
    build_document_context,
    build_structure_draft,
)
from runtime.semantic_service import (
    material_request_fits,
    request_semantics,
    semantic_client,
)

from .local_ai_process import LocalAIError, start_ocr_process
from .ocr_page_evidence import (
    build_native_page_evidence,
    build_page_evidence,
    extract_page,
    route_page,
)
from content_identity import canonical_sha256
from .source_set import collect_source_set


Progress = Callable[[str, int, int], None]


@contextmanager
def material_analysis_lock(
    runtime_root: Path,
    *,
    wait_seconds: float | None = None,
    cancellation_check: Callable[[], None] | None = None,
):
    """避免同時載入多個 OCR sidecar；resident Gemma lifecycle 不在此鎖內。"""

    if (
        not runtime_root.is_absolute()
        or runtime_root.is_symlink()
        or (wait_seconds is not None and wait_seconds < 0)
    ):
        raise MaterialAnalysisError("RUNTIME_LAYOUT_INVALID")
    runtime_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_path = runtime_root / "material-analysis.lock"
    if lock_path.is_symlink():
        raise MaterialAnalysisError("RUNTIME_LAYOUT_INVALID")
    descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        deadline = None if wait_seconds is None else time.monotonic() + wait_seconds
        while True:
            if cancellation_check is not None:
                cancellation_check()
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if deadline is not None and time.monotonic() >= deadline:
                    raise MaterialAnalysisError("RUNTIME_BUSY") from None
                time.sleep(0.05)
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def _reason(error: Exception) -> str:
    reason = getattr(error, "reason_code", None) or str(error)
    allowed = {
        "CHILD_EXITED",
        "CHILD_TIMEOUT",
        "CHILD_RESPONSE_INVALID",
        "OCR_OUTPUT_INVALID",
        "OCR_LOCATOR_INVALID",
        "NO_USABLE_EVIDENCE",
        "PROTOCOL_LIMIT_EXCEEDED",
        "SEMANTIC_SERVICE_TIMEOUT",
        "SEMANTIC_SERVICE_UNAVAILABLE",
        "SEMANTIC_GENERATION_FAILED",
        "MATERIAL_MODEL_BUDGET_EXHAUSTED",
        "SEMANTIC_RESPONSE_INVALID",
        "SEMANTIC_OUTPUT_INVALID",
        "SEMANTIC_OUTPUT_TRUNCATED",
        "SEMANTIC_INPUT_TOO_LARGE",
        "KNOWLEDGE_STRUCTURE_INVALID",
        "MATERIAL_IDENTITY_INVALID",
        "ANALYSIS_CHECKPOINT_INVALID",
    }
    return reason if reason in allowed else "MATERIAL_ANALYSIS_FAILED"


def _excluded(page: dict[str, Any], reason: str) -> dict[str, Any]:
    return {
        "page_ref": page["page_ref"],
        "page": page["page_number"],
        "stage": "evidence",
        "reason_code": reason,
    }


def _request_page_ocr(
    ocr, page, page_number, wait_cancellation_check, cancellation_check
):
    response = ocr.request(
        {
            "schema": "local-ocr-request/v1",
            "request_id": f"page-{page_number}",
            "render": {
                "sha256": page["render"]["sha256"],
                "width": page["render"]["width"],
                "height": page["render"]["height"],
                "png_base64": base64.b64encode(
                    page["png_bytes"]
                ).decode("ascii"),
            },
        },
        cancellation_check=wait_cancellation_check
        or cancellation_check,
    )
    if (
        set(response) != {"schema", "request_id", "blocks"}
        or response["schema"] != "local-ocr-response/v1"
        or response["request_id"] != f"page-{page_number}"
    ):
        raise LocalAIError("CHILD_RESPONSE_INVALID")
    return response["blocks"]


def _page_evidence(
    source_path: Path,
    source_sha256: str,
    page_numbers: list[int],
    settings: dict[str, Any],
    produced_at: str,
    report: Progress,
    cancellation_check: Callable[[], None],
    *,
    wait_cancellation_check: Callable[[], None] | None = None,
    load_page: Callable[[int], dict | None] | None = None,
    save_page: Callable[[int, dict], None] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    pages: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    ocr_calls = 0
    ocr = None
    ocr_lock = ExitStack()
    document = pymupdf.open(source_path)
    try:
        runtime_lock_sha256 = canonical_sha256(settings["runtime_lock"])
        for completed, page_number in enumerate(page_numbers, start=1):
            cancellation_check()
            cached = load_page(page_number) if load_page is not None else None
            if cached is not None:
                # 封存層先依來源和執行設定挑出可重用的工作。
                # 這裡再核對快照是否屬於這個來源的同一頁，以及頁面內容是否完整。
                cached_binding = (
                    cached.get("input_binding") if isinstance(cached, dict) else None
                )
                if (
                    not isinstance(cached_binding, dict)
                    or cached.get("schema") != "page-evidence/v1"
                    or cached.get("material_id") != "material:sha256:" + source_sha256
                    or cached.get("route") not in {"native_sufficient", "OCR_needed"}
                    or cached.get("page_number") != page_number
                    or cached_binding.get("source_sha256") != source_sha256
                    or cached_binding.get("page") != page_number
                    or cached.get("page_evidence_id")
                    != "page-evidence:sha256:"
                    + canonical_sha256(
                        {k: v for k, v in cached.items() if k != "page_evidence_id"}
                    )
                ):
                    raise MaterialAnalysisError("ANALYSIS_CHECKPOINT_INVALID")
                if save_page is not None:
                    save_page(page_number, cached)
                pages.append(cached)
                ocr_calls += int(cached["route"] == "OCR_needed")
                report("evidence", completed, len(page_numbers))
                continue
            page = extract_page(document, source_sha256, page_number)
            artifact = None
            try:
                route = route_page(page)
                binding = {
                    "source_sha256": source_sha256,
                    "page": page_number,
                    "render_sha256": page["render"]["sha256"],
                    "route": route,
                    "runtime_lock_sha256": runtime_lock_sha256,
                }
                if route == "native_sufficient":
                    artifact = build_native_page_evidence(
                        page,
                        input_binding=binding,
                        produced_at=produced_at,
                    )
                else:
                    if ocr is None:
                        # 只在真正使用 OCR 時鎖住 sidecar，直到 close／abort 完成。
                        ocr_lock.enter_context(
                            material_analysis_lock(
                                Path(settings["private_runtime_root"]),
                                cancellation_check=cancellation_check,
                            )
                        )
                        try:
                            ocr = start_ocr_process(settings)
                        except Exception:
                            ocr_lock.close()
                            raise
                    ocr_calls += 1
                    blocks = _request_page_ocr(
                        ocr, page, page_number, wait_cancellation_check, cancellation_check
                    )
                    artifact = build_page_evidence(
                        page,
                        blocks,
                        input_binding=binding,
                        produced_at=produced_at,
                    )
                pages.append(artifact)
            except (LocalAIError, ValueError) as error:
                excluded.append(_excluded(page, _reason(error)))
            finally:
                page.pop("png_bytes", None)
                page.pop("native_evidence", None)
            # 儲存錯誤不可被當成單頁 OCR 失敗略過；成功落盤後才更新頁數。
            if artifact is not None and save_page is not None:
                save_page(page_number, artifact)
            report("evidence", completed, len(page_numbers))
    except Exception:
        if ocr is not None:
            ocr.abort()
        raise
    else:
        if ocr is not None:
            ocr.close()
    finally:
        try:
            document.close()
        finally:
            ocr_lock.close()
    if not pages:
        raise MaterialAnalysisError("NO_USABLE_EVIDENCE")
    return pages, excluded, ocr_calls


def _initial_semantic_state(base_structure, context, input_binding):
    if base_structure is None:
        return SemanticState()
    from knowledge_map.source_identity import seed_incremental_state

    state = seed_incremental_state(base_structure, context, input_binding)
    state.rejected_claims = base_structure["metrics"]["rejected_claims"]
    state.rejected_relations = base_structure["metrics"]["rejected_relations"]
    state.literal_repairs = base_structure["metrics"]["literal_repairs"]
    return state


def _build_source_context(pages, page_count, excluded, input_binding):
    try:
        context = build_document_context(
            pages,
            page_count=page_count,
            excluded_pages=excluded,
            source_pages=input_binding["bundle"]["pages"],
        )
        if input_binding["bundle"].get("learning_scopes"):
            context["learning_scopes"] = deepcopy(
                input_binding["bundle"]["learning_scopes"]
            )
        context["spoken_sources"] = {
            item["source_id"]: deepcopy(item["transcript"])
            for item in input_binding["manifest"]["items"]
            if "transcript" in item
        }
    except ValueError as error:
        raise MaterialAnalysisError("DOCUMENT_EVIDENCE_INVALID") from error
    return context


def analyze_material(
    source_inputs: list[dict[str, Any]],
    input_binding: dict[str, Any],
    settings: dict[str, Any],
    *,
    run_id: str | None = None,
    produced_at: str | None = None,
    progress_callback: Progress | None = None,
    cancellation_check: Callable[[], None] | None = None,
    wait_cancellation_check: Callable[[], None] | None = None,
    client: httpx.Client | None = None,
    semantic_call: Callable[..., dict[str, Any]] = request_semantics,
    base_structure: dict[str, Any] | None = None,
    analysis_archive: Any | None = None,
) -> dict[str, Any]:
    """Evidence → 語意模型 → 未綁來源的內部草稿；發布前須完成正式來源綁定。"""

    lock = validate_runtime_lock(settings.get("runtime_lock"), assessment=False)
    resolved_run = run_id or str(uuid4())
    resolved_time = produced_at or datetime.now(UTC).isoformat()
    report = progress_callback or (lambda _stage, _completed, _total: None)
    check_cancel = cancellation_check or (lambda: None)
    check_wait = wait_cancellation_check or check_cancel
    source_digest = input_binding["source_set_digest"]
    restored = (
        analysis_archive.load_checkpoint() if analysis_archive is not None else None
    )
    check_cancel()
    if restored is not None:
        context = restored["context"]
        if restored["source_sha256"] != source_digest:
            raise MaterialAnalysisError("ANALYSIS_CHECKPOINT_INVALID")
        page_numbers = list(range(1, context["page_count"] + 1))
        state = SemanticState(**restored["state"])
        cursor = restored["cursor"]
        semantic_calls = restored["semantic_calls"]
        ocr_calls = restored["ocr_calls"]
        evidence_duration_ms = restored["evidence_duration_ms"]
        previous_semantic_ms = restored["semantic_duration_ms"]
        report("evidence", len(page_numbers), len(page_numbers))
    else:
        evidence_started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="studydy-source-") as directory:
            page_numbers = list(range(1, len(input_binding["bundle"]["pages"]) + 1))
            pages, excluded, ocr_calls = collect_source_set(
                source_inputs,
                input_binding,
                base_structure,
                Path(directory),
                settings,
                resolved_time,
                report,
                check_cancel,
                partial(_page_evidence, wait_cancellation_check=check_wait),
                analysis_archive=analysis_archive,
            )
        evidence_duration_ms = round((time.monotonic() - evidence_started) * 1000)
        check_cancel()
        context = _build_source_context(pages, len(page_numbers), excluded, input_binding)
        state = _initial_semantic_state(base_structure, context, input_binding)
        cursor = semantic_calls = previous_semantic_ms = 0
    if restored is not None and restored.get("restart_semantics"):
        # 從目前的 Evidence 重建語意狀態，已完成的頁面擷取仍可沿用。
        state = _initial_semantic_state(base_structure, context, input_binding)
        cursor = 0
    restored_ranges = deepcopy((restored or {}).get("completed_block_ranges", []))
    report(
        "semantics",
        cursor + sum(end - start for start, end in restored_ranges),
        len(context["evidence"]),
    )
    semantic_started = time.monotonic()
    recovered_ocr_blocks = set(
        restored.get("recovered_ocr_blocks", []) if restored else []
    )
    complete = bool(restored and restored.get("complete"))
    parallel_progress = {
        "cursor": cursor,
        "semantic_calls": semantic_calls,
        "ranges": restored_ranges,
    }

    def save_checkpoint():
        if analysis_archive is not None:
            analysis_archive.save_checkpoint(
                {
                    "context": context,
                    "state": asdict(state),
                    "cursor": cursor,
                    "completed_block_ranges": parallel_progress["ranges"],
                    "complete": complete,
                    "source_sha256": source_digest,
                    "semantic_calls": semantic_calls,
                    "ocr_calls": ocr_calls,
                    "recovered_ocr_blocks": sorted(recovered_ocr_blocks),
                    "evidence_duration_ms": evidence_duration_ms,
                    "semantic_duration_ms": previous_semantic_ms
                    + round((time.monotonic() - semantic_started) * 1000),
                }
            )

    save_checkpoint()

    def recover_evidence(evidence, index):
        """共用重辨識與保存順序；呼叫端先確認該區塊尚未被使用。"""
        nonlocal ocr_calls, evidence_duration_ms
        from .ocr_recovery import recover_ocr_block, replace_unprocessed_evidence

        started = time.monotonic()
        try:
            with material_analysis_lock(
                Path(settings["private_runtime_root"]),
                cancellation_check=check_cancel,
            ):
                replacement, recovery = recover_ocr_block(
                    evidence,
                    state,
                    source_inputs,
                    input_binding,
                    settings,
                    check_wait,
                )
        except (LocalAIError, ValueError) as error:
            raise MaterialAnalysisError(_reason(error)) from None
        check_cancel()
        # 證據先落盤才更新續跑狀態；每個原始區塊最多自動重辨識一次。
        analysis_archive.save_ocr_recovery(recovery)
        replace_unprocessed_evidence(context, index, replacement)
        recovered_ocr_blocks.add(evidence["source_locator"]["block_id"])
        ocr_calls += 1
        evidence_duration_ms += round((time.monotonic() - started) * 1000)

    owned_client = client is None and not complete
    http = semantic_client() if owned_client else client
    try:
        if not complete:
            from .semantic_blocks import analyze_blocks

            def checkpoint_blocks():
                nonlocal cursor, semantic_calls
                cursor = parallel_progress["cursor"]
                semantic_calls = parallel_progress["semantic_calls"]
                save_checkpoint()

            while True:
                try:
                    analyze_blocks(
                        context,
                        state,
                        parallel_progress,
                        lock=lock,
                        fits=lambda request: material_request_fits(
                            http, lock, request, cancellation_check=check_wait
                        ),
                        semantic_call=semantic_call,
                        archive=analysis_archive,
                        checkpoint=checkpoint_blocks,
                        report=report,
                        check_cancel=check_wait,
                        minimum_page=base_structure["page_count"] + 1
                        if base_structure
                        else 1,
                    )
                    cursor = parallel_progress["cursor"]
                    semantic_calls = parallel_progress["semantic_calls"]
                    complete = True
                    break
                except ValueError as error:
                    cursor = parallel_progress["cursor"]
                    semantic_calls = parallel_progress["semantic_calls"]
                    remaining = next(
                        (
                            i
                            for i in range(cursor, len(context["evidence"]))
                            if context["evidence"][i]["evidence_id"]
                            not in context.get("non_content_evidence_ids", [])
                        ),
                        None,
                    )
                    evidence = (
                        context["evidence"][remaining]
                        if remaining is not None
                        else None
                    )
                    if (
                        str(error) != "SEMANTIC_INPUT_TOO_LARGE"
                        or analysis_archive is None
                        or parallel_progress["ranges"]
                        or evidence is None
                        or evidence["source"] != "unlimited_ocr"
                        or evidence["kind"] == "heading"
                        or evidence["source_locator"]["block_id"]
                        in recovered_ocr_blocks
                    ):
                        raise MaterialAnalysisError(_reason(error)) from None
                    # 先前並行請求已收完，且此區塊尚未使用，才可變更後續 Evidence handles。
                    recover_evidence(evidence, remaining)
                    save_checkpoint()
    finally:
        cursor = parallel_progress["cursor"]
        semantic_calls = parallel_progress["semantic_calls"]
        if owned_client:
            http.close()
        save_checkpoint()
    report("semantics", len(context["evidence"]), len(context["evidence"]))
    semantic_duration_ms = previous_semantic_ms + round(
        (time.monotonic() - semantic_started) * 1000
    )
    service = lock["semantic_service"]
    try:
        return build_structure_draft(
            context,
            state,
            source_sha256=source_digest,
            run_id=resolved_run,
            produced_at=resolved_time,
            runtime_lock_sha256=canonical_sha256(lock),
            model_id=service["model_id"],
            model_revision=service["revision"],
            semantic_calls=semantic_calls,
            ocr_calls=ocr_calls,
            evidence_duration_ms=evidence_duration_ms,
            semantic_duration_ms=semantic_duration_ms,
        )
    except ValueError as error:
        raise MaterialAnalysisError(_reason(error)) from None
