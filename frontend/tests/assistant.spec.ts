import { expect, test } from "@playwright/test";

const preview = {
  status: "preview",
  transcript: "11월 21일 공연",
  change: { change_type: "event_update", fields: { title: "공연" }, confidence: { title: 0.9 }, needs_confirmation: [] },
  before: { title: "기존 공연" },
  after: { title: "공연" },
  approval_status: "pending",
  calendar_writeback: false,
};

test("uploads fake audio as multipart form data and previews the change", async ({ page }) => {
  const generatedPassword = crypto.randomUUID();
  const consoleErrors: string[] = [];
  page.on("console", message => { if (message.type() === "error") consoleErrors.push(message.text()); });
  let audioRequest: { url: string; body: string | null } | null = null;

  await page.route("**/api/input-assistant/audio", async route => {
    audioRequest = { url: route.request().url(), body: route.request().postData() };
    await route.fulfill({ json: { status: "transcript", transcript: "11월 21일 공연", calendar_writeback: false } });
  });
  await page.route("**/api/input-assistant/preview", async route => {
    await route.fulfill({ json: preview });
  });

  await page.goto("/assistant");
  await page.getByLabel("관리자 비밀번호").fill(generatedPassword);
  await page.getByLabel("음성 파일 업로드").setInputFiles({ name: "fake-audio.webm", mimeType: "audio/webm", buffer: Buffer.from("fake audio") });
  await expect(page.getByLabel("변경 내용")).toHaveValue("11월 21일 공연");
  expect(audioRequest).not.toBeNull();
  expect(new URL(audioRequest!.url).search).toBe("");
  expect(audioRequest!.body).toContain('name="admin_password"');

  await page.getByRole("button", { name: "변경안 만들기" }).click();
  await expect(page.getByRole("heading", { name: "변경안 미리보기" })).toBeVisible();
  await expect(page.getByText("STT 결과: 11월 21일 공연")).toBeVisible();
  expect(consoleErrors).toEqual([]);
});

test("schedule board links to the input assistant", async ({ page }) => {
  await page.route("**/api/board/events**", route => route.fulfill({ json: { status: "success", count: 0, total_count: 0, events: [] } }));
  await page.goto("/");
  await page.getByRole("link", { name: "입력 비서" }).click();
  await expect(page).toHaveURL(/\/assistant$/);
});
