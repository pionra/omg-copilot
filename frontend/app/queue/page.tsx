"use client";

import { useCallback, useEffect, useState } from "react";
import { displayText } from "../../lib/display";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "/api";

type Plan = Record<string, { before: string; after: string }>;
type QueueItem = {
  id: string;
  event_id: string;
  google_event_id?: string | null;
  event_title?: string | null;
  event_start?: string | null;
  status: string;
  reason: string;
  source?: string;
  approval_route?: string | null;
  approval_reasons?: string[];
  change_plan?: Plan;
  input_original?: string;
  inputter?: string | null;
  approved_by?: string | null;
  approved_at?: string | null;
  created_at?: string | null;
  attempt_count?: number;
  error?: string | null;
};

const FIELD_LABELS: Record<string, string> = { summary: "제목", location: "위치 칸", description: "설명" };
const STATUS_LABELS: Record<string, string> = {
  pending: "승인 대기",
  write_failed: "반영 실패",
  needs_confirmation: "확인 필요",
  deferred: "보류",
  rejected: "반려됨",
  written: "반영됨",
};

// The server stores UTC without a zone marker; read it as UTC and show Korean time.
function when(value?: string | null) {
  if (!value) return "";
  const hasZone = /[zZ]|[+-]\d\d:?\d\d$/.test(value);
  const date = new Date(hasZone ? value : `${value}Z`);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("ko-KR", { timeZone: "Asia/Seoul", dateStyle: "short", timeStyle: "short" });
}

export default function QueuePage() {
  const [scope, setScope] = useState<"pending" | "all">("pending");
  const [items, setItems] = useState<QueueItem[]>([]);
  const [password, setPassword] = useState("");
  const [authenticated, setAuthenticated] = useState(false);
  const [approver, setApprover] = useState("관리자");
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async (next = scope) => {
    setError("");
    try {
      const response = await fetch(`${API_BASE}/confirmation-queue?scope=${next}`);
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail ?? "확인 필요 목록을 불러오지 못했습니다.");
      setItems(Array.isArray(payload.items) ? payload.items : []);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "확인 필요 목록을 불러오지 못했습니다."); }
  }, [scope]);

  useEffect(() => { void load(); }, [load]);

  async function approve(item: QueueItem) {
    if (!password) { setError("관리자 비밀번호를 먼저 입력하세요."); return; }
    setBusy(item.id); setError(""); setMessage("");
    try {
      const response = await fetch(`${API_BASE}/confirmation-queue/${encodeURIComponent(item.id)}/approve`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ admin_password: password, approved_by: approver || "관리자" }) });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(response.status === 403 ? "관리자 비밀번호가 올바르지 않습니다." : payload.detail ?? "승인에 실패했습니다.");
      if (payload.status !== "written") throw new Error(`캘린더 반영에 실패했습니다: ${payload.error ?? payload.status}`);
      setAuthenticated(true);
      setMessage(`승인했습니다. 캘린더에 반영됨 (버전 v${payload.version_number}).`);
      await load();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "승인에 실패했습니다."); }
    finally { setBusy(null); }
  }

  async function reject(item: QueueItem) {
    const reason = (reasons[item.id] ?? "").trim();
    if (!password) { setError("관리자 비밀번호를 먼저 입력하세요."); return; }
    if (!reason) { setError("반려 사유를 입력하세요."); return; }
    setBusy(item.id); setError(""); setMessage("");
    try {
      const response = await fetch(`${API_BASE}/confirmation-queue/${encodeURIComponent(item.id)}/decision`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ admin_password: password, decision: "rejected", reason, decided_by: approver || "관리자" }) });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(response.status === 403 ? "관리자 비밀번호가 올바르지 않습니다." : payload.detail ?? "반려에 실패했습니다.");
      setAuthenticated(true);
      setMessage("반려했습니다. 캘린더는 바뀌지 않습니다.");
      await load();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "반려에 실패했습니다."); }
    finally { setBusy(null); }
  }

  return <main className="queue-shell">
    <p className="eyebrow">HUMAN CHECKPOINT</p>
    <h1>확인 필요</h1>
    <p className="subtitle">금액·인원이 바뀌는 변경안만 여기서 관리자가 승인합니다. 장소·날짜 같은 나머지 보완은 담당자 확인 후 자동으로 반영되고, 기록은 &lsquo;전체 기록&rsquo;에서 볼 수 있습니다.</p>
    <section className="queue-auth" aria-label="관리자 확인">
      <div><label htmlFor="queue-password">관리자 비밀번호 (정산 비밀번호 아님)</label><input id="queue-password" type="password" autoComplete="current-password" value={password} onChange={event => { setPassword(event.target.value); setAuthenticated(false); }} /></div>
      <div><label htmlFor="queue-approver">확인자 이름</label><input id="queue-approver" value={approver} onChange={event => setApprover(event.target.value)} /></div>
    </section>
    <div className="queue-filter" role="group" aria-label="목록 범위">
      <button type="button" className={scope === "pending" ? "selected" : undefined} onClick={() => setScope("pending")}>승인 대기</button>
      <button type="button" className={scope === "all" ? "selected" : undefined} onClick={() => setScope("all")}>전체 기록</button>
      <button type="button" onClick={() => void load()}>새로고침</button>
    </div>
    {error && <div className="notice error" role="alert">{error}</div>}
    {message && <div className="notice success" role="status">{message}</div>}
    {items.length === 0 && !error && <div className="notice" role="status">{scope === "pending" ? "승인을 기다리는 변경안이 없습니다." : "기록이 없습니다."}</div>}
    {items.map(item => {
      const actionable = item.status === "pending" || item.status === "write_failed";
      const plan = Object.entries(item.change_plan ?? {});
      const reveal = authenticated;
      return <article className="queue-item" key={item.id} aria-label={`변경안 ${displayText(item.event_title ?? item.event_id, undefined, reveal)}`}>
        <header>
          <h2>{displayText(item.event_title ?? item.event_id, undefined, reveal)}</h2>
          <div className="queue-meta">
            <span className={`badge ${item.status === "written" ? "status-확정" : item.status === "rejected" ? "status-취소" : "status-예정"}`}>{STATUS_LABELS[item.status] ?? item.status}</span>
            <span>{item.source ?? "변경안"}</span>
            {item.event_start && <span>{item.event_start.slice(0, 10)}</span>}
            {item.created_at && <span>접수 {when(item.created_at)}</span>}
            {item.inputter && <span>입력 {item.inputter}</span>}
          </div>
        </header>
        {item.approval_route === "auto" ? <p className="muted">자동 반영 대상(금액·인원 변경 없음)</p> : (item.approval_reasons ?? []).length > 0 && <div className="queue-reasons" aria-label="관리자 확인 이유">{item.approval_reasons?.map(reason => <span key={reason}>{reason}</span>)}</div>}
        {item.input_original && <p><strong>담당자 원문:</strong> {displayText(item.input_original, undefined, reveal)}</p>}
        {plan.length > 0 ? plan.map(([field, change]) => <div className="diff-row" key={field}><strong>{FIELD_LABELS[field] ?? field}</strong><pre aria-label={`${FIELD_LABELS[field] ?? field} 변경 전`}>{displayText(change.before, field, reveal)}</pre><pre className="after" aria-label={`${FIELD_LABELS[field] ?? field} 변경 후`}>{displayText(change.after, field, reveal)}</pre></div>) : <p className="muted">{item.reason}</p>}
        {item.approved_by && <p className="muted">{item.status === "written" ? "반영" : "결정"}: {item.approved_by}{item.approved_at ? ` · ${when(item.approved_at)}` : ""}</p>}
        {item.status === "rejected" && item.error && <p className="muted">반려 사유: {item.error}</p>}
        {item.status === "write_failed" && item.error && <p className="notice error">반영 실패: {item.error}</p>}
        {actionable && <div className="queue-actions">
          <button type="button" className="approve" onClick={() => void approve(item)} disabled={busy === item.id}>{busy === item.id ? "처리 중…" : item.status === "write_failed" ? "다시 반영" : "승인하고 캘린더 반영"}</button>
          <input aria-label="반려 사유" placeholder="반려 사유 (반려할 때 필수)" value={reasons[item.id] ?? ""} onChange={event => setReasons(current => ({ ...current, [item.id]: event.target.value }))} />
          <button type="button" className="reject" onClick={() => void reject(item)} disabled={busy === item.id}>반려</button>
        </div>}
      </article>;
    })}
  </main>;
}
