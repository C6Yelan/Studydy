# Studydy

將個人教材整理成可回查來源的知識地圖，搭配觀念題組、錯題補強與持久學習紀錄。

**上傳教材 → 確認來源 → 分析與檢核 → 知識地圖 → 題組練習 → 錯題補強**

支援 PDF、Office 文件、純文字、圖片、影音及 YouTube 連結，完整範圍見[教材格式](docs/materials.md#來源與轉檔)。可追加來源建立新版本，並承接符合條件的作答證據。

## 交件閱讀順序

1. 用 `git rev-parse HEAD` 記下手上的版本。核心展示是上傳合成教材、回查知識地圖的來源、完成一組練習並重開查看作答紀錄。
2. 看[系統圖與模組地圖](docs/architecture.md)，確認哪些資料留在主機、哪些會送模型服務。
3. 依[乾淨環境試用](docs/getting-started.md#乾淨環境試用)啟動。沒有 GPU 或模型服務時，依[交件驗收證據](docs/testing.md#交件驗收證據)選擇隔離測試並查看驗收進度。
4. 核對[交件內容](#交件內容)、[專案授權](LICENSE)與[第三方內容](THIRD_PARTY_CONTENT.md)。

## 交件內容

| 類別 | 交付方式 |
| --- | --- |
| 程式與授權 | 原創程式、依賴鎖檔、[MIT 授權](LICENSE)及[第三方來源與條款](THIRD_PARTY_CONTENT.md)隨程式交付。 |
| 試用素材 | 使用[專案自製 Office 文件](backend/tests/fixtures/README.md)及[合成人聲回歸音訊](frontend/e2e/fixtures/voice/README.md)。評審可用合成教材重跑，私有教材、錄音、金鑰及真實模型輸出不納入程式包。 |
| 權重與映像 | 自架用模型權重及容器映像由試用者依[安裝指令](docs/getting-started.md#乾淨環境試用)下載或建置，模型版本以[執行設定鎖檔](local_ai/runtime-lock.json)為準。 |
| 待確認素材 | 權利仍待確認的插圖排除於交件包。素材來源及目前權利記載見[第三方內容](THIRD_PARTY_CONTENT.md#介面素材)。 |

## 部署與使用

以 Docker Compose 提供 React 前端、FastAPI、PostgreSQL 與隔離轉檔。教材擷取使用原生文字與 Unlimited-OCR；分析與出題呼叫已部署的 Gemma HTTP／HTTPS 服務。文字不足或重要圖片區域由本機 Unlimited-OCR 處理。

- [公開站 rebuild／redeploy](docs/deployment.md)：直接從本 checkout 建置，記錄核准 SHA 與 rollback，保留 HTTPS Compose 設定。
- [安裝與啟動](docs/getting-started.md)：主機需求、設定、服務管理與備份。預設入口 http://127.0.0.1:4173。
- [使用指南](docs/usage.md)：教材、地圖、練習與進度恢復。
- [測試](docs/testing.md)：不需模型的容器測試及隔離 API／瀏覽器回歸。

## 開發文件

| 主題 | 文件 |
| --- | --- |
| 模組、資料流與信任邊界 | [系統架構](docs/architecture.md) |
| 轉檔、Evidence、來源與版本 | [教材處理](docs/materials.md) |
| 題組、評分、補強與學習狀態 | [學習與評量](docs/learning.md) |
| 分集、配音、字幕與影片 | [Podcast 技術說明](docs/podcast.md) |
| 格式、模型品質與覆蓋範圍 | [限制](docs/limitations.md) |
| 專案名詞 | [名詞表](docs/glossary.md) |

模型品質與測試邊界見[限制](docs/limitations.md)。
