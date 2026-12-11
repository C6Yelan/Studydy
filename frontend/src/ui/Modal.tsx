/**
 * 提供共用的原生對話框外框。
 *
 * 主要內容：開關同步、取消與背景區點擊、內容及鍵盤事件轉交。
 * 關係：由搜尋及功能對話框使用，外觀由 modal.css 提供。
 * 流程位置：呼叫端開關 → Modal → 對話框內容與關閉事件。
 */

import { useEffect, useRef, type ReactNode } from "react";

export function Modal({ label, open, onClose, className, children, onKeyDown }: {
  label: string; open: boolean; onClose: () => void; className: string; children: ReactNode; onKeyDown?: React.KeyboardEventHandler<HTMLDialogElement>;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current!;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);
  // Escape 交給呼叫端同步更新 open，避免原生對話框已關閉但畫面仍以為開著。
  return (
    <dialog
      ref={ref}
      className={`header-dialog ${className}`}
      role="dialog"
      aria-modal="true"
      aria-label={label}
      onKeyDown={onKeyDown}
      onCancel={(event) => { event.preventDefault(); onClose(); }}
      onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}
    >
      {open && children}
    </dialog>
  );
}
