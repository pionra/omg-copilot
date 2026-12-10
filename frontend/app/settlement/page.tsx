"use client";

import { useEffect, useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "/api";
const DEMO_PASSWORD = process.env.NEXT_PUBLIC_SETTLEMENT_DEMO_PASSWORD ?? "";

type MonthOverview = { month: string; status: string; event_count: number; closed_at: string | null; reopen_count: number };

const STATUS: Record<string, string> = { closed: "마감 완료", review: "마감 취소됨 · 검토 중", draft: "마감 전", confirmed: "확정" };

export default function SettlementIndexPage() {
  const [months, setMonths] = useState<MonthOverview[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    fetch(`${API_BASE}/settlement/months`)
      .then(async response => { if (!response.ok) throw new Error("정산 월 목록을 불러오지 못했습니다."); return response.json(); })
      .then(payload => {
        const overview: MonthOverview[] = Array.isArray(payload.overview)
          ? payload.overview
          : (payload.months ?? []).map((month: string) => ({ month, status: "draft", event_count: 0, closed_at: null, reopen_count: 0 }));
        setMonths(overview);
      })
      .catch(reason => setError(reason instanceof Error ? reason.message : "정산 월 목록을 불러오지 못했습니다."));
  }, []);

  return <main className="settlement-shell">
    <header className="settlement-header"><div><p className="eyebrow">OMG SETTLEMENT</p><h1>월 정산</h1><p className="subtitle">정산할 달을 고르세요. 금액은 코드가 계산하고, 정산 검토 에이전트가 먼저 볼 점을 요약하며, 마감은 사람이 합니다.</p>{DEMO_PASSWORD ? <p className="demo-password">정산 데모 비밀번호: <code>{DEMO_PASSWORD}</code></p> : null}</div></header>
    {error && <div className="notice error" role="alert">{error}</div>}
    <div className="month-list">{months.map(item => <a className="month-card" key={item.month} href={`/settlement/${item.month}`}>
      <strong>{item.month}</strong>
      <span className={`settlement-status ${item.status === "closed" ? "closed" : "draft"}`}>{STATUS[item.status] ?? item.status}</span>
      <small>일정 {item.event_count.toLocaleString("ko-KR")}건{item.reopen_count ? ` · 마감 취소 ${item.reopen_count}회` : ""}</small>
    </a>)}</div>
  </main>;
}
