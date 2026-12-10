# D-26 브라우저 검수 기록

- 기준 브랜치: `feature/t_8d22092d`
- 검수 대상: 로컬 FastAPI + Next.js 실제 서버 (Playwright 브라우저)
- 외부 운영 Calendar/Gmail·결제·회계 쓰기: 0회 (Playwright API route는 테스트용 fake 응답만 사용)
- 분류 에이전트: `backend/app/agents/classify.py` 변경 없음

## 실행 기록

```text
frontend: npm run lint                 PASS
frontend: npm run typecheck            PASS
frontend: npm run build                PASS
backend focused: 5 passed              PASS (event detail/board contract/date range)
Playwright full suite: 22 passed       PASS (E2E_PORT_BASE allocated by make check)
Playwright date-range rewrite regression: 1 passed PASS (same-origin `/api`, exclusive end - 1 display, console errors 0)
Live backend+Next fixture sync: PASS (`count=205`, `source_writes=0`)
Live browser event detail: PASS (`source.end.date=2026-10-05`, `2026-10-02(금) ~ 10-04(일)`, console errors 0)
Live backend detail API: PASS (`source.end.date=2026-10-05`, source_writes=0)
Playwright live /try: POST 200       PASS (Next `/api` rewrite, preview cards rendered, console errors 0)
Playwright focused /try: 7 passed    PASS (SPEC field cards, readable evidence, per-field source)
Live browser /try field cards: PASS (rules evidence strings, internal keys hidden, JSON toggle, console errors 0)
```

## 화면별 확인

- 보드: 로딩 중 `불러오는 중…`, 필터(중계·음향·송출·비업무), PM/분류 출처 표시, 0/0 중간 상태 숨김.
- 새로 들어온 일정: 실제 동기화 목록만 표시하고 항목 클릭으로 상세 이동, 하단 전체 목록 숨김, 마지막 동기화 시각만 표시.
- 이벤트 상세: 정형화 전 한 줄 타임라인 및 정형화 실행 입력, 정형화 결과 필드 카드·근거·신뢰도·JSON 토글, 한국어 단계 표시. 정형화 후 객체형 근거도 문자열로 안전하게 표시하고 빈 화면 없이 재진입 가능함. 보드 카드에는 확인 필요 사유·원문 근거를 표시함.
- `/try`: 시작일·종료일 입력, 지정 예시 ② 원문, 필드 카드와 누락 목록, JSON 토글, 한국어 상태 문구. 실제 서버에서 `NEXT_PUBLIC_API_BASE_URL`이 설정된 상태도 브라우저 요청을 same-origin `/api/try/preview`로 보내 Next rewrite를 통해 POST 200을 확인했다.
- `/settlement`: 월 없는 진입을 `/settlement/2026-10`으로 리다이렉트하고 보드 첫 화면에 정산 버튼과 데모 비밀번호 안내를 제공.

## 캡처

실제 브라우저 캡처는 `docs/review/d26-captures/` 아래에 저장했다.

- `board.png`, `board-loaded.png`: 보드 초기·로드 화면
- `new-events.png`: 새로 들어온 일정 탭
- `try.png`, `try-example-2.png`: `/try` 입력 및 예시 ②
- `settlement.png`: `/settlement` 월 없는 진입
- `board-checks-after-fix.png`: 보드 확인 필요 사유·원문 근거 회귀 검수
- `normalized-detail-after-fix.png`: 정형화 후 객체형 근거 렌더링 회귀 검수
- `try-live-after-cors-fix.png`: 실제 서버·브라우저 `/try` 예시 ② POST 200 및 결과 카드
- `try-live-after-field-card-fix.png`: 실제 서버·브라우저 결과 카드의 사람이 읽는 근거·출처 및 내부 키 비노출
- `normalized-detail-after-fix.png`: 정형화 후 상세의 SPEC 허용 필드 카드와 내부 키 비노출 회귀 캡처
- `live-date-range-after-rewrite.png`: 실제 backend+Next 서버의 다일 종일 상세 및 `end - 1일` 표시

## 최신 수정 검증

- 정형화 후 상세 카드 렌더링을 `SPEC_FIELD_LABELS` 허용 필드로 제한하고 사용자용 라벨을 표시함. `pm`, `category`, `prompt_version`, `caught_errors` 등 내부 키는 카드 보기에서 제외되며 JSON 보기에서만 확인할 수 있음.
- `frontend/tests/home.spec.ts`에 정형화 상세의 `장소` 라벨과 내부 키 비노출 회귀 검증을 추가함.
- `npm run lint` PASS, `npm run typecheck` PASS
- focused Playwright `renders structured evidence after normalization and board checks`: 1 passed, console errors 0
- `make check`: backend 191 passed, fixture 13 passed, Playwright 22 passed, lint/typecheck PASS
- `git diff --check`: PASS
- `backend/app/agents/classify.py` 변경 없음, 외부 운영 쓰기 0회
