/**
 * 組合學習目標摘要的顯示文字。
 *
 * 主要內容：目標比例、達標與到期提示、無可檢測重點提示。
 * 關係：由首頁的教材清單與群島地圖使用，輸入來自 API。
 * 流程位置：學習目標摘要 → 顯示文字 → 目標入口。
 */

import type { LearningGoalSummary } from "../../api/contracts";

export function goalSummaryText(goal: LearningGoalSummary): string {
  if (goal.assessable_points === 0) return `目標 ${goal.target_percent}% · 暫無可檢測重點`;
  if (goal.achieved) return `目標 ${goal.target_percent}% 已達成`;
  if (goal.overdue_days > 0) return `目標 ${goal.target_percent}% · 逾期 ${goal.overdue_days} 天`;
  return `目標 ${goal.target_percent}% · ${goal.days_remaining === 1 ? "今天到期" : `剩 ${goal.days_remaining} 天`}`;
}
