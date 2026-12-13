"""集中管理主程式與沙箱腳本共用的轉檔常數。

- 用 MIME、檔案大小和媒體時長等常數檢查輸入。
- 用共用的錯誤碼、檔名與對照表格式傳遞轉檔結果。
- 定義 PDF 頁面和文字區的尺寸，以及 LibreOffice 的執行檔路徑。
關係：converter、renderer 與 media 共用本檔。converter 將本檔唯讀掛入沙箱，因此本檔只放常數。
流程位置：converter 檢查來源 → 沙箱腳本按同一份約定轉檔 → converter 讀回產物。
"""

MIME = {
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".ppt": "application/vnd.ms-powerpoint",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".txt": "text/plain",
    ".md": "text/markdown",
}
MAX_FILE_BYTES = 100 * 1024 * 1024
# 圖片壓縮檔採用與 artifact 相同的 100 MiB 上限。
MAX_IMAGE_SET_BYTES = MAX_FILE_BYTES
MAX_IMAGES = 50
MAX_MEDIA_SECONDS = 2 * 60 * 60
SEGMENT_SECONDS = 120

DOCUMENT_ERRORS = {
    "UNSUPPORTED_MEDIA_TYPE",
    "MATERIAL_TOO_LARGE",
    "PDF_UNUSABLE",
    "PDF_DAMAGED",
    "ZIP_PATH",
    "OFFICE_ACTIVE_OR_ENCRYPTED",
    "OFFICE_TYPE_MISMATCH",
    "OFFICE_INVALID_PACKAGE",
    "UTF8_REQUIRED",
    "SLIDE_PAGE_COUNT_MISMATCH",
    "UNSAFE_RENDER_HTML",
}
MEDIA_ERRORS = {
    "MEDIA_UNREADABLE",
    "MEDIA_NO_AUDIO",
    "MEDIA_TOO_LONG",
    "MATERIAL_TOO_LARGE",
    "IMAGE_SET_INVALID",
    "IMAGE_UNREADABLE",
    "IMAGE_TOO_LARGE",
    "TRANSCRIPT_EMPTY",
    "TRANSCRIPT_INVALID",
}

NORMALIZED_PDF = "normalized.pdf"
MAPPING_JSON = "mapping.json"
MAPPING_SCHEMA = "source-mapping/v1"
A4_SIZE = (595, 842)
TEXT_BOX = (40, 40, 555, 802)
SOFFICE_PATH = "/usr/lib/libreoffice/program/soffice"
