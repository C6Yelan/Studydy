"""投影、驗證及定位現行 Podcast 講稿和原文引用。

主要內容：
- 把原文與引用整理為模型輸入，保留程式端回填用的來源對照。
- 驗證講稿、主持人格式與引用，依文字範圍查回原文並產生講稿雜湊值。
關係：podcasts、podcast_script_generation、podcast_sources 使用講稿資料；podcast_scenes、podcast_timeline、podcast_video_plan、podcast_videos、voice 與 ops/podcast/video_service.py 取用其來源投影、引用或雜湊值。
流程位置：教材重點和原文 → 模型輸入與已驗講稿 → 分鏡、逐字稿及問答引用。
修改時要注意：播放頁、影片及問答 locator 會核對 script_sha256；修改序列化或講稿形狀時須一併查這些讀取端。
"""

from copy import deepcopy
from hashlib import sha256
import json
from ..errors import PodcastError

SCHEMA = "podcast-script/v2"
MAX_EPISODE_CLAIMS = 32
MAX_SOURCE_TOKENS = 8000
MAX_SCRIPT_INPUT_TOKENS = 10000


def prompt_sources(claims, pages):
    """原文只放在檢索 context 一次；重點與來源的對應仍逐項保留。"""
    blocks = {b["evidence_id"]: b["text"] for p in pages.values() for b in p["blocks"]}
    result = []
    for index, claim in enumerate(claims):
        ids = list(dict.fromkeys(e["evidence_id"] for e in claim["evidence"]))
        source = {"source_index": index, "concept": claim["label"], "evidence_ids": ids}
        original = [blocks[i] for i in ids if i in blocks]
        # 只省略完全相同的原文，不做截斷或語意猜測。獨立的摘要仍須提供給講稿模型。
        normalized = " ".join(claim["text"].split())
        if normalized not in {
            " ".join(t.split()) for t in [*original, "\n".join(original)]
        }:
            source["claim"] = claim["text"]
        missing = [e for e in claim["evidence"] if e["evidence_id"] not in blocks]
        if missing:
            source["evidence"] = [
                {k: e[k] for k in ("page_ref", "quote") if k in e} for e in missing
            ]
        result.append(source)
    return result


def script_input(claims, pages):
    """模型只讀局部編號與原文；長 hash／座標留在程式端回填來源。"""
    indices = {}
    context = []
    for page in pages.values():
        blocks = []
        for block in page["blocks"]:
            index = len(indices)
            indices[block["evidence_id"]] = index
            blocks.append({"index": index, "text": block["text"]})
        context.append(
            {
                "source": page.get("source_name", ""),
                "page": page.get("normalized_page"),
                "blocks": blocks,
            }
        )
    sources = prompt_sources(claims, pages)
    for source in sources:
        source["block_indices"] = [
            indices[i] for i in source.pop("evidence_ids") if i in indices
        ]
    return {"sources": sources, "page_context": context}


def digest(script):
    # 固定 JSON 序列化方式，讓獨立組裝的 API、時間軸與影片資料能比對講稿身分。
    return sha256(
        json.dumps(
            script, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()


def validate(script, episode):
    try:
        if not (
            {"schema", "segments", "provider"}
            <= set(script)
            <= {"schema", "segments", "provider", "review", "omitted_content"}
            and script["schema"] == SCHEMA
        ):
            raise ValueError()
        if not (isinstance(script["provider"], str) and script["provider"]):
            raise ValueError()
        beats = script["segments"]
        claims = episode["claims"]
        if not (isinstance(beats, list) and 1 <= len(beats) <= 12):
            raise ValueError()
        omissions = script.get("omitted_content", [])
        ids = {claim["claim_id"] for claim in claims}
        if not isinstance(omissions, list):
            raise ValueError()
        seen_segments = set()
        for item in omissions:
            if (not isinstance(item, dict) or set(item) != {"segment_index", "claim_ids", "reason"}
                or type(item["segment_index"]) is not int or not 0 <= item["segment_index"] < 12
                or item["segment_index"] in seen_segments or item["reason"] != "source_check_failed"
                or not isinstance(item["claim_ids"], list)
                or any(not isinstance(identity, str) for identity in item["claim_ids"])
                or len(set(item["claim_ids"])) != len(item["claim_ids"])
                or not set(item["claim_ids"]) <= ids):
                raise ValueError()
            seen_segments.add(item["segment_index"])
        total_size = 0
        for i, beat in enumerate(beats):
            if not (
                set(beat) == {"beat_id", "title", "turns"}
                and beat["beat_id"] == f"beat-{i}"
            ):
                raise ValueError()
            if not (isinstance(beat["title"], str) and 1 <= len(beat["title"]) <= 80):
                raise ValueError()
            if not (isinstance(beat["turns"], list) and beat["turns"]):
                raise ValueError()
            size = 0
            for turn in beat["turns"]:
                if not (set(turn) == {"speaker", "text", "parts"}):
                    raise ValueError()
                if not (
                    turn["speaker"]
                    in (
                        {"host", "guest"}
                        if episode["delivery"] == "dialogue"
                        else {"host"}
                    )
                ):
                    raise ValueError()
                if not (isinstance(turn["parts"], list) and turn["parts"]):
                    raise ValueError()
                for part in turn["parts"]:
                    if not (
                        set(part) == {"text", "source_refs"}
                        and isinstance(part["text"], str)
                        and part["text"]
                    ):
                        raise ValueError()
                    if not (isinstance(part["source_refs"], list)):
                        raise ValueError()
                    seen = set()
                    for ref in part["source_refs"]:
                        if not (set(ref) == {"source_index", "evidence_ids"}):
                            raise ValueError()
                        index = ref["source_index"]
                        if not (
                            type(index) is int
                            and 0 <= index < len(claims)
                            and index not in seen
                        ):
                            raise ValueError()
                        seen.add(index)
                        ids = ref["evidence_ids"]
                        if not (
                            isinstance(ids, list)
                            and ids
                            and all(isinstance(e, str) for e in ids)
                        ):
                            raise ValueError()
                        if not (
                            len(set(ids)) == len(ids)
                            and set(ids)
                            <= {e["evidence_id"] for e in claims[index]["evidence"]}
                        ):
                            raise ValueError()
                if not (turn["text"] == "".join(p["text"] for p in turn["parts"])):
                    raise ValueError()
                if not (1 <= len(turn["text"].strip()) <= 1600):
                    raise ValueError()
                size += len(turn["text"])
            total_size += size
        # 沿用原六來源 × 1600 字的全集預算，分段自由不擴大 TTS／cue 容量。
        if total_size > 9600:
            raise ValueError()
    except (KeyError, TypeError, ValueError) as error:
        from ..infra import model_calls
        model_calls.validation_failed(error)
        raise ValueError("PODCAST_SCRIPT_INVALID") from None
    return deepcopy(script)


def references(episode, segment_index, turn_index=None, start=0, end=None):
    """字元範圍只取真正交集的引用；同 claim ID 不合併不同來源位置。"""
    segment = episode["script"]["segments"][segment_index]
    turns = segment["turns"] if turn_index is None else [segment["turns"][turn_index]]
    refs = {}
    for turn in turns:
        offset = 0
        for part in turn["parts"]:
            stop = offset + len(part["text"])
            if stop > start and (end is None or offset < end):
                for ref in part["source_refs"]:
                    values = refs.setdefault(ref["source_index"], [])
                    values.extend(e for e in ref["evidence_ids"] if e not in values)
            offset = stop
    return [{"source_index": i, "evidence_ids": ids} for i, ids in refs.items()]


def sources(episode, refs):
    claims = []
    evidence = {}
    for ref in refs:
        claim = episode["claims"][ref["source_index"]]
        claims.append(
            {
                "source_index": ref["source_index"],
                "concept_id": claim.get("concept_id"),
                "claim_id": claim["claim_id"],
            }
        )
        for e in claim["evidence"]:
            if e["evidence_id"] in ref["evidence_ids"]:
                evidence[e["evidence_id"]] = deepcopy(e)
    return claims, list(evidence.values())


def validate_script(script, episode):
    try:
        return validate(script, episode)
    except ValueError:
        raise PodcastError("PODCAST_SCRIPT_INVALID") from None
