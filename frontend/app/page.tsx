"use client";

import { useEffect, useMemo, useState } from "react";
import { displayText, maskSensitiveDisplay } from "../lib/display";

type Category = "all" | "중계" | "음향" | "송출" | "비업무";
type CheckEntry = { field?: string; reason?: string; detail?: string; evidence?: unknown };
const PAST_STATUS = "정형화 전(원본)";
type EventRow = { event_id: string; title: string; date: string; displayDate?: string; category: string; status: string; source: { event_id: string; title: string; date: string }; summary: { pm?: string | null; flags?: string[]; checks?: CheckEntry[]; classification_source?: string | null } };
type MissingEntry = string | { stage?: string | null; item?: string | null; owner?: string | null };
type TimelineEntry = { key: string; label: string; status: string; at?: string | null };
type ConfirmationItem = { id: string; status: string; reason?: string | null; created_at?: string | null; approved_at?: string | null; approved_by?: string | null };
type SupplementRequest = { id: string; stage: string; status: string; missing_items: MissingEntry[]; created_at?: string | null; response_at?: string | null; approved_at?: string | null };
type EventDetail = { source: { event_id: string; title: string; date: unknown; end?: unknown; html_link?: string | null; location: string; description: string }; raw: Record<string, unknown>; normalized: Record<string, unknown>; summary: { status: string; title_status?: string; review_status?: string; missing: MissingEntry[]; missing_count?: number; checks?: CheckEntry[]; flags: string[]; category: string; classification_source?: string | null }; agent_runs?: AgentRun[]; supplement_requests?: SupplementRequest[]; confirmation_items?: ConfirmationItem[]; timeline?: TimelineEntry[] };
type AgentRun = { id: string; agent_name: string; trigger_type: string; status: string; started_at: string | null; finished_at: string | null; input_summary: Record<string, unknown>; output_summary: Record<string, unknown> };
type NormalizationProposal = { event_id: string; previous: Record<string, unknown>; next: Record<string, unknown>; status: string; calendar_updated: boolean; saved_in_app?: boolean; calendar_read_back?: Record<string, unknown> };
type NewEvent = { event_id: string; title: string; received_at: string; source: string; stage: string };
type SupplementHistory = { count: number; items?: { recipient: string; sent_at: string | null; responded_at: string | null; status: string; error?: string | null }[]; request?: { link?: string | null; status: string; stage: string } | null };
// Keep board requests same-origin so Next's /api rewrite preserves the backend contract.
// A direct public backend URL would bypass the rewrite and can serve a stale API shape.
const apiUrl = (path: string) => `/api${path}`;
const categories: { value: Category; label: string }[] = [{ value: "all", label: "전체" }, { value: "중계", label: "중계" }, { value: "음향", label: "음향" }, { value: "송출", label: "송출" }, { value: "비업무", label: "비업무" }];
const activeStatuses = ["초안", "예정", "확정", "취소예정", "취소"];
const SPEC_FIELD_LABELS: Record<string, string> = {
  venue: "장소", setup_dates: "세팅일", setup_people: "세팅 인원",
  rehearsal_dates: "리허설일", rehearsal_people: "리허설 인원", show_dates: "공연일",
  show_day_people: "공연일별 내부 인원", camera_items: "카메라 장비",
  camera_operators: "카메라맨 수", gimbal_operators: "짐벌 운용 인원", assistants: "보조 인력",
  dolly: "달리", lenses: "렌즈", models: "장비 모델", vehicles: "차량", rental: "렌탈",
  own_gear: "자사 장비", recording: "녹화(올빠라)", quote_manwon: "견적(만원)",
  vat_manwon: "부가세(만원)", travel: "출국·귀국",
};

function eventIdFromPath() {
  const match = window.location.pathname.match(/^\/events\/(.+)$/);
  return match ? decodeURIComponent(match[1]) : null;
}

function missingEntryLabel(entry: MissingEntry) {
  if (typeof entry === "string") return entry;
  return [entry.stage, entry.item, entry.owner].filter(Boolean).join(" · ") || "누락 항목(상세 없음)";
}

function checkEntryLabel(entry: CheckEntry) {
  const evidence = typeof entry.evidence === "object" && entry.evidence !== null ? JSON.stringify(entry.evidence) : entry.evidence;
  return [entry.field, entry.reason, entry.detail, evidence].filter(Boolean).join(" · ") || "확인 필요(상세 없음)";
}

function evidenceLabel(value: unknown) {
  if (typeof value === "object" && value !== null) {
    const item = value as { evidence?: unknown; value?: unknown };
    return String(item.evidence ?? item.value ?? JSON.stringify(value));
  }
  return String(value ?? "근거 없음");
}

export default function Home() {
  const [detailId, setDetailId] = useState<string | null>(null);
  const [hydrated, setHydrated] = useState(false);
  const [detail, setDetail] = useState<EventDetail | null>(null);
  const [view, setView] = useState<"date" | "event">("date");
  const [category, setCategory] = useState<Category>("all");
  const [status, setStatus] = useState("all");
  const [events, setEvents] = useState<EventRow[]>([]);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState("");
  const [needsNormalization, setNeedsNormalization] = useState(false);
  const [adminPassword, setAdminPassword] = useState("");
  const [proposal, setProposal] = useState<NormalizationProposal | null>(null);
  const [actionError, setActionError] = useState("");
  const [newEventsTab, setNewEventsTab] = useState(false);
  const [newEvents, setNewEvents] = useState<NewEvent[]>([]);
  const [lastSyncedAt, setLastSyncedAt] = useState<string | null>(null);
  const [newEventsLimitation, setNewEventsLimitation] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  // Already-recorded calendar events stay untouched and hidden; the board shows what came in after the cutoff.
  const [showPast, setShowPast] = useState(false);

  useEffect(() => {
    const syncPath = () => setDetailId(eventIdFromPath());
    syncPath();
    setHydrated(true);
    window.addEventListener("popstate", syncPath);
    return () => window.removeEventListener("popstate", syncPath);
  }, []);
  useEffect(() => {
    if (!detailId) { setDetail(null); return; }
    let active = true;
    fetch(apiUrl(`/board/events/${encodeURIComponent(detailId)}`))
      .then(async response => { if (!response.ok) { const payload = await response.json().catch(() => ({})); throw new Error(payload.detail === "event not found" ? `이벤트를 찾을 수 없습니다: ${payload.event_id ?? detailId}` : "이벤트 상세를 불러오지 못했습니다."); } return response.json(); })
      .then(payload => { if (active) { setDetail(payload); setError(""); } })
      .catch(reason => { if (active) { setDetail(null); setError(reason instanceof Error ? reason.message : "이벤트 상세를 불러오지 못했습니다."); } });
    return () => { active = false; };
  }, [detailId]);
  useEffect(() => {
    if (!hydrated || detailId) return;
    let active = true;
    const params = new URLSearchParams();
    if (category !== "all") params.set("category", category);
    if (status !== "all") params.set("status", status);
    if (needsNormalization) params.set("needs_normalization", "true");
    const query = params.toString() ? `?${params.toString()}` : "";
    setLoading(true);
    fetch(apiUrl(`/board/events${query}`))
      .then(async response => { if (!response.ok) throw new Error("일정 동기화 결과를 불러오지 못했습니다."); return response.json(); })
      .then(payload => { if (active) { setEvents(payload.events); setTotal(payload.total_count); setError(""); } })
      .catch(reason => { if (active) setError(reason instanceof Error ? reason.message : "일정 결과를 불러오지 못했습니다."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [category, status, needsNormalization, detailId, hydrated]);
  useEffect(() => {
    if (!newEventsTab) return;
    let active = true;
    const load = () => fetch(apiUrl("/board/new")).then(response => response.json()).then(payload => { if (active) { setNewEvents(payload.events ?? []); setLastSyncedAt(payload.last_synced_at ?? null); setNewEventsLimitation(payload.limitation ?? null); } }).catch(() => undefined);
    void load();
    const timer = window.setInterval(load, 5000);
    return () => { active = false; window.clearInterval(timer); };
  }, [newEventsTab]);
  const visibleEvents = useMemo(
    () => (showPast || needsNormalization ? events : events.filter(event => event.status !== PAST_STATUS)),
    [events, showPast, needsNormalization],
  );
  const hiddenPastCount = events.length - visibleEvents.length;
  const groups = useMemo(() => Object.entries(visibleEvents.reduce<Record<string, EventRow[]>>((acc, event) => { (acc[event.date] ??= []).push(event); return acc; }, {})), [visibleEvents]);
  const rows = view === "date" ? groups.flatMap(([date, entries]) => entries.map(event => ({ ...event, displayDate: date }))) : [...visibleEvents].sort((a, b) => a.title.localeCompare(b.title, "ko"));
  const openDetail = (eventId: string) => { window.history.pushState({}, "", `/events/${encodeURIComponent(eventId)}`); setDetailId(eventId); setNewEventsTab(false); };
  const goBack = () => { window.history.pushState({}, "", "/"); setDetailId(null); setDetail(null); setError(""); };

  const runNormalization = async (eventId: string) => {
    setActionError("");
    const response = await fetch(apiUrl(`/board/events/${encodeURIComponent(eventId)}/normalize`), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ admin_password: adminPassword }) });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) { setActionError(`정형화 실행이 거절되었습니다: ${payload.detail ?? `HTTP ${response.status}`}`); return; }
    setProposal(payload);
  };
  const decideNormalization = async (approved: boolean) => {
    if (!proposal) return;
    setActionError("");
    const response = await fetch(apiUrl(`/board/events/${encodeURIComponent(proposal.event_id)}/normalize/approve`), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ admin_password: adminPassword, approved }) });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) { setActionError(`정형화 ${approved ? "승인" : "반려"}가 거절되었습니다: ${payload.detail ?? `HTTP ${response.status}`}`); return; }
    setProposal(payload);
  };

  if (detailId) return <main className="board-shell"><button className="back-button" onClick={goBack}>← 일정 보드로 돌아가기</button>{error ? <div className="notice error" role="alert">{error}</div> : detail ? <EventDetailView detail={detail} /> : <div className="notice">상세를 불러오는 중입니다.</div>}</main>;
  return <main className="board-shell">
    <header className="board-header"><div className="board-heading"><p className="eyebrow">OMG OPERATIONS</p><h1>일정 보드</h1><p className="subtitle">중계 일정의 누락 정보를 확인하고 정산 초안을 준비하는 코파일럿입니다. 일정 보드에서 항목을 선택해 원문과 검수 상태를 확인하세요.</p></div><div className="count-card">{loading ? <span>불러오는 중…</span> : <><strong>{visibleEvents.length.toLocaleString()}</strong><span>/ {total.toLocaleString()}건 표시</span></>}</div></header>
    <section className="toolbar" aria-label="일정 보드 필터"><div className="segmented"><button className={view === "date" ? "selected" : ""} onClick={() => setView("date")}>일자별 보기</button><button className={view === "event" ? "selected" : ""} onClick={() => setView("event")}>이벤트별 보기</button></div><div className="filter-group">{categories.map(item => <button key={item.value} className={category === item.value ? "filter selected" : "filter"} onClick={() => setCategory(item.value)}>{item.label}</button>)}<button className={needsNormalization ? "filter selected" : "filter"} onClick={() => setNeedsNormalization(value => !value)}>정형화 필요</button><button className={newEventsTab ? "filter selected" : "filter"} onClick={() => setNewEventsTab(value => !value)}>새로 들어온 일정</button><button className={showPast ? "filter selected" : "filter"} aria-pressed={showPast} onClick={() => setShowPast(value => !value)}>지난 일정 보기</button></div></section>
    {newEventsTab && <section className="detail-card" aria-label="새로 들어온 일정"><p>마지막 동기화 {lastSyncedAt ? new Date(lastSyncedAt).toLocaleTimeString("ko-KR") : "확인 중"}</p>{newEventsLimitation ? null : null}{newEvents.map(event => <article className="event-card" key={event.event_id} onClick={() => openDetail(event.event_id)}><strong>{event.title}</strong><p>{event.received_at} · {event.source} · <span className="badge">{event.stage}</span></p></article>)}</section>}
    {needsNormalization ? <section className="detail-card normalization-controls"><label htmlFor="normalize-password">관리자 비밀번호 (정산 비밀번호 아님)</label><input id="normalize-password" type="password" value={adminPassword} onChange={event => setAdminPassword(event.target.value)} placeholder="실행 시 필요" />{actionError ? <p className="notice error" role="alert">{actionError}</p> : null}{proposal ? <NormalizationProposalView proposal={proposal} onApprove={() => decideNormalization(true)} onReject={() => decideNormalization(false)} /> : <p>정형화 필요 일정에서 정형화 실행을 선택하면 승인 전 변경안을 확인할 수 있습니다.</p>}</section> : null}
    {!newEventsTab && <section className="status-legend" aria-label="상태 필터"><span className="legend-label">상태</span>{activeStatuses.map(item => <button type="button" className={`badge status-${item} ${status === item ? "selected" : ""}`} key={item} onClick={() => setStatus(status === item ? "all" : item)} aria-pressed={status === item}>{item}</button>)}<span className="badge disabled">보완 요청 · 예정</span><span className="badge disabled">정산 완료 · 예정</span></section>}
    {!newEventsTab && (error ? <div className="notice error" role="alert">{error}<small>동기화 후 다시 시도해 주세요.</small></div> : loading ? <div className="notice" role="status">불러오는 중…</div> : visibleEvents.length === 0 ? <div className="notice" role="status">{hiddenPastCount > 0 ? `새로 입력된 일정이 아직 없습니다. 기존 일정 ${hiddenPastCount.toLocaleString()}건은 그대로 두고 숨겼습니다('지난 일정 보기'로 확인).` : "선택한 조건에 맞는 일정이 없습니다."}</div> : <section className={view === "date" ? "event-list date-view" : "event-list"} aria-label="일정 목록">{rows.map(event => <article className="event-card" key={event.event_id} onClick={() => openDetail(event.event_id)}><div className="event-date">{event.displayDate ?? event.date}</div><div className="event-main"><div className="event-title-row"><h2>{displayText(event.title)}</h2><span className={`badge status-${event.status}`}>{event.status}</span><span className="badge category">{event.category}</span></div><p className="event-meta">PM {event.summary.pm ?? "미지정"} · 분류 출처 {event.summary.classification_source ?? "rules"} · event_id <code>{event.event_id}</code></p>{event.summary.checks?.map((check, index) => <p key={index} className="notice">확인 필요: {checkEntryLabel(check)}</p>)}{needsNormalization ? <button type="button" className="secondary-button" onClick={eventClick => { eventClick.stopPropagation(); void runNormalization(event.event_id); }}>정형화 실행</button> : null}<details onClick={eventClick => eventClick.stopPropagation()}><summary>원문 추적</summary><p>제목: {event.source.title}<br />날짜: {event.source.date}<br />event_id: {event.source.event_id}</p></details></div></article>)}</section>)}
  </main>;
}

function NormalizationProposalView({ proposal, onApprove, onReject }: { proposal: NormalizationProposal; onApprove: () => void; onReject: () => void }) {
  const keys = Array.from(new Set([...Object.keys(proposal.previous), ...Object.keys(proposal.next)]));
  const changed = keys.filter(key => JSON.stringify(proposal.previous[key]) !== JSON.stringify(proposal.next[key]));
  return <div className="normalization-proposal" aria-label="정형화 변경안"><p><strong>변경안 상태:</strong> {proposal.status}</p><div className="field-diff"><div><h3>이전 결과</h3>{changed.length ? changed.map(key => <p key={`before-${key}`}><code>{key}</code>: {displayText(maskSensitiveDisplay(proposal.previous[key], { key }))}</p>) : <p>변경 없음</p>}</div><div><h3>새 결과</h3>{changed.length ? changed.map(key => <p key={`after-${key}`}><code>{key}</code>: {displayText(maskSensitiveDisplay(proposal.next[key], { key }))}</p>) : <p>변경 없음</p>}</div></div>{proposal.status === "pending_approval" ? <div className="assistant-link"><button type="button" className="primary-button" onClick={onApprove}>앱에 정형화 결과 저장(캘린더 원문은 그대로)</button><button type="button" className="secondary-button" onClick={onReject}>반려</button></div> : proposal.status === "approved" ? <p role="status">앱에 정형화 결과 저장(캘린더 원문은 그대로)</p> : <p role="status">반려됨 · 캘린더 원문은 변경되지 않았습니다.</p>}</div>;
}

function EventDetailView({ detail }: { detail: EventDetail }) {
  const [runs, setRuns] = useState<AgentRun[]>(detail.agent_runs ?? []);
  const [supplements, setSupplements] = useState<SupplementHistory | null>(null);
  const [showJson, setShowJson] = useState(false);
  const [activeEvidence, setActiveEvidence] = useState<string | null>(null);
  const [logFilter, setLogFilter] = useState("all");
  const [adminPassword, setAdminPassword] = useState("");
  const [sendPassword, setSendPassword] = useState("");
  const [sendError, setSendError] = useState("");
  const [normalizing, setNormalizing] = useState(false);
  const isRaw = detail.normalized.review_status === "not_normalized";
  useEffect(() => {
    let active = true;
    const load = () => fetch(apiUrl(`/agent-runs?event_id=${encodeURIComponent(detail.source.event_id)}`)).then(response => response.json()).then(payload => { if (active) setRuns(payload.runs ?? []); }).catch(() => { if (active) setRuns([]); });
    load();
    if (isRaw) return () => { active = false; };
    const timer = window.setInterval(load, 5000);
    return () => { active = false; window.clearInterval(timer); };
  }, [detail.source.event_id, isRaw]);
  useEffect(() => {
    fetch(apiUrl(`/board/events/${encodeURIComponent(detail.source.event_id)}/supplements`))
      .then(response => response.json()).then(payload => setSupplements(payload)).catch(() => setSupplements(null));
  }, [detail.source.event_id]);
  const formatDate = (value: unknown) => {
    const raw = typeof value === "object" && value !== null ? (value as { date?: string }).date : String(value ?? "");
    if (!raw) return "날짜 없음";
    const date = new Date(`${raw}T00:00:00Z`);
    return `${raw}(${date.toLocaleDateString("ko-KR", { weekday: "short", timeZone: "Asia/Seoul" }).replace("요일", "")})`;
  };
  const formatDateRange = (startValue: unknown, endValue: unknown) => {
    const startRaw = typeof startValue === "object" && startValue !== null ? (startValue as { date?: string }).date : String(startValue ?? "");
    const endRaw = typeof endValue === "object" && endValue !== null ? (endValue as { date?: string }).date : String(endValue ?? "");
    if (!startRaw || !endRaw || !/^\d{4}-\d{2}-\d{2}$/.test(startRaw) || !/^\d{4}-\d{2}-\d{2}$/.test(endRaw)) return formatDate(startValue);
    const endDate = new Date(`${endRaw}T00:00:00Z`);
    endDate.setUTCDate(endDate.getUTCDate() - 1);
    const displayEndRaw = endDate.toISOString().slice(0, 10);
    if (displayEndRaw === startRaw) return formatDate(startValue);
    const weekday = (raw: string) => new Date(`${raw}T00:00:00Z`).toLocaleDateString("ko-KR", { weekday: "short", timeZone: "Asia/Seoul" }).replace("요일", "");
    return `${startRaw}(${weekday(startRaw)}) ~ ${displayEndRaw.slice(5)}(${weekday(displayEndRaw)})`;
  };
  const date = formatDateRange(detail.source.date, detail.source.end);
  const normalizedEntries = Object.entries(detail.normalized).filter(([key]) => key in SPEC_FIELD_LABELS);
  const evidence = detail.normalized.evidence as Record<string, unknown> | undefined;
  const confidence = detail.normalized.confidence as Record<string, number> | undefined;
  const visibleRuns = logFilter === "all" ? runs : runs.filter(run => logFilter === "caught_error" ? Boolean(run.output_summary.caught_error) : run.status === logFilter);
  const timeline = (detail.timeline ?? []).map(item => {
    const classificationDone = ["gpt", "rules"].includes(String(detail.summary.classification_source ?? "").toLowerCase()) && /classif|분류/i.test(item.key + item.label);
    const reviewDone = Boolean(detail.summary.review_status || detail.normalized.review_status) && /review|검수/i.test(item.key + item.label);
    return classificationDone || reviewDone ? { ...item, status: "completed" } : item;
  });
  const agentNames: Record<string, string> = { supplement_request: "보완 요청", calendar_sync: "캘린더 동기화", collector_parser: "분류 에이전트", review_supplement: "누락 검수 에이전트", intake: "1단계", approved: "승인 완료", written: "반영됨", settlement_review: "정산 검토 에이전트", writeback: "캘린더 반영 에이전트" };
  const stageNames: Record<string, string> = { supplement_request: "보완 요청", calendar_sync: "캘린더 동기화", collector_parser: "분류 에이전트", review_supplement: "누락 검수 에이전트", intake: "1단계" };
  const statusNames: Record<string, string> = { approved: "승인 완료", written: "반영됨", success: "성공", calendar_sync: "캘린더 동기화", pending: "대기", running: "실행 중", failed: "실패" };
  const stageLabel = (value: string) => stageNames[value] || value;
  const statusLabel = (value: string) => statusNames[value] || value;
  const formatKst = (value: string | null | undefined) => {
    if (!value) return "시간 없음";
    const normalized = /(?:Z|[+-]\d{2}:?\d{2})$/.test(value) ? value : `${value}Z`;
    return new Date(normalized).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", hour12: false, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
  };
  const runSummary = (run: AgentRun) => { const output = run.output_summary; if (output.caught_error) return "오류 확인 필요"; if (typeof output.missing_count === "number") return `누락 ${output.missing_count}건 · 확인 ${Number(output.check_count ?? 0)}건`; if (output.execution === "classification") return `분류 완료 · ${String(output.provider ?? "규칙")}`; return statusNames[run.status] ?? run.status; };
  const supplementItems = detail.supplement_requests?.length
    ? detail.supplement_requests.map(item => <li key={item.id}>보완 요청 · {stageLabel(item.stage)} · {statusLabel(item.status)} · {formatKst(item.created_at)}</li>)
    : (supplements?.items ?? []).map((item, index) => <li key={index}>{item.recipient} · {formatKst(item.sent_at)} · 응답 {item.responded_at ? "있음" : "없음"} · {statusLabel(item.status)}</li>);
  const confirmationItems = (detail.confirmation_items ?? []).map(item => <li key={item.id}>확인 필요 · {statusLabel(item.status)} · {item.reason || "사유 없음"}</li>);
  const normalize = async () => {
    setNormalizing(true);
    await fetch(apiUrl(`/board/events/${encodeURIComponent(detail.source.event_id)}/normalize`), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ admin_password: adminPassword }) });
    window.location.reload();
  };
  const sendSupplement = async () => {
    setSendError("");
    const response = await fetch(apiUrl(`/board/events/${encodeURIComponent(detail.source.event_id)}/supplement-request`), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ admin_password: sendPassword }) });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) { setSendError(payload.detail ?? "보완 요청을 보내지 못했습니다."); return; }
    setSupplements(await fetch(apiUrl(`/board/events/${encodeURIComponent(detail.source.event_id)}/supplements`)).then(result => result.json()));
    setSendPassword("");
  };
  // Older callers may omit the denormalized count; derive it from the
  // contract's missing list so the badge never reports a false zero.
  const missingCount = detail.summary.missing_count ?? detail.summary.missing.length;
  const reviewLabel = isRaw ? "검수 전" : missingCount ? `보완 필요 ${missingCount}건` : "누락 0";
  return <section aria-label="이벤트 상세" className="detail-view"><header className="detail-header"><div><h1>{displayText(detail.source.title)}</h1><p className="subtitle">원본 일정 ID <code>{detail.source.event_id}</code></p></div><div className="badge-stack"><span className={`badge status-${detail.summary.title_status ?? detail.summary.status}`}>제목 · {detail.summary.title_status ?? detail.summary.status}</span><span className={`badge ${missingCount ? "review-warning" : "review-ok"}`}>검수 · {reviewLabel}</span></div></header>
    <section className="detail-card timeline-card"><h2>처리 타임라인 {!isRaw && <small>실제 기록 기준 · 자동 새로고침 5초</small>}</h2>{isRaw ? <p>정형화 전 — 자동 처리 대상 아님</p> : <ol className="process-timeline">{timeline.map(item => <li className={item.status === "completed" ? "done" : item.status === "failed" ? "failed" : ""} key={item.key}><span>{item.status === "completed" ? "✓" : item.status === "failed" ? "!" : "·"}</span><strong>{item.label}</strong><small>{item.at ? formatKst(item.at) : item.status === "failed" ? "실패" : "대기"}</small></li>)}</ol>}</section>
    <div className="detail-grid"><section className="detail-card"><h2>원문</h2><dl><dt>제목</dt><dd>{displayText(detail.source.title)}</dd><dt>날짜</dt><dd>{date}</dd><dt>위치</dt><dd>{displayText(detail.source.location)}</dd><dt>설명</dt><dd>{displayText(detail.source.description)}</dd></dl>{detail.source.html_link && <div className="calendar-link"><a className="secondary-button" href={detail.source.html_link} target="_blank" rel="noreferrer">구글캘린더에서 열기</a></div>}</section><section className="detail-card"><h2>상태·누락 요약</h2>{isRaw ? <p>정형화 전(원본) · 검수하지 않음</p> : <><p><span className="badge category">{detail.summary.category}</span> <span className="badge">분류 출처 {detail.summary.classification_source ?? "rules"}</span></p><h3>누락 근거</h3>{detail.summary.missing.length ? <ul>{detail.summary.missing.map((item, index) => <li key={`${missingEntryLabel(item)}-${index}`}>{missingEntryLabel(item)}</li>)}</ul> : <p>누락 0 · 확정 가능</p>}<h3>확인 필요</h3>{detail.summary.checks?.length ? <ul>{detail.summary.checks.map((item, index) => <li key={index}>{checkEntryLabel(item)}</li>)}</ul> : <p>없음</p>}</>}</section></div>
    {isRaw && <section className="detail-card"><h2>정형화 결과</h2><p>아직 정형화하지 않았습니다</p><label htmlFor="detail-admin-password">관리자 비밀번호 (정산 비밀번호 아님)</label><input id="detail-admin-password" type="password" value={adminPassword} onChange={event => setAdminPassword(event.target.value)} placeholder="정형화 실행 시 필요" /><button type="button" className="primary-button" disabled={normalizing} onClick={() => void normalize()}>정형화 실행</button></section>}
    {!isRaw && <section className="detail-card"><div className="section-heading"><h2>정형화 결과</h2><button type="button" className="secondary-button" onClick={() => setShowJson(value => !value)}>{showJson ? "카드 보기" : "JSON 보기"}</button></div>{showJson ? <pre>{JSON.stringify(maskSensitiveDisplay(detail.normalized), null, 2)}</pre> : <div className="normalized-grid">{normalizedEntries.map(([key, value]) => <button type="button" className={`field-card ${activeEvidence === key ? "active" : ""}`} key={key} onClick={() => setActiveEvidence(activeEvidence === key ? null : key)}><strong>{SPEC_FIELD_LABELS[key]}</strong><span>{displayText(value, key)}</span><small>{evidenceLabel(maskSensitiveDisplay(evidence?.[key], { key }))}</small><em>{confidence?.[key] == null ? "확인 필요" : `신뢰도 ${confidence[key]}`}</em>{key.includes("ratio") || key.includes("total") ? <b>코드 계산</b> : null}</button>)}</div>}</section>}
    <section className="detail-card" aria-label="에이전트 처리 로그"><div className="section-heading"><h2>에이전트 처리 로그</h2><select aria-label="로그 필터" value={logFilter} onChange={event => setLogFilter(event.target.value)}><option value="all">전체</option><option value="success">성공</option><option value="caught_error">오류 확인 필요</option></select></div>{visibleRuns.length ? <ol className="agent-run-list">{visibleRuns.map(run => <li key={run.id}><div className="run-heading"><strong>{agentNames[run.agent_name] ?? run.agent_name}</strong><span className="badge">{statusNames[run.status] ?? run.status}</span><span className="badge">{runSummary(run)}</span></div><small>{formatKst(run.started_at)} · {statusNames[run.trigger_type] ?? run.trigger_type}</small><details><summary>원본 JSON</summary><pre>{JSON.stringify(maskSensitiveDisplay(run.output_summary), null, 2)}</pre></details></li>)}</ol> : <p>이 이벤트의 처리 로그가 없습니다.</p>}</section>
    <section className="detail-card" aria-label="보완 요청 기록"><div className="section-heading"><h2>다음 행동</h2><a className="secondary-button" href={`/assistant?event_id=${encodeURIComponent(detail.source.event_id)}`}>입력 비서로 수정</a></div>{supplementItems.length ? <ul>{supplementItems}</ul> : <p>보완 요청 기록이 없습니다.</p>}{confirmationItems.length ? <><h3>확인 필요 기록</h3><ul>{confirmationItems}</ul></> : null}{supplements?.request?.link && <a className="secondary-button" href={supplements.request.link} target="_blank" rel="noreferrer">보완 링크 열기</a>}<label htmlFor="send-supplement-password">관리자 비밀번호 (정산 비밀번호 아님)</label><input id="send-supplement-password" type="password" value={sendPassword} onChange={event => setSendPassword(event.target.value)} /><button type="button" className="primary-button" disabled={!sendPassword} onClick={() => void sendSupplement()}>보완 요청 보내기</button>{sendError && <p className="notice error" role="alert">{sendError}</p>}</section>
  </section>;
}
