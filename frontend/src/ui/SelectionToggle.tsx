/**
 * 提供可反覆切換的選取控制項。
 *
 * 主要內容：選取狀態、按鈕呈現、變更通知。
 * 關係：由挑選概念等清單使用，由呼叫端控制選取狀態。
 * 流程位置：目前狀態 → 選取按鈕 → 呼叫端更新選取。
 */

import type { ReactNode } from "react";
import "./selection-toggle.css";

export function SelectionToggle({ pressed, onChange, children }: {
  pressed: boolean; onChange: (pressed: boolean) => void; children: ReactNode;
}) {
  return <button type="button" className="selection-toggle" aria-pressed={pressed}
    title={pressed ? "顯示全部" : "只看已選"} onClick={() => onChange(!pressed)}>{children}</button>;
}
