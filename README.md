# OMG 중계 일정·정산 코파일럿

공유 캘린더의 중계 일정을 구조화하고, 누락 정보 보완 요청과 외주 정산 초안을 돕는 업무별 에이전트 데모입니다.

- 데모: https://omg.pionra.work
- 문제: 캘린더 원문은 사람마다 다르게 적히고, 누락된 장소·TD·금액을 찾고 월말 정산 근거를 모으는 데 시간이 듭니다.
- 이 저장소는 공개 데모용 fixture를 사용하며 실제 지급·송금·회계 처리를 하지 않습니다.

## 빠른 시작

```sh
cp .env.example .env
# 데모 모드에서는 아래처럼 API_BASE_URL만 로컬 백엔드 주소로 입력합니다.
printf 'API_BASE_URL=http://127.0.0.1:8100\nSYNC_POLL_MODE=fixture\n' >> .env
uv sync --project backend
cd frontend && npm ci && cd ..
make check
```

`frontend/next.config.js`는 `cd frontend`로 실행해도 저장소 루트 `.env`의 `API_BASE_URL`을 읽습니다. 값이 비어 있으면 주소를 추측하지 않고 시작을 중단합니다.

개발 실행:

```sh
# 터미널 1
uv run --project backend uvicorn --app-dir backend app.main:app --host 127.0.0.1 --port 8100
# 터미널 2
cd frontend && npm run dev -- --hostname 127.0.0.1 --port 3100
```

Google 키가 없으면 기본 동기화 요청은 `fixture` 모드로 동작합니다. `fixtures/calendar_snapshot_2026-11-21.json`을 사용하며 Google OAuth가 필요하지 않습니다. 공개 인스턴스의 환경 변수는 `.env.example`의 빈 항목을 배포 담당자가 채웁니다.

## 환경 변수

비밀번호, 주소, DB 경로, 캘린더 ID, 메일 수신 허용 목록, 폴링 간격은 모두 환경 변수로만 설정합니다. 일정 대상 기간은 시작일 기준 Asia/Seoul `2026-10-01 00:00` 이상, 종료일 다음날 `2027-01-01 00:00` 미만이며, 기본 환경 변수는 `OMG_EVENT_RANGE_START=2026-10-01`, `OMG_EVENT_RANGE_END=2026-12-31`입니다. 정산 월 선택지는 이 기간의 시작월부터 종료월까지 서버가 계산해 `/settlement/months` API로 반환하며, 정산 화면은 같은 API 응답만 표시합니다. `.env.example`에는 변수명만 있고 값은 없습니다. `ADMIN_PASSWORD`는 화면에 표시하지 않습니다. 메일 발송과 캘린더 쓰기는 시간당 제한을 적용합니다. `/assistant`는 `ADMIN_PASSWORD`로 보호되며 `VOICE_HOURLY_LIMIT`는 음성 요청에만 적용됩니다. 입력 비서의 기본 LLM 공급자는 Gemini이며 `LLM_PROVIDER=gemini|openai`로 선택할 수 있습니다. `GEMINI_API_KEY`와 `GEMINI_MODEL`(기본 `gemini-3.6-flash`), `GEMINI_FALLBACK_MODEL`(기본 `gemini-3.5-flash-lite`)은 Gemini 텍스트·음성 경로에 사용하고, 키가 없거나 호출·JSON 검증에 실패하면 외부 호출 없이 규칙 파서 fallback을 사용합니다. OpenAI 경로는 `OPENAI_API_KEY`, `OPENAI_MODEL`, `OPENAI_STT_MODEL`로 선택합니다. 키와 토큰은 `.env`에만 보관하며 커밋하지 않습니다.

### 입력 비서 사용법

일정 보드의 `입력 비서` 링크 또는 `/assistant` 주소에서 관리자 비밀번호를 입력한 뒤 사용할 수 있습니다. 변경 내용을 텍스트로 입력하거나 음성 파일을 업로드·녹음하고, 받아쓰기 결과를 확인한 다음 `변경안 만들기`를 눌러 미리보기를 검토합니다. 승인 전에는 캘린더에 쓰지 않습니다.

음성 기능을 사용하려면 `.env`에 아래 항목을 설정합니다. 실제 비밀번호와 API 키 값은 문서나 git에 기록하지 않습니다.

```dotenv
VOICE_INPUT_ENABLED=true
LLM_PROVIDER=gemini
GEMINI_API_KEY=
GEMINI_MODEL=
```

`ADMIN_PASSWORD`도 `.env`에 설정해야 `/assistant`의 음성 업로드와 변경안 미리보기를 사용할 수 있습니다. `GEMINI_API_KEY`가 없거나 음성 기능을 쓸 수 없어도 텍스트 규칙 파서 fallback으로 입력을 계속 검토할 수 있습니다.

## 공개용 배포 (별도 live 복사본)

공개 실행은 개발 폴더가 아니라 기본 경로 `~/omg-live`에서만 합니다. 아래 순서를 그대로 실행하십시오. 실제 캘린더 쓰기·메일 발송은 이 문서에서 실행하지 않습니다.

### 1. 복사본 생성 및 환경 파일 준비

저장소 루트에서 실행합니다. `update-live.sh`는 master를 `OMG_ROOT`에 clone(이미 있으면 master를 fast-forward 갱신)하고, 첫 실행 때만 루트 `.env`를 live 복사본으로 복사합니다.

```sh
cp .env.example .env
# .env에 공개용 값과 비밀값을 직접 입력합니다. 비밀값은 커밋하지 않습니다.
OMG_ROOT="$HOME/omg-live" deploy/mac/update-live.sh
```

### 2. 빌드

`update-live.sh`가 live 복사본의 `frontend`에서 `npm ci`와 `npm run build`까지 수행합니다. 다시 빌드할 때도 개발 폴더에서 같은 명령을 실행합니다.

```sh
OMG_ROOT="$HOME/omg-live" deploy/mac/update-live.sh
```

### 3. launchd 등록

기본 경로를 사용하지 않는 경우 세 plist의 `/Users/pion/omg-live`를 실제 `OMG_ROOT`로 바꾼 뒤 등록합니다. plist는 백엔드·프론트·매일 04:00 reset-demo를 가리킵니다.

```sh
mkdir -p "$HOME/Library/LaunchAgents"
cp "$HOME/omg-live/deploy/mac/"omg-{backend,frontend,reset-demo}.plist "$HOME/Library/LaunchAgents/"
for plist in "$HOME/Library/LaunchAgents/"omg-{backend,frontend,reset-demo}.plist; do
  plutil -lint "$plist"
  launchctl bootstrap "gui/$(id -u)" "$plist"
done
```

### 4. cloudflared 연결

Cloudflare 대시보드에서 준비한 터널 이름을 사용합니다. 이 카드는 대시보드 설정이나 실제 공개 연결을 수행하지 않습니다.

```sh
cloudflared tunnel run <터널이름>
```

### 5. 접속 확인

```sh
curl -I https://omg.pionra.work
```

`frontend/next.config.js`가 `/api/*`를 `.env`의 `API_BASE_URL` 백엔드로 rewrite합니다. 개발·검수 실행은 프론트 127.0.0.1:3100, uvicorn 127.0.0.1:8100에 바인딩합니다. 공개 복사본의 launchd 배포 포트는 이 카드의 범위 밖이며 배포 스크립트 설정을 그대로 사용합니다.

`deploy/reset_demo.py`는 ICS 원본이 있으면 이를 파싱하고 snapshot 전체를 SQLite `calendar_events`에 import합니다. `fixtures/calendar_archive/test-calendar.ics`가 없으면 캘린더 복원만 건너뛰고 DB 초기화는 성공합니다. `--restore-test-calendar`를 붙여도 원본이 없으면 외부 쓰기를 하지 않습니다.

## Oracle 리눅스 서버 배포

Oracle Cloud Free Tier의 Ubuntu 22.04 x86_64 VM(사용자 `ubuntu`)에 배포할 때는 `deploy/linux/bootstrap.sh`를 최초 한 번 실행하고, 이후 `deploy/linux/update-live.sh`로 공개 저장소의 `master`를 갱신합니다. 두 스크립트는 앱과 Cloudflare Tunnel을 127.0.0.1에만 바인딩하며 방화벽이나 외부 포트를 변경하지 않습니다. 실제 서버 반영은 승인된 운영 작업에서만 수행하십시오.

```sh
# Mac에서 Oracle VM으로 최초 bootstrap만 먼저 복사·실행합니다.
# 실제 주소와 저장소 URL은 운영자가 직접 설정하고 값 자체를 기록하지 않습니다.
SERVER=ubuntu@<ORACLE_IP>
REPO_URL=https://github.com/OWNER/REPOSITORY.git
scp deploy/linux/bootstrap.sh "$SERVER:/tmp/omg-bootstrap.sh"
ssh "$SERVER" 'sudo bash /tmp/omg-bootstrap.sh'

# bootstrap은 빈 omg-live 디렉터리만 만들므로, 비밀 파일을 복사하기 전에
# 공개 master를 clone합니다. clone 후에는 update-live.sh가 존재합니다.
ssh "$SERVER" "sudo -u ubuntu git clone --branch master --single-branch \"$REPO_URL\" /home/ubuntu/omg-live"

# bootstrap이 만든 경로와 master clone이 만든 경로에 운영 비밀 파일을 복사합니다.
scp .env "$SERVER:/home/ubuntu/omg-live/.env"
scp token.json "$SERVER:/home/ubuntu/omg-data/secrets/token.json"
scp credentials.json "$SERVER:/home/ubuntu/omg-data/secrets/credentials.json"
ssh "$SERVER" 'sudo install -d -o ubuntu -g ubuntu -m 0700 /home/ubuntu/.cloudflared'
scp "$HOME/.cloudflared/cert.pem" "$SERVER:/home/ubuntu/.cloudflared/cert.pem"
scp "$HOME/.cloudflared/<터널ID>.json" "$SERVER:/home/ubuntu/.cloudflared/<터널ID>.json"
scp "$HOME/.cloudflared/config.yml" "$SERVER:/home/ubuntu/.cloudflared/config.yml"
ssh "$SERVER" 'sudo chown -R ubuntu:ubuntu /home/ubuntu/.cloudflared /home/ubuntu/omg-data/secrets && sudo chmod 700 /home/ubuntu/omg-data/secrets /home/ubuntu/.cloudflared'
```

서버에서 최초 설치와 서비스를 등록합니다. `REPO_URL`은 실제 공개 GitHub 저장소 URL로 운영자가 직접 설정합니다.

```sh
ssh "$SERVER" 'sudo -u ubuntu REPO_URL=https://github.com/OWNER/REPOSITORY.git /home/ubuntu/omg-live/deploy/linux/update-live.sh'
ssh "$SERVER" 'sudo cp /home/ubuntu/omg-live/systemd/*.service /etc/systemd/system/ && sudo cp /home/ubuntu/omg-live/systemd/*.timer /etc/systemd/system/ && sudo chmod 0755 /home/ubuntu/omg-live/deploy/linux/run-ops-briefing.sh && sudo systemctl daemon-reload'
ssh "$SERVER" 'sudo systemctl enable --now omg-backend.service omg-frontend.service cloudflared.service omg-reset-demo.timer omg-ops-briefing.timer'
ssh "$SERVER" 'sudo timedatectl status'
ssh "$SERVER" 'sudo date --iso-8601=seconds'
ssh "$SERVER" 'sudo systemctl list-timers omg-reset-demo.timer --no-pager'
ssh "$SERVER" 'sudo systemctl list-timers omg-ops-briefing.timer --no-pager'
```

서버 `.env`에는 다음처럼 서버의 데이터·OAuth 파일 경로를 지정합니다. 실제 값과 비밀값은 이 문서, 로그, 커밋에 넣지 않습니다.

```dotenv
OMG_DB_PATH=/home/ubuntu/omg-data/omg.sqlite3
GOOGLE_CALENDAR_CREDENTIALS_PATH=/home/ubuntu/omg-data/secrets/credentials.json
GOOGLE_CALENDAR_TOKEN_PATH=/home/ubuntu/omg-data/secrets/token.json
```

서버로 전환한 뒤 Mac에서 기존 앱과 터널을 중지하려면 다음을 실행합니다. 등록되지 않은 launchd 항목은 `bootout`이 실패할 수 있으므로 해당 줄만 건너뜁니다.

```sh
for label in work.omg.backend work.omg.frontend work.omg.reset-demo; do
  launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
done
pkill -TERM -x cloudflared 2>/dev/null || true
```

서버 상태와 로그는 `systemctl status omg-backend omg-frontend cloudflared` 및 `journalctl -u <서비스명>`으로 확인합니다. Cloudflare Tunnel의 `config.yml`은 `/home/ubuntu/.cloudflared/config.yml`에서 읽으며, 앱 서비스는 백엔드 `127.0.0.1:8100`, 프론트엔드 `127.0.0.1:3000`으로만 수신합니다.

## 테스트 및 품질

```sh
make check
```

현재 check 반려/수정 사례 요약:

- 정산 입력 계약에서 `vendor_id`만 있는 업체 행을 허용하도록 보완했습니다.
- 정산 인증 쿠키가 브라우저 JavaScript에 노출되지 않도록 서버 측 httpOnly 설정을 확인했습니다.
- 잘못된 JSON 입력 뒤 정상 재시도와 재진입 후 마감 상태 보존을 검증했습니다.
- stale 3100/8100 프로세스가 E2E 결과를 오염시킬 수 있어, 독립 검수 전 기존 서버를 종료하고 다시 실행합니다.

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
