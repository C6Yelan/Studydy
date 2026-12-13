/**
 * 統一各類清單的頁首配置。
 *
 * 主要內容：清單標題與說明、主要操作入口。
 * 關係：由教材、卡組和 Podcast 等清單頁使用。
 * 流程位置：頁首內容與操作 → CollectionHeader → 清單頁首。
 */

import type { ReactNode, Ref } from "react";

/**
 * 我的群島、概念卡、Podcast 三個清單頁共用的頁首：標題＋說明（含數量），右側主要操作。
 * 各頁不另設搜尋框，統一使用左側欄的全站搜尋。
 */
export function CollectionHeader({
  title, subtitle, actions, headingRef,
}: {
  title: string;
  subtitle: ReactNode;
  actions?: ReactNode;
  headingRef?: Ref<HTMLHeadingElement>;
}) {
  return <header className="library-header collection-head">
    <div className="collection-head-text">
      <h1 ref={headingRef} tabIndex={-1}>{title}</h1>
      <p className="library-subtitle">{subtitle}</p>
    </div>
    {actions && <div className="state-actions collection-head-actions">{actions}</div>}
  </header>;
}
