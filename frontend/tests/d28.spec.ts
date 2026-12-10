import { expect, test } from "@playwright/test";

test("every screen shares one menu that reaches settlement and the queue", async ({ page }) => {
  await page.route("**/api/board/events**", route => route.fulfill({ json: { status: "success", count: 0, total_count: 0, events: [] } }));
  await page.route("**/api/settlement/months", route => route.fulfill({ json: { months: ["2026-10", "2026-11"], overview: [
    { month: "2026-10", status: "closed", event_count: 85, closed_at: "2026-12-10T03:00:00+00:00", reopen_count: 1 },
    { month: "2026-11", status: "draft", event_count: 40, closed_at: null, reopen_count: 0 },
  ] } }));
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "주요 메뉴" });
  for (const label of ["일정 보드", "일정 입력 테스트", "입력 비서", "확인 필요", "정산", "운영 기록", "전체 흐름"]) {
    await expect(nav.getByRole("link", { name: label, exact: true })).toBeVisible();
  }
  await nav.getByRole("link", { name: "정산", exact: true }).click();
  await expect(page).toHaveURL(/\/settlement$/);
  await expect(page.getByText("마감 취소 1회")).toBeVisible();
  await page.getByRole("link", { name: /2026-11/ }).click();
  await expect(page).toHaveURL(/\/settlement\/2026-11$/);
  await expect(page.getByRole("navigation", { name: "주요 메뉴" }).getByRole("link", { name: "정산", exact: true })).toHaveAttribute("aria-current", "page");
});

test("supplement links do not show the admin menu", async ({ page }) => {
  await page.route("**/api/supplement/tok-1", route => route.fulfill({ json: { status: "pending", stage: "intake", event: { title: "공연", date: {} }, raw_text: null, parsed: null, approval: null } }));
  await page.goto("/supplement/tok-1");
  await expect(page.getByRole("heading", { name: "일정 보완 입력" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "주요 메뉴" })).toHaveCount(0);
});

test("queue shows why an item waits and approves it with the admin password", async ({ page }) => {
  let status = "pending";
  let sentPassword = "";
  await page.route("**/api/confirmation-queue?scope=*", route => route.fulfill({ json: { status: "success", count: 1, items: status === "pending" ? [{
    id: "q-1", event_id: "e-1", event_title: "크리스마스콘서트-추", event_start: "2026-12-23T00:00:00", status, reason: "보완 입력 승인 대기", source: "보완 링크",
    approval_route: "manual", approval_reasons: ["위치 칸(인원·금액) 변경"], input_original: "소연 30만",
    change_plan: { location: { before: "추(TD)", after: "소연(30)" } }, inputter: "보완 입력자", created_at: "2026-12-10T02:00:00+00:00",
  }] : [] } }));
  await page.route("**/api/confirmation-queue/q-1/approve", async route => {
    sentPassword = JSON.parse(route.request().postData() ?? "{}").admin_password;
    status = "written";
    await route.fulfill({ json: { status: "written", queue_id: "q-1", version_number: 3 } });
  });
  await page.goto("/queue");
  await expect(page.getByRole("heading", { name: "확인 필요" })).toBeVisible();
  await expect(page.getByText("위치 칸(인원·금액) 변경")).toBeVisible();
  await expect(page.getByLabel("위치 칸 변경 후")).toHaveText("소연(30)");
  await page.getByRole("button", { name: "승인하고 캘린더 반영" }).click();
  await expect(page.locator(".notice.error")).toContainText("관리자 비밀번호를 먼저 입력하세요");
  await page.getByLabel("관리자 비밀번호").fill("admin-secret");
  await page.getByRole("button", { name: "승인하고 캘린더 반영" }).click();
  await expect(page.locator(".notice.success")).toContainText("버전 v3");
  expect(sentPassword).toBe("admin-secret");
});

test("a closed month can be reopened by an administrator with a reason", async ({ page }) => {
  let closed = true;
  let body: Record<string, string> = {};
  await page.route("**/api/settlement/auth", route => route.fulfill({ json: { status: "authenticated" } }));
  await page.route("**/api/settlement/months", route => route.fulfill({ json: { months: ["2026-11"] } }));
  await page.route("**/api/settlement/2026-11", route => {
    if (route.request().resourceType() === "document") return route.continue();
    return route.fulfill({ json: closed
      ? { period_month: "2026-11", status: "closed", snapshot: { by_person: { "선겸": 120 }, total_amount_manwon: 120, lines: [] }, close_history: [] }
      : { period_month: "2026-11", status: "review", snapshot: { by_person: { "선겸": 120 }, total_amount_manwon: 120, lines: [] }, close_history: [{ closed_at: "2026-12-10T03:00:00", reopened_at: "2026-12-10T04:00:00", reopened_by: "관리자", reason: "확인 필요 정리", total_amount_manwon: 120 }] } });
  });
  await page.route("**/api/settlement/2026-11/reopen", async route => {
    body = JSON.parse(route.request().postData() ?? "{}");
    closed = false;
    await route.fulfill({ json: { status: "review", period_month: "2026-11", reopen_count: 1 } });
  });
  await page.goto("/settlement/2026-11");
  await page.getByLabel("정산 담당자 비밀번호 (관리자 비밀번호 아님)").fill("server-only-secret");
  await page.getByRole("button", { name: "인증하고 조회" }).click();
  await expect(page.getByText("마감 완료")).toBeVisible();
  await page.getByLabel("관리자 비밀번호").fill("admin-secret");
  await page.getByLabel("취소 사유").fill("확인 필요 정리");
  await page.getByRole("button", { name: "마감 취소" }).click();
  await expect(page.getByRole("status").filter({ hasText: "마감 취소됨 · 검토 중" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "마감 이력 1회 취소" })).toBeVisible();
  await expect(page.getByRole("button", { name: "월 마감" })).toBeVisible();
  expect(body).toEqual({ admin_password: "admin-secret", reason: "확인 필요 정리" });
});

test("all shared-menu screens fit narrow mobile widths without horizontal scrolling", async ({ page }) => {
  await page.route("**/api/board/events**", route => route.fulfill({ json: { status: "success", count: 0, total_count: 0, events: [] } }));
  await page.route("**/api/settlement/months", route => route.fulfill({ json: { months: ["2026-11"] } }));
  const consoleErrors: string[] = [];
  page.on("console", message => { if (message.type() === "error") consoleErrors.push(`${message.text()} @ ${message.location().url}`); });
  for (const width of [320, 390]) {
    await page.setViewportSize({ width, height: 800 });
    for (const path of ["/", "/about", "/queue", "/ops", "/settlement", "/try", "/assistant"]) {
      await page.goto(path);
      await expect.poll(async () => {
        const metrics = await page.evaluate(() => ({ fits: document.documentElement.scrollWidth <= document.documentElement.clientWidth, scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth }));
        if (!metrics.fits) console.log(`mobile overflow ${path} ${width}px: ${metrics.scrollWidth}/${metrics.clientWidth}`);
        return metrics.fits;
      }).toBe(true);
      await expect(page.locator("nav[aria-label='주요 메뉴']")).toBeVisible();
    }
  }
  expect(consoleErrors).toEqual([]);
});
