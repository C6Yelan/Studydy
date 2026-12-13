# 資料庫結構變更紀錄（migrations）

Studydy 把帳號、教材和作答紀錄存入 PostgreSQL。資料庫結構定義這些資料分別放在哪些表，以及各欄位可以儲存什麼。

新功能需要資料表或欄位時，就在這裡加入下一號 SQL 檔案。這些檔案稱為 migration。系統啟動時會依編號套用尚未執行的檔案。全新安裝會從 0001 套用到 0034，建立目前的完整結構。

文中的專案名詞見[名詞表](../../docs/glossary.md)。

## 為什麼舊檔不能修改

系統每套用一個檔案，就記下整份檔案的「指紋」，也就是檢查碼。下次啟動時會重新計算並比對。舊檔的註解即使只改一個字，檢查碼也會改變。一旦比對不符，系統就會拒絕啟動，以免程式按照錯誤的資料庫結構讀寫資料。

## 閱讀順序

1. 先從下方總表找功能對應的資料表。主鍵欄按鍵順序排列，和其餘欄位合起來就是該表的完整欄位清單。
2. 要查型別、限制、索引或觸發器，從第一欄的建立版本和行號開始，依序看後續修改。跨表外鍵多集中在 0007。
3. 要了解升級過程，從後面的分版說明查各版用途。安裝時仍由載入器依序執行 SQL，包含後來被取代的版本，例如 0014 的起始程度在 0029 移除。

## 0034 現行資料庫結構總表

以下列出 public 中的 53 張永久表。教材段落的來源、頁碼與章節保存在 `material_passages.payload`。查卡片複習狀態或學習承接紀錄所屬的帳號時，分別透過 `card_sets` 或 `study_sessions` 查詢。

### 帳號、帳本與教材

| 表／建立版本與行號、後續修改 | 主鍵 | 其餘欄位 |
| --- | --- | --- |
| `schema_baseline` 0001:3 | `singleton` | `baseline_id`、`prefix_sha256`、`method`、`recorded_at`、`legacy_ledger`、`verification` |
| `schema_migrations` 0001:63 | `version` | `sql_sha256`、`applied_at` |
| `learners` 0001:40，修改 0008 | `learner_id` | `created_at`、`email`、`password_hash`、`display_name` |
| `learner_sessions` 0001:27，修改 0007、0013 | `session_id` | `learner_id`、`token_sha256`、`created_at`、`idle_expires_at`、`absolute_expires_at`、`revoked_at`、`updated_at`、`device_label`、`last_used_at` |
| `materials` 0001:48，修改 0007、0014、0024、0029、0030 | `material_id` | `learner_id`、`source_artifact_id`、`upload_idempotency_key_sha256`、`upload_request_fingerprint`、`created_at`、`display_name`、`discard_requested_at`、`head_revision`、`pending_goal` |
| `artifacts` 0001:13，修改 0007、0016、0020 | `artifact_id` | `learner_id`、`material_id`、`kind`、`media_type`、`sha256`、`size_bytes`、`created_at` |

### 來源、分析與地圖

| 表／建立版本與行號、後續修改 | 主鍵 | 其餘欄位 |
| --- | --- | --- |
| `material_sources` 0002:102，修改 0007 | `source_id` | `learner_id`、`material_id`、`original_artifact_id`、`original_name`、`media_type`、`idempotency_key_sha256`、`request_fingerprint`、`created_at`、`removed_at`、`analysis_scope` |
| `source_normalizations` 0002:118，修改 0007 | `normalization_id` | `learner_id`、`material_id`、`source_id`、`policy`、`status`、`attempt`、`lease_token`、`lease_expires_at`、`normalized_artifact_id`、`mapping_artifact_id`、`page_count`、`error_code`、`created_at`、`updated_at`、`analysis_scope` |
| `material_source_sets` 0002:92，修改 0007 | `source_set_id` | `learner_id`、`material_id`、`manifest`、`digest`、`created_at` |
| `material_source_set_items` 0002:82，修改 0007 | `source_set_id`、`ordinal` | `learner_id`、`material_id`、`source_id`、`normalization_id` |
| `material_processing_runs` 0002:40，修改 0007、0021、0022、0024、0033 | `run_id` | `learner_id`、`material_id`、`source_artifact_id`、`idempotency_key_sha256`、`request_fingerprint`、`runtime_binding`、`status`、`progress_stage`、`completed_pages`、`total_pages`、`error_code`、`output_binding`、`created_at`、`updated_at`、`completed_at`、`cancel_requested_at`、`input_source_set_id`、`bundle_manifest`、`bundle_manifest_sha256`、`base_revision`、`worker_token`、`lease_expires_at`、`runtime_lock_document`、`completed_units`、`total_units`、`maintenance`、`auto_retry_count`、`auto_retry_reason`、`display_summary` |
| `knowledge_structures` 0002:25，修改 0007 | `learner_id`、`material_id`、`structure_revision` | `run_id`、`document`、`created_at` |
| `knowledge_chapters` 0012:8 | `learner_id`、`material_id`、`structure_revision` | `status`、`policy`、`chapters`、`prompt_sha256`、`model_id`、`failed_windows`、`calls`、`attempts`、`error_code`、`lease_token`、`lease_expires_at`、`created_at`、`updated_at` |
| `knowledge_read_indexes` 0006:30，修改 0007 | `learner_id`、`material_id`、`structure_revision` | `outline`、`outline_sha256`、`learning`、`learning_sha256` |
| `knowledge_evidence_refs` 0006:21，修改 0007 | `learner_id`、`material_id`、`structure_revision`、`evidence_id` | `payload`、`content_sha256` |
| `material_retrieval_indexes` 0006:55，修改 0007、0034 | `learner_id`、`material_id`、`structure_revision` | `policy`、`passage_count`、`content_sha256`、`outline` |
| `material_passages` 0006:40，修改 0007、0034 | `learner_id`、`material_id`、`structure_revision`、`position` | `evidence_id`、`concept_ids`、`payload`、`keywords` |
| `card_source_indexes` 0006:13，修改 0007 | `learner_id`、`material_id`、`structure_revision` | `metadata`、`content_sha256` |
| `card_source_concepts` 0006:3，修改 0007 | `learner_id`、`material_id`、`structure_revision`、`concept_id` | `position`、`payload`、`content_sha256` |

### 學習、評量、目標與成就

| 表／建立版本與行號、後續修改 | 主鍵 | 其餘欄位 |
| --- | --- | --- |
| `study_sessions` 0003:156，修改 0007、0014、0034 | `study_session_id` | `learner_id`、`material_id`、`knowledge_structure_revision`、`current_concept_id`、`no_safe_claim_ids`、`deferred_concept_ids`、`last_applied_guidance_revision`、`status`、`idempotency_key_sha256`、`request_fingerprint`、`started_at`、`completed_at`、`last_event_number`、`start_receipts` |
| `assessment_sets` 0003:96，修改 0007、0014、0029 | `set_id` | `learner_id`、`material_id`、`study_session_id`、`knowledge_structure_revision`、`target_concept_id`、`kind`、`target_plan`、`requested_count`、`runtime_lock_document`、`status`、`set_version`、`idempotency_key_sha256`、`request_fingerprint`、`action_receipts`、`lease_token`、`lease_expires_at`、`created_at`、`updated_at`、`sealed_at`、`completed_at`、`diagnostic_set_id` |
| `assessment_set_items` 0003:77，修改 0007、0014、0029 | `set_id`、`ordinal` | `study_session_id`、`knowledge_structure_revision`、`target_concept_id`、`target_claim_id`、`state`、`attempts`、`failure_reason`、`prepared_document`、`assessment_revision` |
| `assessments` 0003:131，修改 0007 | `assessment_revision` | `study_session_id`、`knowledge_structure_revision`、`question_id`、`semantic_identity`、`learning_angle`、`target_concept_id`、`target_claim_id`、`public_document`、`private_answer_document`、`generation_provenance`、`mastery_qualified`、`request_idempotency_key_sha256`、`request_fingerprint`、`created_at` |
| `answer_events` 0003:54，修改 0007 | `answer_event_id` | `study_session_id`、`material_id`、`knowledge_structure_revision`、`assessment_revision`、`question_id`、`semantic_identity`、`target_concept_id`、`target_claim_id`、`selected_option_id`、`is_correct`、`mastery_qualified`、`event_number`、`idempotency_key_sha256`、`request_fingerprint`、`created_at` |
| `assessment_presence` 0025:1 | `learner_id`、`material_id`、`browser_id` | `set_id`、`expires_at` |
| `learning_goals` 0015:2，修改 0019 | `material_id` | `learner_id`、`target_date`、`target_percent`、`baseline_at`、`baseline_revision`、`baseline_assessable_points`、`baseline_completed_points`、`baseline_unavailable_claim_ids`、`notice_revision`、`notice_points`、`daily_date`、`daily_unavailable_claim_ids`、`daily_completed_points`、`daily_quota_points`、`created_at` |
| `goal_milestones` 0019:11 | `material_id`、`kind`、`day` | `learner_id`、`target_date`、`created_at` |
| `learner_exports` 0019:27 | `learner_id`、`kind` | `first_exported_at` |
| `learning_retained_days` 0023:2 | `learner_id`、`source_kind`、`source_id`、`day` | `metrics` |
| `learning_awards` 0023:10 | `learner_id`、`badge_id` | `earned_on`、`seen` |
| `learning_celebrations` 0023:17 | `learner_id` | `seen_level`、`baseline_pending` |

### 卡組與教材版本

| 表／建立版本與行號、後續修改 | 主鍵 | 其餘欄位 |
| --- | --- | --- |
| `card_sets` 0005:3，修改 0007、0030 | `card_set_id` | `learner_id`、`material_id`、`knowledge_structure_revision`、`name`、`concept_ids`、`idempotency_key_sha256`、`request_fingerprint`、`created_at`、`deleted_at`、`version`、`status`、`generation`、`lease_token`、`lease_expires_at`、`card_count`、`page_counts` |
| `card_review_events` 0009:5 | `review_event_id` | `learner_id`、`card_set_id`、`concept_id`、`rating`、`review_count`、`idempotency_key_sha256`、`request_fingerprint`、`created_at` |
| `card_review_states` 0009:28，修改 0034 | `card_set_id`、`concept_id` | `review_count`、`last_rating`、`last_reviewed_at` |
| `material_version_state` 0028:2 | `learner_id`、`material_id` | `target_revision`、`prior_revision`、`previous`、`notice_dismissed`、`automatic_status`、`automatic_move_id`、`automatic_error` |
| `material_version_moves` 0011:7 | `move_id` | `learner_id`、`material_id`、`to_revision`、`idempotency_key_sha256`、`request_fingerprint`、`result`、`created_at` |
| `card_set_moves` 0011:25 | `target_card_set_id` | `source_card_set_id`、`move_id`、`learner_id`、`concept_map` |
| `study_session_moves` 0011:45，修改 0034 | `target_study_session_id` | `source_study_session_id`、`move_id`、`completed_concept_ids` |

### 主題與延伸研究

| 表／建立版本與行號、後續修改 | 主鍵 | 其餘欄位 |
| --- | --- | --- |
| `topic_scopes` 0004:41，修改 0007、0024、0029 | `topic_id` | `learner_id`、`request`、`proposal`、`generation_provider`、`version`、`status`、`research_id`、`approved_sha256`、`approved_at`、`approval_key_sha256`、`idempotency_key_sha256`、`lease_token`、`lease_expires_at`、`error_code`、`created_at`、`material_id`、`base_revision`、`learning_goal` |
| `material_research` 0004:3，修改 0007 | `research_id` | `learner_id`、`material_id`、`base_revision`、`query`、`mode`、`status`、`candidates`、`selection`、`search_query`、`cursor`、`error_code`、`run_id`、`lease_token`、`lease_expires_at`、`idempotency_key_sha256`、`created_at`、`staged_content`、`staged_metadata`、`topic_id`、`deleted_at`、`search_state` |
| `material_research_documents` 0004:31，修改 0007 | `research_id`、`sha256` | `size_bytes`、`content` |

### Podcast、語音與額度

| 表／建立版本與行號、後續修改 | 主鍵 | 其餘欄位 |
| --- | --- | --- |
| `podcasts` 0005:66，修改 0007、0020、0034 | `podcast_id` | `learner_id`、`material_id`、`knowledge_structure_revision`、`name`、`concept_ids`、`episodes`、`status`、`error_code`、`version`、`lease_token`、`lease_expires_at`、`idempotency_key_sha256`、`request_fingerprint`、`created_at`、`video_enabled` |
| `podcast_scenes` 0005:29，修改 0007、0026 | `scene_id` | `podcast_id`、`episode_index`、`input_sha256`、`status`、`alignment`、`checks`、`manifest`、`error_code`、`version`、`lease_token`、`lease_expires_at`、`created_at`、`started_at`、`finished_at` |
| `podcast_videos` 0005:47，修改 0007、0020、0026 | `video_id` | `podcast_id`、`episode_index`、`source_sha256`、`status`、`artifact_id`、`manifest`、`error_code`、`version`、`lease_token`、`lease_expires_at`、`created_at`、`started_at`、`finished_at` |
| `podcast_episode_progress` 0010:5 | `podcast_id`、`episode_index` | `learner_id`、`position_seconds`、`completed_at`、`updated_at` |
| `podcast_listening_days` 0010:21 | `podcast_id`、`episode_index`、`listened_on` | `learner_id`、`listened_seconds`、`updated_at` |
| `voice_conversations` 0005:89，修改 0007 | `conversation_id` | `learner_id`、`material_id`、`knowledge_structure_revision`、`title`、`created_at`、`deleted_at`、`idempotency_key_sha256`、`memory` |
| `voice_turns` 0005:101，修改 0007、0027 | `turn_id` | `conversation_id`、`request_key`、`fingerprint`、`question`、`answer`、`status`、`recording`、`audio`、`error_code`、`lease_token`、`lease_expires_at`、`created_at`、`context`、`mode`、`transcription`、`stage`、`timings` |
| `voice_sentences` 0027:2 | `turn_id`、`index` | `text`、`status`、`audio`、`duration_seconds`、`queued_at` |
| `storage_reservations` 0020:39 | `reservation_id` | `learner_id`、`material_id`、`kind`、`podcast_id`、`episode_index`、`intent_sha256`、`expires_at`、`writer_id`、`bytes`、`created_at` |

### 筆記

| 表／建立版本與行號、後續修改 | 主鍵 | 其餘欄位 |
| --- | --- | --- |
| `material_notes` 0017:2，修改 0018、0024、0032 | `learner_id`、`material_id`、`structure_revision`、`kind` | `status`、`generation`、`paragraphs`、`runtime_lock`、`calls`、`attempts`、`error_code`、`section_plan`、`section_results`、`progress_stage`、`lease_token`、`lease_expires_at`、`created_at`、`updated_at`、`generation_diagnostics`、`started_at`、`published_metadata` |
| `note_annotations` 0017:30，修改 0031 | `annotation_id` | `learner_id`、`material_id`、`kind`、`structure_revision`、`anchor`、`paragraph_snapshot`、`body`、`created_at`、`updated_at`、`block_path`、`start_offset`、`end_offset`、`quote`、`generation` |
| `note_highlights` 0031:2 | `highlight_id` | `learner_id`、`material_id`、`kind`、`structure_revision`、`generation`、`paragraph_id`、`block_path`、`start_offset`、`end_offset`、`quote`、`style`、`paragraph_snapshot`、`created_at` |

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

## 修正與調整（0025–0034）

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
| `0034_drop_unused_columns` | 移除學習進度、Podcast、教材檢索、卡片複習與版本承接中不再使用的欄位及相依的限制與索引 |

## 新增 migration

1. 使用 `NNNN_名稱.sql` 命名檔案。編號接續上一號，不可跳號。
2. 第一行用 `-- ` 開頭，以繁體中文寫一句用途說明。
3. 已套用的檔案不可修改。需要調整時，新增下一號 migration。

## 給開發者

載入器 `backend/src/runtime/storage/migrations.py` 只讀取 `*.sql`。每個檔案的整檔 SHA-256 檢查碼會記入 `schema_migrations`。啟動時若比對不符，系統會回報 `MIGRATION_CHECKSUM_DRIFT`。

0001–0007 還有一項基準標記檢查。全新資料庫套用 0001 時，系統會在 `schema_baseline` 記下基準名稱與這七個檔案的總檢查碼。之後每次啟動，`baseline.py` 都會核對這筆標記。基準不符時拒絕啟動。
