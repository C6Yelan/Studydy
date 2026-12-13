# Studydy

學校交件版使用 Git 標籤 **v1.0.0**。下載程式庫後，可執行 `git rev-parse 'v1.0.0^{commit}'` 查詢標籤指向的完整提交 SHA，再用 `git rev-parse HEAD` 核對目前版本。交件資料包說明會記錄完整 SHA，供驗收比對。

Studydy 將教材整理成可回查原文的知識地圖，提供筆記、概念卡、題組練習與 Podcast。前端、資料庫、教材分析、OCR 與媒體服務以 Docker Compose 在同一台電腦執行。

## 安裝與驗收

1. 依[安裝與啟動](docs/getting-started.md)按驗收項目準備容器與模型。完整生成需要單張 64 GiB 級 NVIDIA GPU、64 GiB RAM、150 GiB SSD。驅動版本、48 GiB 顯存的限制與真機驗收狀態見[限制](docs/limitations.md)。
2. 依[交件資料包還原](docs/submission-restore.md)匯入示範資料，再按[評審使用指南](docs/usage.md)登入 demo，逐份教材核對畫面。交件資料包另附資料庫匯出、教材與成品檔，以及 demo 登入方式。
3. 依[交件驗收證據](docs/testing.md#交件驗收證據)核對實機操作和自動化測試的涵蓋範圍。

## 技術文件與授權

- [系統架構](docs/architecture.md)、[教材處理](docs/materials.md)、[名詞表](docs/glossary.md)
- [學習與評量](docs/learning.md)、[Podcast 技術說明](docs/podcast.md)
- [專案授權](LICENSE)、[第三方內容與素材](THIRD_PARTY_CONTENT.md)
