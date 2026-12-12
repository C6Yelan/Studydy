"""唯讀審查封存推導逐字稿疑義；旗標不寫入不可變知識結構。

主要內容：
- uncertain_concepts 依帳號、教材與地圖版本找發布工作，沿基底版本承接疑義。
- 核對審查與去重封存的版本及概念對照，找出本次可定位的疑義。
關係：storage/knowledge_reads.py 的 outline、concept_context 及 storage/knowledge_structures.py 的 read_knowledge_structure 呼叫。
流程位置：發布工作與審查封存 → 推導疑義概念（本模組）→ 公開地圖與概念讀取結果。
修改時要注意：讀取的檔名、版本與概念對照欄位需與 material_review.py、material_consolidation.py 的封存輸出一致。
"""
from sqlalchemy import select
from knowledge_map.claim_literals import transcript_evidence_ids
from ..storage.tables import MaterialProcessingRun
from ..storage.analysis_archive import _material_directory, _checkpoint_input_digest, _read_envelope


def uncertain_concepts(session, owner, material_id, revision):
    cache = session.info.setdefault('uncertain_concepts', {})
    key = (owner, material_id, revision)
    if key in cache:
        return cache[key]
    run = session.scalar(select(MaterialProcessingRun).where(
        MaterialProcessingRun.learner_id == owner,
        MaterialProcessingRun.material_id == material_id,
        MaterialProcessingRun.output_binding['knowledge_structure_revision'].astext == revision))
    if run is None:
        return set()
    # 基底版本的結果可能已存在本次資料庫會話的快取，另建集合再加入本版旗標。
    inherited = uncertain_concepts(session, owner, material_id, run.base_revision) if run.base_revision else set()
    result = set(inherited)
    root = _material_directory(owner, material_id) / run.run_id.hex / 'review'
    signature = _checkpoint_input_digest(run)
    try:
        # 封套用同一份發布工作的編號、輸入摘要與檔案內容檢查碼核對。
        source = _read_envelope(root/'source.json', run.run_id, signature)['data']
        review = _read_envelope(root/'result.json', run.run_id, signature)['data']
        projection, proposal = review.get('projection'), review.get('proposal')
        if not projection or not proposal or source['revision'] != review['source_revision']:
            cache[key] = result
            return result
        assignments = proposal['assignments']
        mapped_assignments = projection['assignments']
        if len(assignments) != len(mapped_assignments):
            cache[key] = result
            return result
        remap = projection['concept_mapping']
        final_map = {}
        # 審查後的版本若與發布版本不同，要有版本首尾相接的去重對照才可沿用本輪提案。
        if review['applied_revision'] != revision:
            consolidated = _read_envelope(root/'consolidation/result.json', run.run_id, signature)['data']
            if consolidated['source_revision'] != review['applied_revision'] or consolidated['applied_revision'] != revision:
                cache[key] = result
                return result
            final_map = consolidated['concept_mapping']
        spoken = transcript_evidence_ids(source)
        concepts = {c['concept_id']: c for c in source['concepts']}
        for assignment, mapped in zip(assignments, mapped_assignments):
            original = mapped['concept_id']
            concept = concepts.get(original)
            # 新旗標須有疑義提案、同一個動作及至少一則完全由逐字稿支持的 Claim。
            if (assignment['issue'] != 'uncertain' or mapped['requested_action'] != assignment['action']
                    or concept is None or not any(q['evidence_refs'] and set(q['evidence_refs']) <= spoken for q in concept['claims'])):
                continue
            reviewed = remap.get(original)
            if reviewed is not None:
                result.add(final_map.get(reviewed, reviewed))
    except (OSError, ValueError, KeyError, TypeError):
        # 沒有足夠封存證據時不猜測疑義或概念對應；原 needs_review 狀態不變。
        pass
    cache[key] = result
    return result
