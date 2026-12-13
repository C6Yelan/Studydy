"""比對教材不同版本中仍相同的來源、Claim 與概念。

- 計算跨版本的 Evidence 身分與 Claim 簽章。
- 依引用或名稱建立概念承接對照。
- 重建增量分析所需的概念狀態，換回新版的 Evidence 引用。
關係：runtime/materials/knowledge_publication.py 保存 Claim 簽章，教材更新和增量分析使用本檔的比對結果。
流程位置：新舊來源與分析結果 → 身分比對 → 新版承接或增量分析。
修改時要注意：Evidence 與 Claim 的身分公式會影響資料庫的 claim_signatures。Evidence 雜湊輸入中的 normalized_sha256 實際上是原檔與轉檔 PDF 的組合檢查碼。欄位名或公式一變，既有簽章便可能對不上。
"""

from collections import defaultdict
from copy import deepcopy
import unicodedata

from content_identity import canonical_sha256

from .semantic_projection import SemanticState
from .claim_literals import EXCERPT_PROJECTION


def _evidence_identities(evidence, binding):
    """用來源檢查碼及來源內的頁碼辨識 Evidence。"""
    # 同時核對原檔與轉檔 PDF，兩個檢查碼合起來才代表同一來源。
    source_digests = {
        source["source_id"]: canonical_sha256(
            {"original": source["original_sha256"], "normalized": source["normalized_sha256"]}
        )
        for source in binding["manifest"]["items"]
    }
    pages = binding["bundle"]["pages"]
    identities = {}
    for item in evidence:
        location = pages[item["page"] - 1]
        # 追加來源會重建 Evidence ID 與集合頁碼。以來源內頁碼搭配文字和範圍辨識，讓承接仍能找到同一區塊。
        identities[item["evidence_id"]] = canonical_sha256(
            {
                "normalized_sha256": source_digests[location["source_id"]],
                "page": location["normalized_page"],
                "kind": item["kind"],
                "text": item["exact_text"],
                "order": item["block_order"],
                "region": item["source_locator"]["region"],
            }
        )
    return identities


def _claims(document):
    evidence = _evidence_identities(document["evidence"], document["input_binding"])
    result = defaultdict(list)
    for concept in document["concepts"]:
        for claim in concept["claims"]:
            # 只有節錄型 Claim 的身分包含實際引用的節錄文字，用來區分同一區塊內的不同摘錄。
            identity = canonical_sha256(
                {
                    "text": claim["text"],
                    "evidence": sorted(
                        evidence[span["evidence_id"]] for span in claim["source_spans"]
                    ),
                    **({"quotes": sorted(
                        (evidence[span["evidence_id"]], span["quote"])
                        for span in claim["source_spans"]
                    )} if claim["projection"] == EXCERPT_PROJECTION else {}),
                }
            )
            result[identity].append((concept["concept_id"], claim["claim_id"]))
    return result


def unchanged_claims(before, after):
    """只承接一對一、文字與來源完全相同的知識點；不猜測拆分／合併。"""
    old_claims = _claims(before)
    new_claims = _claims(after)
    matches = {}
    for identity, old_items in old_claims.items():
        new_items = new_claims.get(identity, [])
        if len(old_items) == 1 and len(new_items) == 1:
            matches[old_items[0]] = new_items[0]
    return matches


def _concept_name(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def map_concepts(before, after):
    """「移到新版」的概念對應；回傳 {舊概念: {to, basis, reason, shared, total}}。

    1. 來源 Evidence（basis=evidence）：舊概念各重點引用的原文區塊，以與 unchanged_claims
       相同的來源身分（原檔／normalized hash、來源頁碼、區塊順序、範圍與原文）比對。
       引用最多這些區塊的新概念若唯一，且涵蓋舊概念至少一半的區塊，即為對應概念。
       新版可能改寫重點文字，但教材原文區塊不變，因此以原文區塊為主要依據。
    2. 名稱（basis=label）：沒有符合第 1 項的新概念時，舊概念名稱或別名（NFKC、不分大小寫、
       合併空白）與唯一一個新概念的名稱或別名相同。
    3. 其餘不承接：區塊分散到多個新概念為 split，名稱對到多個新概念為 ambiguous，
       都找不到為 not_found。不猜測語意相近的名稱，也不拆分舊概念。
    多個舊概念可以對應同一個新概念（新版合併）。
    """

    def blocks(document):
        identities = _evidence_identities(document["evidence"], document["input_binding"])
        return {
            concept["concept_id"]: {
                identities[span["evidence_id"]]
                for claim in concept["claims"]
                for span in claim["source_spans"]
            }
            for concept in document["concepts"]
        }

    def names(concept):
        return {_concept_name(concept["label"])} | {
            _concept_name(alias) for alias in concept.get("aliases", [])
        }

    new_blocks = blocks(after)
    citing = defaultdict(set)
    for identity, items in new_blocks.items():
        for item in items:
            citing[item].add(identity)
    by_name = defaultdict(set)
    for concept in after["concepts"]:
        for name in names(concept):
            by_name[name].add(concept["concept_id"])
    originals = {concept["concept_id"]: concept for concept in before["concepts"]}
    result = {}
    for concept, items in blocks(before).items():
        counts = defaultdict(int)
        for item in items:
            for identity in citing.get(item, ()):
                counts[identity] += 1
        best = max(counts.values(), default=0)
        leaders = [identity for identity, count in counts.items() if count == best]
        mapped = {"to": None, "basis": None, "reason": None, "shared": best, "total": len(items)}
        if best and len(leaders) == 1 and best * 2 >= len(items):
            result[concept] = {**mapped, "to": leaders[0], "basis": "evidence"}
            continue
        candidates = set().union(
            *(by_name.get(name, set()) for name in names(originals[concept]))
        )
        if len(candidates) == 1:
            result[concept] = {**mapped, "to": next(iter(candidates)), "basis": "label"}
        else:
            reason = "ambiguous" if candidates else "split" if best else "not_found"
            result[concept] = {**mapped, "reason": reason}
    return result


def unchanged_concepts(before, after):
    """增補時只略過內容、章節脈絡及相連關係皆不變的概念；不是新的品質驗收。"""

    def identities(document):
        evidence = _evidence_identities(document["evidence"], document["input_binding"])
        titles = {
            section["section_id"]: section["title"]
            for section in document["document_tree"]["sections"]
        }
        concepts = {}
        for concept in document["concepts"]:
            concepts[concept["concept_id"]] = canonical_sha256(
                {
                    "label": concept["label"],
                    "aliases": concept["aliases"],
                    "sections": [
                        titles[identity] for identity in concept["section_ids"]
                    ],
                    "claims": [
                        {
                            "text": claim["text"],
                            "projection": claim["projection"],
                            "sources": [
                                (evidence[span["evidence_id"]], span["quote"])
                                for span in claim["source_spans"]
                            ],
                        }
                        for claim in concept["claims"]
                    ],
                }
            )
        relations = defaultdict(list)
        for relation in document["relations"]:
            signature = canonical_sha256(
                {
                    "source": concepts[relation["source_concept_id"]],
                    "target": concepts[relation["target_concept_id"]],
                    **{
                        key: relation[key]
                        for key in (
                            "type",
                            "learner_reason",
                            "inference_basis",
                            "confidence",
                        )
                    },
                    "evidence": [
                        evidence[identity] for identity in relation["evidence_refs"]
                    ],
                }
            )
            for endpoint in ("source_concept_id", "target_concept_id"):
                relations[relation[endpoint]].append(signature)
        # 概念簽章包含相連關係。關係一改，即使 Claim 一樣也要重新審查。
        return {
            identity: canonical_sha256(
                {"content": signature, "relations": sorted(relations[identity])}
            )
            for identity, signature in concepts.items()
        }

    old = defaultdict(list)
    for identity, signature in identities(before).items():
        old[signature].append(identity)
    new = identities(after)
    counts = defaultdict(int)
    for signature in new.values():
        counts[signature] += 1
    # 同一簽章在新舊版本都恰有一個概念才算未變，避免把多個概念誤認成同一個。
    return {
        identity
        for identity, signature in new.items()
        if len(old[signature]) == counts[signature] == 1
    }


def seed_incremental_state(before, context, binding):
    """依來源綁定重建語意狀態與集合頁碼。"""
    current = _evidence_identities(context["evidence"], binding)
    by_identity = {
        current[item["evidence_id"]]: item for item in context["evidence"]
    }
    if len(by_identity) != len(context["evidence"]):
        raise ValueError("INCREMENTAL_SOURCE_AMBIGUOUS")

    references = {}
    previous = _evidence_identities(before["evidence"], before["input_binding"])
    for evidence_id, identity in previous.items():
        matched = by_identity.get(identity)
        if matched is None:
            raise ValueError("INCREMENTAL_SOURCE_CHANGED")
        references[evidence_id] = matched

    state = SemanticState()
    state.source_review_required = before.get("source_review_required", False)
    # saved_{index} 只作為重建語意狀態時的暫時 key，正式概念 ID 仍由組裝時的內容算出。
    keys = {
        concept["concept_id"]: f"saved_{index}"
        for index, concept in enumerate(before["concepts"])
    }
    for concept in before["concepts"]:
        claims = []
        for claim in concept["claims"]:
            source_spans = [
                {
                    "evidence_id": references[span["evidence_id"]]["evidence_id"],
                    "quote": span["quote"],
                }
                for span in claim["source_spans"]
            ]
            claims.append(
                {
                    "text": claim["text"],
                    "projection": claim["projection"],
                    "source_spans": source_spans,
                }
            )
        state.concepts[keys[concept["concept_id"]]] = {
            "label": concept["label"],
            "aliases": deepcopy(concept["aliases"]),
            "claims": claims,
        }

    for relation in before["relations"]:
        matched = [references[reference] for reference in relation["evidence_refs"]]
        state.relations.append(
            {
                "source_concept": keys[relation["source_concept_id"]],
                "target_concept": keys[relation["target_concept_id"]],
                **{
                    key: deepcopy(relation[key])
                    for key in (
                        "type",
                        "learner_reason",
                        "inference_basis",
                        "confidence",
                    )
                },
                "evidence_refs": [item["evidence_id"] for item in matched],
                "context_refs": list(
                    dict.fromkeys(item["section_id"] for item in matched)
                ),
            }
        )
    return state
