# D-36 검증 기록

- 기준: `demo-ok-4` / `master` `8ed49a9`
- 변경: 프론트엔드 표시 단계의 공통 금액 가림(`frontend/lib/display.ts`), 공개 보드·상세·확인 필요·보완·`/try` 화면 적용, D-35 타임라인·한국어 로그·D-28 정책 문구 정리
- 원본/API/백엔드/계산/승인 로직/정산 화면은 변경하지 않음

## 자동 검증

- `make check`: backend 214 passed, repository 15 passed, Playwright 35 passed, ruff/mypy/ESLint/TypeScript 통과
- `git diff --check`: 통과
- 공통 표시 함수 회귀: 금액 가림, 비금액 숫자 보존, 관리자 입력 후 reveal 모두 통과
- Chromium 캡처 dry-run: 보드·상세·`/try`·잠금 확인 필요·`/about` 생성
- 외부 write/실제 배포: 0회

캡처에는 비밀번호·토큰·실제 연락처를 포함하지 않았다. 캡처 생성용 임시 테스트는 실행 후 제거했다.
