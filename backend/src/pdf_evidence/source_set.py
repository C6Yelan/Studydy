"""將各來源 PDF 的頁面接成集合閱讀順序，並保留原來源頁碼。

- 驗證來源快照，將每份 PDF 的選讀頁映射到來源集合頁碼。
- 沿用追加教材前已保存的頁面，並為新集合重綁 Evidence 身分。
關係：由 material_pipeline.py 呼叫，透過 source_pdf.py 準備快照，依 analysis_scope.py 取用選讀頁。
流程位置：來源 PDF 與既有地圖 → 合成集合頁碼、擷取或沿用舊頁 → 教材脈絡。
修改時要注意：頁面、區塊及 Evidence ID 綁定集合和位置，調整身分公式會使既有 ID 的驗證不符。
"""

from copy import deepcopy

from content_identity import canonical_sha256, evidence_block_id
from .source_pdf import snapshot_pdf_source
from .analysis_scope import selected_pages, scoped_page


def _ref(kind, value):
    return f"{kind}:sha256:{canonical_sha256(value)}"


def _collection_page_ref(digest, number):
    return _ref("page", {"source_sha256": digest, "page_number": number})


def rebase_page(page, digest, number):
    """讓頁面及其 Evidence 改用集合身分，供脈絡和來源回查共用。"""
    result = deepcopy(page)
    page_ref = _collection_page_ref(digest, number)
    result.update(
        material_id=f"material:sha256:{digest}",
        material_revision=_ref("material-revision", {"source_sha256": digest}),
        page_ref=page_ref,
        page_number=number,
    )
    for block in result["evidence_blocks"]:
        region = block["locator"]["region"]
        block_id = evidence_block_id(page_ref, block["reading_order"], region)
        block["block_id"] = block_id
        block["locator"] = {"page": number, "block_id": block_id, "region": region}
        block["evidence_id"] = _ref(
            "evidence",
            {
                "page_ref": page_ref,
                "block_id": block_id,
                "kind": block["kind"],
                "source": block["source"],
                "text": block["text"],
                "reading_order": block["reading_order"],
                "region": region,
            },
        )
    return result


def _rebase_prior_page(prior_blocks, digest, number):
    page = {
        "schema": "page-evidence/v1",
        "evidence_blocks": [
            {
                "kind": evidence["kind"],
                "source": evidence["source"],
                "text": evidence["exact_text"],
                "reading_order": evidence["block_order"],
                "locator": deepcopy(evidence["source_locator"]),
            }
            for evidence in prior_blocks
        ],
    }
    return rebase_page(page, digest, number)


def collect_source_set(
    inputs,
    binding,
    base,
    directory,
    settings,
    produced_at,
    report,
    check_cancel,
    extract,
    *,
    analysis_archive=None,
):
    digest = binding["source_set_digest"]
    total_pages = len(binding["bundle"]["pages"])
    pages, excluded, ocr_calls = [], [], 0
    offset = 0
    # 追加大型教材時依頁重用原 Evidence，避免每一頁重掃整份既有地圖。
    base_evidence = {}
    base_excluded = {}
    if base is not None:
        for evidence in base["evidence"]:
            base_evidence.setdefault(evidence["page"], []).append(evidence)
        base_excluded = {entry["page"]: entry for entry in base["excluded_pages"]}
    for index, (source, item) in enumerate(zip(inputs, binding["manifest"]["items"])):
        check_cancel()
        snapshot = directory / f"source-{index}.pdf"
        checked = snapshot_pdf_source(source, snapshot)
        source_page_count = checked["page_count"]
        if (
            source_page_count != item["page_count"]
            or checked["expected_source_sha256"] != item["normalized_sha256"]
        ):
            raise ValueError("SOURCE_BINDING_INVALID")
        selected = selected_pages(item)
        page_count = len(selected)
        # 擷取用正規化 PDF 的頁碼，續跑快照與教材脈絡則依來源集合頁碼索引。
        positions = {
            number: offset + index + 1 for index, number in enumerate(selected)
        }
        if base is not None and offset + page_count <= base["page_count"]:
            # 追加教材時沿用既有前段的成功與排除頁，讓兩者在新集合裡各占原有的頁碼。
            for number in range(offset + 1, offset + page_count + 1):
                prior_blocks = base_evidence.get(number, [])
                if prior_blocks:
                    pages.append(_rebase_prior_page(prior_blocks, digest, number))
                else:
                    prior = base_excluded[number]
                    excluded.append(
                        {
                            **deepcopy(prior),
                            "page_ref": _collection_page_ref(digest, number),
                        }
                    )
                report("evidence", number, total_pages)
        else:
            found, failed, source_ocr_calls = extract(
                snapshot,
                item["normalized_sha256"],
                selected,
                settings,
                produced_at,
                lambda stage, completed, _total: report(
                    stage, offset + completed, total_pages
                ),
                check_cancel,
                **(
                    {
                        "load_page": lambda number: analysis_archive.load_evidence_page(
                            positions[number]
                        ),
                        "save_page": lambda number,
                        page: analysis_archive.save_evidence_page(
                            positions[number], page
                        ),
                    }
                    if analysis_archive is not None
                    else {}
                ),
            )
            ocr_calls += source_ocr_calls
            pages.extend(
                rebase_page(
                    scoped_page(page, item["analysis_scope"]),
                    digest,
                    positions[page["page_number"]],
                )
                for page in found
            )
            for failure in failed:
                number = positions[failure["page"]]
                excluded.append(
                    {
                        **failure,
                        "page": number,
                        "page_ref": _collection_page_ref(digest, number),
                    }
                )
        offset += page_count
    if offset != total_pages:
        raise ValueError("SOURCE_BINDING_INVALID")
    return pages, excluded, ocr_calls
