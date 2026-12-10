"use client";

const steps = [
  ["동기화", "코드", "Calendar 원문 읽기"],
  ["분류", "분류 에이전트", "일정·담당·근거 정형화"],
  ["누락 검수", "누락 검수 에이전트", "필수 정보와 확인 필요 큐 생성"],
  ["보완 입력", "사람", "전용 링크에서 담당자가 입력"],
  ["승인 정책 (가)", "사람", "담당자 확인 → 안전 항목 자동 반영 / 금액·인원은 관리자 승인"],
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
      <section className="detail-card"><h2>승인 정책과 확인 필요 큐</h2><ul><li>정책 (가): 담당자가 보완 링크에서 확인하면 장소·날짜·메모 등 금액·인원과 무관한 항목은 관리자 승인 없이 자동 반영합니다.</li><li>카메라·견적 등 금액·인원 변경은 확인 필요 큐에서 관리자 승인 후 반영합니다. 애매한 변경은 큐로 보냅니다.</li><li>보완 요청 메일은 허용된 수신자에게만 발송하며 운영 캘린더에는 쓰지 않습니다. 지급·회계 처리는 실행하지 않습니다.</li></ul></section>
      <section className="detail-card"><h2>운영 브리핑 기준</h2><ul><li>임박 일정 누락</li><li>미응답 보완 요청</li><li>확인 필요 대기</li><li>최근 에이전트 오류</li></ul><p className="subtitle">누락 일정 수는 일정 상세와 동일한 정형화·필수 항목 기준을 사용합니다.</p></section>
    </div>
    <section className="detail-card"><h2>에이전트 역할</h2><p>분류 에이전트와 누락 검수 에이전트는 값 추출·근거·누락 후보를 기록합니다. 정산 검토 에이전트는 코드 계산 결과를 검토하며, 최종 확정은 사람이 담당합니다.</p></section>
  </main>;
}
