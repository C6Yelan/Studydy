/**
 * 在專注作答期間維持短效的作答狀態。
 *
 * 主要內容：進入時登記、定時延長、離開時停止回報。
 * 關係：由 AssessmentSetPanel 使用，透過 API 記錄作答中提問限制。
 * 流程位置：進入題組 → 定期登記作答中 → 離開後交由伺服器期限解除。
 */

import { useEffect, useState } from "react";
import { errorMessage, type StudydyApiClient } from "../../api/client";

export function useAssessmentPresence(api: StudydyApiClient, materialId: string, setId: string | null, answering: boolean) {
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setError(null);
    if (!answering || !setId) return;
    let left = false;
    const report = () => void api.setAssessmentPresence(materialId, setId, true).then(
      () => { if (!left) setError(null); },
      failure => { if (!left) setError(errorMessage(failure)); },
    );
    report();
    const timer = window.setInterval(report, 20000);
    // 離頁只停回報；同瀏覽器其他分頁仍可能作答，交由伺服器期限解除。
    return () => { left = true; window.clearInterval(timer); };
  }, [api, materialId, setId, answering]);
  return error;
}
