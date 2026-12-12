/**
 * 讓使用者重新執行未完成的教材分析。
 *
 * 主要內容：重試分析、處理按鈕狀態、提交錯誤提示。
 * 關係：由 MaterialRunFailure 使用，發送 API 請求並導向進度頁。
 * 流程位置：原分析工作 → 請求重試 → 新工作進度。
 */

import { useEffect, useRef, useState } from "react";
import { errorMessage, type StudydyApiClient } from "../../api/client";
import { writeRoute } from "../../app/routes";

// 同一教材／工作重試沿用同一意圖，回應遺失時不另建工作。
export function MaterialRunStartControl({
  apiClient,
  materialId,
  retryRun,
}: {
  apiClient: StudydyApiClient;
  materialId: string;
  retryRun: { runId: string; saved: boolean };
}) {
  const intent = useRef<string | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const inFlight = useRef(false);
  const mounted = useRef(true);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  useEffect(() => {
    if (failure && !busy) button.current?.focus({ preventScroll: true });
  }, [failure, busy]);
  const start = async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setFailure(null);
    intent.current ??= crypto.randomUUID();
    try {
      // 由伺服器根據原工作保存狀態決定能否接續，前端沿用相同工作 ID 來重試。
      const next = await apiClient.retryRevision(retryRun.runId, intent.current);
      if (!mounted.current) return;
      intent.current = null;
      writeRoute({ name: "material-run", materialId, runId: next.run_id });
    } catch (error) {
      if (mounted.current) setFailure(`無法重新開始處理，請再試一次。${errorMessage(error)}`);
    } finally {
      inFlight.current = false;
      if (mounted.current) setBusy(false);
    }
  };
  return (
    <>
      <button
        ref={button}
        className="primary-button"
        type="button"
        disabled={busy}
        onClick={() => void start()}
      >
        {busy ? "正在重新處理…" : retryRun.saved ? "接續已保存的分析" : "重新分析原來源"}
      </button>
      {busy && (
        <span className="material-recovery-status" role="status">
          正在重新處理…
        </span>
      )}
      {failure && (
        <p className="form-error material-recovery-error" role="alert">
          {failure}
        </p>
      )}
    </>
  );
}
