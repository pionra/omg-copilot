import { expect, test } from "@playwright/test";

const events = [{ event_id: "fixture-1", title: "대표 중계-추", date: "2025-01-02", category: "중계", status: "확정", source: { event_id: "fixture-1", title: "대표 중계-추", date: "2025-01-02" }, summary: { pm: "추" } }];

test("schedule board renders, switches view, filters and has no console errors", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
  await page.route("**/board/events**", route => {
    const url = new URL(route.request().url());
    const empty = url.searchParams.get("category") === "음향" || url.searchParams.get("status") === "예정";
    return route.fulfill({ json: empty ? { status: "success", count: 0, total_count: events.length, events: [] } : { status: "success", count: events.length, total_count: events.length, events } });
  });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "일정 보드" })).toBeVisible();
  await expect(page.locator("h2", { hasText: "대표 중계-추" })).toBeVisible();
  await page.getByRole("button", { name: "이벤트별 보기" }).click();
  await expect(page.getByText("원문 추적", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "음향" }).click();
  await expect(page.getByRole("status")).toContainText("선택한 조건");
  await page.getByRole("button", { name: "예정", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("선택한 조건");
  await expect(page.getByText("보완 요청 · 예정")).toBeVisible();
  expect(errors).toEqual([]);
});
