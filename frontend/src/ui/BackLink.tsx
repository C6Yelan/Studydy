/**
 * 提供頁面統一的返回入口。
 *
 * 主要內容：返回按鈕樣式、路由與自訂返回操作。
 * 關係：由各功能頁使用，透過 routes.ts 導覽並用 Icon 顯示箭頭。
 * 流程位置：使用者啟動返回 → BackLink → 上層路由或呼叫端操作。
 */

import { writeRoute, type AppRoute } from "../app/routes";
import { Icon } from "./Icon";

/** 全站統一的返回控制：白色膠囊＋左箭頭，放在頁面內容左上方。 */
export function BackLink({ label, route, onClick }: { label: string; route?: AppRoute; onClick?: () => void }) {
  return <button className="back-link" type="button" title={label} onClick={() => (onClick ? onClick() : route && writeRoute(route))}>
    <Icon name="arrow-left" size={17} /><span>{label}</span>
  </button>;
}
