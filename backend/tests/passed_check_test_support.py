"""為跨版檢測承接測試準備已作答的 learning_adaptation 題組。

主要內容：
- 建立新來源版本並選擇是否開啟新版學習。
- 支援初次檢測和補強完成的合成作答，供案例比對兩版結果。
環境：需隔離 PostgreSQL。
"""

from copy import deepcopy
from uuid import uuid4

import pymupdf

from backend.tests.assessment_fixtures import (
    answer,
    concept_fixture,
    create,
    finish,
    read,
    supplement,
)
from backend.tests.product_fixtures import publish_fixture_structure, seed_study_session
from runtime.materials.material_processing import (
    claim_next_material_processing_run,
    _record_progress,
)
from runtime.sources.source_normalization import (
    upload_source,
    normalize_next,
    read_sources,
)
from runtime.sources.source_revisions import create_revision


def append_revision(fixture, *, mutation=None, create_session=True):
    owner = fixture["learner"].learner_id
    material = fixture["source"].material_id
    dsn = fixture["dsn"]
    old = fixture["document"]
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((72, 72), "Extra topic uses NEW.")
        payload = pdf.tobytes()
    source_id = upload_source(
        owner,
        material,
        payload,
        "Additional.pdf",
        "application/pdf",
        str(uuid4()),
        dsn=dsn,
    )
    assert normalize_next(dsn=dsn)
    source = next(
        s
        for s in read_sources(owner, material, dsn=dsn)["sources"]
        if s["source_id"] == source_id
    )
    run = create_revision(
        owner,
        material,
        [source["normalization_id"]],
        str(uuid4()),
        fixture["settings"],
        base_revision=old["revision"],
        dsn=dsn,
    )
    assert claim_next_material_processing_run(dsn=dsn).run.run_id == run.run_id
    document = deepcopy(old)
    document["page_count"] += 1
    evidence = deepcopy(document["evidence"][0])
    evidence.update(
        evidence_id="additional-evidence",
        exact_text="Extra topic uses NEW.",
        page=document["page_count"],
        block_order=0,
    )
    evidence["source_locator"]["page"] = document["page_count"]
    document["evidence"].append(evidence)
    claim = {
        "claim_id": "additional-claim",
        "text": evidence["exact_text"],
        "projection": "localized_meaning_v2",
        "evidence_refs": [evidence["evidence_id"]],
        "source_spans": [
            {"evidence_id": evidence["evidence_id"], "quote": evidence["exact_text"]}
        ],
    }
    target = next(c for c in document["concepts"] if c["label"] == "Signals")
    if mutation == "added_point":
        target["claims"].append(claim)
    else:
        document["concepts"].append(
            {
                "concept_id": "additional-concept",
                "label": "Extra topic",
                "aliases": [],
                "claims": [claim],
            }
        )
    if mutation == "changed_text":
        target["claims"][0]["text"] = "Signal 0 uses code0 for signaling."
    elif mutation == "ambiguous":
        duplicate = deepcopy(target)
        duplicate.update(concept_id="duplicate-concept", label="Another subject")
        document["concepts"].append(duplicate)
    for stage in ("evidence", "semantics", "publishing"):
        _record_progress(
            run.run_id, stage, document["page_count"], document["page_count"], dsn=dsn
        )
    publish_fixture_structure(owner, material, run.run_id, document, dsn=dsn)
    concept = next(c for c in document["concepts"] if c["label"] == "Signals")
    study = None
    if create_session:
        study = seed_study_session(
            fixture["learner"],
            material,
            document["revision"],
            str(uuid4()),
            current_concept_id=concept["concept_id"],
            dsn=dsn,
        )
    return {
        **fixture,
        "document": document,
        "run": run,
        "concept": concept,
        "study": study,
    }


def passed_fixture(closed_loop, *, count=1, remediation=False):
    fixture = concept_fixture(closed_loop, count)
    root = create(fixture)
    finish(fixture)
    answer(fixture, root, wrong={1} if remediation else set())
    if remediation:
        child = supplement(fixture, root)
        finish(fixture, "follow-up")
        answer(fixture, child)
        child = supplement(fixture, root)
        finish(fixture, "second-follow-up")
        answer(fixture, child)
    assert read(fixture, root)["cycle"]["outcome"] == "passed"
    return fixture, root
