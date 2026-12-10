import { expect, test } from "@playwright/test";

const events = [{ event_id: "fixture-1", title: "대표 중계-추", date: "2025-01-02", category: "중계", status: "확정", source: { event_id: "fixture-1", title: "대표 중계-추", date: "2025-01-02" }, summary: { pm: "추" } }];
const detail = { source: { event_id: "fixture-1", title: "대표 중계-추", date: { date: "2025-01-02" }, location: "서울", description: "원문 설명" }, raw: { id: "fixture-1", summary: "대표 중계-추", location: "서울" }, normalized: { category: "중계", status: "확정", pm: "추", missing: [], flags: [] }, summary: { status: "확정", category: "중계", missing: [], flags: [] } };
const detailWithStructuredMissing = { ...detail, source: { ...detail.source, event_id: "structured-missing", title: "디테이크미팅-추,배" }, summary: { status: "보완 요청", category: "중계", missing: [{ stage: "M3", item: "근무시간", owner: "추" }, { stage: "M4", item: "단가", owner: "배" }], flags: [] } };
const normalizedDetail = { ...detail, source: { ...detail.source, event_id: "normalized", title: "정형화 일정" }, normalized: { category: "중계", status: "확정", pm: "추", venue: "서울", evidence: { venue: { value: "서울", evidence: "원문 위치", confidence: 0.9, source: "rules" } }, confidence: { venue: 0.9 }, missing: [], flags: [], checks: [] }, summary: { status: "확정", category: "중계", missing: [], checks: [], flags: [], classification_source: "rules" } };
const boardWithChecks = { ...events[0], summary: { pm: "추", checks: [{ field: "venue", reason: "low_confidence", detail: "신뢰도 0.60", evidence: "원문 위치" }], classification_source: "rules" } };

function boardRoute(page: import("@playwright/test").Page) {
  return page.route("**/board/events**", async route => {
    const url = new URL(route.request().url());
    if (url.pathname.includes("/normalize")) return route.fallback();
    const empty = url.searchParams.get("category") === "음향" || url.searchParams.get("status") === "예정";
    return route.fulfill({ json: empty ? { status: "success", count: 0, total_count: events.length, events: [] } : { status: "success", count: events.length, total_count: events.length, events } });
  });
}

test("schedule board renders, switches view, filters and has no console errors", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
  await boardRoute(page);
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

test("opens detail, returns to board, and shows typed not-found guidance", async ({ page }) => {
  await boardRoute(page);
  await page.route("**/board/events/fixture-1", route => route.fulfill({ json: detail }));
  await page.route("**/board/events/missing", route => route.fulfill({ status: 404, json: { detail: "event not found", event_id: "missing" } }));
  await page.goto("/");
  await page.locator(".event-card").click();
  await expect(page.getByRole("heading", { name: "대표 중계-추" })).toBeVisible();
  await expect(page.getByRole("button", { name: "JSON 보기" })).toBeVisible();
  await expect(page.getByText("원문 설명", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: /일정 보드로 돌아가기/ }).click();
  await expect(page.getByRole("heading", { name: "일정 보드" })).toBeVisible();
  await page.evaluate(() => { window.history.pushState({}, "", "/events/missing"); window.dispatchEvent(new PopStateEvent("popstate")); });
  await expect(page.locator(".notice[role=alert]")).toContainText("이벤트를 찾을 수 없습니다: missing");
});

test("renders structured missing entries in the fixture event detail without console errors", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
  await page.route("**/board/events/structured-missing", route => route.fulfill({ json: detailWithStructuredMissing }));
  await page.route("**/agent-runs?event_id=structured-missing", route => route.fulfill({ json: { runs: [] } }));
  await page.goto("/events/structured-missing");
  await expect(page.getByRole("heading", { name: "디테이크미팅-추,배" })).toBeVisible();
  await expect(page.getByText("검수 · 보완 필요 2건", { exact: true })).toBeVisible();
  await expect(page.getByText("M3 · 근무시간 · 추", { exact: true })).toBeVisible();
  await expect(page.getByText("M4 · 단가 · 배", { exact: true })).toBeVisible();
  expect(errors).toEqual([]);
});

test("keeps a direct not-found route from being replaced by an initial board load", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", message => {
    if (message.type() === "error" && !message.text().startsWith("Failed to load resource:")) errors.push(message.text());
  });
  await page.route("**/board/events", async route => {
    await new Promise(resolve => setTimeout(resolve, 250));
    await route.fulfill({ json: { status: "success", count: 0, total_count: 0, events: [] } });
  });
  await page.route("**/board/events/not-a-real-event", route => route.fulfill({ status: 404, json: { detail: "event not found", event_id: "not-a-real-event" } }));
  await page.goto("/events/not-a-real-event");
  await expect(page.locator(".notice[role=alert]")).toHaveText("이벤트를 찾을 수 없습니다: not-a-real-event");
  expect(errors).toEqual([]);
});

test("formats an all-day date range through the same-origin API rewrite", async ({ page }) => {
  const errors: string[] = [];
  const requests: string[] = [];
  page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
  page.on("request", request => { if (request.url().includes("range-event")) requests.push(request.url()); });
  await page.route("**/api/board/events/range-event", route => route.fulfill({ json: { ...detail, source: { ...detail.source, event_id: "range-event", date: { date: "2026-10-02" }, end: { date: "2026-10-05" } } } }));
  await page.route("**/agent-runs?event_id=range-event", route => route.fulfill({ json: { runs: [] } }));
  await page.goto("/events/range-event");
  await expect(page.getByText("2026-10-02(금) ~ 10-04(일)", { exact: true })).toBeVisible();
  expect(requests.some(url => new URL(url).pathname === "/api/board/events/range-event")).toBe(true);
  expect(errors).toEqual([]);
});

test("renders structured evidence after normalization and board checks", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
  await page.route("**/board/events**", route => route.fulfill({ json: { status: "success", count: 1, total_count: 1, events: [{ ...boardWithChecks, event_id: "normalized", title: "정형화 일정" }] } }));
  await page.route("**/board/events/normalized", route => route.fulfill({ json: normalizedDetail }));
  await page.route("**/agent-runs?event_id=normalized", route => route.fulfill({ json: { runs: [] } }));
  await page.goto("/");
  await expect(page.getByText("확인 필요: venue · low_confidence · 신뢰도 0.60 · 원문 위치", { exact: true })).toBeVisible();
  await page.screenshot({ path: "../docs/review/d26-captures/board-checks-after-fix.png", fullPage: true });
  await page.locator(".event-card").click();
  await expect(page.getByRole("heading", { name: "정형화 일정" })).toBeVisible();
  await expect(page.getByText("원문 위치", { exact: true })).toBeVisible();
  await expect(page.getByText("장소", { exact: true })).toBeVisible();
  await expect(page.locator(".normalized-grid")).not.toContainText("pm");
  await expect(page.locator(".normalized-grid")).not.toContainText("category");
  await page.screenshot({ path: "test-results/normalized-detail-after-fix.png", fullPage: true });
  expect(errors).toEqual([]);
});
