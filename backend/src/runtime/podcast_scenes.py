"""以音訊對齊結果建立現行 Podcast 講稿的時間軸。"""

from copy import deepcopy
from datetime import UTC, datetime
import base64
import math
from uuid import uuid4
from sqlalchemy import or_, select
from content_identity import canonical_sha256
from .podcast_access import _locked
from .errors import SourceError
from .storage.tables import PodcastScenes as Scenes, Podcast, Material
from . import model_calls
from .storage.database import database_session
from .storage.knowledge_structures import _read_verified_document
from .provider_http import provider
from .generation_jobs import WORKER_LEASE_TTL, cancellable_job, lease_is_current
from .audio import episode_wav
from .scene_alignment import normalized
from .podcast_script import references, sources

POLICY = "source-scenes/v2"


def identity(podcast, episode):
    return canonical_sha256(
        {
            "policy": POLICY,
            "revision": podcast.knowledge_structure_revision,
            "audio": episode["audio"],
            "script": episode["script"],
            "claims": episode["claims"],
        }
    )


def validate_alignment(episode, alignment):
    if not isinstance(alignment, dict) or set(alignment) not in (
        {"starts", "anchors", "duration", "method", "producer"},
        {"starts", "anchors", "duration", "method", "producer", "caption_alignment"},
    ):
        raise SourceError("SCENE_ALIGNMENT_INVALID")
    segments = episode["script"]["segments"]
    duration = episode["audio"]["duration_seconds"]
    starts = alignment.get("starts")
    anchors = alignment.get("anchors")
    if (
        not isinstance(starts, list)
        or len(starts) != len(segments)
        or not isinstance(anchors, list)
        or len(anchors) != len(segments)
        or not starts
        or starts[0] != 0
        or any(
            type(t) not in (float, int) or not math.isfinite(t) or not 0 <= t < duration
            for t in starts
        )
        or any(a >= b for a, b in zip(starts, starts[1:]))
        or type(alignment.get("duration")) not in (float, int)
        or not math.isfinite(alignment["duration"])
        or abs(alignment["duration"] - duration) > 0.05
        or not isinstance(alignment.get("method"), str)
        or not isinstance(alignment.get("producer"), str)
    ):
        raise SourceError("SCENE_ALIGNMENT_INVALID")
    for i, anchor in enumerate(anchors):
        if not isinstance(anchor, dict) or set(anchor) != {
            "script_offset",
            "text",
            "audio_start",
            "boundary_script_offset",
            "boundary_text",
            "boundary_audio_start",
        }:
            raise SourceError("SCENE_ALIGNMENT_INVALID")
        offset, quote, time = (
            anchor["script_offset"],
            anchor["text"],
            anchor["audio_start"],
        )
        text = normalized(" ".join(t["text"] for t in segments[i]["turns"]))
        if (
            type(offset) is not int
            or offset < 0
            or not isinstance(quote, str)
            or not quote
            or text[offset : offset + len(quote)] != quote
            or type(time) not in (int, float)
            or not math.isfinite(time)
            or not 0 <= time < duration
        ):
            raise SourceError("SCENE_ALIGNMENT_INVALID")
        begin, begin_text, begin_time = (
            anchor["boundary_script_offset"],
            anchor["boundary_text"],
            anchor["boundary_audio_start"],
        )
        if (
            type(begin) is not int
            or not 0 <= begin <= offset
            or not isinstance(begin_text, str)
            or not begin_text
            or text[begin : begin + len(begin_text)] != begin_text
            or type(begin_time) not in (int, float)
            or not math.isfinite(begin_time)
            or not 0 <= begin_time <= time
            or (i > 0 and abs(begin_time - starts[i]) > 0.01)
        ):
            raise SourceError("SCENE_ALIGNMENT_INVALID")

    if "caption_alignment" in alignment:
        from .podcast_cues import captions_for_episode

        try:
            captions_for_episode(episode, alignment["caption_alignment"])
        except ValueError:
            raise SourceError("SCENE_ALIGNMENT_INVALID") from None


def scene_content(episode):
    segments = episode["script"]["segments"]
    result = []
    for i, segment in enumerate(segments):
        refs = references(episode, i)
        bound, evidence = sources(episode, refs)
        result.append(
            {
                "index": i,
                "beat_id": segment["beat_id"],
                "claim_ids": list(dict.fromkeys(c["claim_id"] for c in bound)),
                "source_bindings": bound,
                "source_refs": [
                    {
                        "segment_index": i,
                        "turn_index": j,
                        "start": 0,
                        "end": len(t["text"]),
                    }
                    for j, t in enumerate(segment["turns"])
                ],
                "title": segment["title"],
                "evidence": evidence,
            }
        )
    return result


def build_manifest(podcast, episode, alignment):
    validate_alignment(episode, alignment)
    duration = episode["audio"]["duration_seconds"]
    starts = alignment["starts"]
    scenes = scene_content(episode)
    for i, scene in enumerate(scenes):
        scene.update(
            start=starts[i], end=starts[i + 1] if i + 1 < len(starts) else duration
        )
    return {
        "policy": POLICY,
        "input_sha256": identity(podcast, episode),
        "audio_sha256": episode["audio"]["sha256"],
        "duration": duration,
        "scenes": scenes,
        "alignment_method": alignment["method"],
        "alignment_producer": alignment["producer"],
        "anchors": alignment["anchors"],
        "source_resolver": f"/v1/materials/{podcast.material_id}/knowledge-structures/{podcast.knowledge_structure_revision}/evidence",
        **(
            {"caption_alignment": deepcopy(alignment["caption_alignment"])}
            if "caption_alignment" in alignment
            else {}
        ),
    }


def read(owner, podcast_id, *, dsn=None):
    with database_session(dsn) as db:
        podcast, _ = _locked(db, owner, podcast_id)
        rows = {
            r.episode_index: r
            for r in db.scalars(select(Scenes).where(Scenes.podcast_id == podcast_id))
        }
        result = []
        for i, episode in enumerate(podcast.episodes):
            row = rows.get(i)
            current = bool(
                episode["audio"]
                and episode["script"]
                and row
                and row.input_sha256 == identity(podcast, episode)
            )
            result.append(
                {
                    "index": i,
                    "status": row.status if current else "unprepared",
                    "version": row.version if row else 0,
                    "error_code": row.error_code if current else None,
                    "manifest": deepcopy(row.manifest)
                    if current and row.status == "ready"
                    else None,
                }
            )
        return {"podcast_id": podcast_id, "episodes": result}


def enqueue(db, podcast, index):
    episode = podcast.episodes[index]
    row = db.scalar(
        select(Scenes)
        .where(Scenes.podcast_id == podcast.podcast_id, Scenes.episode_index == index)
        .with_for_update()
    )
    if row:
        if row.status == "cancelled" and row.input_sha256 != identity(podcast, episode):
            row.input_sha256 = identity(podcast, episode)
            row.alignment = row.manifest = row.error_code = None
            row.lease_token = row.lease_expires_at = None
            row.status = "pending"
            row.version += 1
        return
    db.add(
        Scenes(
            scene_id=uuid4(),
            podcast_id=podcast.podcast_id,
            episode_index=index,
            input_sha256=identity(podcast, episode),
            status="pending",
            version=1,
            created_at=datetime.now(UTC),
        )
    )


def prepare(owner, podcast_id, *, dsn=None):
    with database_session(dsn) as db:
        podcast, _ = _locked(db, owner, podcast_id)
        if podcast.status != "ready":
            raise SourceError("SOURCE_NOT_READY")
        for index, episode in enumerate(podcast.episodes):
            digest = identity(podcast, episode)
            row = db.scalar(
                select(Scenes)
                .where(Scenes.podcast_id == podcast_id, Scenes.episode_index == index)
                .with_for_update()
            )
            if row and row.input_sha256 == digest:
                continue
            if row:
                row.input_sha256 = digest
                row.alignment = row.manifest = None
                row.status = "pending"
                row.error_code = None
                row.lease_token = row.lease_expires_at = None
                row.version += 1
            else:
                db.add(
                    Scenes(
                        scene_id=uuid4(),
                        podcast_id=podcast_id,
                        episode_index=index,
                        input_sha256=digest,
                        status="pending",
                        version=1,
                        created_at=datetime.now(UTC),
                    )
                )
    return read(owner, podcast_id, dsn=dsn)


def action(owner, podcast_id, index, action, version, *, dsn=None):
    with database_session(dsn) as db:
        podcast, _ = _locked(db, owner, podcast_id)
        row = db.scalar(
            select(Scenes)
            .where(Scenes.podcast_id == podcast_id, Scenes.episode_index == index)
            .with_for_update()
        )
        if not row or row.version != version:
            raise SourceError("SCENE_CONFLICT")
        if action == "cancel" and row.status in ("pending", "running"):
            row.status = "cancelled"
        elif action == "retry" and row.status in ("failed", "cancelled"):
            if podcast.status != "ready" or row.input_sha256 != identity(
                podcast, podcast.episodes[index]
            ):
                raise SourceError("SCENE_CONFLICT")
            row.status = "pending"
            row.error_code = None
        else:
            raise SourceError("SCENE_CONFLICT")
        row.version += 1
        row.lease_token = row.lease_expires_at = None
        scene_id = row.scene_id
    model_calls.discard("podcast_scenes", scene_id, owner)
    return read(owner, podcast_id, dsn=dsn)


def claim(*, dsn=None):
    with database_session(dsn) as db:
        now = datetime.now(UTC)
        row = db.scalar(
            select(Scenes)
            .join(Podcast, Podcast.podcast_id == Scenes.podcast_id)
            .join(Material, Material.material_id == Podcast.material_id)
            .where(
                Scenes.status.in_(("pending", "running")),
                Podcast.status == "ready",
                Material.discard_requested_at.is_(None),
                or_(Scenes.lease_expires_at.is_(None), Scenes.lease_expires_at < now),
            )
            .order_by(Scenes.created_at, Scenes.episode_index)
            .with_for_update(of=Scenes, skip_locked=True)
            .limit(1)
        )
        if not row:
            return None
        podcast = db.get(Podcast, row.podcast_id)
        episode = deepcopy(podcast.episodes[row.episode_index])
        if row.input_sha256 != identity(podcast, episode):
            row.status = "failed"
            row.error_code = "SCENE_SOURCE_CHANGED"
            row.lease_token = row.lease_expires_at = None
            return None
        if not row.alignment:
            row.started_at, row.finished_at = now, None
        row.status = "running"
        row.lease_token = uuid4()
        row.lease_expires_at = now + WORKER_LEASE_TTL
        return {
            "scene_id": row.scene_id,
            "podcast_id": row.podcast_id,
            "index": row.episode_index,
            "lease_token": row.lease_token,
            "owner": podcast.learner_id,
            "material_id": podcast.material_id,
            "episode": episode,
            "input_sha256": row.input_sha256,
            "alignment": deepcopy(row.alignment),
        }


def save_alignment(state, alignment, *, dsn=None):
    with database_session(dsn) as db:
        podcast, _ = _locked(db, state["owner"], state["podcast_id"])
        row = db.get(Scenes, state["scene_id"])
        if (
            not row
            or row.status != "running"
            or not lease_is_current(row, state["lease_token"])
        ):
            return False
        if podcast.status != "ready" or row.input_sha256 != identity(
            podcast, podcast.episodes[state["index"]]
        ):
            return False
        validate_alignment(podcast.episodes[state["index"]], alignment)
        row.alignment = alignment
        row.finished_at = datetime.now(UTC)
        return True


def finish(state, alignment=None, error=None, *, dsn=None):
    with database_session(dsn) as db:
        podcast, _ = _locked(db, state["owner"], state["podcast_id"])
        row = db.get(Scenes, state["scene_id"])
        if (
            not row
            or row.status != "running"
            or not lease_is_current(row, state["lease_token"])
        ):
            return
        row.lease_token = row.lease_expires_at = None
        episode = podcast.episodes[state["index"]]
        if not error and (podcast.status != "ready" or row.input_sha256 != identity(podcast, episode)):
            error = "SCENE_SOURCE_CHANGED"
        row.finished_at = row.finished_at or datetime.now(UTC)
        if error:
            row.status = "failed"
            row.error_code = error
        else:
            _read_verified_document(
                db, state["owner"], podcast.material_id,
                revision=podcast.knowledge_structure_revision,
            )
            row.manifest = build_manifest(podcast, episode, alignment)
            row.status = "ready"
            row.error_code = None
    model_calls.completed("failed" if error else "succeeded", error)


def step(*, dsn=None):
    state = claim(dsn=dsn)
    if not state:
        return False
    trace = model_calls.start("podcast_scenes", state["scene_id"], state["lease_token"],
        state["material_id"], state["owner"])
    try:
        with cancellable_job(
            Scenes, state["scene_id"], state["lease_token"], dsn=dsn
        ) as job:
            alignment = state["alignment"]
            if not alignment:
                audio = episode_wav(state["owner"], state["episode"], dsn=dsn)
                texts = [
                    " ".join(t["text"] for t in s["turns"])
                    for s in state["episode"]["script"]["segments"]
                ]
                alignment = provider(
                    "/align",
                    {
                        **job,
                        "audio": base64.b64encode(audio).decode(),
                        "texts": texts,
                        "caption_turns": [
                            t["text"]
                            for s in state["episode"]["script"]["segments"]
                            for t in s["turns"]
                        ],
                    },
                )
            if not save_alignment(state, alignment, dsn=dsn):
                return True
            finish(state, alignment, dsn=dsn)
    except Exception as error:
        model_calls.rejected(str(error))
        code = (
            str(error) if isinstance(error, SourceError) else "SCENE_PREPARATION_FAILED"
        )
        try:
            finish(state, error=code, dsn=dsn)
        except Exception as failure:
            if str(failure) != "RESOURCE_NOT_FOUND":
                import logging

                logging.getLogger(__name__).warning("SCENE_RESULT_SAVE_FAILED")
    finally:
        model_calls.close(trace)
    return True
