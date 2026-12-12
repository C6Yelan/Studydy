/**
 * 提供 Podcast 清單中的管理操作。
 *
 * 主要內容：管理選單、行內改名和刪除確認、失敗提示與資料更新。
 * 關係：由 PodcastLibrary 使用，透過 Podcast API 操作並通知清單。
 * 流程位置：節目狀態 → 管理操作 → 更新或移除清單項目。
 */

import { useEffect, useRef, useState } from "react";
import { InlineConfirm } from "../../ui/InlineConfirm";
import { errorMessage, type StudydyApiClient } from "../../api/client";
import type { PodcastSummary } from "../../api/contracts";
import { InlineNameEditor, validName } from "../material-flow/InlineNameEditor";
import { useDismissibleMenu } from "../material-flow/useDismissibleMenu";

export function PodcastManagement({ item, apiClient, onChanged, onDeleted }: {
  item: PodcastSummary; apiClient: StudydyApiClient;
  onChanged: () => void; onDeleted: () => void;
}) {
  const [mode, setMode] = useState<"rename" | "delete" | null>(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const menu = useRef<HTMLDetailsElement>(null);
  const opener = useRef<HTMLElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const interacted = useRef(false);
  const active = useRef(false), inFlight = useRef(false);
  useDismissibleMenu(menu, opener);
  useEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  useEffect(() => {
    if (!interacted.current) return;
    if (mode === "rename") { input.current?.focus(); input.current?.select(); }
    else opener.current?.focus({ preventScroll: true });
  }, [mode]);
  const closeRename = () => { if (!inFlight.current) { setError(null); setMode(null); } };
  const choose = (next: "rename" | "delete") => {
    if (menu.current) menu.current.open = false;
    interacted.current = true;
    setName(item.name); setError(null); setMode(next);
  };
  const submit = async () => {
    if (!mode || inFlight.current || (mode === "rename" && !validName(name))) return;
    inFlight.current = true; setBusy(true); setError(null);
    try {
      if (mode === "rename") {
        await apiClient.podcastAction(item.podcast_id, { schema: "podcast-action/v1", action: "rename", name: name.trim(), expected_version: item.version });
        if (active.current) { setMode(null); onChanged(); }
      } else {
        await apiClient.deletePodcast(item.podcast_id);
        if (active.current) { onDeleted(); }
      }
    } catch (failure) {
      if (active.current) { setError(errorMessage(failure)); onChanged(); }
    } finally { inFlight.current = false; if (active.current) setBusy(false); }
  };
  return <>
    <details ref={menu} className="material-management-menu podcast-management" name="podcast-management" hidden={mode !== null}>
      <summary ref={opener} role="button" tabIndex={0} aria-label={`管理 Podcast「${item.name}」`}>⋯</summary>
      <div><button type="button" onClick={() => choose("rename")}>重新命名</button>
        <button type="button" className="material-delete-action" onClick={() => choose("delete")}>刪除 Podcast</button></div>
    </details>
    {mode !== "rename" && <h2 title={item.name}>{item.name}</h2>}
    {mode === "rename" && <InlineNameEditor label="Podcast 名稱" name={name} busy={busy} error={error} inputRef={input}
      onChange={setName} onSave={() => void submit()} onCancel={closeRename} />}
    {mode === "delete" && <InlineConfirm message="確定刪除？" label="刪除 Podcast 確認" confirmLabel="刪除" confirmAriaLabel="確認刪除 Podcast"
      busyLabel="正在刪除…" busy={busy} error={error} onCancel={closeRename} onConfirm={() => void submit()} />}
  </>;
}
