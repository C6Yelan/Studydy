"""現行模型快照與完整性檢查的責任邊界；只用合成資料與隔離 DB。"""
from collections import Counter
from copy import deepcopy
from types import SimpleNamespace
from uuid import UUID

import pytest

from learning_adaptation import assessment_sets as sets, assessments
from learning_adaptation.learner_progress import derive_learner_progress
from content_identity import canonical_sha256
from runtime.materials import material_processing
from runtime.storage import artifacts
from runtime.storage.knowledge_structures import read_knowledge_structure, KnowledgeStructureStoreError
from runtime.storage.knowledge_reads import resolve_evidence_source
from runtime.storage.tables import Assessment, AssessmentSet, MaterialProcessingRun
from runtime.storage.database import database_session
from product_fixtures import closed_loop
from assessment_fixtures import concept_fixture, create, read, model_for, finish, answer


def test_each_product_uses_its_own_execution_snapshot(closed_loop, monkeypatch):
    learner, source, settings, document, dsn, token = closed_loop
    configured = deepcopy(settings)
    configured['runtime_lock']['semantic_service'].update(model_id='example/material-model', revision='a' * 40)
    f = concept_fixture((learner, source, configured, document, dsn, token), 1)
    f['settings']['runtime_lock']['semantic_service'].update(model_id='example/question-model', revision='b' * 40)
    root = create(f)
    finish(f)
    before = read(f, root)
    assert before['status'] == 'ready'
    assert f['document']['provenance']['model_id'] == 'example/material-model'
    with database_session(dsn) as session:
        group = session.get(AssessmentSet, root)
        assert group.runtime_lock_document['semantic_service']['model_id'] == 'example/question-model'
    # 目前設定再改變，也不得冒充已保存產物的生成身分。
    f['settings']['runtime_lock']['semantic_service']['model_id'] = 'example/next-model'
    assert read(f, root) == before
    assert read_knowledge_structure(learner.learner_id, f['source'].material_id,
                                    revision=f['document']['revision'], dsn=dsn).document == f['document']
    with database_session(dsn) as session:
        run = session.get(MaterialProcessingRun, f['run'].run_id)
        corrupt = deepcopy(run.runtime_lock_document)
        corrupt['semantic_service']['model_id'] = 'example/unrelated-model'
        run.runtime_lock_document = corrupt
    with pytest.raises(KnowledgeStructureStoreError):
        read_knowledge_structure(learner.learner_id, f['source'].material_id,
                                 revision=f['document']['revision'], dsn=dsn)


def test_rehashed_question_provenance_requires_current_contract_and_set_snapshot(closed_loop):
    f = concept_fixture(closed_loop, 1)
    root = create(f); finish(f)
    view = read(f, root)
    with database_session(f['dsn']) as session:
        row = session.get(Assessment, view['assessment_revisions'][0])
        expected = assessments._provenance(session.get(AssessmentSet, root))
        saved = SimpleNamespace(**{c.name: deepcopy(getattr(row, c.name)) for c in Assessment.__table__.columns})
    for field, value in [('model_id', 'example/forged-question-model'),
                         ('schema', 'assessment-generation-provenance/unsupported')]:
        changed = deepcopy(saved)
        changed.generation_provenance[field] = value
        public, private, provenance = (getattr(changed, name) for name in
                                       ('public_document', 'private_answer_document', 'generation_provenance'))
        core = lambda document: {k: v for k, v in document.items() if k != 'assessment_revision'}
        revision = 'assessment:sha256:' + canonical_sha256({
            'public': core(public), 'private_sha256': canonical_sha256(core(private)),
            'provenance_sha256': canonical_sha256(core(provenance)),
        })
        changed.assessment_revision = revision
        for document in (public, private, provenance):
            document['assessment_revision'] = revision
        with pytest.raises(assessments.AssessmentError, match='ASSESSMENT_UNAVAILABLE'):
            assessments._stored(changed, expected)


def test_map_progress_and_set_reads_do_not_hash_source_files(closed_loop, monkeypatch):
    f = concept_fixture(closed_loop, 2)
    root = create(f); finish(f); answer(f, root)
    def unexpected(*_args, **_kwargs):
        pytest.fail('metadata read opened a source file')
    monkeypatch.setattr(artifacts, '_verify_file', unexpected)
    read_knowledge_structure(f['learner'].learner_id, f['source'].material_id,
                             revision=f['document']['revision'], dsn=f['dsn'])
    assert read(f, root)['answered_count'] == 2
    assert derive_learner_progress(f['learner'], f['study'].study_session_id, dsn=f['dsn']).event_watermark == 2


def test_evidence_locator_hashes_only_the_mapping_it_uses(closed_loop, monkeypatch):
    learner, source, _, document, dsn, _ = closed_loop
    checked = []
    original = artifacts._verify_file
    def count(path, digest, size):
        checked.append(path.name)
        return original(path, digest, size)
    monkeypatch.setattr(artifacts, '_verify_file', count)
    resolved = resolve_evidence_source(learner.learner_id, source.material_id,
                                       document['revision'], document['evidence'][0]['evidence_id'], dsn=dsn)
    assert resolved['normalized_page'] == 1
    mapping = document['input_binding']['manifest']['items'][0]['mapping_artifact_id']
    assert checked == [UUID(mapping).hex]


@pytest.mark.parametrize('role', ['original', 'normalized', 'mapping'])
def test_artifact_verification_reuses_publication_transaction_and_keeps_pdf_boundary(closed_loop, monkeypatch, role):
    from runtime.sources.source_resolver import verify_source_files
    from runtime.storage.database import database_session

    learner, _, _, document, dsn, _ = closed_loop
    binding = document['input_binding']
    identity = UUID(binding['manifest']['items'][0][role + '_artifact_id'])
    with database_session(dsn) as db:
        monkeypatch.setattr(artifacts, 'database_session', lambda *_:
                            pytest.fail('Publication must not open a nested artifact session'))
        verify_source_files(db, learner.learner_id, binding)
        if role == 'normalized':
            with artifacts.open_verified_artifact(learner.learner_id, identity, session=db, kind='normalized_pdf') as opened:
                assert opened.file.read(5) == b'%PDF-'
        else:
            with pytest.raises(artifacts.ArtifactError, match='^ARTIFACT_NOT_AVAILABLE$'):
                with artifacts.open_verified_artifact(learner.learner_id, identity, session=db, kind='normalized_pdf'):
                    pytest.fail('The PDF preview must not expose original or mapping artifacts')


@pytest.mark.parametrize('role', ['original', 'normalized', 'mapping'])
def test_file_tampering_fails_when_used_and_at_publication(closed_loop, role):
    learner, source, settings, document, dsn, _ = closed_loop
    binding = document['input_binding']
    identity = UUID(binding['manifest']['items'][0][role + '_artifact_id'])
    path = artifacts._object_path(artifacts._root(), identity)
    contents = path.read_bytes()
    path.chmod(0o600)
    path.write_bytes(bytes([contents[0] ^ 1]) + contents[1:])
    assert read_knowledge_structure(learner.learner_id, source.material_id,
                                    revision=document['revision'], dsn=dsn).document == document
    with pytest.raises(artifacts.ArtifactError):
        with artifacts.open_verified_artifact(learner.learner_id, identity, dsn=dsn):
            pytest.fail('corrupt bytes were exposed')
    # 真正的發布入口也必須拒絕，而不是只測底層 hash helper。
    from product_fixtures import seed_run, publish_fixture_structure
    from product_fixtures import _structure
    run = seed_run(learner.learner_id, source.material_id, 'corrupt-publication', settings, dsn=dsn)
    claim = material_processing.claim_next_material_processing_run(dsn=dsn)
    assert claim.run.run_id == run.run_id
    for stage in ('evidence', 'semantics', 'publishing'):
        material_processing._record_progress(run.run_id, stage, 1, 1, dsn=dsn)
    candidate = _structure(str(run.run_id), source.sha256, settings['runtime_lock'])
    with pytest.raises(KnowledgeStructureStoreError):
        publish_fixture_structure(learner.learner_id, source.material_id, run.run_id, candidate, dsn=dsn)
    # 同一候選恢復原檔後能發布，排除測試因其他前置錯誤而假通過。
    path.write_bytes(contents)
    path.chmod(0o400)
    published = publish_fixture_structure(learner.learner_id, source.material_id, run.run_id, candidate, dsn=dsn)
    assert published.document == candidate


def test_prior_questions_are_validated_once_and_set_snapshot_is_shared(closed_loop, monkeypatch):
    f = concept_fixture(closed_loop, 2)
    root = create(f); finish(f)
    checks = Counter(); snapshots = []
    stored, provenance = assessments._stored, assessments._provenance
    def counted(row, expected):
        checks[row.assessment_revision] += 1
        return stored(row, expected)
    def snapshot(group):
        snapshots.append(group.set_id)
        return provenance(group)
    monkeypatch.setattr(assessments, '_stored', counted)
    monkeypatch.setattr(assessments, '_provenance', snapshot)
    group = read(f, root)
    assert snapshots == [root] and set(checks.values()) == {1}
    answer(f, root)
    create(f, key='next-round')
    checks.clear(); snapshots.clear()
    work = sets.claim_set_work(dsn=f['dsn'])
    sets.execute_set_work(work, dsn=f['dsn'], semantic_call=model_for(f))
    assert all(checks[revision] == 1 for revision in group['assessment_revisions'])
