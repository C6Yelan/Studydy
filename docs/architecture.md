# 系統架構

[文件入口](../README.md) · [教材處理](materials.md) · [學習與評量](learning.md)

## 資料流

~~~mermaid
flowchart LR
    UI[React] --> API[FastAPI]
    API --> DB[(PostgreSQL)]
    API --> Store[(Artifact Store)]
    DB --> Worker[教材 Worker]
    Worker --> Convert[隔離轉檔]
    Worker --> STT[本機語音辨識 provider]
    STT --> Convert
    Worker --> Evidence[原生文字／Unlimited-OCR]
    Evidence --> Model[語意模型服務]
    Model --> Validate[來源與結構驗證]
    Validate --> Index[建立教材檢索索引]
    Index --> DB
    UI --> Retrieve[依問題檢索原文]
    DB --> Retrieve
    Retrieve --> Answer[有界回答與引用核對]
    Validate --> Store
~~~

Nginx 代理同源/v1 API。API 處理身分、讀寫邊界及建立工作；worker 執行轉檔、分析／檢核與題組準備。PostgreSQL 保存狀態與 metadata，檔案位於 STUDYDY_DATA_DIR/artifacts。

教材處理由 STUDYDY_MATERIAL_WORKERS 設定執行緒數（預設 1），卡組與主題研究的執行緒數由 STUDYDY_CARD_WORKERS／STUDYDY_RESEARCH_WORKERS 設定（預設 1），題組準備與定期資料復原各維持一條執行緒，不依賴模型種類。啟動復原只執行一次，完成後額外教材執行緒才開始領取；來源正規化與筆記沿用資料庫互斥領取，章節 request_gate 互斥保留；每個領取與發布仍須通過原有 PG lease／token 與來源版本檢查。這項排程隔離不代表模型能同時推論，實際容量仍由 vLLM 服務端控制。

Podcast、影片、研究與語音問答有各自的背景工作。領域規則見[教材處理](materials.md)、[學習與評量](learning.md)及 [Podcast 技術說明](podcast.md)。
後端管理本機 OCR 子程序。外部語意模型獨立運行；模型離線時仍可登入及讀取已保存內容。

## 模組

瀏覽器由 [main.tsx](../frontend/src/main.tsx) 啟動，Nginx 將同源 API 請求交給 [FastAPI](../backend/src/runtime/api/app.py)。[容器入口](../backend/src/runtime/infra/container_app.py)先處理 migration，再啟動應用與背景工作。後端的 `runtime` 協調 API、背景工作與儲存。教材擷取、知識結構及學習規則由同層的領域套件實作。

| 位置 | 責任 |
| --- | --- |
| [runtime/accounts](../backend/src/runtime/accounts/) | 登入、裝置 session、個人檔案與[帳號空間](materials.md#帳號空間)的已保存用量計量及新增工作門檻 |
| [runtime/api](../backend/src/runtime/api/) | HTTP 契約、身分與 Origin 檢查、公開資料投影 |
| [runtime/cards](../backend/src/runtime/cards/) | 卡組選材、生成、設計與複習標記 |
| [runtime/exports](../backend/src/runtime/exports/) | 筆記、地圖、卡組與 Podcast 匯出 |
| [runtime/infra](../backend/src/runtime/infra/) | 啟動環境、模型設定、provider 傳輸與生成工作管理 |
| [runtime/learning](../backend/src/runtime/learning/) | 學習工作區、作答狀態、活動計量、保留統計與徽章 |
| [runtime/materials](../backend/src/runtime/materials/) | 教材工作、索引發布、刪除與版本承接 |
| [runtime/notes](../backend/src/runtime/notes/) | 筆記、章節、個人標記及註記位置 |
| [runtime/podcast](../backend/src/runtime/podcast/) | 講稿、配音、字幕、分鏡、影片與收聽進度 |
| [runtime/research](../backend/src/runtime/research/) | 主題確認、來源搜尋、選讀、取得及匯入 |
| [runtime/review](../backend/src/runtime/review/) | 教材複核、概念整合及疑義投影 |
| [runtime/sources](../backend/src/runtime/sources/) | 檔案及影音上傳、正規化、定位與來源快照 |
| [runtime/storage](../backend/src/runtime/storage/) | 交易、資料表、migration、原檔及其他成品 |
| [runtime/voice](../backend/src/runtime/voice/) | 教材問答、對話保存及語音逐句處理 |
| [runtime/workers.py](../backend/src/runtime/workers.py) | 工作領取、租約、執行與恢復 |
| [runtime/audio.py](../backend/src/runtime/audio.py)、[runtime/errors.py](../backend/src/runtime/errors.py) | 共用音訊契約及來源與成品的錯誤型別 |
| [content_identity.py](../backend/src/content_identity.py) | 共用序列化及內容識別碼 |
| [document_normalization](../backend/src/document_normalization/) | 沙箱轉檔、格式檢查與原檔定位 mapping |
| [pdf_evidence](../backend/src/pdf_evidence/) | 擷取、Evidence 與分析流程 |
| [knowledge_map](../backend/src/knowledge_map/) | 概念、Claim、Relation、檢核與確定性建構 |
| [learning_adaptation](../backend/src/learning_adaptation/) | 題組、私密答案、評分、進度與導覽 |
| [local_ai](../local_ai/) | OCR adapter、protocol 與模型執行設定 |
| [frontend/src/app](../frontend/src/app/) | 全站導覽、路由、搜尋與學習活動外框 |
| [frontend/src/api](../frontend/src/api/) | API client、回應格式驗證與 session 提示 |
| [frontend/src/ui](../frontend/src/ui/) | 按鈕、對話框與進度等跨功能元件 |
| [frontend/src/features](../frontend/src/features/) | 教材上傳、知識地圖、練習、Podcast 等功能畫面 |
| [compose.yaml](../compose.yaml)、[ops/docker](../ops/docker/) | 服務拓樸、映像、Nginx 與轉檔沙箱 |
| [ops/podcast](../ops/podcast/)、[ops/research](../ops/research/)、[ops/tests](../ops/tests/) | 主機語音與影片服務、外部來源驗收、容器邊界驗證 |
| [backend/tests](../backend/tests/)、[local_ai/tests](../local_ai/tests/) | 對應後端各領域及 runtime 的回歸測試、OCR adapter 與通訊格式測試 |
| [frontend/e2e/mock](../frontend/e2e/mock/)、[frontend/e2e/api](../frontend/e2e/api/) | 依前端功能分組，分別使用受控 API 或隔離的真 API 與資料庫 |

功能路由共用 [request_context.py](../backend/src/runtime/api/request_context.py) 的 session、query 與冪等鍵檢查。教材與學習流程的查詢或索引仍會跨層使用。檔案讀取與核對見[教材處理](materials.md#讀取與連線)，匯出依既有授權和固定版本讀取，不建立持久成品或模型工作。

## 模型連線

~~~mermaid
flowchart LR
    Backend[後端 API／worker] --> Text[semantic_service]
    Text -->|直連 HTTP／HTTPS| Gemma[vLLM 上的 Gemma]
    Text -->|SSH 模式| Bridge[model-bridge]
    Bridge -->|SSH| Gemma
    Backend -->|主機 HTTP| Provider[語音與媒體 provider]
    Backend -->|容器內子程序| OCR[Unlimited-OCR]
~~~

| 工作 | 執行位置與入口 | 設定 |
| --- | --- | --- |
| 教材分析、出題、文字問答、Podcast 講稿與分鏡 | [semantic_service.py](../backend/src/runtime/infra/semantic_service.py) 連 vLLM。直連使用服務 origin。SSH 模式經 [model-bridge](../backend/src/runtime/infra/ssh_bridge.py) 轉發固定模型路由。 | `STUDYDY_SEMANTIC_BASE_URL`、`VLLM_API_KEY`，SSH 另啟用 `ssh` profile。 |
| 配音、語音及影音辨識、字幕對齊、影片渲染 | [provider_http.py](../backend/src/runtime/infra/provider_http.py) 呼叫主機的 [provider.py](../ops/podcast/provider.py)。其 `/semantics` 分派在後端直接回到同一文字入口。 | `STUDYDY_PODCAST_PROVIDER_URL`、`STUDYDY_PODCAST_PROVIDER_TOKEN`。現有名稱涵蓋語音與媒體。 |
| 圖片或文字不足的 PDF 頁面 | [Unlimited-OCR 子程序](../local_ai/src/studydy_local_ai/ocr_process.py)在後端容器使用 GPU，從唯讀掛載讀取本機權重。 | [Compose 配置](../compose.yaml)與 [runtime lock](../local_ai/runtime-lock.json)。 |
| Astra | 僅獨立測試站分支有 Astra 測試設定。本分支的正式與自架文字生成使用 Gemma。 | 測試站另行配置。 |

## 資料與保存

| 資料 | 處理及外送 | 部署主機保存 |
| --- | --- | --- |
| 上傳原檔、轉檔與頁面證據 | 文件在後端隔離轉檔，頁面在後端擷取原生文字或本機 OCR。有公開外連圖片的 DOCX／PPTX 會在轉檔前從部署主機向圖檔主機嘗試下載，詳見[來源與轉檔](materials.md#來源與轉檔)。YouTube 逐字稿來自上傳者字幕，沒有可用字幕時會下載暫存音軌做語音辨識。 | 原檔與成品在 artifact store，資料庫連結教材與版本。MP4 的原檔位置只保存音軌，YouTube 的原檔位置只保存影片參照。檔案隨資源管理，沒有固定天數到期。 |
| 文字分析、題組、問答、Podcast 文稿 | 按工作取用必要的證據、問題或講稿內容，送到直連或 SSH 指定的語意服務。遠端的保存方式由服務部署者管理。 | 已發布內容、模型快照與學習紀錄留在部署主機。 |
| 語音與媒體 | 問答錄音、影音音軌、配音文字與對齊／渲染所需資料送主機 provider。YouTube 來源向 YouTube 取得字幕，無適用字幕時下載音軌再交 provider。 | provider 處理用暫存隨工作清理。問答錄音辨識成功或工作結束時依狀態清理，辨識文字、回答及已發布音訊／影片依資源保存。 |
| 公開研究 | 確認主題後向設定的搜尋服務送查詢，並向公開來源讀取候選文件。流程讀取候選論文時，若從已知的同版本公開位置取得不到正文，且論文有有效 DOI、已設定聯絡 email，才會將 DOI 與 email 送往 Unpaywall 查找其他位置。沒有可嘗試的同版本位置時也可進入這個備援流程。語意判讀沿用同一文字模型連線。 | 選讀快照留在主機供核對及匯入，匯入的來源隨教材保存。 |
| 失敗診斷 | 部署主機以私人權限保存，見[模型與學習品質](limitations.md#模型與學習品質)。 | 一般失敗診斷依 30 天門檻清理。教材分析封存另依教材及工作生命週期保存。 |

公開展示使用[自製合成文件](../backend/tests/fixtures/README.md)或[合成人聲回歸音訊](../frontend/e2e/fixtures/voice/README.md)。

## 模型與驗證

模型提出觀念、重點、關係及題目候選；程式驗證來源、頁碼／區塊、字面值、schema、關係循環、授權與答案保密。Structured Output 只保證可解析，結果須完成來源綁定與驗證，再計算 revision 並發布。

只有 prerequisite 關係影響建議學習順序；其他型別保留語意與方向。定義見 [structure_rules.py](../backend/src/knowledge_map/structure_rules.py)。

模型、revision、套件、prompt 與 token 預算以 [runtime-lock.json](../local_ai/runtime-lock.json) 為準。部署位址與 token 由環境提供，工作與題組保存建立時的快照；讀取時核對該快照，不以現行設定替換生成身分。

一般讀取核對 metadata，發布及實際使用檔案時核對 bytes。媒體 Range 及 MP4 匯出可沿用同一程序對未變更檔案的完整性核對，見[讀取與連線](materials.md#讀取與連線)。來源檔損毀會阻止該檔案使用或新結果發布，不會自行刪除已保存地圖。

## 授權與一致性

- Email 正規化後唯一，密碼以隨機 salt 的 scrypt 保存；參數見 [learner_session.py](../backend/src/runtime/accounts/learner_session.py)。
- API 以 HttpOnly session cookie 與 owner scope 授權；寫入檢查 Origin，私人回應使用 private/no-store。前端身分提示不授予資料權限。
- 登出使 client 與私人畫面失效，延遲回應不能恢復另一個帳號資料。
- 修改密碼（`POST /v1/account/password`）須核對目前密碼，成功後撤銷本人其他所有 session，目前 session 沿用原 token（重新簽發會讓同一瀏覽器其他分頁進行中的請求收到 401 而被登出）；目前密碼錯誤整筆不寫入。同帳號 15 分鐘內錯誤 5 次即回 429 `TOO_MANY_ATTEMPTS`，紀錄只在 API 程序記憶體，重啟歸零。`GET /v1/account/sessions`（`account-sessions/v2`）列出本人未撤銷且未逾期的登入：只公開 `session_id`、裝置標籤、登入時間與最後使用時間，目前這個排第一。`DELETE /v1/account/sessions/others` 撤銷其他 session；`DELETE /v1/account/sessions/{session_id}` 撤銷本人另一個登入，目前這個回 400（改用登出），不屬於本人或不存在一律 404。三種寫入先鎖帳號再鎖目前 session，避免兩個裝置同時操作互鎖。
- 裝置標籤在註冊／登入時由伺服器從 User-Agent 解析成「瀏覽器 · 系統」（如 `Chrome · Windows`），只存標籤，不存原始 User-Agent 或 IP；認不出為 NULL。最後使用時間由 session 解析記錄，距上次超過 5 分鐘才寫入，不延長 session 期限；0013 前的 session 以 `updated_at` 代替。
- Material／Study 鎖、版本與唯一約束保護並行操作；lease／worker token 阻擋過期結果發布。
- 學習工作區在同一唯讀快照投影進度，整組交卷在同一交易保存。
- DB 與檔案透過 staging、quarantine 及 reconciliation 保持一致。

資料庫啟動時核對初始化基準及已套用版本，詳見 [migration 檔案與帳本契約](../backend/migrations/README.md)。API 完整定義以 [OpenAPI](http://127.0.0.1:4173/v1/openapi.json) 及 [models.py](../backend/src/runtime/api/models.py) 為準。

Gemma 路徑以服務端 tokenizer 核算輸入，依 runtime lock 的上下文容量分配剩餘輸出。分析／教材檢核至少預留 8K 輸出，出題／題目檢核至少預留 16K（若明確設定較小上限則依該值）。只變更額度時可接續已驗證的分析 checkpoint，原工作快照維持不變。截斷失敗的一般錯誤摘要僅保存階段、固定驗證原因、結束原因與 token 數；原始候選與請求只進入[私人失敗診斷](limitations.md#模型與學習品質)，不混入一般摘要。

## 教材檢索與選讀

問答、研究與 Podcast 依擁有者、教材與版本使用可重建的教材檢索索引。索引與知識結構同交易發布，失敗時目前版本保持原狀。索引可從已保存的資料重建，原文與來源關係仍以 [Evidence](materials.md#evidence-與分析) 為準。

研究須先確認需求才搜尋。外部來源經網路位置、授權與正文身分核對後，原文快照保存於本機供選讀及匯入。公開 API 提供必要的來源與進度，不公開內部快照收據。搜尋及保存規則見[教材處理](materials.md#公開來源搜尋與取得)。
