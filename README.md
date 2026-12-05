# OMG 중계 일정·정산 코파일럿

공유 캘린더의 중계 일정을 구조화하고, 누락 정보 보완 요청과 외주 정산 초안을 돕는 업무별 에이전트 데모입니다.

- 데모: https://omg.pionra.work
- 문제: 캘린더 원문은 사람마다 다르게 적히고, 누락된 장소·TD·금액을 찾고 월말 정산 근거를 모으는 데 시간이 듭니다.
- 이 저장소는 공개 데모용 fixture를 사용하며 실제 지급·송금·회계 처리를 하지 않습니다.

## 빠른 시작

```sh
cp .env.example .env
# 데모 모드에서는 아래처럼 API_BASE_URL만 로컬 백엔드 주소로 입력합니다.
printf 'API_BASE_URL=http://127.0.0.1:8000\nSYNC_POLL_MODE=fixture\n' >> .env
uv sync --project backend
cd frontend && npm ci && cd ..
make check
```

`frontend/next.config.js`는 `cd frontend`로 실행해도 저장소 루트 `.env`의 `API_BASE_URL`을 읽습니다. 값이 비어 있으면 주소를 추측하지 않고 시작을 중단합니다.

개발 실행:

```sh
# 터미널 1
uv run --project backend uvicorn --app-dir backend app.main:app --host 127.0.0.1 --port 8000
# 터미널 2
cd frontend && npm run dev -- --hostname 127.0.0.1 --port 3000
```

Google 키가 없으면 기본 동기화 요청은 `fixture` 모드로 동작합니다. `fixtures/calendar_snapshot_2026-11-21.json`을 사용하며 Google OAuth가 필요하지 않습니다. 공개 인스턴스의 환경 변수는 `.env.example`의 빈 항목을 배포 담당자가 채웁니다.

## 환경 변수

비밀번호, 주소, DB 경로, 캘린더 ID, 메일 수신 허용 목록, 폴링 간격은 모두 환경 변수로만 설정합니다. `.env.example`에는 변수명만 있고 값은 없습니다. `ADMIN_PASSWORD`는 화면에 표시하지 않습니다. 메일 발송과 캘린더 쓰기는 시간당 제한을 적용합니다.

## 배포 준비

- `frontend/next.config.js`가 `/api/*`를 `.env`의 `API_BASE_URL` 백엔드로 rewrite합니다.
- `next build`와 `next start`는 127.0.0.1:3000, uvicorn은 127.0.0.1:8000에 바인딩합니다.
- `deploy/mac/omg-backend.plist`, `omg-frontend.plist`, `omg-reset-demo.plist`는 각각 백엔드·프론트·매일 04:00 초기화용 초안입니다. 경로와 환경 변수는 운영자가 검토한 뒤 launchd에 등록합니다.
- `deploy/reset_demo.py`는 보관 ICS를 파싱하고 snapshot 전체를 SQLite `calendar_events`에 import합니다. `--restore-test-calendar`를 붙이면 OAuth로 설정된 테스트 캘린더에 ICS VEVENT를 쓰며, 쓰기 제한을 적용합니다. 승인된 ICS 원본은 공개 전 운영자가 `fixtures/calendar_archive/test-calendar.ics`에 배치합니다.

## 테스트 및 품질

```sh
make check
```

현재 check 반려/수정 사례 요약:

- 정산 입력 계약에서 `vendor_id`만 있는 업체 행을 허용하도록 보완했습니다.
- 정산 인증 쿠키가 브라우저 JavaScript에 노출되지 않도록 서버 측 httpOnly 설정을 확인했습니다.
- 잘못된 JSON 입력 뒤 정상 재시도와 재진입 후 마감 상태 보존을 검증했습니다.
- stale 3000/8000 프로세스가 E2E 결과를 오염시킨 사례가 있어, 독립 검수 전 기존 서버를 종료하고 다시 실행합니다.

## Hermes Kanban 카드

M0 결정·골든 케이스 → M1 파서·마스터 → M2 동기화·일정 보드 → M3 보완 요청 → M5 정산 → M4 확인 필요 큐·write-back → D 공개 배포 준비 → M6 에이전트 로그·변경 알림·음성 입력 순서로 관리합니다. 각 카드는 `make check`와 독립 `check` 검수를 거친 뒤 병합합니다.

## 공개 전 사용자 작업

1. 실제 공개 저장소 전환과 Cloudflare Tunnel/DNS·대시보드 설정
2. 서버 Mac에서 `.env`의 비밀값·OAuth 토큰·허용 메일 수신자를 직접 입력하고 launchd plist의 절대 경로 검토
3. 테스트 캘린더에 허용된 ICS 원본을 복원하고 공개 데이터 사용 승인을 확인
4. 시크릿 창·휴대폰에서 `https://omg.pionra.work` 접속, 정산 데모 비밀번호와 관리자 비공개 상태 확인
5. 공개 직전 파일과 전체 git 기록의 비밀정보 검색 결과를 사람이 최종 승인

## License

MIT License. 자세한 내용은 [LICENSE](LICENSE)를 참고하세요.
