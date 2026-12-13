"""為 runtime.voice 的對話測試建立可操作的起點。

主要內容：
- 以已發布教材和擁有者開啟對話。
- 提供固定格式的合成 WAV，供上傳與讀回測試。
環境：開啟對話需隔離 PostgreSQL，音訊生成不需。
"""

from runtime.voice import voice


def setup(f):
    owner, source, _, _, dsn, _ = f
    c = voice.create(owner.learner_id, source.material_id, "conversation", dsn=dsn)
    return owner.learner_id, source.material_id, c["conversation_id"], dsn


def audio_fixture():
    import io, wave

    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(b"\x00\x01" * 24000)
    return output.getvalue()
