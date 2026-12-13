/**
 * 建立供測試回查的教材證據來源。
 *
 * 主要內容：組裝 PDF 或簡報原檔下載與預覽的路徑及頁碼。
 * 關係：供知識地圖與學習工作區的 mock 回應組裝來源。
 */

export function evidenceSource(format: "pdf" | "pptx", name: string, artifactId: string, page: number) {
  return {
    schema: "evidence-source/v1",
    format,
    display_name: name,
    original_name: name,
    original_url: `/v1/artifacts/${artifactId}/download`,
    preview_url: `/v1/artifacts/${artifactId}#page=${page}`,
    normalized_page: page,
    accuracy: "exact",
    origin_locators: [],
    label: `PDF 第 ${page} 頁`,
  };
}
