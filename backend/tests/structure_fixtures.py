"""純合成的來源集合 binding，讓結構單元測試使用正式 v1；不冒充產品來源。

供 knowledge_map 結構、審查及教材分析測試組裝來源集合、頁面及區塊。
環境：不需資料庫。
"""

from knowledge_map.structure import build_structure_draft, finalize_knowledge_structure
from content_identity import canonical_sha256


def build_knowledge_structure(context, state, **kwargs):
    draft = build_structure_draft(context, state, **kwargs)
    source_id = "00000000-0000-4000-8000-000000000001"
    digest = kwargs["source_sha256"]
    pages = context.get("source_pages") or [
        {"page": page, "source_id": source_id, "normalized_page": page}
        for page in range(1, draft["page_count"] + 1)
    ]
    sources = list(dict.fromkeys(page["source_id"] for page in pages))
    manifest = {
        "schema": "source-set/v2",
        "items": [
            {
                "source_id": identity,
                "original_name": "Synthetic.pdf",
                "original_sha256": digest,
                "normalized_sha256": digest,
                **(
                    {"transcript": context["spoken_sources"][identity]}
                    if identity in context.get("spoken_sources", {})
                    else {}
                ),
            }
            for identity in sources
        ],
    }
    bundle = {
        "schema": "bundle-manifest/v2",
        "source_set_digest": digest,
        "processing_policy": "source-boundary-incremental/v1",
        "source_names": ["Synthetic.pdf"] * len(sources),
        "pages": pages,
    }
    return finalize_knowledge_structure(
        draft,
        {
            "schema": "structure-input-binding/v2",
            "source_set_id": source_id,
            "source_set_digest": digest,
            "bundle_manifest_sha256": canonical_sha256(bundle),
            "manifest": manifest,
            "bundle": bundle,
            "base_revision": None,
        },
    )


RUN_ID = "00000000-0000-4000-8000-000000000001"
PRODUCED_AT = "2026-09-05T00:00:00+00:00"
MODEL_REVISION = "52f3f65bc7a02d555763bc923bd1d9094898219d"


def _block(page: int, order: int, kind: str, text: str) -> dict:
    page_ref = "page:sha256:" + canonical_sha256(
        {"source_sha256": "1" * 64, "page_number": page}
    )
    region = [1.0, 2.0, 30.0, 40.0]
    block_id = "block:sha256:" + canonical_sha256(
        {"page_ref": page_ref, "reading_order": order, "region": region}
    )
    evidence_id = "evidence:sha256:" + canonical_sha256(
        {
            "page_ref": page_ref,
            "block_id": block_id,
            "kind": kind,
            "source": "native_text",
            "text": text,
            "reading_order": order,
            "region": region,
        }
    )
    return {
        "evidence_id": evidence_id,
        "block_id": block_id,
        "ocr_type": kind,
        "kind": kind,
        "text": text,
        "reading_order": order,
        "locator": {"page": page, "block_id": block_id, "region": region},
        "render_region": region,
        "source": "native_text",
    }


def _page(number: int, blocks: list[dict]) -> dict:
    return {
        "schema": "page-evidence/v1",
        "material_id": "material:sha256:" + "1" * 64,
        "page_ref": "page:sha256:"
        + canonical_sha256({"source_sha256": "1" * 64, "page_number": number}),
        "page_number": number,
        "evidence_blocks": blocks,
    }
