/**
 * 依路由分派登入後的功能頁。
 *
 * 主要內容：全站和教材子頁分流、延後載入較大的頁面、對應頁型的讀取佔位。
 * 關係：由 App 傳入 API 和路由，組合教材流程及各功能頁。
 * 流程位置：登入後路由 → 功能頁選擇 → 頁面內容。
 */

import { lazy, Suspense, useEffect, useRef } from "react";
import type { ResearchDraft } from "../material-tools/research/research";
import type { StudydyApiClient } from "../../api/client";
import type { AppRoute } from "../../app/routes";
import { PageSkeleton, type SkeletonVariant } from "../../ui/Skeleton";
import "../knowledge-map/styles.css";
import { AchievementsPage } from "../achievements/AchievementsPage";
import { ProfilePage } from "../profile/ProfilePage";
import { Dashboard } from "../dashboard/Dashboard";
import { MaterialContent } from "./MaterialContent";
import { MaterialLibrary } from "./MaterialLibrary";
import { RunView } from "./RunView";
import { SourceView } from "./SourceView";
import { UploadView } from "./UploadView";
import { MaterialSettings } from "./MaterialSettings";
import { MaterialEntry } from "./MaterialEntry";
import { NotFoundView } from "../../ui/NotFoundView";
import { CardSetLibrary } from "../concept-cards/CardSetLibrary";
import { PodcastLibrary } from "../podcasts/PodcastLibrary";
import "../podcasts/styles.css";
import "../concept-cards/styles.css";
import "./styles.css";

// 首頁、教材庫、教材分頁與上傳／轉換／分析進度頁直接載入（輪詢中的頁面不經 Suspense 切換）；
// 其餘頁面與知識地圖拆成獨立 chunk，首次開啟較輕，畫面空閒後再預先載入，之後切換頁面不必等下載。
const routeModules = {
  knowledgeMap: () => import("../knowledge-map/KnowledgeMapPage"),
  studySession: () => import("../study-session/StudySessionPage"),
  topic: () => import("../topics/TopicPage"),
  cardSet: () => import("../concept-cards/CardSetPage"),
  cardReview: () => import("../concept-cards/CardReviewPage"),
  createCardSet: () => import("../concept-cards/CreateCardSet"),
  podcast: () => import("../podcasts/PodcastPage"),
  createContent: () => import("./CreateStudyContent"),
};
const KnowledgeMap = lazy(routeModules.knowledgeMap);
const StudySessionPage = lazy(() => routeModules.studySession().then((m) => ({ default: m.StudySessionPage })));
const TopicPage = lazy(() => routeModules.topic().then((m) => ({ default: m.TopicPage })));
const CardSetPage = lazy(() => routeModules.cardSet().then((m) => ({ default: m.CardSetPage })));
const CardReviewPage = lazy(() => routeModules.cardReview().then((m) => ({ default: m.CardReviewPage })));
const CreateCardSet = lazy(() => routeModules.createCardSet().then((m) => ({ default: m.CreateCardSet })));
const PodcastPage = lazy(() => routeModules.podcast().then((m) => ({ default: m.PodcastPage })));
const CreateStudyContent = lazy(() => routeModules.createContent().then((m) => ({ default: m.CreateStudyContent })));

function prefetchRoutes() {
  for (const load of Object.values(routeModules)) void load().catch(() => undefined);
}

function routeSkeleton(route: AppRoute): SkeletonVariant {
  if (route.name === "knowledge-map") return "map";
  if (route.name === "card-set" || route.name === "card-review") return "deck";
  if (route.name === "podcast") return "media";
  return "page";
}

function MaterialFlowBody({
  apiClient,
  route,
  learnerId,
  researchDraft,
  onResearchDraftChange,
  onLogout,
}: {
  apiClient: StudydyApiClient;
  route: AppRoute;
  learnerId: string;
  onLogout: () => void;
  researchDraft?: ResearchDraft;
  onResearchDraftChange: (draft: ResearchDraft) => void;
}) {
  if (route.name === "not-found") return <NotFoundView />;
  if (route.name === "material-settings") return <MaterialSettings key={route.materialId} apiClient={apiClient} materialId={route.materialId} />;
  if (route.name === "material") return <MaterialEntry key={route.materialId} apiClient={apiClient} materialId={route.materialId} />;
  if (route.name === "topic" && route.materialId) return <MaterialContent key={route.materialId} apiClient={apiClient} learnerId={learnerId} materialId={route.materialId} kind="research"><TopicPage key={route.topicId} api={apiClient} topicId={route.topicId} embedded/></MaterialContent>;
  if (route.name === "topics" || route.name === "topic") return <TopicPage key={route.name === "topic" ? route.topicId : "new"} api={apiClient} topicId={route.name === "topic" ? route.topicId : undefined}/>;
  if ("materialId" in route && route.materialId && ["podcast", "podcast-create", "card-set", "card-set-edit", "card-set-create", "card-review"].includes(route.name)) {
    const kind = route.name.startsWith("podcast") ? "podcasts" : "concept-cards";
    const content = route.name === "podcast" ? <PodcastPage key={route.podcastId} apiClient={apiClient} podcastId={route.podcastId} materialId={route.materialId} learnerId={learnerId} />
      : route.name === "card-set" ? <CardSetPage key={route.cardSetId} apiClient={apiClient} cardSetId={route.cardSetId} materialId={route.materialId} />
      : route.name === "card-review" ? <CardReviewPage key={route.cardSetId ?? "material"} apiClient={apiClient} cardSetId={route.cardSetId} materialId={route.materialId} />
      : route.name === "card-set-edit" ? <CreateCardSet key={`edit/${route.cardSetId}`} apiClient={apiClient} route={route} />
      : route.name === "podcast-create" || route.name === "card-set-create" ? <CreateStudyContent apiClient={apiClient} route={route} /> : null;
    return <MaterialContent key={route.materialId} apiClient={apiClient} learnerId={learnerId} materialId={route.materialId} kind={kind}>{content}</MaterialContent>;
  }
  if (route.name === "research") return <MaterialContent key={route.materialId} apiClient={apiClient} learnerId={learnerId} materialId={route.materialId} kind="research" researchId={route.researchId} researchDraft={researchDraft} onResearchDraftChange={onResearchDraftChange} />;
  if (route.name === "material-content") return <MaterialContent key={route.materialId} apiClient={apiClient} learnerId={learnerId} materialId={route.materialId} kind={route.kind} researchDraft={researchDraft} onResearchDraftChange={onResearchDraftChange} />;
  if (route.name === "podcasts") return <PodcastLibrary apiClient={apiClient} learnerId={learnerId} />;
  if (route.name === "podcast-new" || route.name === "podcast-create" || route.name === "card-set-new" || route.name === "card-set-create") return <CreateStudyContent apiClient={apiClient} route={route} />;
  if (route.name === "podcast") return <PodcastPage key={route.podcastId} apiClient={apiClient} podcastId={route.podcastId} materialId={route.materialId} learnerId={learnerId} />;
  if (route.name === "home") return <Dashboard apiClient={apiClient} />;
  if (route.name === "profile") return <ProfilePage apiClient={apiClient} onLogout={onLogout} />;
  if (route.name === "achievements") return <AchievementsPage apiClient={apiClient} />;
  if (route.name === "concept-cards") return <CardSetLibrary apiClient={apiClient} />;
  if (route.name === "card-review") return <CardReviewPage key={route.cardSetId ?? "all"} apiClient={apiClient} cardSetId={route.cardSetId} />;

  if (route.name === "card-set-edit") return <CreateCardSet key={`edit/${route.cardSetId}`} apiClient={apiClient} route={route} />;
  if (route.name === "card-set") return <CardSetPage key={route.cardSetId} apiClient={apiClient} cardSetId={route.cardSetId} materialId={route.materialId} />;
  if (route.name === "materials") return <MaterialLibrary key="library" apiClient={apiClient} />;
  if (route.name === "upload") return <UploadView apiClient={apiClient} />;
  if (route.name === "material-source-upload") return <UploadView key={route.materialId} apiClient={apiClient} materialId={route.materialId} />;
  if (route.name === "material-sources")
    return (
      <SourceView key={route.materialId} apiClient={apiClient} materialId={route.materialId} />
    );
  if (route.name === "material-run")
    return <RunView key={route.runId} apiClient={apiClient} route={route} />;
  if (route.name === "knowledge-map" || route.name === "material-progress")
    return (
      <KnowledgeMap
        key={`${route.materialId}/${route.runId}/${route.structureRevision}`}
        apiClient={apiClient}
        route={route}
      />
    );
  return (
    <StudySessionPage
      key={`${route.materialId}/${route.runId}/${route.structureRevision}/${route.studySessionId}`}
      apiClient={apiClient}
      route={route}
    />
  );
}

export function MaterialFlow(props: {apiClient:StudydyApiClient;route:AppRoute;learnerId:string;onLogout:()=>void}) {
 const materialId = "materialId" in props.route ? props.route.materialId : undefined;
 const researchDrafts = useRef(new Map<string, ResearchDraft>());
 const researchDraft = materialId ? researchDrafts.current.get(materialId) : undefined;
 const onResearchDraftChange = (draft: ResearchDraft) => { if (materialId) researchDrafts.current.set(materialId, draft); };
 useEffect(() => {
  const idle = window.requestIdleCallback ?? ((callback: () => void) => window.setTimeout(callback, 1500));
  const cancel = window.cancelIdleCallback ?? window.clearTimeout;
  const handle = idle(prefetchRoutes, { timeout: 4000 });
  return () => cancel(handle);
 }, []);
 return <Suspense fallback={<PageSkeleton variant={routeSkeleton(props.route)} label="正在載入頁面" />}>
  <MaterialFlowBody {...props} researchDraft={researchDraft} onResearchDraftChange={onResearchDraftChange}/>
 </Suspense>;
}
