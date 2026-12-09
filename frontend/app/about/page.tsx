"use client";

export default function AboutPage() {
  return <main className="board-shell about-page">
    <a className="back-button" href="/">← 일정 보드</a>
    <p className="eyebrow">OMG COPILOT · DEMO FLOW</p>
    <h1>처리 흐름과 확인 지점</h1>
    <p className="subtitle">Hermes가 흐름을 조정하고, 규칙·LLM은 제안을 만들며 사람 승인만 외부 반영을 허용합니다.</p>
    <section className="flow-diagram" aria-label="에이전트 처리 흐름">
      {[
        ["동기화", "코드", "Calendar 원문 읽기"], ["분류", "LLM + 코드", "정형화·근거"], ["검수", "코드", "누락 감지"],
        ["보완 입력", "사람", "확인·승인"], ["write-back", "사람 + 코드", "승인된 변경만 반영"], ["정산 검토", "LLM + 코드", "코드 계산값을 검토"]
      ].map(([label, owner, description], index) => <div className={`flow-step ${owner === "사람" ? "human-step" : ""}`} key={label}><span>{index + 1}</span><strong>{label}</strong><b>{owner}</b><small>{description}</small></div>)}
    </section>
    <section className="detail-card"><h2>발표용 안전 경계</h2><ul><li>LLM은 값 추출과 3~5줄 요약만 담당합니다.</li><li>금액 계산·누락 판정은 코드가 담당합니다.</li><li>Calendar write-back은 관리자·사람 승인 뒤에만 실행됩니다.</li><li>Hermes는 운영 흐름을 연결하고 실행 근거를 기록합니다.</li></ul></section>
  </main>;
}
