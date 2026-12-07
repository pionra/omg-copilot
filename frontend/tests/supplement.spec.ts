import { expect, test } from "@playwright/test";

test("supplement page previews raw text then approves it", async ({ page }) => {
  const token = "demo-token";
  let status = "pending";
  let rawText: string | null = null;
  await page.route(`**/supplement/${token}`, route => {
    if (route.request().resourceType() === "document") return route.continue();
    return route.fulfill({ json: { status, stage: "operations", event: { title: "대표 중계-추", date: "2025-01-02" }, raw_text: rawText, parsed: rawText ? { location: "서울 상암" } : null, approval: status === "approved" ? { approved: true } : null } });
  });
  await page.route(`**/supplement/${token}/preview`, async route => { const payload = JSON.parse(route.request().postData() ?? "{}"); rawText = payload.raw_text; status = "responded"; await route.fulfill({ json: { status: "preview", raw_text: rawText, parsed: { location: "서울 상암" } } }); });
  await page.route(`**/supplement/${token}/approve`, async route => { status = "pending_approval"; await route.fulfill({ json: { status, raw_text: rawText, parsed: { location: "서울 상암" }, approval: null, calendar_writeback: false } }); });
  await page.goto(`/supplement/${token}`);
  await expect(page.getByRole("heading", { name: "일정 보완 입력" })).toBeVisible();
  await page.getByLabel("보완 내용").fill("장소: 서울 상암");
  await page.getByRole("button", { name: "파싱 미리보기" }).click();
  await expect(page.getByRole("heading", { name: "파싱 미리보기" })).toBeVisible();
  await page.getByRole("button", { name: "승인" }).click();
  await expect(page.getByText("관리자 확인 후 캘린더에 반영됩니다")).toBeVisible();
  await expect(page.getByText("관리자 확인 필요")).toBeVisible();
});
