/**
 * 按教材已有的內容提示刪除影響並要求確認。
 *
 * 主要內容：刪除影響提示、確認與提交、通知呼叫端刪除已受理。
 * 關係：由來源、處理及主題建立介面使用，文案由 material-delete-copy.ts 提供。
 * 流程位置：教材與工作狀態 → 影響確認 → 刪除結果。
 */

import { useEffect, useId, useRef, useState } from "react";

import { errorMessage, type StudydyApiClient } from "../../api/client";
import { materialDeleteCopy } from "./material-delete-copy";
import type { MaterialLibraryItem, SourceView, MaterialDiscardView } from "../../api/contracts";

export function MaterialRemoveControl({
  apiClient,
  materialId,
  onAccepted,
  inActionRow = false,
  material,
  sources,
  actionLabel = "刪除教材",
  confirmationDescription,
}: {
  apiClient: StudydyApiClient;
  materialId: string;
  onAccepted: (state: MaterialDiscardView["state"]) => void;
  inActionRow?: boolean;
  material?: MaterialLibraryItem | null;
  sources?: SourceView[];
  actionLabel?: string;
  confirmationDescription?: string;
}) {
  const copy = materialDeleteCopy(material, sources);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [removing, setRemoving] = useState(false);
  const inFlight = useRef(false);
  const mounted = useRef(true);
  const action = useRef<HTMLButtonElement>(null);
  const keep = useRef<HTMLButtonElement>(null);
  const title = useId();
  const interacted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  useEffect(() => {
    if (!interacted.current) return;
    if (confirming) keep.current?.focus();
    else action.current?.focus();
  }, [confirming]);
  const submit = async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError(null);
    try {
      const result = await apiClient.discardMaterial(materialId);
      if (!mounted.current) return;
      setRemoving(true);
      onAccepted(result.state);
    } catch (failure) {
      if (mounted.current) setError(`無法刪除教材。${errorMessage(failure)}`);
    } finally {
      inFlight.current = false;
      if (mounted.current) setBusy(false);
    }
  };
  // 伺服器受理後留在移除中狀態，讓清理工作完成前的畫面反映已提交的刪除操作。
  if (removing)
    return (
      <p className="material-remove-message" role="status">
        正在刪除…
      </p>
    );
  const content = (
    <>
      {(inActionRow || !confirming) && (
        <button
          ref={action}
          className="secondary-button danger-button"
          type="button"
          disabled={confirming || busy}
          onClick={() => {
            interacted.current = true;
            setConfirming(true);
          }}
        >
          {actionLabel}
        </button>
      )}
      {confirming && (
        <section
          className="cancel-confirmation"
          aria-labelledby={title}
          onKeyDown={(event) => {
            if (event.key === "Escape" && !busy) {
              setConfirming(false);
              setError(null);
            }
          }}
        >
          <h3 id={title}>確定要刪除這份教材嗎？</h3>
          {copy.notice && <p>{copy.notice}</p>}
          <p>{confirmationDescription??copy.scope}</p>
          <div className="state-actions">
            <button
              ref={keep}
              className="secondary-button"
              type="button"
              disabled={busy}
              onClick={() => {
                setConfirming(false);
                setError(null);
              }}
            >
              取消
            </button>
            <button
              className="secondary-button cancel-confirm-button"
              type="button"
              disabled={busy}
              onClick={() => void submit()}
            >
              確認刪除
            </button>
          </div>
        </section>
      )}
      {busy && (
        <p className="material-remove-message" role="status">
          正在刪除…
        </p>
      )}
      {error && (
        <p className="form-error material-remove-message" role="alert">
          {error}
        </p>
      )}
    </>
  );
  return inActionRow ? content : <div className="material-remove-control">{content}</div>;
}
