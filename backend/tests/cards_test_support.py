from runtime.cards import card_sets
from runtime.storage.database import database_session
from runtime.storage.tables import CardSet


def ready_cards(fixture):
    ids = [c["concept_id"] for c in fixture["document"]["concepts"]]
    saved = card_sets.create_card_set(
        fixture["learner"].learner_id, fixture["source"].material_id, fixture["document"]["revision"],
        "複習", ids, "cards", dsn=fixture["dsn"],
    )
    with database_session(fixture["dsn"]) as db:
        db.get(CardSet, saved["card_set_id"]).status = "ready"
    return saved["card_set_id"], ids
