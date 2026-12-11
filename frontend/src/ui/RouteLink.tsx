/**
 * 讓站內導覽保有原生連結操作。
 *
 * 主要內容：網址生成、普通點擊的單頁導覽、保留瀏覽器的其他點擊方式。
 * 關係：由外框及功能頁使用，路徑與歷史交給 routes.ts。
 * 流程位置：AppRoute → 連結 → 新分頁或站內路由。
 */

import type { AnchorHTMLAttributes } from "react";
import { routePath, writeRoute, type AppRoute } from "../app/routes";

// 站內導覽用真正的連結：可在新分頁開啟、複製網址；一般點擊仍走單頁路由。
export function RouteLink({ route, onClick, ...props }: { route: AppRoute } & Omit<AnchorHTMLAttributes<HTMLAnchorElement>, "href">) {
  return <a {...props} href={routePath(route)} onClick={(event) => {
    onClick?.(event);
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    writeRoute(route);
  }} />;
}
