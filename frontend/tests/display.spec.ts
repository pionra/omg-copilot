import { expect, test } from "@playwright/test";
import { displayText, maskSensitiveDisplay } from "../lib/display";

// These tests cover the masking rules themselves, so switch the (default-off) masking on.
process.env.NEXT_PUBLIC_MASK_AMOUNTS = "1";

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
test("presentation masking covers equipment-included pay, the quote line and money evidence", () => {
  expect(displayText("규.은지(70).변정수(60).승훈(짐벌140)-이서.예지(60)")).toBe("규.은지(●●).변정수(●●).승훈(짐벌●●)-이서.예지(●●)");
  expect(displayText("임민(달리500)")).toBe("임민(달리●●)");
  expect(displayText("올림픽홀\nEFP4 (1400+8375)\ncam4(짐벌1포함)+보조1\n3000+300")).toBe("올림픽홀\nEFP4 (1400+8375)\ncam4(짐벌1포함)+보조1\n●●");
  expect(displayText("EFP2 (4414+1700)\n셀프캠2(OMG)\n신동아 1대-와이드\n-60+55배")).toBe("EFP2 (4414+1700)\n셀프캠2(OMG)\n신동아 1대-와이드\n-60+55배");
  expect(displayText("12/23 세팅\n24일 공연")).toBe("12/23 세팅\n24일 공연");
  expect(maskSensitiveDisplay({ evidence: "견적 1000 확정", confidence: 0.9, source: "gpt" }, { key: "quote_manwon" })).toEqual({ evidence: "●●", confidence: 0.9, source: "gpt" });
  expect(maskSensitiveDisplay({ evidence: "24일 공연", confidence: 0.95 }, { key: "show_dates" })).toEqual({ evidence: "24일 공연", confidence: 0.95 });
});

test("lone equipment numbers are not mistaken for the quote line", () => {
  expect(maskSensitiveDisplay({ models: ["1700"], vehicles: ["4414"], rental: ["1700"] })).toEqual({ models: ["1700"], vehicles: ["4414"], rental: ["1700"] });
  expect(displayText("(1700+4414)")).toBe("(1700+4414)");
  expect(displayText("EFP2 (4414+1700)\n24일 공연\n1000")).toBe("EFP2 (4414+1700)\n24일 공연\n●●");
});

test("masking is off unless NEXT_PUBLIC_MASK_AMOUNTS=1", () => {
  process.env.NEXT_PUBLIC_MASK_AMOUNTS = "";
  expect(displayText("추(TD)-희관(60)")).toBe("추(TD)-희관(60)");
  expect(maskSensitiveDisplay({ quote_manwon: 3000 })).toEqual({ quote_manwon: 3000 });
  process.env.NEXT_PUBLIC_MASK_AMOUNTS = "1";
});
