"""依章節列出概念、完整重點、相關概念與來源頁碼的概念大綱；每章附 Mermaid 關係圖供預覽器顯示。

主要內容：
- 依分區輸出章節圖及各概念的重點、關係與來源。
- 將同一概念下各來源的頁碼或段次合併顯示。
關係：api/export_routes.py 從同一讀取快照取得大綱、概念詳情及分區後呼叫 markdown。教材版本短碼、文字跳脫與影音副檔名規則沿用 export_documents。
流程位置：已發布地圖的分區與概念資料 → 概念大綱 Markdown（本模組）→ 檔案下載。
"""
from html import escape
from .export_documents import TIMED_SOURCE, document_metadata, md_text

RELATIONS = {'prerequisite': '先備', 'part_of': '組成', 'application': '應用', 'example': '例子', 'contrast': '對照'}


def _sources(concept):
    # 同一概念的所有重點合併成一行，只留檔名與頁碼（影音為段）；區塊編號對讀者沒有意義。
    pages = {}
    for claim in concept['claims']:
        for evidence in claim['evidence']:
            name = evidence.get('source_name') or (evidence.get('source_id') or '來源')[:8]
            pages.setdefault(name, set()).add(evidence.get('normalized_page') or evidence['page'])
    return '；'.join(
        f'{md_text(name)} 第 {"、".join(str(page) for page in sorted(found))} {"段" if TIMED_SOURCE.search(name) else "頁"}'
        for name, found in pages.items())


def markdown(view, regions):
    concepts = {c['concept_id']: c for c in view['concepts']}
    nodes = {identity: f'c{index}' for index, identity in enumerate(concepts)}
    related = {}
    for relation in view['relations']:
        related.setdefault(relation['source_concept_id'], []).append(
            f'{RELATIONS[relation["type"]]} → {md_text(concepts[relation["target_concept_id"]]["label"])}')
    lines = ['# 知識地圖概念大綱', '', *(md_text(line) for line in document_metadata(view)), '']
    for region in regions['regions']:
        lines += [f'## {md_text(region["label"])}', '', '```mermaid', 'flowchart LR']
        selected = set(region['concept_ids'])
        for identity in region['concept_ids']:
            label = escape(concepts[identity]['label'], quote=True).replace('\n', '<br/>')
            lines.append(f'  {nodes[identity]}["{label}"]')
        # 圖內只畫兩端都在本章的關係，跨章連結仍列在起點概念的「相關」下。
        for relation in view['relations']:
            source, target = relation['source_concept_id'], relation['target_concept_id']
            if source in selected and target in selected:
                lines.append(f'  {nodes[source]} -->|{RELATIONS[relation["type"]]}| {nodes[target]}')
        lines += ['```', '']
        for identity in region['concept_ids']:
            concept = concepts[identity]
            lines += [f'### {md_text(concept["label"])}', '', *(f'- {claim["text"]}' for claim in concept['claims']), '']
            if identity in related:
                lines += ['相關：' + '；'.join(related[identity]), '']
            if sources := _sources(concept):
                lines += [f'來源：{sources}', '']
    return '\n'.join(lines)
