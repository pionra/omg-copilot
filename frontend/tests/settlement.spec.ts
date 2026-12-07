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
  await expect(page.getByLabel("정산 비밀번호")).toBeVisible();
  await page.getByLabel("정산 비밀번호").fill("server-only-secret");
  await page.getByRole("button", { name: "인증하고 조회" }).click();
  await expect(page.getByText("아직 마감되지 않은 월입니다")).toBeVisible();
  await page.getByLabel("정산 입력 JSON").fill(JSON.stringify([{ event_id: "evt-1", version_id: "v1", version_number: 2, person_id: "person-1", amount: 120, kind: "freelance_labor" }]));
  await page.getByRole("button", { name: "월 마감" }).click();
  await expect(page.getByText("마감 완료")).toBeVisible();
  await expect(page.getByText("선겸").first()).toBeVisible();
  await expect(page.getByText("세금 미계산", { exact: true })).toBeVisible();
  await expect(page.locator("#settlement-month option")).toHaveText(["2026-10", "2026-11", "2026-12"]);
});

test("settlement route renders an API error state", async ({ page }) => {
  await page.route("**/api/settlement/auth", route => route.fulfill({ status: 503, json: { detail: "settlement authentication unavailable" } }));
  await page.route("**/api/settlement/months", route => route.fulfill({ json: { months: ["2026-10", "2026-11", "2026-12"] } }));
  await page.goto("/settlement/2026-11");
  await page.getByLabel("정산 비밀번호").fill("anything");
  await page.getByRole("button", { name: "인증하고 조회" }).click();
  await expect(page.locator(".notice.error[role=alert]")).toContainText("정산 인증을 사용할 수 없습니다");
});

test("settlement month options come from the running backend", async ({ page }) => {
  const consoleErrors: string[] = [];
  page.on("console", message => { if (message.type() === "error") consoleErrors.push(message.text()); });
  await page.route("**/api/settlement/auth", route => route.fulfill({ json: { status: "authenticated" } }));
  await page.route("**/api/settlement/2026-12", route => route.fulfill({ json: { period_month: "2026-12", status: "draft", snapshot: null } }));

  await page.goto("/settlement/2026-12");
  await page.getByLabel("정산 비밀번호").fill("server-only-secret");
  await page.getByRole("button", { name: "인증하고 조회" }).click();
  await expect(page.locator("#settlement-month option")).toHaveText(["2026-10", "2026-11", "2026-12"]);
  expect(consoleErrors).toEqual([]);
});
