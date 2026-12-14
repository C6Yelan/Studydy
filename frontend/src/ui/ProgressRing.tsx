/**
 * 共用顯示比例的環形進度。
 *
 * 主要內容：環形比例、色調與圓心內容。
 * 關係：由學習及工作進度元件使用，和 Progress 共用 progress.css。
 * 流程位置：進度比例 → ProgressRing → 圓環與標示。
 */

import "./progress.css";
/** 圓形進度；ratio 為 0–1，children 顯示在圓心。 */
export function ProgressRing({ ratio, tone = "default", size = 38, children }: {
  ratio: number; tone?: "default" | "warning" | "complete"; size?: number; children?: React.ReactNode;
}) {
  const stroke = 5;
  const radius = (size - stroke) / 2;
  const circumference = 2 * Math.PI * radius;
  const filled = Math.max(0, Math.min(1, ratio)) * circumference;
  return <span className={`progress-ring is-${tone}`} style={{ width: size, height: size }}>
    <svg viewBox={`0 0 ${size} ${size}`} width={size} height={size} aria-hidden="true">
      <circle cx={size / 2} cy={size / 2} r={radius} fill="none" className="progress-ring-track" strokeWidth={stroke} />
      {filled > 0 && <circle cx={size / 2} cy={size / 2} r={radius} fill="none" className="progress-ring-fill" strokeWidth={stroke} strokeLinecap="round"
        strokeDasharray={`${filled} ${circumference}`} transform={`rotate(-90 ${size / 2} ${size / 2})`} />}
    </svg>
    {children != null && <em>{children}</em>}
  </span>;
}
