/**
 * 為題組區分準備、作答與交卷後的畫面階段。
 *
 * 主要內容：根據題組和準備狀態判斷階段、決定是否可顯示作答。
 * 關係：由 AssessmentSetPanel 用於選擇介面分支。
 * 流程位置：API 題組與畫面狀態 → assessmentPhase → 對應畫面。
 */

import type { AssessmentSetSummary } from "../../api/contracts";

export type AssessmentPhase = "preparation" | "preparing" | "intervention" | "question" | "result";

// resume 摘要與完整題組共用狀態投影，避免讀取時畫面跳動。
export function assessmentPhase(
  group?: Pick<AssessmentSetSummary, "status" | "published_count" | "answered_count"> | null,
): AssessmentPhase {
  if (!group) return "preparation";
  if (group.status === "preparing") return "preparing";
  if (group.status === "partial_ready" || group.status === "failed") return "intervention";
  if (
    ["ready", "in_progress"].includes(group.status) &&
    group.answered_count < group.published_count
  )
    return "question";
  return "result";
}
