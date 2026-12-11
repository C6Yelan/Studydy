/**
 * 核對概念重點顯示不會改寫學習內容。
 *
 * 主要內容：原文空白還原、既有程式碼和摘要保留。
 * 關係：由 npm test 執行，直接呼叫 claimText。
 * 流程位置：Claim 樣本 → 顯示文字 → 核對原文與摘要。
 */

import assert from "node:assert/strict";
import test from "node:test";
import { claimText } from "./claim-text.ts";

test("preserves existing code lines and restores matching source whitespace only", () => {
  const text = "int values[3];\n// Three integer values\nvalues[0] = 1;";
  assert.equal(claimText({ text, evidence: [] }), text);
  assert.equal(claimText({ text: text.replaceAll("\n", " "), evidence: [{ quote: text }] }), text);
});

test("does not add evidence wording to a summary or guess program syntax", () => {
  assert.equal(
    claimText({
      text: "Arrays store values.",
      evidence: [{ quote: "int values[3];\nArrays store values." }],
    }),
    "Arrays store values.",
  );
  assert.equal(
    claimText({ text: "int a; // comment int b;", evidence: [] }),
    "int a; // comment int b;",
  );
});
