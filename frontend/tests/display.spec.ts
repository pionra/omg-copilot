import { expect, test } from "@playwright/test";
import { displayText, maskSensitiveDisplay } from "../lib/display";

test("presentation masking hides money while preserving non-money numbers", () => {
  expect(displayText("추(TD)-희관(60)")).toBe("추(TD)-희관(●●)");
  expect(displayText("견적 3000+300")).toBe("●●");
  expect(displayText("12/23 · 24일 · 1400·8375·4414·3131 · EFP 4 · -60+55배")).toBe("12/23 · 24일 · 1400·8375·4414·3131 · EFP 4 · -60+55배");
});

test("presentation masking reveals only when explicitly requested", () => {
  expect(displayText("소연(30)", "location")).toBe("소연(●●)");
  expect(displayText("소연(30)", "location", true)).toBe("소연(30)");
  expect(maskSensitiveDisplay({ quote_manwon: 3000, venue: "12/23" })).toEqual({ quote_manwon: "●●", venue: "12/23" });
});