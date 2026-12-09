import { expect, test } from "@playwright/test";

test("try page previews without Calendar write and rejects missing admin auth", async ({ page }) => {
  let previewCalls = 0;
  let calendarCalls = 0;
  await page.route("**/api/try/preview", async route => { previewCalls += 1; await route.fulfill({ json: { calendar_write: false, source: "rules", evidence: { title: "원문" }, confidence: { title: 0.9 }, missing: ["장소"], normalized: { category: "중계" } } }); });
  await page.route("**/api/try/calendar", async route => { calendarCalls += 1; await route.fulfill({ status: 403, json: { detail: "administrator authentication failed" } }); });
  await page.goto("/try");
  await page.getByRole("button", { name: "정형화 미리보기" }).click();
  await expect(page.getByRole("heading", { name: /정형화 결과/ })).toBeVisible();
  await expect(page.getByText("Calendar write: false")).toBeVisible();
  await page.getByRole("button", { name: "테스트 캘린더에 추가" }).click();
  await expect(page.locator("p[role=alert]")).toContainText("administrator authentication failed");
  expect(previewCalls).toBe(1);
  expect(calendarCalls).toBe(1);
});

test("board shows new events tab and sync marker", async ({ page }) => {
  await page.route("**/api/board/events**", route => route.fulfill({ json: { status: "success", count: 0, total_count: 0, events: [] } }));
  await page.route("**/api/board/new", route => route.fulfill({ json: { events: [{ event_id: "new-1", title: "새 일정", received_at: "2026-12-09T10:00:00Z", source: "캘린더 직접 입력", stage: "분류" }], last_synced_at: "2026-12-09T10:00:00Z" } }));
  await page.goto("/");
  await page.getByRole("button", { name: "새로 들어온 일정" }).click();
  await expect(page.getByRole("region", { name: "새로 들어온 일정" })).toContainText("새 일정");
  await expect(page.getByText(/마지막 동기화/)).toBeVisible();
});
