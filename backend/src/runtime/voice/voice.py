"""教材內的持久問答；錄音只是輸入，引用始終回到固定的知識地圖版本。

主要內容：
- 建立與讀取綁定知識地圖版本的對話，接收文字或錄音提問。
- 領取與保存辨識、問答及配音工作，處理取消、重試與音訊讀取。
- 回查 Podcast 指涉片段，供問答理解提問脈絡。
關係：api/voice_routes.py 提供 HTTP 入口，workers.py 執行背景工作；教材檢索、回答及逐句音訊分別由 retrieval.py、material_qa.py、voice_sentences.py 處理。
流程位置：小幫手提問 → 保存回合與領取工作（本模組）→ 辨識、問答或配音 → 回寫同一回合。
修改時要注意：MAX_RECORDING_BYTES 也用於 HTTP 錄音串流。learning_activity.py 只計入未刪除對話中狀態為 ready 的回合。
"""

from ..storage.materials import require_material

from ..infra.provider_http import provider
from ..infra import model_calls
from . import voice_sentences
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import base64
import json
import time
from itertools import zip_longest
from uuid import UUID, uuid4
from sqlalchemy import delete, or_, select, tuple_
from ..errors import SourceError
from ..storage.artifacts import _key_digest
from ..storage.knowledge_structures import _prune_unreferenced_structures
from ..storage.tables import (
    VoiceConversation as Conversation,
    VoiceTurn as Turn,
    VoiceSentence,
    Material,
)
from ..storage.database import database_session
from ..audio import validate_audio
from ..infra.generation_jobs import cancellable_job, lease_is_current, check_job, JobCancelled
from ..materials import retrieval
from . import material_qa


ACTIVE = ("transcribing", "pending", "answering", "speaking")
MAX_RECORDING_BYTES = 12 * 1024 * 1024
# 標題仍等於預設名稱時，才由送出的問題文字或完成辨識的文字取代。
NEW_CONVERSATION_TITLE = "新的教材問答"


def _conversation(db, owner, identity, *, read=False):
    row = db.get(Conversation, identity)
    if row is None or row.learner_id != owner:
        raise SourceError("RESOURCE_NOT_FOUND")
    material = require_material(db, owner, row.material_id, read=read)
    # 取得教材鎖後重讀對話，讓刪除狀態以鎖定後的資料為準。
    db.refresh(row)
    if row.deleted_at is not None:
        raise SourceError("RESOURCE_NOT_FOUND")
    return row, material


def _summary(row):
    return {
        k: getattr(row, k)
        for k in (
            "conversation_id",
            "material_id",
            "knowledge_structure_revision",
            "title",
            "created_at",
        )
    }


def create(owner, material_id, key, *, revision=None, dsn=None):
    with database_session(dsn) as db:
        material = require_material(db, owner, material_id)
        digest = _key_digest(key)
        row = db.scalar(
            select(Conversation).where(
                Conversation.material_id == material_id,
                Conversation.idempotency_key_sha256 == digest,
            )
        )
        if row:
            if row.deleted_at:
                raise SourceError("RESOURCE_NOT_FOUND")
            if revision is not None and row.knowledge_structure_revision != revision:
                raise SourceError("IDEMPOTENCY_CONFLICT")
            return _summary(row)
        # 建立時固定對話的知識地圖版本，教材之後發布新版時仍沿用原版本。
        selected_revision = material.head_revision if revision is None else revision
        if not selected_revision:
            raise SourceError("SOURCE_NOT_READY")
        retrieval._scope(db, owner, material_id, selected_revision)
        row = Conversation(
            conversation_id=uuid4(),
            learner_id=owner,
            material_id=material_id,
            knowledge_structure_revision=selected_revision,
            title=NEW_CONVERSATION_TITLE,
            created_at=datetime.now(UTC),
            idempotency_key_sha256=digest,
        )
        db.add(row)
        db.flush()
        return _summary(row)


def listing(owner, material_id, *, dsn=None):
    with database_session(dsn) as db:
        require_material(db, owner, material_id, read=True)
        return {
            "conversations": [
                _summary(r)
                for r in db.scalars(
                    select(Conversation)
                    .where(
                        Conversation.material_id == material_id,
                        Conversation.deleted_at.is_(None),
                    )
                    .order_by(Conversation.created_at.desc())
                )
            ]
        }


def read(owner, identity, *, dsn=None):
    with database_session(dsn) as db:
        row, material = _conversation(db, owner, identity, read=True)
        turns = db.scalars(
            select(Turn)
            .where(Turn.conversation_id == identity)
            .order_by(Turn.created_at, Turn.turn_id)
        ).all()
        retrieval._scope(db, owner, row.material_id, row.knowledge_structure_revision)
        sentences = {turn.turn_id: [] for turn in turns}
        for item in db.scalars(select(VoiceSentence).where(VoiceSentence.turn_id.in_(sentences)).order_by(VoiceSentence.index)):
            sentences[item.turn_id].append({"index":item.index,"text":item.text,"status":item.status,
                "duration_seconds":item.duration_seconds,
                "audio_url":f"/v1/voice-conversations/{identity}/turns/{item.turn_id}/audio/{item.index}" if item.status=="ready" else None})
        from ..podcast.podcast_generation import live_progress
        # 只查配音中的回合，並用回合與租約一起辨識供應端的即時進度。
        live = live_progress([(t.turn_id,t.lease_token) for t in turns if t.status=="speaking"])
        return {
            **_summary(row),
            "is_current_revision": row.knowledge_structure_revision
            == material.head_revision,
            "source_resolver": f"/v1/materials/{row.material_id}/knowledge-structures/{row.knowledge_structure_revision}/evidence",
            "turns": [
                {
                    **{
                        k: getattr(t, k)
                        for k in (
                            "turn_id",
                            "mode",
                            "question",
                            "status",
                            "error_code",
                            "context",
                            "transcription",
                        )
                    },
                    "answer": deepcopy(t.answer),
                    "stage": ("tts_synthesizing" if live.get((str(t.turn_id),str(t.lease_token)),{}).get("status")=="running" else t.stage),
                    "timings": {key:(t.timings or {}).get(key) for key in voice_sentences.TIMING_KEYS},
                    "audio_sentences": sentences[t.turn_id],
                    "audio_url": f"/v1/voice-conversations/{identity}/turns/{t.turn_id}/audio"
                    if t.audio
                    else None,
                }
                for t in turns
            ],
        }


def podcast_context(db, conversation, locator):
    """每次解析指涉片段時回查現存 Podcast；定位資料不會延長講稿的保存。"""
    from ..podcast import podcasts
    from ..podcast.podcast_script import digest, references

    try:
        if set(locator) not in (
            {"podcast_id", "episode_index", "script_sha256", "source_refs"},
            {
                "podcast_id",
                "episode_index",
                "script_sha256",
                "source_refs",
                "references",
            },
        ):
            raise ValueError()
        try:
            podcast, _ = podcasts._locked(
                db, conversation.learner_id, UUID(locator["podcast_id"])
            )
        except RuntimeError as error:
            if str(error) == "RESOURCE_NOT_FOUND":
                raise ValueError() from None
            raise
        if (
            podcast.material_id != conversation.material_id
            or podcast.knowledge_structure_revision
            != conversation.knowledge_structure_revision
        ):
            raise ValueError()
        index = locator["episode_index"]
        if type(index) is not int or not 0 <= index < len(podcast.episodes):
            raise ValueError()
        episode = podcast.episodes[index]
        # 片段用講稿內的字元位置定位，只有講稿摘要相符時才能沿用這些位置。
        if (
            not episode["script"]
            or digest(episode["script"]) != locator["script_sha256"]
        ):
            raise ValueError()
        refs = locator["source_refs"]
        if not isinstance(refs, list) or not 1 <= len(refs) <= 24:
            raise ValueError()
        text = []
        bound = []
        previous = None
        for ref in refs:
            if set(ref) != {"segment_index", "turn_index", "start", "end"} or any(
                type(v) is not int for v in ref.values()
            ):
                raise ValueError()
            i, j, start, end = (
                ref[k] for k in ("segment_index", "turn_index", "start", "end")
            )
            if i < 0 or j < 0:
                raise ValueError()
            turn = episode["script"]["segments"][i]["turns"][j]
            if not 0 <= start < end <= len(turn["text"]):
                raise ValueError()
            position = (i, j, start)
            if previous and position < previous:
                raise ValueError()
            previous = (i, j, end)
            text.append({"speaker": turn["speaker"], "text": turn["text"][start:end]})
            for item in references(episode, i, j, start, end):
                if item not in bound:
                    bound.append(item)
        validated = {
            k: deepcopy(locator[k])
            for k in ("podcast_id", "episode_index", "script_sha256", "source_refs")
        }
        validated["references"] = bound
        return validated, {
            "turns": text,
            "instruction": "僅用來理解問題指涉，知識依據仍是同 revision 的 sources。",
        }
    except (KeyError, IndexError, TypeError, ValueError):
        raise SourceError("VOICE_PODCAST_CONTEXT_INVALID") from None


def require_question_allowed(owner, identity, browser_id, *, dsn=None):
    """供 HTTP 文字提問、錄音與重試入口檢查作答中的提問限制。"""
    from ..learning.assessment_presence import require_allowed
    with database_session(dsn) as db:
        row, _ = _conversation(db, owner, identity, read=True)
        require_allowed(db, owner, row.material_id, browser_id)


def add_turn(
    owner,
    identity,
    key,
    question="",
    recording=None,
    *,
    mode="text",
    context=None,
    dsn=None,
):
    if not recording and (not question.strip() or len(question) > 4000):
        raise SourceError("REQUEST_INVALID")
    if recording and len(recording) > MAX_RECORDING_BYTES:
        raise SourceError("MATERIAL_TOO_LARGE")
    _key_digest(key)
    fingerprint = sha256(recording if recording else question.encode()).hexdigest()
    if context is not None:
        fingerprint = sha256(
            json.dumps(
                {"input": fingerprint, "context": context},
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
    if mode not in ("text", "voice"):
        raise SourceError("REQUEST_INVALID")
    mode = "voice" if recording else mode
    fingerprint = sha256(
        json.dumps({"input": fingerprint, "mode": mode}, sort_keys=True).encode()
    ).hexdigest()
    with database_session(dsn) as db:
        row, _ = _conversation(db, owner, identity)
        retrieval._scope(db, owner, row.material_id, row.knowledge_structure_revision)
        old = db.scalar(
            select(Turn).where(
                Turn.conversation_id == identity, Turn.request_key == key
            )
        )
        # 同一請求的重送先比對原回合，讓仍在處理的原請求也能回傳同一回合。
        if old:
            if old.fingerprint != fingerprint:
                raise SourceError("IDEMPOTENCY_CONFLICT")
            return {"turn_id": old.turn_id}
        if db.scalar(
            select(Turn.turn_id).where(
                Turn.conversation_id == identity, Turn.status.in_(ACTIVE)
            )
        ):
            raise SourceError("VOICE_TURN_IN_PROGRESS")
        verified_context = (
            podcast_context(db, row, context)[0] if context is not None else None
        )
        turn = Turn(
            context=verified_context,
            mode=mode,
            turn_id=uuid4(),
            conversation_id=identity,
            request_key=key,
            fingerprint=fingerprint,
            question=question.strip(),
            recording=recording,
            status="transcribing" if recording else "pending",
            created_at=datetime.now(UTC),
        )
        db.add(turn)
        if question and row.title == NEW_CONVERSATION_TITLE:
            row.title = question.strip()[:80]
        db.flush()
        return {"turn_id": turn.turn_id}


def action(owner, identity, turn_id, action, *, dsn=None):
    with database_session(dsn) as db:
        row, _ = _conversation(db, owner, identity)
        turn = db.get(Turn, turn_id)
        if turn is None or turn.conversation_id != identity:
            raise SourceError("RESOURCE_NOT_FOUND")
        if action == "retry" and turn.context:
            podcast_context(db, row, turn.context)
        if action == "cancel":
            if turn.status in ACTIVE:
                turn.status = "cancelled"
                turn.stage = "cancelled"
                voice_sentences.stop(db, turn, "cancelled")
                turn.recording = None
                turn.lease_token = turn.lease_expires_at = None
        elif action == "retry":
            retrieval._scope(
                db, owner, row.material_id, row.knowledge_structure_revision
            )
            if turn.status != "failed":
                raise SourceError("REQUEST_INVALID")
            if db.scalar(
                select(Turn.turn_id).where(
                    Turn.conversation_id == identity, Turn.status.in_(ACTIVE)
                )
            ):
                raise SourceError("VOICE_TURN_IN_PROGRESS")
            if not turn.question:
                raise SourceError("REQUEST_INVALID")
            # 已核對的回答可直接恢復文字或繼續配音；沒有回答才重新排入問答。
            turn.status = (
                ("ready" if turn.mode == "text" else "speaking")
                if turn.answer
                else "pending"
            )
            turn.error_code = None
            turn.stage = "tts_queued" if turn.status == "speaking" else "completed" if turn.status == "ready" else "retrieval"
            if turn.status == "speaking":
                voice_sentences.retry(db, turn)
        else:
            raise SourceError("REQUEST_INVALID")
        status = turn.status
    model_calls.discard("voice", turn_id, owner)
    return {"ok": True, "status": status}


def remove(owner, identity, *, dsn=None):
    with database_session(dsn) as db:
        row, material = _conversation(db, owner, identity)
        db.execute(delete(Turn).where(Turn.conversation_id == identity))
        row.deleted_at = datetime.now(UTC)
        row.knowledge_structure_revision = None
        row.title = ""
        row.memory = None
        db.flush()
        _prune_unreferenced_structures(
            db, owner, row.material_id, material.head_revision
        )
    return {"ok": True}


def audio(owner, identity, turn_id, *, index=None, dsn=None):
    with database_session(dsn) as db:
        _conversation(db, owner, identity, read=True)
        turn = db.get(Turn, turn_id)
        if not turn or turn.conversation_id != identity:
            raise SourceError("RESOURCE_NOT_FOUND")
        if index is not None:
            return bytes(voice_sentences.audio(db, turn_id, index))
        if not turn.audio:
            raise SourceError("RESOURCE_NOT_FOUND")
        return bytes(turn.audio)


def _transcription_hints(db, row, turn):
    recent = db.scalar(
        select(Turn)
        .where(
            Turn.conversation_id == row.conversation_id,
            Turn.answer.is_not(None),
            tuple_(Turn.created_at, Turn.turn_id)
            < tuple_(turn.created_at, turn.turn_id),
        )
        .order_by(Turn.created_at.desc(), Turn.turn_id.desc())
        .limit(1)
    )
    # 話題切換後仍保留教材主題，避免辨識提示只剩上一輪的局部詞彙。
    words = [db.get(Material, row.material_id).display_name[:80]]
    if recent:
        evidence_ids = list(
            dict.fromkeys(
                reference["evidence_id"]
                for citation in recent.answer.get("citations", [])
                for reference in citation["evidence"]
            )
        )
        passages = (
            retrieval.evidence_context(
                db,
                row.learner_id,
                row.material_id,
                row.knowledge_structure_revision,
                evidence_ids,
            )
            if evidence_ids
            else retrieval.search(
                db,
                row.learner_id,
                row.material_id,
                row.knowledge_structure_revision,
                [recent.question],
                limit=4,
                neighbors=False,
            )
        )
        words.extend(recent.answer.get("speech_terms", []))
        groups = {}
        for passage in passages:
            hints = groups.setdefault(passage["source_id"], [])
            hints.extend(
                hint
                for hint in passage["hints"]
                if 1 < len(hint) <= 30 and hint not in hints
            )
        words.extend(
            word
            for group in zip_longest(*groups.values())
            for word in group
            if word
        )
    chosen = []
    for word in dict.fromkeys(words):
        word = " ".join(word.split())
        if len("、".join([*chosen, word])) <= 320 and len(chosen) < 12:
            chosen.append(word)
    return "、".join(chosen)


def _load_answer_history(db, row, turn, state):
    history = select(Turn).where(
        Turn.conversation_id == row.conversation_id,
        Turn.answer.is_not(None),
        tuple_(Turn.created_at, Turn.turn_id)
        < tuple_(turn.created_at, turn.turn_id),
    )
    state["user_history"] = [
        {"question": question, "created_at": created_at.isoformat()}
        for question, created_at in db.execute(
            history.with_only_columns(Turn.question, Turn.created_at).order_by(
                Turn.created_at, Turn.turn_id
            )
        )
    ]
    state["memory"] = None
    if row.memory:
        cursor = (
            datetime.fromisoformat(row.memory["through_created_at"]),
            UUID(row.memory["through_turn_id"]),
        )
        # 重試較早失敗的問題不能讀到未來摘要，也不能覆蓋較新的摘要。
        if cursor < (turn.created_at, turn.turn_id):
            state["memory"] = deepcopy(row.memory)
            history = history.where(
                tuple_(Turn.created_at, Turn.turn_id) > tuple_(*cursor)
            )
    state["history"] = [
        {
            "turn_id": str(t.turn_id),
            "created_at": t.created_at.isoformat(),
            "question": t.question,
            "answer": t.answer["text"],
            "sources_for_search_only": list(
                dict.fromkeys(
                    reference["source_name"]
                    for citation in t.answer.get("citations", [])
                    for reference in citation["evidence"]
                )
            ),
        }
        for t in db.scalars(history.order_by(Turn.created_at, Turn.turn_id))
    ]


def claim(*, dsn=None):
    with database_session(dsn) as db:
        now = datetime.now(UTC)
        # 領取時略過其他工作程序鎖住的回合；未領取或租約到期的回合才能接手。
        turn = db.scalar(
            select(Turn)
            .join(Conversation, Conversation.conversation_id == Turn.conversation_id)
            .join(Material, Material.material_id == Conversation.material_id)
            .where(
                Turn.status.in_(ACTIVE),
                Conversation.deleted_at.is_(None),
                Material.discard_requested_at.is_(None),
                or_(Turn.lease_expires_at.is_(None), Turn.lease_expires_at < now),
            )
            .order_by(Turn.created_at)
            .with_for_update(of=Turn, skip_locked=True)
            .limit(1)
        )
        if not turn:
            return None
        row = db.get(Conversation, turn.conversation_id)
        turn.lease_token = uuid4()
        turn.lease_expires_at = now + timedelta(minutes=30)
        if turn.status == "pending":
            turn.status = "answering"
        state = {
            k: deepcopy(getattr(turn, k))
            for k in (
                "turn_id",
                "conversation_id",
                "mode",
                "question",
                "answer",
                "status",
                "recording",
                "lease_token",
                "context",
                "transcription",
                "timings",
            )
        }
        state.update(
            owner=row.learner_id,
            material_id=row.material_id,
            revision=row.knowledge_structure_revision,
        )
        if turn.status == "speaking":
            voice_sentences.claim(db, turn, state)
        if turn.status == "transcribing":
            state["stt_hints"] = _transcription_hints(db, row, turn)
        if turn.status == "answering":
            try:
                retrieval._scope(
                    db,
                    row.learner_id,
                    row.material_id,
                    row.knowledge_structure_revision,
                )
            except SourceError as error:
                turn.status = "failed"
                turn.error_code = str(error)
                turn.lease_token = turn.lease_expires_at = None
                return None
            state["retrieved"] = {}
            _load_answer_history(db, row, turn, state)
        return state


def _save_transcript(db, turn, result):
    """保存已驗證的辨識文字，清除錄音後排入問答。"""
    text = result.get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > 4000:
        raise SourceError("VOICE_TRANSCRIPT_INVALID")
    turn.question = text.strip()
    turn.recording = None
    turn.transcription = {
        key: deepcopy(result[key])
        for key in ("provider", "segments", "hints")
        if key in result
    }
    turn.status = "pending"
    conversation = db.get(Conversation, turn.conversation_id)
    if conversation.title == NEW_CONVERSATION_TITLE:
        conversation.title = turn.question[:80]


def _save_answer(db, turn, state, result):
    """核對本輪引用並保存回答；舊問題不能覆寫較新的對話記憶。"""
    if turn.context:
        # 有節目指涉的提問在保存前重查講稿，避免生成期間變更或刪除後仍發布。
        podcast_context(db, db.get(Conversation, turn.conversation_id), turn.context)
    text = result.get("text")
    citations = result.get("citations")
    supported = result.get("supported")
    if (
        not isinstance(text, str)
        or not 1 <= len(text) <= 4500
        or not isinstance(citations, list)
        or type(supported) is not bool
        or (supported and not citations)
    ):
        model_calls.rejected("answer_text_supported_or_citations_invalid")
        raise SourceError("VOICE_ANSWER_INVALID")
    # 保存前將每條引用對回這輪實際取回的原文與 Evidence。
    for citation in citations:
        if not isinstance(citation, dict):
            model_calls.rejected("citation_not_object")
            raise SourceError("VOICE_ANSWER_INVALID")
        passage = state["retrieved"].get(citation.get("passage_id"))
        if (
            passage is None
            or citation.get("text") != passage["text"]
            or not isinstance(citation.get("evidence"), list)
            or not citation["evidence"]
            or any(
                reference not in passage.get("references", [passage["evidence"]])
                for reference in citation["evidence"]
            )
        ):
            model_calls.rejected("citation_not_bound_to_retrieved_source")
            raise SourceError("VOICE_ANSWER_INVALID")
    turn.answer = {**result, "schema": "material-answer/v3"}
    memory = state.get("memory_update")
    if memory:
        conversation = db.get(Conversation, turn.conversation_id)
        current = conversation.memory
        if not current or (memory["through_created_at"], memory["through_turn_id"]) > (
            current["through_created_at"],
            current["through_turn_id"],
        ):
            conversation.memory = memory
    turn.status = "ready" if turn.mode == "text" else "speaking"
    turn.stage = "completed" if turn.mode == "text" else "tts_queued"
    if turn.mode == "voice":
        voice_sentences.enqueue(db, turn)


def finish(state, result=None, error=None, *, dsn=None):
    with database_session(dsn) as db:
        material = db.scalar(
            select(Material)
            .where(Material.material_id == state["material_id"])
            .with_for_update()
        )
        if not material or material.discard_requested_at:
            return
        turn = db.get(Turn, state["turn_id"])
        # 取消、逾期或被其他工作程序接手後，舊結果不能再保存。
        if (
            not turn
            or not lease_is_current(turn, state["lease_token"])
            or turn.status != state["status"]
        ):
            return
        turn.lease_token = turn.lease_expires_at = None
        if error:
            turn.status = "failed"
            turn.error_code = error
            turn.stage = "failed"
            voice_sentences.stop(db, turn, "failed")
            turn.recording = None
        elif state["status"] == "transcribing":
            _save_transcript(db, turn, result)
        elif state["status"] == "answering":
            _save_answer(db, turn, state, result)
        else:
            voice_sentences.finish(db, turn, state, result)
            measured = state.get("audio_timings", {})
            timings = dict(turn.timings or {})
            for key, extra in (("tts_queue_ms", state["tts_wait_ms"]), ("tts_synthesis_ms", 0)):
                if key in measured:
                    timings[key] = (timings.get(key) or 0) + measured[key] + extra
            turn.timings = timings
    if state["status"] == "answering":
        model_calls.completed("failed" if error else "succeeded", error)


def _record_stage(state, stage, *, dsn):
    now = time.perf_counter()
    previous = state.get("_stage")
    timings = dict(state.get("timings") or {})
    key = {"retrieval":"retrieval_ms", "answering":"answer_ms", "checking":"verification_ms"}.get(previous)
    if key:
        timings[key] = (timings.get(key) or 0) + (now - state["_stage_start"]) * 1000
    state.update(timings=timings, _stage=stage, _stage_start=now)
    with database_session(dsn) as db:
        turn = db.get(Turn,state["turn_id"])
        if turn and turn.status==state["status"] and lease_is_current(turn,state["lease_token"]):
            turn.timings = timings
            if stage:
                turn.stage = stage


def step(*, dsn=None):
    state = claim(dsn=dsn)
    if not state:
        return False
    for attempt in range(2 if state["status"] == "answering" else 1):
        trace = model_calls.start("voice", state["turn_id"], f"{state['lease_token']}:{attempt + 1}",
            state["material_id"], state["owner"], enabled=state["status"] == "answering")
        try:
            with cancellable_job(
                Turn,
                state["turn_id"],
                state["lease_token"],
                dsn=dsn,
                statuses=(state["status"],),
            ) as job:
                if state["status"] == "transcribing":
                    result = provider(
                        "/transcribe",
                        {
                            **job,
                            "audio": base64.b64encode(state["recording"]).decode(),
                            "hints": state["stt_hints"],
                        },
                    )
                elif state["status"] == "answering":
                    _record_stage(state, "retrieval", dsn=dsn)
                    context = None
                    if state["context"]:
                        with database_session(dsn) as db:
                            row, _ = _conversation(
                                db, state["owner"], state["conversation_id"]
                            )
                            _, context = podcast_context(db, row, state["context"])

                    def retrieve(queries):
                        with database_session(dsn) as db:
                            passages = retrieval.search(
                                db,
                                state["owner"],
                                state["material_id"],
                                state["revision"],
                                queries,
                            )
                        state["retrieved"].update({p["passage_id"]: p for p in passages})
                        return passages

                    with database_session(dsn) as db:
                        catalog = retrieval.catalog(
                            db, state["owner"], state["material_id"], state["revision"]
                        )
                    result = material_qa.answer(
                        state["question"],
                        state["history"],
                        context,
                        retrieve=retrieve,
                        call=lambda path, body: provider(path, {**job, **body}),
                        catalog=catalog,
                        memory=state["memory"],
                        user_history=state["user_history"],
                        spoken=state["mode"] == "voice",
                        recognition=state.get("transcription"),
                        on_stage=lambda stage: _record_stage(state, stage, dsn=dsn),
                    )
                    _record_stage(state, None, dsn=dsn)
                    state["memory_update"] = result.pop("_memory_update")
                else:
                    state["audio_timings"] = {}
                    result = provider(
                        "/audio",
                        {**job, "script": {"segments": [{"turns": [{"speaker": "host", "text": state["sentence_text"]}]}]}},
                        timings=state["audio_timings"],
                    )
                if state["status"] == "answering":
                    model_calls.capture(deepcopy(result))
                finish(state, result, dsn=dsn)
            break
        except Exception as error:
            if state.get("_stage"):
                _record_stage(state, None, dsn=dsn)
            model_calls.rejected(str(error))
            code = str(error) if isinstance(error, SourceError) else "VOICE_PROVIDER_FAILED"
            # 只有首次問答出現 VOICE_ANSWER_INVALID 才可重試；仍須通過工作檢查，並清掉該次暫存結果。
            if state["status"] == "answering" and code == "VOICE_ANSWER_INVALID" and attempt == 0:
                try:
                    check_job(Turn, state["turn_id"], state["lease_token"], dsn=dsn, statuses=("answering",))
                except JobCancelled:
                    break
                model_calls.completed("failed", code)
                state["retrieved"] = {}
                state.pop("memory_update", None)
                continue
            finish(state, error=code, dsn=dsn)
            break
        finally:
            model_calls.close(trace)
    return True
