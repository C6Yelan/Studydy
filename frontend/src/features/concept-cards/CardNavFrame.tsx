/**
 * 共用卡片翻閱及清單開關的外框。
 *
 * 主要內容：卡片舞台、上一張與下一張、可切換的清單欄。
 * 關係：由卡組瀏覽及需要加強頁使用，搭配 CardList 與卡面。
 * 流程位置：卡片和清單 → 翻閱外框 → 選卡或換張。
 */

import { useLayoutEffect, useRef, type ReactNode } from "react";
import { Icon } from "../../ui/Icon";
import { Progress } from "../../ui/Progress";
import "./card-nav-frame.css";

/** 卡片外框以外（上方進度條、卡面上下內距、卡片下方的標記列）佔用的垂直空間；卡面高度 = 可用高度 − 這個值。 */
const SHELL_CHROME = 138;
const NAV_BUTTON = 54;
const GAP = 28;
const SHELL_PADDING = 70;
const MAX_FACE_WIDTH = 970;

/**
 * 概念卡外框：左側清單欄、圓形上一張／下一張在卡片左右；正反面共用同一個卡框尺寸，卡片頂端細進度條，卡片下方是標記列（dock：還不熟／熟悉了與頁數）。
 * 量測可用空間後以 --card-face-w／--card-face-h 交給卡面，卡面（canvas）據此等比縮放；手機改由 CSS 排版。
 */
export function CardNavFrame({ list, aside, onPrev, onNext, prevDisabled, nextDisabled, nextLabel = "下一張", progress, dock, children }: {
  onPrev: () => void; onNext: () => void; prevDisabled: boolean; nextDisabled: boolean; nextLabel?: string;
  /** 卡片左側的清單欄（窄螢幕變成卡片上方的橫向列、手機隱藏）。 */
  list?: ReactNode;
  /** 卡片右側的提示欄（只在寬螢幕顯示，窄螢幕隱藏）。 */
  aside?: ReactNode;
  progress: { value: number; max: number; label: string }; dock: ReactNode; children: ReactNode;
}) {
  const frame = useRef<HTMLDivElement>(null);
  const listBox = useRef<HTMLDivElement>(null);
  const asideBox = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const element = frame.current;
    if (!element) return;
    const fit = () => {
      if (window.matchMedia("(max-width: 720px)").matches) {
        element.style.removeProperty("--card-face-h"); element.style.removeProperty("--card-face-w");
        return;
      }
      // 清單在左側時佔寬度；窄螢幕排到卡片上方時改佔高度。
      const listRect = listBox.current?.getBoundingClientRect();
      const stacked = !!listRect && listRect.width > element.clientWidth / 2;
      const listWidth = listRect && !stacked ? listRect.width + GAP : 0;
      const asideRect = asideBox.current?.getBoundingClientRect();
      const asideWidth = asideRect && asideRect.width > 0 ? asideRect.width + GAP : 0;
      const listHeight = listRect && stacked ? listRect.height + GAP : 0;
      const top = element.getBoundingClientRect().top + window.scrollY;
      const height = Math.round(window.innerHeight - top - 28 - SHELL_CHROME - listHeight);
      const width = Math.min(MAX_FACE_WIDTH, Math.round(element.clientWidth - listWidth - asideWidth - 2 * (NAV_BUTTON + GAP) - SHELL_PADDING));
      element.style.setProperty("--card-face-h", `${Math.max(height, 120)}px`);
      element.style.setProperty("--card-face-w", `${Math.max(width, 320)}px`);
    };
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  });
  return <div ref={frame} className="card-nav-frame" role="group" aria-label="概念卡操作">
    {list && <div ref={listBox} className="card-list-column">{list}</div>}
    <div className="card-stage-column">
      <div className="card-nav-row">
        <button type="button" className="card-nav-button is-prev" aria-label="上一張" disabled={prevDisabled} onClick={onPrev}><Icon name="chevron-left" size={26} /></button>
        <div className="card-shell">
          <Progress className="card-shell-progress" max={progress.max} value={progress.value} aria-label={progress.label} />
          <div className="card-shell-face">{children}</div>
        </div>
        <button type="button" className="card-nav-button is-next" aria-label={nextLabel} disabled={nextDisabled} onClick={onNext}><Icon name={nextLabel === "下一張" ? "chevron-right" : "check"} size={26} /></button>
      </div>
      <div className="card-dock" role="group" aria-label="標記與頁數">{dock}</div>
    </div>
    {aside && <div ref={asideBox} className="card-aside-column">{aside}</div>}
  </div>;
}
