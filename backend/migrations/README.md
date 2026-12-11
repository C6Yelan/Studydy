# 資料庫結構變更紀錄（migrations）

Studydy 把帳號、教材和作答紀錄存入 PostgreSQL。資料庫結構定義這些資料分別放在哪些表，以及各欄位可以儲存什麼。

新功能需要資料表或欄位時，就在這裡加入下一號 SQL 檔案。這些檔案稱為 migration。系統啟動時會依編號套用尚未執行的檔案。全新安裝會從 0001 套用到 0033，建立目前的完整結構。

文中的專案名詞見[名詞表](../../docs/glossary.md)。

## 為什麼舊檔不能修改

系統每套用一個檔案，就記下整份檔案的「指紋」，也就是檢查碼。下次啟動時會重新計算並比對。舊檔的註解即使只改一個字，檢查碼也會改變。一旦比對不符，系統就會拒絕啟動，以免程式按照錯誤的資料庫結構讀寫資料。

## 基礎結構（0001–0007）

| 檔案 | 用途 |
| --- | --- |
| `0001_identity_and_materials` | 帳號、登入 session、教材、上傳檔案；以及記錄哪些 migration 已套用的表 |
| `0002_sources_and_processing` | 教材來源、處理工作、分析出的知識結構；以 trigger 保護來源建立後不可改 |
| `0003_learning_and_assessment` | 學習階段、題組、題目、作答事件；題組發布後不可改 |
| `0004_research` | 主題範圍、延伸研究工作（依主題搜尋外部參考資料）、核對過的參考文件 |
| `0005_cards_and_media` | 概念卡組、語音問答、Podcast 與影片 |
| `0006_read_indexes` | 加快查詢用的索引：教材段落檢索、知識地圖讀取、卡片來源對照 |
| `0007_references` | 所有表建好後補上跨表外鍵 |

## 學習功能（0008–0015）

| 檔案 | 用途 |
| --- | --- |
| `0008_learner_display_name` | 使用者顯示名稱 |
| `0009_card_reviews` | 概念卡「不熟／熟悉」標記與標記事件（XP、徽章依事件計算） |
| `0010_podcast_listening` | Podcast 播放位置跨裝置接續、每日收聽秒數 |
| `0011_version_moves` | 教材新版時，把舊版卡組與學習進度移到新版 |
| `0012_knowledge_chapters` | 知識地圖章節分區（背景工作排隊產生） |
| `0013_session_devices` | 登入裝置清單（瀏覽器 · 系統、最後使用時間） |
| `0014_starting_level` | 起始程度與跨概念診斷（已由 0029 移除） |
| `0015_learning_goals` | 學習目標設定 |

## 媒體、筆記、成就（0016–0024）

| 檔案 | 用途 |
| --- | --- |
| `0016_media_sources` | 圖片組、音訊、YouTube 可作為教材來源；音訊上限 300 MiB |
| `0017_material_notes` | 教材筆記與個人註記 |
| `0018_material_note_diagnostics` | 筆記生成刪減或失敗的摘要碼 |
| `0019_badge_records` | 成就徽章所需紀錄（目標首次設定時間、里程碑、匯出紀錄） |
| `0020_podcast_audio_storage` | Podcast 可選是否生成影片、音訊改存 FLAC、帳號儲存空間上限 |
| `0021_demo_reanalysis` | 指定教材一次性重新分析（維護額度） |
| `0022_material_auto_retry` | 記錄教材處理失敗後的自動重試次數，最多重試一次 |
| `0023_learning_retention` | 教材刪除後保留每日學習計量；記錄已向使用者顯示過的升級與徽章祝賀，避免重複跳出 |
| `0024_material_presentation` | 教材、主題、筆記的顯示摘要 |

## 修正與調整（0025–0033）

| 檔案 | 用途 |
| --- | --- |
| `0025_assessment_presence` | 保存瀏覽器的短效作答狀態 |
| `0026_podcast_step_times` | Podcast 場景與影片各步驟的開始、完成時間，用來顯示實際生成進度 |
| `0027_voice_sentences` | 語音回答拆成逐句串流，記錄每句文字、音訊與各階段耗時 |
| `0028_version_entry_state` | 每份教材記錄目前版本、前一版本與新版承接狀態 |
| `0029_remove_starting_level` | 移除 0014 的起始程度與跨概念診斷，並重整相關作答與 XP 資料 |
| `0030_names_40` | 教材、卡組、Podcast 名稱上限改為 40 字，過長舊資料截斷 |
| `0031_note_highlights` | 儲存筆記中的個人螢光標記與選取範圍的位置 |
| `0032_note_source_sections` | 筆記加上發布時的中繼資料（來源章節資訊） |
| `0033_maintenance_budget_range` | 維護重新分析額度改為每次自訂（1～2000） |

## 新增 migration

1. 使用 `NNNN_名稱.sql` 命名檔案。編號接續上一號，不可跳號。
2. 第一行用 `-- ` 開頭，以繁體中文寫一句用途說明。
3. 已套用的檔案不可修改。需要調整時，新增下一號 migration。

## 給開發者

載入器 `backend/src/runtime/storage/migrations.py` 只讀取 `*.sql`。每個檔案的整檔 SHA-256 檢查碼會記入 `schema_migrations`。啟動時若比對不符，系統會回報 `MIGRATION_CHECKSUM_DRIFT`。

0001–0007 還有一項基準標記檢查。全新資料庫套用 0001 時，系統會在 `schema_baseline` 記下基準名稱與這七個檔案的總檢查碼。之後每次啟動，`baseline.py` 都會核對這筆標記。基準不符時拒絕啟動。
