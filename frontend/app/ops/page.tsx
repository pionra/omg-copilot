"use client";

import { useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";
const apiUrl = (path: string) => `${API_BASE}${API_BASE ? "" : "/api"}${path}`;

type Run = { id: string; trigger_type: string; status: string; started_at: string | null; duration_ms: number; failure_reason: string | null; briefing: string | null };
type Schedule = { name: string; hour: number; minute: number; timezone: string };

// Human-readable labels; raw API keys stay out of the screen.
const SUMMARY_FIELDS: [string, string, string][] = [
  ["missing_schedule_count", "누락 있는 일정", "정형화 대상 중 필수 항목 누락"],
  ["upcoming_missing_count", "임박 일정 누락", "가까운 일정 중 누락"],
  ["unanswered_supplement_count", "미응답 보완 요청", "메일 발송 후 응답 없음"],
  ["confirmation_queue_count", "확인 필요 대기", "관리자 승인 대기 변경안"],
  ["caught_error_count_24h", "에이전트 오류 (24시간)", "검증에서 잡힌 오류"],
  ["llm_failure_rate", "LLM 실패율", "GPT 호출 실패 비율"],
  ["last_synced_at", "마지막 동기화", ""],
];
const PRIORITY_LABELS: Record<string, string> = { upcoming_missing: "임박 일정 누락", unanswered_supplement: "미응답 보완 요청", confirmation_queue: "확인 필요 대기", agent_error: "에이전트 오류" };
const TRIGGER_LABELS: Record<string, string> = { scheduled: "예약 실행", manual: "수동 실행" };
const SCHEDULE_LABELS: Record<string, string> = { ops_morning: "아침 브리핑", ops_evening: "저녁 브리핑" };

function kst(value: unknown) {
  if (typeof value !== "string" || !value) return "-";
  const date = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("ko-KR", { timeZone: "Asia/Seoul", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

function formatSummary(key: string, value: unknown) {
  if (value == null) return "-";
  if (key === "last_synced_at") return kst(value);
  if (key === "llm_failure_rate") return `${Math.round(Number(value) * 100)}%`;
  return `${value}건`;
}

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
  return <main className="board-shell"><header className="board-header"><div className="board-heading"><p className="eyebrow">OMG OPERATIONS</p><h1>운영 기록</h1><p className="subtitle">예약 실행·동기화·브리핑 상태를 확인합니다. 외부 캘린더 쓰기는 수행하지 않습니다.</p></div></header><section className="detail-card"><div className="ops-auth"><label htmlFor="ops-password">관리자 비밀번호 (정산 비밀번호 아님)</label><input id="ops-password" type="password" value={password} onChange={event => setPassword(event.target.value)} onKeyDown={event => { if (event.key === "Enter") void load(); }} /></div><button className="primary-button" onClick={load}>조회</button><button className="primary-button" onClick={runNow}>오늘 수동 실행</button>{error ? <p role="alert">{error}</p> : null}</section>{summary ? <section className="detail-card" aria-label="운영 요약"><h2>운영 요약</h2><div className="ops-stats">{SUMMARY_FIELDS.map(([key, label, hint]) => <div className="ops-stat" key={key}><span>{label}</span><strong>{formatSummary(key, summary[key])}</strong>{hint ? <small>{hint}</small> : null}</div>)}</div>{Array.isArray(summary.priority) && summary.priority.length ? <p className="ops-priority">지금 먼저 볼 것: {(summary.priority as string[]).map(item => PRIORITY_LABELS[item] ?? item).join(" → ")}</p> : <p className="ops-priority">지금 먼저 처리할 항목이 없습니다.</p>}</section> : null}{schedules.length ? <section className="detail-card" aria-label="예약 실행"><h2>예약 실행</h2><p>{manualRunAvailable ? "수동 실행 가능" : "수동 실행 불가"} · 실행 endpoint: {scheduleEndpoint}</p><ul>{schedules.map(schedule => <li key={schedule.name}><strong>{SCHEDULE_LABELS[schedule.name] ?? schedule.name}</strong> ({schedule.name}) · {String(schedule.hour).padStart(2, "0")}:{String(schedule.minute).padStart(2, "0")} {schedule.timezone} · {scheduleEndpoint.replace("{name}", schedule.name)}</li>)}</ul></section> : null}<section className="detail-card" aria-label="운영 실행 목록"><h2>실행 기록 ({runs.length}건)</h2>{runs.length ? <ol>{runs.map(run => <li key={run.id}><strong>{TRIGGER_LABELS[run.trigger_type] ?? run.trigger_type}</strong> · {run.status === "success" ? "성공" : run.status === "failure" || run.status === "failed" ? "실패" : run.status} · {kst(run.started_at)} · {run.duration_ms}ms{run.failure_reason ? ` · ${run.failure_reason}` : ""}<pre>{run.briefing}</pre></li>)}</ol> : <p>조회된 실행 기록이 없습니다.</p>}</section></main>;
}
