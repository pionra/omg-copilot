import { expect, test } from "@playwright/test";

test("ops page authenticates, shows summary, and records a manual run", async ({ page }) => {
  await page.goto("/ops");
  await page.getByLabel("관리자 비밀번호").fill("ops-secret");
  await page.getByRole("button", { name: "조회" }).click();
  await expect(page.getByRole("heading", { name: "운영 요약" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "예약 실행" })).toBeVisible();
  await expect(page.getByText("ops_morning")).toBeVisible();
  await expect(page.getByText("08:30 Asia/Seoul")).toBeVisible();
  await expect(page.getByText("ops_evening")).toBeVisible();
  await expect(page.getByText("18:30 Asia/Seoul")).toBeVisible();
  await expect(page.getByText("수동 실행 가능")).toBeVisible();
  await page.getByRole("button", { name: "오늘 수동 실행" }).click();
  await expect(page.getByText(/실행 기록 \(\d+건\)/)).toBeVisible();
  await expect(page.locator("body")).not.toContainText("운영 기록 조회에 실패");
});
