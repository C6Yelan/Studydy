"""教材新版承接的真 DB／API：預覽、確認、冪等重送、無法對應、舊版保留、帳號隔離與 XP 不重算。

對象：runtime.materials.version_moves 與學習狀態跨版讀取。
"""

from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from backend.tests.assessment_fixtures import answer, create_other, other_model
from backend.tests.version_move_test_support import (
    activity,
    finish_cards,
    learned,
    new_revision,
    snapshot,
)
from learning_adaptation import assessment_sets as sets
from backend.tests.product_fixtures import (
    HEADERS,
    ORIGIN,
    _app,
    closed_loop,
    seed_study_session,
)
from learning_adaptation.learner_progress import derive_learner_progress
from runtime.cards import card_reviews, card_sets
from runtime.materials import version_moves
from runtime.accounts.learner_session import register_account


pytestmark = pytest.mark.integration


def test_preview_then_move_cards_and_progress_without_touching_the_old_version(
    closed_loop,
):
    fixture, old_set = learned(closed_loop)
    learner, dsn = fixture["learner"], fixture["dsn"]
    owner, material = learner.learner_id, fixture["source"].material_id
    assert (
        version_moves.preview_version_move(learner, material, dsn=dsn)["card_sets"]
        == []
    )
    document = new_revision(fixture, "rewrite")
    head = document["revision"]
    before_xp = activity(fixture)
    before = snapshot(fixture, old_set)
    old_progress = derive_learner_progress(
        learner, fixture["study"].study_session_id, dsn=dsn
    )

    preview = version_moves.preview_version_move(learner, material, dsn=dsn)
    assert preview["to_revision"] == head and preview["preview_digest"].startswith(
        "version-move:sha256:"
    )
    (item,) = preview["card_sets"]
    assert item["card_set_id"] == old_set and item["movable"] and item["unmapped"] == []
    assert {(m["from_label"], m["to_label"], m["basis"]) for m in item["mapped"]} == {
        ("Signals", "Signal codes", "evidence"),
        ("Other topic", "Other topic", "evidence"),
    }
    # 只有 Signals 有標記；Other topic 的來源輸入沒變，卡面直接沿用。
    assert (item["carried_reviews"], item["reused_designs"], item["target_count"]) == (
        1,
        1,
        2,
    )
    study = preview["study"]
    assert study["target_study_session_id"] is None and study["completed_count"] == 1
    assert [(c["label"], c["from_labels"]) for c in study["carried"]] == [
        ("Signal codes", ["Signals"])
    ]
    assert (
        study["not_carried"] == []
        and study["current_concept"]["label"] == "Signal codes"
    )
    # 預覽是唯讀的。
    assert snapshot(fixture, old_set) == before

    result = version_moves.execute_version_move(
        learner,
        material,
        head,
        [old_set],
        True,
        preview["preview_digest"],
        "move-1",
        dsn=dsn,
    )
    assert result["schema"] == "version-move/v1" and result["to_revision"] == head
    (moved,) = result["card_sets"]
    assert moved["from_card_set_id"] == str(old_set) and moved["status"] == "pending"
    # 重送同一個鍵取得同一結果，不會再建立卡組或學習。
    assert (
        version_moves.execute_version_move(
            learner,
            material,
            head,
            [old_set],
            True,
            preview["preview_digest"],
            "move-1",
            dsn=dsn,
        )
        == result
    )
    with pytest.raises(card_sets.CardSetError, match="^IDEMPOTENCY_CONFLICT$"):
        version_moves.execute_version_move(
            learner,
            material,
            head,
            [],
            True,
            preview["preview_digest"],
            "move-1",
            dsn=dsn,
        )
    with pytest.raises(card_sets.CardSetError, match="^VERSION_MOVE_STALE$"):
        version_moves.execute_version_move(
            learner,
            material,
            head,
            [old_set],
            True,
            preview["preview_digest"],
            "move-2",
            dsn=dsn,
        )
    with psycopg.connect(dsn) as db:
        assert db.execute(
            "SELECT count(*) FROM card_sets WHERE material_id=%s", (material,)
        ).fetchone() == (2,)
        assert db.execute(
            "SELECT count(*) FROM study_sessions WHERE material_id=%s", (material,)
        ).fetchone() == (2,)
        assert db.execute("SELECT count(*) FROM material_version_moves").fetchone() == (
            1,
        )
    after = version_moves.preview_version_move(learner, material, dsn=dsn)
    assert (after["card_sets"], after["study"], after["preview_digest"]) == (
        [],
        None,
        None,
    )

    # 舊版卡組、標記、事件與學習都沒有被改寫。
    assert snapshot(fixture, old_set) == before
    assert (
        derive_learner_progress(learner, fixture["study"].study_session_id, dsn=dsn)
        == old_progress
    )
    new_set = moved["card_set_id"]
    listed = {
        s["card_set_id"]: s
        for s in card_sets.list_card_sets(owner, dsn=dsn)["card_sets"]
    }
    assert str(listed[old_set]["moved_to_card_set_id"]) == new_set
    assert listed[old_set]["is_current_revision"] is False
    view = card_sets.read_card_study(owner, new_set, dsn=dsn)
    assert view["knowledge_structure_revision"] == head and view["is_current_revision"]
    assert [c["label"] for c in view["navigation"]] == ["Signal codes", "Other topic"]
    assert view["generation"]["completed"] == 1 and view["generation"]["cached"] == 1
    signal_codes = view["navigation"][0]["concept_id"]
    with psycopg.connect(dsn) as db:
        state = db.execute(
            "SELECT review_count, last_reviewed_at, last_rating FROM card_review_states "
            "WHERE card_set_id=%s",
            (new_set,),
        ).fetchall()
        old_state = db.execute(
            "SELECT review_count, last_reviewed_at, last_rating FROM card_review_states "
            "WHERE card_set_id=%s",
            (old_set,),
        ).fetchall()
    assert state == old_state and len(state) == 1

    # 舊卡組不再出現在標記統計；新版卡組只為改寫過的 Signals 重新製作卡面。
    assert all(
        s["card_set_id"] != old_set
        for s in card_reviews.review_summary(owner, dsn=dsn)["sets"]
    )
    calls = []
    finish_cards(dsn, calls)
    assert len(calls) == 2 and all("code" in text for text in calls)
    summary = card_reviews.review_summary(owner, dsn=dsn)
    assert [{**s, "card_set_id": str(s["card_set_id"])} for s in summary["sets"]] == [
        {
            "card_set_id": new_set,
            "card_count": 2,
            "forgot_count": 0,
            "remembered_count": 1,
        }
    ]

    progress = derive_learner_progress(learner, result["study_session_id"], dsn=dsn)
    states = {s.label: s.status for s in progress.concept_states}
    assert (
        states["Signal codes"] == "completed" and states["Other topic"] == "not_started"
    )
    assert progress.current_concept_id == signal_codes

    # 承接不產生作答或標記事件，XP、徽章與連續天數都不變。
    moved_xp = activity(fixture)
    for key in ("xp", "badges", "streak_days", "total_answers", "week"):
        assert moved_xp[key] == before_xp[key], key
    # 同一天在新版卡組再標同一張卡：仍是同一張卡，標記張數與 XP 都不重複計算。
    card_reviews.submit_review(
        owner, new_set, signal_codes, "remembered", 1, "new-review", dsn=dsn
    )
    reviewed = activity(fixture)
    assert reviewed["xp"]["sources"]["cards"] == before_xp["xp"]["sources"]["cards"]
    assert reviewed["week"] == before_xp["week"]

    # 刪除新版卡組後，舊卡組可以再次移到新版。
    card_sets.delete_card_set(owner, new_set, dsn=dsn)
    assert activity(fixture)["xp"] == reviewed["xp"]
    again = version_moves.preview_version_move(learner, material, dsn=dsn)
    assert [s["card_set_id"] for s in again["card_sets"]] == [old_set] and again[
        "study"
    ] is None


def test_preview_reuses_verified_structures_but_still_reads_current_records(
    closed_loop, monkeypatch
):
    """預覽沿用已驗證結構推導的對應；卡組與標記仍即時讀取，確認承接時重新驗證結構。"""
    fixture, old_set = learned(closed_loop)
    learner, dsn = fixture["learner"], fixture["dsn"]
    owner, material = learner.learner_id, fixture["source"].material_id
    head = new_revision(fixture, "rewrite")["revision"]
    first = version_moves.preview_version_move(learner, material, dsn=dsn)
    reads = []
    original = version_moves._read_verified_document
    monkeypatch.setattr(
        version_moves,
        "_read_verified_document",
        lambda *args, **kwargs: reads.append(kwargs.get("lock"))
        or original(*args, **kwargs),
    )
    assert (
        version_moves.preview_version_move(learner, material, dsn=dsn) == first
        and reads == []
    )
    # 之後標記另一張卡：預覽即時反映新的標記，不沿用先前結果。
    other = next(
        c["concept_id"]
        for c in fixture["document"]["concepts"]
        if c["concept_id"] != fixture["concept"]["concept_id"]
    )
    card_reviews.submit_review(
        owner, old_set, other, "remembered", 0, "later-review", dsn=dsn
    )
    changed = version_moves.preview_version_move(learner, material, dsn=dsn)
    assert reads == [] and first["card_sets"][0]["carried_reviews"] == 1
    assert changed["card_sets"][0]["carried_reviews"] == 2
    version_moves.execute_version_move(
        learner,
        material,
        head,
        [old_set],
        True,
        changed["preview_digest"],
        "cached-move",
        dsn=dsn,
    )
    assert True in reads


def test_unmapped_concepts_are_listed_and_not_carried(closed_loop):
    fixture, old_set = learned(closed_loop)
    learner, dsn = fixture["learner"], fixture["dsn"]
    material = fixture["source"].material_id
    document = new_revision(fixture, "split")
    preview = version_moves.preview_version_move(learner, material, dsn=dsn)
    (item,) = preview["card_sets"]
    assert [(m["from_label"], m["to_label"]) for m in item["mapped"]] == [
        ("Other topic", "Other topic")
    ]
    assert [(u["label"], u["reason"]) for u in item["unmapped"]] == [
        ("Signals", "split")
    ]
    assert item["carried_reviews"] == 0 and item["target_count"] == 1
    study = preview["study"]
    assert study["carried"] == [] and study["current_concept"] is None
    assert [(u["label"], u["reason"]) for u in study["not_carried"]] == [
        ("Signals", "split")
    ]
    before_xp = activity(fixture)
    result = version_moves.execute_version_move(
        learner,
        material,
        document["revision"],
        [old_set],
        True,
        preview["preview_digest"],
        "split-move",
        dsn=dsn,
    )
    progress = derive_learner_progress(learner, result["study_session_id"], dsn=dsn)
    with psycopg.connect(dsn) as db:
        assert db.execute(
            "SELECT completed_concept_ids FROM study_session_moves"
        ).fetchall() == [([],)]
    # 概念層級不承接；未改寫的重點仍依既有規則沿用作答證據（inherited_progress）。
    states = {s.label: s for s in progress.concept_states}
    assert states["First signal"].attempts == states["Second signal"].attempts == 1
    # 目前概念對不到時，新版學習從新版學習路徑的第一個概念開始。
    assert (
        progress.current_concept_id
        == document["initial_learning_path"][0]["concept_id"]
    )
    assert activity(fixture)["xp"] == before_xp["xp"]


def test_api_boundaries_and_owner_isolation(closed_loop, tmp_path, monkeypatch):
    fixture, old_set = learned(closed_loop)
    material = fixture["source"].material_id
    document = new_revision(fixture, "rewrite")
    url = f"/v1/materials/{material}/version-move"
    client = TestClient(_app(fixture["dsn"], tmp_path, monkeypatch), base_url=ORIGIN)
    assert client.get(url).status_code == 401
    client.cookies.set("studydy_session", fixture["token"])
    preview = client.get(url)
    assert preview.status_code == 200, preview.json()
    assert preview.json()["schema"] == "version-move-preview/v2"
    body = {
        "schema": "version-move-create/v1",
        "to_revision": document["revision"],
        "card_set_ids": [str(old_set)],
        "include_study": True,
        "preview_digest": preview.json()["preview_digest"],
    }
    keyed = {**HEADERS, "Idempotency-Key": "api-move"}
    assert client.post(url, json=body, headers=HEADERS).status_code == 400
    for change in [
        {"schema": "x"},
        {"include_study": "yes"},
        {"preview_digest": "nope"},
        {"extra": 1},
        {"card_set_ids": ["not-a-uuid"]},
    ]:
        assert (
            client.post(url, headers=keyed, json={**body, **change}).status_code == 400
        ), change
    stale = client.post(
        url,
        headers={**HEADERS, "Idempotency-Key": "stale"},
        json={**body, "preview_digest": "version-move:sha256:" + "0" * 64},
    )
    assert (
        stale.status_code == 409 and stale.json()["reason_code"] == "VERSION_MOVE_STALE"
    )

    other = register_account(
        f"other_{uuid4().hex[:8]}@example.com",
        "Synthetic test password 42",
        dsn=fixture["dsn"],
    )
    foreign = TestClient(_app(fixture["dsn"], tmp_path, monkeypatch), base_url=ORIGIN)
    foreign.cookies.set("studydy_session", other.raw_token)
    assert foreign.get(url).status_code == 404
    assert foreign.post(url, headers=keyed, json=body).status_code == 404

    saved = client.post(url, headers=keyed, json=body)
    assert saved.status_code == 200, saved.json()
    assert client.post(url, headers=keyed, json=body).json() == saved.json()
    assert client.get(url).json()["card_sets"] == []
    # 他人的標記統計與卡組清單看不到承接結果。
    assert foreign.get("/v1/card-reviews").json()["sets"] == []


def test_concurrent_confirmations_move_once(closed_loop):
    from concurrent.futures import ThreadPoolExecutor

    fixture, old_set = learned(closed_loop)
    learner, dsn = fixture["learner"], fixture["dsn"]
    material = fixture["source"].material_id
    document = new_revision(fixture, "rewrite")
    digest = version_moves.preview_version_move(learner, material, dsn=dsn)[
        "preview_digest"
    ]

    def confirm(key):
        try:
            return version_moves.execute_version_move(
                learner,
                material,
                document["revision"],
                [old_set],
                True,
                digest,
                key,
                dsn=dsn,
            )["move_id"]
        except card_sets.CardSetError as error:
            return str(error)

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(confirm, ["same", "same", "other"]))
    # 同一個鍵的兩次送出取得同一筆結果；先後另一個鍵看到已承接的預覽而被拒絕。
    stale = "VERSION_MOVE_STALE"
    assert (results[0] == results[1] != stale and results[2] == stale) or (
        results[0] == results[1] == stale and results[2] != stale
    )
    with psycopg.connect(dsn) as db:
        assert db.execute("SELECT count(*) FROM material_version_moves").fetchone() == (
            1,
        )
        assert db.execute("SELECT count(*) FROM card_set_moves").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM study_session_moves").fetchone() == (1,)


def test_preview_explains_concepts_already_completed_in_the_new_material(closed_loop):
    fixture, _ = learned(closed_loop)
    other = create_other(fixture)
    while work := sets.claim_set_work(dsn=fixture["dsn"]):
        sets.execute_set_work(work, dsn=fixture["dsn"], semantic_call=other_model)
    answer(fixture, other)
    document = new_revision(fixture, "rewrite")
    seed_study_session(
        fixture["learner"],
        fixture["source"].material_id,
        document["revision"],
        "open-current-material",
        dsn=fixture["dsn"],
    )
    preview = version_moves.preview_version_move(
        fixture["learner"], fixture["source"].material_id, dsn=fixture["dsn"]
    )
    study = preview["study"]
    assert study["completed_count"] == 2
    assert [(row["label"], row["from_labels"]) for row in study["carried"]] == [
        ("Signal codes", ["Signals"])
    ]
    assert [
        (row["label"], row["from_labels"]) for row in study["already_completed"]
    ] == [("Other topic", ["Other topic"])]
    assert study["not_carried"] == []


@pytest.mark.parametrize("mutation", ["same", "split"])
def test_preview_explains_read_only_study_outcomes_without_offering_a_move(
    closed_loop, mutation
):
    fixture, old_set = learned(closed_loop)
    learner, material, dsn = (
        fixture["learner"],
        fixture["source"].material_id,
        fixture["dsn"],
    )
    document = new_revision(fixture, mutation)
    seed_study_session(
        learner, material, document["revision"], "current-study", dsn=dsn
    )
    preview = version_moves.preview_version_move(learner, material, dsn=dsn)
    study = preview["study"]
    assert (
        study["completed_count"] == 1
        and study["movable"] is False
        and study["carried"] == []
    )
    if mutation == "same":
        assert [
            (row["label"], row["from_labels"]) for row in study["already_completed"]
        ] == [("Signals", ["Signals"])]
    else:
        assert [(row["label"], row["reason"]) for row in study["not_carried"]] == [
            ("Signals", "split")
        ]
    with pytest.raises(version_moves.VersionMoveError, match="REQUEST_INVALID"):
        version_moves.execute_version_move(
            learner,
            material,
            document["revision"],
            [old_set],
            True,
            preview["preview_digest"],
            "no-study-move",
            dsn=dsn,
        )
    result = version_moves.execute_version_move(
        learner,
        material,
        document["revision"],
        [old_set],
        False,
        preview["preview_digest"],
        "cards-only",
        dsn=dsn,
    )
    assert result["study_session_id"] is None


def test_automatic_update_with_only_read_only_progress_needs_no_move(closed_loop):
    fixture, old_set = learned(closed_loop)
    learner, material, dsn = (
        fixture["learner"],
        fixture["source"].material_id,
        fixture["dsn"],
    )
    card_sets.delete_card_set(learner.learner_id, old_set, dsn=dsn)
    document = new_revision(fixture, "same")
    seed_study_session(
        learner, material, document["revision"], "current-study", dsn=dsn
    )
    preview = version_moves.preview_version_move(learner, material, dsn=dsn)
    assert preview["card_sets"] == [] and preview["study"]["movable"] is False
    assert preview["preview_digest"] is None
    assert version_moves.run_next(dsn=dsn)
    after = version_moves.preview_version_move(learner, material, dsn=dsn)
    assert after["automatic_move"]["status"] == "completed"
    assert after["automatic_move"]["move_id"] is None
    with psycopg.connect(dsn) as db:
        assert db.execute("SELECT count(*) FROM material_version_moves").fetchone() == (
            0,
        )
