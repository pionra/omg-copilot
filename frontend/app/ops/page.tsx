"use client";

import { useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";
const apiUrl = (path: string) => `${API_BASE}${API_BASE ? "" : "/api"}${path}`;

type Run = { id: string; trigger_type: string; status: string; started_at: string | null; duration_ms: number; failure_reason: string | null; briefing: string | null };
type Schedule = { name: string; hour: number; minute: number; timezone: string };

export default function OpsPage() {
  const [password, setPassword] = useState("");
  const [runs, setRuns] = useState<Run[]>([]);
  const [schedules, setSchedules] = useState<Schedule[]>([]);
  const [scheduleEndpoint, setScheduleEndpoint] = useState("");
  const [manualRunAvailable, setManualRunAvailable] = useState(false);
  const [summary, setSummary] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState("");
  const load = async () => {
    setError("");
    const headers = { "X-Admin-Password": password };
    const [summaryResponse, runsResponse, scheduleResponse] = await Promise.all([fetch(apiUrl("/ops/summary"), { headers }), fetch(apiUrl("/ops/runs"), { headers }), fetch(apiUrl("/ops/schedule"), { headers })]);
    if (!summaryResponse.ok || !runsResponse.ok || !scheduleResponse.ok) { setError("관리자 인증 또는 운영 기록 조회에 실패했습니다."); return; }
    setSummary(await summaryResponse.json());
    setRuns((await runsResponse.json()).runs ?? []);
    const schedule = await scheduleResponse.json();
    setSchedules(schedule.schedules ?? []);
    setScheduleEndpoint(schedule.execution_endpoint ?? "");
    setManualRunAvailable(Boolean(schedule.manual_run_available));
  };
  const runNow = async () => {
    const response = await fetch(apiUrl("/ops/runs"), { method: "POST", headers: { ...{"Content-Type": "application/json"}, "X-Admin-Password": password }, body: JSON.stringify({ trigger: "manual" }) });
    if (!response.ok) { setError("수동 실행 기록에 실패했습니다."); return; }
    await load();
  };
  return <main className="board-shell"><header className="board-header"><div className="board-heading"><p className="eyebrow">OMG OPERATIONS</p><h1>운영 기록</h1><p className="subtitle">예약 실행·동기화·브리핑 상태를 확인합니다. 외부 캘린더 쓰기는 수행하지 않습니다.</p></div></header><section className="detail-card"><label htmlFor="ops-password">관리자 비밀번호</label><input id="ops-password" type="password" value={password} onChange={event => setPassword(event.target.value)} /><button className="primary-button" onClick={load}>조회</button><button className="primary-button" onClick={runNow}>오늘 수동 실행</button>{error ? <p role="alert">{error}</p> : null}</section>{summary ? <section className="detail-card" aria-label="운영 요약"><h2>운영 요약</h2><dl>{Object.entries(summary).filter(([key]) => key !== "priority_counts").map(([key, value]) => <span key={key}><dt>{key}</dt><dd>{typeof value === "object" ? JSON.stringify(value) : String(value)}</dd></span>)}</dl></section> : null}{schedules.length ? <section className="detail-card" aria-label="예약 실행"><h2>예약 실행</h2><p>{manualRunAvailable ? "수동 실행 가능" : "수동 실행 불가"} · 실행 endpoint: {scheduleEndpoint}</p><ul>{schedules.map(schedule => <li key={schedule.name}><strong>{schedule.name}</strong> · {String(schedule.hour).padStart(2, "0")}:{String(schedule.minute).padStart(2, "0")} {schedule.timezone} · {scheduleEndpoint.replace("{name}", schedule.name)}</li>)}</ul></section> : null}<section className="detail-card" aria-label="운영 실행 목록"><h2>실행 기록 ({runs.length}건)</h2>{runs.length ? <ol>{runs.map(run => <li key={run.id}><strong>{run.trigger_type}</strong> · {run.status} · {run.started_at ?? "시간 없음"} · {run.duration_ms}ms{run.failure_reason ? ` · ${run.failure_reason}` : ""}<pre>{run.briefing}</pre></li>)}</ol> : <p>조회된 실행 기록이 없습니다.</p>}</section></main>;
}
