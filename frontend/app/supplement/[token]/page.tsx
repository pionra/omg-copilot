"use client";

import { useCallback, useEffect, useState } from "react";
import { displayText, maskSensitiveDisplay } from "../../../lib/display";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "/api";
type SupplementItem = { field: string; item: string; value: string; before: string; after: string; policy: string; immediate: boolean; requires_confirmation: boolean; reason: string };
type MissingItem = { stage?: number; item?: string; owner?: string };
type Supplement = { status: string; stage: string; event: { title: string; date: unknown }; raw_text: string | null; parsed: Record<string, unknown> | null; approval: { approved: boolean } | null; missing_items?: MissingItem[]; items?: SupplementItem[]; approval_allowed?: boolean };

const missingLineLabels: Record<string, string[]> = {
  "PM/거래처": ["PM/거래처"],
  장소: ["장소"],
  기간: ["기간"],
  TD: ["TD"],
  "세팅일·공연일 구분": ["세팅일", "공연일"],
  "외주 감독": ["외주 감독"],
  "카메라 수량": ["카메라"],
  견적: ["견적"],
};

function supplementTemplate(items: MissingItem[] | undefined): string {
  if (!items?.length) return "";
  const labels = items.flatMap(item => missingLineLabels[item.item ?? ""] ?? []);
  return [...new Set(labels), "기타 메모"].map(label => `${label}:`).join("\n");
}

function stageSummary(items: MissingItem[] | undefined): string {
  const grouped = new Map<number, string[]>();
  for (const item of items ?? []) {
    if (typeof item.stage !== "number" || !item.item || !item.owner) continue;
    const values = grouped.get(item.stage) ?? [];
    if (!values.includes(item.item)) values.push(item.item);
    grouped.set(item.stage, values);
  }
  return [...grouped.entries()].map(([stage, values]) => `${stage}단계(${items?.find(item => item.stage === stage)?.owner}): ${values.join(", ")}`).join(" / ");
}

export default function SupplementPage({ params }: { params: { token: string } }) {
  const token = params.token;
  const [data, setData] = useState<Supplement | null>(null);
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [reasons, setReasons] = useState<string[]>([]);

  const load = useCallback(() => fetch(`${API_BASE}/supplement/${encodeURIComponent(token)}`).then(async response => {
    const payload = await response.json();
    if (!response.ok) {
      if (response.status === 410) throw new Error("이 보완 링크는 만료되었습니다. 담당자에게 새 링크를 요청해 주세요.");
      if (response.status === 404) throw new Error("보완 링크를 찾을 수 없습니다. 링크가 정확한지 확인해 주세요.");
      throw new Error(payload.detail ?? "보완 링크를 확인할 수 없습니다.");
    }
    return payload as Supplement;
  }).then(payload => { setData(payload); setText(payload.raw_text?.trim() ? payload.raw_text : supplementTemplate(payload.missing_items)); }).catch(reason => setError(reason instanceof Error ? reason.message : "보완 링크를 확인할 수 없습니다.")), [token]);
  useEffect(() => { void load(); }, [load]);

  const preview = async () => {
    setBusy(true); setError(""); setMessage("");
    try {
      const response = await fetch(`${API_BASE}/supplement/${encodeURIComponent(token)}/preview`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ raw_text: text }) });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail ?? "미리보기를 만들 수 없습니다.");
      setData(current => current ? { ...current, status: "responded", raw_text: payload.raw_text, parsed: payload.parsed, items: payload.items ?? [], approval_allowed: payload.approval_allowed !== false } : current);
      setMessage("미리보기가 준비되었습니다. 내용을 확인한 뒤 승인해 주세요.");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "미리보기를 만들 수 없습니다."); }
    finally { setBusy(false); }
  };

  const approve = async () => {
    setBusy(true); setError(""); setMessage("");
    try {
      const response = await fetch(`${API_BASE}/supplement/${encodeURIComponent(token)}/approve`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ raw_text: text }) });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail ?? "승인할 수 없습니다.");
      setData(current => current ? { ...current, status: payload.status ?? "pending_approval", approval: payload.approval, parsed: payload.parsed, raw_text: payload.raw_text, items: payload.items ?? current.items, approval_allowed: payload.approval_allowed ?? current.approval_allowed } : current);
      setMessage(typeof payload.message === "string" && payload.message ? payload.message : "관리자 확인 후 캘린더에 반영됩니다");
      setReasons(Array.isArray(payload.approval_reasons) ? payload.approval_reasons : []);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "승인할 수 없습니다."); }
    finally { setBusy(false); }
  };

  if (error && !data) return <main className="supplement-shell"><p className="eyebrow">OMG SUPPLEMENT</p><div className="notice error" role="alert">{error}</div></main>;
  if (!data) return <main className="supplement-shell"><div className="notice" role="status">보완 입력을 불러오는 중입니다.</div></main>;
  const approved = data.status === "approved";
  return <main className="supplement-shell">
    <p className="eyebrow">OMG SUPPLEMENT · {data.stage}</p>
    <h1>일정 보완 입력</h1>
    <p className="subtitle">{data.event.title}</p>
    {stageSummary(data.missing_items) && <p className="hint" aria-label="단계별 누락 항목">누락 항목: {stageSummary(data.missing_items)}</p>}
    <div className="supplement-status"><span className={`badge ${approved ? "status-확정" : "status-예정"}`}>{approved ? "승인 완료" : data.status === "responded" ? "미리보기" : data.status === "pending_approval" ? "관리자 확인 필요" : "입력 대기"}</span><span>원문은 승인 결과와 함께 보존됩니다.</span></div>
    {error && <div className="notice error" role="alert">{error}</div>}
    {message && <div className="notice success" role="status">{message}{reasons.length > 0 && <small>관리자 확인 이유: {reasons.join(" · ")}</small>}</div>}
    <section className="detail-card"><label htmlFor="supplement-text">보완 내용</label><textarea id="supplement-text" value={text} onChange={event => setText(event.target.value)} disabled={approved || busy} placeholder="누락 항목을 입력해 주세요" /><div className="supplement-actions"><button className="primary-button" onClick={() => void preview()} disabled={approved || busy || !text.trim()}>파싱 미리보기</button><button className="approve-button" onClick={() => void approve()} disabled={approved || busy || data.status !== "responded" || data.approval_allowed !== true}>승인</button></div>{data.status === "responded" && data.approval_allowed !== true && <p className="hint">인식된 보완 항목이 없어 승인할 수 없습니다. 장소·날짜·카메라·견적을 입력해 주세요.</p>}</section>
    {data.parsed && <section className="detail-card" aria-label="파싱 미리보기"><h2>파싱 미리보기</h2>{data.items?.length ? data.items.map(item => <article className="detail-card" key={item.field}><strong>{item.item}: {displayText(item.value, item.field)}</strong><p>변경 전: {displayText(item.before, item.field)}</p><p>변경 후: {displayText(item.after, item.field)}</p><p>{item.immediate ? "즉시 반영 후보" : "관리자 확인 필요"} · {item.reason}</p></article>) : <p>인식된 항목이 없습니다.</p>}<details><summary>원시 JSON 보기</summary><pre>{JSON.stringify(maskSensitiveDisplay(data.parsed), null, 2)}</pre></details>{!approved && <p className="hint">미리보기는 승인 전 상태이며, 승인 버튼을 눌러야 앱 DB에 승인 결과가 확정됩니다.</p>}</section>}
  </main>;
}
