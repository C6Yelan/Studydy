-- 移除學習、Podcast、教材檢索與卡片複習不再讀取的欄位。
ALTER TABLE public.study_sessions DROP COLUMN last_applied_progress_sha256;

ALTER TABLE public.podcasts
    DROP CONSTRAINT podcasts_mode_check,
    DROP COLUMN mode;

ALTER TABLE public.material_passages
    DROP COLUMN source_id,
    DROP COLUMN page,
    DROP COLUMN section_id;
ALTER TABLE public.material_retrieval_indexes DROP COLUMN created_at;

DROP INDEX public.card_review_states_learner;
ALTER TABLE public.card_review_states DROP COLUMN learner_id;
ALTER TABLE public.study_session_moves DROP COLUMN learner_id;
