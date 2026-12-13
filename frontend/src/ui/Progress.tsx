/**
 * 共用顯示工作量的條形進度。
 *
 * 主要內容：比例計算、色調、無障礙欄位。
 * 關係：由處理與學習畫面傳入計數，外觀來自 progress.css。
 * 流程位置：完成量及上限 → Progress → 進度條。
 */

import type { CSSProperties } from "react";
import "./progress.css";

export function Progress({ value, max = 100, tone = "default", className = "", ...aria }: {
  value?: number; max?: number; tone?: "default" | "warning" | "complete";
  className?: string; "aria-label": string; "aria-valuetext"?: string;
}) {
  const known = value !== undefined && max > 0;
  const current = known ? Math.max(0, Math.min(max, value)) : undefined;
  return <span className={`studydy-progress is-${tone}${known ? "" : " is-indeterminate"} ${className}`}
    role="progressbar" aria-valuemin={0} aria-valuemax={known ? max : undefined} aria-valuenow={current} {...aria}
    style={{ "--progress-ratio": known ? `${current! / max * 100}%` : undefined } as CSSProperties}>
    <span className="studydy-progress-fill" />
  </span>;
}
