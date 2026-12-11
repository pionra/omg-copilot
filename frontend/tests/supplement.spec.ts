import { expect, test } from "@playwright/test";

test("supplement page previews raw text then approves it", async ({ page }) => {
  const token = "demo-token";
  let status = "pending";
  let rawText: string | null = null;
  await page.route(`**/api/supplement/${token}`, route => {
    if (route.request().resourceType() === "document") return route.continue();
    return route.fulfill({ json: { status, stage: "operations", event: { title: "대표 중계-추", date: "2025-01-02" }, raw_text: rawText, parsed: rawText ? { location: "서울 상암" } : null, approval: status === "approved" ? { approved: true } : null } });
  });
  await page.route(`**/api/supplement/${token}/preview`, async route => { const payload = JSON.parse(route.request().postData() ?? "{}"); rawText = payload.raw_text; status = "responded"; await route.fulfill({ json: { status: "preview", raw_text: rawText, parsed: { location: "서울 상암" } } }); });
  await page.route(`**/api/supplement/${token}/approve`, async route => { status = "pending_approval"; await route.fulfill({ json: { status, raw_text: rawText, parsed: { location: "서울 상암" }, approval: null, calendar_writeback: false } }); });
  await page.goto(`/supplement/${token}`);
  await expect(page.getByRole("heading", { name: "일정 보완 입력" })).toBeVisible();
  await page.getByLabel("보완 내용").fill("장소: 서울 상암");
  await page.getByRole("button", { name: "파싱 미리보기" }).click();
  await expect(page.getByRole("heading", { name: "파싱 미리보기" })).toBeVisible();
  await page.getByRole("button", { name: "승인" }).click();
  await expect(page.getByText("관리자 확인 후 캘린더에 반영됩니다")).toBeVisible();
  await expect(page.getByText("관리자 확인 필요")).toBeVisible();
});

test("supplement page maps missing items to a real multiline initial value", async ({ page }) => {
  await page.route("**/api/supplement/template-token", route => route.fulfill({ json: {
    status: "pending", stage: "operations", event: { title: "대표 일정", date: "2025-01-02" }, raw_text: null, parsed: null, approval: null,
    missing_items: [
      { stage: 1, item: "장소", owner: "작성자(PM)" },
      { stage: 3, item: "세팅일·공연일 구분", owner: "TD" },
      { stage: 3, item: "견적", owner: "TD" },
    ],
  } }));
  await page.goto("/supplement/template-token");
  await expect(page.getByLabel("단계별 누락 항목")).toContainText("1단계(작성자(PM)): 장소 / 3단계(TD): 세팅일·공연일 구분, 견적");
  await expect(page.getByLabel("보완 내용")).toHaveValue("장소:\n세팅일:\n공연일:\n견적:\n기타 메모:");
  await expect(page.getByLabel("보완 내용")).not.toHaveAttribute("placeholder", /\\n/);
});

test("two supplement links render their own missing-item templates", async ({ page }) => {
  expect((await page.request.post("/api/sync", { data: { mode: "fixture" } })).ok()).toBeTruthy();
  const snapshot = await (await page.request.get("/api/sync/snapshot")).json();
  const values: string[] = [];
  for (const event of snapshot.events.slice(0, 2)) {
    const link = await page.request.post("/api/supplement/links", {
      data: { event_id: event.id, stage: "technical", admin_password: process.env.ADMIN_PASSWORD || "ops-secret" },
    });
    expect(link.status()).toBe(201);
    const token = (await link.json()).token as string;
    await page.goto(`/supplement/${token}`);
    values.push(await page.getByLabel("보완 내용").inputValue());
  }
  expect(values[0]).not.toBe(values[1]);
  expect(values.every(value => value.endsWith("기타 메모:"))).toBeTruthy();
});

test("supplement page uses the connected backend rewrite", async ({ page }) => {
  const sync = await page.request.post("/api/sync", { data: { mode: "fixture" } });
  expect(sync.ok()).toBeTruthy();
  const snapshotResponse = await page.request.get("/api/sync/snapshot");
  const snapshot = await snapshotResponse.json();
  const eventId = snapshot.events[0].id as string;
  const linkResponse = await page.request.post("/api/supplement/links", {
    data: { event_id: eventId, stage: "operations", admin_password: process.env.ADMIN_PASSWORD || "ops-secret" },
  });
  expect(linkResponse.status()).toBe(201);
  const { token } = await linkResponse.json();

  const consoleErrors: string[] = [];
  page.on("console", message => {
    if (message.type() === "error") consoleErrors.push(message.text());
  });
  await page.goto(`/supplement/${token}`);
  await expect(page.getByRole("heading", { name: "일정 보완 입력" })).toBeVisible();
  await page.getByLabel("보완 내용").fill("장소: 서울 상암");
  await page.getByRole("button", { name: "파싱 미리보기" }).click();
  await expect(page.getByRole("heading", { name: "파싱 미리보기" })).toBeVisible();
  await page.getByRole("button", { name: "승인" }).click();
  // Policy (가): a venue-only supplement is written without an administrator.
  await expect(page.getByText("캘린더에 반영했습니다")).toBeVisible();
  expect(consoleErrors).toEqual([]);
});

test("mixed supplement preview shows field-level persisted and queued candidates", async ({ page }) => {
  const sync = await page.request.post("/api/sync", { data: { mode: "fixture" } });
  expect(sync.ok()).toBeTruthy();
  const snapshot = await (await page.request.get("/api/sync/snapshot")).json();
  const eventId = snapshot.events[1].id as string;
  const linkResponse = await page.request.post("/api/supplement/links", {
    data: { event_id: eventId, stage: "operations", admin_password: process.env.ADMIN_PASSWORD || "ops-secret" },
  });
  expect(linkResponse.status()).toBe(201);
  const { token } = await linkResponse.json();
  const consoleErrors: string[] = [];
  page.on("console", message => { if (message.type() === "error") consoleErrors.push(message.text()); });
  await page.goto(`/supplement/${token}`);
  await page.getByLabel("보완 내용").fill("장소: 올림픽홀\n공연일: 12/25\n카메라: 4대\n견적: 2500");
  await page.getByRole("button", { name: "파싱 미리보기" }).click();
  const preview = page.getByRole("region", { name: "파싱 미리보기" });
  await expect(preview).toContainText("변경 후: 올림픽홀");
  await expect(preview).toContainText("변경 후: 12/25");
  await expect(preview).toContainText("변경 후: 미반영 후보: 4대");
  await expect(preview).toContainText("변경 후: ●●");
  await page.getByRole("button", { name: "승인" }).click();
  await expect(page.getByText("관리자 확인 후 캘린더에 반영됩니다")).toBeVisible();
  const persisted = await (await page.request.get(`/api/supplement/${token}`)).json();
  expect(persisted.items.map((item: { field: string }) => item.field)).toEqual(["camera", "quote"]);
  expect(persisted.change_proposal.description).toContain("올림픽홀");
  expect(consoleErrors).toEqual([]);
});
