import { expect, test } from "@playwright/test";

test("try page previews without Calendar write and rejects missing admin auth", async ({ page }) => {
  let previewCalls = 0;
  let calendarCalls = 0;
  let previewUrl = "";
  await page.route("**/api/try/preview", async route => { previewCalls += 1; previewUrl = route.request().url(); await route.fulfill({ json: { calendar_write: false, source: "rules", evidence: { title: "원문" }, confidence: { title: 0.9 }, missing: ["장소"], normalized: { category: "중계" } } }); });
  await page.route("**/api/try/calendar", async route => { calendarCalls += 1; await route.fulfill({ status: 403, json: { detail: "administrator authentication failed" } }); });
  await page.goto("/try");
  await page.getByRole("button", { name: "정형화 미리보기" }).click();
  await expect(page.getByRole("heading", { name: /정형화 결과/ })).toBeVisible();
  await expect(page.getByText("정형화 결과")).toBeVisible();
  await page.getByLabel("관리자 비밀번호 (정산 비밀번호 아님 · 캘린더 추가 시 필요)").fill("wrong-secret");
  await page.getByRole("button", { name: "테스트 캘린더에 추가" }).click();
  await expect(page.locator("p[role=alert]")).toContainText("관리자 비밀번호가 올바르지 않습니다");
  expect(previewCalls).toBe(1);
  expect(calendarCalls).toBe(1);
  expect(new URL(previewUrl).origin).toBe(new URL(page.url()).origin);
  expect(new URL(previewUrl).pathname).toBe("/api/try/preview");
});

test("try form keeps labels above fields and dates side by side on mobile", async ({ page }) => {
  await page.goto("/try");
  await expect(page.locator(".try-form")).toBeVisible();
  await expect(page.locator(".try-date-row")).toHaveCount(1);
  await expect(page.locator("#try-description")).toHaveCSS("min-height", "160px");
  for (const label of ["제목", "시작일", "종료일", "위치", "설명"]) {
    await expect(page.getByText(label, { exact: true })).toBeVisible();
  }
  for (const width of [320, 390]) {
    await page.setViewportSize({ width, height: 800 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  }
});

test("try missing example displays four missing fields and location evidence", async ({ page }) => {
  await page.route("**/api/try/preview", async route => {
    await route.fulfill({ json: {
      calendar_write: false,
      source: "rules",
      evidence: { venue: { value: "추(TD)-희관(60)" } },
      confidence: { venue: 0.9 },
      missing: [
        { item: "장소" },
        { item: "세팅일·공연일 구분" },
        { item: "카메라 수량" },
        { item: "견적" },
      ],
      normalized: { venue: "추(TD)-희관(60)" },
    } });
  });
  await page.goto("/try");
  await page.getByRole("button", { name: "누락 일정 예시" }).click();
  await page.getByRole("button", { name: "정형화 미리보기" }).click();
  const result = page.getByRole("region", { name: "정형화 미리보기" });
  await expect(result).toContainText('"장소"');
  await expect(result).toContainText('"세팅일·공연일 구분"');
  await expect(result).toContainText('"카메라 수량"');
  await expect(result).toContainText('"견적"');
  await expect(result).toContainText("추(TD)-희관(●●)");
  await expect(result).not.toContainText("24일 공연");
});

test("try preview shows only SPEC fields with readable evidence and per-field source", async ({ page }) => {
  await page.route("**/api/try/preview", async route => {
    await route.fulfill({ json: {
      source: "rules",
      normalized: {
        venue: "올림픽홀",
        setup_dates: ["2026-12-17"],
        category: "중계",
        status: "초안",
        prompt_version: "internal",
      },
      evidence: {
        venue: { value: "올림픽홀", evidence: "올림픽홀", confidence: 0.98, source: "rules" },
        setup_dates: { value: ["2026-12-17"], evidence: "17일 세팅 리허설", confidence: 0.91, source: "rules" },
      },
      confidence: { venue: 0.98, setup_dates: 0.91 },
      missing: [],
    } });
  });
  await page.goto("/try");
  await page.getByRole("button", { name: "완전한 자우림콘서트 원문" }).click();
  await page.getByRole("button", { name: "정형화 미리보기" }).click();
  const result = page.getByRole("region", { name: "정형화 미리보기" });
  await expect(result.locator(".field-card")).toHaveCount(2);
  await expect(result).toContainText("올림픽홀");
  await expect(result).toContainText("17일 세팅 리허설");
  await expect(result).toContainText("출처: rules");
  await expect(result).not.toContainText("[object Object]");
  await expect(result).not.toContainText("prompt_version");
  await expect(result).not.toContainText("category");
  await expect(result.getByText("JSON 보기")).toBeVisible();
  await result.getByRole("button", { name: "JSON 보기" }).click();
  await expect(result).toContainText("prompt_version");
});

test("try calendar add polls status and renders the pipeline", async ({ page }) => {
  let statusCalls = 0;
  await page.route("**/api/try/calendar", async route => {
    await route.fulfill({ json: { status: "동기화 대기 중", event_id: "try-1", calendar_write: true } });
  });
  await page.route("**/api/try/calendar/try-1/status", async route => {
    statusCalls += 1;
    await route.fulfill({ json: {
      event_id: "try-1",
      source: "/try",
      inserted_at: "2026-12-09T10:00:00Z",
      stages: ["동기화 대기 중", "들어옴", "분류", "검수", "메일"],
      status: "메일",
    } });
  });
  await page.goto("/try");
  await page.getByLabel("관리자 비밀번호 (정산 비밀번호 아님 · 캘린더 추가 시 필요)").fill("ops-secret");
  await page.getByRole("button", { name: "테스트 캘린더에 추가" }).click();
  await expect(page.getByRole("status")).toContainText("동기화 대기 중");
  await expect(page.getByRole("region", { name: "캘린더 처리 상태" })).toBeVisible();
  await expect(page.getByRole("region", { name: "캘린더 처리 상태" })).toContainText("메일");
  await expect.poll(() => statusCalls, { timeout: 6500 }).toBe(2);
});

test("try calendar status polling shows a recoverable error", async ({ page }) => {
  await page.route("**/api/try/calendar", async route => {
    await route.fulfill({ json: { status: "동기화 대기 중", event_id: "try-error", calendar_write: true } });
  });
  await page.route("**/api/try/calendar/try-error/status", async route => {
    await route.fulfill({ status: 503, json: { detail: "status service unavailable" } });
  });
  await page.goto("/try");
  await page.getByLabel("관리자 비밀번호 (정산 비밀번호 아님 · 캘린더 추가 시 필요)").fill("ops-secret");
  await page.getByRole("button", { name: "테스트 캘린더에 추가" }).click();
  await expect(page.locator("p.notice.error")).toContainText("status service unavailable");
});

test("try calendar provider failure is an alert and does not poll", async ({ page }) => {
  let statusCalls = 0;
  await page.route("**/api/try/calendar", async route => {
    await route.fulfill({ json: { status: "failed", calendar_write: false, failure_reason: "provider unavailable" } });
  });
  await page.route("**/api/try/calendar/**/status", async route => {
    statusCalls += 1;
    await route.fulfill({ json: { status: "들어옴" } });
  });
  await page.goto("/try");
  await page.getByLabel("관리자 비밀번호 (정산 비밀번호 아님 · 캘린더 추가 시 필요)").fill("ops-secret");
  await page.getByRole("button", { name: "테스트 캘린더에 추가" }).click();
  await expect(page.locator("p[role=alert]")).toContainText("provider unavailable");
  await page.waitForTimeout(100);
  expect(statusCalls).toBe(0);
  await expect(page.getByRole("status")).toHaveCount(0);
});

test("board shows new events tab and sync marker", async ({ page }) => {
  await page.route("**/api/board/events**", route => route.fulfill({ json: { status: "success", count: 0, total_count: 0, events: [] } }));
  await page.route("**/api/board/new", route => route.fulfill({ json: { events: [{ event_id: "new-1", title: "새 일정", received_at: "2026-12-09T10:00:00Z", source: "캘린더 직접 입력", stage: "분류" }], last_synced_at: "2026-12-09T10:00:00Z" } }));
  await page.goto("/");
  await page.getByRole("button", { name: "새로 들어온 일정" }).click();
  await expect(page.getByRole("region", { name: "새로 들어온 일정" })).toContainText("새 일정");
  await expect(page.getByText(/마지막 동기화/)).toBeVisible();
});
