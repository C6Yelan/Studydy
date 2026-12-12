/**
 * 協調題組準備、作答、交卷與補強的畫面狀態。
 *
 * 主要內容：題組讀取及輪詢、交卷及解說、初篩後的補強入口。
 * 關係：由學習頁傳入教材與焦點，透過 API 管理題組並用 AssessmentPaper 呈現。
 * 流程位置：學習焦點 → 準備題組 → 作答、結果或補強。
 */

import { useAssessmentPresence } from "./useAssessmentPresence";
import { AssessmentPaper, QuestionPreparation, QuizLeave } from "./AssessmentPaper";
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { ApiClientError, errorMessage, type StudydyApiClient } from "../../api/client";
import type {
  AssessmentRecordView,
  AssessmentSetAction,
  AssessmentSetAnswer,
  AssessmentSetView,
  ConceptAssessmentSetView,
  KnowledgeStructureView,
} from "../../api/contracts";
import { playCue } from "../../ui/feedback-sound";
import { Icon } from "../../ui/Icon";
import { assessmentPhase, type AssessmentPhase } from "./assessment-phase";
import "./sets.css";

type Concept = KnowledgeStructureView["concepts"][number];

// 交卷拿到的經驗值來源，用白話字；0 的來源不顯示。
const xpSourceLabels: [keyof NonNullable<AssessmentSetView["xp_award"]>, string][] = [
  ["answers", "答題"],
  ["concepts", "點亮新的島"],
  ["goals", "完成今天關卡"],
  ["difficulties", "克服難點"],
  ["cards", "翻卡片"],
  ["podcast", "聽 Podcast"],
];

function XpGain({ award }: { award: NonNullable<AssessmentSetView["xp_award"]> }) {
  const total = Object.values(award).reduce((sum, value) => sum + value, 0);
  return <div className="result-gain">
    <b className="result-gain-total">+{total} XP</b>
    <ul aria-label="經驗值來源">
      {xpSourceLabels.filter(([key]) => award[key] > 0).map(([key, label]) => <li key={key}><span>{label}</span><b>+{award[key]}</b></li>)}
    </ul>
  </div>;
}

// 交卷後的成果區：本輪結果、經驗值，以及再練、繼續學習與回地圖的入口。
function AssessmentResult({ group, conceptCompleted, busy, readError, continuation, onSetSelected, onRemediate, onPracticeAgain, onBackToMap }: {
  group: ConceptAssessmentSetView; conceptCompleted: boolean; busy: boolean; readError: ReactNode; continuation?: { label: string; busy: boolean; onContinue: () => Promise<void> };
  onSetSelected: (id: string) => void; onRemediate: () => void; onPracticeAgain: () => void; onBackToMap: () => void;
}) {
  const cycleFinished = ["passed", "incomplete"].includes(group.cycle.outcome);
  const unavailable = group.requested_count - group.published_count + group.excluded_count;
  const canPracticeAgain = (cycleFinished || conceptCompleted) && !group.cycle.active_set_id && !group.cycle.can_create_remediation;
  return <section className="assessment-cycle assessment-cycle-summary result-hero" aria-label="本輪檢測與再練">
    <img className="result-hero-bob" src="/assets/studydy/brand-welcome.png" alt="" />
    <h2>{group.kind === "remediation" ? "本次再練結果" : "本輪檢測結果"}</h2>
    <p className="result-hero-title" aria-hidden="true">答對 {group.passed_count} 題{group.passed_count > 0 ? "！" : ""}</p>
    <p className="question-result-summary" aria-label="本輪檢測摘要">答對 {group.passed_count}／{group.published_count} 題 · {group.cycle.pending_count} 個重點要再練</p>
    {group.xp_award && <XpGain award={group.xp_award} />}
    {readError}
    {(group.cycle.outcome !== "needs_review" || group.cycle.unanswered_count > 0 || unavailable > 0 || (group.cycle.pending_count > 0 && conceptCompleted)) && <small>
      {group.cycle.outcome === "passed" ? "可檢測的重點皆已完成。"
        : group.cycle.outcome === "incomplete" ? "本輪有未作答或未檢測的重點。"
        : group.cycle.pending_count > 0 && conceptCompleted ? "本次練習有要再練的重點，先前的完成紀錄會保留。" : null}
      {(group.cycle.unanswered_count > 0 || unavailable > 0) && ` 未作答 ${group.cycle.unanswered_count} 個重點 · 未檢測 ${group.cycle.unavailable_count} 個重點。`}
    </small>}
    {group.cycle.pending_count > 0 && <p className="result-again">有 {group.cycle.pending_count} 個重點要再練：連續答對 2 道不同的題目就過關，之前的進度都會保留。</p>}
    <div className="assessment-set-actions">
      {group.cycle.active_set_id && group.cycle.active_set_id !== group.set_id
        ? <button className="primary-button" onClick={() => onSetSelected(group.cycle.active_set_id!)}>接續再練</button>
        : group.cycle.can_create_remediation
          ? <button className="primary-button" disabled={busy} onClick={onRemediate}>再練這 {group.cycle.pending_count} 個重點</button>
          : (cycleFinished || conceptCompleted) && !group.cycle.active_set_id && continuation
            ? <button className="primary-button assessment-continue" disabled={busy || continuation.busy} aria-busy={continuation.busy} onClick={() => void continuation.onContinue()}>{continuation.label}</button>
            : null}
      {canPracticeAgain && <button className="secondary-button" disabled={busy || !!continuation?.busy} onClick={onPracticeAgain}>再練一次</button>}
      <button className="secondary-button" onClick={onBackToMap}>回地圖</button>
    </div>
  </section>;
}

export function AssessmentSetPanel({
  apiClient,
  studySessionId,
  materialId,
  selectedSetId,
  initialSet,
  concept,
  view,
  completed,
  conceptCompleted = false,
  onSetSelected,
  onProgressChanged,
  onBackToMap,
  onLeave,
  initialPhase,
  onPhaseChange,
  continuation,
  history,
}: {
  apiClient: StudydyApiClient;
  studySessionId: string;
  materialId: string;
  selectedSetId: string;
  initialSet: ConceptAssessmentSetView;
  concept: Concept;
  view: Pick<KnowledgeStructureView, "knowledge_structure_revision" | "source_resolver" | "concepts">;
  completed: boolean;
  conceptCompleted?: boolean;
  onSetSelected: (id: string) => void;
  onProgressChanged: () => Promise<void>;
  onBackToMap: () => void;
  onLeave: () => void;
  initialPhase: AssessmentPhase;
  onPhaseChange: (phase: AssessmentPhase) => void;
  history?: ReactNode;
  continuation?: { label: string; busy: boolean; onContinue: () => Promise<void> };
}) {
  const [group, setGroup] = useState<ConceptAssessmentSetView | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [starting, setStarting] = useState(false);
  const preparationTitle = useRef<HTMLHeadingElement>(null);
  const [reload, setReload] = useState(0);
  const [selections, setSelections] = useState<Record<string, string>>({});
  const [submissionError, setSubmissionError] = useState<string | null>(null);
  const [justSubmittedSet, setJustSubmittedSet] = useState<string | null>(null);
  const [submissionNeedsRefresh, setSubmissionNeedsRefresh] = useState(false);
  const rejectedSubmission = useRef(false);
  const latestGroup = useRef<ConceptAssessmentSetView | null>(null);
  const submissionIntent = useRef<{
    key: string;
    version: number;
    answers: AssessmentSetAnswer[];
  } | null>(null);
  const actionIntent = useRef<{
    id: string;
    action: AssessmentSetAction;
    key: string;
    version: number;
  } | null>(null);
  const cycleIntent = useRef<{ signature: string; key: string; version: number } | null>(null);
  const againIntent = useRef<{ signature: string; key: string } | null>(null);
  const alive = useRef(true);
  const selected = useRef(selectedSetId);
  selected.current = selectedSetId;
  const scopeKey = `${studySessionId}/${concept.concept_id}/${selectedSetId ?? ""}`;
  const currentScope = useRef(scopeKey);
  currentScope.current = scopeKey;
  // 過期回應不得改變目前觀念或清除其他題組的選取。
  const isCurrent = () => alive.current && currentScope.current === scopeKey;

  const accept = (next: AssessmentSetView) => {
    if (!isCurrent() || (selected.current && next.set_id !== selected.current)) return false;
    if (
      next.knowledge_structure_revision !== view.knowledge_structure_revision ||
      next.target_concept_id !== concept.concept_id
    ) {
      throw new Error("題組與目前觀念不一致，請重新開啟學習紀錄。");
    }
    // 輪詢和操作回應可能先後抵達，保留較新的題組及測驗輪次版本。
    const previous = latestGroup.current;
    if (
      previous?.set_id === next.set_id &&
      (previous.set_version > next.set_version ||
        previous.cycle.set_version > next.cycle.set_version)
    )
      return false;
    latestGroup.current = next;
    if (rejectedSubmission.current || !next.can_complete) {
      submissionIntent.current = null;
      rejectedSubmission.current = false;
      setSubmissionNeedsRefresh(false);
      setSubmissionError(null);
    }
    setGroup(next);
    return true;
  };
  const refresh = async () => {
    if (!group) {
      setReload((value) => value + 1);
      await onProgressChanged();
      return;
    }
    try {
      const next = await apiClient.readAssessmentSet(studySessionId, group.set_id);
      if (accept(next)) {
        setMessage(null);
        return next;
      }
    } catch (error) {
      if (isCurrent()) setMessage(errorMessage(error));
    }
  };

  useEffect(() => {
    let cancelled = false;
    alive.current = true;
    setGroup(null);
    setMessage(null);
    setSelections({});
    setSubmissionError(null);
    submissionIntent.current = null;
    latestGroup.current = null;
    rejectedSubmission.current = false;
    setSubmissionNeedsRefresh(false);
    setBusy(false);
    setStarting(false);
    actionIntent.current = null;
    cycleIntent.current = null;
    againIntent.current = null;
    void (async () => {
      try {
        if (selectedSetId) {
          // 恢復頁面已帶回同一 snapshot 的題組；重新整理題組時仍讀取最新版本。
          const restored = reload === 0 && initialSet?.set_id === selectedSetId
            ? initialSet : await apiClient.readAssessmentSet(studySessionId, selectedSetId);
          if (!cancelled) accept(restored);
        }
      } catch (error) {
        if (!cancelled) setMessage(errorMessage(error));
      }
    })();
    return () => {
      cancelled = true;
      alive.current = false;
    };
  }, [apiClient, studySessionId, selectedSetId, concept.concept_id, reload]);

  useEffect(() => {
    if (!group || group.status !== "preparing") return;
    const id = group.set_id;
    let cancelled = false,
      fetching = false;
    const timer = window.setInterval(async () => {
      if (fetching) return;
      fetching = true;
      try {
        const next = await apiClient.readAssessmentSet(studySessionId, id);
        if (!cancelled) {
          accept(next);
          setMessage(null);
          if (next.status !== "preparing") await onProgressChanged();
        }
      } catch (error) {
        if (!cancelled) setMessage(errorMessage(error));
      } finally {
        fetching = false;
      }
    }, 2000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [apiClient, studySessionId, group?.set_id, group?.status]);

  const phase = starting ? "preparing" : group ? assessmentPhase(group) : initialPhase;
  const answering = phase === "question";
  const presenceError = useAssessmentPresence(apiClient, materialId, group?.set_id ?? null, answering);
  useLayoutEffect(() => {
    onPhaseChange(phase);
  }, [phase, onPhaseChange]);
  useEffect(() => {
    preparationTitle.current?.focus();
  }, [phase]);

  const action = async (kind: AssessmentSetAction) => {
    if (!group || busy) return;
    setBusy(true);
    setStarting(kind === "retry");
    setMessage(null);
    if (actionIntent.current?.id !== group.set_id || actionIntent.current.action !== kind) {
      actionIntent.current = {
        id: group.set_id,
        action: kind,
        key: crypto.randomUUID(),
        version: group.set_version,
      };
    }
    const intent = actionIntent.current;
    try {
      accept(
        await apiClient.changeAssessmentSet(
          studySessionId,
          group.set_id,
          kind,
          intent.version,
          intent.key,
        ),
      );
      actionIntent.current = null;
      await onProgressChanged();
    } catch (error) {
      if (!isCurrent()) return;
      setMessage(errorMessage(error));
      if (error instanceof ApiClientError && error.reasonCode === "ASSESSMENT_SET_CONFLICT") {
        actionIntent.current = null;
        await refresh();
      }
    } finally {
      if (isCurrent()) {
        setBusy(false);
        setStarting(false);
      }
    }
  };

  // 對同一份初篩的補強重用請求識別碼，避免使用者重試時建立第二份題組。
  const startRemediation = async () => {
    if (!group || busy) return;
    const cycle = group.cycle;
    const signature = cycle.diagnostic_set_id;
    if (cycleIntent.current?.signature !== signature) {
      cycleIntent.current = { signature, key: crypto.randomUUID(), version: cycle.set_version };
    }
    const intent = cycleIntent.current;
    setBusy(true);
    setStarting(true);
    setMessage(null);
    try {
      const next = await apiClient.createRemediationSet(
        studySessionId,
        cycle.diagnostic_set_id,
        intent.version,
        intent.key,
      );
      if (!isCurrent()) return;
      cycleIntent.current = null;
      onSetSelected(next.set_id);
    } catch (error) {
      if (!isCurrent()) return;
      setMessage(errorMessage(error));
      if (error instanceof ApiClientError && error.reasonCode === "ASSESSMENT_SET_CONFLICT") {
        cycleIntent.current = null;
        await refresh();
      }
    } finally {
      if (isCurrent()) {
        setBusy(false);
        setStarting(false);
      }
    }
  };

  // 已通過或已完成的概念再開一輪完整檢測，題組準備失敗時也用它換一組新題目；沿用 startRemediation 的做法，同一輪結果頁重試時共用同一把冪等鍵。
  const startAgain = async () => {
    if (!group || busy) return;
    const signature = `again:${group.cycle.diagnostic_set_id}`;
    if (againIntent.current?.signature !== signature) againIntent.current = { signature, key: crypto.randomUUID() };
    const intent = againIntent.current;
    setBusy(true);
    setStarting(true);
    setMessage(null);
    try {
      const next = await apiClient.createAssessmentSet(studySessionId, group.target_concept_id, intent.key);
      if (!isCurrent()) return;
      againIntent.current = null;
      onSetSelected(next.set_id);
    } catch (error) {
      if (!isCurrent()) return;
      setMessage(errorMessage(error));
    } finally {
      if (isCurrent()) {
        setBusy(false);
        setStarting(false);
      }
    }
  };

  const submit = async () => {
    if (!group?.can_complete || busy || submissionNeedsRefresh) return;
    if (!submissionIntent.current) {
      // 第一次交卷固定答案、題組版本及請求識別碼，連線結果不明時可以重送完全相同的交卷。
      const answers = group.items.flatMap(({ assessment, feedback }) =>
        assessment
          ? [
              {
                assessment_revision: assessment.assessment_revision,
                question_id: assessment.question_id,
                selected_option_id:
                  feedback?.selected_option_id ?? selections[assessment.assessment_revision],
              },
            ]
          : [],
      );
      if (answers.some((answer) => !answer.selected_option_id)) {
        setSubmissionError("請先完成所有題目，再一起交卷。");
        return;
      }
      submissionIntent.current = { key: crypto.randomUUID(), version: group.set_version, answers };
    }
    const intent = submissionIntent.current;
    setBusy(true);
    setSubmissionError(null);
    try {
      const submitted = await apiClient.submitAssessmentSet(
        studySessionId,
        group.set_id,
        intent.answers,
        intent.version,
        intent.key,
      );
      if (accept(submitted)) {
        // 整組都答對才播答對音；有答錯時只播一聲柔和提示，不逐題連響。
        const results = submitted.items.flatMap((item) => (item.feedback ? [item.feedback.is_correct] : []));
        if (results.length) playCue(results.every(Boolean) ? "correct" : "incorrect");
        setJustSubmittedSet(submitted.set_id);
      }
      // 交卷已由伺服器同交易解除；補送失敗不能把已保存成績當作交卷失敗。
      void apiClient.setAssessmentPresence(materialId, group.set_id, false).catch(() => undefined);
      submissionIntent.current = null;
      await onProgressChanged();
    } catch (error) {
      if (!isCurrent()) return;
      if (
        error instanceof ApiClientError &&
        error.status === 409 &&
        error.reasonCode === "ASSESSMENT_SET_CONFLICT"
      ) {
        // 明確拒絕後才能換掉舊提交意圖；網路結果未知時仍保留原 key／答案。
        rejectedSubmission.current = true;
        setSubmissionNeedsRefresh(true);
        const updated = await refresh();
        if (!isCurrent()) return;
        if (updated?.can_complete)
          setSubmissionError("題組已同步，答案選取已保留。確認後可再次交卷。");
        else if (!updated) setSubmissionError("尚未讀到最新題組，請先查回交卷結果再繼續。");
        if (updated) await onProgressChanged();
      } else setSubmissionError(errorMessage(error));
    } finally {
      if (isCurrent()) setBusy(false);
    }
  };

  const afterAnswer = async () => {
    await refresh();
    await onProgressChanged();
  };
  const closed = group?.status === "completed";
  const prepared = !!group && group.published_count > 0;
  const isRemediation = group?.kind === "remediation";
  const questions: AssessmentRecordView[] =
    group?.items.flatMap((item) =>
      item.assessment && item.created_at
        ? [{ assessment: item.assessment, feedback: item.feedback, can_submit: item.can_submit }]
        : [],
    ) ?? [];
  const selectedCount = questions.filter(
    (record) => record.feedback || selections[record.assessment.assessment_revision],
  ).length;
  const readError = message && (
    <div className="assessment-error" role="alert">
      <span>{message}</span>
      <button className="text-button" onClick={() => void refresh()}>
        重新讀取題組
      </button>
    </div>
  );
  const waiting = phase === "preparing" || phase === "intervention";
  const progressGroup = starting ? null : group;
  const total = progressGroup?.requested_count ?? 0;
  const ready = progressGroup?.verified_count ?? 0;
  const intervention = phase === "intervention";
  const paper = group && prepared && <AssessmentPaper key={group.set_id} api={apiClient} records={questions} view={view} fresh={justSubmittedSet === group.set_id}
    completed={closed || completed} selections={selections} disabled={busy || !!submissionIntent.current}
    busy={busy} onLeave={onLeave} canSubmit={group.can_complete && !completed && !busy && !submissionNeedsRefresh && selectedCount === questions.length}
    submitLabel={busy ? "正在交卷…" : submissionError ? "重新交卷" : "交卷"}
    onSubmit={() => void submit()} onSelect={(revision, option) => {
      if (!submissionIntent.current) { setSelections(previous => ({ ...previous, [revision]: option })); setSubmissionError(null); }
    }}>
    {submissionError && <div className="assessment-error" role="alert"><span>{submissionError}</span>
      <button className="text-button" type="button" onClick={() => void afterAnswer()}>查回交卷結果</button></div>}
  </AssessmentPaper>;
  const hero = group && closed && <AssessmentResult group={group} conceptCompleted={conceptCompleted} busy={busy} readError={readError} continuation={continuation}
    onSetSelected={onSetSelected} onRemediate={() => void startRemediation()} onPracticeAgain={() => void startAgain()} onBackToMap={onBackToMap} />;
  return (
    <section className="assessment-set-panel" aria-label={`${concept.label}的重點題組`}>
      {answering && !paper && <div className="quiz-top"><QuizLeave onLeave={onLeave} /></div>}
      {answering && presenceError && <p className="form-error" role="status">作答狀態暫時無法同步：{presenceError}</p>}
      {waiting && (
        <header className="surface assessment-set-header is-preparing">
          <div className="preparation-heading">
            <p className="eyebrow">{isRemediation ? "再練重點" : "觀念重點檢測"}</p>
            <h2 ref={preparationTitle} tabIndex={-1}>
              {starting
                ? "正在開始本輪練習…"
                : intervention
                  ? ready > 0
                    ? "部分題目已準備完成"
                    : "這次題目尚未準備完成。"
                  : "正在準備本輪練習"}
            </h2>
          </div>
          {intervention && (
            <p>
              {ready > 0
                ? `目前已準備 ${ready} 題${group?.can_publish_partial ? "，可以先開始練習" : ""}${group?.can_retry ? "，也可以再試著準備其餘題目" : ""}。`
                : "你可以稍後再試，或先查看知識地圖。"}
            </p>
          )}
          {!intervention && <QuestionPreparation ready={ready} total={total} label="準備進度" />}
          {readError}
          {intervention && (
            <div className="assessment-set-actions">
              {group?.can_publish_partial && (
                <button
                  className="primary-button"
                  disabled={busy}
                  onClick={() => void action("publish-partial")}
                >
                  先做已準備的 {ready} 題
                </button>
              )}
              {group?.can_retry && (
                <button
                  className="secondary-button"
                  disabled={busy}
                  onClick={() => void action("retry")}
                >
                  再試一次
                </button>
              )}
              {/* partial_ready 算進行中，後端建立新題組會回 409，所以只有 failed 才提供。 */}
              {group?.status === "failed" && (
                <button className="secondary-button" disabled={busy} onClick={() => void startAgain()}>
                  換一組新題目
                </button>
              )}
            </div>
          )}
          {!intervention && (
            <p className="preparation-note">完成後會自動顯示題目；也可以先離開，稍後再回來。</p>
          )}
          <div className="assessment-set-actions preparation-navigation">
            <button className="text-button" onClick={onBackToMap}>
              <Icon name="arrow-left" size={16} />
              查看知識地圖
            </button>
          </div>
        </header>
      )}
      {!waiting && group && closed && !paper && hero}
      {!waiting && !closed && readError}
      {!waiting && paper && (closed || completed
        ? <div className="result-body"><div className="result-side">{closed && hero}{history}</div><div className="result-review"><h3>逐題看一下</h3>{paper}</div></div>
        : paper)}
    </section>
  );
}
