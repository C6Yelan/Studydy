"""真 DB 刪除、去重、每日上限與跨裝置成就領取。

對象：runtime.learning.learning_retention 的學習保留紀錄與領取判定。
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier

from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.tests.product_fixtures import closed_loop, ORIGIN, _app
from backend.tests.assessment_fixtures import concept_fixture, create, finish, answer
from backend.tests.cards_test_support import ready_cards
from backend.tests.learning_activity_test_support import (
    TAIPEI,
    activity,
    ready_podcast,
    rhythm,
)
from runtime.cards import card_reviews, card_sets
from runtime.podcast import podcasts, podcast_progress
from runtime.materials.material_discard import request_material_discard
from runtime.learning.learning_retention import claim_celebrations
from runtime.storage.database import database_session

import pytest


pytestmark = pytest.mark.integration


def test_material_deletion_preserves_xp_counts_days_and_earned_badges(closed_loop):
    f = concept_fixture(closed_loop, 2)
    owner, material, dsn = f["learner"].learner_id, f["source"].material_id, f["dsn"]
    identity = create(f)
    finish(f)
    answer(f, identity)
    cards, ids = ready_cards(f)
    card_reviews.submit_review(owner, cards, ids[0], "remembered", 0, "mark", dsn=dsn)
    podcast = ready_podcast(f)
    now = datetime.now(TAIPEI)
    for index in range(6):
        podcast_progress.save_progress(
            owner,
            podcast,
            0,
            60 * (index + 1),
            60,
            dsn=dsn,
            now=now - timedelta(minutes=6 - index),
        )
    before, days = activity(f), rhythm(f)
    assert before["xp"]["total"] > 0
    assert request_material_discard(owner, material, dsn=dsn) == "removed"
    after = activity(f)
    assert after["xp"] == before["xp"]
    assert (after["total_answers"], after["total_correct"], after["streak_days"]) == (
        before["total_answers"],
        before["total_correct"],
        before["streak_days"],
    )
    assert rhythm(f)["days"] == days["days"]
    earned = {
        b["badge_id"]: b["earned_on"] for b in before["badges"]["items"] if b["earned"]
    }
    assert all(
        b["earned"] and b["earned_on"] == earned[b["badge_id"]]
        for b in after["badges"]["items"]
        if b["badge_id"] in earned
    )
    with database_session(dsn) as db:
        saved = str(
            db.execute(
                text(
                    "SELECT metrics FROM learning_retained_days WHERE learner_id=:owner"
                ),
                {"owner": owner},
            ).all()
        )
        assert (
            "question" not in saved
            and "rating" not in saved
            and "paragraph" not in saved
        )


def test_deleted_cards_preserve_cross_card_gap_without_double_counting(closed_loop):
    f = concept_fixture(closed_loop, 2)
    owner, dsn = f["learner"].learner_id, f["dsn"]
    cards, ids = ready_cards(f)
    second = card_sets.create_card_set(
        owner,
        f["source"].material_id,
        f["document"]["revision"],
        "second",
        ids,
        "second",
        dsn=dsn,
    )["card_set_id"]
    with database_session(dsn) as db:
        # 直接讓第二組可作標記，測試只需要兩組卡上的事件，不需重新生成卡面。
        db.execute(
            text("UPDATE card_sets SET status='ready' WHERE card_set_id=:id"),
            {"id": second},
        )
    now = datetime.now(TAIPEI) - timedelta(minutes=1)
    card_reviews.submit_review(
        owner, cards, ids[0], "remembered", 0, "old", dsn=dsn, now=now
    )
    card_sets.delete_card_set(owner, cards, dsn=dsn)
    card_reviews.submit_review(
        owner,
        second,
        ids[0],
        "remembered",
        0,
        "new",
        dsn=dsn,
        now=now + timedelta(seconds=1),
    )
    view = activity(f)
    assert view["xp"]["sources"]["cards"] == 2
    card_sets.delete_card_set(owner, cards, dsn=dsn)
    assert activity(f)["xp"] == view["xp"]
    card_sets.delete_card_set(owner, second, dsn=dsn)
    assert activity(f)["xp"] == view["xp"]


def test_podcast_deletion_preserves_seconds_and_daily_cap(closed_loop):
    f = concept_fixture(closed_loop, 2)
    owner, dsn = f["learner"].learner_id, f["dsn"]
    podcast = ready_podcast(f)
    day = datetime.now(TAIPEI).date()
    with database_session(dsn) as db:
        # 直接建立超過每日採計上限的收聽日，保留原秒數供刪除前後核對。
        db.execute(
            text(
                "INSERT INTO podcast_listening_days (learner_id,podcast_id,episode_index,listened_on,listened_seconds,updated_at) VALUES (:owner,:podcast,0,:day,3900,now())"
            ),
            {"owner": owner, "podcast": podcast, "day": day},
        )
    before = activity(f)
    assert before["xp"]["sources"]["podcast"] == 60
    podcasts.delete_podcast(owner, podcast, dsn=dsn)
    assert activity(f)["xp"] == before["xp"]
    assert (
        next(d for d in rhythm(f)["days"] if d["date"] == day)["listened_seconds"]
        == 3900
    )
    podcasts.delete_podcast(owner, podcast, dsn=dsn)
    assert activity(f)["xp"] == before["xp"]


def test_celebrations_are_claimed_atomically_and_initial_baseline_is_seen(
    closed_loop, tmp_path, monkeypatch
):
    f = concept_fixture(closed_loop, 2)
    owner, dsn = f["learner"].learner_id, f["dsn"]
    identity = create(f)
    finish(f)
    answer(f, identity)
    barrier = Barrier(2)

    def claim():
        barrier.wait()
        with database_session(dsn) as db:
            return claim_celebrations(db, owner)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: claim(), range(2)))
    assert sum("first_answer" in item["badge_ids"] for item in results) == 1
    assert sum(item["level"] is not None for item in results) <= 1
    with database_session(dsn) as db:
        # 重建首次載入時尚未建立基準的狀態，驗證既有成就會被標為已讀。
        db.execute(
            text(
                "UPDATE learning_celebrations SET baseline_pending=true WHERE learner_id=:owner"
            ),
            {"owner": owner},
        )
        db.execute(
            text("UPDATE learning_awards SET seen=false WHERE learner_id=:owner"),
            {"owner": owner},
        )
        assert claim_celebrations(db, owner) == {
            "schema": "celebration-claim/v1",
            "level": None,
            "badge_ids": [],
        }
    client = TestClient(_app(dsn, tmp_path, monkeypatch), base_url=ORIGIN)
    client.cookies.set("studydy_session", f["token"])
    response = client.post(
        "/v1/learning-activity/celebrations/claim",
        headers={"Origin": ORIGIN},
        json={"schema": "celebration-claim/v1"},
    )
    assert response.status_code == 200 and response.json()["badge_ids"] == []


def test_card_and_stage_caps_are_applied_after_combining_deleted_sources(closed_loop):
    from runtime.sources.source_normalization import create_draft

    f = concept_fixture(closed_loop, 2)
    owner, dsn = f["learner"].learner_id, f["dsn"]
    now = datetime.now(TAIPEI) - timedelta(minutes=3)
    concept = f["document"]["concepts"][0]["concept_id"]
    cards = []
    # 用已可標記的卡組累積到每日上限，省略與事件計算無關的卡面生成。
    for index in range(25):
        card = card_sets.create_card_set(
            owner,
            f["source"].material_id,
            f["document"]["revision"],
            "cap",
            [concept],
            f"cap-{index}",
            dsn=dsn,
        )["card_set_id"]
        with database_session(dsn) as db:
            db.execute(
                text("UPDATE card_sets SET status='ready' WHERE card_set_id=:id"),
                {"id": card},
            )
        cards.append(card)
        card_reviews.submit_review(
            owner,
            card,
            concept,
            "remembered",
            0,
            str(index),
            dsn=dsn,
            now=now + timedelta(seconds=4 * index),
        )
    assert activity(f)["xp"]["sources"]["cards"] == 40
    for card in cards:
        card_sets.delete_card_set(owner, card, dsn=dsn)
    assert activity(f)["xp"]["sources"]["cards"] == 40
    materials = [create_draft(owner, "stage", f"stage-{i}", dsn=dsn) for i in range(4)]
    with database_session(dsn) as db:
        # 直接建立不同教材的達標事件，讓測試聚焦在刪除後的每日合計。
        for material in materials:
            db.execute(
                text(
                    "INSERT INTO goal_milestones (learner_id,material_id,kind,day,created_at) VALUES (:owner,:material,'stage',:day,now())"
                ),
                {"owner": owner, "material": material, "day": now.date()},
            )
    assert activity(f)["xp"]["sources"]["goals"] == 45
    for material in materials[:3]:
        assert request_material_discard(owner, material, dsn=dsn) == "removed"
        assert activity(f)["xp"]["sources"]["goals"] == 45


def test_permanent_badge_stays_complete_when_current_measurement_returns_to_zero(
    closed_loop,
):
    from backend.tests.assessment_fixtures import create_other, other_model
    from learning_adaptation import assessment_sets

    f = concept_fixture(closed_loop, 20)
    group = create(f)
    finish(f)
    answer(f, group)
    before = activity(f)
    earned = next(
        b for b in before["badges"]["items"] if b["badge_id"] == "perfect_day"
    )
    assert earned["earned"] and earned["progress"] == earned["target"] == 1
    # 同日再答錯一題，當下已不符合「20題以上且全對」，但已取得徽章不能倒退。
    other = create_other(f)
    while work := assessment_sets.claim_set_work(dsn=f["dsn"]):
        assessment_sets.execute_set_work(work, dsn=f["dsn"], semantic_call=other_model)
    answer(f, other, wrong={1})
    after = activity(f)
    assert after["total_answers"] == 21 and after["total_correct"] == 20
    saved = next(b for b in after["badges"]["items"] if b["badge_id"] == "perfect_day")
    assert saved["earned"] and saved["earned_on"] == earned["earned_on"]
    assert saved["progress"] == saved["target"] == 1
    # 與前端learningBadge相同的公開契約，不能讓單一徽章拒收整份學習活動。
    for badge in after["badges"]["items"]:
        assert 0 <= badge["progress"] <= badge["target"] and badge["target"] > 0
        assert badge["earned"] == (badge["progress"] == badge["target"])
        assert badge["earned"] or badge["earned_on"] is None
