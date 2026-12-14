/**
 * 讀取並同步個人顯示名稱。
 *
 * 主要內容：首次讀取、接收更新、離開時取消訂閱。
 * 關係：由首頁和個人檔案透過 StudydyApiClient 使用。
 * 流程位置：個人資料 API → useProfile → 頁面名稱。
 */

import { useEffect, useState } from "react";
import type { StudydyApiClient } from "../api/client";
import type { LearnerProfile } from "../api/contracts";

// 名稱與首頁、個人檔案共用；讀取失敗時視為未設定，不阻擋其他功能。
export function useProfile(apiClient: StudydyApiClient): LearnerProfile | null {
  const [profile, setProfile] = useState<LearnerProfile | null>(null);
  useEffect(() => {
    let cancelled = false;
    void apiClient.getProfile().then((value) => { if (!cancelled) setProfile(value); }, () => undefined);
    const unsubscribe = apiClient.onProfileChange(setProfile);
    return () => { cancelled = true; unsubscribe(); };
  }, [apiClient]);
  return profile;
}
