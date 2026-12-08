"use client";

import { useCallback, useEffect, useState } from "react";

// Browser calls use Next's same-origin proxy by default. The proxy reads the
// documented root API_BASE_URL and forwards these requests to the backend.
const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "/api";
type Line = { person?: string; person_id?: string; vendor_id?: string; event_id?: string; version_id?: string; version_number?: number; amount_manwon?: number; kind?: string; evidence?: { title?: string; start?: string; link?: string; version?: string } };
type Snapshot = { by_person?: Record<string, number>; total_amount_manwon?: number; tax_manwon?: number; tax_calculated?: boolean; lines?: Line[]; equipment_total_manwon?: number; vendor_total_manwon?: number; needs_review?: { reason?: string; title?: string }[]; excluded_event_count?: number; post_close_changed?: boolean };
type Period = { period_month: string; status: string; snapshot: Snapshot | null };

function won(value: number | undefined) { return `${(value ?? 0).toLocaleString("ko-KR")}만원`; }

export default function SettlementPage({ params }: { params: { period: string } }) {
  const [period, setPeriod] = useState(params.period);
  const [password, setPassword] = useState("");
  const [authenticated, setAuthenticated] = useState(false);
  const [data, setData] = useState<Period | null>(null);
  const [months, setMonths] = useState<string[]>([]);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async (month = period) => {
    setBusy(true); setError("");
    try {
      const response = await fetch(`${API_BASE}/settlement/${encodeURIComponent(month)}`, { credentials: "include" });
      if (!response.ok) throw new Error(response.status === 401 ? "정산 인증이 필요합니다." : "정산 조회에 실패했습니다.");
      setData(await response.json()); setAuthenticated(true);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "정산 조회에 실패했습니다."); }
    finally { setBusy(false); }
  }, [period]);

  useEffect(() => { setPeriod(params.period); }, [params.period]);

  useEffect(() => {
    fetch(`${API_BASE}/settlement/months`)
      .then(async response => { if (!response.ok) throw new Error("정산 월 목록을 불러오지 못했습니다."); return response.json(); })
      .then(payload => setMonths(Array.isArray(payload.months) ? payload.months : []))
      .catch(reason => setError(reason instanceof Error ? reason.message : "정산 월 목록을 불러오지 못했습니다."));
  }, []);

  async function authenticate(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const response = await fetch(`${API_BASE}/settlement/auth`, { method: "POST", headers: { "Content-Type": "application/json" }, credentials: "include", body: JSON.stringify({ password }) });
      if (!response.ok) throw new Error(response.status === 503 ? "정산 인증을 사용할 수 없습니다. 서버 설정을 확인해 주세요." : "정산 비밀번호가 올바르지 않습니다.");
      setPassword(""); await load(period);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "정산 인증에 실패했습니다."); }
    finally { setBusy(false); }
  }

  async function closeMonth(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const response = await fetch(`${API_BASE}/settlement/${encodeURIComponent(period)}/close`, { method: "POST", headers: { "Content-Type": "application/json" }, credentials: "include", body: JSON.stringify({}) });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(payload.detail ?? "월 마감에 실패했습니다.");
      setData({ period_month: period, status: payload.status, snapshot: payload.snapshot });
    } catch (reason) { setError(reason instanceof Error ? reason.message : "월 마감에 실패했습니다."); }
    finally { setBusy(false); }
  }

  const snapshot = data?.snapshot;
  return <main className="settlement-shell">
    <header className="settlement-header"><div><p className="eyebrow">OMG SETTLEMENT · SERVER PROTECTED</p><h1>월 정산</h1><p className="subtitle">원 금액 기준 · 세금 미계산 · 이벤트 버전 추적</p></div><span className={`settlement-status ${data?.status === "closed" ? "closed" : "draft"}`}>{data?.status === "closed" ? "마감 완료" : "마감 전"}</span></header>
    {!authenticated ? <section className="settlement-card auth-card"><h2>정산 담당자 인증</h2><p>비밀번호는 서버에서만 검증되며 브라우저에 저장되지 않습니다.</p><form onSubmit={authenticate}><label htmlFor="settlement-password">정산 비밀번호</label><input id="settlement-password" type="password" autoComplete="current-password" value={password} onChange={event => setPassword(event.target.value)} required /><button type="submit" disabled={busy}>{busy ? "확인 중…" : "인증하고 조회"}</button></form>{error && <div className="notice error" role="alert">{error}</div>}</section> : <>
      <section className="settlement-toolbar"><label htmlFor="settlement-month">정산 월</label><select id="settlement-month" value={period} onChange={event => { setPeriod(event.target.value); load(event.target.value); }}>{months.map(month => <option value={month} key={month}>{month}</option>)}</select><button type="button" onClick={() => load()} disabled={busy}>새로고침</button></section>
      {error && <div className="notice error" role="alert">{error}</div>}
      {!snapshot && <section className="notice" role="status"><strong>아직 마감되지 않은 월입니다</strong><p>정산 입력을 확인한 뒤 월 마감을 실행하세요.</p></section>}
      {snapshot && <SettlementSummary snapshot={snapshot} />}
      {snapshot?.post_close_changed && <div className="notice error" role="alert">마감 후 변경</div>}
      {data?.status !== "closed" && <form className="settlement-card close-form" onSubmit={closeMonth}><div><h2>월 마감 승인</h2><p>서버가 동기화된 캘린더를 다시 계산해 이벤트 버전과 함께 저장합니다.</p></div><button type="submit" disabled={busy}>{busy ? "처리 중…" : "월 마감"}</button></form>}
    </>}
  </main>;
}

function SettlementSummary({ snapshot }: { snapshot: Snapshot }) {
  const people = Object.entries(snapshot.by_person ?? {});
  return <section aria-label="정산 결과"><div className="settlement-metrics"><div><span>총 정산액</span><strong>{won(snapshot.total_amount_manwon)}</strong></div><div><span>장비비</span><strong>{won(snapshot.equipment_total_manwon)}</strong></div><div><span>업체비</span><strong>{won(snapshot.vendor_total_manwon)}</strong></div><div><span>세금</span><strong>0만원</strong><small>세금 미계산</small></div><div><span>확인 필요</span><strong>{(snapshot.needs_review ?? []).length}건</strong></div></div><section className="settlement-card"><h2>사람별 합계</h2>{people.length ? <div className="people-list">{people.map(([person, amount]) => <div className="person-row" key={person}><strong>{person}</strong><span>{won(amount)}</span></div>)}</div> : <p className="muted">정산 대상이 없습니다.</p>}</section><section className="settlement-card"><h2>근거 일정</h2>{(snapshot.lines ?? []).length ? <div className="line-list">{snapshot.lines?.map((line, index) => <div className="line-row" key={`${line.event_id}-${line.person_id ?? line.vendor_id}-${index}`}><div><strong>{line.person ?? line.person_id ?? line.vendor_id ?? "미지정"}</strong><small>{line.evidence?.title ?? line.event_id ?? "이벤트 없음"} · {line.evidence?.start ?? "날짜 없음"}</small></div><span>{won(line.amount_manwon)} · {line.evidence?.version ?? line.version_number ?? "-"}</span></div>)}</div> : <p className="muted">내역이 없습니다.</p>}</section></section>;
}
