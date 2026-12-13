/**
 * 模擬學習工作區從準備到作答結果的狀態。
 *
 * 主要內容：出題進度與失敗、題組作答、舊結果、補強與下一步。
 * 關係：供學習工作區的 mock 測試攔截 API。
 */

import { learnerIdentity } from "./learning-activity";
import { evidenceSource } from "./evidence-source";
import { outlineView, conceptsView, readResponse, workspaceView } from "./knowledge-read-views.mjs";
// 合成資料只驗證版面與公開契約；真實交卷／補強語意由隔離 API browser tests 驗證。
export async function studyLayoutFixture(page, initialStage = "preparation", scenario = null) {
  const uuid = (seedNumber) => `00000000-0000-4000-8000-${String(seedNumber).padStart(12, "0")}`;
  const makeRevision = (kind, seedNumber) =>
    `${kind}:sha256:${seedNumber.toString(16).padStart(64, "0")}`;
  const materialId = uuid(1);
  const sessionId = uuid(2);
  const runId = uuid(3);
  const artifactId = uuid(4);
  const setId = uuid(5);
  const historySetId = uuid(6);
  const structureRevision = makeRevision("knowledge-structure", 1);
  const conceptId = makeRevision("concept", 1);
  const sectionId = makeRevision("section", 1);
  const timestamp = "2026-09-01T00:00:00Z";
  const claimTexts = [
    "伺服器接收請求並提供服務。",
    "網站程式依請求回傳網頁內容。",
    "用戶端與伺服器是互動角色。",
    "同一台主機可以同時執行不同服務。",
    "郵件伺服器接受、轉送與保存郵件。",
    "轉送郵件時可成為下一段連線的用戶端。",
  ];
  const claims = claimTexts.map((text, index) => ({
    claim_id: makeRevision("claim", index + 1),
    text,
    evidence: [
      {
        evidence_id: makeRevision("evidence", index + 1),
        page_ref: makeRevision("page", 1),
        page: 1,
        normalized_page: 1,
        source_id: artifactId,
        source_name: scenario?.longContent
          ? "網路服務角色與多階段資料傳输來源_".repeat(5) + ".pptx"
          : "01_網路模型與資料傳輸.pptx",
        block_order: index,
        kind: "paragraph",
        source: "native_text",
        source_locator: {
          page: 1,
          block_id: makeRevision("block", index + 1),
          region: [1, 2, 30, 40],
        },
        quote: text,
      },
    ],
  }));
  const knowledgeStructure = {
    schema: "knowledge-structure-view/v1",
    material_id: makeRevision("material", 1),
    knowledge_structure_revision: structureRevision,
    source_resolver: `/v1/materials/${materialId}/knowledge-structures/${structureRevision}/evidence`,
    status: { processing: "succeeded", quality: "accepted", decision: "retain", reason_codes: [] },
    document_tree: {
      material_id: makeRevision("material", 1),
      sections: [
        {
          section_id: sectionId,
          title: "網路通訊",
          order: 0,
          heading_evidence_id: null,
          concept_ids: [conceptId],
        },
      ],
    },
    concepts: [
      {
        concept_id: conceptId,
        label: "伺服器",
        aliases: ["Server"],
        section_ids: [sectionId],
        source_pages: [1],
        claims,
      },
    ],
    relations: [],
    initial_learning_path: [{ position: 1, concept_id: conceptId, reason: "document_order" }],
    excluded_pages: [],
  };
  const nextConceptId = makeRevision("concept", 2);
  if (scenario?.navigation) {
    knowledgeStructure.concepts.push({
      ...knowledgeStructure.concepts[0],
      concept_id: nextConceptId,
      label: scenario.nextLabel ?? "使用者端",
      claims: claims.map((claim, index) => ({
        ...claim,
        claim_id: makeRevision("claim", 50 + index),
      })),
    });
    knowledgeStructure.document_tree.sections[0].concept_ids.push(nextConceptId);
    knowledgeStructure.initial_learning_path.push({
      position: 2,
      concept_id: nextConceptId,
      reason: "document_order",
    });
  }
  if (scenario?.singleClaimConcepts) knowledgeStructure.concepts.forEach(concept => { concept.claims = concept.claims.slice(0, 1); });
  let guidanceApplied = false;
  let nextAction = scenario?.nextAction ?? "advance";
  let guidanceVersion = 1;
  let latestProgress = null;
  let submittedAnswers = null;
  const buildAssessment = (index, offset = 0) => ({
    schema: "single-choice-assessment/v1",
    assessment_revision: makeRevision("assessment", index + offset + 1),
    study_session_id: sessionId,
    knowledge_structure_revision: structureRevision,
    question_id: makeRevision("question", index + offset + 1),
    target_concept_id: conceptId,
    target_claim_id: claims[index].claim_id,
    source_evidence_ids: [claims[index].evidence[0].evidence_id],
    question_type: "single_choice",
    prompt:
      `情境 ${index + 1}：${claimTexts[index]}下列哪一項符合教材所述的角色？` +
      (scenario?.longContent && index === 0
        ? "請比較各階段由誰提出請求、誰提供回應，並依照具體通訊情境判斷角色；同一主機可以在不同階段擔任不同角色。".repeat(
            3,
          )
        : ""),
    options: [
      "接收請求並依需求提供服務",
      "只要發出請求就一定是伺服器",
      "每台主機只能固定擔任單一角色",
      "所有通訊都不需要目的位址",
    ].map((text, optionIndex) => ({
      option_id: makeRevision("option", index * 4 + optionIndex + offset + 1),
      text,
    })),
  });
  const buildFeedback = (assessment, index, historical = false) => {
    // 預載結果使用情境資料；經 UI 交卷後，答案與結果必須反映實際送出的選項。
    const wrong = scenario?.wrong ?? (scenario ? [2, 3] : [5]);
    const selectedOptionId =
      !historical && submittedAnswers
        ? submittedAnswers.get(assessment.assessment_revision)
        : assessment.options[wrong.includes(index) ? 1 : 0].option_id;
    const isCorrect = selectedOptionId === assessment.options[0].option_id;
    return {
      schema: "answer-feedback/v1",
      answer_event_id: uuid(100 + index + (historical ? 20 : 0)),
      study_session_id: sessionId,
      assessment_revision: assessment.assessment_revision,
      question_id: assessment.question_id,
      selected_option_id: selectedOptionId,
      correct_option_id: assessment.options[0].option_id,
      is_correct: isCorrect,
      rationale:
        "請依照教材描述的通訊角色判斷。" +
        (scenario?.longContent && index === 0
          ? "判斷時要檢查請求的方向及對應服務，不以裝置名稱或硬體外形決定角色。".repeat(6)
          : ""),
      source_evidence_ids: assessment.source_evidence_ids,
      event_number: index + 1,
      created_at: timestamp,
    };
  };
  let inheritedCheck = !!scenario?.inheritedCheck;
  let startedNext = false;
  let sessionFinished = !!scenario?.sessionCompleted;
  let selectedConceptId = conceptId;
  let assessmentStage = initialStage;
  let isPartialPublication = false;
  let setVersion = 1;
  let verifiedCount = 2;
  const requests = [];
  const presence = [];
  const buildAssessmentSet = (historical = false) => {
    const status = historical ? "completed" : assessmentStage;
    const isCompleted = status === "completed";
    const kind = historical ? "diagnostic" : (scenario?.kind ?? "diagnostic");
    const groupId = historical ? historySetId : setId;
    // 基本流程預設六題，自訂結果／導覽情境預設四題。
    const count = scenario?.count ?? (scenario ? 4 : 6);
    const availableCount = count - (scenario?.unavailable ?? 0);
    const publicationLimit = isPartialPublication && !historical ? 4 : availableCount;
    const publishedCount = ["ready", "in_progress", "completed"].includes(status)
      ? Math.min(availableCount, publicationLimit)
      : 0;
    const items = claims.slice(0, count).map((claim, index) => {
      const assessment =
        index < publishedCount ? buildAssessment(index, historical ? 20 : 0) : null;
      const targetConcept = knowledgeStructure.concepts.find(concept => concept.concept_id === (historical ? conceptId : selectedConceptId));
      const targetClaim = targetConcept.claims[index];
      if (assessment) Object.assign(assessment, {
        target_concept_id: targetConcept.concept_id, target_claim_id: targetClaim.claim_id,
        source_evidence_ids: targetClaim.evidence.map(evidence => evidence.evidence_id),
      });
      let itemState = "failed";
      if (index >= availableCount) itemState = "omitted";
      else if (assessment) itemState = "published";
      else if (status === "preparing") {
        if (index < verifiedCount) itemState = "verified";
        else if (index === verifiedCount) itemState = "generating";
        else itemState = "pending";
      } else if (status === "partial_ready" && index < 4) itemState = "verified";
      return {
        ordinal: index + 1,
        target_concept_id: targetConcept.concept_id,
        target_claim_id: targetClaim.claim_id,
        state: itemState,
        attempts: 1,
        failure_reason: null,
        assessment,
        feedback: assessment && isCompleted ? buildFeedback(assessment, index, historical) : null,
        created_at: assessment ? timestamp : null,
        can_submit: !!assessment && !isCompleted,
      };
    });
    // 已交卷的題組每道已發布題都有回饋。補強題組只涵蓋整輪重點的一部分。
    const points = items.map((item) => {
      let result = "unanswered";
      if (item.state === "omitted" || (isCompleted && !item.assessment)) result = "unavailable";
      else if (item.feedback)
        result = !item.feedback.is_correct
          ? "needs_review"
          : kind === "remediation"
            ? "remediation_pass"
            : "diagnostic_pass";
      return {
        claim_id: item.target_claim_id,
        result,
        latest_answer_event_id: item.feedback?.answer_event_id ?? null,
        latest_set_id: item.feedback ? groupId : null,
      };
    });
    if (kind === "remediation" && scenario?.unanswered) {
      for (const claim of claims.slice(count, count + scenario.unanswered)) {
        points.push({ claim_id: claim.claim_id, result: "unanswered", latest_answer_event_id: null, latest_set_id: null });
      }
    }
    const answeredCount = items.filter((item) => item.feedback).length;
    const passedCount = items.filter((item) => item.feedback?.is_correct).length;
    const pendingCount = points.filter((point) => point.result === "needs_review").length;
    const unansweredCount = points.filter((point) => point.result === "unanswered").length;
    const unavailableCount = points.filter((point) => point.result === "unavailable").length;
    const outcome = !isCompleted
      ? "in_progress"
      : pendingCount
        ? "needs_review"
        : unansweredCount || unavailableCount
          ? "incomplete"
          : "passed";
    return {
      schema: "assessment-set/v2",
      // scenario.xpAward 可指定分項（或 null）；沒指定時只有答題分。
      xp_award: !isCompleted ? null : scenario && "xpAward" in scenario ? scenario.xpAward : {
        answers: passedCount * 10 + (answeredCount - passedCount) * 3,
        concepts: 0, cards: 0, podcast: 0, goals: 0, difficulties: 0,
      },
      kind,
      diagnostic_set_id: kind === "remediation" ? historySetId : null,
      set_id: groupId,
      target_concept_id: historical ? conceptId : selectedConceptId,
      study_session_id: sessionId,
      material_id: materialId,
      knowledge_structure_revision: structureRevision,
      status,
      set_version: historical ? 1 : setVersion,
      requested_count: count,
      point_count: count,
      excluded_count: 0,
      published_count: publishedCount,
      answered_count: answeredCount,
      passed_count: passedCount,
      verified_count: items.filter((item) => ["published", "verified"].includes(item.state)).length,
      assessment_revisions: items.flatMap((item) =>
        item.assessment ? [item.assessment.assessment_revision] : [],
      ),
      created_at: timestamp,
      completed_at: isCompleted ? timestamp : null,
      selection_policy:
        kind === "remediation" ? "needs-review-points/v1" : "single-concept-grounded-points/v1",
      can_retry: ["partial_ready", "failed"].includes(status),
      can_publish_partial: status === "partial_ready",
      can_complete: publishedCount > 0 && !isCompleted,
      cycle: {
        diagnostic_set_id: kind === "remediation" ? historySetId : groupId,
        concept_id: historical ? conceptId : selectedConceptId,
        set_version: historical ? 1 : setVersion,
        outcome,
        active_set_id: isCompleted ? null : groupId,
        passed_count: passedCount,
        remediation_passed_count: kind === "remediation" ? passedCount : 0,
        pending_count: pendingCount,
        unanswered_count: unansweredCount,
        unavailable_count: unavailableCount,
        can_create_remediation: isCompleted && pendingCount > 0,
        points,
      },
      items,
    };
  };
  const basePath = `/materials/${materialId}/runs/${runId}/knowledge-structures/${encodeURIComponent(structureRevision)}/study-sessions/${sessionId}`;
  const apiSession = `/v1/study-sessions/${sessionId}`;
  const setPath = `${apiSession}/assessment-sets/${setId}`;
  const historyPath = `${apiSession}/assessment-sets/${historySetId}`;
  const mapPath = `/v1/materials/${materialId}/knowledge-structures/${structureRevision}`;
  const published = { run_id: runId, knowledge_structure_revision: structureRevision, status: "succeeded", created_at: timestamp };
  const materialRun = {
    schema: "material-processing-run/v1", ...published, material_id: materialId, source_artifact_id: artifactId,
    input_source_set_id: artifactId, analysis_saved: false,
    added_sources: [], existing_source_count: 0, structure_changes: null,
    completed_units: null, total_units: null,
    source_names: ["Synthetic.pdf"],
    auto_retry_count: 0, auto_retry_reason: null, cancel_requested_at: null, error_code: null,
    progress_stage: "completed", completed_pages: 1, total_pages: 1, updated_at: timestamp, completed_at: timestamp,
    output_binding: { schema: "material-run-output-binding/v1", knowledge_structure_revision: structureRevision, page_count: 1 },
  };
  const methods = new Map([
    ["/v1/session/refresh", "POST"],
    ["/v1/session", "GET"],
    ["/v1/source-capabilities", "GET"],
    [`/v1/materials/${materialId}`, "GET"],
    [`/v1/material-processing-runs/${runId}`, "GET"],
    [`${apiSession}/map-progress`, "GET"],
    [`${mapPath}/study-sessions/${sessionId}/workspace`, "GET"],
    [`${apiSession}/guidance/apply`, "POST"],
    [`${apiSession}/assessment-sets`, "POST"],
    [setPath, "GET"],
    [historyPath, "GET"],
    [`${setPath}/retry`, "POST"],
    [`${setPath}/publish-partial`, "POST"],
    [`${setPath}/submissions`, "POST"],
  ]);
  await page.route(/\/v[12]\//, async (route) => {
    const request = route.request();
    const address = new URL(request.url());
    const path = decodeURIComponent(address.pathname);
    const query = address.searchParams;
    const send = (body, status = 200) => route.fulfill({ json: readResponse(request.url(), body, runId), status });
    if (path === `/v1/materials/${materialId}/assessment-presence` && request.method() === "PUT") {
      const body = request.postDataJSON(); presence.push({ body, browserId: request.headers()["x-studydy-browser-id"] });
      return send({ schema: "assessment-presence/v1", active: body.active, expires_at: body.active ? new Date(Date.now() + 60000).toISOString() : null });
    }
    if (path === `/v1/materials/${materialId}/study-start`) {
      requests.push({ path, body: request.postData() });
      const wanted = request.postDataJSON().current_concept_id;
      selectedConceptId = wanted ?? latestProgress?.current_concept_id ?? selectedConceptId;
      if (assessmentStage === "preparation" || wanted && assessmentStage === "completed" || guidanceApplied && nextAction === "advance") {
        startedNext = guidanceApplied && nextAction === "advance";
        assessmentStage = "preparing"; setVersion++; inheritedCheck = false; sessionFinished = false;
      }
      const current = selectedConceptId;
      const selected = inheritedCheck || ["preparation", "no-safe"].includes(assessmentStage) ? null : setId;
      return send({ schema: "study-start/v2", selected_set_id: selected,
        session: { schema: "study-session/v1", study_session_id: sessionId, material_id: materialId, knowledge_structure_revision: structureRevision,
          current_concept_id: current, deferred_concept_ids: [], status: sessionFinished ? "completed" : "active", started_at: timestamp, completed_at: sessionFinished ? timestamp : null, event_watermark: 1 } });
    }
    if (request.method() === "GET" && path === `${mapPath}/learning-diagnosis`) return send({
      schema: "learning-diagnosis/v2", material_id: materialId, knowledge_structure_revision: structureRevision,
      source_resolver: `${mapPath}/evidence`,
      scope: "material",
      strengths: [], weaknesses: [], recommendations: [],
    });
    if (request.method() === "GET" && path === `${mapPath}/outline`) return send(outlineView(knowledgeStructure, materialId, runId));
    if (request.method() === "GET" && path === `${mapPath}/concepts`) return send(conceptsView(knowledgeStructure, materialId, (query.get("ids") ?? "").split(","), query.get("neighbors") === "true"));
    const reject = (reason_code, status) =>
      send(
        {
          schema: "api-error/v1",
          request_id: uuid(9),
          reason_code,
          retryable: false,
          message: "Request could not be completed.",
        },
        status,
      );
    const sourcePrefix = `${mapPath}/evidence/`;
    const isSource = path.startsWith(sourcePrefix) && path.endsWith("/source");
    const method = isSource ? "GET" : methods.get(path);
    if (!method) return reject("RESOURCE_NOT_FOUND", 404);
    if (request.method() !== method) return reject("METHOD_NOT_ALLOWED", 405);
    if (request.method() !== "GET") requests.push({ path, body: request.postData() });
    if (path === "/v1/session" || path === "/v1/session/refresh") return send(learnerIdentity(uuid(9)));
    if (path === `/v1/materials/${materialId}`) return send({
      schema: "material-library-item/v1", material_id: materialId, source_artifact_id: artifactId,
      display_name: claims[0].evidence[0].source_name, size_bytes: 100, created_at: timestamp,
      head_revision: structureRevision, latest_attempt: materialRun, available_structures: [published],
      study_sessions: latestProgress ? [{
        ...published, study_session_id: sessionId, status: sessionFinished ? "completed" : "active",
        started_at: timestamp, current_concept_id: latestProgress.current_concept_id,
      }] : [],
    });
    if (path === `/v1/material-processing-runs/${runId}`) return send(materialRun);
    if (path === `${apiSession}/map-progress`) return send(latestProgress);
    if (path === "/v1/source-capabilities")
      return send({ schema: "source-capabilities/v2", max_request_bytes: 104857600, max_images: 50, max_media_seconds: 7200, youtube: false, quality_notice: "PDF", formats: [] });
    if (isSource) {
      const evidenceId = path.slice(sourcePrefix.length, -"/source".length);
      const evidence = claims
        .flatMap((claim) => claim.evidence)
        .find((item) => item.evidence_id === evidenceId);
      if (!evidence) return reject("RESOURCE_NOT_FOUND", 404);
      return send(evidenceSource("pptx", evidence.source_name, artifactId, evidence.normalized_page));
    }
    if (path.endsWith("/workspace")) {
      const selectedId = query.get("set_id");
      if (selectedId && ![setId, historySetId].includes(selectedId))
        return reject("RESOURCE_NOT_FOUND", 404);
      if (query.has("run_id") && query.get("run_id") !== runId)
        return reject("RESOURCE_NOT_FOUND", 404);
      const active = !["preparation", "no-safe"].includes(assessmentStage);
      const historical = selectedId === historySetId;
      let currentSnapshot;
      let historicalSnapshot;
      const currentSet = () => currentSnapshot ??= buildAssessmentSet();
      const historicalSet = () => historicalSnapshot ??= buildAssessmentSet(true);
      // 剛開始且沒有指定題組時，與 study_workspace._selection 一致：只恢復進行中的題組。
      const selected = inheritedCheck ? null : historical
        ? historicalSet()
        : active && (!guidanceApplied || nextAction === "complete" || startedNext)
          ? currentSet()
          : null;
      const current = guidanceApplied && nextAction === "advance" ? nextConceptId : selectedConceptId;
      const sessionCompleted = sessionFinished || guidanceApplied && nextAction === "complete";
      let assessmentCycles = [];
      if (scenario?.navigation) assessmentCycles = [currentSet().cycle];
      else if (selected) assessmentCycles = [selected.cycle];
      assessmentCycles = assessmentCycles.filter(Boolean);
      if (inheritedCheck) {
        assessmentCycles = [{
          ...currentSet().cycle,
          inherited_from: {
            study_session_id: uuid(21),
            knowledge_structure_revision: makeRevision("knowledge-structure", 21),
            run_id: uuid(22),
          },
        }];
      }

      const hasPendingNavigation = scenario?.navigation && !guidanceApplied;
      let targetConceptId = current;
      if (hasPendingNavigation) targetConceptId = nextAction === "advance" ? nextConceptId : nextAction === "complete" ? null : current;

      let assessmentSets = [];
      if (!scenario?.noHistory && !inheritedCheck) {
        if (scenario?.preparingHistory) {
          assessmentSets.push({
            ...currentSet(),
            set_id: uuid(7),
            status: "preparing",
            published_count: 0,
            answered_count: 0,
            passed_count: 0,
            assessment_revisions: [],
          });
        }
        assessmentSets.push(historicalSet());
      }
      if (active && !inheritedCheck) assessmentSets.unshift(currentSet());

      const progress = {
        schema: "learner-progress/v2",

        learning_path: knowledgeStructure.concepts.map(concept => concept.concept_id),
        assessment_cycles: assessmentCycles,
        study_session_id: sessionId,
        knowledge_structure_revision: structureRevision,
        event_watermark: 1,
        current_concept_id: current,
        deferred_concept_ids: [],
        concept_states: knowledgeStructure.concepts.map((concept) => {
          const status = concept.concept_id === conceptId && scenario?.conceptStatus
            ? scenario.conceptStatus
            : assessmentStage === "completed" ? "completed" : "in_progress";
          return {
            concept_id: concept.concept_id,
            label: concept.label,
            status,
            attempts: 1,
            correct_answers: 1,
            qualified_correct_items: 1,
            covered_claim_ids: [concept.claims[0].claim_id],
            completed_claim_ids: status === "completed" ? concept.claims.map(c=>c.claim_id) : [],
            assessable_claim_ids: assessmentStage === "no-safe" ? [] : concept.claims.map(c=>c.claim_id),
            unavailable_claim_ids: [],
            weak_claim_ids: concept.concept_id === conceptId && status === "needs_review"
              ? (buildAssessmentSet().cycle?.points ?? []).filter(point => point.result === "needs_review").map(point => point.claim_id)
              : [],
            latest_is_correct: status !== "needs_review",
          };
        }),
        weaknesses: [],
        next_action: {
          action: hasPendingNavigation ? nextAction : "assess",
          target_concept_id: targetConceptId,
          target_claim_id: null,
          prerequisite_concept_ids: [],
          reason: "current_concept",
        },
        guidance_revision: makeRevision("learner-guidance", guidanceVersion),
      };
      latestProgress = progress;
      return send(workspaceView({
        session: {
          schema: "study-session/v1",
          study_session_id: sessionId,
          material_id: materialId,
          knowledge_structure_revision: structureRevision,
          current_concept_id: current,
          deferred_concept_ids: [],
          status: sessionCompleted ? "completed" : "active",
          started_at: timestamp,
          completed_at: sessionCompleted ? timestamp : null,
          event_watermark: 1,
        },
        progress,
        knowledge_structure: knowledgeStructure,
        source_artifact_id: artifactId,
        run_id: runId,
        assessment_sets: assessmentSets,
        selected_set_id: selected?.set_id ?? null,
        selected_set: selected,
      }));
    }
    if (path.endsWith("/guidance/apply")) {
      const body = request.postDataJSON();
      if (
        !latestProgress ||
        body?.schema !== "guidance-apply/v1" ||
        body.guidance_revision !== makeRevision("learner-guidance", guidanceVersion)
      )
        return reject("LEARNER_GUIDANCE_STALE", 409);
      guidanceApplied = true;
      latestProgress = { ...latestProgress, current_concept_id: nextAction === "advance" ? nextConceptId : conceptId };
      return send(latestProgress);
    }
    if (path.endsWith("/assessment-sets") && request.method() === "POST") {
      const body = request.postDataJSON();
      if (body?.schema !== "assessment-set-create/v1" || !knowledgeStructure.concepts.some(concept => concept.concept_id === body.target_concept_id))
        return reject("RESOURCE_NOT_FOUND", 404);
      selectedConceptId = body.target_concept_id;
      sessionFinished = false; inheritedCheck = false;
      assessmentStage = "preparing";
      setVersion++;
      return send(buildAssessmentSet(), 202);
    }
    if (path.endsWith("/retry")) {
      assessmentStage = "preparing";
      setVersion++;
      return send(buildAssessmentSet());
    }
    if (path.endsWith("/publish-partial")) {
      assessmentStage = "ready";
      isPartialPublication = true;
      setVersion++;
      return send(buildAssessmentSet());
    }
    if (path.endsWith("/submissions")) {
      submittedAnswers = new Map(
        request
          .postDataJSON()
          .answers.map((answer) => [answer.assessment_revision, answer.selected_option_id]),
      );
      assessmentStage = "completed";
      setVersion++;
      return send(buildAssessmentSet());
    }
    if (path.endsWith(`/assessment-sets/${historySetId}`)) return send(buildAssessmentSet(true));
    if (path.endsWith(`/assessment-sets/${setId}`)) return send(buildAssessmentSet());
    throw new Error(`Unexpected layout fixture request: ${request.method()} ${path}`);
  });
  return {
    path: basePath,
    knowledgeStructure,
    historyPath: `${basePath}/assessment-sets/${historySetId}`,
    requests,
    presence,
    setGuidance(action, version) {
      nextAction = action;
      guidanceVersion = version;
    },
    setStage(next) {
      assessmentStage = next;
      setVersion++;
    },
    setPreparedCount(count) {
      verifiedCount = count;
      setVersion++;
    },
    async open() {
      await page.goto(initialStage === "completed" && !inheritedCheck && !sessionFinished ? `${basePath}/assessment-sets/${setId}` : basePath);
      await page
        .locator(".assessment-set-header, .assessment-cycle, .assessment-card, .inherited-check, .state-view")
        .first()
        .waitFor();
    },
  };
}
