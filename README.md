English | [繁體中文](README.zh-TW.md)

# Studydy

A local AI-powered learning system. Studydy turns a learner's own course materials into a knowledge map whose items can be traced back to source pages or blocks, then generates concept-level question sets, remedial practice for wrong answers, and persistent study records.

Studydy is a team graduation project from the Department of Information Management, National University of Kaohsiung, built by a six-person team. C6Yelan was primarily responsible for system architecture, local LLM integration, backend development, frontend integration, deployment, and system validation.

**Upload materials → confirm sources → analyze and validate → knowledge map → question sets → remedial practice**

## The problem

Study materials are scattered across slides, PDFs, notes, recordings and web pages, and generic AI answers are hard to check against the original text. Studydy keeps every generated item tied to the source it came from, so a learner can go back to the exact page or block and judge it.

## Core features

- Accepted inputs: PDF, DOC/DOCX, PPT/PPTX, UTF-8 TXT, Markdown, images (PNG/JPG/WebP, merged into one material), audio (MP3/M4A/WAV), video (MP4, audio track only) and YouTube links. Audio and video are transcribed locally.
- Knowledge map of concepts, claims and relations, with a suggested study order.
- Concept-level question sets, scoring, and remedial practice for wrong answers.
- Adding sources creates a new version of a material and can carry over eligible answer evidence.
- Beyond the main flow, the code also contains study notes with highlights, concept cards with Anki/PDF export, topic research (OpenAlex, Crossref, SearXNG), podcast scripts with CosyVoice 3 voice synthesis and rendered video, browser-side voice Q&A, and XP/badge/streak tracking. See [docs/usage.md](docs/usage.md).

## Local AI integration

- Text analysis and question generation call a self-hosted vLLM service through the OpenAI-compatible `/v1/chat/completions` endpoint, using `response_format: json_schema` with `strict: true` ([backend/src/runtime/semantic_service.py](backend/src/runtime/semantic_service.py)).
- Input tokens are counted with the serving side's tokenizer (`/tokenize`) before output budgets and batch sizes are decided.
- Scanned or image-only pages fall back to local Unlimited-OCR when native text is insufficient ([backend/src/pdf_evidence/ocr_page_evidence.py](backend/src/pdf_evidence/ocr_page_evidence.py)).
- Model, vLLM version, `max_model_len`, prompts, schema versions and token budgets are pinned in [local_ai/runtime-lock.json](local_ai/runtime-lock.json); a snapshot is stored when a job is created.

## Knowledge map and source traceability

- Concepts, claims, relations, the document tree and a learning path are built and validated in [backend/src/knowledge_map/](backend/src/knowledge_map/). For example, relation IDs must derive from content hashes, endpoints must exist, self-loops and reversed duplicates are rejected, and `evidence_refs` must exist and belong to the section ([structure_validation.py](backend/src/knowledge_map/structure_validation.py)).
- Semantic de-duplication is in [consolidation.py](backend/src/knowledge_map/consolidation.py). The suggested study order comes from a topological sort of prerequisite relations ([structure_rules.py](backend/src/knowledge_map/structure_rules.py)).
- Each page or block keeps its evidence: native text first, local OCR when text is insufficient.
- The question spec `source-span-single-choice/v3` requires `source_quote` to be a contiguous substring of the evidence ([docs/learning.md](docs/learning.md)).
- Analysis runs in batches with checkpoints, so interrupted work can resume ([backend/src/pdf_evidence/material_pipeline.py](backend/src/pdf_evidence/material_pipeline.py)).

## Architecture

The diagram follows the data-flow diagram in [docs/architecture.md](docs/architecture.md).

```mermaid
flowchart LR
    UI[React frontend] --> API[FastAPI]
    API --> DB[(PostgreSQL)]
    API --> Store[(Artifact store)]
    DB --> Worker[Material worker]
    Worker --> Convert[Sandboxed conversion]
    Worker --> STT[Local speech recognition]
    STT --> Convert
    Worker --> Evidence[Native text / Unlimited-OCR]
    Evidence --> Model[Semantic model service - vLLM]
    Model --> Validate[Source and structure validation]
    Validate --> Index[Retrieval index]
    Index --> DB
    Validate --> Store
    UI --> Retrieve[Retrieve source text for a question]
    DB --> Retrieve
    Retrieve --> Answer[Bounded answer with citation check]
```

Nginx proxies the same-origin `/v1` API. The semantic model runs as a separate service and is not part of the Compose application stack; when it is offline, login and reading saved content still work.

## Model output validation

The main design rule: model output is a candidate. It must be bound to source evidence and pass program-side validation before it is published ([docs/architecture.md](docs/architecture.md)).

- Duplicate JSON keys and NaN are rejected.
- A response whose `finish_reason` is not `stop` is treated as truncated, and runaway repeated text that is not in the source is detected. In both cases the call is retried once with a smaller output cap.
- Rejected candidates are written only to a private local diagnostics directory, not to ordinary logs ([backend/src/runtime/model_calls.py](backend/src/runtime/model_calls.py), [docs/limitations.md](docs/limitations.md)).
- Background workers claim jobs through PostgreSQL leases and tokens; a worker whose lease has expired may not publish results ([backend/src/runtime/workers.py](backend/src/runtime/workers.py)).
- Office/document conversion runs in a Bubblewrap + LibreOffice sandbox ([backend/src/document_normalization/](backend/src/document_normalization/)).
- Database schema changes are 33 SQL migrations in [backend/migrations/](backend/migrations/), applied by a project-written runner with checksums.

## Technology

Third-party models and frameworks are used as-is; the project's own work is the integration, data flow and output validation.

| Area | Technology | Source |
| --- | --- | --- |
| Frontend | React 19, TypeScript, Vite, @xyflow/react, KaTeX, vad-web, onnxruntime-web | [frontend/package.json](frontend/package.json) |
| Backend | Python 3.12, FastAPI, SQLAlchemy, psycopg, PostgreSQL 18, PyMuPDF, trafilatura, yt-dlp, genanki | [backend/pyproject.toml](backend/pyproject.toml) |
| Text model | Gemma 4 (Google, third-party model), served by vLLM (third-party) | [local_ai/runtime-lock.json](local_ai/runtime-lock.json) |
| OCR | Unlimited-OCR (third-party) | [local_ai/](local_ai/) |
| Speech | Whisper / faster-whisper (transcription and subtitle alignment), CosyVoice 3 (voice synthesis), all third-party | [ops/podcast/](ops/podcast/) |
| Deployment | Docker Compose, Nginx | [compose.yaml](compose.yaml) |

## Getting started

- [Getting started](docs/getting-started.md): host requirements, configuration, service management and backup. The default local entry is http://127.0.0.1:4173.
- [Usage guide](docs/usage.md): materials, map, practice and progress recovery.
- [Deployment](docs/deployment.md): rebuild and redeploy from a checkout, release SHA and rollback.
- Running everything requires a Linux host with Docker, an NVIDIA GPU for local OCR, and a separately provided vLLM text-model service (see Limitations).

## Limitations

- Model output has not been through a formal human quality evaluation. Concepts, claims, relations and questions should be checked against the source; the program can check sources, literal values, structure, duplicates and answer consistency, but not full semantic correctness ([docs/limitations.md](docs/limitations.md)).
- Full operation needs large-GPU resources: local OCR needs an NVIDIA GPU, and the text model is served by vLLM (the pinned model is a 31B-parameter quantized Gemma 4). Windows and macOS have no native startup path.
- Accounts have no email verification, password reset by email, OAuth or MFA.
- OCR and speech recognition can miss or mis-hear text; handwritten, low-resolution or skewed images are weak cases. YouTube reading depends on yt-dlp and may break when the site changes, and may conflict with the service's terms.
- Some modules still have documented circular dependencies ([docs/architecture.md](docs/architecture.md)).
- Stored files and data stay on the deploying host; AI operations send the necessary content to the configured model service.

## Documentation

| Topic | Document |
| --- | --- |
| Modules, data flow, trust boundaries | [Architecture](docs/architecture.md) |
| Conversion, evidence, sources, versions | [Materials](docs/materials.md) |
| Question sets, scoring, remediation, learning state | [Learning and assessment](docs/learning.md) |
| Formats, model quality, coverage | [Limitations](docs/limitations.md) |
| Container tests, isolated API and browser regression | [Testing](docs/testing.md) |

## Attribution and license

- Original code is licensed under the [MIT License](LICENSE). Third-party components, models and UI assets keep their own terms; see [THIRD_PARTY_CONTENT.md](THIRD_PARTY_CONTENT.md).
- Third-party: Gemma 4, vLLM, Unlimited-OCR, CosyVoice 3, Whisper/faster-whisper, yt-dlp, Tabler Icons (MIT), vad-web (ISC), Silero VAD (MIT), ONNX Runtime Web (MIT).
- The Bubblewrap seccomp profile is adapted from [Moby profiles](https://github.com/moby/profiles) (Apache License 2.0, text kept in [ops/docker/MOBY-LICENSE](ops/docker/MOBY-LICENSE)).
- Concept-card word lists derived from CC-CEDICT/MDBG are CC BY-SA 4.0; attribution is in [frontend/public/licenses/concept-icons.txt](frontend/public/licenses/concept-icons.txt).
- Some UI illustrations are AI-generated; their terms are recorded in [THIRD_PARTY_CONTENT.md](THIRD_PARTY_CONTENT.md).
