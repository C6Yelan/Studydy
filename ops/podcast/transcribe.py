"""獨立辨識程序：PyAV 有界解碼，完成即釋放記憶體與暫存錄音。

主要內容：
- 將短錄音解碼成 16 kHz 單聲道取樣，限制解碼長度。
- 以本機 Whisper 辨識教材提問，輸出文字、時間與辨識指標。
關係：由 `provider.py` 啟動，`align.py` 也使用同一個音訊解碼函式。
流程位置：問答錄音 → 解碼及辨識（本腳本）→ 後端取得提問文字。
用法：以 STT 環境的 Python 執行 transcribe.py <輸出 JSON>，從標準輸入讀取音訊，
可用 STUDYDY_STT_HINTS 提供辨識詞彙。
"""

import io
import json
import os
import sys
import av
import numpy as np
from faster_whisper import WhisperModel


def decode_audio(data, max_seconds=121):
    chunks = []
    total = 0
    with av.open(io.BytesIO(data)) as container:
        if not container.streams.audio:
            raise ValueError("VOICE_TRANSCRIPT_INVALID")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        # 按實際解碼後的取樣數限制時長，避免只信任容器宣告的長度。
        for frame in container.decode(audio=0):
            for sample in resampler.resample(frame):
                value = sample.to_ndarray().reshape(-1)
                total += len(value)
                if total > 16000 * max_seconds:
                    raise ValueError("VOICE_RECORDING_TOO_LONG")
                chunks.append(value)
    if total < 1600:
        raise ValueError("VOICE_TRANSCRIPT_INVALID")
    return np.concatenate(chunks).astype(np.float32) / 32768


def transcribe(data, hints=""):
    wave = decode_audio(data)
    model = WhisperModel(
        os.environ["STUDYDY_STT_MODEL_DIR"],
        device="cpu",
        compute_type="int8",
        cpu_threads=6,
        local_files_only=True,
    )
    segments, _ = model.transcribe(
        wave,
        language="zh",
        beam_size=3,
        vad_filter=True,
        initial_prompt="繁體中文教材問答。保留英文專有名詞、數字與否定詞。",
        hotwords=hints or None,
        condition_on_previous_text=False,
    )
    parts = [
        {
            "text": s.text,
            "start": s.start,
            "end": s.end,
            "avg_logprob": s.avg_logprob,
            "no_speech_prob": s.no_speech_prob,
            "compression_ratio": s.compression_ratio,
        }
        for s in segments
    ]
    text = "".join(s["text"] for s in parts).strip()
    if not text:
        raise ValueError("VOICE_TRANSCRIPT_INVALID")
    return {
        "text": text,
        "provider": "faster-whisper:large-v3-turbo",
        "segments": parts,
        "hints": hints,
    }


if __name__ == "__main__":
    try:
        result = transcribe(
            sys.stdin.buffer.read(12 * 1024 * 1024 + 1),
            os.environ.get("STUDYDY_STT_HINTS", ""),
        )
        with open(sys.argv[1], "w") as output:
            json.dump(result, output, ensure_ascii=False)
    except Exception:
        raise SystemExit(1)
