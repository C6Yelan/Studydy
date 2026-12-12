/**
 * 讓使用者建立教材時選填學習目標。
 *
 * 主要內容：目標開關、日期與完成比例、設定對話框。
 * 關係：由教材建立流程使用，與 GoalEditor 共用 GoalFields。
 * 流程位置：建立教材表單 → 選填目標 → 隨教材設定提交。
 */

import { useEffect, useRef, useState } from "react";
import { GoalFields, type GoalFormValues } from "./GoalEditor";
import "./creation-learning-settings.css";

export type CreationSettings = { goal: GoalFormValues | null };

export function CreationLearningSettings({ value, today, disabled, onChange }: {
  value: CreationSettings; today: string; disabled: boolean; onChange: (value: CreationSettings) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [hasGoal, setHasGoal] = useState(false);
  const [date, setDate] = useState("");
  const [percent, setPercent] = useState<GoalFormValues["percent"] | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  useEffect(() => { if (editing) dialog.current?.showModal(); }, [editing]);
  return <div className="creation-learning-settings">
    <div>
      <small>{value.goal ? `${value.goal.date} · 掌握 ${value.goal.percent}%` : "尚未設定目標（選填）"}</small></div>
    <button ref={opener} type="button" className="text-button" disabled={disabled} onClick={() => {
      setHasGoal(!!value.goal); setDate(value.goal?.date ?? ""); setPercent(value.goal?.percent ?? null); setEditing(true);
    }}>學習目標</button>
    {editing && <dialog ref={dialog} className="creation-settings-dialog" aria-labelledby="creation-settings-title"
      onCancel={event => { event.preventDefault(); dialog.current?.close(); }}
      onClose={() => { setEditing(false); opener.current?.focus(); }}>
      <form onSubmit={event => {
        event.preventDefault();
        if (hasGoal && (!date || !percent)) return;
        onChange({ goal: hasGoal ? { date, percent: percent! } : null });
        dialog.current?.close();
      }}>
        <h2 id="creation-settings-title">學習目標</h2>
        <p>只影響學習安排。之後可以在教材頁更改。</p>
        <label className="creation-goal-toggle"><input type="checkbox" checked={hasGoal} onChange={event => setHasGoal(event.currentTarget.checked)} />設定學習目標（選填）</label>
        {hasGoal && <GoalFields date={date} percent={percent} today={today} originalDate={value.goal?.date} disabled={false} onDateChange={setDate} onPercentChange={setPercent} />}
        <p className="creation-goal-note">{hasGoal ? "知識地圖建好後，會依目標自動安排每日關卡。" : "略過目標也可以開始學習，之後隨時可設定。"}</p>
        <div className="state-actions">
          <button type="button" className="secondary-button" onClick={() => dialog.current?.close()}>取消</button>
          <button type="submit" className="primary-button" disabled={hasGoal && (!date || !percent)}>套用設定</button>
        </div>
      </form>
    </dialog>}
  </div>;
}
