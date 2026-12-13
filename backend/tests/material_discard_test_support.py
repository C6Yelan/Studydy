"""為 runtime.materials.material_discard 的刪除測試建置進行中的教材。

主要內容：
- 準備合成來源、排隊工作及可用的登入資訊。
- 用事件控制兩個交易取得教材鎖的次序，重現刪除與其他操作競爭。
環境：需隔離 PostgreSQL。
"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import io
from threading import Event, local
from types import SimpleNamespace

import pytest
from sqlalchemy import select

import runtime.materials.material_discard as discard
import runtime.materials.material_processing as processing
import runtime.storage.artifacts as artifacts
from backend.tests.product_fixtures import _pdf, seed_pdf, seed_run
from runtime.errors import SourceError
from runtime.storage.database import database_session
from runtime.storage.tables import Material, MaterialProcessingRun as RunRow


class SessionToken(str):
    def __repr__(self):
        return "<test session token>"


@pytest.fixture
def unused(closed_loop):
    learner, original_source, settings, original, dsn, token = closed_loop
    source = seed_pdf(learner.learner_id, io.BytesIO(_pdf()), "discard-source", dsn=dsn)
    return SimpleNamespace(
        learner=learner,
        source=source,
        original_source=original_source,
        original=original,
        settings=settings,
        dsn=dsn,
        token=SessionToken(token),
        root=artifacts._root(),
    )


def create(f, key="discard-run"):
    return seed_run(
        f.learner.learner_id, f.source.material_id, key, f.settings, dsn=f.dsn
    )


def claim(f, stage="evidence"):
    claimed = processing.claim_next_material_processing_run(dsn=f.dsn)
    for next_stage in ("evidence", "semantics", "publishing"):
        if stage == "queued":
            break
        processing._record_progress(claimed.run.run_id, next_stage, 1, 1, dsn=f.dsn)
        if stage == next_stage:
            break
    return claimed


def request(f):
    return discard.request_material_discard(
        f.learner.learner_id, f.source.material_id, dsn=f.dsn
    )


def ordered_race(
    monkeypatch, f, run, first, second, first_module, second_module, *, lock_material
):
    held, contender, release = Event(), Event(), Event()
    identity = local()

    @contextmanager
    def gated(dsn):
        with database_session(dsn) as session:
            if identity.role == "first":
                if lock_material:
                    session.scalar(
                        select(Material)
                        .where(
                            Material.material_id == f.source.material_id,
                        )
                        .with_for_update()
                    )
                session.scalar(
                    select(RunRow).where(RunRow.run_id == run.run_id).with_for_update()
                )
                held.set()
                assert release.wait(5)
            else:
                contender.set()
            yield session

    def invoke(role, action):
        identity.role = role
        try:
            return action()
        except (
            processing.MaterialProcessingError,
            processing.MaterialProcessingCancelled,
            discard.MaterialDiscardError,
            SourceError,
        ) as error:
            return type(error), str(error)

    with monkeypatch.context() as patch:
        patch.setattr(first_module, "database_session", gated)
        patch.setattr(second_module, "database_session", gated)
        with ThreadPoolExecutor(max_workers=2) as pool:
            # 等第一個交易握住鎖，第二個交易進入後才放行，讓測試可指定競爭順序。
            first_result = pool.submit(invoke, "first", first)
            assert held.wait(5)
            second_result = pool.submit(invoke, "second", second)
            assert contender.wait(5)
            release.set()
            return first_result.result(10), second_result.result(10)
