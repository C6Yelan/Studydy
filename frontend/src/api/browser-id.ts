/**
 * 為需要識別同一瀏覽器的請求提供識別碼。
 *
 * 主要內容：讀取及保存既有識別碼、第一次使用時產生識別碼。
 * 關係：由 StudydyApiClient 用於作答狀態和小幫手提問。
 * 流程位置：瀏覽器儲存 → 瀏覽器識別碼 → API 請求。
 */

// 識別碼由同站分頁共用，讓作答狀態和提問限制使用同一個瀏覽器身分。
const key = "studydy.browser-id";

export function browserId(): string {
  const saved = localStorage.getItem(key);
  if (saved && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(saved)) return saved;
  const id = crypto.randomUUID();
  localStorage.setItem(key, id);
  return id;
}
