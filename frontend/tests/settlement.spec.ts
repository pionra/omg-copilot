import { expect, test } from "@playwright/test";

test("settlement route protects access, shows empty state, and closes a month", async ({ page }) => {
  await page.route("**/api/settlement/auth", route => route.fulfill({ json: { status: "authenticated" } }));
  await page.route("**/api/settlement/months", route => route.fulfill({ json: { months: ["2026-10", "2026-11", "2026-12"] } }));
  let closed = false;
  await page.route("**/api/settlement/2026-11", route => {
    if (route.request().resourceType() === "document") return route.continue();
    return route.fulfill({ json: closed ? {
      period_month: "2026-11", status: "closed", snapshot: { by_person: { "선겸": 120 }, total_amount_manwon: 120, tax_manwon: 0, tax_calculated: false, lines: [{ person: "선겸", event_id: "evt-1", amount_manwon: 120, kind: "freelance_labor" }]
    } } : { period_month: "2026-11", status: "draft", snapshot: null } });
  });
  await page.route("**/api/settlement/2026-11/close", route => { closed = true; return route.fulfill({ json: { status: "closed", snapshot: { by_person: { "선겸": 120 }, total_amount_manwon: 120, tax_manwon: 0, tax_calculated: false, lines: [{ person: "선겸", event_id: "evt-1", amount_manwon: 120, kind: "freelance_labor" }] } } }); });

  await page.goto("/settlement/2026-11");
  await expect(page.getByRole("heading", { name: "월 정산" })).toBeVisible();
  await expect(page.getByLabel("정산 담당자 비밀번호 (관리자 비밀번호 아님)")).toBeVisible();
  await page.getByLabel("정산 담당자 비밀번호 (관리자 비밀번호 아님)").fill("server-only-secret");
  await page.getByRole("button", { name: "인증하고 조회" }).click();
  await expect(page.getByText("아직 마감되지 않은 월입니다")).toBeVisible();
  await page.getByRole("button", { name: "월 마감" }).click();
  await expect(page.getByText("마감 완료").first()).toBeVisible();
  await expect(page.getByText("선겸").first()).toBeVisible();
  await expect(page.getByText("세금 미계산", { exact: true })).toBeVisible();
  await expect(page.locator("#settlement-month option")).toHaveText(["2026-10", "2026-11", "2026-12"]);
});

test("settlement route renders an API error state", async ({ page }) => {
  await page.route("**/api/settlement/auth", route => route.fulfill({ status: 503, json: { detail: "settlement authentication unavailable" } }));
  await page.route("**/api/settlement/months", route => route.fulfill({ json: { months: ["2026-10", "2026-11", "2026-12"] } }));
  await page.goto("/settlement/2026-11");
  await page.getByLabel("정산 담당자 비밀번호 (관리자 비밀번호 아님)").fill("anything");
  await page.getByRole("button", { name: "인증하고 조회" }).click();
  await expect(page.getByText("정산 인증을 사용할 수 없습니다. 서버 설정을 확인해 주세요.")).toBeVisible();
});

test("settlement month options come from the running backend", async ({ page }) => {
  const consoleErrors: string[] = [];
  page.on("console", message => { if (message.type() === "error") consoleErrors.push(message.text()); });
  await page.route("**/api/settlement/auth", route => route.fulfill({ json: { status: "authenticated" } }));
  await page.route("**/api/settlement/2026-12", route => route.fulfill({ json: { period_month: "2026-12", status: "draft", snapshot: null } }));

  await page.goto("/settlement/2026-12");
  await page.getByLabel("정산 담당자 비밀번호 (관리자 비밀번호 아님)").fill("server-only-secret");
  await page.getByRole("button", { name: "인증하고 조회" }).click();
  await expect(page.locator("#settlement-month option")).toHaveText(["2026-10", "2026-11", "2026-12"]);
  expect(consoleErrors).toEqual([]);
});

test("settlement month navigation labels and boundary visibility follow the month range", async ({ page }) => {
  await page.route("**/api/settlement/auth", route => route.fulfill({ json: { status: "authenticated" } }));
  await page.route("**/api/settlement/months", route => route.fulfill({ json: { months: ["2026-10", "2026-11", "2026-12"] } }));
  for (const month of ["2026-10", "2026-11", "2026-12"]) {
    await page.route(`**/api/settlement/${month}`, route => route.fulfill({ json: { period_month: month, status: "draft", snapshot: null } }));
  }

  await page.goto("/settlement/2026-10");
  await page.getByLabel("정산 담당자 비밀번호 (관리자 비밀번호 아님)").fill("server-only-secret");
  await page.getByRole("button", { name: "인증하고 조회" }).click();
  await expect(page.getByRole("button", { name: "2026-11 ›" })).toBeVisible();
  await expect(page.getByRole("button", { name: "‹ 2026-09" })).toHaveCount(0);
  await page.getByRole("button", { name: "2026-11 ›" }).click();
  await expect(page.getByRole("button", { name: "‹ 2026-10" })).toBeVisible();
  await expect(page.getByRole("button", { name: "2026-12 ›" })).toBeVisible();
  await page.getByRole("button", { name: "2026-12 ›" }).click();
  await expect(page.getByRole("button", { name: "‹ 2026-11" })).toBeVisible();
  await expect(page.getByRole("button", { name: "2026-13 ›" })).toHaveCount(0);
});

test("settlement close and reopen keep the result beside the action and read back state", async ({ page }) => {
  let status: "draft" | "closed" | "review" = "draft";
  await page.route("**/api/settlement/auth", route => route.fulfill({ json: { status: "authenticated" } }));
  await page.route("**/api/settlement/months", route => route.fulfill({ json: { months: ["2026-11"] } }));
  await page.route("**/api/settlement/2026-11", route => route.fulfill({ json: { period_month: "2026-11", status, snapshot: null } }));
  await page.route("**/api/settlement/2026-11/close", route => { status = "closed"; return route.fulfill({ json: { status } }); });
  await page.route("**/api/settlement/2026-11/reopen", route => { status = "review"; return route.fulfill({ json: { status } }); });

  await page.goto("/settlement/2026-11");
  await page.getByLabel("정산 담당자 비밀번호 (관리자 비밀번호 아님)").fill("server-only-secret");
  await page.getByRole("button", { name: "인증하고 조회" }).click();
  const closeButton = page.getByRole("button", { name: "월 마감" });
  await closeButton.click();
  await expect(page.getByText("마감 완료").first()).toBeVisible();
  await expect(page.getByRole("button", { name: "마감 취소" })).toBeVisible();
  await page.getByLabel("관리자 비밀번호 (정산 비밀번호 아님)").fill("admin-only-secret");
  await page.getByLabel("취소 사유").fill("검토 후 재마감");
  const reopenButton = page.getByRole("button", { name: "마감 취소" });
  await reopenButton.click();
  await expect(page.getByRole("status").filter({ hasText: "마감 취소됨 · 검토 중" })).toBeVisible();
  await expect(page.getByRole("button", { name: "월 마감" })).toBeVisible();
});
