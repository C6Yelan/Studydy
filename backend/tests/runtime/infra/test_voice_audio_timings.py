"""驗證語音合成經 Podcast provider 回傳的時間紀錄。

測試情境：
- 以本機 provider 讓請求先排隊，再進入受控的合成函式。
- 分別核對排隊與合成的實際耗時。
環境：不需資料庫；需本機 TCP。
"""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

from backend.tests.podcast_process_test_support import (
    provider,
    provider_server,
    wait_until,
)
from runtime.podcast import podcast_process
from runtime.infra import provider_http


def test_audio_timings_measure_real_provider_queue_and_synthesis(
    provider_server, monkeypatch
):
    started = Event()
    release = Event()

    def audio(body, **kwargs):
        started.set()
        assert release.wait(3)
        return b"synthetic-wav", None

    monkeypatch.setattr(provider, "audio", audio)
    job = {"job_id": str(uuid4()), "job_token": str(uuid4())}
    timings = {}
    provider.LOCK.acquire()
    try:
        with ThreadPoolExecutor() as pool:
            future = pool.submit(provider_http.provider, "/audio", job, timings=timings)
            wait_until(lambda: bool(podcast_process.progress({"jobs": [job]})["jobs"]))
            assert (
                podcast_process.progress({"jobs": [job]})["jobs"][0]["status"]
                == "queued"
            )
            provider.LOCK.release()
            # 同一請求先被鎖擋在佇列，放行後再保持合成中，讓兩段時間都可觀察。
            assert started.wait(3)
            assert (
                podcast_process.progress({"jobs": [job]})["jobs"][0]["status"]
                == "running"
            )
            release.set()
            assert future.result(timeout=3) == b"synthetic-wav"
    finally:
        release.set()
    assert timings["tts_queue_ms"] > 0 and timings["tts_synthesis_ms"] > 0
