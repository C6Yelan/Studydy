# 資料庫結構變更紀錄（migrations）

Studydy 把帳號、教材和作答紀錄存入 PostgreSQL。資料庫結構定義這些資料分別放在哪些表，以及各欄位可以儲存什麼。

新功能需要資料表或欄位時，就在這裡加入下一號 SQL 檔案。這些檔案稱為 migration。系統啟動時會依編號套用尚未執行的檔案。交件版從空資料庫套用 [0001_school.sql](0001_school.sql) 建立完整結構。後續變更從 0002 起依序新增。

文中的專案名詞見[名詞表](../../docs/glossary.md)。

## 為什麼舊檔不能修改

系統每套用一個檔案，就記下整份檔案的「指紋」，也就是檢查碼。下次啟動時會重新計算並比對。舊檔的註解即使只改一個字，檢查碼也會改變。一旦比對不符，系統就會拒絕啟動，以免程式按照錯誤的資料庫結構讀寫資料。

## 交件版初始化基準

首次安裝時，載入器在同一筆交易內建立資料表、寫入基準標記和第一筆帳本紀錄。啟動時會先核對 `schema_baseline` 的 `baseline_id` 是否為 `studydy-school-0001`，再比對 `prefix_sha256` 與 0001 全檔的 SHA-256。基準不符會回報 `BASELINE_IDENTITY_MISMATCH`。新增版本不會改變這個基準。

[載入器](../src/runtime/storage/migrations.py) 會逐版比對 `schema_migrations` 記下的檢查碼。檢查碼不同會回報 `MIGRATION_CHECKSUM_DRIFT`。若要從其他結構匯入資料，先在空庫初始化交件版，再按欄位匯入業務資料，保留交件版自己的基準與帳本。

## 資料表與約束

點選表名可查看建表語句。主鍵欄按鍵順序排列。最後一欄依序列出唯一約束、外鍵、檢查約束的數量，主鍵與欄位的非空限制另計。完整條件見各表定義和同檔的 `ADD CONSTRAINT`。跨領域外鍵集中在[檔案末段](0001_school.sql#L1320)。

以下列出 public 中的 52 張永久表。教材段落的來源、頁碼與章節保存在 `material_passages.payload`。查卡片複習狀態或學習承接紀錄所屬的帳號時，分別透過 `card_sets` 或 `study_sessions` 查詢。

### 帳號、帳本與教材

| 資料表 | 主鍵 | 其餘欄位 | 唯一／外鍵／檢查 |
| --- | --- | --- | --- |
| [`schema_baseline`](0001_school.sql#L3) | `singleton` | `baseline_id`、`prefix_sha256`、`method`、`recorded_at`、`legacy_ledger`、`verification` | 0／0／3 |
| [`schema_migrations`](0001_school.sql#L107) | `version` | `sql_sha256`、`applied_at` | 0／0／1 |
| [`learners`](0001_school.sql#L74) | `learner_id` | `created_at`、`email`、`password_hash`、`display_name` | 1／0／2 |
| [`learner_sessions`](0001_school.sql#L56) | `session_id` | `learner_id`、`token_sha256`、`created_at`、`idle_expires_at`、`absolute_expires_at`、`revoked_at`、`updated_at`、`device_label`、`last_used_at` | 1／1／3 |
| [`materials`](0001_school.sql#L90) | `material_id` | `learner_id`、`source_artifact_id`、`upload_idempotency_key_sha256`、`upload_request_fingerprint`、`created_at`、`display_name`、`discard_requested_at`、`head_revision`、`pending_goal` | 3／3／3 |
| [`artifacts`](0001_school.sql#L13) | `artifact_id` | `learner_id`、`material_id`、`kind`、`media_type`、`sha256`、`size_bytes`、`created_at` | 1／1／3 |

### 來源、分析與地圖

| 資料表 | 主鍵 | 其餘欄位 | 唯一／外鍵／檢查 |
| --- | --- | --- | --- |
| [`material_sources`](0001_school.sql#L251) | `source_id` | `learner_id`、`material_id`、`original_artifact_id`、`original_name`、`media_type`、`idempotency_key_sha256`、`request_fingerprint`、`created_at`、`removed_at`、`analysis_scope` | 2／1／2 |
| [`source_normalizations`](0001_school.sql#L267) | `normalization_id` | `learner_id`、`material_id`、`source_id`、`policy`、`status`、`attempt`、`lease_token`、`lease_expires_at`、`normalized_artifact_id`、`mapping_artifact_id`、`page_count`、`error_code`、`created_at`、`updated_at`、`analysis_scope` | 2／3／6 |
| [`material_source_sets`](0001_school.sql#L241) | `source_set_id` | `learner_id`、`material_id`、`manifest`、`digest`、`created_at` | 2／1／1 |
| [`material_source_set_items`](0001_school.sql#L231) | `source_set_id`、`ordinal` | `learner_id`、`material_id`、`source_id`、`normalization_id` | 2／2／1 |
| [`material_processing_runs`](0001_school.sql#L186) | `run_id` | `learner_id`、`material_id`、`source_artifact_id`、`idempotency_key_sha256`、`request_fingerprint`、`runtime_binding`、`status`、`progress_stage`、`completed_pages`、`total_pages`、`error_code`、`output_binding`、`created_at`、`updated_at`、`completed_at`、`cancel_requested_at`、`input_source_set_id`、`bundle_manifest`、`bundle_manifest_sha256`、`base_revision`、`worker_token`、`lease_expires_at`、`runtime_lock_document`、`completed_units`、`total_units`、`auto_retry_count`、`auto_retry_reason`、`display_summary` | 2／2／14 |
| [`knowledge_structures`](0001_school.sql#L171) | `learner_id`、`material_id`、`structure_revision` | `run_id`、`document`、`created_at` | 1／1／4 |
| [`knowledge_chapters`](0001_school.sql#L1106) | `learner_id`、`material_id`、`structure_revision` | `status`、`policy`、`chapters`、`prompt_sha256`、`model_id`、`failed_windows`、`calls`、`attempts`、`error_code`、`lease_token`、`lease_expires_at`、`created_at`、`updated_at` | 0／1／7 |
| [`knowledge_read_indexes`](0001_school.sql#L902) | `learner_id`、`material_id`、`structure_revision` | `outline`、`outline_sha256`、`learning`、`learning_sha256` | 0／1／0 |
| [`knowledge_evidence_refs`](0001_school.sql#L893) | `learner_id`、`material_id`、`structure_revision`、`evidence_id` | `payload`、`content_sha256` | 0／1／0 |
| [`material_retrieval_indexes`](0001_school.sql#L924) | `learner_id`、`material_id`、`structure_revision` | `policy`、`passage_count`、`content_sha256`、`outline` | 0／1／3 |
| [`material_passages`](0001_school.sql#L912) | `learner_id`、`material_id`、`structure_revision`、`position` | `evidence_id`、`concept_ids`、`payload`、`keywords` | 0／1／1 |
| [`card_source_indexes`](0001_school.sql#L885) | `learner_id`、`material_id`、`structure_revision` | `metadata`、`content_sha256` | 0／1／0 |
| [`card_source_concepts`](0001_school.sql#L875) | `learner_id`、`material_id`、`structure_revision`、`concept_id` | `position`、`payload`、`content_sha256` | 0／1／0 |

### 學習、評量、目標與成就

| 資料表 | 主鍵 | 其餘欄位 | 唯一／外鍵／檢查 |
| --- | --- | --- | --- |
| [`study_sessions`](0001_school.sql#L510) | `study_session_id` | `learner_id`、`material_id`、`knowledge_structure_revision`、`current_concept_id`、`deferred_concept_ids`、`last_applied_guidance_revision`、`status`、`idempotency_key_sha256`、`request_fingerprint`、`started_at`、`completed_at`、`last_event_number`、`start_receipts` | 3／1／6 |
| [`assessment_sets`](0001_school.sql#L450) | `set_id` | `learner_id`、`material_id`、`study_session_id`、`knowledge_structure_revision`、`target_concept_id`、`kind`、`target_plan`、`requested_count`、`runtime_lock_document`、`status`、`set_version`、`idempotency_key_sha256`、`request_fingerprint`、`action_receipts`、`lease_token`、`lease_expires_at`、`created_at`、`updated_at`、`sealed_at`、`completed_at`、`diagnostic_set_id` | 2／2／10 |
| [`assessment_set_items`](0001_school.sql#L431) | `set_id`、`ordinal` | `study_session_id`、`knowledge_structure_revision`、`target_concept_id`、`target_claim_id`、`state`、`attempts`、`failure_reason`、`prepared_document`、`assessment_revision` | 2／2／5 |
| [`assessments`](0001_school.sql#L485) | `assessment_revision` | `study_session_id`、`knowledge_structure_revision`、`question_id`、`semantic_identity`、`learning_angle`、`target_concept_id`、`target_claim_id`、`public_document`、`private_answer_document`、`generation_provenance`、`mastery_qualified`、`request_idempotency_key_sha256`、`request_fingerprint`、`created_at` | 4／1／7 |
| [`answer_events`](0001_school.sql#L408) | `answer_event_id` | `study_session_id`、`material_id`、`knowledge_structure_revision`、`assessment_revision`、`question_id`、`semantic_identity`、`target_concept_id`、`target_claim_id`、`selected_option_id`、`is_correct`、`mastery_qualified`、`event_number`、`idempotency_key_sha256`、`request_fingerprint`、`created_at` | 3／2／4 |
| [`assessment_presence`](0001_school.sql#L1265) | `learner_id`、`material_id`、`browser_id` | `set_id`、`expires_at` | 0／1／0 |
| [`learning_goals`](0001_school.sql#L1142) | `material_id` | `learner_id`、`target_date`、`target_percent`、`baseline_at`、`baseline_revision`、`baseline_assessable_points`、`baseline_completed_points`、`baseline_unavailable_claim_ids`、`notice_revision`、`notice_points`、`daily_date`、`daily_unavailable_claim_ids`、`daily_completed_points`、`daily_quota_points`、`created_at` | 0／1／6 |
| [`goal_milestones`](0001_school.sql#L1221) | `material_id`、`kind`、`day` | `learner_id`、`target_date`、`created_at` | 0／1／3 |
| [`learner_exports`](0001_school.sql#L1237) | `learner_id`、`kind` | `first_exported_at` | 0／1／1 |
| [`learning_retained_days`](0001_school.sql#L1245) | `learner_id`、`source_kind`、`source_id`、`day` | `metrics` | 0／1／1 |
| [`learning_awards`](0001_school.sql#L1253) | `learner_id`、`badge_id` | `earned_on`、`seen` | 0／1／0 |
| [`learning_celebrations`](0001_school.sql#L1260) | `learner_id` | `seen_level` | 0／1／1 |

### 卡組與教材版本

| 資料表 | 主鍵 | 其餘欄位 | 唯一／外鍵／檢查 |
| --- | --- | --- | --- |
| [`card_sets`](0001_school.sql#L688) | `card_set_id` | `learner_id`、`material_id`、`knowledge_structure_revision`、`name`、`concept_ids`、`idempotency_key_sha256`、`request_fingerprint`、`created_at`、`deleted_at`、`version`、`status`、`generation`、`lease_token`、`lease_expires_at`、`card_count`、`page_counts` | 1／2／6 |
| [`card_review_events`](0001_school.sql#L965) | `review_event_id` | `learner_id`、`card_set_id`、`concept_id`、`rating`、`review_count`、`idempotency_key_sha256`、`request_fingerprint`、`created_at` | 1／1／5 |
| [`card_review_states`](0001_school.sql#L988) | `card_set_id`、`concept_id` | `review_count`、`last_rating`、`last_reviewed_at` | 0／1／3 |
| [`material_version_state`](0001_school.sql#L1285) | `learner_id`、`material_id` | `target_revision`、`prior_revision`、`previous`、`notice_dismissed`、`automatic_status`、`automatic_move_id`、`automatic_error` | 0／1／0 |
| [`material_version_moves`](0001_school.sql#L1044) | `move_id` | `learner_id`、`material_id`、`to_revision`、`idempotency_key_sha256`、`request_fingerprint`、`result`、`created_at` | 1／1／3 |
| [`card_set_moves`](0001_school.sql#L1062) | `target_card_set_id` | `source_card_set_id`、`move_id`、`learner_id`、`concept_map` | 0／3／2 |
| [`study_session_moves`](0001_school.sql#L1082) | `target_study_session_id` | `source_study_session_id`、`move_id`、`completed_concept_ids` | 0／3／1 |

### 主題與延伸研究

| 資料表 | 主鍵 | 其餘欄位 | 唯一／外鍵／檢查 |
| --- | --- | --- | --- |
| [`topic_scopes`](0001_school.sql#L640) | `topic_id` | `learner_id`、`request`、`proposal`、`generation_provider`、`version`、`status`、`research_id`、`approved_sha256`、`approved_at`、`approval_key_sha256`、`idempotency_key_sha256`、`lease_token`、`lease_expires_at`、`error_code`、`created_at`、`material_id`、`base_revision`、`learning_goal` | 2／3／2 |
| [`material_research`](0001_school.sql#L602) | `research_id` | `learner_id`、`material_id`、`base_revision`、`query`、`mode`、`status`、`candidates`、`selection`、`search_query`、`cursor`、`error_code`、`run_id`、`lease_token`、`lease_expires_at`、`idempotency_key_sha256`、`created_at`、`staged_content`、`staged_metadata`、`topic_id`、`deleted_at`、`search_state` | 1／3／3 |
| [`material_research_documents`](0001_school.sql#L630) | `research_id`、`sha256` | `size_bytes`、`content` | 0／1／3 |

### Podcast 與語音

| 資料表 | 主鍵 | 其餘欄位 | 唯一／外鍵／檢查 |
| --- | --- | --- | --- |
| [`podcasts`](0001_school.sql#L766) | `podcast_id` | `learner_id`、`material_id`、`knowledge_structure_revision`、`name`、`concept_ids`、`episodes`、`status`、`error_code`、`version`、`lease_token`、`lease_expires_at`、`idempotency_key_sha256`、`request_fingerprint`、`created_at`、`video_enabled` | 1／2／3 |
| [`podcast_scenes`](0001_school.sql#L720) | `scene_id` | `podcast_id`、`episode_index`、`input_sha256`、`status`、`alignment`、`checks`、`manifest`、`error_code`、`version`、`lease_token`、`lease_expires_at`、`created_at`、`started_at`、`finished_at` | 1／1／2 |
| [`podcast_videos`](0001_school.sql#L740) | `video_id` | `podcast_id`、`episode_index`、`source_sha256`、`status`、`artifact_id`、`manifest`、`error_code`、`version`、`lease_token`、`lease_expires_at`、`created_at`、`started_at`、`finished_at` | 1／2／4 |
| [`podcast_episode_progress`](0001_school.sql#L1006) | `podcast_id`、`episode_index` | `learner_id`、`position_seconds`、`completed_at`、`updated_at` | 0／1／2 |
| [`podcast_listening_days`](0001_school.sql#L1022) | `podcast_id`、`episode_index`、`listened_on` | `learner_id`、`listened_seconds`、`updated_at` | 0／1／2 |
| [`voice_conversations`](0001_school.sql#L788) | `conversation_id` | `learner_id`、`material_id`、`knowledge_structure_revision`、`title`、`created_at`、`deleted_at`、`idempotency_key_sha256`、`memory` | 1／2／0 |
| [`voice_turns`](0001_school.sql#L800) | `turn_id` | `conversation_id`、`request_key`、`fingerprint`、`question`、`answer`、`status`、`recording`、`audio`、`error_code`、`lease_token`、`lease_expires_at`、`created_at`、`context`、`mode`、`transcription`、`stage`、`timings` | 1／1／2 |
| [`voice_sentences`](0001_school.sql#L1274) | `turn_id`、`index` | `text`、`status`、`audio`、`duration_seconds`、`queued_at` | 0／1／0 |

### 筆記

| 資料表 | 主鍵 | 其餘欄位 | 唯一／外鍵／檢查 |
| --- | --- | --- | --- |
| [`material_notes`](0001_school.sql#L1164) | `learner_id`、`material_id`、`structure_revision`、`kind` | `status`、`generation`、`paragraphs`、`runtime_lock`、`calls`、`attempts`、`error_code`、`section_plan`、`section_results`、`progress_stage`、`lease_token`、`lease_expires_at`、`created_at`、`updated_at`、`generation_diagnostics`、`started_at`、`published_metadata` | 0／1／7 |
| [`note_annotations`](0001_school.sql#L1195) | `annotation_id` | `learner_id`、`material_id`、`kind`、`structure_revision`、`anchor`、`paragraph_snapshot`、`body`、`created_at`、`updated_at`、`block_path`、`start_offset`、`end_offset`、`quote`、`generation` | 0／1／3 |
| [`note_highlights`](0001_school.sql#L1300) | `highlight_id` | `learner_id`、`material_id`、`kind`、`structure_revision`、`generation`、`paragraph_id`、`block_path`、`start_offset`、`end_offset`、`quote`、`style`、`paragraph_snapshot`、`created_at` | 0／1／6 |

## 保留的資料規則

- 52 個主鍵和 42 個唯一約束各自建立索引。70 個外鍵中，`material_head_fk` 和 `materials_source_artifact_fk` 延到交易提交時檢查，讓教材與知識結構、原檔能在同一筆交易中互相引用。
- 157 個檢查約束涵蓋欄位格式、狀態與跨欄位條件。檔案的 `artifact_role_media` 限定 Podcast 音訊為 `audio/flac`，教材原檔仍可為 `audio/wav`。影片移除後保留內容清單，只有就緒的影片可連到檔案。
- 兩個部分唯一索引分別限制同一學習階段的每個概念只能有一個進行中題組，以及同一教材只能記一次目標達成。

### 觸發器與額外索引

下表列出 7 個觸發器與 29 個明訂索引，包含上述兩個部分唯一索引。點選名稱可查看觸發條件、索引欄位與篩選條件。

| 資料表 | 觸發器 | 索引 |
| --- | --- | --- |
| `assessment_set_items` | [`assessment_set_item_immutable`](0001_school.sql#L594) | — |
| `assessment_sets` | [`assessment_set_origin_immutable`](0001_school.sql#L596)、[`assessment_set_scope_immutable`](0001_school.sql#L598) | [`assessment_remediation_origin`](0001_school.sql#L590)、[`one_active_assessment_set_per_concept`](0001_school.sql#L592) |
| `card_review_events` | — | [`card_review_events_learner_time`](0001_school.sql#L986) |
| `card_set_moves` | — | [`card_set_moves_source`](0001_school.sql#L1079)、[`card_set_moves_learner`](0001_school.sql#L1080) |
| `card_sets` | — | [`card_sets_pending_generation`](0001_school.sql#L859)、[`card_sets_revision`](0001_school.sql#L861) |
| `goal_milestones` | — | [`goal_milestones_achieved_once`](0001_school.sql#L1233)、[`goal_milestones_owner`](0001_school.sql#L1234) |
| `knowledge_chapters` | — | [`knowledge_chapters_queue`](0001_school.sql#L1138) |
| `learning_goals` | — | [`learning_goals_owner`](0001_school.sql#L1161) |
| `material_notes` | — | [`material_notes_queue`](0001_school.sql#L1192) |
| `material_passages` | — | [`material_passages_concepts`](0001_school.sql#L955)、[`material_passages_evidence`](0001_school.sql#L957)、[`material_passages_terms`](0001_school.sql#L959) |
| `material_processing_runs` | — | [`material_runs_pending`](0001_school.sql#L343) |
| `material_research` | — | [`material_research_work`](0001_school.sql#L682) |
| `material_source_set_items` | [`source_set_item_immutable`](0001_school.sql#L353) | — |
| `material_source_sets` | [`source_set_immutable`](0001_school.sql#L351) | — |
| `material_sources` | [`source_identity_immutable`](0001_school.sql#L349) | — |
| `note_annotations` | — | [`note_annotations_material`](0001_school.sql#L1217) |
| `note_highlights` | — | [`note_highlights_material`](0001_school.sql#L1318) |
| `podcast_episode_progress` | — | [`podcast_episode_progress_learner`](0001_school.sql#L1020) |
| `podcast_listening_days` | — | [`podcast_listening_days_learner`](0001_school.sql#L1036) |
| `podcast_videos` | — | [`podcast_videos_work`](0001_school.sql#L863) |
| `podcasts` | — | [`podcasts_revision`](0001_school.sql#L865)、[`podcasts_work`](0001_school.sql#L867) |
| `source_normalizations` | [`normalization_ready_immutable`](0001_school.sql#L347) | [`normalization_pending`](0001_school.sql#L345) |
| `study_session_moves` | — | [`study_session_moves_source`](0001_school.sql#L1097) |
| `topic_scopes` | — | [`topic_scopes_material`](0001_school.sql#L684) |
| `voice_conversations` | — | [`voice_conversations_revision`](0001_school.sql#L869) |
| `voice_turns` | — | [`voice_turns_work`](0001_school.sql#L871) |

## 新增 migration

1. 使用 `NNNN_名稱.sql` 命名檔案。編號接續上一號，不可跳號。
2. 第一行用 `-- ` 開頭，以繁體中文寫一句用途說明。
3. 已套用的檔案不可修改。需要調整時，新增下一號 migration。
