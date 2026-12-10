"use client";

import { useRef, useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";
const apiUrl = (path: string) => `${API_BASE}${API_BASE ? "" : "/api"}${path}`;
type Candidate = { id: string; summary: string; start?: { date?: string } };
type Preview = { status: string; candidates?: Candidate[]; selection_required?: boolean; event_id?: string; source_version_id?: string; transcript?: string; change?: { change_type: string; fields: Record<string, unknown>; confidence: Record<string, number>; needs_confirmation: string[] }; before?: Record<string, unknown>; after?: Record<string, unknown>; fallback?: boolean; fallback_reason?: string; approval_status?: string; approval_enabled?: boolean; calendar_writeback?: boolean; total_camera_count?: number; camera_check?: string; updated?: string; etag?: string };

export default function AssistantPage() {
  const selectedEventId = typeof window === "undefined" ? undefined : new URLSearchParams(window.location.search).get("event_id") ?? undefined;
  const [password, setPassword] = useState("");
  const [text, setText] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [recording, setRecording] = useState(false);
  const recorder = useRef<MediaRecorder | null>(null);
  const chunks = useRef<Blob[]>([]);

  const previewText = async (selectedEventId?: string) => {
    setBusy(true); setError("");
    try {
      const response = await fetch(apiUrl("/input-assistant/preview"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ admin_password: password, text, selected_event_id: selectedEventId }) });
      const payload = await response.json(); if (!response.ok) throw new Error(payload.detail ?? "미리보기를 만들지 못했습니다.");
      setPreview(payload);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "입력을 처리하지 못했습니다."); } finally { setBusy(false); }
  };

  const uploadAudio = async (audio: Blob, filename: string) => {
    setBusy(true); setError("");
    try {
      const form = new FormData(); form.append("admin_password", password); form.append("audio", audio, filename);
      const response = await fetch(apiUrl("/input-assistant/audio"), { method: "POST", body: form });
      const payload = await response.json(); if (!response.ok) throw new Error(payload.detail ?? "음성 인식에 실패했습니다. 텍스트 입력을 사용해 주세요.");
      setText(payload.transcript ?? "");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "음성 인식에 실패했습니다."); } finally { setBusy(false); }
  };

  const startRecording = async () => {
    if (!("MediaRecorder" in window) || !navigator.mediaDevices?.getUserMedia) { setError("이 브라우저는 MediaRecorder를 지원하지 않습니다. 텍스트 입력을 사용해 주세요."); return; }
    try { const stream = await navigator.mediaDevices.getUserMedia({ audio: true }); chunks.current = []; const media = new MediaRecorder(stream); recorder.current = media; media.ondataavailable = event => { if (event.data.size) chunks.current.push(event.data); }; media.onstop = () => { stream.getTracks().forEach(track => track.stop()); void uploadAudio(new Blob(chunks.current, { type: media.mimeType || "audio/webm" }), "recording.webm"); }; media.start(); setRecording(true); } catch { setError("마이크 권한이 거부되었습니다. 텍스트 입력을 사용해 주세요."); }
  };
  const stopRecording = () => { recorder.current?.stop(); setRecording(false); };
  const approve = async () => {
    if (!preview?.event_id || !preview.source_version_id || !preview.after) return;
    setBusy(true); setError("");
    try { const response = await fetch(apiUrl("/input-assistant/approve"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ admin_password: password, approved_by: "관리자", event_id: preview.event_id, source_version_id: preview.source_version_id, changes: preview.after, original_text: preview.transcript ?? text }) }); const payload = await response.json(); if (!response.ok) throw new Error(payload.detail ?? "승인에 실패했습니다."); setPreview({ ...preview, approval_status: payload.status, calendar_writeback: payload.status === "written" }); } catch (reason) { setError(reason instanceof Error ? reason.message : "승인에 실패했습니다."); } finally { setBusy(false); }
  };

  const diff = Object.keys({ ...(preview?.before ?? {}), ...(preview?.after ?? {}) }).filter(key => JSON.stringify(preview?.before?.[key]) !== JSON.stringify(preview?.after?.[key]));
  return <main className="supplement-shell assistant-shell"><p className="eyebrow">INPUT ASSISTANT · ADMIN</p><h1>입력 비서</h1><p className="hint">텍스트 또는 음성으로 일정 변경을 설명하면, 후보와 변경안을 확인한 뒤 승인할 수 있습니다. 승인 전에는 캘린더를 수정하지 않습니다.</p>{selectedEventId && <p className="notice">선택된 일정: <code>{selectedEventId}</code></p>}
    <section className="detail-card"><label htmlFor="assistant-password">관리자 비밀번호 (정산 비밀번호 아님)</label><input id="assistant-password" type="password" value={password} onChange={event => setPassword(event.target.value)} autoComplete="current-password" /><label htmlFor="assistant-text">변경 내용</label><textarea id="assistant-text" value={text} onChange={event => setText(event.target.value)} placeholder="예: 11월 21일 콘서트에 선겸 30만원 추가" /><label htmlFor="assistant-audio">음성 파일 업로드</label><input id="assistant-audio" type="file" accept="audio/*" onChange={event => { const file = event.target.files?.[0]; if (file) void uploadAudio(file, file.name); }} /><div className="supplement-actions"><button className="primary-button" onClick={recording ? stopRecording : startRecording}>{recording ? "녹음 중지" : "음성 녹음"}</button><button className="approve-button" disabled={busy || !password || !text.trim()} onClick={() => previewText(selectedEventId)}>변경안 만들기</button></div><p className="hint">LLM 키가 없거나 음성 기능을 쓸 수 없어도 텍스트 규칙 파서로 계속 진행할 수 있습니다.</p></section>
    {error && <div className="notice error" role="alert">{error}</div>}
    {preview?.selection_required && <section className="detail-card"><h2>대상 일정 선택</h2><p>후보가 여러 개입니다. 임의로 반영하지 않습니다.</p>{preview.candidates?.map(candidate => <button className="primary-button" key={candidate.id} onClick={() => previewText(candidate.id)}>{candidate.summary} · {candidate.start?.date ?? "날짜 없음"}</button>)}</section>}
    {preview && !preview.selection_required && <section className="detail-card" aria-label="입력 비서 변경안"><h2>변경안 미리보기</h2><p>STT 결과: {preview.transcript}</p><p>변경 종류: <strong>{preview.change?.change_type}</strong> {preview.fallback && <span className="badge status-예정">규칙 파서 fallback{preview.fallback_reason ? ` · ${preview.fallback_reason}` : ""}</span>}</p>{preview.total_camera_count !== undefined && <p>총 카메라: <strong>{preview.total_camera_count}대</strong> · {preview.camera_check}</p>}{preview.approval_status === "no_change" && <div className="notice" role="status">캘린더와 같은 내용이라 바꿀 것이 없습니다</div>}<h3>필드별 신뢰도</h3><ul>{Object.entries(preview.change?.confidence ?? {}).map(([field, confidence]) => <li key={field}>{field}: {confidence} {Number(confidence) < .7 && <strong>확인 필요</strong>}</li>)}</ul><div className="detail-grid"><div><h3>변경 전 원문</h3><pre>{JSON.stringify(preview.before, null, 2)}</pre></div><div><h3>변경 후 원문</h3><pre>{JSON.stringify(preview.after, null, 2)}</pre></div></div><h3>변경된 줄 diff</h3><ul>{diff.length ? diff.map(key => <li key={key}><code>{key}</code>: {JSON.stringify(preview.before?.[key])} → {JSON.stringify(preview.after?.[key])}</li>) : <li>변경 없음</li>}</ul><p className="hint">상태: {preview.approval_status} · write-back: {preview.calendar_writeback ? "완료" : "승인 전"}{preview.updated ? ` · updated: ${preview.updated}` : ""}{preview.etag ? ` · etag: ${preview.etag}` : ""}</p>{preview.approval_status === "needs_confirmation" && <div className="notice error" role="alert">확인 필요 필드가 있어 승인할 수 없습니다. 변경안을 확인하고 값을 수정해 주세요.</div>}<button className="approve-button" disabled={busy || preview.approval_enabled === false || preview.approval_status !== "pending"} onClick={approve}>승인하고 캘린더 반영</button></section>}
  </main>;
}
