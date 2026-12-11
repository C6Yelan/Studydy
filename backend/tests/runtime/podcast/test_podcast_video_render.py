"""版面回饋應一次涵蓋所有溢位，避免有限重做只修到第一個框。

對象：runtime.podcast.podcast_video_render 的版面檢查與渲染回饋。
環境：不需資料庫。
"""

import pytest
from runtime.podcast import podcast_video_render as render


def test_reports_all_overflowing_text_boxes_in_one_pass(monkeypatch):
    # 此測試只核對批次錯誤回饋；真實字型寬度另由 CPU 渲染驗證。
    monkeypatch.setattr(render, "lines", lambda text, size, width: text.split("\n"))
    plan = {
        "pages": [
            {
                "elements": [
                    {
                        "kind": "box",
                        "text": "第一行\n第二行\n第三行",
                        "x": 100,
                        "y": 250,
                        "w": 600,
                        "h": 180,
                        "size": 42,
                    },
                    {
                        "kind": "box",
                        "text": "第一行\n第二行\n第三行",
                        "x": 1000,
                        "y": 250,
                        "w": 600,
                        "h": 180,
                        "size": 52,
                    },
                ]
            }
        ]
    }
    with pytest.raises(ValueError) as failure:
        render.layouts(plan)
    message = str(failure.value)
    assert message.startswith("VIDEO_LAYOUT_INVALID:")
    assert "page=0,element=0" in message and "height>=221" in message
    assert "page=0,element=1" in message and "height>=266" in message


def test_progressive_reveal_and_reverse_seek_are_deterministic():
    pytest.importorskip("PIL")
    from runtime.podcast.podcast_video_render import layouts, draw_frame
    from runtime.podcast.podcast_video_plan import validate_plan, timeline_for_video
    from backend.tests.podcast_test_support import (
        video_sample as sample,
        video_plan as plan,
    )

    episode, cues, alignment = sample()
    value = plan()
    page = value["pages"][0]
    page["emphasis"] = []
    page["reveal"] = [{"start_cue": 1, "elements": [1]}]
    page["elements"][1]["cue_index"] = 1
    validate_plan(value, cues)
    timeline = timeline_for_video("p", 0, episode, cues, alignment, "/source")
    layout = layouts(value)
    cache = {}
    before = draw_frame(0.1, timeline, value, layout, scene_cache=cache)
    after = draw_frame(
        timeline["segments"][1]["start"] + 0.1,
        timeline,
        value,
        layout,
        scene_cache=cache,
    )
    again = draw_frame(0.1, timeline, value, layout, scene_cache=cache)
    assert before.tobytes() == again.tobytes()
    e = page["elements"][1]
    box = (e["x"], e["y"], e["x"] + e["w"], e["y"] + e["h"])
    assert before.crop(box).tobytes() != after.crop(box).tobytes()


@pytest.mark.parametrize("starts", [(0, 0), (1, 0)])
def test_page_entry_and_unordered_reveal_groups_render_like_implicit_visibility(starts):
    pytest.importorskip("PIL")
    from copy import deepcopy
    from backend.tests.podcast_test_support import (
        video_plan as plan,
        video_sample as sample,
    )
    from runtime.podcast.podcast_video_plan import validate_plan, timeline_for_video

    episode, cues, alignment = sample()
    value = plan()
    page = value["pages"][0]
    page["emphasis"] = []
    page["reveal"] = [
        {"start_cue": starts[0], "elements": [1]},
        {"start_cue": starts[1], "elements": [0]},
    ]
    validate_plan(value, cues)
    implicit = deepcopy(value)
    implicit["pages"][0]["reveal"] = [g for g in page["reveal"] if g["start_cue"] > 0]
    timeline = timeline_for_video("p", 0, episode, cues, alignment, "/source")
    layout = render.layouts(value)
    for t in (0.1, 2.1, 0.1):
        assert (
            render.draw_frame(t, timeline, value, layout).tobytes()
            == render.draw_frame(t, timeline, implicit, layout).tobytes()
        )


@pytest.mark.parametrize(
    "text,width_sample,intact,final_row",
    [
        pytest.param(
            "條件較長 TCP MB/s",
            "條件 TCP",
            ("TCP", "MB/s"),
            None,
            id="protocol-and-unit",
        ),
        pytest.param("說明文字。下一句，仍保留！", "說明文字", (), None, id="sentence"),
        pytest.param("文字「完整說明」結束。", "說明文字", (), None, id="quotes"),
        pytest.param("資料（含表頭）繼續。", "說明文字", (), None, id="parentheses"),
        pytest.param("TCP/IP，MB/s。", "說明文字", (), None, id="latin-punctuation"),
        pytest.param(
            "Content-Transfer-Encoding。\n第二段。",
            "第二段。",
            (),
            "第二段。",
            id="explicit-paragraph",
        ),
    ],
)
def test_wrapping_preserves_text_and_line_boundaries(
    text, width_sample, intact, final_row
):
    pytest.importorskip("PIL")
    font = render.font(28)
    width = font.getlength(width_sample)
    rows = render.lines(text, 28, width)
    assert "".join(rows) == text.replace("\n", "")
    assert all(font.getlength(row) <= width for row in rows)
    assert all(not row.startswith(tuple("，。！？；：、）」』】")) for row in rows[1:])
    assert all(not row.endswith(tuple("（「『【")) for row in rows[:-1])
    assert all(any(token in row for row in rows) for token in intact)
    if final_row is not None:
        assert rows[-1] == final_row


def test_failed_renderer_keeps_private_reproduction_inputs(tmp_path):
    import json, subprocess, sys

    job = tmp_path / "episode"
    job.mkdir()
    source, audio, result = job / "request.json", job / "audio.wav", job / "result.json"
    source.write_text(json.dumps({"episode": {"audio": {"sha256": "0" * 64}}}))
    audio.write_bytes(b"local-test-audio")
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "runtime.podcast.podcast_video_render",
            str(source),
            str(audio),
            str(result),
        ],
        capture_output=True,
        timeout=10,
    )
    assert completed.returncode == 1
    assert json.loads(result.read_text()) == {"error": "VIDEO_SOURCE_CHANGED"}
    (saved,) = (tmp_path / "failures").iterdir()
    assert (saved / "request.json").read_bytes() == source.read_bytes()
    assert (saved / "audio.wav").read_bytes() == audio.read_bytes()
    assert "VIDEO_SOURCE_CHANGED" in (saved / "traceback.txt").read_text()
    assert saved.stat().st_mode & 0o777 == 0o700
    assert (saved / "request.json").stat().st_mode & 0o777 == 0o600
    assert not completed.stdout and not completed.stderr
