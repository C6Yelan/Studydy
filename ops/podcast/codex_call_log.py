"""Codex 呼叫紀錄與每次失敗的私人請求和回應。"""

from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
from threading import Lock
import time
from uuid import uuid4


FEATURES = {
    "material_analysis", "material_review", "material_consolidation",
    "note_summary", "note_full", "chapters", "assessment", "assessment_check",
    "cards", "podcast_title", "podcast_script", "podcast_scenes", "podcast_video",
    "voice", "topic", "research",
}
FIELDS = {"feature", "material_id", "learner_id", "work_id", "attempt_id", "stage"}


def normalize_tags(value):
    """只接受呼叫端明定的識別欄位；未知欄位不進一般呼叫紀錄。"""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - FIELDS:
        raise ValueError("CODEX_TAGS_INVALID")
    if value.get("feature") is not None and value["feature"] not in FEATURES:
        raise ValueError("CODEX_TAGS_INVALID")
    for field in ("material_id", "learner_id", "work_id", "attempt_id"):
        item = value.get(field)
        if item is not None and (not isinstance(item, str) or not item or len(item) > 1024):
            raise ValueError("CODEX_TAGS_INVALID")
    if value.get("stage") not in {None, "analysis", "review", "consolidation"}:
        raise ValueError("CODEX_TAGS_INVALID")
    return {key: value.get(key) for key in FIELDS if key in value}


class CallLog:
    def __init__(self, path, *, now=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.now = now or (lambda: datetime.now(UTC))
        self.lock = Lock()
        self.day = None
        self.cleanup()
        if self.path.exists():
            with self.path.open(encoding="utf-8") as stream:
                first = stream.readline()
            if first:
                try:
                    self.day = json.loads(first)["at"][:10]
                except (TypeError, ValueError, KeyError):
                    raise RuntimeError("CODEX_CALL_LOG_INVALID") from None

    def cleanup(self):
        now = self.now()
        cutoff = (now - timedelta(days=90)).date()
        logs = list(self.path.parent.glob(self.path.name + ".????-??-??"))
        if self.path.exists():
            logs.append(self.path)
        for source in logs:
            if source == self.path:
                date = datetime.fromtimestamp(source.stat().st_mtime, UTC).date()
            else:
                date = datetime.strptime(source.name[-10:], "%Y-%m-%d").date()
            if date <= cutoff:
                source.unlink()
        for source in self.path.parent.glob("codex-failure-*.json"):
            if source.stat().st_mtime < (now - timedelta(days=30)).timestamp():
                source.unlink()

    def _write(self, event):
        self.cleanup()
        day = self.now().date().isoformat()
        if self.day is not None and self.day != day and self.path.exists():
            self.path.rename(self.path.with_name(self.path.name + "." + self.day))
        self.day = day
        try:
            descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(descriptor, "a", encoding="utf-8") as stream:
                stream.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
        except OSError:
            raise RuntimeError("CODEX_CALL_LOG_FAILED") from None

    def finalize(self, tags, outcome, reason, model):
        if tags is None or outcome not in {"succeeded", "failed", "cancelled"}:
            raise ValueError("CODEX_TAGS_INVALID")
        if reason is not None and (not isinstance(reason, str) or len(reason) > 100 or not all(c.isupper() or c.isdigit() or c == "_" for c in reason)):
            raise ValueError("CODEX_TAGS_INVALID")
        # 同一組標籤涵蓋多次 CLI 嘗試；終態事件不增加呼叫次數。
        with self.lock:
            self._write({"event": "work_finished", "model": model, "at": self.now().isoformat(),
                         "tags": tags, "outcome": outcome, "reason": reason, "counted": False})
        return {"succeeded": True}


class CallRecord:
    def __init__(self, store, tags, model):
        self.store, self.tags = store, tags
        self.model = model
        self.call_id = str(uuid4())
        self.started_at = None
        self.at = store.now().isoformat()

    def event(self, event, outcome, error_code=None, failure=None):
        value = {
            "event": event, "call_id": self.call_id, "model": self.model, "tags": self.tags,
            "at": self.at if event == "started" else self.store.now().isoformat(),
            "elapsed_seconds": round(time.monotonic() - self.started_at, 6) if self.started_at is not None else 0,
            "outcome": outcome, "error_code": error_code, "counted": event == "started",
        }
        if failure is not None:
            # 一般呼叫紀錄只含固定類別與結束碼。
            value["failure"] = failure
        return value

    def started(self):
        with self.store.lock:
            self.at = self.store.now().isoformat()
            self.started_at = time.monotonic()
            self.store._write(self.event("started", "running"))

    def save_failure(self, body, response, stderr, error_code):
        target = self.store.path.parent / f"codex-failure-{self.call_id}.json"
        temporary = target.with_suffix(".tmp")
        value = {"call_id": self.call_id, "model": self.model, "error_code": error_code,
                 "request": body, "response": response, "stderr": stderr}
        try:
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(value, stream, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            temporary.replace(target)
        except OSError:
            temporary.unlink(missing_ok=True)
            raise RuntimeError("CODEX_FAILURE_RECORD_FAILED") from None

    def finish(self, error_code=None, failure=None):
        with self.store.lock:
            if self.started_at is None:
                self.store._write(self.event("not_started", "not_started", error_code))
            else:
                outcome = "failed" if error_code else "succeeded"
                if error_code == "PODCAST_CANCELLED":
                    outcome = "cancelled"
                self.store._write(self.event("finished", outcome, error_code, failure))
