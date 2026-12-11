/**
 * 共用知識地圖與學習頁的概念重點和來源呈現。
 *
 * 主要內容：ConceptContent、ConceptClaims、ConceptSources。
 * 關係：由概念相關畫面使用，文字及來源交給 claim-text、MathText 與 SourceButton。
 * 流程位置：概念與 Evidence → 重點內容 → 原文回查。
 */

import { MathText } from "./MathText";
import { SourceButton, sourceLinks } from "./SourceButton";
import type { StudydyApiClient } from "../api/client";
import type { KnowledgeStructureView } from "../api/contracts";
import { claimText } from "./claim-text";

type Claim = KnowledgeStructureView["concepts"][number]["claims"][number];

type ContentProps = {
  claims: Claim[];
  apiClient: StudydyApiClient;
  sourceResolver: string;
};

export function ConceptContent(props: ContentProps) {
  return (
    <>
      <ConceptClaims claims={props.claims} />
      <ConceptSources {...props} />
    </>
  );
}

/**
 * 教材重點原文；知識地圖把重點和來源分開排，所以和來源拆成兩個元件。
 * compact：知識地圖卡片用的緊湊編號清單（不加「重點 N」標題）；作答頁不傳，輸出不變。
 */
export function ConceptClaims({ claims, compact = false }: { claims: Claim[]; compact?: boolean }) {
  const items = claims.map((claim) => {
    const text = claimText(claim);
    const hasCode =
      claim.evidence.some((item) => item.kind === "code") ||
      /^\s*(?:\/\/|(?:const\s+)?(?:int|float|double|char|bool|void)\s+[A-Za-z_]|(?:for|if|while)\s*\()/m.test(
        text,
      );
    return { claim, text: <p className={`claim-text${hasCode ? " is-code" : ""}`}><MathText text={text} code={hasCode}/></p> };
  });
  if (compact)
    return (
      <ol className="concept-claim-list">
        {items.map(({ claim, text }, index) => (
          <li key={claim.claim_id} aria-label={`教材重點 ${index + 1}`}>{text}</li>
        ))}
      </ol>
    );
  return (
    <>
      {items.map(({ claim, text }, index) => (
        <section
          className="concept-claim"
          key={claim.claim_id}
          aria-label={`教材重點 ${index + 1}`}
        >
          {claims.length > 1 && <strong className="claim-number">重點 {index + 1}</strong>}
          {text}
        </section>
      ))}
    </>
  );
}

export function ConceptSources({ claims, apiClient, sourceResolver }: ContentProps) {
  const references = sourceLinks(claims.flatMap((claim) => claim.evidence));
  return (
    <section className="concept-sources" aria-label="教材來源">
      <h3>教材來源</h3>
      <div className="claim-sources">
        {references.map((evidence) => (
          <SourceButton
            key={evidence.evidence_id}
            apiClient={apiClient}
            resolver={sourceResolver}
            evidence={evidence}
          />
        ))}
      </div>
    </section>
  );
}
