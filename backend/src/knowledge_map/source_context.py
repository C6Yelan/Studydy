"""將逐頁 Evidence 按閱讀順序整理成教材章節。

- 檢查逐頁 Evidence 的教材、頁面和區塊身分。
- 建立章節與原文對照，標記不送模型分析的頁眉、頁尾或製作資訊。
關係：pdf_evidence/material_pipeline.py 建立並保存教材脈絡，語意分批會依章節取用 Evidence。
流程位置：逐頁 Evidence → 教材脈絡與章節 → 語意分批。
修改時要注意：完整教材脈絡連同相鄰章節標題都納入 checkpoint 檢查碼。章節標題的 512 字截斷規則會影響章節樹與 revision。
"""

from __future__ import annotations

from copy import deepcopy
import re
from typing import Any

from .structure_rules import _CODE_OR_FORMULA, _id


def teaching_text(text: str) -> str:
    """投影片製作標記不屬於教學內容；原 Evidence 與引用仍保留原字。"""
    # 去除行首的 [GPT][DCOURSE]、獨立成行的單一標記，及「原創數值／情境示例，非模型實測」這類製作備註。
    text = re.sub(r"(?m)^[ \t]*\[GPT\][ \t]*\[DCOURSE\][ \t]*(?:[｜|][ \t]*)?", "", text)
    text = re.sub(r"(?m)^[ \t]*\[(?:GPT|DCOURSE)\][ \t]*(?:[｜|][ \t]*)?$", "", text)
    text = re.sub(r"[ \t]*(?:[｜|][ \t]*)?原創數值[／/]情境示例[，,][ \t]*非模型實測", "", text)
    return text.strip()


def _ordered_pages(pages: Any) -> list[dict[str, Any]]:
    if (
        not isinstance(pages, list)
        or not pages
        or any(not isinstance(page, dict) for page in pages)
    ):
        raise ValueError("DOCUMENT_EVIDENCE_INVALID")
    ordered = sorted(pages, key=lambda page: page.get("page_number", 0))
    material_ids = {page.get("material_id") for page in ordered}
    page_numbers = [page.get("page_number") for page in ordered]
    if (
        len(material_ids) != 1
        or None in material_ids
        or any(type(number) is not int or number < 1 for number in page_numbers)
        or len(page_numbers) != len(set(page_numbers))
    ):
        raise ValueError("DOCUMENT_EVIDENCE_INVALID")
    material_id = next(iter(material_ids))
    if (
        not isinstance(material_id, str)
        or re.fullmatch(r"material:sha256:[0-9a-f]{64}", material_id) is None
    ):
        raise ValueError("DOCUMENT_EVIDENCE_INVALID")
    source_sha256 = material_id.removeprefix("material:sha256:")
    evidence_ids: set[str] = set()
    for page in ordered:
        blocks = page.get("evidence_blocks")
        if (
            page.get("schema") != "page-evidence/v1"
            or not isinstance(blocks, list)
            or not blocks
        ):
            raise ValueError("DOCUMENT_EVIDENCE_INVALID")
        if page.get("page_ref") != _id(
            "page",
            {"source_sha256": source_sha256, "page_number": page["page_number"]},
        ):
            raise ValueError("DOCUMENT_EVIDENCE_INVALID")
        orders = [
            block.get("reading_order") for block in blocks if isinstance(block, dict)
        ]
        if len(orders) != len(blocks) or orders != sorted(set(orders)):
            raise ValueError("DOCUMENT_EVIDENCE_INVALID")
        for block in blocks:
            evidence_id = block.get("evidence_id")
            locator = block.get("locator")
            if (
                not isinstance(locator, dict)
                or locator.get("page") != page["page_number"]
                or not isinstance(locator.get("region"), list)
            ):
                raise ValueError("DOCUMENT_EVIDENCE_INVALID")
            block_id = _id(
                "block",
                {
                    "page_ref": page["page_ref"],
                    "reading_order": block["reading_order"],
                    "region": locator["region"],
                },
            )
            expected_evidence_id = _id(
                "evidence",
                {
                    "page_ref": page["page_ref"],
                    "block_id": block_id,
                    "kind": block.get("kind"),
                    "source": block.get("source"),
                    "text": block.get("text"),
                    "reading_order": block.get("reading_order"),
                    "region": locator["region"],
                },
            )
            if (
                block.get("block_id") != block_id
                or locator.get("block_id") != block_id
                or evidence_id != expected_evidence_id
                or evidence_id in evidence_ids
            ):
                raise ValueError("DOCUMENT_EVIDENCE_INVALID")
            evidence_ids.add(evidence_id)
    return ordered


def _non_content_evidence_ids(pages: list[dict[str, Any]]) -> set[str]:
    """排除製作標記及有位置依據的頁眉頁尾；原始 Evidence 不刪除。"""

    excluded: set[str] = set()
    recurring: dict[tuple[Any, ...], list[tuple[int, str]]] = {}
    for page in pages:
        excluded.update(
            block["evidence_id"] for block in page["evidence_blocks"]
            if not teaching_text(block["text"])
        )
        bounds = page.get("geometry", {}).get("unrotated_points")
        if not bounds:
            continue
        width, height = bounds[2] - bounds[0], bounds[3] - bounds[1]
        for block in page["evidence_blocks"]:
            box = block["locator"]["region"]
            # 區塊完全落在頁高最下方 10% 或最上方 8%，才視為可能的頁尾或頁眉。
            edge = (
                "bottom"
                if box[1] >= bounds[1] + height * 0.9
                else "top"
                if box[3] <= bounds[1] + height * 0.08
                else None
            )
            text = " ".join(block["text"].split())
            if edge is None or len(text) > 200:
                continue
            # 程式中的版權字串仍是教材，不因靠近頁尾就移除。
            if re.search(r"[;{}]|(?<![<>=!])=(?!=)", text):
                continue
            if re.search(
                r"©\s*\d{4}|\bcopyright\s*(?:©|\(c\))?\s*\d{4}|all rights reserved|版權所有",
                text,
                re.IGNORECASE,
            ):
                excluded.add(block["evidence_id"])
                continue
            if block["kind"] == "heading" or _CODE_OR_FORMULA.search(text):
                continue
            # 以印出的頁碼減去集合頁碼，再比對頁眉或頁尾的位置與水平比例。固定數值不會維持相同的頁序差。
            number = re.fullmatch(
                r"(?:(?:page|p\.)\s*)?(?:(\d+)\.)?(\d{1,4})", text, re.IGNORECASE
            )
            identity = (
                ("page", number[1], int(number[2]) - page["page_number"])
                if number
                else ("running", text)
            )
            key = (edge, round((box[0] - bounds[0]) / width, 1), *identity)
            recurring.setdefault(key, []).append(
                (page["page_number"], block["evidence_id"])
            )
    for occurrences in recurring.values():
        if len({page for page, _ in occurrences}) >= 2:
            excluded.update(reference for _, reference in occurrences)
    return excluded


def _section_title(text: str) -> str:
    # 章節名稱只是導覽標籤；完整 heading 仍留在 exact_text 與原 Evidence 身分中。
    cleaned = " ".join(text.split())
    if not cleaned or "\x00" in cleaned:
        raise ValueError("SEMANTIC_OUTPUT_INVALID")
    if len(cleaned) <= 512:
        return cleaned
    first_line = next(
        " ".join(line.split()) for line in text.splitlines() if line.strip()
    )
    return first_line if len(first_line) <= 512 else first_line[:511].rstrip() + "…"


def build_document_context(
    pages: list[dict[str, Any]],
    *,
    page_count: int,
    excluded_pages: list[dict[str, Any]] | None = None,
    source_pages: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """建立一次性的 material context；不產生逐頁 semantic envelope。"""

    ordered = _ordered_pages(pages)
    if type(page_count) is not int or page_count < len(ordered):
        raise ValueError("DOCUMENT_EVIDENCE_INVALID")
    material_id = ordered[0]["material_id"]
    non_content_ids = _non_content_evidence_ids(ordered)
    sections: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    last_included_page: int | None = None
    # 換來源檔、來源內頁碼跳號或集合頁碼不連續時，從新的章節開始，避免跨過缺頁或來源邊界。
    for page in ordered:
        if (
            source_pages
            and last_included_page is not None
            and (
                source_pages[page["page_number"] - 1]["source_id"]
                != source_pages[last_included_page - 1]["source_id"]
                or source_pages[page["page_number"] - 1]["normalized_page"]
                != source_pages[last_included_page - 1]["normalized_page"] + 1
            )
        ):
            current = None
        if (
            last_included_page is not None
            and page["page_number"] != last_included_page + 1
        ):
            current = None
        for block in page["evidence_blocks"]:
            if current is None or block["kind"] == "heading":
                # 第一個標題之前的內容先歸到「教材開頭」。重開章節時沒有標題也用這個名稱。
                title = (
                    _section_title(block["text"])
                    if block["kind"] == "heading"
                    else "教材開頭"
                )
                section_id = _id(
                    "section",
                    {
                        "material_id": material_id,
                        "anchor_evidence_id": block["evidence_id"],
                    },
                )
                current = {
                    "section_id": section_id,
                    "title": title,
                    "order": len(sections),
                    "heading_evidence_id": (
                        block["evidence_id"] if block["kind"] == "heading" else None
                    ),
                    "evidence_ids": [],
                }
                sections.append(current)
            locator = block["locator"]  # _ordered_pages 已核對來源頁、區塊與完整身分。
            item = {
                "evidence_id": block["evidence_id"],
                "page_ref": page["page_ref"],
                "page": page["page_number"],
                "block_order": block["reading_order"],
                "kind": block["kind"],
                "source": block["source"],
                "exact_text": block["text"],
                "heading": current["title"],
                "section_id": current["section_id"],
                "source_locator": {
                    "page": locator["page"],
                    "block_id": locator["block_id"],
                    "region": deepcopy(locator["region"]),
                },
            }
            evidence.append(item)
            current["evidence_ids"].append(item["evidence_id"])
        last_included_page = page["page_number"]
    for index, section in enumerate(sections):
        section["previous_section_title"] = (
            sections[index - 1]["title"] if index else None
        )
        section["next_section_title"] = (
            sections[index + 1]["title"] if index + 1 < len(sections) else None
        )
    excluded = deepcopy(excluded_pages or [])
    return {
        "schema": "document-context/v1",
        **({"source_pages": deepcopy(source_pages)} if source_pages else {}),
        "material_id": material_id,
        "page_count": page_count,
        "sections": sections,
        "evidence": evidence,
        "excluded_pages": excluded,
        "non_content_evidence_ids": sorted(non_content_ids),
    }
