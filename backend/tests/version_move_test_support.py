"""為教材改版承接測試準備學習紀錄和新版內容。

主要內容：
- 建立合成新版及已作答、已讀卡組等舊版狀態。
- 讀取課程、卡片及活動快照供新舊版比對。
環境：需隔離 PostgreSQL。
"""

from copy import deepcopy
from uuid import uuid4

import psycopg
import pymupdf

from backend.tests.assessment_fixtures import answer, concept_fixture, create, finish
from backend.tests.product_fixtures import publish_fixture_structure
from runtime.cards import card_generation, card_reviews, card_sets
from runtime.learning.learning_activity import learning_activity, learning_rhythm
from runtime.materials.material_processing import (
    _record_progress,
    claim_next_material_processing_run,
)
from runtime.sources.source_normalization import (
    normalize_next,
    read_sources,
    upload_source,
)
from runtime.sources.source_revisions import create_revision
from runtime.storage.database import database_session


def new_revision(fixture, mutation):
    """以追加來源產生新版本；mutation 改寫舊概念，模擬新版改寫的結果。"""
    owner, material, dsn = (
        fixture["learner"].learner_id,
        fixture["source"].material_id,
        fixture["dsn"],
    )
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
        evidence_id="extra-evidence",
        exact_text="Extra topic uses NEW.",
        page=document["page_count"],
        block_order=0,
    )
    evidence["source_locator"]["page"] = document["page_count"]
    document["evidence"].append(evidence)
    document["concepts"].append(
        {
            "concept_id": "extra-concept",
            "label": "Extra topic",
            "aliases": [],
            "claims": [
                {
                    "claim_id": "extra-claim",
                    "text": evidence["exact_text"],
                    "projection": "localized_meaning_v2",
                    "evidence_refs": [evidence["evidence_id"]],
                    "source_spans": [
                        {
                            "evidence_id": evidence["evidence_id"],
                            "quote": evidence["exact_text"],
                        }
                    ],
                }
            ],
        }
    )
    signals = next(c for c in document["concepts"] if c["label"] == "Signals")
    if mutation == "rewrite":
        # 新版改寫名稱與重點文字，原文區塊不變。
        signals["label"] = "Signal codes"
        for index, claim in enumerate(signals["claims"]):
            claim["text"] = f"Signal {index} is sent with code{index}."
    elif mutation == "split":
        first, second = deepcopy(signals), deepcopy(signals)
        first.update(
            concept_id="first-signal",
            label="First signal",
            claims=signals["claims"][:1],
        )
        second.update(
            concept_id="second-signal",
            label="Second signal",
            claims=signals["claims"][1:],
        )
        document["concepts"] = [c for c in document["concepts"] if c is not signals] + [
            first,
            second,
        ]
    for stage in ("evidence", "semantics", "publishing"):
        _record_progress(
            run.run_id, stage, document["page_count"], document["page_count"], dsn=dsn
        )
    publish_fixture_structure(owner, material, run.run_id, document, dsn=dsn)
    return document


def card_response(path, body):
    """合成卡面設計與核對回應（同 runtime/cards/test_card_generation.py），不呼叫模型。"""
    assert path == "/semantics" and body["task"] == "concept_card"
    if "pages" not in body["schema"]["properties"]:
        return {"supported": True, "core_preserved": True, "issues": []}
    refs = [
        item["ref"] for item in body["request"]["sources"] if item["kind"] == "claim"
    ]
    return {
        "pages": [
            {
                "title": "訊號代碼",
                "layout": "focus",
                "takeaway": {"text": "每個訊號使用自己的代碼。", "source_refs": refs},
                "blocks": [
                    {
                        "heading": "代碼",
                        "text": "依訊號選用代碼。",
                        "icon": "list-check",
                        "source_refs": refs,
                    }
                ],
                "links": [],
            }
        ],
        "details_refs": [],
    }


def finish_cards(dsn, calls):
    def call(path, body):
        calls.append(body["request"]["sources"][0]["text"])
        return card_response(path, body)

    for _ in range(20):
        if not card_generation.step(dsn=dsn, call=call):
            return
    raise AssertionError("card generation did not settle")


def learned(closed_loop):
    """舊版：Signals 已完成、兩張卡都已生成，Signals 標記過一次。"""
    fixture = concept_fixture(closed_loop, 2)
    owner, dsn = fixture["learner"].learner_id, fixture["dsn"]
    root = create(fixture)
    finish(fixture)
    answer(fixture, root)
    ids = [c["concept_id"] for c in fixture["document"]["concepts"]]
    old_set = card_sets.create_card_set(
        owner,
        fixture["source"].material_id,
        fixture["document"]["revision"],
        "訊號卡",
        ids,
        "cards",
        dsn=dsn,
    )["card_set_id"]
    finish_cards(dsn, [])
    signals = fixture["concept"]["concept_id"]
    card_reviews.submit_review(
        owner, old_set, signals, "remembered", 0, "old-review", dsn=dsn
    )
    return fixture, old_set


def activity(fixture):
    with database_session(fixture["dsn"]) as db:
        owner = fixture["learner"].learner_id
        # 本週學習節奏與學習活動一起比對。
        return {
            **learning_activity(db, owner),
            "week": learning_rhythm(db, owner, period="week")["days"],
        }


def snapshot(fixture, old_set):
    with psycopg.connect(fixture["dsn"]) as db:
        return {
            "set": db.execute(
                "SELECT knowledge_structure_revision, concept_ids, version, status, generation "
                "FROM card_sets WHERE card_set_id=%s",
                (old_set,),
            ).fetchone(),
            "states": db.execute(
                "SELECT * FROM card_review_states WHERE card_set_id=%s ORDER BY concept_id",
                (old_set,),
            ).fetchall(),
            "events": db.execute("SELECT count(*) FROM card_review_events").fetchone(),
            "answers": db.execute("SELECT count(*) FROM answer_events").fetchone(),
            "study": db.execute(
                "SELECT * FROM study_sessions WHERE study_session_id=%s",
                (fixture["study"].study_session_id,),
            ).fetchone(),
        }
