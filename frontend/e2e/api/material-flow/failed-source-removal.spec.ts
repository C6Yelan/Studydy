/**
 * 驗證初次匯入時移除失敗來源的流程。
 *
 * 涵蓋情境：移除失敗檔案、重整後上傳替換檔、確認來源並發布教材。
 * 測試環境：使用隔離的真 API 和測試資料。
 */

import { expect, test } from '@playwright/test';
import { loginToApi } from "../../fixtures/api-login";
import { readFileSync } from 'node:fs';

test.skip(!process.env.STUDYDY_E2E_REMOVAL_MATERIAL, 'Requires isolated failed-analysis fixture');

test('remove failed initial source, refresh, upload a replacement and publish', async ({ page }) => {
  await loginToApi(page, "/login");
  const material = process.env.STUDYDY_E2E_REMOVAL_MATERIAL!;
  await page.goto(`/materials/${material}/sources`);
  const before = await (await page.request.get(`/v1/materials/${material}`)).json();
  const oldRun = before.latest_attempt.run_id;
  const initialSource = page.getByRole('listitem', { name: 'Initial.pdf', exact: true });
  await initialSource.getByRole('button', { name: '移除', exact: true }).click();
  await expect(initialSource).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole('button', { name: '新增來源', exact: true })).toBeVisible();
  await expect(initialSource).toHaveCount(0);
  await page.getByRole('button',{name:'新增來源',exact:true}).click();
  const picker = page.getByLabel('選擇新增教材', { exact: true });
  await expect(picker).toBeEnabled();
  await picker.setInputFiles({
    name: 'Recovery.pdf', mimeType: 'application/pdf',
    buffer: readFileSync(process.env.STUDYDY_E2E_REMOVAL_PDF!),
  });
  await page.getByRole('button', { name: '上傳並確認來源', exact: true }).click();
  const start = page.getByRole('button', { name: '開始分析教材', exact: true });
  await expect(start).toBeEnabled({ timeout: 20000 });
  await start.click();
  await expect(page.getByRole('heading', { name: '教材整理完成', exact: true })).toBeVisible({ timeout: 20000 });
  const after = await (await page.request.get(`/v1/materials/${material}/sources`)).json();
  expect(after.sources).toHaveLength(1);
  expect(after.sources[0].original_name).toBe('Recovery.pdf');
  expect(after.sources[0].included).toBe(true);
  const old = await (await page.request.get(`/v1/material-processing-runs/${oldRun}`)).json();
  expect(old.status).toBe('failed');
  await page.getByRole('button', { name: '開啟知識地圖，從第 1 站出發', exact: true }).click();
  await expect(page).toHaveURL(/\/knowledge-structures\//);
  await expect(page.locator('.react-flow__node').first()).toBeVisible();
});
