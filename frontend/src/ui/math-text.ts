/**
 * 切分可排版的公式與應原樣顯示的文字。
 *
 * 主要內容：mathParts 公式切分、指定記法轉換、mathPlainText 清理定界符號。
 * 關係：由 MathText 使用，也供搜尋和無障礙文字處理。
 * 流程位置：來源文字 → 辨識公式和普通文字 → 顯示或純文字。
 */

type MathPart = { kind: "text" | "code"; text: string } | { kind: "math"; text: string; latex: string; display: boolean };

// 僅轉換已決定的字面記法；未知識別符與程式碼保持原文。
function notationLatex(text: string): string {
  return text.replace(/\bproduct_([A-Za-z0-9]+)\b/g, "\\prod_{$1}")
    .replace(/\b(alpha|beta|gamma|theta|sigma|mu|eta|epsilon|lambda|[A-Za-z])_bar_([A-Za-z0-9]+)\b/g,
      (_, name: string, sub: string) => `\\bar{${name.length > 1 ? "\\" : ""}${name}}_{${sub}}`)
    .replace(/\bsqrt\(([^()]*)\)/g, "\\sqrt{$1}")
    .replace(/\^([A-Za-z0-9]+)/g, "^{$1}");
}

// 程式區塊與 inline code 優先匹配，不能將裡面的運算式改成排版標記。
const delimitedPattern = /```[\s\S]*?```|`[^`\n]*`|\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]|\\\(([\s\S]+?)\\\)|\$([^$\n]+?)\$/;
const notationPattern = /\bproduct_[A-Za-z0-9]+\b|\bsqrt\([^()\n]+\)|\b(?:alpha|beta|gamma|theta|sigma|mu|eta|epsilon|lambda|[A-Za-z])_bar_[A-Za-z0-9]+\b|\b[A-Za-z][A-Za-z0-9_]*\^[A-Za-z0-9]+/;

/** notation=false 只排版明確定界的公式（如標題），未標記的 ASCII 記法維持原文。 */
export function mathParts(text: string, notation = true): MathPart[] {
  const parts: MathPart[] = [];
  const pattern = new RegExp(notation ? `${delimitedPattern.source}|${notationPattern.source}` : delimitedPattern.source, "g");
  let end = 0;
  for (const match of text.matchAll(pattern)) {
    if (match.index! > end) parts.push({ kind: "text", text: text.slice(end, match.index) });
    const raw = match[0];
    parts.push(raw.startsWith("`") ? { kind: "code", text: raw } : {
      kind: "math", text: raw, latex: match[1] ?? match[2] ?? match[3] ?? match[4] ?? notationLatex(raw), display: !!(match[1] || match[2]),
    });
    end = match.index! + raw.length;
  }
  if (end < text.length) parts.push({ kind: "text", text: text.slice(end) });
  return parts;
}

/** 搜尋、ARIA 與 title 用的純文字：去掉公式定界符號，保留公式原文。 */
export function mathPlainText(text: string): string {
  return mathParts(text, false).map(part => part.kind === "math" ? part.latex : part.text).join("");
}
