export function evidenceSource(format: "pdf" | "pptx", name: string, artifactId: string, page: number) {
  return {
    schema: "evidence-source/v1",
    format,
    original_name: name,
    original_url: `/v1/artifacts/${artifactId}/download`,
    preview_url: `/v1/artifacts/${artifactId}#page=${page}`,
    normalized_page: page,
    accuracy: "exact",
    origin_locators: [],
    label: `PDF 第 ${page} 頁`,
  };
}
