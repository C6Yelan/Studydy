from runtime.cards import card_generation, card_sets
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


def create(fixture, key='cards'):
    owner, material, _, document, dsn, _ = fixture
    return card_sets.create_card_set(owner.learner_id, material.material_id, document['revision'],
        '卡組', [document['concepts'][0]['concept_id']], key, dsn=dsn)['card_set_id']


def finish(dsn, call):
    for _ in range(24):
        if not card_generation.step(dsn=dsn, call=call): return
    raise AssertionError('generation did not settle')


def response(path, body):
    assert path == '/semantics' and body['task'] == 'concept_card'
    if 'pages' not in body['schema']['properties']:
        return {'supported': True, 'core_preserved': True, 'issues': []}
    refs = [item['ref'] for item in body['request']['sources'] if item['kind'] == 'claim']
    return {'pages': [{'title': '堆疊的取出順序', 'layout': 'focus',
        'takeaway': {'text': '最後放入的元素最先取出。', 'source_refs': refs},
        'blocks': [{'heading': 'LIFO', 'text': '依後進先出順序取出元素。', 'icon': 'list-check', 'source_refs': refs}], 'links': []}], 'details_refs': []}
