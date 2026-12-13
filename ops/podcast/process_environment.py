"""準備媒體子程序的執行環境。

主要內容：
- 複製服務程序的環境，保留模型路徑等執行設定。
- 移除只供 HTTP 入口驗證的 Podcast provider token。
關係：由 `provider.py` 與 `video_service.py` 呼叫。
流程位置：媒體服務環境 → 子程序環境（本模組）→ 合成、辨識、對齊或渲染程式。
"""

import os


def worker_environment():
    env = os.environ.copy()
    # 子程序只處理派送的工作，無須持有能驗證服務請求的憑證。
    env.pop("STUDYDY_PODCAST_PROVIDER_TOKEN", None)
    return env
