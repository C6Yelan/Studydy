/**
 * 提供教材來源的選擇入口與容量說明。
 *
 * 主要內容：檔案與媒體來源類型、來源格式及上傳限制、檔案選取。
 * 關係：由 UploadView 使用，來源能力與上限來自 API。
 * 流程位置：來源能力 → 選擇控制及限制說明 → 待上傳來源。
 */

import { useEffect, useRef, useState, type ReactNode } from "react";
import type { SourceCapabilities } from "../../api/contracts";
import { Icon } from "../../ui/Icon";
import { YoutubeSourceInput } from "./QueuedSourceParts";
import { formatFileSize } from "./material-flow";

export function SourceUploadPicker({capabilities,disabled,hasFiles,inputLabel,error,errorId,onFiles,onSelectionError,onYoutube,children}:{
  capabilities:SourceCapabilities|null; disabled:boolean; hasFiles:boolean; inputLabel:string; error:string; errorId:string;
  onFiles:(files:FileList|null)=>void|Promise<void>; onSelectionError:(message:string)=>void; onYoutube:(url:string)=>void; children?:ReactNode;
}) {
  const formats = capabilities?.formats ?? [], formatsReady = capabilities !== null;
  const [isDragging,setIsDragging] = useState(false);
  const dragDepth=useRef(0),fileInput=useRef<HTMLInputElement>(null);
  const clearDrag=()=>{dragDepth.current=0;setIsDragging(false);};
  useEffect(() => {
    const cancel = (event: KeyboardEvent) => {
      if (event.key === "Escape") clearDrag();
    };
    const input = fileInput.current;
    input?.addEventListener("cancel", clearDrag);
    window.addEventListener("keydown", cancel);
    window.addEventListener("drop", clearDrag);
    window.addEventListener("dragend", clearDrag);
    window.addEventListener("blur", clearDrag);
    return () => {
      input?.removeEventListener("cancel", clearDrag);
      window.removeEventListener("keydown", cancel);
      window.removeEventListener("drop", clearDrag);
      window.removeEventListener("dragend", clearDrag);
      window.removeEventListener("blur", clearDrag);
    };
  }, []);
  useEffect(()=>{if(disabled)clearDrag();},[disabled]);
  return <>
        <label
          className={`file-drop${hasFiles ? " has-file" : ""}${disabled || !formatsReady ? " is-disabled" : ""}${isDragging ? " is-dragging" : ""}`}
          onDragEnter={(event) => {
            event.preventDefault();
            if (!disabled && formatsReady && event.dataTransfer.types.includes("Files")) {
              dragDepth.current++;
              setIsDragging(true);
            }
          }}
          onDragOver={(event) => {
            event.preventDefault();
            event.dataTransfer.dropEffect =
              !disabled && formatsReady && event.dataTransfer.types.includes("Files") ? "copy" : "none";
          }}
          onDragLeave={() => {
            dragDepth.current = Math.max(0, dragDepth.current - 1);
            if (!dragDepth.current) setIsDragging(false);
          }}
          onDrop={(event) => {
            event.preventDefault();
            clearDrag();
            if (disabled || !formatsReady) return;
            const folder = Array.from(event.dataTransfer.items).some(
              (item) => item.webkitGetAsEntry?.()?.isDirectory,
            );
            if (folder || !event.dataTransfer.types.includes("Files"))
              onSelectionError(
                folder ? "不接受資料夾，請選擇教材檔案。" : "請拖曳教材檔案，不接受文字或網址。",
              );
            else void onFiles(event.dataTransfer.files);
          }}
        >
          <input
            ref={fileInput}
            type="file"
            multiple
            accept={formats.map((format) => format.extension).join(",")}
            aria-label={inputLabel}
            aria-describedby={error ? errorId : undefined}
            disabled={disabled || !formatsReady}
            onChange={(event) => {
              void onFiles(event.currentTarget.files);
              // 選取已同步複製到待處理陣列；清空原生值，移除後重選同檔也會觸發 change。
              event.currentTarget.value = "";
            }}
          />
          <span className="file-drop-icon">
            <Icon name="upload" size={26} />
          </span>
          <strong>
            {hasFiles ? "拖放或點擊以加入更多教材" : "把教材拖到這裡，或點一下選擇檔案"}
          </strong>
          <span className="upload-drop-note">每份檔案分開保留；多張圖片會合成一份，依順序變成各頁；音訊與影片會在本機轉成逐字稿。</span>
          <img className="upload-drop-guide" src="/assets/Studydy_角色素材/引導/guide_present.png" alt="" />
        </label>
        {error && (
          <p id={errorId} className="form-error" role="alert">
            {error}
          </p>
        )}
    {children}
    {capabilities?.youtube && <YoutubeSourceInput disabled={disabled} onAdd={onYoutube}/>}
  </>;
}

/** 依實際能力列出可選格式與上限，避免畫面與後端限制不一致。每列是 [分類, 副檔名, 限制]。 */
export function uploadLimitRows(capabilities: SourceCapabilities): [string, string, string][] {
  const groups: [string, string][] = [
    ["document", "文件"],
    ["presentation", "簡報"],
    ["image", "圖片"],
    ["audio", "音訊"],
    ["video", "影片"],
  ];
  const rows = groups.flatMap(([kind, label]): [string, string, string][] => {
    const formats = capabilities.formats.filter((format) => ( /\.pptx?$/.test(format.extension) ? "presentation" : format.kind) === kind);
    if (!formats.length) return [];
    const names = [...new Set(formats.map((format) => format.extension.slice(1).toUpperCase()))].join("、");
    const max = formatFileSize(Math.max(...formats.map((format) => format.max_bytes)));
    return [[label, names, kind === "image" ? `一次 ${capabilities.max_images} 張、合計 ${max}` : `每份 ${max}`]];
  });
  const hours = capabilities.max_media_seconds / 3600;
  const media = capabilities.formats.some((format) => format.kind === "audio" || format.kind === "video");
  return [...rows, media ? ["長度", `音訊、影片最長 ${hours} 小時`, "可選多份"] : ["數量", "可選多份", ""]];
}
