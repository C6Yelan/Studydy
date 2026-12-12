"""在隔離的子程序中轉檔，全程不存取產品資料庫或模型。

- validate 檢查來源格式，拒絕加密文件與含巨集的 Office 檔案。
- main 將 PDF、Word、PowerPoint、純文字和 Markdown 統一輸出為 PDF。依來源格式記錄原檔的頁碼、段落、投影片或行號。
關係：converter.convert 在沙箱中呼叫本腳本，轉檔常數來自 contract.py。
處理 docx 和 pptx 時，converter 先在可連網的沙箱用 --prepare-office 嘗試下載並嵌入公開的外連圖片。失敗的圖片會略過，接著在斷網沙箱轉檔。
流程位置：converter 傳入文件 → 本腳本在沙箱內轉檔 → converter 讀回 PDF 與來源對照。
用法：renderer.py <來源檔> <輸出目錄> <MIME> [--prepare-office]
"""

from collections import Counter
import hashlib
import html
from html.parser import HTMLParser
from http.client import HTTPConnection, HTTPException
import ipaddress
import json
import mimetypes
from pathlib import Path, PurePosixPath
import posixpath
import re
import socket
import ssl
import subprocess
import sys
import time
import unicodedata
from urllib.parse import urljoin, urlsplit
import zipfile
from xml.dom import minidom
import xml.etree.ElementTree as ET

from markdown_it import MarkdownIt
import olefile
import pymupdf

from document_normalization.contract import (
    A4_SIZE,
    DOCUMENT_ERRORS,
    MAPPING_JSON,
    MAPPING_SCHEMA,
    MAX_FILE_BYTES,
    MIME,
    NORMALIZED_PDF,
    SOFFICE_PATH,
    TEXT_BOX,
)


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
_STORY_CSS = (
    "body {font-family:sans-serif;font-size:11pt;} "
    "p {margin:0 0 6pt;} "
    ".plain p {white-space:pre-wrap;font-family:monospace;} "
    "pre {white-space:pre-wrap;} "
    "td,th {border:1px solid #aaa;padding:4pt;}"
)
_ACTIVE_PARTS = {
    "vba",
    "macros",
    "objectpool",
    "activex",
    "encryptedpackage",
    "encryptioninfo",
    "encryptedsummary",
}
_ACTIVE_CONTENT_TYPES = (b"macroenabled", b"vbaproject", b"activex", b"oleobject")
_OFFICE_EXPORT_OPTIONS = (
    "ExportHiddenSlides",
    "ExportNotes",
    "ExportNotesPages",
    "ExportOnlyNotesPages",
    "ExportFormFields",
)


def wrap_text(line):
    parts = []
    current = ""
    width = 0
    # PDF 軟換行保留指令、單字與數字，避免回讀後變成不同字面值。
    for token in re.findall(r"\\(?:[A-Za-z]{1,71}|.)|[A-Za-z0-9_.'’\-]{1,72}|.", line):
        advance = sum(2 if unicodedata.east_asian_width(char) in ("W", "F") else 1 for char in token)
        if width + advance > 72:
            parts.append(current)
            current = ""
            width = 0
        current += token
        width += advance
    return [*parts, current]


def validate(source):
    """拒絕損毀、加密及主動內容；外部關聯不阻擋轉檔。"""
    if source.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("MATERIAL_TOO_LARGE")

    extension = source.suffix.lower()
    if extension == ".pdf":
        try:
            with pymupdf.open(source) as document:
                if (
                    not document.is_pdf
                    or document.needs_pass
                    or not document.page_count
                ):
                    raise ValueError("PDF_UNUSABLE")
        except pymupdf.FileDataError:
            raise ValueError("PDF_DAMAGED") from None

    elif extension in (".doc", ".ppt"):
        try:
            if not olefile.isOleFile(source):
                raise ValueError("OFFICE_INVALID_PACKAGE")
            with olefile.OleFileIO(
                source, raise_defects=olefile.DEFECT_INCORRECT
            ) as compound:
                parts = {
                    part.casefold()
                    for path in compound.listdir(streams=True, storages=True)
                    for part in path
                }
                if any(
                    part in _ACTIVE_PARTS or part.startswith("_vba_project")
                    for part in parts
                ):
                    raise ValueError("OFFICE_ACTIVE_OR_ENCRYPTED")
                required = (
                    "WordDocument" if extension == ".doc" else "PowerPoint Document"
                )
                if not compound.exists(required):
                    raise ValueError("OFFICE_TYPE_MISMATCH")
        except OSError:
            raise ValueError("OFFICE_INVALID_PACKAGE") from None

    elif extension in (".docx", ".pptx"):
        try:
            with zipfile.ZipFile(source) as archive:
                for entry in archive.infolist():
                    # Office 文件是 ZIP 封裝。交給轉檔工具前，先拒絕可能指向封裝外的路徑及加密、含主動內容的項目。
                    entry_path = PurePosixPath(entry.filename)
                    if (
                        entry_path.is_absolute()
                        or ".." in entry_path.parts
                        or "\\" in entry.filename
                    ):
                        raise ValueError("ZIP_PATH")
                    if (
                        entry.flag_bits & 1
                        or "vbaproject" in entry.filename.lower()
                        or "/embeddings/" in entry.filename.lower()
                        or "/activex/" in entry.filename.lower()
                    ):
                        raise ValueError("OFFICE_ACTIVE_OR_ENCRYPTED")
                if "[Content_Types].xml" not in archive.namelist():
                    raise ValueError("OFFICE_INVALID_PACKAGE")
                content_types = archive.read("[Content_Types].xml").lower()
                if any(marker in content_types for marker in _ACTIVE_CONTENT_TYPES):
                    raise ValueError("OFFICE_ACTIVE_OR_ENCRYPTED")
                main_part = (
                    "word/document.xml"
                    if extension == ".docx"
                    else "ppt/presentation.xml"
                )
                if main_part not in archive.namelist():
                    raise ValueError("OFFICE_TYPE_MISMATCH")
        except zipfile.BadZipFile:
            raise ValueError("OFFICE_INVALID_PACKAGE") from None

    elif extension in (".txt", ".md"):
        try:
            source.read_text(encoding="utf-8-sig")
        except UnicodeError:
            raise ValueError("UTF8_REQUIRED") from None

    else:
        raise ValueError("UNSUPPORTED_MEDIA_TYPE")


def _image_resource(url, *, limit, deadline):
    """逐次確認目的地是公開 IP，並直接連到已核對的位址。只回傳符合時間與大小限制的圖片，且不讀取代理設定。"""
    # 包含轉址在內最多嘗試五個目的地，每次都重新確認只連公開 IP，避免教材網址存取內網服務。
    for _ in range(5):
        parsed = urlsplit(url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or any(ord(char) < 33 for char in url)
        ):
            raise ValueError
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        addresses = socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)
        if not addresses or any(
            not ipaddress.ip_address(address[4][0]).is_global for address in addresses
        ):
            raise ValueError
        connection = HTTPConnection(parsed.hostname, port=port)
        response = None
        try:
            for index, address in enumerate(addresses):
                timeout = min(3, deadline - time.monotonic())
                if timeout <= 0:
                    raise TimeoutError
                raw = socket.socket(address[0], address[1], address[2])
                try:
                    raw.settimeout(timeout)
                    # 不再次依 hostname 解析，避免核對與真正連線之間換成內網位址。
                    raw.connect(address[4])
                    connection.sock = (
                        ssl.create_default_context().wrap_socket(raw, server_hostname=parsed.hostname)
                        if parsed.scheme == "https" else raw
                    )
                    break
                except OSError:
                    raw.close()
                    if index == len(addresses) - 1:
                        raise
            connection.request(
                "GET",
                (parsed.path or "/") + ("?" + parsed.query if parsed.query else ""),
                headers={"Accept-Encoding": "identity"},
            )
            response = connection.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                location = response.getheader("Location")
                if not location:
                    raise ValueError
                url = urljoin(url, location)
                continue
            media_type = response.headers.get_content_type()
            if response.status != 200 or not media_type.startswith("image/"):
                raise ValueError
            # 分塊讀取並檢查剩餘時間與容量，避免單張圖片耗盡整份文件的下載額度。
            blob = bytearray()
            while True:
                if time.monotonic() >= deadline:
                    raise TimeoutError
                chunk = response.read1(min(65536, limit + 1 - len(blob)))
                if not chunk:
                    break
                blob.extend(chunk)
                if len(blob) > limit:
                    raise ValueError
            if not blob:
                raise ValueError
            return bytes(blob), media_type
        finally:
            if response is not None:
                response.close()
            connection.close()
    raise ValueError


def office_resources(source, target):
    """只修改轉檔副本：超連結保留，外部素材取得後內嵌，失敗就略過。"""
    deadline = time.monotonic() + 15
    remaining = 40 * 1024 * 1024
    linked_images = {}
    with (
        zipfile.ZipFile(source) as original,
        zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as prepared,
    ):
        content_types = ET.fromstring(original.read("[Content_Types].xml"))
        namespace = "http://schemas.openxmlformats.org/package/2006/content-types"
        # 先處理關聯，再把原本的外連圖片引用改成內嵌引用。
        for entry in sorted(
            original.infolist(), key=lambda item: not item.filename.endswith(".rels")
        ):
            if entry.filename == "[Content_Types].xml":
                continue
            data = original.read(entry)
            if entry.filename.endswith(".rels"):
                relationships = ET.fromstring(data)
                for relation in list(relationships):
                    if relation.get("TargetMode") != "External" or relation.get(
                        "Type", ""
                    ).endswith("/hyperlink"):
                        continue
                    url = relation.get("Target", "")
                    # 下載外部圖片：共用整份文件的時間與容量額度，取不到的素材略過，讓其餘內容仍可轉檔。
                    try:
                        if (
                            deadline <= time.monotonic()
                            or remaining <= 0
                            or not relation.get("Type", "").endswith("/image")
                        ):
                            raise ValueError
                        blob, media_type = _image_resource(
                            url, limit=min(10 * 1024 * 1024, remaining), deadline=deadline
                        )
                    except (OSError, ValueError, HTTPException):
                        relationships.remove(relation)
                        continue
                    remaining -= len(blob)
                    suffix = mimetypes.guess_extension(media_type) or ".bin"
                    part = (
                        "studydy-external/" + hashlib.sha256(blob).hexdigest() + suffix
                    )
                    if (
                        part not in prepared.namelist()
                        and part not in original.namelist()
                    ):
                        prepared.writestr(part, blob)
                        ET.SubElement(
                            content_types,
                            f"{{{namespace}}}Override",
                            {
                                "PartName": "/" + part,
                                "ContentType": media_type,
                            },
                        )
                    # 改寫關聯檔：將下載成功的圖片指向封裝內的副本，記下稍後要更新的引用。
                    # 關聯路徑以所屬文件元件的位置為基準。
                    owner = PurePosixPath(entry.filename).parent.parent.as_posix()
                    relation.set("Target", posixpath.relpath(part, owner))
                    relation.attrib.pop("TargetMode")
                    if relation.get("Type", "").endswith("/image"):
                        owner_part = posixpath.join(
                            owner,
                            PurePosixPath(entry.filename).name.removesuffix(".rels"),
                        )
                        linked_images.setdefault(owner_part, set()).add(
                            relation.get("Id")
                        )
                ET.register_namespace(
                    "", "http://schemas.openxmlformats.org/package/2006/relationships"
                )
                data = ET.tostring(
                    relationships, encoding="utf-8", xml_declaration=True
                )
            elif entry.filename in linked_images:
                # 改寫圖片引用：將已內嵌圖片的外連屬性改為內嵌屬性，讓斷網轉檔時也能顯示。
                # 用 DOM 保留原有的 XML 命名空間宣告，包括 mc:Ignorable 引用的前綴。
                tree = minidom.parseString(data)
                relationship_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
                for blip in tree.getElementsByTagNameNS(
                    "http://schemas.openxmlformats.org/drawingml/2006/main", "blip"
                ):
                    link = blip.getAttributeNodeNS(relationship_ns, "link")
                    if link is not None and link.value in linked_images[entry.filename]:
                        identity, prefix = link.value, link.prefix
                        blip.removeAttributeNS(relationship_ns, "link")
                        blip.setAttributeNS(
                            relationship_ns, prefix + ":embed", identity
                        )
                data = tree.toxml(encoding="utf-8")
                tree.unlink()
            prepared.writestr(entry, data)
        ET.register_namespace("", namespace)
        prepared.writestr(
            "[Content_Types].xml",
            ET.tostring(content_types, encoding="utf-8", xml_declaration=True),
        )
    return target


def text_html(source):
    """建立可繪製的文字，並保留原始行或 Markdown 區塊位置。"""
    text = source.read_text(encoding="utf-8-sig")
    anchors = {}
    if source.suffix == ".txt":
        elements = []
        for number, line in enumerate(text.splitlines(), 1):
            key = f"line-{number}"
            anchors[key] = {"line_start": number, "line_end": number}
            content = (
                "<br/>".join(
                    html.escape(part) for part in wrap_text(line.expandtabs(4))
                )
                or "&#160;"
            )
            elements.append(f'<p id="{key}">{content}</p>')
        return '<div class="plain">' + "".join(elements) + "</div>", anchors

    parser = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table")
    tokens = parser.parse(text)
    for number, token in enumerate(tokens):
        if token.map and token.type not in ["inline"]:
            key = f"block-{number}"
            anchors[key] = {"line_start": token.map[0] + 1, "line_end": token.map[1]}
            token.attrSet("id", key)
        if token.children:
            for child in token.children:
                if child.type == "image":
                    child.type = "text"
                    child.tag = ""
                    child.content = "[圖片未載入]"
                    child.children = None
                    child.attrs = {}
                elif child.type in ["link_open", "link_close"]:
                    child.tag = "span"
                    child.attrs = {}

    # 程式碼區塊的預設輸出會丟掉 token 屬性，因此在這裡補上來源區塊 ID。
    fence = parser.renderer.rules["fence"]

    def fenced(tokens, index, options, environment):
        rendered = fence(tokens, index, options, environment)
        block_id = tokens[index].attrGet("id")
        return rendered.replace("<pre>", f'<pre id="{block_id}">', 1)

    parser.renderer.rules["fence"] = fenced
    return parser.renderer.render(tokens, parser.options, {}), anchors


class _ResourceFreeHTML(HTMLParser):
    def handle_starttag(self, tag, attrs):
        if tag in ("img", "script") or any(
            name in ("href", "src") for name, _ in attrs
        ):
            raise ValueError("UNSAFE_RENDER_HTML")


def story_pdf(source, target):
    """將安全文字排成 PDF，記下原始區塊落在哪一頁與區域。"""
    markup, anchors = text_html(source)
    # 檢查實際標籤／屬性；教材中已跳脫的 href=、src= 範例只是文字。
    guard = _ResourceFreeHTML()
    guard.feed(markup)
    guard.close()

    story = pymupdf.Story(markup, user_css=_STORY_CSS)
    page_records = []
    writer = pymupdf.DocumentWriter(str(target))
    try:
        page = 0
        while True:
            page += 1
            device = writer.begin_page(pymupdf.Rect(0, 0, *A4_SIZE))
            more, _ = story.place(pymupdf.Rect(*TEXT_BOX))
            records = []

            def position(item):
                if item.id in anchors and item.open_close & 1:
                    records.append(
                        {
                            "normalized_page": page,
                            "region": list(item.rect),
                            "origin_locator": anchors[item.id],
                            "accuracy": "exact",
                            "anchor": item.id,
                        }
                    )

            story.element_positions(position)
            page_records.append(records)
            story.draw(device)
            writer.end_page()
            if not more:
                break
    finally:
        writer.close()

    # Story 只在段落起始頁回報位置。續頁第一個新段落之前的文字仍屬於上一段。
    records = []
    with pymupdf.open(target) as document:
        for number, starts in enumerate(page_records, 1):
            top = min((item["region"][1] for item in starts), default=TEXT_BOX[3])
            if records and top > TEXT_BOX[1]:
                continuation = pymupdf.Rect()
                for x0, y0, x1, y1, *_ in document[number - 1].get_text("words"):
                    if (y0 + y1) / 2 < top:
                        continuation.include_rect((x0, y0, x1, y1))
                if not continuation.is_empty:
                    records.append(
                        {
                            **records[-1],
                            "normalized_page": number,
                            "region": list(continuation),
                        }
                    )
            records.extend(starts)
    return records


def docx_mapping(source, document):
    """只有段落文字在 PDF 中唯一命中時，才標記精確來源位置。"""
    with zipfile.ZipFile(source) as archive:
        tree = ET.fromstring(archive.read("word/document.xml"))
    texts = ["".join(paragraph.itertext()) for paragraph in tree.iter(f"{{{W}}}p")]
    counts = Counter(texts)
    records = []
    for number, text in enumerate(texts, 1):
        hits = (
            [
                {"normalized_page": page_number + 1, "region": list(region)}
                for page_number, page in enumerate(document)
                for region in page.search_for(text)
            ]
            if text
            else []
        )
        # 原文段落與 PDF 中的位置都必須唯一，才可把命中位置當作精確來源。
        if counts[text] == 1 and len(hits) == 1:
            status = "exact"
            reason = "unique_text_match"
        elif hits:
            status = "ambiguous"
            reason = "repeated_or_split_text"
        else:
            status = "unavailable"
            reason = "no_exact_text_match"
        records.append(
            {
                "origin_locator": {
                    "document_part": "word/document.xml",
                    "paragraph": number,
                },
                "accuracy": status,
                "reason": reason,
                "candidates": hits,
            }
        )
    return records


def pptx_mapping(source, document):
    """只對可見投影片建立頁碼對照，拒絕轉檔後頁數不符。"""
    with zipfile.ZipFile(source) as archive:
        tree = ET.fromstring(archive.read("ppt/presentation.xml"))
        relationships = {
            item.get("Id"): item.get("Target")
            for item in ET.fromstring(archive.read("ppt/_rels/presentation.xml.rels"))
        }
        slides = []
        for number, item in enumerate(tree.find(f"{{{P}}}sldIdLst"), 1):
            relationship_id = item.get(
                "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
            )
            target = relationships[relationship_id]
            root = ET.fromstring(archive.read("ppt/" + target))
            slides.append(
                {
                    "original_slide_number": number,
                    "slide_id": item.get("id"),
                    "hidden": root.get("show") == "0",
                }
            )
    visible = [slide for slide in slides if not slide["hidden"]]
    if len(visible) != len(document):
        raise ValueError("SLIDE_PAGE_COUNT_MISMATCH")
    return [
        {"normalized_page": number + 1, "origin_locator": slide, "accuracy": "exact"}
        for number, slide in enumerate(visible)
    ]


def main():
    source = Path(sys.argv[1])
    output = Path(sys.argv[2])
    media_type = sys.argv[3]
    if source.suffix not in MIME or MIME[source.suffix] != media_type:
        raise ValueError("UNSUPPORTED_MEDIA_TYPE")

    validate(source)
    if len(sys.argv) == 5 and sys.argv[4] == "--prepare-office":
        office_resources(source, output / ("render" + source.suffix))
        return
    target = output / NORMALIZED_PDF
    extension = source.suffix
    if extension == ".pdf":
        target.write_bytes(source.read_bytes())
    elif extension in (".docx", ".pptx", ".doc", ".ppt"):
        render_source = (
            output / ("render" + extension)
            if extension in (".docx", ".pptx")
            else source
        )
        options = {
            key: {"type": "boolean", "value": "false"} for key in _OFFICE_EXPORT_OPTIONS
        }
        export = (
            "impress_pdf_Export"
            if extension in (".pptx", ".ppt")
            else "writer_pdf_Export"
        )
        # 獨立 profile 無可信任文件目錄，最高巨集安全層級不執行文件巨集。
        profile = Path("/tmp/profile/user")
        profile.mkdir(parents=True, exist_ok=True)
        (profile / "registrymodifications.xcu").write_text(
            '<oor:items xmlns:oor="http://openoffice.org/2001/registry">'
            '<item oor:path="/org.openoffice.Office.Common/Security/Scripting">'
            '<prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value>'
            "</prop></item></oor:items>"
        )
        completed = subprocess.run(
            [
                SOFFICE_PATH,
                "-env:UserInstallation=file:///tmp/profile",
                "--headless",
                "--nologo",
                "--nodefault",
                "--norestore",
                "--convert-to",
                "pdf:" + export + ":" + json.dumps(options),
                "--outdir",
                str(output),
                str(render_source),
            ],
            capture_output=True,
        )
        generated = output / (render_source.stem + ".pdf")
        if completed.returncode or not generated.is_file():
            raise ValueError("NORMALIZATION_FAILED")
        generated.rename(target)
    else:
        records = story_pdf(source, target)

    validate(target)
    with pymupdf.open(target) as document:
        if extension == ".pdf":
            records = [
                {
                    "normalized_page": number + 1,
                    "origin_locator": {"original_page": number + 1},
                    "accuracy": "exact",
                }
                for number in range(len(document))
            ]
        elif extension == ".docx":
            records = docx_mapping(source, document)
        elif extension == ".pptx":
            records = pptx_mapping(source, document)
        elif extension in (".doc", ".ppt"):
            # DOC／PPT 僅提供轉換後 PDF 頁碼與原檔下載。
            records = []
        mapping = {
            "schema": MAPPING_SCHEMA,
            "format": extension[1:],
            "page_count": len(document),
            "records": records,
            "quality_notice": "PDF 優先；自動轉換品質不保證。",
        }
    (output / MAPPING_JSON).write_text(
        json.dumps(mapping, ensure_ascii=False, separators=(",", ":"))
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(str(error) if str(error) in DOCUMENT_ERRORS else "NORMALIZATION_FAILED")
        raise SystemExit(1)
