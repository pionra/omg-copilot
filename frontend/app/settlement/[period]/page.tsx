"use client";

import { useCallback, useEffect, useState } from "react";

// Browser calls use Next's same-origin proxy by default. The proxy reads the
// documented root API_BASE_URL and forwards these requests to the backend.
const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "/api";
const DEMO_PASSWORD = process.env.NEXT_PUBLIC_SETTLEMENT_DEMO_PASSWORD ?? "";
type Evidence = { event_id?: string; title?: string; start?: string; end?: string; link?: string; version?: string | number; etag?: string; updated?: string; amount_manwon?: number };
type Line = { person?: string; person_id?: string; vendor_id?: string; event_id?: string; version_id?: string; version_number?: number; amount_manwon?: number; kind?: string; evidence?: Evidence };
type Cost = Evidence & { name?: string };
type Snapshot = { by_person?: Record<string, number>; total_amount_manwon?: number; tax_manwon?: number; tax_calculated?: boolean; lines?: Line[]; equipment_total_manwon?: number; vendor_total_manwon?: number; equipment?: Cost[]; vendors?: Cost[]; quote_total_manwon?: number; labor_ratio_percent?: number | null; equipment_ratio_percent?: number | null; event_evidence?: Evidence[]; needs_review?: { reason?: string; title?: string; event_id?: string }[]; excluded_event_count?: number; post_close_changed?: boolean };
type CloseHistory = { closed_at?: string | null; reopened_at?: string; reopened_by?: string; reason?: string; total_amount_manwon?: number };
type Period = { period_month: string; status: string; snapshot: Snapshot | null; review_agent?: { source: string; lines: string[]; caught_error?: string | null; error_message?: string | null; rejected_numbers?: string[] }; close_history?: CloseHistory[] };

function won(value: number | undefined) { return `${(value ?? 0).toLocaleString("ko-KR")}만원`; }
function ratio(value: number | null | undefined) { return value == null ? "확인 필요" : `${value.toLocaleString("ko-KR")}％`; }

export default function SettlementPage({ params }: { params: { period: string } }) {
  const [period, setPeriod] = useState(params.period);
  const [password, setPassword] = useState("");
  const [authenticated, setAuthenticated] = useState(false);
  const [data, setData] = useState<Period | null>(null);
  const [months, setMonths] = useState<string[]>([]);

  const [busy, setBusy] = useState(false);
  const [adminPassword, setAdminPassword] = useState("");
  const [reopenReason, setReopenReason] = useState("");
  const [error, setError] = useState("");
  const [closeMessage, setCloseMessage] = useState("");
  const [reopenMessage, setReopenMessage] = useState("");
  const [actionError, setActionError] = useState("");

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

  // Keep the address in step with the month so a refresh or a shared link opens the same month.
  function selectMonth(month: string) {
    if (!month) return;
    setPeriod(month);
    window.history.replaceState(null, "", `/settlement/${month}`);
    if (authenticated) void load(month);
  }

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
    event.preventDefault(); setBusy(true); setError(""); setCloseMessage(""); setActionError("");
    try {
      const response = await fetch(`${API_BASE}/settlement/${encodeURIComponent(period)}/close`, { method: "POST", headers: { "Content-Type": "application/json" }, credentials: "include", body: JSON.stringify({}) });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(payload.detail ?? "월 마감에 실패했습니다.");
      await load(period);
      setCloseMessage("마감 완료");
    } catch (reason) { setActionError(reason instanceof Error ? reason.message : "월 마감에 실패했습니다."); }
    finally { setBusy(false); }
  }

  async function reopenMonth(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError(""); setCloseMessage(""); setActionError("");
    try {
      if (!reopenReason.trim()) throw new Error("마감 취소 사유를 입력하세요.");
      const response = await fetch(`${API_BASE}/settlement/${encodeURIComponent(period)}/reopen`, { method: "POST", headers: { "Content-Type": "application/json" }, credentials: "include", body: JSON.stringify({ admin_password: adminPassword, reason: reopenReason }) });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(response.status === 403 ? "관리자 비밀번호가 올바르지 않습니다. (정산 비밀번호로는 취소할 수 없습니다)" : payload.detail ?? "마감 취소에 실패했습니다.");
      setAdminPassword(""); setReopenReason("");
      await load(period);
      setReopenMessage("마감 취소됨 · 검토 중");
    } catch (reason) { setActionError(reason instanceof Error ? reason.message : "마감 취소에 실패했습니다."); }
    finally { setBusy(false); }
  }

  const monthIndex = months.indexOf(period);
  const previousMonth = monthIndex > 0 ? months[monthIndex - 1] : "";
  const nextMonth = monthIndex >= 0 && monthIndex < months.length - 1 ? months[monthIndex + 1] : "";
  const statusLabel = data?.status === "closed" ? "마감 완료" : data?.status === "review" ? "마감 취소됨 · 검토 중" : "마감 전";
  const snapshot = data?.snapshot;
  return <main className="settlement-shell">
    <header className="settlement-header"><div><p className="eyebrow">OMG SETTLEMENT · SERVER PROTECTED</p><h1>월 정산</h1><p className="subtitle">원 금액 기준 · 세금 미계산 · 이벤트 버전 추적</p></div><span className={`settlement-status ${data?.status === "closed" ? "closed" : data?.status === "review" ? "review" : "draft"}`}>{statusLabel}</span></header>
    {!authenticated ? <section className="settlement-card auth-card"><h2>정산 담당자 인증</h2><p>비밀번호는 서버에서만 검증되며 브라우저에 저장되지 않습니다.</p>{DEMO_PASSWORD ? null : <p className="notice error" role="alert">정산 데모 비밀번호가 설정되지 않았습니다. 서버의 환경 설정을 확인해 주세요.</p>}<form onSubmit={authenticate}><label htmlFor="settlement-password">정산 담당자 비밀번호 (관리자 비밀번호 아님)</label><input id="settlement-password" type="password" autoComplete="current-password" value={password} onChange={event => setPassword(event.target.value)} required /><button type="submit" disabled={busy}>{busy ? "확인 중…" : "인증하고 조회"}</button></form>{error && <div className="notice error" role="alert">{error}</div>}</section> : <>
      <section className="settlement-toolbar"><label htmlFor="settlement-month">정산 월</label><select id="settlement-month" value={period} onChange={event => selectMonth(event.target.value)}>{months.map(month => <option value={month} key={month}>{month}</option>)}</select><div className="month-nav">{previousMonth && <button type="button" onClick={() => selectMonth(previousMonth)} disabled={busy}>‹ {previousMonth}</button>}{nextMonth && <button type="button" onClick={() => selectMonth(nextMonth)} disabled={busy}>{nextMonth} ›</button>}</div><button type="button" onClick={() => load()} disabled={busy}>새로고침</button></section>
      {error && <div className="notice error" role="alert">{error}</div>}
      {reopenMessage && <div className="action-result" role="status">{reopenMessage}</div>}
      {data?.review_agent && <section className="settlement-card review-agent-card" aria-label="정산 검토 에이전트"><div className="section-heading"><h2>정산 검토 에이전트</h2><span className="badge category">출처: {data.review_agent.source}</span></div><ul>{data.review_agent.lines.map((line, index) => <li key={`${line}-${index}`}>{line}</li>)}</ul>{data.review_agent.caught_error && <p className="notice error">{data.review_agent.error_message ?? "요약을 규칙 기반으로 대체했습니다."}{data.review_agent.rejected_numbers?.length ? <small>근거 없는 숫자: {data.review_agent.rejected_numbers.join(", ")}</small> : null}</p>}</section>}
      {!snapshot && <section className="notice" role="status"><strong>아직 마감되지 않은 월입니다</strong><p>정산 입력을 확인한 뒤 월 마감을 실행하세요.</p></section>}
      {snapshot && <SettlementSummary snapshot={snapshot} />}
      {snapshot?.post_close_changed && <div className="notice error" role="alert">마감 후 변경</div>}
      {data?.status === "closed" && <form className="settlement-card reopen-form" onSubmit={reopenMonth} aria-label="마감 취소"><div><h2>마감 취소</h2><p>관리자만 취소할 수 있고, 이전 마감본과 사유는 이력으로 남습니다.</p></div><label htmlFor="reopen-password">관리자 비밀번호 (정산 비밀번호 아님)</label><input id="reopen-password" type="password" autoComplete="current-password" value={adminPassword} onChange={event => setAdminPassword(event.target.value)} required /><label htmlFor="reopen-reason">취소 사유</label><input id="reopen-reason" value={reopenReason} onChange={event => setReopenReason(event.target.value)} placeholder="예: 확인 필요 항목 정리 후 재마감" required /><button type="submit" disabled={busy}>{busy ? "처리 중…" : "마감 취소"}</button>{actionError && <span className="action-result error" role="alert">{actionError}</span>}</form>}
      {(data?.close_history ?? []).length > 0 && <section className="settlement-card" aria-label="마감 이력"><h2>마감 이력 {data?.close_history?.length}회 취소</h2><ul className="close-history">{data?.close_history?.map((item, index) => <li key={`${item.reopened_at}-${index}`}>{item.closed_at?.slice(0, 16).replace("T", " ") ?? "?"} 마감 → {item.reopened_at?.slice(0, 16).replace("T", " ")} 취소 ({item.reopened_by ?? "관리자"}): {item.reason}{item.total_amount_manwon != null ? ` · 당시 총액 ${won(item.total_amount_manwon)}` : ""}</li>)}</ul></section>}
      {data?.status !== "closed" && <form className="settlement-card close-form" onSubmit={closeMonth}><div><h2>월 마감 승인</h2><p>서버가 동기화된 캘린더를 다시 계산해 이벤트 버전과 함께 저장합니다.</p></div><button type="submit" disabled={busy}>{busy ? "처리 중…" : "월 마감"}</button>{closeMessage && <span className="action-result" role="status">{closeMessage}</span>}{actionError && <span className="action-result error" role="alert">{actionError}</span>}</form>}
    </>}
  </main>;
}

function SettlementSummary({ snapshot }: { snapshot: Snapshot }) {
  const people = Object.entries(snapshot.by_person ?? {});
  const evidence = (item: Evidence) => <small>{item.start ?? "날짜 없음"} ~ {item.end ?? "날짜 없음"} · {item.amount_manwon == null ? "" : won(item.amount_manwon)} · {item.version ?? item.etag ?? item.updated ?? "버전 없음"} {item.link && <a href={item.link} target="_blank" rel="noreferrer">상세 일정</a>}</small>;
  return <section aria-label="정산 결과"><div className="settlement-metrics"><div><span>총 정산액</span><strong>{won(snapshot.total_amount_manwon)}</strong></div><div><span>총 견적</span><strong>{won(snapshot.quote_total_manwon)}</strong></div><div><span>인건비 비율</span><strong>{ratio(snapshot.labor_ratio_percent)}</strong></div><div><span>장비비</span><strong>{won(snapshot.equipment_total_manwon)}</strong></div><div><span>장비비 비율</span><strong>{ratio(snapshot.equipment_ratio_percent)}</strong></div><div><span>업체비</span><strong>{won(snapshot.vendor_total_manwon)}</strong></div><div><span>세금</span><strong>0만원</strong><small>세금 미계산</small></div><div><span>확인 필요</span><strong>{(snapshot.needs_review ?? []).length}건</strong></div></div><section className="settlement-card"><h2>사람별 합계</h2>{people.length ? <div className="people-list">{people.map(([person, amount]) => <div className="person-row" key={person}><strong>{person}</strong><span>{won(amount)}</span></div>)}</div> : <p className="muted">정산 대상이 없습니다.</p>}</section><section className="settlement-card"><h2>근거 일정</h2>{(snapshot.lines ?? []).length ? <div className="line-list">{snapshot.lines?.map((line, index) => <div className="line-row" key={`${line.event_id}-${line.person_id ?? line.vendor_id}-${index}`}><div><strong>{line.person ?? line.person_id ?? line.vendor_id ?? "미지정"}</strong><small>{line.evidence?.title ?? line.event_id ?? "이벤트 없음"}</small>{line.evidence && evidence({ ...line.evidence, amount_manwon: line.amount_manwon })}</div><span>{won(line.amount_manwon)}</span></div>)}</div> : <p className="muted">내역이 없습니다.</p>}</section><section className="settlement-card"><h2>장비·업체 비용</h2>{[...(snapshot.equipment ?? []).map(item => ({ ...item, label: `장비 ${item.name ?? "품목"}` })), ...(snapshot.vendors ?? []).map(item => ({ ...item, label: `업체 ${item.name ?? "미지정"}` }))].map((item, index) => <div className="line-row" key={`${item.event_id}-${item.label}-${index}`}><div><strong>{item.label}</strong><small>{item.title ?? item.event_id}</small>{evidence(item)}</div><span>{won(item.amount_manwon)}</span></div>)}{!(snapshot.equipment?.length || snapshot.vendors?.length) && <p className="muted">별도 비용이 없습니다.</p>}</section><section className="settlement-card"><h2>확인 필요</h2>{(snapshot.needs_review ?? []).length ? <ul>{snapshot.needs_review?.map((item, index) => <li key={`${item.event_id}-${index}`}>{item.title ?? item.event_id ?? "이벤트"}: {item.reason ?? "확인 필요"}</li>)}</ul> : <p className="muted">확인 필요 항목이 없습니다.</p>}<p>플래그 제외 일정: {snapshot.excluded_event_count ?? 0}건</p></section></section>;
}
