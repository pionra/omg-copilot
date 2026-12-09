"use client";

import { useEffect, useMemo, useState } from "react";

type Category = "all" | "중계" | "음향" | "송출";
type EventRow = { event_id: string; title: string; date: string; displayDate?: string; category: string; status: string; source: { event_id: string; title: string; date: string }; summary: { pm?: string | null; flags?: string[] } };
type MissingEntry = string | { stage?: string | null; item?: string | null; owner?: string | null };
type EventDetail = { source: { event_id: string; title: string; date: unknown; location: string; description: string }; raw: Record<string, unknown>; normalized: Record<string, unknown>; summary: { status: string; category: string; missing: MissingEntry[]; flags: string[] } };
type AgentRun = { id: string; agent_name: string; trigger_type: string; status: string; started_at: string | null; finished_at: string | null; input_summary: Record<string, unknown>; output_summary: Record<string, unknown> };
const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";
const DEMO_PASSWORD = process.env.NEXT_PUBLIC_SETTLEMENT_DEMO_PASSWORD ?? "";
const apiUrl = (path: string) => `${API_BASE}${API_BASE ? "" : "/api"}${path}`;
const categories: { value: Category; label: string }[] = [{ value: "all", label: "전체" }, { value: "중계", label: "중계" }, { value: "음향", label: "음향" }, { value: "송출", label: "송출" }];
const activeStatuses = ["초안", "예정", "확정", "취소예정", "취소"];

function eventIdFromPath() {
  const match = window.location.pathname.match(/^\/events\/(.+)$/);
  return match ? decodeURIComponent(match[1]) : null;
}

function missingEntryLabel(entry: MissingEntry) {
  if (typeof entry === "string") return entry;
  return [entry.stage, entry.item, entry.owner].filter(Boolean).join(" · ") || "누락 항목(상세 없음)";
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
    const query = params.toString() ? `?${params.toString()}` : "";
    fetch(apiUrl(`/board/events${query}`))
      .then(async response => { if (!response.ok) throw new Error("일정 동기화 결과를 불러오지 못했습니다."); return response.json(); })
      .then(payload => { if (active) { setEvents(payload.events); setTotal(payload.total_count); setError(""); } })
      .catch(reason => { if (active) setError(reason instanceof Error ? reason.message : "일정 결과를 불러오지 못했습니다."); });
    return () => { active = false; };
  }, [category, status, detailId, hydrated]);
  const groups = useMemo(() => Object.entries(events.reduce<Record<string, EventRow[]>>((acc, event) => { (acc[event.date] ??= []).push(event); return acc; }, {})), [events]);
  const rows = view === "date" ? groups.flatMap(([date, entries]) => entries.map(event => ({ ...event, displayDate: date }))) : [...events].sort((a, b) => a.title.localeCompare(b.title, "ko"));
  const openDetail = (eventId: string) => { window.history.pushState({}, "", `/events/${encodeURIComponent(eventId)}`); setDetailId(eventId); };
  const goBack = () => { window.history.pushState({}, "", "/"); setDetailId(null); setDetail(null); setError(""); };

  if (detailId) return <main className="board-shell"><button className="back-button" onClick={goBack}>← 일정 보드로 돌아가기</button>{error ? <div className="notice error" role="alert">{error}</div> : detail ? <EventDetailView detail={detail} /> : <div className="notice">상세를 불러오는 중입니다.</div>}</main>;
  return <main className="board-shell">
    <header className="board-header"><div className="board-heading"><p className="eyebrow">OMG OPERATIONS</p><h1>일정 보드</h1><p className="subtitle">중계 일정의 누락 정보를 확인하고 정산 초안을 준비하는 코파일럿입니다. 일정 보드에서 항목을 선택해 원문과 검수 상태를 확인하세요.</p><div className="assistant-link"><a className="primary-button" href="/assistant">입력 비서</a><a className="primary-button" href="/ops">운영 기록</a></div>{DEMO_PASSWORD ? <p className="demo-password">정산 데모 비밀번호: <code>{DEMO_PASSWORD}</code></p> : null}</div><div className="count-card"><strong>{events.length.toLocaleString()}</strong><span>/ {total.toLocaleString()}건 표시</span></div></header>
    <section className="toolbar" aria-label="일정 보드 필터"><div className="segmented"><button className={view === "date" ? "selected" : ""} onClick={() => setView("date")}>일자별 보기</button><button className={view === "event" ? "selected" : ""} onClick={() => setView("event")}>이벤트별 보기</button></div><div className="filter-group">{categories.map(item => <button key={item.value} className={category === item.value ? "filter selected" : "filter"} onClick={() => setCategory(item.value)}>{item.label}</button>)}</div></section>
    <section className="status-legend" aria-label="상태 필터"><span className="legend-label">상태</span>{activeStatuses.map(item => <button type="button" className={`badge status-${item} ${status === item ? "selected" : ""}`} key={item} onClick={() => setStatus(status === item ? "all" : item)} aria-pressed={status === item}>{item}</button>)}<span className="badge disabled">보완 요청 · 예정</span><span className="badge disabled">정산 완료 · 예정</span></section>
    {error ? <div className="notice error" role="alert">{error}<small>동기화 후 다시 시도해 주세요.</small></div> : events.length === 0 ? <div className="notice" role="status">선택한 조건에 맞는 일정이 없습니다.</div> : <section className={view === "date" ? "event-list date-view" : "event-list"} aria-label="일정 목록">{rows.map(event => <article className="event-card" key={event.event_id} onClick={() => openDetail(event.event_id)}><div className="event-date">{event.displayDate ?? event.date}</div><div className="event-main"><div className="event-title-row"><h2>{event.title}</h2><span className={`badge status-${event.status}`}>{event.status}</span><span className="badge category">{event.category}</span></div><p className="event-meta">PM {event.summary.pm ?? "미지정"} · event_id <code>{event.event_id}</code></p><details onClick={eventClick => eventClick.stopPropagation()}><summary>원문 추적</summary><p>제목: {event.source.title}<br />날짜: {event.source.date}<br />event_id: {event.source.event_id}</p></details></div></article>)}</section>}
  </main>;
}

function EventDetailView({ detail }: { detail: EventDetail }) {
  const [runs, setRuns] = useState<AgentRun[]>([]);
  useEffect(() => {
    fetch(apiUrl(`/agent-runs?event_id=${encodeURIComponent(detail.source.event_id)}`))
      .then(response => response.json()).then(payload => setRuns(payload.runs ?? [])).catch(() => setRuns([]));
  }, [detail.source.event_id]);
  const date = typeof detail.source.date === "object" && detail.source.date !== null ? JSON.stringify(detail.source.date) : String(detail.source.date ?? "");
  return <section aria-label="이벤트 상세" className="detail-view"><header className="detail-header"><div><p className="eyebrow">EVENT DETAIL · READ ONLY</p><h1>{detail.source.title}</h1><p className="subtitle">source event_id <code>{detail.source.event_id}</code></p></div><span className={`badge status-${detail.summary.status}`}>{detail.summary.status}</span></header><div className="detail-grid"><section className="detail-card"><h2>원문</h2><dl><dt>title</dt><dd>{detail.source.title}</dd><dt>date</dt><dd>{date}</dd><dt>location</dt><dd>{detail.source.location || "(없음)"}</dd><dt>description</dt><dd>{detail.source.description || "(없음)"}</dd><dt>event_id</dt><dd><code>{detail.source.event_id}</code></dd></dl></section><section className="detail-card"><h2>상태·누락 요약</h2><p><span className={`badge status-${detail.summary.status}`}>{detail.summary.status}</span> <span className="badge category">{detail.summary.category}</span></p><h3>누락 근거</h3>{detail.summary.missing.length ? <ul>{detail.summary.missing.map((item, index) => <li key={`${missingEntryLabel(item)}-${index}`}>{missingEntryLabel(item)}</li>)}</ul> : <p>현재 기록된 누락 항목이 없습니다.</p>}<h3>flags</h3><p>{detail.summary.flags.length ? detail.summary.flags.join(", ") : "없음"}</p></section></div><section className="detail-card" aria-label="에이전트 처리 로그"><h2>에이전트 처리 로그</h2>{runs.length ? <ol>{runs.map(run => <li key={run.id}><strong>{run.agent_name}</strong> · {run.status} · {run.trigger_type} · {run.started_at ?? "시간 없음"}<br /><small>{JSON.stringify(run.output_summary)}</small></li>)}</ol> : <p>이 이벤트의 처리 로그가 없습니다.</p>}</section><div className="detail-card"><h2>normalized</h2><pre>{JSON.stringify(detail.normalized, null, 2)}</pre></div><details className="detail-card"><summary>raw 원문 JSON</summary><pre>{JSON.stringify(detail.raw, null, 2)}</pre></details></section>;
}
