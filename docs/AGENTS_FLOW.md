# D-20 에이전트 흐름

1. `classify`가 규칙 파서 결과와 자유 서술 evidence를 합친다. Gemini가 설정된 경우에도 실패하면 `caught_error`를 남기고 규칙 결과로 복구한다.
2. `review`는 confidence 0.7, evidence 존재, parser/LLM 일치, cam 수 불일치를 코드로 검사한다. 제목 상태 플래그와 검수 상태는 별도 필드다.
3. 누락은 `supplement_request`로 보내되 승인 전에는 외부 write를 하지 않는다.
4. 승인된 변경만 `writeback` 대기열에 둔다.
5. 월 정산은 `settlement`의 코드 계산을 사용하고 `settlement_review`는 그 숫자만 요약한다.

오케스트레이터 라우팅은 classify/review/supplement_request/writeback/settlement/settlement_review 여섯 가지이며 각 실행 기록에 agent, reason, input/output summary, duration, actor(LLM/code/human)를 남긴다.
