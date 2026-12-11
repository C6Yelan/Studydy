import io

import av
import pymupdf
from fastapi.testclient import TestClient

import runtime.api.app as api
from runtime.sources import media_sources


HEADERS = {"Origin": "http://127.0.0.1:4173"}


TRANSCRIPT = [
    {"start": 3.0, "end": 9.0, "text": "堆疊遵守後進先出，最後放入的資料最先取出。"},
    {"start": 131.0, "end": 140.0, "text": "佇列遵守先進先出，最早排入的資料最先取出。"},
]


def _wave(seconds):
    buffer = io.BytesIO()
    with av.open(buffer, "w", format="wav") as output:
        stream = output.add_stream("pcm_s16le", rate=8000)
        stream.layout = "mono"
        frame = av.AudioFrame(format="s16", layout="mono", samples=8000)
        frame.sample_rate = 8000
        for plane in frame.planes:
            plane.update(bytes(plane.buffer_size))
        for second in range(seconds):
            frame.pts = second * 8000
            for packet in stream.encode(frame):
                output.mux(packet)
        for packet in stream.encode(None):
            output.mux(packet)
    return buffer.getvalue()


def _client(closed_loop, *, upload_max_bytes=api.MAX_FILE_BYTES):
    _, _, settings, _, dsn, token = closed_loop
    app = api.create_app(
        api.ApiSettings(
            profile="local",
            public_origin=HEADERS["Origin"],
            secure_cookie=False,
            local_config=settings,
            dsn=dsn,
            upload_max_bytes=upload_max_bytes,
        )
    )
    client = TestClient(app)
    client.cookies.set("studydy_session", token)
    return client


def _draft(client, key):
    response = client.post(
        "/v1/materials",
        json={"schema": "material-draft-create/v1", "display_name": key},
        headers={**HEADERS, "Idempotency-Key": key},
    )
    assert response.status_code == 201, response.text
    return response.json()["material_id"]


def _fake_stt(monkeypatch, segments=TRANSCRIPT):
    calls = []

    def transcribe(job, speech, check):
        check()
        calls.append({"job": dict(job), "speech": speech[:4]})
        return {"segments": segments, "language": "zh", "provider": "fake-stt", "device": "test"}

    monkeypatch.setattr(media_sources, "transcribe_speech", transcribe)
    return calls


def _png(text):
    page = pymupdf.open().new_page(width=300, height=200)
    page.insert_text((20, 100), text, fontsize=24)
    return page.get_pixmap().tobytes("png")


def _youtube(monkeypatch, **changes):
    info = {
        "id": "iG9CE55wbtY",
        "title": "資料結構/堆疊與佇列",
        "channel": "公開課程",
        "duration": 200,
        "live_status": "not_live",
        "availability": "public",
        "age_limit": 0,
        "language": "zh-TW",
        "subtitles": {"zh-TW": [{"ext": "vtt", "url": "https://example.invalid/zh-TW.vtt"}]},
        **changes,
    }
    monkeypatch.setattr(media_sources, "youtube_info", lambda video_id: info)
    return info


def _add_youtube(client, material, url, key="youtube"):
    return client.post(
        f"/v1/materials/{material}/youtube-sources",
        json={"schema": "youtube-source-create/v1", "url": url},
        headers={**HEADERS, "Idempotency-Key": key},
    )
