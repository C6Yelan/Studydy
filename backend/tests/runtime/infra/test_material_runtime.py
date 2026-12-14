"""單一教材執行流程：出題設定可獨立更新，原 run／checkpoint 身分不改寫。

對象：runtime.infra.material_runtime 與 runtime.materials.material_processing。
環境：工作版本與進度保存需隔離 PostgreSQL，設定契約案例可獨立執行。
"""

from copy import deepcopy
import json

import pytest

import runtime.materials.material_processing as processing
from runtime.infra.material_runtime import (
    lock_matches_binding,
    runtime_binding,
    same_material_runtime,
)
from runtime.storage.analysis_archive import _material_directory
from runtime.storage.tables import MaterialProcessingRun
from runtime.storage.database import database_session
from backend.tests.product_fixtures import _settings, closed_loop
from backend.tests.source_revision_test_support import revisions


pytestmark = pytest.mark.integration


@pytest.mark.parametrize("change", ["assessment", "material_prompt", "http_model"])
def test_material_dependencies_and_actual_model_define_resume_compatibility(
    tmp_path, change
):
    config = _settings(tmp_path)
    first = runtime_binding(config)
    changed = deepcopy(config)
    lock = changed["runtime_lock"]
    if change in ("assessment", "material_prompt"):
        lock["schema"] = "studydy-runtime-lock/v1"
        lock["assessment"] = {
            "prompt": "new assessment contract is irrelevant to material processing"
        }
    if change == "material_prompt":
        lock["material_semantics"]["prompt"] += " Different material instructions."
    elif change == "http_model":
        lock["semantic_service"].update(
            model_id="example/second-model", revision="a" * 40
        )
    second = runtime_binding(changed)
    if change == "assessment":
        assert first != second
        assert not lock_matches_binding(lock, first)
    assert same_material_runtime(config["runtime_lock"], first, lock, second) is (
        change == "assessment"
    )


def test_pending_run_uses_its_frozen_settings_after_assessment_update(revisions):
    learner, material, settings, dsn, add, start, execute, _, old, calls = revisions
    second = add("B.pdf", "A queue removes the first inserted element first.")
    original_lock = deepcopy(settings["runtime_lock"])
    run = start([second], "pending-before-update", old["revision"])
    settings["runtime_lock"] = deepcopy(original_lock)
    settings["runtime_lock"]["schema"] = "studydy-runtime-lock/v1"
    settings["runtime_lock"]["assessment"] = {
        "prompt": "changed after the work was created"
    }
    before = len(calls)
    assert (
        start([second], "pending-before-update", old["revision"]).run_id == run.run_id
    )
    result = execute()
    assert result.status == "succeeded", result.error_code
    assert len(calls) == before + 1
    assert result.runtime_binding == run.runtime_binding
    assert (
        result.output_binding["runtime_lock_sha256"]
        == run.runtime_binding["runtime_lock_sha256"]
    )
    with database_session(dsn) as session:
        assert (
            session.get(MaterialProcessingRun, run.run_id).runtime_lock_document
            == original_lock
        )


@pytest.mark.parametrize("update", ["assessment", "budgets", "context_capacity"])
def test_failed_checkpoint_resumes_after_settings_update_without_repeating_models(
    revisions, monkeypatch, update
):
    learner, material, settings, dsn, add, start, execute, _, old, calls = revisions
    second = add("B.pdf", "A queue removes the first inserted element first.")
    if update == "budgets":
        settings["runtime_lock"]["material_semantics"]["max_tokens"] = 8192
    elif update == "context_capacity":
        settings["runtime_lock"]["semantic_service"]["max_model_len"] = 32768
    run = start([second], "before-update-failed", old["revision"])

    def fail_publication(*_args, **_kwargs):
        raise ValueError("Synthetic publication failure")

    with monkeypatch.context() as patch:
        patch.setattr(processing, "publish_knowledge_structure", fail_publication)
        assert execute().status == "failed"
    path = (
        _material_directory(learner.learner_id, material)
        / run.run_id.hex
        / "checkpoint.json"
    )
    before_checkpoint = path.read_bytes()
    original_runtime = deepcopy(run.runtime_binding)
    original_lock = deepcopy(run.runtime_lock_document)
    settings["runtime_lock"] = deepcopy(settings["runtime_lock"])
    settings["runtime_lock"]["schema"] = "studydy-runtime-lock/v1"
    if update == "budgets":
        settings["runtime_lock"]["material_semantics"]["max_tokens"] = 32768
    elif update == "context_capacity":
        settings["runtime_lock"]["semantic_service"]["max_model_len"] = 65536
    else:
        settings["runtime_lock"]["assessment"]["prompt"] += " New quality guidance."
    retry = start([second], "after-update-retry", old["revision"])
    assert path.read_bytes() == before_checkpoint
    before = len(calls)
    result = execute()
    assert result.status == "succeeded", result.error_code
    assert len(calls) == before
    assert result.runtime_binding != original_runtime
    assert (
        result.output_binding["runtime_lock_sha256"]
        == result.runtime_binding["runtime_lock_sha256"]
    )
    with database_session(dsn) as session:
        assert (
            session.get(MaterialProcessingRun, run.run_id).runtime_binding
            == original_runtime
        )
        assert (
            session.get(MaterialProcessingRun, run.run_id).runtime_lock_document
            == original_lock
        )
    completed = _material_directory(learner.learner_id, material) / retry.run_id.hex
    assert json.loads((completed / "completion.json").read_text())[
        "reused_from_run"
    ] == str(run.run_id)
    assert not path.exists() and not (completed / "checkpoint.json").exists()


@pytest.mark.parametrize("changed", ["material_prompt", "tampered_snapshot"])
def test_unusable_prior_runtime_is_skipped_and_reanalysis_preserves_its_archive(
    revisions, monkeypatch, changed
):
    learner, material, settings, dsn, add, start, execute, _, old, calls = revisions
    second = add("B.pdf", "A queue removes the first inserted element first.")
    run = start([second], "keep-failed", old["revision"])

    def fail_publication(*_args, **_kwargs):
        raise ValueError("Synthetic publication failure")

    with monkeypatch.context() as patch:
        patch.setattr(processing, "publish_knowledge_structure", fail_publication)
        assert execute().status == "failed"
    path = (
        _material_directory(learner.learner_id, material)
        / run.run_id.hex
        / "checkpoint.json"
    )
    saved = {
        p.relative_to(path.parent): p.read_bytes()
        for p in path.parent.rglob("*")
        if p.is_file()
    }
    if changed == "material_prompt":
        settings["runtime_lock"] = deepcopy(settings["runtime_lock"])
        settings["runtime_lock"]["material_semantics"]["prompt"] += (
            " Changed material policy."
        )
    else:
        with database_session(dsn) as session:
            row = session.get(MaterialProcessingRun, run.run_id)
            row.runtime_lock_document = {
                **row.runtime_lock_document,
                "schema": "tampered",
            }
    with database_session(dsn) as session:
        prior = session.get(MaterialProcessingRun, run.run_id)
        saved_lock, saved_binding = (
            deepcopy(prior.runtime_lock_document),
            deepcopy(prior.runtime_binding),
        )
    from pdf_evidence import material_pipeline

    actual = material_pipeline.extract_page
    extracted = []
    monkeypatch.setattr(
        material_pipeline,
        "extract_page",
        lambda *args: (extracted.append(args[2]), actual(*args))[1],
    )
    retry = start([second], "new-runtime-reanalysis", old["revision"])
    before = len(calls)
    result = execute()
    assert result.status == "succeeded", result.error_code
    assert len(calls) == before + 1 and extracted == [1]
    assert {
        p.relative_to(path.parent): p.read_bytes()
        for p in path.parent.rglob("*")
        if p.is_file()
    } == saved
    with database_session(dsn) as session:
        prior = session.get(MaterialProcessingRun, run.run_id)
        assert (
            prior.runtime_lock_document == saved_lock
            and prior.runtime_binding == saved_binding
        )
    completed = _material_directory(learner.learner_id, material) / retry.run_id.hex
    receipt = json.loads((completed / "completion.json").read_text())
    assert (
        receipt["reused_from_run"] is None
        and receipt["evidence_reused_from_runs"] == []
    )


@pytest.mark.parametrize("thinking", [True, False])
def test_material_semantics_thinking_switch_is_the_only_generation_freedom(thinking):
    from pathlib import Path
    from runtime.infra.material_runtime import validate_runtime_lock

    lock = json.loads(
        (Path(__file__).parents[4] / "local_ai/runtime-lock.json").read_text()
    )
    assert lock["material_review"]["generation"]["chat_template_kwargs"] == {
        "enable_thinking": False
    }
    lock["material_semantics"]["generation"]["chat_template_kwargs"][
        "enable_thinking"
    ] = thinking
    validate_runtime_lock(lock)
    for task, key, value in (
        ("material_semantics", "temperature", 0.7),
        ("material_semantics", "top_k", 32),
        ("material_review", "top_p", 0.9),
    ):
        changed = deepcopy(lock)
        changed[task]["generation"][key] = value
        with pytest.raises(Exception):
            validate_runtime_lock(changed)
