/**
 * 把保存的卡面設計繪成可顯示及匯出的圖像。
 *
 * 主要內容：幾何及文字配置、離線圖示及公式、來源編號與畫布產出。
 * 關係：由 VisualConceptCard 與卡面匯出使用，讀取卡面設計與綁定的概念資料。
 * 流程位置：卡面設計與概念 → 圖像組版 → Canvas。
 */

import { mathParts } from "../../ui/math-text";
import { formulaElement, formulaCanvas } from "./card-math";
import type { DesignedConceptCard, ConceptCardContext, CardDesignPage } from "../../api/contracts";
import { wrapCardText } from "./card-text";

import shapes from "./icons/shapes.json";

const geometry = shapes as unknown as Record<string, [string, Record<string, string>][] >;

const FONT_SCALE = 1.2;
const FONT = '"Noto Sans CJK TC", "Microsoft JhengHei", system-ui, sans-serif';
// 卡面配色沿用知識群島藍色系（與全站 token 一致）；下載的 PNG 也用同一組顏色。
const ink = "#1d2742", muted = "#4a5677", blue = "#1d4fd6";
let measureContext: CanvasRenderingContext2D | null = null;
function measure(text: string, size: number, weight = 400) {
  size *= FONT_SCALE;
  const formula = formulaElement(text, size, weight >= 600, ink, FONT);
  if (formula) { const width = formula.getBoundingClientRect().width; formula.remove(); return width; }
  measureContext ??= document.createElement("canvas").getContext("2d");
  measureContext!.font = `${weight} ${size}px ${FONT}`;
  return measureContext!.measureText(text).width;
}

function mathLineHeights(lines: string[], size: number, minimum: number, bold: boolean, width: number) {
  return lines.map(line => {
    const formula = formulaElement(line, size * FONT_SCALE, bold, ink, FONT, width);
    if (!formula) return minimum;
    const height = formula.getBoundingClientRect().height; formula.remove(); return Math.max(minimum, height);
  });
}

function fontMetrics(size: number, weight = 400) {
  measure("國Mg", size, weight);
  const metrics = measureContext!.measureText("國Mg");
  return { ascent: metrics.fontBoundingBoxAscent, descent: metrics.fontBoundingBoxDescent };
}

// 直接畫入像素畫布；保留原先的字型量測、換行與各區塊容量。
class CardCanvas {
  readonly formulas: Promise<void>[] = [];
  constructor(readonly context: CanvasRenderingContext2D) {}
  text(text: string | number, x: number, y: number, size: number, fill = ink, bold = false, align: CanvasTextAlign = "left", maxWidth?: number) {
    const c = this.context;
    c.font = `${bold ? 600 : 400} ${size * FONT_SCALE}px ${FONT}`;
    c.fillStyle = fill;
    c.textAlign = align;
    const formula = formulaElement(String(text), size * FONT_SCALE, bold, fill, FONT, maxWidth);
    if (formula) {
      const bounds = formula.getBoundingClientRect();
      const matrix = c.getTransform();
      const width = bounds.width;
      const height = bounds.height;
      const left = align === "center" ? x - width / 2 : align === "right" ? x - width : x;
      this.formulas.push(formulaCanvas(formula).then(image => {
        c.save(); c.setTransform(matrix); c.drawImage(image, left, y - fontMetrics(size, bold ? 600 : 400).ascent, width, height); c.restore();
      }));
    } else c.fillText(String(text), x, y);
  }
  box(x: number, y: number, width: number, height: number, radius: number, fill: string) {
    const c = this.context;
    c.beginPath();
    c.roundRect(x, y, width, height, radius);
    c.fillStyle = fill;
    c.fill();
  }
  path(path: string, stroke: string, lineWidth: number) {
    const c = this.context;
    c.strokeStyle = stroke;
    c.lineWidth = lineWidth;
    c.stroke(new Path2D(path));
  }
  icon(kind: string, x: number, y: number, size = 180) {
    const c = this.context;
    c.save(); c.translate(x, y); c.scale(size / 24, size / 24);
    c.strokeStyle = blue; c.fillStyle = blue; c.lineWidth = 1.5; c.lineCap = "round"; c.lineJoin = "round";
    for (const [, attributes] of geometry[kind]) {
      c.globalAlpha = Number(attributes.opacity ?? 1);
      const shape = new Path2D(attributes.d);
      if (attributes.fill) c.fill(shape);
      c.stroke(shape);
    }
    c.restore();
  }
}

// 先量測實際換行，再讓區塊與卡面增高；內容完整保留，不以估算字寬退件。
// 先以卡面指定字級量測，再逐步縮到允許的下限，讓文字盡量完整留在同一版面。
function designTextLayout(text: string, width: number, preferredHeight: number, size: number, minSize: number, bold = false) {
  for (let fontSize = size; fontSize >= minSize; fontSize -= 2) {
    const metrics = fontMetrics(fontSize, bold ? 600 : 400);
    let lineHeight = Math.max(fontSize * 1.4, metrics.ascent + metrics.descent);
    const measureLine = (value: string) => measure(value, fontSize, bold ? 600 : 400);
    const wrapped = wrapCardText(text, width - 6, measureLine, true);
    // 單一長識別符也可視覺換行，原始字元與引用不變。
    const lines = wrapped.lines.flatMap(line => {
      if (measureLine(line) <= width - 6 || mathParts(line).some(part => part.kind === "math")) return [line];
      const parts: string[] = []; let part = "";
      for (const char of line) {
        if (part && measureLine(part + char) > width - 6) { parts.push(part); part = ""; }
        part += char;
      }
      if (part) parts.push(part);
      return parts;
    });
    const lineHeights = mathLineHeights(lines, fontSize, lineHeight, bold, width - 6);
    const height = lineHeights.reduce((sum, value) => sum + value, 0) + 4;
    if ((!wrapped.overflow && height <= preferredHeight) || fontSize === minSize) return { lines, height, fontSize, metrics, lineHeights, bold, width: width - 6 };
  }
  throw new Error("CARD_FONT_CONFIGURATION_INVALID");
}

function designText(draw: CardCanvas, layout: ReturnType<typeof designTextLayout>, x: number, y: number, fill = ink) {
  let top = y + layout.metrics.ascent + 2;
  layout.lines.forEach((line, index) => {
    draw.text(line, x + 2, top, layout.fontSize, fill, layout.bold, "left", layout.width);
    top += layout.lineHeights[index];
  });
}

function designed(draw: CardCanvas, page: CardDesignPage) {
  const title = designTextLayout(page.title, 1104, 86, 50, 44, true);
  const takeaway = designTextLayout(page.takeaway.text, 1056, 112, 38, 34, true);
  const takeawayY = Math.max(130, 30 + title.height + 16), takeawayHeight = Math.max(140, takeaway.height + 28);
  const labels = page.links.map(link => designTextLayout(link.label, 180, 42, 24, 20));
  const top = takeawayY + takeawayHeight + Math.max(60, ...labels.map(label => label.height + 24));
  const count = page.blocks.length, compact = page.layout === "grid" && count === 4;
  const boxes = page.blocks.map((block, index) => {
    const soloIcon = page.layout === "focus" && count === 1 && block.icon !== "none";
    const gap = page.layout === "flow" ? 44 : 28;
    const width = compact ? 540 : page.layout === "focus" ? count === 1 ? 1104 : index ? 406 : 670 : (1104 - gap * (count - 1)) / count;
    const x = compact ? 48 + index % 2 * 564 : page.layout === "focus" ? index ? 746 : 48 : 48 + index * (width + gap);
    const iconWidth = compact && block.icon !== "none" ? 56 : 0;
    const headingX = soloIcon ? 300 : compact ? 20 + iconWidth : 20;
    const headingY = soloIcon ? 28 : compact ? 12 : block.icon === "none" ? 28 : 86;
    const heading = designTextLayout(block.heading, width - headingX - (soloIcon ? 28 : 20), compact ? 52 : soloIcon ? 80 : page.layout === "flow" && count === 4 ? 56 : 96, soloIcon ? 44 : compact ? 36 : 40, soloIcon ? 36 : 28, true);
    const bodyX = soloIcon ? 300 : 20, bodyY = Math.max(compact ? 76 : 0, headingY + heading.height + (compact ? 12 : 20));
    const body = designTextLayout(block.text, width - bodyX - (soloIcon ? 28 : 20), Math.max(92, (compact ? 178 : 370) - bodyY - 20), soloIcon ? 40 : compact ? 34 : 36, soloIcon ? 30 : 28);
    return { x, y: top, width, height: Math.max(compact ? 178 : 370, bodyY + body.height + 20), heading, body, headingX, headingY, bodyX, bodyY, soloIcon };
  });
  if (compact) {
    const firstHeight = Math.max(boxes[0].height, boxes[1].height), secondHeight = Math.max(boxes[2].height, boxes[3].height);
    boxes.forEach((box, index) => { box.y = top + (index < 2 ? 0 : firstHeight + 24); box.height = index < 2 ? firstHeight : secondHeight; });
  } else {
    const height = Math.max(...boxes.map(box => box.height)); boxes.forEach(box => { box.height = height; });
  }
  // 用量測後最下方的區塊決定畫布高度，避免長內容被裁切。
  const canvasHeight = Math.ceil(Math.max(760, ...boxes.map(box => box.y + box.height + 60)));
  draw.context.canvas.height = canvasHeight;
  draw.box(0, 0, 1200, canvasHeight, 28, "#f6f9ff");
  designText(draw, title, 48, 30);
  draw.box(48, takeawayY, 1104, takeawayHeight, 22, "#1d2742");
  designText(draw, takeaway, 72, takeawayY + 15, "#ffffff");
  page.blocks.forEach((block, index) => {
    const box = boxes[index];
    draw.box(box.x, box.y, box.width, box.height, 22, index % 2 ? "#e4f4fb" : "#e8efff");
    if (block.icon !== "none") draw.icon(block.icon, box.x + (box.soloIcon ? 56 : compact ? 18 : 20), box.y + (box.soloIcon ? 80 : compact ? 12 : 20), box.soloIcon ? 192 : compact ? 40 : 44);
    designText(draw, box.heading, box.x + box.headingX, box.y + box.headingY);
    designText(draw, box.body, box.x + box.bodyX, box.y + box.bodyY);
  });
  page.links.forEach((link, index) => {
    const from = boxes[link.source], to = boxes[link.target], forward = link.target > link.source;
    const start = forward ? from.x + from.width + 5 : from.x - 5, end = forward ? to.x - 5 : to.x + to.width + 5;
    const y = from.y + from.height / 2;
    draw.path(`M${start} ${y}H${end}m${forward ? -10 : 10} -9 ${forward ? 10 : -10} 9 ${forward ? -10 : 10} 9`, blue, 3);
    if (link.label) designText(draw, labels[index], (start + end) / 2 - 90, top - labels[index].height - 16, blue);
  });
}

const renderedPages = new WeakMap<object, Map<string, Promise<HTMLCanvasElement>>>();

// 每個帳號工作階段最多保留 8 張點陣圖（約 28 MiB），不寫入硬碟。
// 快取隨帳號 API 物件釋放；跨批次依教材版本、概念、設計版本及頁碼重用。
export function conceptCardCanvas(card: DesignedConceptCard, structure: ConceptCardContext, page: CardDesignPage, pageIndex: number, pageCount: number, cacheOwner: object): Promise<HTMLCanvasElement> {
  let cache = renderedPages.get(cacheOwner);
  if (!cache) { cache = new Map(); renderedPages.set(cacheOwner, cache); }
  const key = JSON.stringify([structure.source_resolver, card.concept_id, card.design.revision, pageIndex, pageCount]);
  const cached = cache.get(key);
  if (cached) { cache.delete(key); cache.set(key, cached); return cached; }
  const rendered = document.fonts.ready.then(async () => {
    const canvas = document.createElement("canvas");
    canvas.width = 1200; canvas.height = 760; canvas.lang = "zh-Hant";
    const context = canvas.getContext("2d");
    if (!context) throw new Error("CARD_CANVAS_UNAVAILABLE");
    Object.assign(context, { lang: "zh-Hant", textRendering: "optimizeLegibility" });
    const draw = new CardCanvas(context);
    designed(draw, page);
    if (pageCount > 1) draw.text(`第 ${pageIndex + 1} / ${pageCount} 張圖`, 1152, canvas.height - 16, 20, muted, false, "right");
    await Promise.all(draw.formulas);
    return canvas;
  });
  cache.set(key, rendered);
  if (cache.size > 8) cache.delete(cache.keys().next().value!);
  void rendered.catch(() => { if (cache.get(key) === rendered) cache.delete(key); });
  return rendered;
}
