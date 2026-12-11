"""為 runtime.learning 的活動統計測試準備事件與可收聽的 Podcast。

主要內容：
- 以指定時間讀取活動和學習節奏。
- 提供已完成音訊的分集，讓案例寫入收聽進度。
環境：需隔離 PostgreSQL。
"""

from copy import deepcopy
from zoneinfo import ZoneInfo

from runtime.learning.learning_activity import learning_activity, learning_rhythm
from runtime.podcast import podcasts
from runtime.storage.database import database_session
from runtime.storage.tables import Podcast

TAIPEI = ZoneInfo("Asia/Taipei")


def activity(fixture, now=None):
    with database_session(fixture["dsn"]) as db:
        return learning_activity(db, fixture["learner"].learner_id, now=now)


def rhythm(fixture, period="week", now=None):
    with database_session(fixture["dsn"]) as db:
        return learning_rhythm(
            db, fixture["learner"].learner_id, period=period, now=now
        )


def ready_podcast(fixture):
    owner, dsn = fixture["learner"].learner_id, fixture["dsn"]
    identity = podcasts.create_podcast(
        owner,
        fixture["source"].material_id,
        fixture["document"]["revision"],
        "合成教學",
        [c["concept_id"] for c in fixture["document"]["concepts"]],
        "podcast",
        delivery="solo",
        dsn=dsn,
    )["podcast_id"]
    from backend.tests.podcast_test_support import complete

    complete(dsn)
    with database_session(dsn) as db:
        row = db.get(Podcast, identity)
        episodes = deepcopy(row.episodes)
        for episode in episodes:
            episode["audio"]["duration_seconds"] = 900
        row.episodes = episodes
    return identity
