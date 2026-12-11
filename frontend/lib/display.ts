export type DisplayOptions = {
  key?: string;
  reveal?: boolean;
};

// Amount masking is off by default (decided 2026-12-11): public screens show the calendar text as is.
// Set NEXT_PUBLIC_MASK_AMOUNTS=1 at build time to turn it back on. Read per call so tests can switch it.
export function amountMaskingEnabled(): boolean {
  return process.env.NEXT_PUBLIC_MASK_AMOUNTS === "1";
}

const SENSITIVE_KEY = /(quote|vat|labor|salary|wage|amount|price|fee|cost|rate|견적|부가세|인건비|단가|금액|급여)/i;
// A pay amount sits in brackets right after a person's name: 희관(60), 승훈(짐벌140), 임민(달리500).
// Equipment brackets follow a model/count instead (EFP4 (1400+8375), cam4(짐벌1포함)) and stay visible.
const PARENTHETICAL_AMOUNT = /([가-힣])\(\s*([가-힣A-Za-z]*?)\s*[-+]?\d+(?:[,.]\d+)?\s*(만원|만)?\s*\)/g;
// The last line of a multi-line description carries the quote as "3000+300" (견적 + 부가세).
// Only that line is checked: a lone value such as a model "1700" or a vehicle "4414" is not money.
const QUOTE_LINE = /^\s*\d{2,}(?:[,.]\d+)?\s*(?:[+＋]\s*\d+(?:[,.]\d+)?)?\s*(?:만원|만|원)?\s*$/;

function maskQuoteLine(text: string): string {
  if (!text.includes("\n")) return text;
  const lines = text.split("\n");
  for (let index = lines.length - 1; index >= 0; index -= 1) {
    if (!lines[index].trim()) continue;
    if (QUOTE_LINE.test(lines[index])) lines[index] = lines[index].replace(/\S.*$/, "●●");
    break;
  }
  return lines.join("\n");
}
// Inside the evidence record of a money field, the quoted text and value are money too.
const EVIDENCE_TEXT_KEYS = new Set(["evidence", "value", "text", "quote"]);
const LABELLED_AMOUNT = /(?:견적|부가세|인건비|단가|금액|급여)\s*[:：]?\s*[-+]?\d[\d,.]*(?:\s*[+＋]\s*[-+]?\d[\d,.]*)?/g;

/** Masks monetary values only at the presentation boundary. */
export function maskSensitiveDisplay(value: unknown, options: DisplayOptions = {}): unknown {
  if (options.reveal || !amountMaskingEnabled()) return value;
  if (typeof value === "string") {
    if (options.key && SENSITIVE_KEY.test(options.key)) return "●●";
    return maskQuoteLine(value.replace(PARENTHETICAL_AMOUNT, "$1($2●●)").replace(LABELLED_AMOUNT, "●●"));
  }
  if (typeof value === "number" && options.key && SENSITIVE_KEY.test(options.key)) return "●●";
  if (Array.isArray(value)) return value.map(item => maskSensitiveDisplay(item, options));
  if (value && typeof value === "object") {
    const parentIsMoney = Boolean(options.key && SENSITIVE_KEY.test(options.key));
    return Object.fromEntries(
      Object.entries(value).map(([key, item]) => [
        key,
        maskSensitiveDisplay(item, { key: parentIsMoney && EVIDENCE_TEXT_KEYS.has(key) ? options.key : key }),
      ]),
    );
  }
  return value;
}

export function displayText(value: unknown, key?: string, reveal = false): string {
  const masked = maskSensitiveDisplay(value, { key, reveal });
  return typeof masked === "object" && masked !== null ? JSON.stringify(masked) : String(masked ?? "(없음)");
}
