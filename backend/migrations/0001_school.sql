-- 建立學校交件版的資料表、約束、觸發器與索引。

CREATE TABLE public.schema_baseline (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    baseline_id text NOT NULL,
    prefix_sha256 character(64) NOT NULL CHECK (prefix_sha256 ~ '^[0-9a-f]{64}$'),
    method text NOT NULL CHECK (method IN ('fresh', 'adopted')),
    recorded_at timestamptz NOT NULL,
    legacy_ledger jsonb,
    verification jsonb NOT NULL
);

CREATE TABLE public.artifacts (
    artifact_id uuid NOT NULL,
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    kind text NOT NULL,
    media_type text NOT NULL,
    sha256 bytea NOT NULL,
    size_bytes bigint NOT NULL,
    created_at timestamp with time zone NOT NULL,
    CONSTRAINT artifact_role_media CHECK (
        ((kind = 'podcast_video') AND (media_type = 'video/mp4'))
        OR ((kind = 'podcast_audio') AND (media_type = 'audio/flac'))
        OR ((kind = 'normalized_pdf') AND (media_type = 'application/pdf'))
        OR ((kind = 'source_mapping') AND (media_type = 'application/json'))
        OR ((kind = 'original') AND (media_type = ANY (ARRAY[
            'application/pdf',
            'application/msword',
            'application/vnd.ms-powerpoint',
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            'application/vnd.openxmlformats-officedocument.presentationml.presentation',
            'text/plain',
            'text/markdown',
            'application/zip',
            'audio/mpeg',
            'audio/mp4',
            'audio/wav',
            'application/vnd.studydy.youtube+json'
        ])))
    ),
    CONSTRAINT artifacts_sha256_check CHECK ((octet_length(sha256) = 32)),
    CONSTRAINT artifacts_size_bytes_check CHECK (
        (size_bytes >= 1)
        AND (
            (size_bytes <= 104857600)
            OR (
                (kind = 'original')
                AND (media_type = ANY (ARRAY['audio/mpeg', 'audio/mp4', 'audio/wav']))
                AND (size_bytes <= 314572800)
            )
        )
    )
);

CREATE TABLE public.learner_sessions (
    session_id uuid NOT NULL,
    learner_id uuid NOT NULL,
    token_sha256 bytea NOT NULL,
    created_at timestamp with time zone NOT NULL,
    idle_expires_at timestamp with time zone NOT NULL,
    absolute_expires_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone,
    updated_at timestamp with time zone NOT NULL,
    device_label text,
    last_used_at timestamp with time zone,
    CONSTRAINT learner_sessions_device_label_check CHECK (
        device_label IS NULL OR char_length(device_label) BETWEEN 1 AND 64
    ),
    CONSTRAINT learner_sessions_check CHECK (((created_at <= idle_expires_at) AND (idle_expires_at <= absolute_expires_at))),
    CONSTRAINT learner_sessions_token_sha256_check CHECK ((octet_length(token_sha256) = 32))
);

CREATE TABLE public.learners (
    learner_id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    email text,
    password_hash text,
    display_name text,
    CONSTRAINT learners_display_name_check CHECK (
        display_name IS NULL OR (
            char_length(display_name) BETWEEN 1 AND 20
            AND display_name = btrim(display_name)
            AND display_name !~ '[[:cntrl:]]'
        )
    ),
    CONSTRAINT learners_credentials_pair CHECK ((((email IS NULL) AND (password_hash IS NULL)) OR ((email IS NOT NULL) AND (password_hash IS NOT NULL) AND ((char_length(email) >= 3) AND (char_length(email) <= 254)) AND (email = lower(email)))))
);

CREATE TABLE public.materials (
    material_id uuid NOT NULL,
    learner_id uuid NOT NULL,
    source_artifact_id uuid,
    upload_idempotency_key_sha256 bytea NOT NULL,
    upload_request_fingerprint bytea NOT NULL,
    created_at timestamp with time zone NOT NULL,
    display_name text NOT NULL,
    discard_requested_at timestamp with time zone,
    head_revision text,
    pending_goal jsonb,
    CONSTRAINT materials_display_name_length
        CHECK (char_length(display_name) BETWEEN 1 AND 40),
    CONSTRAINT materials_upload_idempotency_key_sha256_check CHECK ((octet_length(upload_idempotency_key_sha256) = 32)),
    CONSTRAINT materials_upload_request_fingerprint_check CHECK ((octet_length(upload_request_fingerprint) = 32))
);

CREATE TABLE public.schema_migrations (
    version integer NOT NULL,
    sql_sha256 character(64) NOT NULL,
    applied_at timestamp with time zone NOT NULL,
    CONSTRAINT schema_migrations_sql_sha256_check CHECK ((sql_sha256 ~ '^[0-9a-f]{64}$'::text))
);

ALTER TABLE ONLY public.artifacts
    ADD CONSTRAINT artifacts_learner_id_material_id_artifact_id_key UNIQUE (learner_id, material_id, artifact_id);

ALTER TABLE ONLY public.artifacts
    ADD CONSTRAINT artifacts_pkey PRIMARY KEY (artifact_id);

ALTER TABLE ONLY public.learner_sessions
    ADD CONSTRAINT learner_sessions_pkey PRIMARY KEY (session_id);

ALTER TABLE ONLY public.learner_sessions
    ADD CONSTRAINT learner_sessions_token_sha256_key UNIQUE (token_sha256);

ALTER TABLE ONLY public.learners
    ADD CONSTRAINT learners_email_key UNIQUE (email);

ALTER TABLE ONLY public.learners
    ADD CONSTRAINT learners_pkey PRIMARY KEY (learner_id);

ALTER TABLE ONLY public.materials
    ADD CONSTRAINT materials_learner_id_material_id_key UNIQUE (learner_id, material_id);

ALTER TABLE ONLY public.materials
    ADD CONSTRAINT materials_learner_id_upload_idempotency_key_sha256_key UNIQUE (learner_id, upload_idempotency_key_sha256);

ALTER TABLE ONLY public.materials
    ADD CONSTRAINT materials_pkey PRIMARY KEY (material_id);

ALTER TABLE ONLY public.materials
    ADD CONSTRAINT materials_source_artifact_id_key UNIQUE (source_artifact_id);

ALTER TABLE ONLY public.schema_migrations
    ADD CONSTRAINT schema_migrations_pkey PRIMARY KEY (version);

-- 來源、固定輸入與分析結果；來源不可變保護維持原契約。

CREATE FUNCTION public.protect_source_identity() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF (to_jsonb(NEW) - 'removed_at') IS DISTINCT FROM (to_jsonb(OLD) - 'removed_at') THEN
        RAISE EXCEPTION 'IMMUTABLE_SOURCE_BINDING';
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION public.protect_source_snapshot() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    RAISE EXCEPTION 'IMMUTABLE_SOURCE_BINDING';
END $$;


SET default_tablespace = '';

SET default_table_access_method = heap;

CREATE TABLE public.knowledge_structures (
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    structure_revision text NOT NULL,
    run_id uuid NOT NULL,
    document jsonb NOT NULL,
    created_at timestamp with time zone NOT NULL,
    CONSTRAINT knowledge_structure_storage_encoding CHECK (((NOT (document ? '_studydy_json_storage'::text)) OR ((document ->> '_studydy_json_storage'::text) = 'nul-object/v1'::text))),
    CONSTRAINT knowledge_structure_version CHECK ((((document ->> 'schema'::text) = 'knowledge-structure/v1'::text) IS TRUE)),
    CONSTRAINT knowledge_structures_check CHECK (((document ->> 'revision'::text) = structure_revision)),
    CONSTRAINT knowledge_structures_structure_revision_check CHECK ((structure_revision ~ '^knowledge-structure:sha256:[0-9a-f]{64}$'::text))
);

COMMENT ON COLUMN public.knowledge_structures.document IS 'Canonical knowledge document; optional lossless NUL storage encoding decoded by EvidenceJSONB';

CREATE TABLE public.material_processing_runs (
    run_id uuid NOT NULL,
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    source_artifact_id uuid NOT NULL,
    idempotency_key_sha256 bytea NOT NULL,
    request_fingerprint bytea NOT NULL,
    runtime_binding jsonb NOT NULL,
    status text NOT NULL,
    progress_stage text NOT NULL,
    completed_pages integer DEFAULT 0 NOT NULL,
    total_pages integer,
    error_code text,
    output_binding jsonb,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    completed_at timestamp with time zone,
    cancel_requested_at timestamp with time zone,
    input_source_set_id uuid NOT NULL,
    bundle_manifest jsonb NOT NULL,
    bundle_manifest_sha256 character(64) NOT NULL,
    base_revision text,
    worker_token uuid,
    lease_expires_at timestamp with time zone,
    runtime_lock_document jsonb NOT NULL,
    completed_units integer,
    total_units integer,
    auto_retry_count integer NOT NULL DEFAULT 0 CHECK (auto_retry_count BETWEEN 0 AND 1),
    auto_retry_reason text,
    display_summary jsonb,
    CONSTRAINT material_processing_runs_base_revision_check CHECK (((base_revision IS NULL) OR (base_revision ~ '^knowledge-structure:sha256:[0-9a-f]{64}$'::text))),
    CONSTRAINT material_processing_runs_bundle_manifest_sha256_check CHECK ((bundle_manifest_sha256 ~ '^[0-9a-f]{64}$'::text)),
    CONSTRAINT material_processing_runs_check CHECK ((((status = 'pending'::text) AND (output_binding IS NULL) AND (error_code IS NULL) AND (completed_at IS NULL) AND (cancel_requested_at IS NULL) AND (progress_stage = 'queued'::text)) OR ((status = 'running'::text) AND (output_binding IS NULL) AND (error_code IS NULL) AND (completed_at IS NULL) AND (progress_stage <> 'completed'::text)) OR ((status = ANY (ARRAY['succeeded'::text, 'partial'::text])) AND (output_binding IS NOT NULL) AND (error_code IS NULL) AND (completed_at IS NOT NULL) AND (cancel_requested_at IS NULL) AND (progress_stage = 'completed'::text)) OR ((status = 'failed'::text) AND (output_binding IS NULL) AND (error_code IS NOT NULL) AND (completed_at IS NOT NULL) AND (cancel_requested_at IS NULL) AND (progress_stage <> 'completed'::text)) OR ((status = 'cancelled'::text) AND (output_binding IS NULL) AND (error_code IS NULL) AND (completed_at IS NOT NULL) AND (cancel_requested_at IS NOT NULL) AND (progress_stage <> 'completed'::text)))),
    CONSTRAINT material_processing_runs_completed_pages_check CHECK ((completed_pages >= 0)),
    CONSTRAINT material_processing_runs_error_code_check CHECK ((error_code ~ '^[A-Z][A-Z0-9_]{0,99}$'::text)),
    CONSTRAINT material_processing_runs_idempotency_key_sha256_check CHECK ((octet_length(idempotency_key_sha256) = 32)),
    CONSTRAINT material_processing_runs_progress_stage_check CHECK ((progress_stage = ANY (ARRAY['queued'::text, 'evidence'::text, 'semantics'::text, 'review'::text, 'indexing'::text, 'publishing'::text, 'completed'::text]))),
    CONSTRAINT material_processing_runs_request_fingerprint_check CHECK ((octet_length(request_fingerprint) = 32)),
    CONSTRAINT material_processing_runs_runtime_lock_document_check CHECK ((jsonb_typeof(runtime_lock_document) = 'object'::text)),
    CONSTRAINT material_processing_runs_status_check CHECK ((status = ANY (ARRAY['pending'::text, 'running'::text, 'succeeded'::text, 'partial'::text, 'failed'::text, 'cancelled'::text]))),
    CONSTRAINT material_processing_runs_total_pages_check CHECK ((total_pages >= 1)),
    CONSTRAINT material_stage_units CHECK ((((completed_units IS NULL) AND (total_units IS NULL)) OR ((completed_units IS NOT NULL) AND (total_units IS NOT NULL) AND (completed_units >= 0) AND (total_units >= completed_units)))),
    CONSTRAINT run_worker_lease CHECK (((worker_token IS NULL) = (lease_expires_at IS NULL)))
);

CREATE TABLE public.material_source_set_items (
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    source_set_id uuid NOT NULL,
    ordinal integer NOT NULL,
    source_id uuid NOT NULL,
    normalization_id uuid NOT NULL,
    CONSTRAINT material_source_set_items_ordinal_check CHECK ((ordinal >= 1))
);

CREATE TABLE public.material_source_sets (
    source_set_id uuid NOT NULL,
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    manifest jsonb NOT NULL,
    digest character(64) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    CONSTRAINT material_source_sets_digest_check CHECK ((digest ~ '^[0-9a-f]{64}$'::text))
);

CREATE TABLE public.material_sources (
    source_id uuid NOT NULL,
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    original_artifact_id uuid NOT NULL,
    original_name text NOT NULL,
    media_type text NOT NULL,
    idempotency_key_sha256 bytea NOT NULL,
    request_fingerprint bytea NOT NULL,
    created_at timestamp with time zone NOT NULL,
    removed_at timestamp with time zone,
    analysis_scope jsonb,
    CONSTRAINT material_sources_idempotency_key_sha256_check CHECK ((octet_length(idempotency_key_sha256) = 32)),
    CONSTRAINT material_sources_request_fingerprint_check CHECK ((octet_length(request_fingerprint) = 32))
);

CREATE TABLE public.source_normalizations (
    normalization_id uuid NOT NULL,
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    source_id uuid NOT NULL,
    policy jsonb NOT NULL,
    status text NOT NULL,
    attempt integer DEFAULT 0 NOT NULL,
    lease_token uuid,
    lease_expires_at timestamp with time zone,
    normalized_artifact_id uuid,
    mapping_artifact_id uuid,
    page_count integer,
    error_code text,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    analysis_scope jsonb,
    CONSTRAINT source_normalizations_attempt_check CHECK ((attempt >= 0)),
    CONSTRAINT source_normalizations_check CHECK (((status = 'running'::text) = ((lease_token IS NOT NULL) AND (lease_expires_at IS NOT NULL)))),
    CONSTRAINT source_normalizations_check1 CHECK (((status = 'failed'::text) = (error_code IS NOT NULL))),
    CONSTRAINT source_normalizations_page_count_check CHECK ((page_count > 0)),
    CONSTRAINT source_normalizations_ready_payload CHECK ((((status = 'ready'::text) AND (normalized_artifact_id IS NOT NULL) AND (mapping_artifact_id IS NOT NULL) AND (page_count IS NOT NULL)) OR ((status <> 'ready'::text) AND (normalized_artifact_id IS NULL) AND (mapping_artifact_id IS NULL) AND (page_count IS NULL)))),
    CONSTRAINT source_normalizations_status_check CHECK ((status = ANY (ARRAY['pending'::text, 'running'::text, 'ready'::text, 'failed'::text])))
);

ALTER TABLE ONLY public.knowledge_structures
    ADD CONSTRAINT knowledge_structures_learner_id_material_id_run_id_key UNIQUE (learner_id, material_id, run_id);

ALTER TABLE ONLY public.knowledge_structures
    ADD CONSTRAINT knowledge_structures_pkey PRIMARY KEY (learner_id, material_id, structure_revision);

ALTER TABLE ONLY public.material_processing_runs
    ADD CONSTRAINT material_processing_runs_learner_id_idempotency_key_sha256_key UNIQUE (learner_id, idempotency_key_sha256);

ALTER TABLE ONLY public.material_processing_runs
    ADD CONSTRAINT material_processing_runs_learner_id_material_id_run_id_key UNIQUE (learner_id, material_id, run_id);

ALTER TABLE ONLY public.material_processing_runs
    ADD CONSTRAINT material_processing_runs_pkey PRIMARY KEY (run_id);

ALTER TABLE ONLY public.material_source_set_items
    ADD CONSTRAINT material_source_set_items_pkey PRIMARY KEY (source_set_id, ordinal);

ALTER TABLE ONLY public.material_source_set_items
    ADD CONSTRAINT material_source_set_items_source_set_id_normalization_id_key UNIQUE (source_set_id, normalization_id);

ALTER TABLE ONLY public.material_source_set_items
    ADD CONSTRAINT material_source_set_items_source_set_id_source_id_key UNIQUE (source_set_id, source_id);

ALTER TABLE ONLY public.material_source_sets
    ADD CONSTRAINT material_source_sets_learner_id_material_id_digest_key UNIQUE (learner_id, material_id, digest);

ALTER TABLE ONLY public.material_source_sets
    ADD CONSTRAINT material_source_sets_learner_id_material_id_source_set_id_key UNIQUE (learner_id, material_id, source_set_id);

ALTER TABLE ONLY public.material_source_sets
    ADD CONSTRAINT material_source_sets_pkey PRIMARY KEY (source_set_id);

ALTER TABLE ONLY public.material_sources
    ADD CONSTRAINT material_sources_learner_id_material_id_idempotency_key_sha_key UNIQUE (learner_id, material_id, idempotency_key_sha256);

ALTER TABLE ONLY public.material_sources
    ADD CONSTRAINT material_sources_learner_id_material_id_source_id_key UNIQUE (learner_id, material_id, source_id);

ALTER TABLE ONLY public.material_sources
    ADD CONSTRAINT material_sources_pkey PRIMARY KEY (source_id);

ALTER TABLE ONLY public.source_normalizations
    ADD CONSTRAINT source_normalizations_learner_id_material_id_source_id_norm_key UNIQUE (learner_id, material_id, source_id, normalization_id);

ALTER TABLE ONLY public.source_normalizations
    ADD CONSTRAINT source_normalizations_pkey PRIMARY KEY (normalization_id);

ALTER TABLE ONLY public.source_normalizations
    ADD CONSTRAINT source_normalizations_source_id_key UNIQUE (source_id);

CREATE INDEX material_runs_pending ON public.material_processing_runs USING btree (created_at, run_id) WHERE (status = 'pending'::text);

CREATE INDEX normalization_pending ON public.source_normalizations USING btree (created_at) WHERE (status = ANY (ARRAY['pending'::text, 'running'::text]));

CREATE TRIGGER normalization_ready_immutable BEFORE UPDATE ON public.source_normalizations FOR EACH ROW WHEN ((old.status = 'ready'::text)) EXECUTE FUNCTION public.protect_source_snapshot();

CREATE TRIGGER source_identity_immutable BEFORE UPDATE ON public.material_sources FOR EACH ROW EXECUTE FUNCTION public.protect_source_identity();

CREATE TRIGGER source_set_immutable BEFORE UPDATE ON public.material_source_sets FOR EACH ROW EXECUTE FUNCTION public.protect_source_snapshot();

CREATE TRIGGER source_set_item_immutable BEFORE UPDATE ON public.material_source_set_items FOR EACH ROW EXECUTE FUNCTION public.protect_source_snapshot();

-- 學習工作階段、題組、作答事件與原子發布保護。

CREATE FUNCTION public.protect_assessment_set_origin() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND ROW(NEW.kind, NEW.diagnostic_set_id)
        IS DISTINCT FROM ROW(OLD.kind, OLD.diagnostic_set_id) THEN
        RAISE EXCEPTION 'assessment set origin is immutable';
    END IF;
    IF NEW.diagnostic_set_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM assessment_sets
        WHERE set_id = NEW.diagnostic_set_id AND kind = 'diagnostic'
    ) THEN
        RAISE EXCEPTION 'remediation requires a diagnostic origin';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION public.protect_published_set_item() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF OLD.assessment_revision IS NOT NULL AND NEW IS DISTINCT FROM OLD THEN
        RAISE EXCEPTION 'published assessment set item is immutable';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION public.protect_sealed_assessment_set() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF OLD.sealed_at IS NOT NULL AND
        ROW(
            NEW.learner_id, NEW.material_id, NEW.study_session_id,
            NEW.knowledge_structure_revision, NEW.target_concept_id,
            NEW.target_plan, NEW.requested_count, NEW.runtime_lock_document,
            NEW.sealed_at
        ) IS DISTINCT FROM ROW(
            OLD.learner_id, OLD.material_id, OLD.study_session_id,
            OLD.knowledge_structure_revision, OLD.target_concept_id,
            OLD.target_plan, OLD.requested_count, OLD.runtime_lock_document,
            OLD.sealed_at
        ) THEN
        RAISE EXCEPTION 'sealed assessment set scope is immutable';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TABLE public.answer_events (
    answer_event_id uuid NOT NULL,
    study_session_id uuid NOT NULL,
    material_id uuid NOT NULL,
    knowledge_structure_revision text NOT NULL,
    assessment_revision text NOT NULL,
    question_id text NOT NULL,
    semantic_identity text NOT NULL,
    target_concept_id text NOT NULL,
    target_claim_id text NOT NULL,
    selected_option_id text NOT NULL,
    is_correct boolean NOT NULL,
    mastery_qualified boolean NOT NULL,
    event_number bigint NOT NULL,
    idempotency_key_sha256 bytea NOT NULL,
    request_fingerprint bytea NOT NULL,
    created_at timestamp with time zone NOT NULL,
    CONSTRAINT answer_events_event_number_check CHECK ((event_number >= 1)),
    CONSTRAINT answer_events_idempotency_key_sha256_check CHECK ((octet_length(idempotency_key_sha256) = 32)),
    CONSTRAINT answer_events_request_fingerprint_check CHECK ((octet_length(request_fingerprint) = 32)),
    CONSTRAINT answer_events_selected_option_id_check CHECK ((selected_option_id ~ '^option:sha256:[0-9a-f]{64}$'::text))
);

CREATE TABLE public.assessment_set_items (
    set_id uuid NOT NULL,
    ordinal integer NOT NULL,
    study_session_id uuid NOT NULL,
    knowledge_structure_revision text NOT NULL,
    target_concept_id text NOT NULL,
    target_claim_id text NOT NULL,
    state text NOT NULL,
    attempts integer DEFAULT 0 NOT NULL,
    failure_reason text,
    prepared_document jsonb,
    assessment_revision text,
    CONSTRAINT assessment_set_items_attempts_check CHECK (((attempts >= 0) AND (attempts <= 2))),
    CONSTRAINT assessment_set_items_check CHECK (((state = 'published'::text) = (assessment_revision IS NOT NULL))),
    CONSTRAINT assessment_set_items_check1 CHECK (((state = 'verified'::text) = (prepared_document IS NOT NULL))),
    CONSTRAINT assessment_set_items_ordinal_check CHECK ((ordinal > 0)),
    CONSTRAINT assessment_set_items_state_check CHECK ((state = ANY (ARRAY['pending'::text, 'generating'::text, 'verified'::text, 'published'::text, 'failed'::text, 'omitted'::text])))
);

CREATE TABLE public.assessment_sets (
    set_id uuid NOT NULL,
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    study_session_id uuid NOT NULL,
    knowledge_structure_revision text NOT NULL,
    target_concept_id text NOT NULL,
    kind text NOT NULL,
    target_plan jsonb NOT NULL,
    requested_count integer NOT NULL,
    runtime_lock_document jsonb NOT NULL,
    status text NOT NULL,
    set_version bigint DEFAULT 1 NOT NULL,
    idempotency_key_sha256 bytea NOT NULL,
    request_fingerprint bytea NOT NULL,
    action_receipts jsonb DEFAULT '{}'::jsonb NOT NULL,
    lease_token uuid,
    lease_expires_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    sealed_at timestamp with time zone,
    completed_at timestamp with time zone,
    diagnostic_set_id uuid,
    CONSTRAINT assessment_sets_check CHECK (((lease_token IS NULL) = (lease_expires_at IS NULL))),
    CONSTRAINT assessment_sets_check1 CHECK (((status <> ALL (ARRAY['ready'::text, 'in_progress'::text, 'completed'::text])) OR (sealed_at IS NOT NULL))),
    CONSTRAINT assessment_sets_check2 CHECK (((status <> ALL (ARRAY['preparing'::text, 'partial_ready'::text, 'failed'::text])) OR (sealed_at IS NULL))),
    CONSTRAINT assessment_sets_idempotency_key_sha256_check CHECK ((octet_length(idempotency_key_sha256) = 32)),
    CONSTRAINT assessment_sets_kind_check CHECK ((kind = ANY (ARRAY['diagnostic'::text, 'remediation'::text]))),
    CONSTRAINT assessment_sets_request_fingerprint_check CHECK ((octet_length(request_fingerprint) = 32)),
    CONSTRAINT assessment_sets_requested_count_check CHECK ((requested_count >= 0)),
    CONSTRAINT assessment_sets_set_version_check CHECK ((set_version > 0)),
    CONSTRAINT assessment_sets_status_check CHECK ((status = ANY (ARRAY['preparing'::text, 'partial_ready'::text, 'failed'::text, 'ready'::text, 'in_progress'::text, 'completed'::text, 'cancelled'::text]))),
    CONSTRAINT remediation_origin_required CHECK ((((kind = 'remediation'::text) = (diagnostic_set_id IS NOT NULL)) AND (diagnostic_set_id IS DISTINCT FROM set_id)))
);

CREATE TABLE public.assessments (
    assessment_revision text NOT NULL,
    study_session_id uuid NOT NULL,
    knowledge_structure_revision text NOT NULL,
    question_id text NOT NULL,
    semantic_identity text NOT NULL,
    learning_angle text NOT NULL,
    target_concept_id text NOT NULL,
    target_claim_id text NOT NULL,
    public_document jsonb NOT NULL,
    private_answer_document jsonb NOT NULL,
    generation_provenance jsonb NOT NULL,
    mastery_qualified boolean NOT NULL,
    request_idempotency_key_sha256 bytea NOT NULL,
    request_fingerprint bytea NOT NULL,
    created_at timestamp with time zone NOT NULL,
    CONSTRAINT assessments_assessment_revision_check CHECK ((assessment_revision ~ '^assessment:sha256:[0-9a-f]{64}$'::text)),
    CONSTRAINT assessments_question_id_check CHECK ((question_id ~ '^question:sha256:[0-9a-f]{64}$'::text)),
    CONSTRAINT assessments_request_fingerprint_check CHECK ((octet_length(request_fingerprint) = 32)),
    CONSTRAINT assessments_request_idempotency_key_sha256_check CHECK ((octet_length(request_idempotency_key_sha256) = 32)),
    CONSTRAINT assessments_semantic_identity_check CHECK ((semantic_identity ~ '^assessment-semantic:sha256:[0-9a-f]{64}$'::text)),
    CONSTRAINT assessments_target_claim_id_check CHECK ((target_claim_id ~ '^claim:sha256:[0-9a-f]{64}$'::text)),
    CONSTRAINT assessments_target_concept_id_check CHECK ((target_concept_id ~ '^concept:sha256:[0-9a-f]{64}$'::text))
);

CREATE TABLE public.study_sessions (
    study_session_id uuid NOT NULL,
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    knowledge_structure_revision text NOT NULL,
    current_concept_id text,
    deferred_concept_ids text[] DEFAULT ARRAY[]::text[] NOT NULL,
    last_applied_guidance_revision text,
    status text NOT NULL,
    idempotency_key_sha256 bytea NOT NULL,
    request_fingerprint bytea NOT NULL,
    started_at timestamp with time zone NOT NULL,
    completed_at timestamp with time zone,
    last_event_number bigint DEFAULT 0 NOT NULL,
    start_receipts jsonb NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT study_sessions_check CHECK (((status = 'completed'::text) = (completed_at IS NOT NULL))),
    CONSTRAINT study_sessions_current_concept_id_check CHECK ((current_concept_id ~ '^concept:sha256:[0-9a-f]{64}$'::text)),
    CONSTRAINT study_sessions_idempotency_key_sha256_check CHECK ((octet_length(idempotency_key_sha256) = 32)),
    CONSTRAINT study_sessions_last_event_number_check CHECK ((last_event_number >= 0)),
    CONSTRAINT study_sessions_request_fingerprint_check CHECK ((octet_length(request_fingerprint) = 32)),
    CONSTRAINT study_sessions_status_check CHECK ((status = ANY (ARRAY['active'::text, 'no_safe'::text, 'completed'::text])))
);

ALTER TABLE ONLY public.answer_events
    ADD CONSTRAINT answer_events_pkey PRIMARY KEY (answer_event_id);

ALTER TABLE ONLY public.answer_events
    ADD CONSTRAINT answer_events_study_session_id_assessment_revision_key UNIQUE (study_session_id, assessment_revision);

ALTER TABLE ONLY public.answer_events
    ADD CONSTRAINT answer_events_study_session_id_event_number_key UNIQUE (study_session_id, event_number);

ALTER TABLE ONLY public.answer_events
    ADD CONSTRAINT answer_events_study_session_id_idempotency_key_sha256_key UNIQUE (study_session_id, idempotency_key_sha256);

ALTER TABLE ONLY public.assessment_set_items
    ADD CONSTRAINT assessment_set_items_assessment_revision_key UNIQUE (assessment_revision);

ALTER TABLE ONLY public.assessment_set_items
    ADD CONSTRAINT assessment_set_items_pkey PRIMARY KEY (set_id, ordinal);

ALTER TABLE ONLY public.assessment_set_items
    ADD CONSTRAINT assessment_set_items_set_id_target_claim_id_key UNIQUE (set_id, target_claim_id);

ALTER TABLE ONLY public.assessment_sets
    ADD CONSTRAINT assessment_sets_pkey PRIMARY KEY (set_id);

ALTER TABLE ONLY public.assessment_sets
    ADD CONSTRAINT assessment_sets_set_id_study_session_id_knowledge_structure_key UNIQUE (set_id, study_session_id, knowledge_structure_revision, target_concept_id);

ALTER TABLE ONLY public.assessment_sets
    ADD CONSTRAINT assessment_sets_study_session_id_idempotency_key_sha256_key UNIQUE (study_session_id, idempotency_key_sha256);

ALTER TABLE ONLY public.assessments
    ADD CONSTRAINT assessment_target_scope UNIQUE (assessment_revision, study_session_id, knowledge_structure_revision, target_concept_id, target_claim_id);

ALTER TABLE ONLY public.assessments
    ADD CONSTRAINT assessments_pkey PRIMARY KEY (assessment_revision);

ALTER TABLE ONLY public.assessments
    ADD CONSTRAINT assessments_study_session_id_question_id_key UNIQUE (study_session_id, question_id);

ALTER TABLE ONLY public.assessments
    ADD CONSTRAINT assessments_study_session_id_request_idempotency_key_sha256_key UNIQUE (study_session_id, request_idempotency_key_sha256);

ALTER TABLE ONLY public.assessments
    ADD CONSTRAINT assessments_study_session_id_semantic_identity_key UNIQUE (study_session_id, semantic_identity);

ALTER TABLE ONLY public.study_sessions
    ADD CONSTRAINT study_session_owned_scope UNIQUE (learner_id, material_id, study_session_id, knowledge_structure_revision);

ALTER TABLE ONLY public.study_sessions
    ADD CONSTRAINT study_sessions_learner_id_idempotency_key_sha256_key UNIQUE (learner_id, idempotency_key_sha256);

ALTER TABLE ONLY public.study_sessions
    ADD CONSTRAINT study_sessions_pkey PRIMARY KEY (study_session_id);

ALTER TABLE ONLY public.study_sessions
    ADD CONSTRAINT study_sessions_study_session_id_knowledge_structure_revisio_key UNIQUE (study_session_id, knowledge_structure_revision);

CREATE INDEX assessment_remediation_origin ON public.assessment_sets USING btree (diagnostic_set_id) WHERE (diagnostic_set_id IS NOT NULL);

CREATE UNIQUE INDEX one_active_assessment_set_per_concept ON public.assessment_sets USING btree (study_session_id, target_concept_id) WHERE (status = ANY (ARRAY['preparing'::text, 'partial_ready'::text, 'ready'::text, 'in_progress'::text]));

CREATE TRIGGER assessment_set_item_immutable BEFORE UPDATE ON public.assessment_set_items FOR EACH ROW EXECUTE FUNCTION public.protect_published_set_item();

CREATE TRIGGER assessment_set_origin_immutable BEFORE INSERT OR UPDATE OF kind, diagnostic_set_id ON public.assessment_sets FOR EACH ROW EXECUTE FUNCTION public.protect_assessment_set_origin();

CREATE TRIGGER assessment_set_scope_immutable BEFORE UPDATE ON public.assessment_sets FOR EACH ROW EXECUTE FUNCTION public.protect_sealed_assessment_set();

-- 主題範圍、研究工作與已核對原檔。

CREATE TABLE public.material_research (
    research_id uuid NOT NULL,
    learner_id uuid NOT NULL,
    material_id uuid,
    base_revision text,
    query text NOT NULL,
    mode text NOT NULL,
    status text NOT NULL,
    candidates jsonb DEFAULT '[]'::jsonb NOT NULL,
    selection jsonb DEFAULT '[]'::jsonb NOT NULL,
    search_query text,
    cursor text,
    error_code text,
    run_id uuid,
    lease_token uuid,
    lease_expires_at timestamp with time zone,
    idempotency_key_sha256 bytea NOT NULL,
    created_at timestamp with time zone NOT NULL,
    staged_content bytea,
    staged_metadata jsonb,
    topic_id uuid,
    deleted_at timestamp with time zone,
    search_state jsonb DEFAULT '{}'::jsonb NOT NULL,
    CONSTRAINT material_research_mode_check CHECK ((mode = ANY (ARRAY['review'::text, 'self-study'::text]))),
    CONSTRAINT material_research_status_check CHECK ((status = ANY (ARRAY['searching'::text, 'selecting'::text, 'acquiring'::text, 'normalizing'::text, 'ready'::text, 'submitted'::text, 'failed'::text, 'cancelled'::text]))),
    CONSTRAINT research_startpoint CHECK (((material_id IS NOT NULL) OR (topic_id IS NOT NULL)))
);

CREATE TABLE public.material_research_documents (
    research_id uuid NOT NULL,
    sha256 bytea NOT NULL,
    size_bytes bigint NOT NULL,
    content bytea NOT NULL,
    CONSTRAINT material_research_documents_check CHECK ((octet_length(content) = size_bytes)),
    CONSTRAINT material_research_documents_sha256_check CHECK ((octet_length(sha256) = 32)),
    CONSTRAINT material_research_documents_size_bytes_check CHECK (((size_bytes > 0) AND (size_bytes <= 94371840)))
);

CREATE TABLE public.topic_scopes (
    topic_id uuid NOT NULL,
    learner_id uuid NOT NULL,
    request text NOT NULL,
    proposal jsonb,
    generation_provider text,
    version bigint DEFAULT 1 NOT NULL,
    status text NOT NULL,
    research_id uuid,
    approved_sha256 text,
    approved_at timestamp with time zone,
    approval_key_sha256 bytea,
    idempotency_key_sha256 bytea NOT NULL,
    lease_token uuid,
    lease_expires_at timestamp with time zone,
    error_code text,
    created_at timestamp with time zone NOT NULL,
    material_id uuid,
    base_revision text,
    learning_goal jsonb,
    CONSTRAINT topic_material_revision CHECK (((material_id IS NULL) = (base_revision IS NULL))),
    CONSTRAINT topic_scopes_status_check CHECK ((status = ANY (ARRAY['pending'::text, 'ready'::text, 'approved'::text, 'failed'::text, 'cancelled'::text])))
);

ALTER TABLE ONLY public.material_research_documents
    ADD CONSTRAINT material_research_documents_pkey PRIMARY KEY (research_id, sha256);

ALTER TABLE ONLY public.material_research
    ADD CONSTRAINT material_research_learner_id_material_id_idempotency_key_sh_key UNIQUE (learner_id, material_id, idempotency_key_sha256);

ALTER TABLE ONLY public.material_research
    ADD CONSTRAINT material_research_pkey PRIMARY KEY (research_id);

ALTER TABLE ONLY public.topic_scopes
    ADD CONSTRAINT topic_scopes_learner_id_idempotency_key_sha256_key UNIQUE (learner_id, idempotency_key_sha256);

ALTER TABLE ONLY public.topic_scopes
    ADD CONSTRAINT topic_scopes_pkey PRIMARY KEY (topic_id);

ALTER TABLE ONLY public.topic_scopes
    ADD CONSTRAINT topic_scopes_research_id_key UNIQUE (research_id);

CREATE INDEX material_research_work ON public.material_research USING btree (created_at) WHERE (status = ANY (ARRAY['searching'::text, 'acquiring'::text, 'normalizing'::text]));

CREATE INDEX topic_scopes_material ON public.topic_scopes USING btree (learner_id, material_id, created_at);

-- 固定教材版本的卡組、問答、Podcast、場景與影片。

CREATE TABLE public.card_sets (
    card_set_id uuid NOT NULL,
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    knowledge_structure_revision text,
    name text NOT NULL,
    concept_ids text[] NOT NULL,
    idempotency_key_sha256 bytea NOT NULL,
    request_fingerprint bytea NOT NULL,
    created_at timestamp with time zone NOT NULL,
    deleted_at timestamp with time zone,
    version bigint DEFAULT 1 NOT NULL,
    status text DEFAULT 'ready'::text NOT NULL,
    generation jsonb DEFAULT '{}'::jsonb NOT NULL,
    lease_token uuid,
    lease_expires_at timestamp with time zone,
    card_count integer,
    page_counts jsonb DEFAULT '{}'::jsonb NOT NULL,
    CONSTRAINT card_sets_card_count_check CHECK ((card_count > 0)),
    CONSTRAINT card_sets_check CHECK (
        (deleted_at IS NULL AND knowledge_structure_revision IS NOT NULL
            AND char_length(btrim(name)) BETWEEN 1 AND 40
            AND cardinality(concept_ids) > 0)
        OR (deleted_at IS NOT NULL AND knowledge_structure_revision IS NULL
            AND name = '' AND cardinality(concept_ids) = 0)
    ),
    CONSTRAINT card_sets_generation_status CHECK ((status = ANY (ARRAY['pending'::text, 'running'::text, 'ready'::text, 'failed'::text]))),
    CONSTRAINT card_sets_idempotency_key_sha256_check CHECK ((octet_length(idempotency_key_sha256) = 32)),
    CONSTRAINT card_sets_request_fingerprint_check CHECK ((octet_length(request_fingerprint) = 32)),
    CONSTRAINT card_sets_version_check CHECK ((version >= 1))
);

CREATE TABLE public.podcast_scenes (
    scene_id uuid NOT NULL,
    podcast_id uuid NOT NULL,
    episode_index integer NOT NULL,
    input_sha256 text NOT NULL,
    status text NOT NULL,
    alignment jsonb,
    checks jsonb,
    manifest jsonb,
    error_code text,
    version bigint DEFAULT 1 NOT NULL,
    lease_token uuid,
    lease_expires_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL,
    started_at timestamptz,
    finished_at timestamptz,
    CONSTRAINT podcast_scenes_episode_index_check CHECK ((episode_index >= 0)),
    CONSTRAINT podcast_scenes_status_check CHECK ((status = ANY (ARRAY['pending'::text, 'running'::text, 'ready'::text, 'failed'::text, 'cancelled'::text])))
);

CREATE TABLE public.podcast_videos (
    video_id uuid NOT NULL,
    podcast_id uuid NOT NULL,
    episode_index integer NOT NULL,
    source_sha256 text NOT NULL,
    status text NOT NULL,
    artifact_id uuid,
    manifest jsonb,
    error_code text,
    version bigint DEFAULT 1 NOT NULL,
    lease_token uuid,
    lease_expires_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL,
    started_at timestamptz,
    finished_at timestamptz,
    CONSTRAINT podcast_videos_check CHECK (((status = 'running'::text) = ((lease_token IS NOT NULL) AND (lease_expires_at IS NOT NULL)))),
    CONSTRAINT podcast_videos_check1 CHECK (
        ((status = 'ready') = (artifact_id IS NOT NULL))
        AND ((status = ANY (ARRAY['ready', 'removed'])) = (manifest IS NOT NULL))
    ),
    CONSTRAINT podcast_videos_episode_index_check CHECK ((episode_index >= 0)),
    CONSTRAINT podcast_videos_status_check CHECK (
        status = ANY (ARRAY['pending', 'running', 'ready', 'failed', 'cancelled', 'removed'])
    )
);

CREATE TABLE public.podcasts (
    podcast_id uuid NOT NULL,
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    knowledge_structure_revision text,
    name text NOT NULL,
    concept_ids text[] NOT NULL,
    episodes jsonb NOT NULL,
    status text NOT NULL,
    error_code text,
    version bigint DEFAULT 1 NOT NULL,
    lease_token uuid,
    lease_expires_at timestamp with time zone,
    idempotency_key_sha256 bytea NOT NULL,
    request_fingerprint bytea NOT NULL,
    created_at timestamp with time zone NOT NULL,
    video_enabled boolean NOT NULL,
    CONSTRAINT podcasts_check CHECK (((status = 'running'::text) = ((lease_token IS NOT NULL) AND (lease_expires_at IS NOT NULL)))),
    CONSTRAINT podcasts_check1 CHECK (((status = 'deleted'::text) = (knowledge_structure_revision IS NULL))),
    CONSTRAINT podcasts_status_check CHECK ((status = ANY (ARRAY['pending'::text, 'running'::text, 'ready'::text, 'failed'::text, 'cancelled'::text, 'deleted'::text])))
);

CREATE TABLE public.voice_conversations (
    conversation_id uuid NOT NULL,
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    knowledge_structure_revision text,
    title text NOT NULL,
    created_at timestamp with time zone NOT NULL,
    deleted_at timestamp with time zone,
    idempotency_key_sha256 bytea NOT NULL,
    memory jsonb
);

CREATE TABLE public.voice_turns (
    turn_id uuid NOT NULL,
    conversation_id uuid NOT NULL,
    request_key text NOT NULL,
    fingerprint text NOT NULL,
    question text NOT NULL,
    answer jsonb,
    status text NOT NULL,
    recording bytea,
    audio bytea,
    error_code text,
    lease_token uuid,
    lease_expires_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL,
    context jsonb,
    mode text,
    transcription jsonb,
    stage text,
    timings jsonb,
    CONSTRAINT voice_turns_mode_check CHECK ((mode = ANY (ARRAY['text'::text, 'voice'::text]))),
    CONSTRAINT voice_turns_status_check CHECK ((status = ANY (ARRAY['transcribing'::text, 'draft'::text, 'pending'::text, 'answering'::text, 'speaking'::text, 'ready'::text, 'failed'::text, 'cancelled'::text])))
);

ALTER TABLE ONLY public.card_sets
    ADD CONSTRAINT card_sets_learner_id_material_id_idempotency_key_sha256_key UNIQUE (learner_id, material_id, idempotency_key_sha256);

ALTER TABLE ONLY public.card_sets
    ADD CONSTRAINT card_sets_pkey PRIMARY KEY (card_set_id);

ALTER TABLE ONLY public.podcast_scenes
    ADD CONSTRAINT podcast_scenes_pkey PRIMARY KEY (scene_id);

ALTER TABLE ONLY public.podcast_scenes
    ADD CONSTRAINT podcast_scenes_podcast_id_episode_index_key UNIQUE (podcast_id, episode_index);

ALTER TABLE ONLY public.podcast_videos
    ADD CONSTRAINT podcast_videos_pkey PRIMARY KEY (video_id);

ALTER TABLE ONLY public.podcast_videos
    ADD CONSTRAINT podcast_videos_podcast_id_episode_index_key UNIQUE (podcast_id, episode_index);

ALTER TABLE ONLY public.podcasts
    ADD CONSTRAINT podcasts_learner_id_material_id_idempotency_key_sha256_key UNIQUE (learner_id, material_id, idempotency_key_sha256);

ALTER TABLE ONLY public.podcasts
    ADD CONSTRAINT podcasts_pkey PRIMARY KEY (podcast_id);

ALTER TABLE ONLY public.voice_conversations
    ADD CONSTRAINT voice_conversations_learner_id_material_id_idempotency_key__key UNIQUE (learner_id, material_id, idempotency_key_sha256);

ALTER TABLE ONLY public.voice_conversations
    ADD CONSTRAINT voice_conversations_pkey PRIMARY KEY (conversation_id);

ALTER TABLE ONLY public.voice_turns
    ADD CONSTRAINT voice_turns_conversation_id_request_key_key UNIQUE (conversation_id, request_key);

ALTER TABLE ONLY public.voice_turns
    ADD CONSTRAINT voice_turns_pkey PRIMARY KEY (turn_id);

CREATE INDEX card_sets_pending_generation ON public.card_sets USING btree (created_at) WHERE ((deleted_at IS NULL) AND (status = ANY (ARRAY['pending'::text, 'running'::text])));

CREATE INDEX card_sets_revision ON public.card_sets USING btree (learner_id, material_id, knowledge_structure_revision) WHERE (deleted_at IS NULL);

CREATE INDEX podcast_videos_work ON public.podcast_videos USING btree (created_at) WHERE (status = ANY (ARRAY['pending'::text, 'running'::text]));

CREATE INDEX podcasts_revision ON public.podcasts USING btree (learner_id, material_id, knowledge_structure_revision);

CREATE INDEX podcasts_work ON public.podcasts USING btree (created_at) WHERE (status = ANY (ARRAY['pending'::text, 'running'::text]));

CREATE INDEX voice_conversations_revision ON public.voice_conversations USING btree (material_id, knowledge_structure_revision);

CREATE INDEX voice_turns_work ON public.voice_turns USING btree (created_at) WHERE (status = ANY (ARRAY['transcribing'::text, 'pending'::text, 'answering'::text, 'speaking'::text]));

-- 教材檢索及按需讀取投影；canonical 內容仍為資料權威。

CREATE TABLE public.card_source_concepts (
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    structure_revision text NOT NULL,
    concept_id text NOT NULL,
    "position" integer NOT NULL,
    payload jsonb NOT NULL,
    content_sha256 text NOT NULL
);

CREATE TABLE public.card_source_indexes (
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    structure_revision text NOT NULL,
    metadata jsonb NOT NULL,
    content_sha256 text NOT NULL
);

CREATE TABLE public.knowledge_evidence_refs (
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    structure_revision text NOT NULL,
    evidence_id text NOT NULL,
    payload jsonb NOT NULL,
    content_sha256 text NOT NULL
);

CREATE TABLE public.knowledge_read_indexes (
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    structure_revision text NOT NULL,
    outline jsonb NOT NULL,
    outline_sha256 text NOT NULL,
    learning jsonb NOT NULL,
    learning_sha256 text NOT NULL
);

CREATE TABLE public.material_passages (
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    structure_revision text NOT NULL,
    "position" integer NOT NULL,
    evidence_id text NOT NULL,
    concept_ids text[] NOT NULL,
    payload jsonb NOT NULL,
    keywords tsvector NOT NULL,
    CONSTRAINT material_passages_position_check CHECK (("position" >= 0))
);

CREATE TABLE public.material_retrieval_indexes (
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    structure_revision text NOT NULL,
    policy text NOT NULL,
    passage_count integer NOT NULL,
    content_sha256 text NOT NULL,
    outline jsonb NOT NULL,
    CONSTRAINT material_retrieval_indexes_content_sha256_check CHECK ((content_sha256 ~ '^[a-f0-9]{64}$'::text)),
    CONSTRAINT material_retrieval_indexes_passage_count_check CHECK ((passage_count > 0)),
    CONSTRAINT material_retrieval_indexes_policy_check CHECK ((policy = 'evidence-passages/v1'::text))
);

ALTER TABLE ONLY public.card_source_concepts
    ADD CONSTRAINT card_source_concepts_pkey PRIMARY KEY (learner_id, material_id, structure_revision, concept_id);

ALTER TABLE ONLY public.card_source_indexes
    ADD CONSTRAINT card_source_indexes_pkey PRIMARY KEY (learner_id, material_id, structure_revision);

ALTER TABLE ONLY public.knowledge_evidence_refs
    ADD CONSTRAINT knowledge_evidence_refs_pkey PRIMARY KEY (learner_id, material_id, structure_revision, evidence_id);

ALTER TABLE ONLY public.knowledge_read_indexes
    ADD CONSTRAINT knowledge_read_indexes_pkey PRIMARY KEY (learner_id, material_id, structure_revision);

ALTER TABLE ONLY public.material_passages
    ADD CONSTRAINT material_passages_pkey PRIMARY KEY (learner_id, material_id, structure_revision, "position");

ALTER TABLE ONLY public.material_retrieval_indexes
    ADD CONSTRAINT material_retrieval_indexes_pkey PRIMARY KEY (learner_id, material_id, structure_revision);

CREATE INDEX material_passages_concepts ON public.material_passages USING gin (concept_ids);

CREATE INDEX material_passages_evidence ON public.material_passages USING btree (learner_id, material_id, structure_revision, evidence_id);

CREATE INDEX material_passages_terms ON public.material_passages USING gin (keywords);

-- 概念卡學習標記：學生自己把卡片標成不熟（forgot）或熟悉（remembered）。
-- 每次標記保留一筆事件（經驗值與徽章依事件計算）；狀態表記錄每張卡目前的標記。
-- 卡片以「卡組＋概念」識別；卡組被實際刪除（教材清除）時一併刪除，軟刪除與移出卡組只是不再列出。

CREATE TABLE public.card_review_events (
    review_event_id uuid NOT NULL,
    learner_id uuid NOT NULL,
    card_set_id uuid NOT NULL,
    concept_id text NOT NULL,
    rating text NOT NULL,
    review_count integer NOT NULL,
    idempotency_key_sha256 bytea NOT NULL,
    request_fingerprint bytea NOT NULL,
    created_at timestamp with time zone NOT NULL,
    CONSTRAINT card_review_events_pkey PRIMARY KEY (review_event_id),
    CONSTRAINT card_review_events_idempotency_key UNIQUE (learner_id, idempotency_key_sha256),
    CONSTRAINT card_review_events_card_set_fkey FOREIGN KEY (card_set_id)
        REFERENCES public.card_sets(card_set_id) ON DELETE CASCADE,
    CONSTRAINT card_review_events_concept_check CHECK (concept_id ~ '^concept:sha256:[0-9a-f]{64}$'),
    CONSTRAINT card_review_events_rating_check CHECK (rating = ANY (ARRAY['forgot'::text, 'remembered'::text])),
    CONSTRAINT card_review_events_count_check CHECK (review_count >= 1),
    CONSTRAINT card_review_events_idempotency_key_sha256_check CHECK (octet_length(idempotency_key_sha256) = 32),
    CONSTRAINT card_review_events_request_fingerprint_check CHECK (octet_length(request_fingerprint) = 32)
);

CREATE INDEX card_review_events_learner_time ON public.card_review_events USING btree (learner_id, created_at);

CREATE TABLE public.card_review_states (
    card_set_id uuid NOT NULL,
    concept_id text NOT NULL,
    review_count integer NOT NULL,
    last_rating text NOT NULL,
    last_reviewed_at timestamp with time zone NOT NULL,
    CONSTRAINT card_review_states_pkey PRIMARY KEY (card_set_id, concept_id),
    CONSTRAINT card_review_states_card_set_fkey FOREIGN KEY (card_set_id)
        REFERENCES public.card_sets(card_set_id) ON DELETE CASCADE,
    CONSTRAINT card_review_states_concept_check CHECK (concept_id ~ '^concept:sha256:[0-9a-f]{64}$'),
    CONSTRAINT card_review_states_rating_check CHECK (last_rating = ANY (ARRAY['forgot'::text, 'remembered'::text])),
    CONSTRAINT card_review_states_count_check CHECK (review_count >= 1)
);

-- Podcast 收聽進度：每集的播放位置與首次聽完時間，以及每天實際收聽秒數。
-- 播放位置供跨裝置接續；每日收聽秒數供學習活動（XP、連續天數）彙總，不另存累計點數。
-- Podcast 被實際刪除（教材清除）時一併刪除；軟刪除時由程式刪除播放位置，收聽紀錄保留。

CREATE TABLE public.podcast_episode_progress (
    podcast_id uuid NOT NULL,
    episode_index integer NOT NULL,
    learner_id uuid NOT NULL,
    position_seconds double precision NOT NULL,
    completed_at timestamp with time zone,
    updated_at timestamp with time zone NOT NULL,
    CONSTRAINT podcast_episode_progress_pkey PRIMARY KEY (podcast_id, episode_index),
    CONSTRAINT podcast_episode_progress_podcast_fkey FOREIGN KEY (podcast_id)
        REFERENCES public.podcasts(podcast_id) ON DELETE CASCADE,
    CONSTRAINT podcast_episode_progress_episode_check CHECK (episode_index >= 0),
    CONSTRAINT podcast_episode_progress_position_check CHECK (position_seconds >= 0 AND position_seconds <= 86400)
);

CREATE INDEX podcast_episode_progress_learner ON public.podcast_episode_progress USING btree (learner_id, updated_at);

CREATE TABLE public.podcast_listening_days (
    podcast_id uuid NOT NULL,
    episode_index integer NOT NULL,
    listened_on date NOT NULL,
    learner_id uuid NOT NULL,
    listened_seconds integer NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    CONSTRAINT podcast_listening_days_pkey PRIMARY KEY (podcast_id, episode_index, listened_on),
    CONSTRAINT podcast_listening_days_podcast_fkey FOREIGN KEY (podcast_id)
        REFERENCES public.podcasts(podcast_id) ON DELETE CASCADE,
    CONSTRAINT podcast_listening_days_episode_check CHECK (episode_index >= 0),
    CONSTRAINT podcast_listening_days_seconds_check CHECK (listened_seconds BETWEEN 0 AND 86400)
);

CREATE INDEX podcast_listening_days_learner ON public.podcast_listening_days USING btree (learner_id, listened_on);

-- 教材新版承接：學生確認「移到新版」後，才把舊版卡組與學習進度承接到目前版本。
-- material_version_moves 保存每次確認的請求（Idempotency-Key 重送取得同一結果）；
-- card_set_moves 連結舊卡組與新版卡組，並記錄每張新卡承接自哪個舊概念（排程與 XP 卡片身分）；
-- study_session_moves 連結舊版與新版學習，記錄依概念對應承接的已完成概念。
-- 舊卡組、舊學習、作答與複習事件都不改寫；卡組或學習被實際刪除時連結一併刪除。

CREATE TABLE public.material_version_moves (
    move_id uuid NOT NULL,
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    to_revision text NOT NULL,
    idempotency_key_sha256 bytea NOT NULL,
    request_fingerprint bytea NOT NULL,
    result jsonb NOT NULL,
    created_at timestamp with time zone NOT NULL,
    CONSTRAINT material_version_moves_pkey PRIMARY KEY (move_id),
    CONSTRAINT material_version_moves_idempotency_key UNIQUE (learner_id, idempotency_key_sha256),
    CONSTRAINT material_version_moves_material_fkey FOREIGN KEY (learner_id, material_id)
        REFERENCES public.materials(learner_id, material_id) ON DELETE CASCADE,
    CONSTRAINT material_version_moves_revision_check CHECK (to_revision ~ '^knowledge-structure:sha256:[0-9a-f]{64}$'),
    CONSTRAINT material_version_moves_idempotency_key_sha256_check CHECK (octet_length(idempotency_key_sha256) = 32),
    CONSTRAINT material_version_moves_request_fingerprint_check CHECK (octet_length(request_fingerprint) = 32)
);

CREATE TABLE public.card_set_moves (
    target_card_set_id uuid NOT NULL,
    source_card_set_id uuid NOT NULL,
    move_id uuid NOT NULL,
    learner_id uuid NOT NULL,
    concept_map jsonb NOT NULL,
    CONSTRAINT card_set_moves_pkey PRIMARY KEY (target_card_set_id),
    CONSTRAINT card_set_moves_target_fkey FOREIGN KEY (target_card_set_id)
        REFERENCES public.card_sets(card_set_id) ON DELETE CASCADE,
    CONSTRAINT card_set_moves_source_fkey FOREIGN KEY (source_card_set_id)
        REFERENCES public.card_sets(card_set_id) ON DELETE CASCADE,
    CONSTRAINT card_set_moves_move_fkey FOREIGN KEY (move_id)
        REFERENCES public.material_version_moves(move_id) ON DELETE CASCADE,
    CONSTRAINT card_set_moves_distinct_check CHECK (target_card_set_id <> source_card_set_id),
    CONSTRAINT card_set_moves_map_check CHECK (jsonb_typeof(concept_map) = 'object')
);

CREATE INDEX card_set_moves_source ON public.card_set_moves USING btree (source_card_set_id);
CREATE INDEX card_set_moves_learner ON public.card_set_moves USING btree (learner_id);

CREATE TABLE public.study_session_moves (
    target_study_session_id uuid NOT NULL,
    source_study_session_id uuid NOT NULL,
    move_id uuid NOT NULL,
    completed_concept_ids text[] NOT NULL,
    CONSTRAINT study_session_moves_pkey PRIMARY KEY (target_study_session_id),
    CONSTRAINT study_session_moves_target_fkey FOREIGN KEY (target_study_session_id)
        REFERENCES public.study_sessions(study_session_id) ON DELETE CASCADE,
    CONSTRAINT study_session_moves_source_fkey FOREIGN KEY (source_study_session_id)
        REFERENCES public.study_sessions(study_session_id) ON DELETE CASCADE,
    CONSTRAINT study_session_moves_move_fkey FOREIGN KEY (move_id)
        REFERENCES public.material_version_moves(move_id) ON DELETE CASCADE,
    CONSTRAINT study_session_moves_distinct_check CHECK (target_study_session_id <> source_study_session_id)
);

CREATE INDEX study_session_moves_source ON public.study_session_moves USING btree (source_study_session_id);

-- 知識地圖章節分區：既有知識結構版本的衍生資料，不產生新版本，也不改卡片、進度、XP 或徽章。
-- 每個版本一列，同時是背景佇列：pending → running → ready／fallback／failed。
-- ready：全部窗都由模型分章並通過驗證；fallback：部分窗不合格，該部分沿用來源檔分區；
-- failed：沒有可用章節（全部不合格、provider 不可用或工作中斷），地圖退回來源檔分區。
-- chapters 依學習順序保存 [{title, concept_ids, fallback}]；failed_windows 記錄不合格窗與原因。
-- 版本被實際刪除（教材清除或舊版清理）時一併刪除。

CREATE TABLE public.knowledge_chapters (
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    structure_revision text NOT NULL,
    status text NOT NULL,
    policy text NOT NULL,
    chapters jsonb,
    prompt_sha256 character(64) NOT NULL,
    model_id text,
    failed_windows jsonb NOT NULL DEFAULT '[]'::jsonb,
    calls integer NOT NULL DEFAULT 0,
    attempts integer NOT NULL DEFAULT 0,
    error_code text,
    lease_token uuid,
    lease_expires_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    CONSTRAINT knowledge_chapters_pkey PRIMARY KEY (learner_id, material_id, structure_revision),
    CONSTRAINT knowledge_chapters_structure_fkey FOREIGN KEY (learner_id, material_id, structure_revision)
        REFERENCES public.knowledge_structures(learner_id, material_id, structure_revision) ON DELETE CASCADE,
    CONSTRAINT knowledge_chapters_status_check CHECK (status = ANY (ARRAY['pending'::text, 'running'::text, 'ready'::text, 'fallback'::text, 'failed'::text])),
    CONSTRAINT knowledge_chapters_policy_check CHECK (policy = 'knowledge-chapters/v1'),
    CONSTRAINT knowledge_chapters_prompt_check CHECK (prompt_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT knowledge_chapters_chapters_check CHECK (
        (status = ANY (ARRAY['ready'::text, 'fallback'::text])) = (chapters IS NOT NULL)
        AND (chapters IS NULL OR (jsonb_typeof(chapters) = 'array' AND jsonb_array_length(chapters) >= 1))
    ),
    CONSTRAINT knowledge_chapters_failed_windows_check CHECK (jsonb_typeof(failed_windows) = 'array'),
    CONSTRAINT knowledge_chapters_lease_check CHECK ((status = 'running'::text) = (lease_token IS NOT NULL AND lease_expires_at IS NOT NULL)),
    CONSTRAINT knowledge_chapters_counts_check CHECK (calls >= 0 AND attempts >= 0)
);

CREATE INDEX knowledge_chapters_queue ON public.knowledge_chapters USING btree (created_at)
    WHERE status = ANY (ARRAY['pending'::text, 'running'::text]);

-- 只存目標設定、重排基準與當前日計量基準；未來日程及概念名單都不保存。
CREATE TABLE public.learning_goals (
    material_id uuid PRIMARY KEY,
    learner_id uuid NOT NULL,
    target_date date NOT NULL,
    target_percent integer NOT NULL CHECK (target_percent IN (60,80,100)),
    baseline_at timestamptz NOT NULL,
    baseline_revision text NOT NULL,
    baseline_assessable_points integer NOT NULL CHECK (baseline_assessable_points >= 0),
    baseline_completed_points integer NOT NULL CHECK (baseline_completed_points >= 0),
    baseline_unavailable_claim_ids text[] NOT NULL,
    notice_revision text NOT NULL,
    notice_points integer NOT NULL CHECK (notice_points >= 0),
    daily_date date NOT NULL,
    daily_unavailable_claim_ids text[] NOT NULL,
    daily_completed_points integer NOT NULL CHECK (daily_completed_points >= 0),
    daily_quota_points integer NOT NULL CHECK (daily_quota_points >= 0),
    created_at timestamptz NOT NULL,
    FOREIGN KEY (learner_id,material_id) REFERENCES public.materials(learner_id,material_id) ON DELETE CASCADE
);
CREATE INDEX learning_goals_owner ON public.learning_goals(learner_id);

-- 筆記的發布內容與生成工作分開保存；重新生成失敗不移除可讀筆記。
CREATE TABLE material_notes (
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    structure_revision text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('summary', 'full')),
    status text NOT NULL CHECK (status IN ('pending', 'running', 'ready', 'failed')),
    generation integer NOT NULL DEFAULT 0,
    paragraphs jsonb,
    runtime_lock jsonb NOT NULL,
    calls integer NOT NULL DEFAULT 0 CHECK (calls >= 0),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    error_code text,
    section_plan jsonb,
    section_results jsonb,
    progress_stage text CHECK (progress_stage IN ('generating', 'validating', 'completed')),
    lease_token uuid,
    lease_expires_at timestamptz,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    generation_diagnostics jsonb,
    started_at timestamptz,
    published_metadata jsonb,
    PRIMARY KEY (learner_id, material_id, structure_revision, kind),
    FOREIGN KEY (learner_id, material_id, structure_revision)
        REFERENCES knowledge_structures(learner_id, material_id, structure_revision) ON DELETE CASCADE,
    CHECK ((status = 'running') = (lease_token IS NOT NULL AND lease_expires_at IS NOT NULL)),
    CHECK (status <> 'ready' OR paragraphs IS NOT NULL)
);
CREATE INDEX material_notes_queue ON material_notes(created_at) WHERE status IN ('pending', 'running');

-- 不依賴會被替換／清理的段落或版本；原段落快照與註記隨教材保存。
CREATE TABLE note_annotations (
    annotation_id uuid PRIMARY KEY,
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('summary', 'full')),
    structure_revision text NOT NULL,
    anchor text NOT NULL,
    paragraph_snapshot jsonb NOT NULL,
    body text NOT NULL CHECK (length(body) BETWEEN 1 AND 10000),
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    block_path jsonb,
    start_offset integer,
    end_offset integer,
    quote text,
    generation integer,
    CONSTRAINT note_annotations_anchor_complete CHECK (
        (block_path IS NULL AND generation IS NULL AND start_offset IS NULL AND end_offset IS NULL AND quote IS NULL)
        OR (block_path IS NOT NULL AND generation IS NOT NULL AND start_offset IS NOT NULL AND end_offset IS NOT NULL
            AND start_offset >= 0 AND end_offset > start_offset AND quote IS NOT NULL)),
    FOREIGN KEY (learner_id, material_id) REFERENCES materials(learner_id, material_id) ON DELETE CASCADE
);
CREATE INDEX note_annotations_material ON note_annotations(learner_id, material_id, kind, created_at);

-- 分天關卡完成（每份教材每個台灣日期一筆）與在目標日以前達成目標（每份教材一筆）。
-- 當日配額只保存「今天」，過去的關卡無法重算，因此在交卷時記錄；只記日期與目標日，不含作答內容。
CREATE TABLE public.goal_milestones (
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('stage', 'achieved')),
    day date NOT NULL,
    target_date date,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (material_id, kind, day),
    CHECK ((kind = 'achieved') = (target_date IS NOT NULL)),
    CHECK (kind <> 'achieved' OR day <= target_date),
    FOREIGN KEY (learner_id, material_id) REFERENCES public.materials(learner_id, material_id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX goal_milestones_achieved_once ON public.goal_milestones(material_id) WHERE kind = 'achieved';
CREATE INDEX goal_milestones_owner ON public.goal_milestones(learner_id);

-- 每種匯出第一次成功的時間；只記種類與時間，不記檔案內容或教材。
CREATE TABLE public.learner_exports (
    learner_id uuid NOT NULL REFERENCES public.learners(learner_id),
    kind text NOT NULL CHECK (kind IN ('notes', 'cards', 'podcast', 'map', 'diagnosis')),
    first_exported_at timestamptz NOT NULL,
    PRIMARY KEY (learner_id, kind)
);

-- 刪除後只保留每日計量與去重所需身分，不引用已刪教材內容。
CREATE TABLE learning_retained_days (
    learner_id uuid NOT NULL REFERENCES learners(learner_id) ON DELETE CASCADE,
    source_kind text NOT NULL CHECK (source_kind IN ('material','cards','podcast')),
    source_id uuid NOT NULL,
    day date NOT NULL,
    metrics jsonb NOT NULL,
    PRIMARY KEY (learner_id, source_kind, source_id, day)
);
CREATE TABLE learning_awards (
    learner_id uuid NOT NULL REFERENCES learners(learner_id) ON DELETE CASCADE,
    badge_id text NOT NULL,
    earned_on date,
    seen boolean NOT NULL DEFAULT false,
    PRIMARY KEY (learner_id, badge_id)
);
CREATE TABLE learning_celebrations (
    learner_id uuid PRIMARY KEY REFERENCES learners(learner_id) ON DELETE CASCADE,
    seen_level integer NOT NULL DEFAULT 1 CHECK (seen_level >= 1)
);

CREATE TABLE public.assessment_presence (
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    browser_id uuid NOT NULL,
    set_id uuid NOT NULL REFERENCES public.assessment_sets(set_id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (learner_id, material_id, browser_id)
);

CREATE TABLE public.voice_sentences (
    turn_id uuid NOT NULL REFERENCES public.voice_turns(turn_id) ON DELETE CASCADE,
    index integer NOT NULL,
    text text NOT NULL,
    status text NOT NULL,
    audio bytea,
    duration_seconds double precision,
    queued_at timestamptz,
    PRIMARY KEY (turn_id, index)
);

CREATE TABLE public.material_version_state (
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    target_revision text,
    prior_revision text,
    previous jsonb,
    notice_dismissed boolean NOT NULL DEFAULT false,
    automatic_status text,
    automatic_move_id uuid,
    automatic_error text,
    PRIMARY KEY (learner_id, material_id),
    FOREIGN KEY (learner_id, material_id) REFERENCES public.materials(learner_id, material_id) ON DELETE CASCADE
);

-- 個人標記：位置與原文 quote 隨教材保存，重新生成後由程式依 quote 重新對應；原段落快照供無法對應時顯示。
CREATE TABLE note_highlights (
    highlight_id uuid PRIMARY KEY,
    learner_id uuid NOT NULL,
    material_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('summary', 'full')),
    structure_revision text NOT NULL,
    generation integer NOT NULL CHECK (generation >= 0),
    paragraph_id text NOT NULL,
    block_path jsonb NOT NULL,
    start_offset integer NOT NULL CHECK (start_offset >= 0),
    end_offset integer NOT NULL,
    quote text NOT NULL CHECK (length(quote) BETWEEN 1 AND 4000),
    style text NOT NULL CHECK (style IN ('yellow', 'green', 'blue', 'pink', 'bold', 'underline', 'strikethrough')),
    paragraph_snapshot jsonb NOT NULL,
    created_at timestamptz NOT NULL,
    CHECK (end_offset > start_offset),
    FOREIGN KEY (learner_id, material_id) REFERENCES materials(learner_id, material_id) ON DELETE CASCADE
);
CREATE INDEX note_highlights_material ON note_highlights(learner_id, material_id, kind, created_at);

-- 所有表與唯一鍵建立後補齊跨領域外鍵，保留循環參照的 deferred 語意。

ALTER TABLE ONLY public.answer_events
    ADD CONSTRAINT answer_events_assessment_revision_fkey FOREIGN KEY (assessment_revision) REFERENCES public.assessments(assessment_revision);

ALTER TABLE ONLY public.answer_events
    ADD CONSTRAINT answer_events_study_session_id_knowledge_structure_revisio_fkey FOREIGN KEY (study_session_id, knowledge_structure_revision) REFERENCES public.study_sessions(study_session_id, knowledge_structure_revision);

ALTER TABLE ONLY public.artifacts
    ADD CONSTRAINT artifacts_learner_id_material_id_fkey FOREIGN KEY (learner_id, material_id) REFERENCES public.materials(learner_id, material_id);

ALTER TABLE ONLY public.assessment_set_items
    ADD CONSTRAINT assessment_set_items_assessment_revision_study_session_id__fkey FOREIGN KEY (assessment_revision, study_session_id, knowledge_structure_revision, target_concept_id, target_claim_id) REFERENCES public.assessments(assessment_revision, study_session_id, knowledge_structure_revision, target_concept_id, target_claim_id);

ALTER TABLE ONLY public.assessment_set_items
    ADD CONSTRAINT assessment_set_items_set_id_study_session_id_knowledge_str_fkey FOREIGN KEY (set_id, study_session_id, knowledge_structure_revision, target_concept_id) REFERENCES public.assessment_sets(set_id, study_session_id, knowledge_structure_revision, target_concept_id);

ALTER TABLE ONLY public.assessment_sets
    ADD CONSTRAINT assessment_sets_learner_id_material_id_study_session_id_kn_fkey FOREIGN KEY (learner_id, material_id, study_session_id, knowledge_structure_revision) REFERENCES public.study_sessions(learner_id, material_id, study_session_id, knowledge_structure_revision);

ALTER TABLE ONLY public.assessments
    ADD CONSTRAINT assessments_study_session_id_knowledge_structure_revision_fkey FOREIGN KEY (study_session_id, knowledge_structure_revision) REFERENCES public.study_sessions(study_session_id, knowledge_structure_revision);

ALTER TABLE ONLY public.card_sets
    ADD CONSTRAINT card_sets_learner_id_material_id_fkey FOREIGN KEY (learner_id, material_id) REFERENCES public.materials(learner_id, material_id);

ALTER TABLE ONLY public.card_sets
    ADD CONSTRAINT card_sets_learner_id_material_id_knowledge_structure_revis_fkey FOREIGN KEY (learner_id, material_id, knowledge_structure_revision) REFERENCES public.knowledge_structures(learner_id, material_id, structure_revision);

ALTER TABLE ONLY public.card_source_concepts
    ADD CONSTRAINT card_source_concepts_learner_id_material_id_structure_revi_fkey FOREIGN KEY (learner_id, material_id, structure_revision) REFERENCES public.card_source_indexes(learner_id, material_id, structure_revision) ON DELETE CASCADE;

ALTER TABLE ONLY public.card_source_indexes
    ADD CONSTRAINT card_source_indexes_learner_id_material_id_structure_revis_fkey FOREIGN KEY (learner_id, material_id, structure_revision) REFERENCES public.knowledge_structures(learner_id, material_id, structure_revision) ON DELETE CASCADE;

ALTER TABLE ONLY public.knowledge_evidence_refs
    ADD CONSTRAINT knowledge_evidence_refs_learner_id_material_id_structure_r_fkey FOREIGN KEY (learner_id, material_id, structure_revision) REFERENCES public.knowledge_read_indexes(learner_id, material_id, structure_revision) ON DELETE CASCADE;

ALTER TABLE ONLY public.knowledge_read_indexes
    ADD CONSTRAINT knowledge_read_indexes_learner_id_material_id_structure_re_fkey FOREIGN KEY (learner_id, material_id, structure_revision) REFERENCES public.knowledge_structures(learner_id, material_id, structure_revision) ON DELETE CASCADE;

ALTER TABLE ONLY public.knowledge_structures
    ADD CONSTRAINT knowledge_structures_learner_id_material_id_run_id_fkey FOREIGN KEY (learner_id, material_id, run_id) REFERENCES public.material_processing_runs(learner_id, material_id, run_id);

ALTER TABLE ONLY public.learner_sessions
    ADD CONSTRAINT learner_sessions_learner_id_fkey FOREIGN KEY (learner_id) REFERENCES public.learners(learner_id);

ALTER TABLE ONLY public.materials
    ADD CONSTRAINT material_head_fk FOREIGN KEY (learner_id, material_id, head_revision) REFERENCES public.knowledge_structures(learner_id, material_id, structure_revision) DEFERRABLE INITIALLY DEFERRED;

ALTER TABLE ONLY public.material_passages
    ADD CONSTRAINT material_passages_learner_id_material_id_structure_revisio_fkey FOREIGN KEY (learner_id, material_id, structure_revision) REFERENCES public.material_retrieval_indexes(learner_id, material_id, structure_revision) ON DELETE CASCADE;

ALTER TABLE ONLY public.material_processing_runs
    ADD CONSTRAINT material_processing_runs_learner_id_material_id_source_art_fkey FOREIGN KEY (learner_id, material_id, source_artifact_id) REFERENCES public.artifacts(learner_id, material_id, artifact_id);

ALTER TABLE ONLY public.material_research_documents
    ADD CONSTRAINT material_research_documents_research_id_fkey FOREIGN KEY (research_id) REFERENCES public.material_research(research_id) ON DELETE CASCADE;

ALTER TABLE ONLY public.material_research
    ADD CONSTRAINT material_research_learner_id_fkey FOREIGN KEY (learner_id) REFERENCES public.learners(learner_id);

ALTER TABLE ONLY public.material_research
    ADD CONSTRAINT material_research_learner_id_material_id_fkey FOREIGN KEY (learner_id, material_id) REFERENCES public.materials(learner_id, material_id);

ALTER TABLE ONLY public.material_research
    ADD CONSTRAINT material_research_topic_id_fkey FOREIGN KEY (topic_id) REFERENCES public.topic_scopes(topic_id);

ALTER TABLE ONLY public.material_retrieval_indexes
    ADD CONSTRAINT material_retrieval_indexes_learner_id_material_id_structur_fkey FOREIGN KEY (learner_id, material_id, structure_revision) REFERENCES public.knowledge_structures(learner_id, material_id, structure_revision) ON DELETE CASCADE;

ALTER TABLE ONLY public.material_source_set_items
    ADD CONSTRAINT material_source_set_items_learner_id_material_id_source_id_fkey FOREIGN KEY (learner_id, material_id, source_id, normalization_id) REFERENCES public.source_normalizations(learner_id, material_id, source_id, normalization_id);

ALTER TABLE ONLY public.material_source_set_items
    ADD CONSTRAINT material_source_set_items_learner_id_material_id_source_se_fkey FOREIGN KEY (learner_id, material_id, source_set_id) REFERENCES public.material_source_sets(learner_id, material_id, source_set_id);

ALTER TABLE ONLY public.material_source_sets
    ADD CONSTRAINT material_source_sets_learner_id_material_id_fkey FOREIGN KEY (learner_id, material_id) REFERENCES public.materials(learner_id, material_id);

ALTER TABLE ONLY public.material_sources
    ADD CONSTRAINT material_sources_learner_id_material_id_original_artifact__fkey FOREIGN KEY (learner_id, material_id, original_artifact_id) REFERENCES public.artifacts(learner_id, material_id, artifact_id);

ALTER TABLE ONLY public.materials
    ADD CONSTRAINT materials_learner_id_fkey FOREIGN KEY (learner_id) REFERENCES public.learners(learner_id);

ALTER TABLE ONLY public.materials
    ADD CONSTRAINT materials_source_artifact_fk FOREIGN KEY (learner_id, material_id, source_artifact_id) REFERENCES public.artifacts(learner_id, material_id, artifact_id) DEFERRABLE INITIALLY DEFERRED;

ALTER TABLE ONLY public.podcast_scenes
    ADD CONSTRAINT podcast_scenes_podcast_id_fkey FOREIGN KEY (podcast_id) REFERENCES public.podcasts(podcast_id) ON DELETE CASCADE;

ALTER TABLE ONLY public.podcast_videos
    ADD CONSTRAINT podcast_videos_artifact_id_fkey FOREIGN KEY (artifact_id) REFERENCES public.artifacts(artifact_id);

ALTER TABLE ONLY public.podcast_videos
    ADD CONSTRAINT podcast_videos_podcast_id_fkey FOREIGN KEY (podcast_id) REFERENCES public.podcasts(podcast_id) ON DELETE CASCADE;

ALTER TABLE ONLY public.podcasts
    ADD CONSTRAINT podcasts_learner_id_material_id_fkey FOREIGN KEY (learner_id, material_id) REFERENCES public.materials(learner_id, material_id);

ALTER TABLE ONLY public.podcasts
    ADD CONSTRAINT podcasts_learner_id_material_id_knowledge_structure_revisi_fkey FOREIGN KEY (learner_id, material_id, knowledge_structure_revision) REFERENCES public.knowledge_structures(learner_id, material_id, structure_revision);

ALTER TABLE ONLY public.assessment_sets
    ADD CONSTRAINT remediation_origin_scope FOREIGN KEY (diagnostic_set_id, study_session_id, knowledge_structure_revision, target_concept_id) REFERENCES public.assessment_sets(set_id, study_session_id, knowledge_structure_revision, target_concept_id);

ALTER TABLE ONLY public.material_processing_runs
    ADD CONSTRAINT run_source_set_fk FOREIGN KEY (learner_id, material_id, input_source_set_id) REFERENCES public.material_source_sets(learner_id, material_id, source_set_id);

ALTER TABLE ONLY public.source_normalizations
    ADD CONSTRAINT source_normalizations_learner_id_material_id_mapping_artif_fkey FOREIGN KEY (learner_id, material_id, mapping_artifact_id) REFERENCES public.artifacts(learner_id, material_id, artifact_id);

ALTER TABLE ONLY public.source_normalizations
    ADD CONSTRAINT source_normalizations_learner_id_material_id_normalized_ar_fkey FOREIGN KEY (learner_id, material_id, normalized_artifact_id) REFERENCES public.artifacts(learner_id, material_id, artifact_id);

ALTER TABLE ONLY public.source_normalizations
    ADD CONSTRAINT source_normalizations_learner_id_material_id_source_id_fkey FOREIGN KEY (learner_id, material_id, source_id) REFERENCES public.material_sources(learner_id, material_id, source_id);

ALTER TABLE ONLY public.study_sessions
    ADD CONSTRAINT study_sessions_learner_id_material_id_knowledge_structure__fkey FOREIGN KEY (learner_id, material_id, knowledge_structure_revision) REFERENCES public.knowledge_structures(learner_id, material_id, structure_revision);

ALTER TABLE ONLY public.topic_scopes
    ADD CONSTRAINT topic_material_owner FOREIGN KEY (learner_id, material_id) REFERENCES public.materials(learner_id, material_id);

ALTER TABLE ONLY public.topic_scopes
    ADD CONSTRAINT topic_scopes_learner_id_fkey FOREIGN KEY (learner_id) REFERENCES public.learners(learner_id);

ALTER TABLE ONLY public.topic_scopes
    ADD CONSTRAINT topic_scopes_research_id_fkey FOREIGN KEY (research_id) REFERENCES public.material_research(research_id) ON DELETE SET NULL;

ALTER TABLE ONLY public.voice_conversations
    ADD CONSTRAINT voice_conversations_learner_id_material_id_fkey FOREIGN KEY (learner_id, material_id) REFERENCES public.materials(learner_id, material_id);

ALTER TABLE ONLY public.voice_conversations
    ADD CONSTRAINT voice_conversations_learner_id_material_id_knowledge_struc_fkey FOREIGN KEY (learner_id, material_id, knowledge_structure_revision) REFERENCES public.knowledge_structures(learner_id, material_id, structure_revision);

ALTER TABLE ONLY public.voice_turns
    ADD CONSTRAINT voice_turns_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.voice_conversations(conversation_id) ON DELETE CASCADE;
