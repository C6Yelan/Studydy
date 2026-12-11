/**
 * 共用教材名稱的輸入欄位。
 *
 * 主要內容：欄位標籤、名稱長度提示、編輯時的變更通知。
 * 關係：由教材建立或設定表單使用，欄位值由呼叫端管理。
 * 流程位置：表單名稱 → 輸入與字數提示 → 呼叫端更新。
 */

import { useId } from "react";
import "./material-name-field.css";

export function MaterialNameField({value,onChange,disabled=false,label="教材名稱",maxLength=40}:{value:string;onChange:(name:string)=>void;disabled?:boolean;label?:string;maxLength?:number}) {
  const errorId=useId();
  return <div className="material-name-field">
    <label><span>{label}</span><input aria-label={label} value={value} disabled={disabled} maxLength={maxLength}
      aria-invalid={!value.trim()} aria-describedby={!value.trim()?errorId:undefined} onChange={event=>onChange(event.target.value)}/></label>
    {!value.trim() && <p id={errorId} className="form-error" role="alert">請填寫{label}。</p>}
  </div>;
}
