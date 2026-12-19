[English](README.md) | 繁體中文

# Studydy

本地 AI 學習系統。Studydy 將學習者自己的教材整理成可回查來源頁碼或區塊的知識地圖，再依地圖產生觀念題組、錯題補強與持久學習紀錄。

Studydy 是國立高雄大學資訊管理學系的團隊畢業專題，由六人團隊完成。C6Yelan 主要負責系統架構、本地 LLM 整合、後端開發、前端整合、部署與系統驗證。

**上傳教材 → 確認來源 → 分析與檢核 → 知識地圖 → 題組練習 → 錯題補強**

## 解決的問題

學習資料分散在投影片、PDF、筆記、錄音與網頁，一般 AI 的回答又難以對照原文。Studydy 讓每個產生的項目都綁定其來源，學習者可以回到原頁或區塊自行判斷。

## 核心功能

- 支援輸入：PDF、DOC／DOCX、PPT／PPTX、UTF-8 TXT、Markdown、圖片（PNG／JPG／WebP，多張合成一份）、音訊（MP3／M4A／WAV）、影片（MP4，只保留音軌）與 YouTube 連結。音訊與影片在本機轉成逐字稿。
- 由概念、Claim 與 Relation 組成的知識地圖，並提供建議學習順序。
- 觀念題組、評分與錯題補強。
- 追加來源會建立教材的新版本，並可承接符合條件的作答證據。
- 除主流程外，程式碼另包含筆記與標註、概念卡與 Anki／PDF 匯出、主題研究（OpenAlex、Crossref、SearXNG）、Podcast 講稿搭配 CosyVoice 3 配音與影片渲染、瀏覽器端語音問答，以及 XP／徽章／連續天數。見 [docs/usage.md](docs/usage.md)。

## 本地 AI 整合

- 文字分析與出題透過 OpenAI 相容的 `/v1/chat/completions` 呼叫自架 vLLM 服務，使用 `response_format: json_schema` 與 `strict: true`（[backend/src/runtime/semantic_service.py](backend/src/runtime/semantic_service.py)）。
- 先以服務端 tokenizer（`/tokenize`）計算輸入 token，再決定輸出額度與分批大小。
- 原生文字不足時，改用本機 Unlimited-OCR 處理掃描或純圖片頁面（[backend/src/pdf_evidence/ocr_page_evidence.py](backend/src/pdf_evidence/ocr_page_evidence.py)）。
- 模型、vLLM 版本、`max_model_len`、prompt、schema 版本與 token 預算固定在 [local_ai/runtime-lock.json](local_ai/runtime-lock.json)，工作建立時保存快照。

## 知識地圖與來源追溯

- 概念、Claim、Relation、文件樹與學習路徑在 [backend/src/knowledge_map/](backend/src/knowledge_map/) 建構與驗證。例如：關係 ID 必須由內容雜湊產生、端點必須存在、拒絕自環與反向重複，`evidence_refs` 必須存在且屬於該章節（[structure_validation.py](backend/src/knowledge_map/structure_validation.py)）。
- 語意去重在 [consolidation.py](backend/src/knowledge_map/consolidation.py)。建議學習順序由先備關係的拓撲排序決定（[structure_rules.py](backend/src/knowledge_map/structure_rules.py)）。
- 每個頁面或區塊保留 Evidence：優先使用原生文字，不足時使用本機 OCR。
- 題目規格 `source-span-single-choice/v3` 要求 `source_quote` 必須是 Evidence 的連續子字串（[docs/learning.md](docs/learning.md)）。
- 分析分批執行並保存 checkpoint，中斷後可接續（[backend/src/pdf_evidence/material_pipeline.py](backend/src/pdf_evidence/material_pipeline.py)）。

## 系統架構

圖形依 [docs/architecture.md](docs/architecture.md) 的資料流圖繪製。

```mermaid
flowchart LR
    UI[React 前端] --> API[FastAPI]
    API --> DB[(PostgreSQL)]
    API --> Store[(Artifact store)]
    DB --> Worker[教材 Worker]
    Worker --> Convert[沙箱轉檔]
    Worker --> STT[本機語音辨識]
    STT --> Convert
    Worker --> Evidence[原生文字／Unlimited-OCR]
    Evidence --> Model[語意模型服務 - vLLM]
    Model --> Validate[來源與結構驗證]
    Validate --> Index[檢索索引]
    Index --> DB
    Validate --> Store
    UI --> Retrieve[依問題檢索原文]
    DB --> Retrieve
    Retrieve --> Answer[有界回答與引用核對]
```

Nginx 代理同源 `/v1` API。語意模型是獨立運行的服務，不在 Compose 應用堆疊內；模型離線時仍可登入及讀取已保存內容。

## 模型輸出驗證

核心設計原則：模型輸出只是候選，必須綁定原文 Evidence 並通過程式驗證才會發布（[docs/architecture.md](docs/architecture.md)）。

- 拒絕重複的 JSON key 與 NaN。
- `finish_reason` 不是 `stop` 的回應視為截斷；原文沒有的失控疊字也會被偵測。兩種情況都以較小的輸出上限重試一次。
- 被拒絕的候選只寫入私人本機診斷目錄，不進一般 log（[backend/src/runtime/model_calls.py](backend/src/runtime/model_calls.py)、[docs/limitations.md](docs/limitations.md)）。
- 背景 worker 以 PostgreSQL lease 與 token 領取工作；lease 已過期的 worker 不得發布結果（[backend/src/runtime/workers.py](backend/src/runtime/workers.py)）。
- 文件轉檔在 Bubblewrap + LibreOffice 沙箱中執行（[backend/src/document_normalization/](backend/src/document_normalization/)）。
- 資料庫結構變更為 [backend/migrations/](backend/migrations/) 中的 33 份 SQL migration，由專案自寫的 runner 以 checksum 套用。

## 技術堆疊

第三方模型與框架照原樣使用；本專案自己的工作是整合、資料流與輸出驗證。

| 領域 | 技術 | 來源 |
| --- | --- | --- |
| 前端 | React 19、TypeScript、Vite、@xyflow/react、KaTeX、vad-web、onnxruntime-web | [frontend/package.json](frontend/package.json) |
| 後端 | Python 3.12、FastAPI、SQLAlchemy、psycopg、PostgreSQL 18、PyMuPDF、trafilatura、yt-dlp、genanki | [backend/pyproject.toml](backend/pyproject.toml) |
| 文字模型 | Gemma 4（Google，第三方模型），由 vLLM（第三方）提供服務 | [local_ai/runtime-lock.json](local_ai/runtime-lock.json) |
| OCR | Unlimited-OCR（第三方） | [local_ai/](local_ai/) |
| 語音 | Whisper／faster-whisper（逐字稿與字幕對齊）、CosyVoice 3（配音），皆為第三方 | [ops/podcast/](ops/podcast/) |
| 部署 | Docker Compose、Nginx | [compose.yaml](compose.yaml) |

## 安裝與使用

- [安裝與啟動](docs/getting-started.md)：主機需求、設定、服務管理與備份。本機預設入口 http://127.0.0.1:4173。
- [使用指南](docs/usage.md)：教材、地圖、練習與進度恢復。
- [部署](docs/deployment.md)：從 checkout 重建與重新部署、release SHA 與 rollback。
- 完整運行需要安裝 Docker 的 Linux 主機、供本機 OCR 使用的 NVIDIA GPU，以及另外提供的 vLLM 文字模型服務（見「限制」）。

## 限制

- 模型輸出尚未經過正式的人工品質評估。概念、Claim、Relation 與題目應對照教材確認；程式能檢查來源、字面值、結構、重複與答案一致性，不能保證語意全部正確（[docs/limitations.md](docs/limitations.md)）。
- 完整運行需要大型 GPU 資源：本機 OCR 需要 NVIDIA GPU，文字模型以 vLLM 提供（鎖定的模型為 31B 參數的量化 Gemma 4）。Windows 與 macOS 沒有原生啟動流程。
- 帳號沒有 Email 驗證、Email 密碼重設、OAuth 或 MFA。
- OCR 與語音辨識可能漏字或聽錯；手寫、低解析度與斜拍影像較弱。YouTube 讀取依賴 yt-dlp，網站改版可能造成失敗，也可能與該服務的條款衝突。
- 部分模組仍有已記錄的循環依賴（[docs/architecture.md](docs/architecture.md)）。
- 檔案與資料保存在部署主機；AI 操作會把必要內容傳送至設定的模型服務。

## 文件

| 主題 | 文件 |
| --- | --- |
| 模組、資料流、信任邊界 | [系統架構](docs/architecture.md) |
| 轉檔、Evidence、來源、版本 | [教材處理](docs/materials.md) |
| 題組、評分、補強、學習狀態 | [學習與評量](docs/learning.md) |
| 格式、模型品質、覆蓋範圍 | [限制](docs/limitations.md) |
| 容器測試、隔離 API 與瀏覽器回歸 | [測試](docs/testing.md) |

## 歸屬與授權

- 原創程式碼採 [MIT License](LICENSE)。第三方元件、模型與介面素材適用各自條款，見 [THIRD_PARTY_CONTENT.md](THIRD_PARTY_CONTENT.md)。
- 第三方：Gemma 4、vLLM、Unlimited-OCR、CosyVoice 3、Whisper／faster-whisper、yt-dlp、Tabler Icons（MIT）、vad-web（ISC）、Silero VAD（MIT）、ONNX Runtime Web（MIT）。
- Bubblewrap seccomp 設定改自 [Moby profiles](https://github.com/moby/profiles)（Apache License 2.0，授權文字保留於 [ops/docker/MOBY-LICENSE](ops/docker/MOBY-LICENSE)）。
- 由 CC-CEDICT／MDBG 衍生的概念卡詞表採 CC BY-SA 4.0，署名見 [frontend/public/licenses/concept-icons.txt](frontend/public/licenses/concept-icons.txt)。
- 部分介面插圖為 AI 生成，其條款記錄於 [THIRD_PARTY_CONTENT.md](THIRD_PARTY_CONTENT.md)。
