"""驗證 `studydy_local_ai/download.py` 的 OCR 模型下載流程。

主要內容：
- 下載固定版本，允許在同一版本的目錄重跑下載。
- 目錄含其他版本或來源不明的檔案時，保留原有內容並拒絕下載。
關係與環境：由 pytest 執行，使用暫存目錄與替身下載函式，無需資料庫或網路。
流程位置：模型版本與目的目錄 → 檢查目錄 → 呼叫下載函式或拒絕下載。
"""

import pytest

from studydy_local_ai.download import download_ocr


def test_model_download_pins_revision_resumes_and_never_overwrites_unknown_files(tmp_path, monkeypatch):
    from types import SimpleNamespace
    revision = 'a' * 40
    calls = []
    monkeypatch.setitem(__import__('sys').modules, 'huggingface_hub', SimpleNamespace(
        snapshot_download=lambda repo, **kwargs: calls.append((repo, kwargs['revision'])),
    ))
    download_ocr(tmp_path, revision)
    download_ocr(tmp_path, revision)
    assert calls == [('baidu/Unlimited-OCR', revision)] * 2
    (tmp_path / '.studydy-revision').write_text('b' * 40)
    with pytest.raises(ValueError, match='OCR_TARGET_NOT_EMPTY'):
        download_ocr(tmp_path, revision)
    (tmp_path / '.studydy-revision').unlink()
    saved = tmp_path / 'config.json'
    saved.write_text('existing model')
    with pytest.raises(ValueError, match='OCR_TARGET_NOT_EMPTY'):
        download_ocr(tmp_path, revision)
    assert saved.read_text() == 'existing model'
    assert len(calls) == 2
