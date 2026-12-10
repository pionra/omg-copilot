export type DisplayOptions = {
  key?: string;
  reveal?: boolean;
};

const SENSITIVE_KEY = /(quote|vat|labor|salary|wage|amount|price|fee|cost|rate|견적|부가세|인건비|단가|금액|급여)/i;
const PARENTHETICAL_AMOUNT = /(\()\s*[-+]?\d+(?:[,.]\d+)?\s*(만원|만)?\s*(\))/g;
const LABELLED_AMOUNT = /(?:견적|부가세|인건비|단가|금액|급여)\s*[:：]?\s*[-+]?\d[\d,.]*(?:\s*[+＋]\s*[-+]?\d[\d,.]*)?/g;

/** Masks monetary values only at the presentation boundary. */
export function maskSensitiveDisplay(value: unknown, options: DisplayOptions = {}): unknown {
  if (options.reveal) return value;
  if (typeof value === "string") {
    if (options.key && SENSITIVE_KEY.test(options.key)) return "●●";
    return value.replace(PARENTHETICAL_AMOUNT, "$1●●$3").replace(LABELLED_AMOUNT, "●●");
  }
  if (typeof value === "number" && options.key && SENSITIVE_KEY.test(options.key)) return "●●";
  if (Array.isArray(value)) return value.map(item => maskSensitiveDisplay(item, options));
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, maskSensitiveDisplay(item, { key })]));
  }
  return value;
}

export function displayText(value: unknown, key?: string, reveal = false): string {
  const masked = maskSensitiveDisplay(value, { key, reveal });
  return typeof masked === "object" && masked !== null ? JSON.stringify(masked) : String(masked ?? "(없음)");
}
