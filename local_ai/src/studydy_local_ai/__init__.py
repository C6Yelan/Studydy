"""Studydy Unlimited-OCR sidecar。

主要內容：
- `download` 準備鎖定版本的模型權重。
- `ocr_process` 與 `protocol` 提供單頁辨識與子程序通訊。
關係：由 Compose 的模型安裝工作與後端 `pdf_evidence.local_ai_process` 分別使用。
流程位置：模型安裝／後端頁面渲染 → 本套件 → 本機模型權重／頁面辨識區塊。
"""
