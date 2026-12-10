# D-35 검증 기록

- 기준 브랜치: `master` (`a86821a`)
- 구현 브랜치: `feature/t_b4541d7c`
- 대표 상세: 요청된 `크리스마스콘서트-추(EFP)` event는 현재 fixture에서 확인되지 않아 임의 데이터를 만들지 않았다. 실제 fixture 첫 일정 `희철이특팬미팅(가오슝)-광(SM)` (`_6p234cpl64p3iba468s3ab9k6oo3eb9o752jcba66h2jaga660s3ada16g`)으로 상세 화면을 확인했다. 이 일정은 정형화 전 상태이므로 타임라인이 자동 처리 대상 아님으로 표시되는 제한도 확인했다.
- 승인 정책: `/about` 5단계와 정책 카드에서 D-28의 담당자 확인, 안전 항목(장소·날짜·메모) 관리자 승인 없는 자동 반영, 금액·인원 확인 필요 큐 관리자 승인, 애매한 변경 큐 이관, 운영 캘린더 미사용 문구를 확인했다.
- 타임라인·로그: 실제 `agent_runs`/보완 요청/확인 기록을 기준으로 projection하며, 기록이 없을 때만 대기로 남긴다. 실행 기록의 성공·실패 및 저장 시각을 보존한다.
- 시간대: 서버 시각은 UTC 저장 계약으로 처리하고 브라우저에서 UTC 오프셋이 없는 값도 UTC로 해석한 뒤 `Asia/Seoul`로 변환한다. 회귀 테스트에서 `2026-12-10T09:02:00Z`가 `18:02`로 표시됨을 확인했다.
- 화면: Calendar 링크를 설명 아래 별도 영역으로 분리했다. `/try` 제목·위치·설명은 세로 폼, 시작일·종료일은 한 줄 두 칸, 설명은 최소 160px 높이다.
- 모바일: Chromium Playwright에서 320px·390px `/about`, 상세·`/try`를 포함한 화면 overflow 검증 통과. 콘솔 오류 0건.
- 캡처: `docs/review/D35-captures/about.png`, `detail.png`, `try.png`.
- 외부 쓰기: 운영 Calendar/Gmail/메일/지급·회계 API 호출 0회, 실제 배포 0회. 로컬 fixture/fake adapter와 브라우저 dry-run만 사용했다.

## 실행 결과

- `make check`: 통과 (backend 213 tests, repository 15 tests, Playwright 33 tests, ruff/mypy/ESLint/TypeScript 통과)
- `git diff --check`: 통과
- `git status --short`: 캡처·검증 문서 및 구현 변경만 표시되며 커밋 전 정상
