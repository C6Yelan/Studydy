"""將已驗證的音訊對齊投影為原稿時間軸；不以字數推估句子或發言時間。

主要內容：
- 從場景清單組裝分集時間軸，轉出播放器使用的 WebVTT 字幕。
- 核對時間軸中的發言及字元範圍是否能逐字對回目前講稿。
關係：api/scene_routes.py 用於逐字稿與字幕；Markdown 匯出經同一路徑讀取時間軸。字幕投影使用 podcast_cues。
流程位置：講稿與已對齊的場景或影片時間軸 → 核對來源範圍 → 逐字稿、字幕及匯出。
"""

from copy import deepcopy
from .podcast_script import digest
import math


def build_timeline(podcast_id, episode_index, episode, manifest):
    if not manifest or manifest["audio_sha256"] != episode["audio"]["sha256"]:
        raise ValueError("PODCAST_TIMELINE_SOURCE_MISMATCH")
    segments = episode["script"]["segments"]
    scenes = manifest["scenes"]
    duration = episode["audio"]["duration_seconds"]
    if len(segments) != len(scenes) or not scenes or manifest["duration"] != duration:
        raise ValueError("PODCAST_TIMELINE_SOURCE_MISMATCH")
    result = []
    previous_end = 0
    for index, (segment, scene) in enumerate(zip(segments, scenes)):
        start, end = scene["start"], scene["end"]
        if (
            scene["beat_id"] != segment["beat_id"]
            or scene["index"] != index
            or not all(
                type(t) in (int, float) and math.isfinite(t) for t in (start, end)
            )
            or start != previous_end
            or not 0 <= start < end <= duration
        ):
            raise ValueError("PODCAST_TIMELINE_SOURCE_MISMATCH")
        result.append(
            {
                "id": f"episode-{episode_index}-segment-{index}",
                "index": index,
                "start": start,
                "end": end,
                "text": "\n".join(t["text"] for t in segment["turns"]),
                "turns": deepcopy(segment["turns"]),
                "claim_ids": deepcopy(scene["claim_ids"]),
                "beat_ids": [segment["beat_id"]],
                "source_refs": [
                    {
                        "segment_index": index,
                        "turn_index": j,
                        "start": 0,
                        "end": len(t["text"]),
                    }
                    for j, t in enumerate(segment["turns"])
                ],
                "source_bindings": deepcopy(scene.get("source_bindings", [])),
                "evidence": deepcopy(scene["evidence"]),
                "title": scene["title"],
            }
        )
        previous_end = end
    if previous_end != duration:
        raise ValueError("PODCAST_TIMELINE_SOURCE_MISMATCH")
    timeline = {
        "schema": "podcast-transcript-timeline/v1",
        "podcast_id": str(podcast_id),
        "episode_index": episode_index,
        "time_unit": "seconds",
        "granularity": "segment",
        "duration": duration,
        "audio_sha256": manifest["audio_sha256"],
        "script_sha256": digest(episode["script"]),
        "alignment_method": manifest["alignment_method"],
        "alignment_producer": manifest["alignment_producer"],
        "input_sha256": manifest["input_sha256"],
        "source_resolver": manifest["source_resolver"],
        "anchors": deepcopy(manifest["anchors"]),
        "segments": result,
    }
    if "caption_alignment" in manifest:
        from .podcast_cues import captions_for_episode

        timeline["captions"] = captions_for_episode(
            episode, manifest["caption_alignment"]
        )
    return timeline


def webvtt(timeline):
    def timestamp(seconds):
        ms = round(seconds * 1000)
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"

    # VTT 文字不解讀教材中的 HTML；換行保留在同一個段落 cue。
    def plain(text):
        return (
            text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("\n\n", "\n")
        )

    return (
        "WEBVTT\n\n"
        + "\n\n".join(
            f"{s['id']}\n{timestamp(s['start'])} --> {timestamp(s['end'])}\n{plain(s['text'])}"
            for s in timeline.get("captions", timeline["segments"])
        )
        + "\n"
    )


def with_source_ranges(timeline, episode):
    """核對現行時間軸的逐字範圍並回傳副本。"""
    if timeline.get("script_sha256") != digest(episode["script"]):
        raise ValueError("PODCAST_TIMELINE_SOURCE_MISMATCH")
    result = deepcopy(timeline)
    # 一次原發言可跨多個 cue；前一片段已使用的字元數就是下一片段的起點。
    used = {}
    previous = (-1, -1)
    try:
        for cue in result["segments"]:
            refs = cue.get("source_refs")
            if not isinstance(refs, list) or len(refs) != len(cue["turns"]):
                raise ValueError()
            projected = []
            for ref, spoken in zip(refs, cue["turns"]):
                i, j = ref["segment_index"], ref["turn_index"]
                if (
                    type(i) is not int
                    or type(j) is not int
                    or min(i, j) < 0
                    or (i, j) < previous
                ):
                    raise ValueError()
                previous = (i, j)
                original = episode["script"]["segments"][i]["turns"][j]
                start = used.get((i, j), 0)
                end = start + len(spoken["text"])
                if (
                    original["speaker"] != spoken["speaker"]
                    or original["text"][start:end] != spoken["text"]
                    or ref["start"] != start
                    or ref["end"] != end
                ):
                    raise ValueError()
                projected.append(
                    {"segment_index": i, "turn_index": j, "start": start, "end": end}
                )
                used[(i, j)] = end
            cue["source_refs"] = projected
        expected = {
            (i, j): len(t["text"])
            for i, s in enumerate(episode["script"]["segments"])
            for j, t in enumerate(s["turns"])
        }
        if used != expected:
            raise ValueError()
    except (KeyError, IndexError, TypeError, ValueError):
        raise ValueError("PODCAST_TIMELINE_SOURCE_MISMATCH") from None
    return result
