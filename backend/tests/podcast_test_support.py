"""為 runtime.podcast 測試準備可發布的合成分集。

主要內容：
- 產生講稿、音訊、對齊結果與多來源分鏡範例。
- 共用建立及完成工作、發布新版教材的操作。
環境：佇列與教材操作需隔離 PostgreSQL；純資料範例不需資料庫。
"""

import base64
from hashlib import sha256
import io
import wave

from runtime.materials.material_processing import (
    claim_next_material_processing_run,
    _record_progress,
)
from runtime.podcast import podcasts
from runtime.podcast.podcast_script import SCHEMA
from runtime.podcast.podcast_video_plan import POLICY, validate_cues
from runtime.podcast.scene_alignment import normalized


def beat(index, claim, turns):
    refs = [
        {
            "source_index": index,
            "evidence_ids": [item["evidence_id"] for item in claim["evidence"]],
        }
    ]
    return {
        "beat_id": f"beat-{index}",
        "title": f"重點 {index + 1}",
        "turns": [
            {**turn, "parts": [{"text": turn["text"], "source_refs": refs}]}
            for turn in turns
        ],
    }


def create(fixture, *, delivery="solo", key="podcast", video=False):
    owner, source, _, document, dsn, _ = fixture
    return podcasts.create_podcast(
        owner.learner_id,
        source.material_id,
        document["revision"],
        "合成教學",
        [c["concept_id"] for c in document["concepts"]],
        key,
        delivery=delivery,
        video=video,
        dsn=dsn,
    )


def wav():
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(24000)
        audio.writeframes(b"\x00\x01" * 24000)
    return output.getvalue()


def script(claim, turns_for_claim=None, *, provider="synthetic-test"):
    if turns_for_claim is None:
        turns_for_claim = lambda item: [{"speaker": "host", "text": item["text"]}]
    return {
        "schema": "podcast-script/v2",
        "provider": provider,
        "segments": [
            beat(index, item, turns_for_claim(item))
            for index, item in enumerate(claim["episode"]["claims"])
        ],
    }


def complete(dsn):
    claim = podcasts.claim_step(dsn=dsn)
    assert podcasts.finish_step(claim, script=script(claim), dsn=dsn)
    claim = podcasts.claim_step(dsn=dsn)
    assert podcasts.finish_step(
        claim, audio=wav(), audio_provider="synthetic-test", dsn=dsn
    )


def ready(fixture):
    p = create(fixture)
    complete(fixture[4])
    return p["podcast_id"]


def alignment(state):
    episode = state["episode"]
    texts = [
        normalized(" ".join(t["text"] for t in s["turns"]))
        for s in episode["script"]["segments"]
    ]
    duration = episode["audio"]["duration_seconds"]
    starts = [i * duration / len(texts) for i in range(len(texts))]
    return {
        "starts": starts,
        "anchors": [
            {
                "script_offset": 0,
                "text": t[: min(16, len(t))],
                "audio_start": starts[i],
                "boundary_script_offset": 0,
                "boundary_text": t[: min(16, len(t))],
                "boundary_audio_start": starts[i],
            }
            for i, t in enumerate(texts)
        ],
        "duration": duration,
        "method": "synthetic-test",
        "producer": "synthetic-test",
    }


def bundle(state):
    episode = state["episode"]
    turns = [t for s in episode["script"]["segments"] for t in s["turns"]]
    cues = [
        {"title": f"重點{i + 1}", "parts": [{"turn_index": i, "text": turn["text"]}]}
        for i, turn in enumerate(turns)
    ]
    duration = episode["audio"]["duration_seconds"]
    starts = [i * duration / len(cues) for i in range(len(cues))]
    anchors = [
        {
            "script_offset": 0,
            "text": normalized(t["text"])[:24],
            "audio_start": starts[i],
            "boundary_script_offset": 0,
            "boundary_text": normalized(t["text"])[:24],
            "boundary_audio_start": starts[i],
        }
        for i, t in enumerate(turns)
    ]
    raw = b"\x00\x00\x00\x18ftyp" + b"synthetic-test-video" * 10
    plan = {
        "schema": "podcast-storyboard/v4",
        "pages": [
            {
                "title": "合成影片",
                "start_cue": 0,
                "end_cue": len(cues) - 1,
                "elements": [
                    {
                        "kind": "box",
                        "cue_index": 0,
                        "text": "",
                        "x": 700,
                        "y": 200,
                        "w": 1110,
                        "h": 650,
                        "size": 28,
                        "color": "teal",
                        "filled": False,
                    },
                    {
                        "kind": "text",
                        "cue_index": 0,
                        "text": "合成測試標頭",
                        "x": 760,
                        "y": 248,
                        "w": 990,
                        "h": 96,
                        "size": 64,
                        "color": "teal",
                        "filled": False,
                    },
                    {
                        "kind": "text",
                        "cue_index": 0,
                        "text": "合成測試標頭",
                        "x": 174,
                        "y": 230,
                        "w": 456,
                        "h": 51,
                        "size": 34,
                        "color": "teal",
                        "filled": False,
                    },
                ],
                "spotlight": {
                    "layout": "concept",
                    "steps": [{"start_cue": 0, "rails": [2], "card": [0, 1]}],
                },
                "emphasis": [
                    {
                        "element_index": 1,
                        "start_cue": 0,
                        "end_cue": len(cues) - 1,
                        "kind": "highlight",
                        "quote": "標頭",
                        "color": "teal",
                    }
                ],
            }
        ],
    }
    return {
        "policy": POLICY,
        "model": "synthetic-test",
        "cues": cues,
        "plan": plan,
        "alignment": {
            "starts": starts,
            "anchors": anchors,
            "duration": duration,
            "method": "synthetic",
            "producer": "synthetic",
        },
        "render": {
            "width": 1920,
            "height": 1080,
            "fps": 60,
            "duration": duration,
            "sha256": sha256(raw).hexdigest(),
        },
        "video": base64.b64encode(raw).decode(),
    }


MASTERING = {
    "policy": "podcast-mastering/v1",
    "integrated_lufs": -19,
    "true_peak_dbtp": -2,
    "loudness_range_lu": 3,
}


def beats(fixture, *, spoken=None):
    owner, _, _, _, dsn, _ = fixture
    saved = create(fixture)
    while state := podcasts.claim_step(dsn=dsn):
        episode = state["episode"]
        if not episode["script"]:
            turns = [
                {
                    "speaker": "host",
                    "text": spoken or c["text"],
                    "parts": [
                        {
                            "text": spoken or c["text"],
                            "source_refs": [
                                {
                                    "source_index": i,
                                    "evidence_ids": [
                                        e["evidence_id"] for e in c["evidence"]
                                    ],
                                }
                            ],
                        }
                    ],
                }
                for i, c in enumerate(episode["claims"])
            ]
            script = {
                "schema": SCHEMA,
                "provider": "synthetic",
                "segments": [
                    {"beat_id": "beat-0", "title": "整合教學重點", "turns": turns}
                ],
                "review": {
                    k: {"passed": True, "reason": "synthetic"}
                    for k in ("correctness", "teaching_quality")
                },
            }
            podcasts.finish_step(state, script=script, dsn=dsn)
        else:
            podcasts.finish_step(
                state,
                audio=wav(),
                audio_provider="synthetic",
                audio_mastering=MASTERING,
                dsn=dsn,
            )
    return podcasts.read_podcast(owner.learner_id, saved["podcast_id"], dsn=dsn)


def new_head(f):
    from backend.tests.product_fixtures import (
        seed_run,
        _structure,
        publish_fixture_structure,
    )

    owner, source, settings, _, dsn, _ = f
    run = seed_run(
        owner.learner_id, source.material_id, "new-head-interaction", settings, dsn=dsn
    )
    assert claim_next_material_processing_run(dsn=dsn).run.run_id == run.run_id
    for stage in ("evidence", "semantics", "publishing"):
        _record_progress(run.run_id, stage, 1, 1, dsn=dsn)
    document = _structure(
        str(run.run_id), source.sha256, settings["runtime_lock"], partial=True
    )
    publish_fixture_structure(
        owner.learner_id, source.material_id, run.run_id, document, dsn=dsn
    )
    return document


def multi_source_sample():
    texts = ["第一個來源要求保留必要條件。", "第二個來源提供不同的比較條件。"]
    claims = [
        {
            "concept_id": f"concept-{i}",
            "claim_id": "same-id",
            "label": f"來源{i}",
            "text": t,
            "evidence": [
                {"evidence_id": f"e{i}", "page_ref": f"p{i}", "page": i + 1, "quote": t}
            ],
        }
        for i, t in enumerate(texts)
    ]
    parts = [
        {"text": t, "source_refs": [{"source_index": i, "evidence_ids": [f"e{i}"]}]}
        for i, t in enumerate(texts)
    ]
    script = {
        "schema": SCHEMA,
        "provider": "synthetic",
        "segments": [
            {
                "beat_id": "beat-0",
                "title": "比較兩個必要條件",
                "turns": [{"speaker": "host", "text": "".join(texts), "parts": parts}],
            }
        ],
        "review": {
            k: {"passed": True, "reason": "fixture"}
            for k in ("correctness", "teaching_quality")
        },
    }
    episode = {
        "delivery": "solo",
        "claims": claims,
        "script": script,
        "audio": {"sha256": "a" * 64, "duration_seconds": 4},
    }
    cues = [
        {"title": f"条件{i}", "parts": [{"turn_index": 0, "text": t}]}
        for i, t in enumerate(texts)
    ]
    anchors = [
        {
            "script_offset": 0,
            "text": normalized(t)[:10],
            "audio_start": i * 2,
            "boundary_script_offset": 0,
            "boundary_text": normalized(t)[:10],
            "boundary_audio_start": i * 2,
        }
        for i, t in enumerate(texts)
    ]
    alignment = {
        "starts": [0, 2],
        "anchors": anchors,
        "duration": 4,
        "method": "synthetic",
        "producer": "fixture",
    }
    return episode, cues, alignment


def video_sample():
    episode = {
        "delivery": "dialogue",
        "audio": {"sha256": "audio", "duration_seconds": 4},
        "claims": [
            {"claim_id": "a", "evidence": [{"evidence_id": "ea", "page_ref": 1}]},
            {"claim_id": "b", "evidence": [{"evidence_id": "eb", "page_ref": 2}]},
        ],
    }
    episode["script"] = {
        "schema": "podcast-script/v2",
        "provider": "synthetic",
        "segments": [
            beat(
                0,
                episode["claims"][0],
                [
                    {"speaker": "host", "text": "這是第一個有來源的觀念。"},
                    {"speaker": "guest", "text": "對。"},
                ],
            ),
            beat(
                1,
                episode["claims"][1],
                [{"speaker": "guest", "text": "第二個觀念需要明確來源。"}],
            ),
        ],
    }
    cues = [
        {
            "title": "第一點",
            "parts": [{"turn_index": 0, "text": "這是第一個有來源的觀念。"}],
        },
        {
            "title": "第二點",
            "parts": [
                {"turn_index": 1, "text": "對。"},
                {"turn_index": 2, "text": "第二個觀念需要明確來源。"},
            ],
        },
    ]
    texts = validate_cues(episode, cues)
    anchors = []
    for i, text in enumerate(texts):
        quote = "".join(c for c in text if c.isalnum())
        anchors.append(
            {
                "script_offset": 0,
                "text": quote,
                "audio_start": i * 2,
                "boundary_script_offset": 0,
                "boundary_text": quote,
                "boundary_audio_start": i * 2,
            }
        )
    alignment = {
        "starts": [0, 2],
        "anchors": anchors,
        "duration": 4,
        "method": "synthetic",
        "producer": "synthetic",
    }
    return episode, cues, alignment


def video_plan():
    return {
        "schema": "podcast-storyboard/v4",
        "pages": [
            {
                "title": "兩個觀念",
                "start_cue": 0,
                "end_cue": 1,
                "motion": {
                    "layout": "comparison",
                    "groups": [
                        {"elements": [0], "start_cue": 0},
                        {"elements": [1], "start_cue": 1},
                    ],
                },
                "elements": [
                    {
                        "kind": "box",
                        "cue_index": 0,
                        "text": "第一點",
                        "x": 100,
                        "y": 250,
                        "w": 600,
                        "h": 200,
                        "size": 42,
                        "color": "teal",
                        "filled": False,
                    },
                    {
                        "kind": "box",
                        "cue_index": 1,
                        "text": "第二點",
                        "x": 1000,
                        "y": 250,
                        "w": 600,
                        "h": 200,
                        "size": 42,
                        "color": "blue",
                        "filled": False,
                    },
                ],
            }
        ],
    }
