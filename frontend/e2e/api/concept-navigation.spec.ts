import { expect, test, type Page } from "@playwright/test";

test.skip(
  process.env.STUDYDY_E2E_CONCEPT_NAVIGATION !== "true",
  "Requires isolated concept navigation fixture",
);
const navigationData = JSON.parse(process.env.STUDYDY_E2E_NAVIGATION_DATA ?? "{}");
const origin = process.env.STUDYDY_E2E_BASE_URL ?? "http://127.0.0.1:4390";
const mapPath = `/materials/${navigationData.material}/runs/${navigationData.run}/knowledge-structures/${encodeURIComponent(navigationData.revision)}`;
const studyPath = `${mapPath}/study-sessions/${navigationData.session}`;

async function openConcept(page: Page, label: string) {
  await page.getByRole("button", { name: "學習導覽", exact: true }).click();
  await page
    .getByRole("navigation", { name: "學習導覽", exact: true })
    .getByRole("button")
    .filter({ has: page.getByText(label, { exact: true }) })
    .click();
  await expect(page.getByRole("dialog", { name: "概念詳情", exact: true })).toBeVisible();
}

test("unfinished A does not block B and switching back resumes A", async ({ page }) => {
  await page.setViewportSize({ width: 1536, height: 900 });
  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill("learner_test@example.com");
  await page.getByLabel("密碼", { exact: true }).fill("Synthetic test password 42");
  await page.getByRole("button", { name: "登入", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "歡迎回來！今天想探索哪座島？", level: 1, exact: true }),
  ).toBeVisible();
  await page.goto(studyPath);
  await page.getByRole("button", { name: "開始學習", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: "已準備 0 / 1 題" })).toBeVisible();
  const firstSetUrl = page.url();
  const firstSetId = firstSetUrl.split("/").at(-1)!;

  await page
    .getByRole("navigation", { name: "教材導覽" })
    .getByRole("link", { name: "知識地圖", exact: true })
    .click();
  await openConcept(page, "Other topic");
  const assessmentSetsPath = `/v1/study-sessions/${navigationData.session}/assessment-sets`;
  // 另一視窗剛建立相同觀念的題組：接續它，而不是重建或停在衝突提示。
  const createSecondSetResponse = await page.request.post(assessmentSetsPath, {
    headers: { Origin: origin, "Idempotency-Key": "another-window" },
    data: { schema: "assessment-set-create/v1", target_concept_id: navigationData.second },
  });
  expect(createSecondSetResponse.status()).toBe(202);
  const secondSetId = (await createSecondSetResponse.json()).set_id;
  await page
    .getByRole("region", { name: "學習入口" })
    .getByRole("button", { name: "開始挑戰", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Other topic", level: 1, exact: true }),
  ).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`/assessment-sets/${secondSetId}$`));
  const pendingSetResponse = await page.request.get(`${assessmentSetsPath}/${firstSetId}`);
  const pendingSet = await pendingSetResponse.json();
  expect(pendingSet.status).toBe("preparing");

  const workspace = await (await page.request.get(
    `/v1/materials/${navigationData.material}/knowledge-structures/${encodeURIComponent(navigationData.revision)}/study-sessions/${navigationData.session}/workspace?run_id=${navigationData.run}`,
  )).json();
  const activeSets = workspace.assessment_sets.filter((set: { status: string }) =>
    ["preparing", "partial_ready", "ready", "in_progress"].includes(set.status),
  );
  expect(new Set(activeSets.map((set: { set_id: string }) => set.set_id))).toEqual(new Set([firstSetId, secondSetId]));

  await page.request.post("/v1/__test/navigation/release", { headers: { Origin: origin } });
  await expect(page.locator(".assessment-set-item")).toHaveCount(1);
  const readySetResponse = await page.request.get(`${assessmentSetsPath}/${firstSetId}`);
  const readySet = await readySetResponse.json();
  expect(readySet.status).toBe("ready");
  await page.getByRole("radio", { name: /EXTERNAL/ }).check();
  await page.getByRole("button", { name: "交卷", exact: true }).click();
  await expect(
    page.getByText("可檢測的重點皆已完成。", { exact: true }),
  ).toBeVisible();
  const unansweredSetResponse = await page.request.get(`${assessmentSetsPath}/${firstSetId}`);
  const unansweredSet = await unansweredSetResponse.json();
  expect(unansweredSet.answered_count).toBe(0);

  await page.getByRole("button", { name: "繼續下一個概念", exact: true }).click();
  await expect(page).toHaveURL(firstSetUrl);
  await expect(page.getByRole("radio", { name: /\bcode0\b/ })).toBeEnabled();
  const resumedSetResponse = await page.request.get(`${assessmentSetsPath}/${firstSetId}`);
  const resumedSet = await resumedSetResponse.json();
  expect(resumedSet.assessment_revisions).toEqual(readySet.assessment_revisions);
  expect(resumedSet.answered_count).toBe(0);
  await expect(page.getByText("題組狀態已更新，請重新讀取後繼續。", { exact: true })).toHaveCount(
    0,
  );
});
