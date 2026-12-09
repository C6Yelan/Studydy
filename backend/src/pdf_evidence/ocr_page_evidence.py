"""將 PDF 頁面的原生文字或 OCR 結果整理成可回查的 Evidence。

- 讀取 PDF 原生版面資料並轉成 RGB 影像。
- 依文字品質與圖片覆蓋情形決定擷取方式。
- 換算區塊座標，保存讀序及圖片與 Evidence 的關聯。
關係：由 material_pipeline.py 逐頁呼叫，產物可用於續跑並交給來源集合重綁身分。
流程位置：PDF 頁面 → 原生擷取或 OCR → 逐頁 Evidence。
修改時要注意：頁面、區塊及 Evidence 的身分公式須與來源集合重綁和知識地圖讀取端相符，才能核對已保存的 ID。
"""

from __future__ import annotations

from content_identity import canonical_bytes, canonical_sha256, evidence_block_id

import hashlib
import math
import re
from typing import Any
import unicodedata

import pymupdf


PAGE_SCHEMA = "page-evidence/v1"
NATIVE_SCHEMA = "page-native/v1"
PROCESSING_POLICY = "native-first-page-evidence/v1"
NORMALIZER_POLICY = "ocr-text-nfc-line-preserving/v1"
RENDER_DPI = 200
PDF_POINTS_PER_INCH = 72
RGB_CHANNELS = 3
MAX_RENDER_PIXELS = 50_000_000
MAX_RENDER_SIDE = 32_768
MAX_PNG_BYTES = 64 * 1024 * 1024
MAX_PAGE_ARTIFACT_BYTES = 4 * 1024 * 1024
CAPTION_DISTANCE_POINTS = 36
NEARBY_EVIDENCE_DISTANCE_POINTS = 72
RENDER_POLICY = f"pymupdf-rgb-{RENDER_DPI}dpi/v1"
_OCR_TYPE = re.compile(r"[A-Za-z_][\w-]*")


def _ref(kind: str, value: Any) -> str:
    return f"{kind}:sha256:{canonical_sha256(value)}"


def _box(value: Any) -> list[float]:
    return [float(value.x0), float(value.y0), float(value.x1), float(value.y1)]


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("OCR_LOCATOR_INVALID")
        return value
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, (pymupdf.Rect, pymupdf.IRect)):
        return _box(value)
    if isinstance(value, pymupdf.Point):
        return [float(value.x), float(value.y)]
    if isinstance(value, pymupdf.Quad):
        return [_json_value(point) for point in value]
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    raise ValueError("OCR_LOCATOR_INVALID")


def extract_page(
    document: pymupdf.Document, source_sha256: str, page_number: int
) -> dict[str, Any]:
    """在記憶體建立 200-DPI RGB PNG 與 native evidence。"""
    page = document.load_page(page_number - 1)
    if page.number + 1 != page_number:
        raise ValueError("OCR_LOCATOR_INVALID")
    visible = page.rect
    if (
        visible.width <= 0
        or visible.height <= 0
        or page.rotation not in (0, 90, 180, 270)
    ):
        raise ValueError("OCR_LOCATOR_INVALID")
    # 先估算點陣尺寸與記憶體用量，在配置影像前就拒絕過大的頁面。
    estimated_width = math.ceil(visible.width * RENDER_DPI / PDF_POINTS_PER_INCH)
    estimated_height = math.ceil(visible.height * RENDER_DPI / PDF_POINTS_PER_INCH)
    estimated_rgb_bytes = estimated_width * estimated_height * RGB_CHANNELS
    if (
        estimated_rgb_bytes > MAX_RENDER_PIXELS * RGB_CHANNELS
        or max(estimated_width, estimated_height) > MAX_RENDER_SIDE
    ):
        raise ValueError("PROTOCOL_LIMIT_EXCEEDED")
    raw_text = _json_value(page.get_text(
        "rawdict", sort=False,
        flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_LIGATURES,
    ))
    images = _json_value(page.get_image_info(hashes=True, xrefs=True))
    drawings = _json_value(page.get_drawings())
    pixmap = page.get_pixmap(dpi=RENDER_DPI, colorspace=pymupdf.csRGB, alpha=False)
    png_bytes = pixmap.tobytes("png")
    if (
        pixmap.width * pixmap.height > MAX_RENDER_PIXELS
        or max(pixmap.width, pixmap.height) > MAX_RENDER_SIDE
        or len(png_bytes) > MAX_PNG_BYTES
        or not png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    ):
        raise ValueError("PROTOCOL_LIMIT_EXCEEDED")
    material_id = f"material:sha256:{source_sha256}"
    material_revision = _ref("material-revision", {"source_sha256": source_sha256})
    page_ref = _ref(
        "page", {"source_sha256": source_sha256, "page_number": page_number}
    )
    native_evidence = {
        "schema": NATIVE_SCHEMA,
        "material_id": material_id,
        "material_revision": material_revision,
        "page_ref": page_ref,
        "page_number": page_number,
        "raw_text": raw_text,
        "images": images,
        "drawings": drawings,
    }
    return {
        "material_id": material_id,
        "material_revision": material_revision,
        "page_ref": page_ref,
        "page_number": page_number,
        "geometry": {
            "visible_points": _box(visible),
            "unrotated_points": _box(visible * page.derotation_matrix),
            "rotation_degrees": page.rotation,
            "derotation_matrix": [float(number) for number in page.derotation_matrix],
        },
        "native_evidence_ref": _ref("native-evidence", native_evidence),
        "native_evidence": native_evidence,
        "images": images,
        "png_bytes": png_bytes,
        "render": {
            "schema": "page-render/v1",
            "policy": RENDER_POLICY,
            "dpi": RENDER_DPI,
            "colorspace": "RGB",
            "format": "PNG",
            "coverage": "full_visible_page",
            "pymupdf_version": pymupdf.__version__,
            "width": pixmap.width,
            "height": pixmap.height,
            "sha256": hashlib.sha256(png_bytes).hexdigest(),
        },
    }


def _normalized_text(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("OCR_OUTPUT_INVALID")
    normalized = unicodedata.normalize(
        "NFC", value.replace("\r\n", "\n").replace("\r", "\n")
    )
    normalized = "\n".join(line.rstrip() for line in normalized.split("\n"))
    if not normalized.strip():
        raise ValueError("OCR_OUTPUT_INVALID")
    return normalized


def _kind(ocr_type: str) -> str:
    normalized = ocr_type.casefold().replace("-", "_")
    if normalized in {"title", "header", "heading", "section_header"}:
        return "heading"
    if normalized in {"list", "list_item"}:
        return "list"
    if normalized in {"code", "code_block"}:
        return "code"
    if normalized in {"caption", "figure_caption", "table_caption"}:
        return "caption"
    if normalized in {"image", "figure", "image_text"}:
        return "image_text"
    if normalized in {"text", "paragraph", "body"}:
        return "paragraph"
    return "other"


def _locator(
    normalized_bbox: Any, page: dict[str, Any]
) -> tuple[list[float], list[float]]:
    """將 OCR 座標換算為影像像素與未旋轉的 PDF 頁面區域，供顯示和來源回查。"""
    if (
        not isinstance(normalized_bbox, list)
        or len(normalized_bbox) != 4
        or any(
            type(number) not in {int, float} or not math.isfinite(number)
            for number in normalized_bbox
        )
        or not (
            0 <= normalized_bbox[0] < normalized_bbox[2] <= 1000
            and 0 <= normalized_bbox[1] < normalized_bbox[3] <= 1000
        )
    ):
        raise ValueError("OCR_LOCATOR_INVALID")
    width, height = page["render"]["width"], page["render"]["height"]
    render_region = [
        normalized_bbox[0] * width / 1000,
        normalized_bbox[1] * height / 1000,
        normalized_bbox[2] * width / 1000,
        normalized_bbox[3] * height / 1000,
    ]
    visible = pymupdf.Rect(page["geometry"]["visible_points"])
    rotated = pymupdf.Rect(
        render_region[0] * visible.width / width,
        render_region[1] * visible.height / height,
        render_region[2] * visible.width / width,
        render_region[3] * visible.height / height,
    )
    unrotated = rotated * pymupdf.Matrix(*page["geometry"]["derotation_matrix"])
    boundary = pymupdf.Rect(page["geometry"]["unrotated_points"])
    clipped = unrotated & boundary
    if clipped.width <= 0 or clipped.height <= 0:
        raise ValueError("OCR_LOCATOR_INVALID")
    return render_region, _box(clipped)


def _distance(first: list[float], second: list[float]) -> float:
    dx = max(first[0] - second[2], second[0] - first[2], 0)
    dy = max(first[1] - second[3], second[1] - first[3], 0)
    return math.hypot(dx, dy)


def _weighted_font_size(samples: list[tuple[float, int]]) -> float:
    """以可見字元數取中位字級，避免單一 emphasized span 主導整行。"""

    samples = sorted(
        (size, weight) for size, weight in samples if size > 0 and weight > 0
    )
    total = sum(weight for _, weight in samples)
    if total == 0:
        return 0
    accumulated = 0
    for size, weight in samples:
        accumulated += weight
        if accumulated * 2 >= total:
            return size
    return samples[-1][0]


def _body_font_size(blocks: list[dict[str, Any]]) -> float:
    """以頁內最多可見文字使用的字級作為 body baseline。"""

    weights: dict[float, int] = {}
    for block in blocks:
        size = round(block["font_size"], 1)
        visible_count = sum(not character.isspace() for character in block["text"])
        if size > 0 and visible_count > 0:
            weights[size] = weights.get(size, 0) + visible_count
    return max(weights, key=lambda size: (weights[size], -size), default=0)


def _native_lines(page: dict[str, Any]) -> list[dict[str, Any]]:
    native = page.get("native_evidence", {}).get("raw_text", {})
    blocks: list[dict[str, Any]] = []
    source_blocks = native.get("blocks", []) if isinstance(native, dict) else []
    for source_index, source_block in enumerate(source_blocks):
        if not isinstance(source_block, dict) or source_block.get("type") != 0:
            continue
        for line in source_block.get("lines", []):
            if not isinstance(line, dict):
                continue
            pieces = []
            font_samples = []
            for span in line.get("spans", []):
                if not isinstance(span, dict):
                    continue
                text = span.get("text")
                if text is None:
                    characters = span.get("chars", [])
                    text = "".join(
                        character.get("c", "")
                        for character in characters
                        if isinstance(character, dict)
                    )
                if isinstance(text, str):
                    pieces.append(text)
                size = span.get("size")
                if type(size) in {int, float} and math.isfinite(size):
                    font_samples.append(
                        (
                            float(size),
                            sum(not character.isspace() for character in text)
                            if isinstance(text, str)
                            else 0,
                        )
                    )
            text = "".join(pieces)
            bbox = line.get("bbox")
            if (
                text.strip()
                and isinstance(bbox, list)
                and len(bbox) == 4
                and all(type(number) in {int, float} for number in bbox)
            ):
                blocks.append(
                    {
                        "type": "text",
                        "text": text,
                        "bbox": bbox,
                        "font_size": _weighted_font_size(font_samples),
                        "source_index": source_index,
                    }
                )
    return blocks


def _native_text_blocks(page: dict[str, Any]) -> list[dict[str, Any]]:
    """保留原生順序，依區塊、換行與版面合併連續文字，不跨欄猜讀序。"""

    blocks = _native_lines(page)
    boundary = pymupdf.Rect(page["geometry"]["unrotated_points"])
    content_blocks = [
        block
        for block in blocks
        if block["bbox"][3] < boundary.y0 + boundary.height * 0.9
    ]
    is_centered_title_page = (
        bool(content_blocks)
        and max(block["font_size"] for block in content_blocks) >= 30
        and all(
            block["bbox"][2] - block["bbox"][0] <= boundary.width * 0.35
            and boundary.x0 + boundary.width * 0.35
            <= (block["bbox"][0] + block["bbox"][2]) / 2
            <= boundary.x0 + boundary.width * 0.65
            for block in content_blocks
        )
    )
    body_font_size = _body_font_size(content_blocks)
    for block in blocks:
        visible_text = "".join(
            character for character in block["text"] if not character.isspace()
        )
        is_heading = (
            not is_centered_title_page
            and body_font_size > 0
            and block["font_size"] - body_font_size >= max(1.5, body_font_size * 0.15)
            and 2 <= len(visible_text) <= 160
            and sum(character.isalnum() for character in visible_text) >= 2
            # 編號章節可能落在頁底、正文接下一頁；不可一律當成頁尾。
            # 無章節編號的大字頁尾仍沿用位置限制，避免把頁碼／出版標誌當標題。
            and (
                block["bbox"][3] < boundary.y0 + boundary.height * 0.9
                or re.match(r"\s*\d+(?:\.\d+)*[.．、)]\s*[^\d\s]", block["text"])
            )
        )
        block["type"] = "title" if is_centered_title_page or is_heading else "text"
    return _group_native_lines(blocks)


def _group_native_lines(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: list[dict[str, Any]] = []
    for block in blocks:
        previous = grouped[-1] if grouped else None
        box = block["bbox"]
        definition_start = "::=" in block["text"]
        if previous is not None:
            last = previous["last_bbox"]
            height = max(last[3] - last[1], box[3] - box[1])
            overlap = min(last[2], box[2]) - max(last[0], box[0])
            new_item = re.match(
                r"^(?:[•▪►●◦‣\uf06e]|[-–]\s|\d+[.)]\s)", block["text"].lstrip()
            )
            wrapped = not re.search(
                r"[.!?。！？:：;；}]\s*$", previous["text"]
            ) and abs(box[0] - last[0]) <= max(24, block["font_size"] * 2)
            # 形式定義的 ::= 後方縮排說明屬於該定義；下一個定義必須另起單位。
            definition_body = (
                previous["definition_indent"] is not None
                and box[0] >= previous["definition_indent"] + block["font_size"] * 0.5
            )
            continuous = (
                (
                    block["source_index"] == previous["source_index"]
                    or wrapped
                    or definition_body
                )
                and not definition_start
                and not new_item
                and block["type"] == previous["type"]
                and abs(block["font_size"] - previous["font_size"]) <= 1
                and box[1] > last[1] + height * 0.3
                and box[1] - last[3] <= height * 0.6
                and overlap > 0
            )
            if continuous:
                # 中文詞可在排版行尾被切開；英文與技術字面值仍保留原換行。
                separator = "" if (
                    re.search(r"[\u3400-\u9fff]$", previous["text"])
                    and re.match(r"[\u3400-\u9fff]", block["text"])
                ) else "\n"
                previous["text"] += separator + block["text"]
                previous["bbox"] = [
                    min(previous["bbox"][0], box[0]),
                    min(previous["bbox"][1], box[1]),
                    max(previous["bbox"][2], box[2]),
                    max(previous["bbox"][3], box[3]),
                ]
                previous["last_bbox"] = box
                previous["source_index"] = block["source_index"]
                continue
        grouped.append(
            {
                **block,
                "last_bbox": box,
                "definition_indent": box[0] if definition_start else None,
            }
        )
    return [{key: block[key] for key in ("type", "text", "bbox")} for block in grouped]


def _native_text_readable(page: dict[str, Any]) -> bool:
    """字元品質只判斷原生文字能否保留，不代表整頁內容完整。"""

    blocks = _native_text_blocks(page)
    text = " ".join(block["text"] for block in blocks)
    visible = [character for character in text if not character.isspace()]
    # surrogate 無法成為有效 Unicode Evidence，交由既有整頁 OCR 讀取可見字形。
    if any(unicodedata.category(character) == "Cs" for character in visible):
        return False
    if len(visible) < 8:
        return False
    bad = sum(
        character == "\ufffd" or unicodedata.category(character) in {"Cc", "Cs", "Co"}
        for character in visible
    )
    meaningful = sum(character.isalnum() for character in visible)
    if bad * 10 > len(visible) or meaningful * 2 < len(visible):
        return False
    return True


def _uncovered_image_regions(page: dict[str, Any]) -> list[list[float]]:
    """找出占實質版面、卻幾乎沒有原生文字覆蓋的圖片；小裝飾不觸發 OCR。"""
    boundary = pymupdf.Rect(page["geometry"]["unrotated_points"])
    blocks = _native_text_blocks(page)
    regions = []
    for image in page["images"]:
        bbox = image.get("bbox") if isinstance(image, dict) else None
        if (
            not isinstance(bbox, list)
            or len(bbox) != 4
            or any(
                type(value) not in {int, float} or not math.isfinite(value)
                for value in bbox
            )
        ):
            continue
        region = pymupdf.Rect(bbox) & boundary
        area = region.get_area()
        if area < boundary.get_area() * 0.01:
            continue
        covered = sum(
            (region & pymupdf.Rect(block["bbox"])).get_area() for block in blocks
        )
        if covered < area * 0.1:
            regions.append(_box(region))
    return regions


def route_page(page: dict[str, Any]) -> str:
    """可讀文字與缺漏圖片分開判斷，標題不能替程式碼截圖通過分流。"""
    return (
        "native_sufficient"
        if _native_text_readable(page) and not _uncovered_image_regions(page)
        else "OCR_needed"
    )


def _native_region(bbox: Any, page: dict[str, Any]) -> tuple[list[float], list[float]]:
    """保留原生區塊的未旋轉 PDF 位置，另算出顯示影像上的像素區域。"""
    if (
        not isinstance(bbox, list)
        or len(bbox) != 4
        or any(
            type(number) not in {int, float} or not math.isfinite(number)
            for number in bbox
        )
    ):
        raise ValueError("OCR_LOCATOR_INVALID")
    region = [float(number) for number in bbox]
    boundary = pymupdf.Rect(page["geometry"]["unrotated_points"])
    clipped = pymupdf.Rect(region) & boundary
    if clipped.width <= 0 or clipped.height <= 0:
        raise ValueError("OCR_LOCATOR_INVALID")
    region = _box(clipped)
    visible = pymupdf.Rect(page["geometry"]["visible_points"])
    rotation_matrix = pymupdf.Matrix(*page["geometry"]["derotation_matrix"])
    if rotation_matrix.invert() != 0:
        raise ValueError("OCR_LOCATOR_INVALID")
    rotated = clipped * rotation_matrix
    width, height = page["render"]["width"], page["render"]["height"]
    render_region = [
        rotated.x0 * width / visible.width,
        rotated.y0 * height / visible.height,
        rotated.x1 * width / visible.width,
        rotated.y1 * height / visible.height,
    ]
    return render_region, region


def build_page_evidence(
    page: dict[str, Any],
    ocr_blocks: Any,
    *,
    input_binding: dict[str, Any],
    produced_at: str,
) -> dict[str, Any]:
    """從 OCR 回應建立同頁 Evidence，混合頁會保留可讀的原生文字。"""
    if not isinstance(ocr_blocks, list):
        raise ValueError("OCR_OUTPUT_INVALID")
    native_blocks = None
    regions = _uncovered_image_regions(page) if _native_text_readable(page) else []
    if regions:
        # 混合頁只補入主要落在缺漏圖片區域的 OCR 文字，並排除和原生文字重複的區塊。
        native_blocks = _native_text_blocks(page)
        selected = []
        native_texts = {" ".join(block["text"].split()) for block in native_blocks}
        for block in ocr_blocks:
            if (
                not isinstance(block, dict)
                or set(block) != {"type", "text", "bbox"}
                or not isinstance(block["text"], str)
            ):
                raise ValueError("OCR_OUTPUT_INVALID")
            if (
                not isinstance(block["type"], str)
                or _OCR_TYPE.fullmatch(block["type"]) is None
            ):
                raise ValueError("OCR_OUTPUT_INVALID")
            # 混合頁要先用有效的座標判定圖片覆蓋，這一步遇到無效座標會拒絕整頁。
            _, bbox = _locator(block["bbox"], page)
            box = pymupdf.Rect(bbox)
            if any(
                (box & pymupdf.Rect(region)).get_area() >= box.get_area() * 0.5
                for region in regions
            ):
                if " ".join(block["text"].split()) not in native_texts:
                    selected.append(block)
        ocr_blocks = selected
    return _build_page_evidence(
        page,
        ocr_blocks,
        input_binding=input_binding,
        produced_at=produced_at,
        route="OCR_needed",
        source="unlimited_ocr",
        native_blocks=native_blocks,
    )


def build_native_page_evidence(
    page: dict[str, Any],
    *,
    input_binding: dict[str, Any],
    produced_at: str,
) -> dict[str, Any]:
    """原生文字足夠時直接建立 Evidence，不啟動 OCR。"""

    if route_page(page) != "native_sufficient":
        raise ValueError("NO_USABLE_EVIDENCE")
    return _build_page_evidence(
        page,
        _native_text_blocks(page),
        input_binding=input_binding,
        produced_at=produced_at,
        route="native_sufficient",
        source="native_text",
    )


def _image_artifact(page, ordinal, image, evidence_blocks):
    bbox = image.get("bbox") if isinstance(image, dict) else None
    if not isinstance(bbox, list) or len(bbox) != 4:
        return None
    try:
        region = [float(number) for number in bbox]
    except (TypeError, ValueError):
        return None
    if any(not math.isfinite(number) for number in region) or not (
        region[0] < region[2] and region[1] < region[3]
    ):
        return None
    captions = [
        block["evidence_id"]
        for block in evidence_blocks
        if block["kind"] == "caption"
        and _distance(region, block["locator"]["region"]) <= CAPTION_DISTANCE_POINTS
    ]
    nearby = []
    for block in evidence_blocks:
        if block["kind"] == "caption":
            continue
        distance = _distance(region, block["locator"]["region"])
        if distance <= NEARBY_EVIDENCE_DISTANCE_POINTS:
            nearby.append((distance, block["reading_order"], block["evidence_id"]))
    nearby.sort()
    return {
        "image_id": _ref(
            "image",
            {
                "page_ref": page["page_ref"],
                "ordinal": ordinal,
                "region": region,
            },
        ),
        "image_hash": image.get("digest"),
        "region": region,
        "caption_evidence_ids": sorted(set(captions)),
        "nearby_evidence_ids": [item[2] for item in nearby],
    }


def _build_page_evidence(
    page: dict[str, Any],
    source_blocks: Any,
    *,
    input_binding: dict[str, Any],
    produced_at: str,
    route: str,
    source: str,
    native_blocks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if (route, source) not in {
        ("native_sufficient", "native_text"),
        ("OCR_needed", "unlimited_ocr"),
    }:
        raise ValueError("PAGE_ROUTE_INVALID")
    if not isinstance(source_blocks, list) or (not source_blocks and not native_blocks):
        raise ValueError("OCR_OUTPUT_INVALID")
    native_evidence = page.get("native_evidence")
    if (
        not isinstance(native_evidence, dict)
        or native_evidence.get("page_number") != page.get("page_number")
        or native_evidence.get("page_ref") != page.get("page_ref")
        or native_evidence.get("material_id") != page.get("material_id")
        or native_evidence.get("material_revision") != page.get("material_revision")
    ):
        raise ValueError("OCR_LOCATOR_INVALID")
    evidence_blocks: list[dict[str, Any]] = []
    has_rejected_block = False
    entries = [(block, source) for block in source_blocks]
    if native_blocks is not None:
        entries.extend((block, "native_text") for block in native_blocks)

        def position(entry):
            block, origin = entry
            bbox = (
                block["bbox"]
                if origin == "native_text"
                else _locator(block["bbox"], page)[1]
            )
            return (bbox[1], bbox[0])

        entries.sort(key=position)
    for reading_order, (block, source) in enumerate(entries):
        # 欄位格式錯誤會使整頁失敗。文字正規化或座標轉換失敗時，先捨棄該區塊，保留可用證據。
        if not isinstance(block, dict) or set(block) != {"type", "text", "bbox"}:
            raise ValueError("OCR_OUTPUT_INVALID")
        ocr_type = block["type"]
        if not isinstance(ocr_type, str) or _OCR_TYPE.fullmatch(ocr_type) is None:
            raise ValueError("OCR_OUTPUT_INVALID")
        if not isinstance(block["text"], str):
            raise ValueError("OCR_OUTPUT_INVALID")
        try:
            text = _normalized_text(block["text"])
            if source == "native_text":
                render_region, region = _native_region(block["bbox"], page)
            else:
                render_region, region = _locator(block["bbox"], page)
        except ValueError:
            has_rejected_block = True
            continue
        block_id = evidence_block_id(page["page_ref"], reading_order, region)
        kind = _kind(ocr_type)
        identity = {
            "page_ref": page["page_ref"],
            "block_id": block_id,
            "kind": kind,
            "source": source,
            "text": text,
            "reading_order": reading_order,
            "region": region,
        }
        evidence_blocks.append(
            {
                "evidence_id": _ref("evidence", identity),
                "block_id": block_id,
                "ocr_type": ocr_type,
                "kind": kind,
                "text": text,
                "reading_order": reading_order,
                "locator": {
                    "page": page["page_number"],
                    "block_id": block_id,
                    "region": region,
                },
                "render_region": render_region,
                "source": source,
            }
        )
    if not evidence_blocks:
        raise ValueError("NO_USABLE_EVIDENCE")
    image_artifacts: list[dict[str, Any]] = []
    has_rejected_image = False
    for ordinal, image in enumerate(page["images"]):
        image_artifact = _image_artifact(page, ordinal, image, evidence_blocks)
        if image_artifact is None:
            has_rejected_image = True
        else:
            image_artifacts.append(image_artifact)
    reasons = ["PAGE_CONTENT_REVIEW_REQUIRED"]
    if native_blocks is not None and not any(
        block["source"] == "unlimited_ocr" for block in evidence_blocks
    ):
        reasons.append("IMAGE_TEXT_NOT_RECOVERED")
    if has_rejected_block or has_rejected_image:
        reasons.append("OCR_OUTPUT_INVALID")
    artifact = {
        "schema": PAGE_SCHEMA,
        "material_id": page["material_id"],
        "material_revision": page["material_revision"],
        "page_ref": page["page_ref"],
        "page_number": page["page_number"],
        "geometry": page["geometry"],
        "coordinate_space": "unrotated_pdf_points",
        "native_evidence_ref": page["native_evidence_ref"],
        "route": route,
        "render": page["render"],
        "evidence_blocks": evidence_blocks,
        "images": image_artifacts,
        "input_binding": input_binding,
        "processing_policy": PROCESSING_POLICY,
        "normalizer_policy": NORMALIZER_POLICY,
        "produced_at": produced_at,
        "processing": (
            "partial"
            if has_rejected_block
            or has_rejected_image
            or "IMAGE_TEXT_NOT_RECOVERED" in reasons
            else "succeeded"
        ),
        "quality": "needs_review",
        "decision": "review",
        "reason_codes": reasons,
    }
    artifact["page_evidence_id"] = _ref("page-evidence", artifact)
    if len(canonical_bytes(artifact)) > MAX_PAGE_ARTIFACT_BYTES:
        raise ValueError("PROTOCOL_LIMIT_EXCEEDED")
    return artifact
