# D-29 브라우저 검수 기록

## 범위
- 이벤트 상세의 제목 상태와 검수 상태를 분리하고 누락 건수를 우선 표시한다.
- 수동 정형화 실행이 분류·검수 `agent_runs`와 처리 타임라인에 남는다.
- 보완 요청 이력은 마스킹된 수신자·시각·응답 여부를 표시하고, 보완 링크·입력 비서·Google Calendar 링크를 제공한다.

## 실행 결과

| 항목 | 실행·확인 | 결과 |
|---|---|---|
| 품질 게이트 | `make check` | 통과: backend 194, fixture 13, Playwright 22, lint, mypy, tsc |
| 상세 상태 | Playwright `home.spec.ts` 상세 흐름 | 통과: 상세 렌더링·구조화 누락·정형화 결과 |
| 브라우저 오류 | 전체 Playwright console 수집 | 0개 |
| 수동 정형화 기록 | `test_manual_normalization_records_classification_and_review_runs` | 통과: 이벤트 ID, classification/review, provider, 상태 기록 |
| 보완 요청 보호 | `test_supplement_history_masks_recipient_and_requires_admin_to_send` | 통과: 잘못된 비밀번호 403, 마스킹 수신자·delivery 기록 read-back |
| 외부 쓰기 | fixture/fake 경로만 사용 | Calendar/Gmail·지급·회계 외부 쓰기 0회 |

## 캡처
- `d29-captures/d29-detail-browser.png`
- `d29-captures/d29-board-browser.png`

캡처는 `make check`의 실제 Playwright 서버에서 현재 feature 브랜치 화면을 렌더링한 결과다. Playwright fixture 라우팅으로 외부 Calendar/Gmail 쓰기는 발생하지 않았다. Playwright 테스트의 회귀 산출물은 `frontend/test-results/`에 저장하며, 이 문서의 `d29-captures/`에는 의도적인 D-29 캡처만 둔다.

## 재검증

- 브랜치: `feature/t_aa13ef6b` (`1dfa6c0`)
- 실행: `make check`
- 결과: backend 194건, fixture 13건, Playwright 22건, ruff/mypy/ESLint/TypeScript 모두 통과
- `test_manual_normalization_records_classification_and_review_runs`는 임시 `ADMIN_PASSWORD`와 `CLASSIFY_PROVIDER=rules`로 fixture sync 후 실행되어 해당 이벤트의 `collector_parser`·`review_supplement` 실행 기록을 read-back한다.
- 외부 Calendar/Gmail·지급·회계 쓰기는 실행하지 않았다.

## 구현 확인 메모
- `GET /board/events/{event_id}`가 `title_status`, `review_status`, `missing_count`, 원본 `html_link`를 함께 반환한다.
- `POST /board/events/{event_id}/normalize`가 `collector_parser`와 `review_supplement` 두 실행을 `manual_normalization`으로 저장한다. GPT 실패 시 `rules_fallback` 및 caught error 이유를 output summary에 보존한다.
- `GET /board/events/{event_id}/supplements`는 delivery 이력을 반환하고, `POST /board/events/{event_id}/supplement-request`는 관리자 비밀번호와 메일 어댑터를 거친다.
- `/assistant?event_id=...` 링크는 선택 이벤트 ID를 입력 비서 preview 요청에 전달한다.

## 수정 요청 재검증 (2026-12-10)

- 이벤트 상세 fixture(`structured-missing`)에서 API가 `missing_count`를 생략해도 `missing` 배열 길이(2)를 사용해 `검수 · 보완 필요 2건`을 표시하는 Playwright 회귀 검증을 추가했고 통과했다.
- 임시 `ADMIN_PASSWORD=test-admin`, `CLASSIFY_PROVIDER=rules` 서버에서 fixture sync `POST /sync` 205건을 실행한 뒤, Next same-origin `POST /api/board/events/{event_id}/normalize`가 HTTP 200을 반환하는 것을 read-back했다. 백엔드 기록에는 `collector_parser`와 `review_supplement`가 남았다.
- 이번 재검증도 fixture/rules 경로만 사용했으며 운영 Calendar/Gmail, 지급·회계 외부 쓰기는 0회다.
