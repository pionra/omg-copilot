"use client";

import { useEffect, useState } from "react";
import { displayText, maskSensitiveDisplay } from "../../lib/display";

// Keep browser requests same-origin so Next's /api rewrite handles CORS.
// A public NEXT_PUBLIC_API_BASE_URL can point at the backend directly, which
// makes JSON POSTs trigger a backend preflight before the rewrite is used.
const apiUrl = (path: string) => `/api${path}`;

type Preview = { normalized?: Record<string, unknown>; review?: Record<string, unknown>; missing?: unknown[]; evidence?: Record<string, unknown>; confidence?: Record<string, unknown>; source?: string; calendar_write?: boolean; raw?: Record<string, unknown>; checks?: unknown[] };
type TryStatus = { event_id: string; inserted_at?: string; stages?: string[]; status?: string; source?: string; htmlLink?: string; mail_unnecessary_reason?: string | null };

const SPEC_FIELD_LABELS: Record<string, string> = {
  venue: "장소", setup_dates: "세팅일", setup_people: "세팅 인원",
  rehearsal_dates: "리허설일", rehearsal_people: "리허설 인원", show_dates: "공연일",
  show_day_people: "공연일별 내부 인원", camera_items: "카메라 장비",
  camera_operators: "카메라맨 수", gimbal_operators: "짐벌 운용 인원", assistants: "보조 인력",
  dolly: "달리", lenses: "렌즈", models: "장비 모델", vehicles: "차량", rental: "렌탈",
  own_gear: "자사 장비", recording: "녹화(올빠라)", quote_manwon: "견적(만원)",
  vat_manwon: "부가세(만원)", travel: "출국·귀국",
};

function displayValue(value: unknown) {
  return typeof value === "object" && value !== null ? JSON.stringify(value) : String(value ?? "(없음)");
}

function evidenceDetails(value: unknown, fallbackSource: string) {
  if (typeof value === "object" && value !== null) {
    const item = value as { evidence?: unknown; confidence?: unknown; source?: unknown };
    return {
      evidence: String(item.evidence ?? "근거 없음"),
      confidence: item.confidence == null ? "확인 필요" : String(item.confidence),
      source: String(item.source ?? fallbackSource),
    };
  }
  return { evidence: String(value ?? "근거 없음"), confidence: "확인 필요", source: fallbackSource };
}

const missingExample = { title: "크리스마스콘서트-추(EFP)", date: "2026-12-23", end_date: "2026-12-23", location: "추(TD)-희관(60)", description: "24일 공연" };
const completeExample = { title: "자우림콘서트-추(모티브)", date: "2026-12-18", end_date: "2026-12-20", location: "쌍(TD)-은석(90).상진(90).박성준(90).종인(90)", description: "EFP 3 (1700+4414)\ncam3+TD\n\n올림픽홀\n17일 세팅 리허설 -쌍,이서,규\n18-20일 공연\n\n1000" };

export default function TryPage() {
  const [form, setForm] = useState(missingExample);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [password, setPassword] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [eventId, setEventId] = useState<string | null>(null);
  const [tryStatus, setTryStatus] = useState<TryStatus | null>(null);
  const [statusError, setStatusError] = useState("");
  const [showJson, setShowJson] = useState(false);
  const [linkError, setLinkError] = useState("");
  const update = (key: keyof typeof form, value: string) => setForm(current => ({ ...current, [key]: value }));
  const previewEvent = async () => {
    setError(""); setMessage("");
    try {
      const response = await fetch(apiUrl("/try/preview"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(form) });
      const payload = await response.json();
      if (!response.ok) { setError(payload.detail ?? "미리보기에 실패했습니다."); return; }
      setPreview(payload);
    } catch (reason) {
      setError(reason instanceof Error ? `미리보기에 실패했습니다: ${reason.message}` : "미리보기에 실패했습니다.");
    }
  };
  const addEvent = async () => {
    setError(""); setMessage("");
    if (!password.trim()) { setError("관리자 비밀번호를 입력해야 테스트 캘린더에 추가할 수 있습니다."); return; }
    try {
      const response = await fetch(apiUrl("/try/calendar"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...form, admin_password: password }) });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) { setError(response.status === 403 ? "관리자 비밀번호가 올바르지 않습니다. 입력값을 확인하고 다시 시도하세요." : payload.detail ?? "테스트 캘린더 추가에 실패했습니다. 잠시 후 다시 시도하세요."); return; }
      if (payload.calendar_write !== true || typeof payload.event_id !== "string" || !payload.event_id) {
        setError(payload.failure_reason ?? "테스트 캘린더에 추가하지 못했습니다. 입력을 확인하고 다시 시도하세요.");
        return;
      }
      setTryStatus(null); setStatusError(""); setEventId(payload.event_id);
      setMessage(`${payload.status ?? "동기화 대기 중"} · 캘린더에 추가했습니다 · event_id ${payload.event_id}`);
    } catch (reason) {
      setError(reason instanceof Error ? `테스트 캘린더 추가에 실패했습니다: ${reason.message}` : "테스트 캘린더 추가에 실패했습니다. 잠시 후 다시 시도하세요.");
    }
  };
  // Demo backup: open the same supplement link the mail carries, without waiting for mail.
  const openSupplementLink = async () => {
    if (!eventId) return;
    setLinkError("");
    try {
      const response = await fetch(apiUrl(`/try/calendar/${encodeURIComponent(eventId)}/supplement-link`), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ admin_password: password }) });
      const payload = await response.json();
      if (!response.ok) throw new Error(response.status === 403 ? "관리자 비밀번호가 필요합니다." : payload.detail ?? `HTTP ${response.status}`);
      window.open(payload.path, "_blank", "noopener");
    } catch (reason) { setLinkError(reason instanceof Error ? reason.message : "보완 링크를 열 수 없습니다."); }
  };
  useEffect(() => {
    if (!eventId) return;
    let active = true;
    const loadStatus = async () => {
      try {
        const response = await fetch(apiUrl(`/try/calendar/${encodeURIComponent(eventId)}/status`));
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.detail ?? `HTTP ${response.status}`);
        if (active) { setTryStatus(payload as TryStatus); setStatusError(""); }
      } catch (reason) {
        if (active) setStatusError(reason instanceof Error ? reason.message : "처리 상태를 불러오지 못했습니다.");
      }
    };
    void loadStatus();
    const timer = window.setInterval(() => void loadStatus(), 5000);
    return () => { active = false; window.clearInterval(timer); };
  }, [eventId]);
  return <main className="board-shell"><header className="board-header"><div className="board-heading"><p className="eyebrow">DEMO · INPUT</p><h1>일정 입력 테스트</h1><p className="subtitle">미리보기는 Calendar write 없이 classify → review를 실행합니다. 테스트 캘린더 추가는 관리자 인증 후에만 가능합니다.</p></div></header>
    <section className="detail-card try-form"><div className="assistant-link"><button className="secondary-button" onClick={() => setForm(missingExample)}>누락 일정 예시</button><button className="secondary-button" onClick={() => setForm(completeExample)}>완전한 자우림콘서트 원문</button></div>
      <label htmlFor="try-title">제목</label><input id="try-title" value={form.title} onChange={event => update("title", event.target.value)} />
      <div className="try-date-row"><div><label htmlFor="try-date">시작일</label><input id="try-date" type="date" value={form.date} onChange={event => update("date", event.target.value)} /></div><div><label htmlFor="try-end-date">종료일</label><input id="try-end-date" type="date" value={form.end_date} onChange={event => update("end_date", event.target.value)} /></div></div>
      <label htmlFor="try-location">위치</label><input id="try-location" value={form.location} onChange={event => update("location", event.target.value)} />
      <label htmlFor="try-description">설명</label><textarea id="try-description" value={form.description} onChange={event => update("description", event.target.value)} />
      <div className="assistant-link"><button className="primary-button" onClick={() => void previewEvent()}>정형화 미리보기</button><button className="secondary-button" onClick={() => void addEvent()}>테스트 캘린더에 추가</button></div>
      <label htmlFor="try-password">관리자 비밀번호 (정산 비밀번호 아님 · 캘린더 추가 시 필요)</label><input id="try-password" type="password" value={password} onChange={event => setPassword(event.target.value)} />
      {error && <p className="notice error" role="alert">{error}</p>}{message && <p className="notice success" role="status">{message}</p>}
      {tryStatus && <section className="detail-card" aria-label="캘린더 처리 상태"><h2>캘린더 처리 상태</h2><p data-testid="try-status-top">현재 단계: {tryStatus.status ?? "확인 중"}</p></section>}
      {tryStatus && <section className="detail-card" aria-label="현재 처리 단계"><p data-testid="try-status-bottom">현재 단계: {tryStatus.status ?? "확인 중"}</p>{tryStatus.inserted_at && <p>들어온 시각: {tryStatus.inserted_at}</p>}{tryStatus.htmlLink && <p><a href={tryStatus.htmlLink}>Calendar 이벤트 열기</a></p>}{tryStatus.mail_unnecessary_reason && <p>메일 불필요: {tryStatus.mail_unnecessary_reason}</p>}{tryStatus.status === "메일" && <p><button type="button" className="secondary-button" onClick={() => void openSupplementLink()}>보완 링크 열기 (메일과 같은 링크)</button></p>}{linkError && <p className="notice error" role="alert">{linkError}</p>}{statusError && <p className="notice error" role="alert">{statusError}</p>}</section>}
      {!tryStatus && statusError && <p className="notice error" role="alert">처리 상태를 불러오지 못했습니다: {statusError}</p>}
    </section>
    {preview && <section className="detail-card" aria-label="정형화 미리보기"><div className="section-heading"><h2>정형화 결과</h2><button type="button" className="secondary-button" onClick={() => setShowJson(value => !value)}>{showJson ? "카드 보기" : "JSON 보기"}</button></div>{showJson ? <pre>{JSON.stringify(maskSensitiveDisplay(preview), null, 2)}</pre> : <><p>분류 출처: {preview.source ?? "rules"}</p><div className="normalized-grid">{Object.entries(preview.normalized ?? {}).filter(([key]) => key in SPEC_FIELD_LABELS).map(([key, value]) => { const details = evidenceDetails(maskSensitiveDisplay(preview.evidence?.[key], { key }), preview.source ?? "rules"); const confidence = preview.confidence?.[key] ?? details.confidence; return <div className="field-card" key={key}><strong>{SPEC_FIELD_LABELS[key]}</strong><span>{displayText(value, key)}</span><small>근거: {details.evidence}</small><em>신뢰도: {String(confidence)}</em><small>출처: {details.source}</small></div>; })}</div><h3>누락 목록</h3>{preview.missing?.length ? <ul>{preview.missing.map((item, index) => <li key={index}>{displayText(item)}</li>)}</ul> : <p>누락 없음</p>}</>}</section>}
  </main>;
}
