"""啟動沙箱將來源轉成 PDF，並核對沙箱傳回的 PDF 與來源對照。

- conversion_policy、media_policy 依目前的環境計算轉換政策。建立工作時保存政策，轉檔時重新計算並比對。
- convert 核對文件格式，呼叫 renderer.py 轉檔，再檢查輸出大小。
- media_step 執行 media.py，供圖片轉檔、音訊處理與逐字稿排版使用。
關係：runtime/sources/source_normalization.py、runtime/sources/media_sources.py 與 api/app.py 使用這個主程式端入口。
轉檔常數來自 contract.py。
流程位置：使用者上傳教材 → runtime/sources/source_normalization.py 排入背景工作 → 正規化（本模組）→ pdf_evidence 擷取 PDF 原生文字或執行 OCR，建立 Evidence → 語意分析。
修改時要注意：若變更參與比對的轉換政策欄位或規則，已排隊的工作會以 NORMALIZER_VERSION_MISMATCH 失敗。
"""

from __future__ import annotations

import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path
import signal
import shutil
import subprocess
import tempfile
import sys
import sysconfig

from document_normalization.contract import (
    A4_SIZE,
    DOCUMENT_ERRORS,
    MAPPING_JSON,
    MAX_FILE_BYTES,
    MAX_IMAGES,
    MAX_MEDIA_SECONDS,
    MEDIA_ERRORS,
    MIME,
    NORMALIZED_PDF,
    SEGMENT_SECONDS,
    SOFFICE_PATH,
)


_SANDBOX_PYTHON_NAME = "python3.12"
_SANDBOX_PYTHON = f"/runtime/bin/{_SANDBOX_PYTHON_NAME}"
_SANDBOX_CONTRACT = Path(__file__).with_name("contract.py")

# 圖片組在瀏覽器依順序打包成 0001.png… 的 ZIP，原檔即此壓縮檔。
IMAGE_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
IMAGE_SET_MIME = "application/zip"
AUDIO_MIME = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav"}
VIDEO_MIME = {".mp4": "video/mp4"}
# 影片只保存抽出的音軌，原影片不進 artifact store。
VIDEO_AUDIO_MIME = "audio/mp4"
YOUTUBE_MIME = "application/vnd.studydy.youtube+json"
MAX_AUDIO_BYTES = 300 * 1024 * 1024
MAX_VIDEO_BYTES = 2 * 1024 * 1024 * 1024
MEDIA_POLICY = {
    "schema": "normalization-policy/v1",
    "kind": "media",
    "version": 1,
    "max_images": MAX_IMAGES,
    "image_page_points": A4_SIZE[1],  # 圖片頁的長邊取 A4 紙張高度，約 842 pt。
    "max_media_seconds": MAX_MEDIA_SECONDS,
    "segment_seconds": SEGMENT_SECONDS,  # 逐字稿依每句開始時間分頁，每頁約 120 秒。
    # stt 記錄語音辨識引擎、模型與輸出逐字稿的格式版本。
    "stt": "faster-whisper:large-v3-turbo;media-transcript/v1",
    # 只採用上傳者提供的字幕，依序選繁體中文、簡體中文、原文。
    "youtube_subtitles": "uploader-only;zh-Hant>zh-Hans>original",
}
POLICY = {
    "schema": "normalization-policy/v1",
    "version": 4,
    "max_file_bytes": MAX_FILE_BYTES,
    "visible_slides_only": True,  # 只轉可見投影片。
    "notes": False,  # PDF 不收錄講者備忘稿。
    "remote_resources": "public-images-best-effort",  # 嘗試下載 Office 文件外連的公開圖片，失敗就略過該圖片。
    "text_columns": 72,  # 純文字以 72 個半形字元的寬度折行，寬字元占兩格。
}


class NormalizationError(RuntimeError):
    pass


def normalizer_available():
    """檢查 prlimit、bwrap、fc-list 與 LibreOffice 是否已安裝。"""
    return (
        all(shutil.which(tool) for tool in ("prlimit", "bwrap", "fc-list"))
        and Path(SOFFICE_PATH).is_file()
    )


def media_available():
    """媒體與圖片只需沙箱與 PyAV，不需要 LibreOffice。"""
    try:
        import av  # noqa: F401
    except ImportError:
        return False
    return all(shutil.which(tool) for tool in ("prlimit", "bwrap"))


def is_media(media_type):
    return media_type in (
        IMAGE_SET_MIME,
        YOUTUBE_MIME,
        *AUDIO_MIME.values(),
        *VIDEO_MIME.values(),
    )


def media_policy():
    """依目前環境計算圖片組、音訊、影片與 YouTube 的轉換政策。文件政策由 conversion_policy 計算。"""
    if not media_available():
        raise NormalizationError("NORMALIZER_UNAVAILABLE")
    import av
    import pymupdf
    import yt_dlp

    # 部署時鎖定套件版本，建立媒體政策時記錄實際載入的版本。
    return {
        **MEDIA_POLICY,
        "av": av.__version__,
        "pymupdf": pymupdf.VersionBind,
        "yt_dlp": yt_dlp.version.__version__,
    }


def conversion_policy():
    """依目前的工具版本和中文字型清單檢查碼計算文件轉換政策。"""
    if not normalizer_available():
        raise NormalizationError("NORMALIZER_UNAVAILABLE")
    import markdown_it
    import olefile
    import pymupdf

    office_version = subprocess.check_output(
        [SOFFICE_PATH, "--version"], text=True
    ).split()[1]
    fonts = subprocess.check_output(
        ["fc-list", ":lang=zh", "file", "family"], text=True
    )
    font_lines = "\n".join(sorted(fonts.splitlines()))
    return {
        **POLICY,
        "olefile": olefile.__version__,
        "libreoffice": office_version,
        "pymupdf": pymupdf.VersionBind,
        "markdown_it": markdown_it.__version__,
        # 排序後以支援中文的字型路徑與家族名稱計算檢查碼，讓政策能反映字型清單的變動。
        "fonts_sha256": hashlib.sha256(font_lines.encode()).hexdigest(),
    }


def convert(
    data: bytes,
    extension: str,
    media_type: str,
    policy: dict,
    *,
    cancellation_check=None,
) -> tuple[bytes, dict]:
    """依目前的轉換政策產生 PDF，並在對照表記錄原檔與 PDF 的檢查碼。"""
    # Dockerfile 鎖定部署環境。工作排隊後若工具、字型或規則已變，就停止轉檔，以免產出不同的 PDF。
    if policy != conversion_policy():
        raise NormalizationError("NORMALIZER_VERSION_MISMATCH")
    if extension not in MIME or MIME[extension] != media_type:
        raise NormalizationError("UNSUPPORTED_MEDIA_TYPE")

    if cancellation_check:
        cancellation_check()

    with tempfile.TemporaryDirectory(prefix="studydy-normalize-") as temporary:
        root = Path(temporary)
        source = root / "input"
        output = root / "output"
        source.mkdir()
        output.mkdir()
        (source / ("source" + extension)).write_bytes(data)
        command = _sandbox_command(
            [("--ro-bind", str(source), "/input")], output, MAX_FILE_BYTES
        )
        renderer = [
            _SANDBOX_PYTHON,
            "/renderer.py",
            "/input/source" + extension,
            "/output",
            media_type,
        ]
        # 只讓受控圖片下載階段連網；實際 Office 及 PDF 解析始終在斷網沙箱。
        for prepare in (True, False) if extension in (".docx", ".pptx") else (False,):
            network = (
                [
                    "--share-net",
                    "--ro-bind", "/etc/resolv.conf", "/etc/resolv.conf",
                    "--ro-bind", "/etc/ssl", "/etc/ssl",
                ]
                if prepare else []
            )
            _run_sandbox(
                command + network + renderer + (["--prepare-office"] if prepare else []),
                cancellation_check,
                DOCUMENT_ERRORS,
                "NORMALIZATION_FAILED",
            )

        return _normalized_output(
            output, hashlib.sha256(data).hexdigest(), check_page_records=False
        )


def _sandbox_command(binds, output, fsize, script="renderer.py"):
    """讓子程序唯讀存取所需的執行環境與系統資源。只有輸出目錄可寫，環境變數另行設定。"""
    # 虛擬環境的 Python 是符號連結，因此要掛載基底直譯器和套件目錄。
    base = Path(sys.base_prefix)
    site = Path(sysconfig.get_path("purelib"))
    if not site.is_dir():
        raise NormalizationError("NORMALIZER_UNAVAILABLE")
    # 限制記憶體、檔案大小、開檔數與程序數，避免單份教材耗盡主機資源。
    return [
        # 交由 prlimit 套用限制，避免背景執行緒 fork 後在子程序執行 Python。
        "prlimit",
        f"--as={2 * 1024**3}",
        f"--fsize={fsize}",
        "--nofile=128",
        "--nproc=1024",
        "--",
        "bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--cap-drop", "ALL",
        "--ro-bind", "/usr", "/usr",
        "--symlink", "usr/bin", "/bin",
        "--symlink", "usr/lib", "/lib",
        "--symlink", "usr/lib64", "/lib64",
        "--ro-bind", "/etc/fonts", "/etc/fonts",
        "--ro-bind-try", "/etc/libreoffice", "/etc/libreoffice",
        "--ro-bind", "/etc/ld.so.cache", "/etc/ld.so.cache",
        "--proc", "/proc",
        "--dev", "/dev",
        "--tmpfs", "/tmp",
        "--ro-bind", str(base), "/runtime",
        "--ro-bind", str(site), f"/runtime/lib/{_SANDBOX_PYTHON_NAME}/site-packages",
        "--ro-bind", str(Path(__file__).with_name(script)), "/" + script,
        "--ro-bind", str(_SANDBOX_CONTRACT), "/document_normalization/contract.py",
        *[item for bind in binds for item in bind],
        "--bind", str(output), "/output",
        "--clearenv",
        "--setenv", "HOME", "/tmp",
        "--setenv", "PATH", "/usr/bin",
        "--setenv", "LANG", "C.UTF-8",
        "--setenv", "SAL_USE_VCLPLUGIN", "svp",
        # 避免 LibreOffice 依主機 CPU 數開大量工作執行緒，耗盡 2 GiB 位址空間。
        "--setenv", "MAX_CONCURRENCY", "2",
        "--setenv", "XDG_CACHE_HOME", "/tmp/cache",
    ]


def _run_sandbox(command, cancellation_check, safe_errors, fallback):
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        # 每等候 0.5 秒就重新檢查取消要求，長時間轉檔也能中斷。
        while True:
            if cancellation_check:
                cancellation_check()
            try:
                stdout, _ = process.communicate(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                continue
    except BaseException:
        # 一起終止沙箱和它啟動的轉檔程序，避免工作取消後仍繼續寫入。
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise
    if process.returncode:
        # 沙箱的輸出可能含有文件內容或工具診斷，只將清單內的錯誤碼交給呼叫端。
        reason = stdout.decode(errors="replace").strip()
        raise NormalizationError(reason if reason in safe_errors else fallback)


@contextmanager
def media_step(command, source_path, *, work_dir=None, cancellation_check=None):
    """在斷網沙箱執行 media.py，交回只含輸出檔的暫存目錄。離開時刪除目錄。

    影片可達 2 GiB，因此直接唯讀掛載輸入檔。大型暫存檔放在呼叫端指定的磁碟。
    """
    if not media_available():
        raise NormalizationError("NORMALIZER_UNAVAILABLE")
    source_path = Path(source_path)
    with tempfile.TemporaryDirectory(
        prefix="studydy-media-", dir=work_dir
    ) as temporary:
        output = Path(temporary) / "output"
        output.mkdir()
        target = "/input/source" + source_path.suffix.lower()
        command_line = _sandbox_command(
            [("--ro-bind", str(source_path), target)],
            output,
            MAX_AUDIO_BYTES,
            "media.py",
        ) + [_SANDBOX_PYTHON, "/media.py", command, target, "/output"]
        _run_sandbox(
            command_line, cancellation_check, MEDIA_ERRORS, "MEDIA_PROCESSING_FAILED"
        )
        yield output


def _normalized_output(output, original_sha256, *, check_page_records=True):
    try:
        pdf = (output / NORMALIZED_PDF).read_bytes()
        mapping = json.loads((output / MAPPING_JSON).read_text())
        if (
            not pdf
            or len(pdf) > MAX_FILE_BYTES
            or (check_page_records and mapping["page_count"] != len(mapping["records"]))
        ):
            raise ValueError
        # 以沙箱外取得的原檔檢查碼和實際讀回的 PDF 寫入對照表，讓下游能核對所用檔案。
        mapping["original_sha256"] = original_sha256
        mapping["normalized_sha256"] = hashlib.sha256(pdf).hexdigest()
    except (OSError, KeyError, ValueError, TypeError):
        raise NormalizationError("NORMALIZATION_FAILED") from None
    return pdf, mapping


def _without_ytdlp(policy):
    return {key: value for key, value in policy.items() if key != "yt_dlp"}


def convert_images(data, policy, *, cancellation_check=None):
    """圖片組轉成一張一頁的 PDF；文字由既有 OCR 流程辨識。"""
    # yt-dlp 版本只記錄 YouTube 讀取來源，不影響圖片轉換；升級後排隊中的圖片組仍可轉換。
    if _without_ytdlp(policy) != _without_ytdlp(media_policy()):
        raise NormalizationError("NORMALIZER_VERSION_MISMATCH")
    with tempfile.TemporaryDirectory(prefix="studydy-images-") as temporary:
        source = Path(temporary) / "images.zip"
        source.write_bytes(data)
        with media_step(
            "images", source, cancellation_check=cancellation_check
        ) as output:
            return _normalized_output(output, hashlib.sha256(data).hexdigest())


def render_transcript(
    transcript, policy, *, original_sha256, work_dir=None, cancellation_check=None
):
    """逐字稿約每 2 分鐘排成一頁；mapping 記錄每頁的時間範圍。"""
    if _without_ytdlp(policy) != _without_ytdlp(media_policy()):
        raise NormalizationError("NORMALIZER_VERSION_MISMATCH")
    with tempfile.TemporaryDirectory(
        prefix="studydy-transcript-", dir=work_dir
    ) as temporary:
        source = Path(temporary) / "transcript.json"
        source.write_text(json.dumps(transcript, ensure_ascii=False))
        with media_step(
            "transcript", source, work_dir=work_dir, cancellation_check=cancellation_check
        ) as output:
            return _normalized_output(output, original_sha256)
