"use client";

const steps = [
  ["동기화", "코드", "Calendar 원문 읽기"],
  ["분류", "분류 에이전트", "일정·담당·근거 정형화"],
  ["누락 검수", "누락 검수 에이전트", "필수 정보와 확인 필요 큐 생성"],
  ["보완 입력", "사람", "전용 링크에서 담당자가 입력"],
  ["승인 정책 (가)", "사람", "승인된 안전 필드만 반영"],
  ["캘린더 반영", "사람 + 코드", "승인·etag 확인 뒤 write-back"],
  ["정산 검토", "정산 검토 에이전트", "코드 계산값을 검토하고 초안 제시"],
];

export default function AboutPage() {
  return <main className="board-shell about-page">
    <header className="about-header">
      <p className="eyebrow">OMG COPILOT · DEMO FLOW</p>
      <h1>처리 흐름과 확인 지점</h1>
      <p className="subtitle">에이전트는 제안과 기록을 만들고, 외부 반영은 확인 필요 큐와 사람 승인 경계를 통과한 경우에만 실행합니다.</p>
    </header>
    <section className="flow-diagram" aria-label="에이전트 처리 흐름">
      {steps.map(([label, owner, description], index) => <div className={`flow-step ${owner === "사람" || owner.includes("사람") ? "human-step" : ""}`} key={label}><span>{index + 1}</span><strong>{label}</strong><b>{owner}</b><small>{description}</small></div>)}
    </section>
    <div className="detail-grid">
      <section className="detail-card"><h2>승인 정책과 확인 필요 큐</h2><ul><li>정책 (가): 장소·날짜처럼 안전한 필드는 사람 승인 후 캘린더에 반영합니다.</li><li>금액·인력·장비 변경은 확인 필요 큐에서 제안과 근거를 검토합니다.</li><li>승인 전에는 Calendar/Gmail write와 지급·회계 처리를 실행하지 않습니다.</li></ul></section>
      <section className="detail-card"><h2>운영 브리핑 기준</h2><ul><li>임박 일정 누락</li><li>미응답 보완 요청</li><li>확인 필요 대기</li><li>최근 에이전트 오류</li></ul><p className="subtitle">누락 일정 수는 일정 상세와 동일한 정형화·필수 항목 기준을 사용합니다.</p></section>
    </div>
    <section className="detail-card"><h2>에이전트 역할</h2><p>분류 에이전트와 누락 검수 에이전트는 값 추출·근거·누락 후보를 기록합니다. 정산 검토 에이전트는 코드 계산 결과를 검토하며, 최종 확정은 사람이 담당합니다.</p></section>
  </main>;
}
