"use client";

import { useEffect, useMemo, useState } from "react";

type Category = "all" | "중계" | "음향" | "송출";
type EventRow = { event_id: string; title: string; date: string; displayDate?: string; category: string; status: string; source: { event_id: string; title: string; date: string }; summary: { pm?: string | null; flags?: string[] } };
const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";
const categories: { value: Category; label: string }[] = [{ value: "all", label: "전체" }, { value: "중계", label: "중계" }, { value: "음향", label: "음향" }, { value: "송출", label: "송출" }];
const activeStatuses = ["초안", "예정", "확정", "취소예정", "취소"];

export default function Home() {
  const [view, setView] = useState<"date" | "event">("date");
  const [category, setCategory] = useState<Category>("all");
  const [status, setStatus] = useState("all");
  const [events, setEvents] = useState<EventRow[]>([]);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState("");
  useEffect(() => {
    const params = new URLSearchParams();
    if (category !== "all") params.set("category", category);
    if (status !== "all") params.set("status", status);
    const query = params.toString() ? `?${params.toString()}` : "";
    fetch(`${API_BASE}/board/events${query}`)
      .then(async response => { if (!response.ok) throw new Error("일정 동기화 결과를 불러오지 못했습니다."); return response.json(); })
      .then(payload => { setEvents(payload.events); setTotal(payload.total_count); setError(""); })
      .catch(reason => setError(reason instanceof Error ? reason.message : "일정 결과를 불러오지 못했습니다."));
  }, [category, status]);
  const groups = useMemo(() => Object.entries(events.reduce<Record<string, EventRow[]>>((acc, event) => { (acc[event.date] ??= []).push(event); return acc; }, {})), [events]);
  const rows = view === "date" ? groups.flatMap(([date, entries]) => entries.map(event => ({ ...event, displayDate: date }))) : [...events].sort((a, b) => a.title.localeCompare(b.title, "ko"));
  return <main className="board-shell">
    <header className="board-header"><div><p className="eyebrow">OMG OPERATIONS</p><h1>일정 보드</h1><p className="subtitle">M2 임시 저장 동기화 결과 · 원문 추적 가능</p></div><div className="count-card"><strong>{events.length.toLocaleString()}</strong><span>/ {total.toLocaleString()}건 표시</span></div></header>
    <section className="toolbar" aria-label="일정 보드 필터">
      <div className="segmented"><button className={view === "date" ? "selected" : ""} onClick={() => setView("date")}>일자별 보기</button><button className={view === "event" ? "selected" : ""} onClick={() => setView("event")}>이벤트별 보기</button></div>
      <div className="filter-group">{categories.map(item => <button key={item.value} className={category === item.value ? "filter selected" : "filter"} onClick={() => setCategory(item.value)}>{item.label}</button>)}</div>
    </section>
    <section className="status-legend" aria-label="상태 필터"><span className="legend-label">상태</span>{activeStatuses.map(item => <button type="button" className={`badge status-${item} ${status === item ? "selected" : ""}`} key={item} onClick={() => setStatus(status === item ? "all" : item)} aria-pressed={status === item}>{item}</button>)}<span className="badge disabled">보완 요청 · 예정</span><span className="badge disabled">정산 완료 · 예정</span></section>
    {error ? <div className="notice error" role="alert">{error}<small>동기화 후 다시 시도해 주세요.</small></div> : events.length === 0 ? <div className="notice" role="status">선택한 조건에 맞는 일정이 없습니다.</div> : <section className={view === "date" ? "event-list date-view" : "event-list"} aria-label="일정 목록">{rows.map(event => <article className="event-card" key={event.event_id}><div className="event-date">{event.displayDate ?? event.date}</div><div className="event-main"><div className="event-title-row"><h2>{event.title}</h2><span className={`badge status-${event.status}`}>{event.status}</span><span className="badge category">{event.category}</span></div><p className="event-meta">PM {event.summary.pm ?? "미지정"} · event_id <code>{event.event_id}</code></p><details><summary>원문 추적</summary><p>제목: {event.source.title}<br />날짜: {event.source.date}<br />event_id: {event.source.event_id}</p></details></div></article>)}</section>}
  </main>;
}
