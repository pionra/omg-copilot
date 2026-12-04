import { expect, test } from "@playwright/test";

test("home page has no browser console errors", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "OMG 중계 일정·정산 코파일럿" })).toBeVisible();
  expect(errors).toEqual([]);
});
