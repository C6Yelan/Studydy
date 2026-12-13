/**
 * 將文字中的數學式排版成可讀內容。
 *
 * 主要內容：MathText、以 KaTeX 轉換公式、公式失敗時的文字呈現。
 * 關係：由概念、卡片與筆記等畫面使用，math-text.ts 切分公式和普通文字。
 * 流程位置：原文 → 公式辨識與排版 → 介面內容。
 */

import katex from "katex";
import { mathParts } from "./math-text";
import "katex/dist/katex.min.css";
import "./math-text.css";

export function mathHtml(latex: string, display = false): string | null {
  try { return katex.renderToString(latex, { displayMode: display, throwOnError: true, strict: "ignore", trust: false, output: "htmlAndMathml" }); }
  catch { return null; }
}

export function MathText({ text, code = false, notation = true }: { text: string; code?: boolean; notation?: boolean }) {
  if (code) return <>{text}</>;
  return <>{mathParts(text, notation).map((part, i) => {
    if (part.kind !== "math") return part.text;
    const html = mathHtml(part.latex, part.display);
    return html === null ? part.text : <span key={i} className={part.display ? "math-text math-text-display" : "math-text"} dangerouslySetInnerHTML={{ __html: html }}/>;
  })}</>;
}
