# DECISIONS.md — 결정 기록

형식: 날짜 / 결정 / 근거(누가). pm이 계속 추가한다. 확정된 것과 미결을 구분한다.

## 확정 (2026-11-21, 사용자 Pion 확인)

### 일정 분류
- 제목 끝이 `-문` 또는 `-진성`이면 음향 일정이다. 표준화·검수·정산에서 제외한다.
- 제목에 `위버스`가 있으면 송출 일정이다. 표준화에서 제외한다.
- 오프·휴가 등은 비업무 일정이다. 제외한다.

### 인물·표기
- 제목 하이픈 뒤 첫 토큰은 담당 PM이다. 추·쩐·종경은 PM과 TD를 겸임한다.
- 위치 칸의 `이름(TD)`는 TD다. `선겸(TD-300)`은 외주 TD비 300을 정산한다. 선겸은 외주 EFP 대표 겸 TD이고, `(TD)`만 있으면 비용이 없다.
- 금액 없이 적힌 `규`는 만규 감독(이만규)이다. 카메라 감독 겸 감독 배치 담당이다. 배치에는 포함하고 정산에서는 제외한다.
- 위치 칸 `-` 뒤 이름들은 내부 직원이다(정산 제외).
- 위치 칸 `/` 앞뒤는 날짜별로 달라지는 인원 그룹이다.
- `형달팀` 또는 형달이 맡은 일정은 업체 단위로 정산한다(감독 정산 제외).
- 해외 일정은 외주 감독이 없는 게 정상이다(간혹 1명 포함).
- 조용필 투어에 TD 표기가 없는 것은 TD 미정 상태이기 때문이다(보완 요청 대상).

### 금액
- `이름(짐벌110)`, `이름(장비40)`은 장비비가 포함된 인건비 단가다. 인건비로 정산한다.
- 사람이 아닌 품목(`TK3대(315)`, `드론(200)`)은 장비비다. 감독 정산에서 제외한다.
- 설명 맨 끝 숫자는 기획사에서 받는 총 견적(만원)이다.
- `-예정`, `-취소`, `-취소예정` 일정은 정산에 넣지 않는다.

### 시스템
- 정정은 승인 즉시 구글캘린더(테스트 캘린더)에 write-back하고, 웹앱에 버전으로 기록한다(SPEC 3-1).
- 보완 요청 채널은 이메일이다. 카카오톡은 보류한다(비즈니스 채널 없음).
- 단가표·장비 목록은 프로젝트용 더미를 쓴다. 테스트와 시연은 사용자 본인의 구글 계정과 테스트 캘린더로 한다.
- 기술 스택 지정 조건은 없다. SPEC 11장의 추천안을 M0에서 확정한다.

### 데이터 확인 사례 (정답 데이터 note에 반영)
- KO1KEYZ(11/7) 위치 칸의 `소연(39)`, `유리(39)`는 30의 오타다.
- 오마이걸팬미팅(11/21) `-취소예정`은 실제로는 취소되지 않은 확정 일정이다.

## 미결 (pm이 사용자에게 확인할 것)
1. **보완 요청 메일 받는 사람:** 캘린더 작성자 메일만 쓸지, 단계별 책임자(PM/TD) → 작성자 → 관리자 순서로 할지.
2. **TD 추론 범위:** 위치 칸에 TD가 없을 때 PM이 추·쩐·종경이면 TD로 본다(확정). 광·희웅처럼 다른 사람이 제목 담당일 때도 TD로 볼지는 미확정이다. 정답 데이터에서는 검사하지 않는다.
3. **테스트 메일 수신자 목록**(`TEST_EMAIL_ALLOWLIST`)
4. **페이지 구성 개편안**(SPEC 13장): 대시보드, 확인 필요 큐, 로그인 없는 보완 입력 페이지, 마스터 데이터, 설정.

## 기준
- 이 저장소는 2026-11-21 기획 대화의 결정만을 기준으로 새로 만든다. 상위 폴더의 이전 작업물은 반영하지 않는다.

## M0~M1 공통 결정 — 확정 (2026-11-21, 사용자 Pion 확인)

### 1. 기술 스택
- 프론트엔드: Next.js (`frontend/`)
- 백엔드/API: FastAPI (`backend/`)
- 업무별 에이전트 오케스트레이션: LangGraph
- DB: 로컬 SQLite로 시작하며 SQLAlchemy로 감싸 PostgreSQL로 교체 가능하게 한다.
- 정산 화면 인증: 서버 측 비밀번호 인증만 둔다.
- LLM 및 음성 인식: OpenAI API(Whisper 포함)를 사용한다.
- 외부 연동은 `SPEC.md`의 Google Calendar API·메일 규칙을 따르며 카카오톡은 보류한다.

### 2. 폴더 구조
- `docs/`: `SPEC.md`, `DECISIONS.md`
- `frontend/`: Next.js 애플리케이션
- `backend/`: FastAPI·LangGraph·SQLAlchemy 애플리케이션
- `fixtures/master/`: 인물·단가·장비·업체·차량 더미 마스터
- `fixtures/calendar_snapshot_2026-11-21.json`: 테스트 캘린더 원본
- `fixtures/golden_cases.json`: 파서 정답 데이터
- `tests/`: 단위·정답 데이터·정산 회귀·E2E 테스트
- 상위 폴더의 이전 작업물은 참고하지 않는다.

### 3. DB 설계 절차와 논리 영역
- 캘린더 이벤트 원문·동기화 상태, 표준화/파싱 결과, 이벤트 버전·변경 이력, 인물·단가·장비·업체·차량 마스터, 보완 요청·발송 기록, 정산 계산 근거·마감 상태, 에이전트 처리 로그의 논리 영역을 채택한다.
- 이벤트 버전에는 `SPEC.md` 3-1의 원문 스냅샷, 파싱 결과, 이전 버전과의 차이, 변경 출처·변경자·승인자·시각·사유를 저장한다.
- 앱 전용 상태는 캘린더 원문과 분리한다.
- 실제 테이블 설계는 M0 카드에서 sysra가 설계 문서로 제안하고, check가 독립 검수한다. pm이 검수 결과를 요약해 사용자 승인을 받은 뒤에만 마이그레이션을 만든다.

### 4. 파서 출력 JSON
- 입력 원문은 `raw` 영역에 보존하고, 파싱 결과는 `normalized` 영역에 저장한다.
- `normalized`를 `fixtures/golden_cases.json`의 `expect` 형식으로 변환하는 함수를 반드시 둔다.
- 정답 데이터 테스트는 원본 `normalized`를 직접 비교하지 않고 이 변환 함수의 결과를 `expect`와 비교한다.
- 변환 결과의 형식은 다음 키를 따른다: `category`, `pm`, `status`, `td[{name,fee}]`, `pay[{name,amount,kind,role}]`, `internal`, `vendor`, `overseas`, `quote`, `flags`.
- 금액 계산은 코드가 수행하고, LLM은 값 추출만 담당한다.

### 5. `make check`
- `make check`를 공통 품질 게이트로 둔다.
- `backend`: pytest, ruff, mypy
- `frontend`: eslint, tsc, Playwright
- 각 도구의 세부 설정은 M0에서 확정한다.
- M0에서는 정답 데이터 테스트와 2,000건 전체 파싱 테스트의 틀만 만들고 `skip` 처리한다.
- M1에서 위 두 테스트의 `skip`을 해제하고 통과시킨다.
- 웹 화면 카드에서는 브라우저 콘솔 오류 0개를 Playwright 검증에 포함한다.
- `fixtures/golden_cases.json`의 `compare_rules`를 정답 비교 규칙으로 사용한다. `unpaid_directors`는 미지급 감독 목록, `flags_include`는 flags 포함 항목, `in_settlement`는 정산 포함 여부, `settlement_month`는 정산 월, `missing_excludes`는 누락에서 제외할 항목으로 비교한다. M1-3은 이 규칙을 임의 변경 없이 적용한다.

## 마일스톤 계획 — 사용자 확인 (2026-12-04, 사용자 Pion 지시)
- M0: 프로젝트 골격·공통 품질 게이트·DB 설계 제안 문서.
- M1: 일정 파서 기반, 제목·위치·설명 파싱, 정답 데이터 및 2,000건 전체 검증.
- M2: 캘린더 동기화, 일정 보드, 이벤트 상세. 필요한 최소 인물 마스터를 포함한다. DB 설계안 승인 전에는 migration을 만들지 않으며, 동기화 결과는 임시 파일 또는 메모리 저장으로 화면을 먼저 구성할 수 있는지 카드 설계에서 검토한다.
- M3: 검수(누락 판정), 보완 요청 메일, 보완 입력 페이지.
- M4: 확인 필요 큐, 캘린더 write-back, 버전 기록.
- M5: 정산(비밀번호·마감), 단가표 더미.
- M6: 변경 알림, 입력 비서(음성), 에이전트 로그.
- M7: 공개용 배포(Cloudflare Tunnel, omg.pionra.work, 웹용 OAuth 클라이언트, 환경 변수화)와 공개 저장소 정리. 목표 2026-12-08. 회사 운영용(Access) 배포는 기말 제출 이후.
- 진행 순서(2026-12-05 갱신): M3 → M5 → M4 → M7 → M6(여유 시). 기말 공개 마감 2026-12-11 23:59.

### 해외 정답 사례 — 확정 (2026-12-04, 사용자 Pion 확인)
- `NCT127투어(방콕)-쩐`: `overseas=true`
- `골든디스크레드카펫(일본)-광(jtbc)`: `overseas=true`
- `NCTwish콘서트(자카르타)-쩐(SM)`: `overseas=true`

## Git 및 카드 완료 게이트 — 사용자 지시 (2026-12-05 갱신)
- 카드 구현은 `feature/<카드id>` 브랜치에서 수행하고 해당 브랜치에 커밋한다.
- check는 독립 검수에 통과하면 `kanban_complete` 전에 승인된 feature 브랜치를 `master`에 직접 병합하고, 작업 폴더를 `master`로 돌려놓는다. pm은 카드 브랜치를 병합하지 않는다.
- 카드 완료 기준에는 브랜치 커밋 여부, 커밋 식별자, `make check` 및 카드별 검증 결과를 포함한다.
- 마일스톤의 마지막 카드가 `done`이 되면 pm이 검수 통과 병합 커밋에 `m0`, `m1`, `m2`, `m3` 등의 태그를 붙이고 태그 대상과 clean `master`를 확인한다. M3의 마지막 카드 `t_82d5d306`이 done이 되면 `m3` 태그를 붙인다.
- 카드는 공유 workspace에서 한 번에 하나만 실행한다. 선행 관계는 `kanban_link`로만 연결하고, 선행 카드가 done이면 다음 카드가 자동으로 시작되도록 한다. 선행 카드가 있는 카드는 blocked로 만들지 않고 todo로 둔다.
- blocked는 로그인·비밀번호·승인 등 실제 사용자 입력이 필요할 때만 `needs_input`으로 사용한다. 시연 보고나 사용자의 사후 승인을 이유로 다음 카드를 막지 않는다. 공개 배포 카드 D는 시작 전에 사용자 확인을 받으며, 그때까지 `needs_input`으로 둔다.
- DECISIONS.md 등 결정 문서는 카드가 실행 중이 아닐 때 pm이 `master`에 바로 커밋한다. 카드가 실행 중이면 작업을 중단하지 말고 카드 완료 후 반영한다.

## 배포 결정 — 확정 (2026-12-04, 사용자 Pion 확인)

### 배포 주소 및 연결
- 배포 주소는 `https://omg.pionra.work`로 한다. 도메인은 Cloudflare에서 관리한다.
- 외부 연결은 Cloudflare Tunnel을 사용한다. 최초에는 사용자 Mac에서 실행하고, 이후 VPS로 이전해도 같은 터널을 사용한다.
- M2 완료 후 M7 이전에 시연용 터널 연결을 먼저 검증한다.

### 접근 제어 및 알림 (2026-12-05 수정, SPEC v1.7 11-1장)
- 같은 코드를 두 인스턴스로 배포한다.
  - 수업 공개용 `omg.pionra.work`: 로그인 없이 누구나 접속(시크릿 창·휴대폰). 정산 화면은 정산 비밀번호, 캘린더 쓰기·메일 발송 등 외부 변경은 관리자 비밀번호(서버 측). 데모 비밀번호는 첫 화면에 안내. 테스트 캘린더, 공개용 DB, `TEST_EMAIL_ALLOWLIST` 수신자만.
  - 회사 운영용(별도 서브도메인, 예 `ops.pionra.work`): Cloudflare Access 허용 이메일 목록으로 전체 접근 제한 + 앱 내부 비밀번호(비공개). 회사 캘린더, 분리 DB·토큰. 기말 제출 이후.
- 이전 결정 "웹앱 전체를 Access로 제한하고 앱 안에는 정산 비밀번호만 둔다"는 운영용에만 적용한다.
- Calendar push 알림 수신 주소는 Cloudflare Access bypass 대상으로 둔다.
- push 알림 요청은 앱에서 채널 토큰으로 검증한다.

### 환경 변수 및 주소 관리
- API 주소, 프론트 주소, OAuth 리디렉션 주소, 메일 링크 주소는 모두 환경 변수로 받는다.
- localhost 주소를 코드에 고정하지 않는다. 로컬 개발 기본값이 필요한 경우에도 코드 상수 대신 환경 설정으로만 제공한다.

## 정산·DB 결정 — 확정 (2026-12-05, 사용자 Pion 승인)
- 정산 세금: 원천징수 3.3%와 부가세는 세무사가 처리한다. 앱은 세금을 계산하지 않고 원 금액 그대로 정산한다.
- DB 설계안(`docs/DB_DESIGN_PROPOSAL.md`) 승인. 7장 미결 10개는 SPEC 11-2장대로 확정. migration 카드 진행 가능.
- DB 경로는 환경 변수 `OMG_DB_PATH`(기본 `backend/omg.db`)로 받는다. 첫 DB 카드에서 `backend/app/db.py`의 고정 경로를 바꾸고 `.env.example`에 추가한다.
- 보완 요청 수신자: 단계 책임자 → 작성자 → 관리자. 공개용은 허용 목록 밖이면 발송하지 않고 기록만 남긴다.
- 인물 마스터 더미에서 `규`는 만규 감독(PM·감독 배치 담당, SPEC 2장)이며 TD가 아니다. PM·TD 겸임은 추·쩐·종경만이다.

## M3 실행 결정 — 확정 (2026-12-05, 사용자 Pion 지시)
- 테스트 메일 허용 목록(`TEST_EMAIL_ALLOWLIST`)은 `pionra@gmail.com`이다.
- 메일은 Gmail API로 보낸다. `gmail.send` 권한 추가 로그인은 M3-2 시작 시점에 사용자가 직접 수행한다. M3-0과 M3-1은 메일 없이 먼저 진행한다.
- 데모용 비밀번호는 사용자가 `.env`에 직접 입력한다. 변수명은 `SETTLEMENT_PASSWORD`, `ADMIN_PASSWORD`로 한다. 비밀번호 값은 저장소·로그·채팅에 기록하지 않는다.
- 공개 첫 화면에는 정산 비밀번호만 안내하고 관리자 비밀번호는 표시하지 않는다.
- 카드 검수 요청 템플릿은 `sysra가 kanban_request_review 도구를 reviewer="check"로 호출`로 작성한다. 터미널의 `hermes kanban assign`/`hermes kanban request-review` CLI 문구는 카드에 넣지 않는다.
- M3-0은 사용자가 직접 unblock한다. M3-2 시작 전 Gmail API 권한 추가 로그인과 사용자 입력 게이트를 확인한다.

## 일정 대상 기간 정정 — 확정 (2026-12-07, 사용자 Pion 확인)
- 원래 의도한 기본 대상 기간은 `2026-10-01 ~ 2026-12-31`이며 10월·11월·12월 일정을 포함한다.
- D-5에 기록된 `OMG_EVENT_RANGE_END=2026-11-30` 및 11월 말 종료 기준은 사용자 오타로 정정한다.
- 일정 시작일 기준으로 Asia/Seoul `2026-10-01 00:00` 이상, `2027-01-01 00:00` 미만을 처리 범위로 한다. 환경 변수 표기는 `OMG_EVENT_RANGE_END=2026-12-31`을 사용한다.
- 정산 월 목록은 시작·종료 환경 변수에서 계산하며, 기간에 포함되는 2026-10·2026-11·2026-12를 허용한다.

## D-12 입력 비서 LLM 공급자 전환 — 확정 (2026-12-07, 사용자 Pion 지시)
- 입력 비서의 기본 LLM 공급자는 Gemini로 전환한다. `LLM_PROVIDER`가 `gemini` 또는 `openai`를 선택하며 기본값은 `gemini`다.
- Gemini 설정은 `GEMINI_API_KEY`와 `GEMINI_MODEL` 환경 변수로만 받는다. 실제 키 값은 저장소·로그·카드·요약에 기록하지 않는다.
- Gemini 어댑터는 MediaRecorder 음성 blob 또는 텍스트를 입력으로 받아 받아쓰기 문장과 구조화 추출 JSON을 함께 반환한다. 서버에서 JSON 응답 스키마를 재검증한다.
- `GEMINI_API_KEY`가 없으면 기존처럼 규칙 파서 fallback으로 동작하며 앱을 중단하지 않는다.
- 테스트는 fake 어댑터만 사용한다. 실제 키 검증은 check가 짧은 텍스트 1건과 짧은 음성 1건의 추출 결과만 확인하며, 캘린더 반영은 하지 않는다.

## D-20~D-22~D-21 진행 순서 및 운영 예약 — 확정 (2026-12-09, 사용자 Pion 지시)
- 병렬 진행을 취소하고 순서를 D-20 → D-22 → D-21로 고정한다.

## D-23 시연 범위 및 신규 일정 흐름 — 확정 (2026-12-09, 사용자 Pion 지시)
- D-20~D-22는 check 승인 후 master 병합 완료 상태로 보존하며, D-23은 기존 카드의 후속 범위로 별도 구현한다.
- `OMG_CLASSIFY_SINCE` 이후 캘린더 생성·수정 일정만 자동 classify → review → supplement_request 대상이다. 이전 일정은 `정형화 전(원본)`으로 표시하고 누락 판정·메일·확정 배지를 적용하지 않는다.
- 과거 일정은 관리자 정형화 실행으로 개별 처리할 수 있다. 이벤트 상세·보드·`/ops/summary`·정산 확인 필요는 classify 기반 review 결과만 사용하고 예전 label-search `review.py` 경로는 제거한다.
- 일정 입력 테스트 `/try`의 미리보기는 Calendar write 없이 classify → review 결과를 표시한다. 관리자 승인 시에만 테스트 캘린더에 삽입하고, 생성·동기화·분류·검수·메일 단계를 5초 폴링으로 표시한다.
- 새 일정 탭은 `OMG_CLASSIFY_SINCE` 이후 최근 수정순으로 표시하며, 직접 캘린더 입력·`/try` 입력·앱 수정 출처와 처리 단계 및 마지막 동기화 시각을 표시한다. 증분 동기화는 20초 이내를 목표로 한다.
- D-23 테스트의 Calendar write는 지정된 테스트 캘린더에만 허용하며, 메일은 fake 또는 `TEST_EMAIL_ALLOWLIST` 수신자만 허용한다. 배포와 실제 결제·회계 write는 범위 밖이고 배포는 사용자가 `omg-deploy`로 수행한다.
- 공유 작업 폴더 `/Users/pion/kmu-agent/last_test/git`는 한 번에 한 카드만 사용한다. D-20 검수·병합이 끝날 때까지 다른 카드는 브랜치를 전환하지 않는다.
- 현재 D-22 변경은 `feature/t_769028a1`에 커밋된 상태로 보존한다. 삭제하거나 stash하지 않는다. 작업 폴더를 `feature/t_28a06c1a`로 전환하고 clean 상태를 확인한 뒤 check가 D-20을 단독 재검수한다.
- D-20 병합 후 `feature/t_769028a1`을 최신 `master`에 rebase 또는 master 병합하고, 일반 `make check`와 `MAIL_ADAPTER=fake make check`를 모두 통과시킨다.
- `ops/SOUL.md`는 사용자가 Hermes 프로필에 직접 만든다. 저장소에는 동일한 운영 지침을 보호 대상이 아닌 `docs/ops-agent-instructions.md`로 둔다. check는 저장소의 `docs/ops-agent-instructions.md`를 확인하며 `ops/SOUL.md` 존재 여부는 검수 기준에서 제외한다.
- 예약 실행은 `omg-ops-briefing.timer` systemd timer로 제공하며 Asia/Seoul 기준 08:30과 18:30에 각각 `POST /ops/schedule/{ops_morning|ops_evening}/run`을 호출한다. 설치 단계는 `deploy/linux`와 `update-live.sh`에 기록한다. Hermes ops는 그 위에서 summary를 읽고 판단·브리핑하는 에이전트 역할을 한다.
- 카드가 check 승인 후 master에 병합될 때마다 사용자에게 알리고, 사용자가 `omg-deploy`를 직접 실행한다. PM은 배포를 수행하지 않는다.

## D-21 정산 보강 결정 — 확정 (2026-12-09, 사용자 Pion 지시)
- 위치 표기의 `이름(TD)`처럼 비용이 없는 TD는 정상 상태로 본다. 확인 필요/미지급 감독으로 올리지 않는다. `TD` 비용 표기가 있으나 금액을 읽지 못한 경우에만 확인 필요로 올린다.
- `settlement_review`는 실제 에이전트로 구현한다. Gemini에는 코드가 계산한 사람별 합계·장비비·업체비·견적 대비 비율·확인 필요 목록만 전달하고, 3~5줄 요약을 받는다.
- Gemini 응답에 계산 입력에 없는 숫자가 포함되면 응답을 폐기하고 규칙 기반 요약으로 대체하며 `caught_error`를 기록한다. 정산 API와 화면 상단에는 `정산 검토 에이전트` 카드를 표시하고 출처를 `LLM` 또는 `규칙`으로 구분한다.
- 2026-10 정산 회귀 기준은 산들·베리베리·10cm의 비용 없는 TD를 확인 필요에서 제외하고, 10cm 외주 합계 1055를 유지하며, 새 숫자 혼입 요약을 규칙 요약으로 대체하는 것이다.

## D-24 테스트 캘린더 실제 삽입·상태 근거 보강 — 확정 (2026-12-09, 사용자 Pion 지시)
- `/try`의 `테스트 캘린더에 추가`는 메모리 기록이 아니라 `GoogleCalendarSource.events.insert`로 지정된 테스트 캘린더에 실제 삽입한다. 종일 일정의 end는 시작일 다음 날로 설정하고, 응답에는 provider가 반환한 실제 `event_id`, `htmlLink`, `created`를 보존한다.
- 삽입 실패 시 `calendar_write=false`와 안전한 실패 사유를 반환한다. `omg_source=/try` 표식은 남기되 앱 자신의 변경을 동기화에서 제외하지 않으며, 새 일정은 실제 classify → review → 메일 흐름을 탄다.
- `/try/calendar/{event_id}/status`는 메모리 `_try_records`가 아닌 영속 DB의 동기화·classify·review·메일 기록으로 단계를 판정한다. 각 단계에 실제 시각을 포함하며, 메일이 불필요한 경우 그 사유를 표시한다. 서버 재시작 후에도 상태가 유지되어야 한다.
- 화면은 실제 상태를 5초마다 조회하고 현재 단계 하나만 표시한다. 상단 상태와 하단 단계는 같은 서버 상태를 사용한다.
- fake 캘린더 어댑터로 insert 호출·실패 응답·단계 판정을 검증한다. check는 실제 서버 또는 지정 테스트 캘린더에서 Google Calendar API read-back으로 삽입된 이벤트 존재를 확인한다.

## D-25 보완 요청 메일 링크·배포 타이머 보강 — 확정 (2026-12-09, 사용자 Pion 지시)
- 보완 요청 메일은 일정 ID가 아니라 `create_link(event, stage)`가 발급한 토큰을 `{MAIL_LINK_BASE_URL}/supplement/{token}`에 넣는다. 같은 일정·같은 버전·같은 단계에는 유효한 링크를 재사용한다.
- 공개 메일 링크의 `MAIL_LINK_BASE_URL`은 `https://omg.pionra.work`이며, 비어 있으면 발송하지 않고 `caught_error`를 기록해 관리자에게 알린다. `.env.example`에 이 설정과 운영 주의사항을 설명한다.
- 기존 일정 ID 링크는 범위 안 일정에 한해 새 토큰 발급 후 토큰 URL로 리다이렉트한다. 만료는 410, 없는 링크는 404로 사람이 읽을 수 있게 안내한다.
- `omg-reset-demo`는 `OMG_CLASSIFY_SINCE` 이후 일정의 유효한 `SupplementLink`를 삭제하지 않는다. `update-live.sh`는 `omg-ops-briefing.timer`를 멱등 설치하고 서비스 ExecStart는 `/bin/bash /home/ubuntu/omg-live/deploy/linux/run-ops-briefing.sh`로 고정한다.
- D-25 검수는 fake 메일과 실제 링크 GET/E2E 흐름을 확인하되, 메일은 fake 또는 `TEST_EMAIL_ALLOWLIST`, 캘린더는 지정 테스트 캘린더만 사용한다. 운영 Calendar/Gmail·지급·회계 쓰기는 금지한다.
- `calendar_write`, `status`, `완료` 등 외부 호출 결과 없이 성공을 고정 반환하는 경로를 전체 점검하고, 발견 시 수정한다. 실제 운영 캘린더·메일 쓰기와 결제·회계 API 호출은 금지한다.

## D-27 GPT 분류 에이전트 패치 — 확정 (2026-12-10, 사용자 Pion 지시)
- Claude가 작성한 GPT 분류 에이전트 패치 `../claude-xfer/d27-gpt-classify.patch`의 두 커밋(GPT 분류 에이전트, OpenRouter 연결)을 최신 `master`에 `git am -3`로 적용한다. 적용 전 `git apply --check`를 통과해야 한다.
- 분류 공급자는 서버 환경 변수로 선택하며, 사용자가 설정한 `LLM_PROVIDER=openai`, `CLASSIFY_PROVIDER=openai`, `OPENROUTER_API_KEY` 환경을 사용한다. 키 값은 저장소·로그·카드·요약에 기록하지 않는다.
- check는 실제 원문 5건, 근거 검증, 실패 시 규칙 기반 대체, 숫자 가드, OpenRouter 전환을 `backend/tests/test_gpt_classify.py`와 `make check`로 독립 검수한다.
- D-27은 분류 에이전트 패치 적용 범위만 다룬다. 운영 Calendar/Gmail·결제·회계 쓰기와 실제 배포는 수행하지 않으며, 배포는 사용자가 `omg-deploy`로 수행한다.
- D-27 check 승인·master 병합 후에만 D-26을 시작한다. 공유 작업 폴더는 동시에 한 카드만 사용한다.
## D-27 분류 에이전트 GPT 전환 — 구현 세부 결정 (2026-12-10, Claude 구현)
- LLM 공급자를 Gemini에서 OpenAI GPT로 바꾼다(Gemini 응답 불안정). 분류(classify)·입력 비서·정산 검토 에이전트가 `backend/app/llm_openai.py` 한 곳을 통해 호출하며 기본 모델은 `gpt-5.4-mini`, 음성 인식은 `gpt-4o-mini-transcribe`다. 키는 서버 `.env`의 `OPENAI_API_KEY`에만 둔다.
- 분류 에이전트는 GPT 구조화 출력(strict JSON schema)으로 필드마다 값·근거 구절·신뢰도를 받는다. 지시문에는 SPEC 5장 표기 규칙과 정답 3건(산들·베리베리·10cm)을 넣는다.
- 코드가 근거 구절이 원문(제목·위치·설명)에 실제로 있는지 공백 무시 비교로 확인하고, 없으면 값을 버리고 `caught_error(evidence_not_in_source)`로 기록한다. 카메라 총수·무인 카메라는 코드가 계산한다. GPT가 비운 필드는 규칙 추출값으로 채운다.
- GPT 미설정·실패 시 규칙 추출(`rule_fields`)로 대체하고 `rules_fallback`과 `caught_error`를 남긴다. 규칙 추출은 라벨 검색이 아니라 실제 표기(첫 줄 장소, `N일 세팅`, `N-M일 공연`, `EFP n`, `camN`, 괄호 모델·차량·렌즈, 마지막 줄 견적)를 읽는다. 장소는 위치 칸이 아니라 설명에서 찾는다.
- 검수는 `agents/analysis.py`의 `analyze_event`/`review_fields`가 분류 결과로 1~3단계 필수 항목을 판정한다(4·5단계는 선택). 검증 규칙: 신뢰도 0.7 미만, camN과 위치 칸 카메라맨 수(규 포함, 달리 제외, 보조 허용) 불일치, 카메라맨 > 장비.
- 보드·상세·`/try`·그래프(동기화 후 메일)가 모두 `analyze_event`를 쓴다. 결과는 일정 내용+프롬프트 버전 해시로 캐시해 같은 버전에 GPT를 다시 부르지 않는다. 정형화 전 일정은 규칙 파서의 분류·PM만 보여주고 누락·메일은 만들지 않는다. "정형화 실행"한 일정은 앱에 정형화 결과를 저장하고 이후 정형화된 일정으로 보여준다(캘린더 원문은 바꾸지 않으며 `calendar_updated=false`).
- 정산 금액 계산은 코드 그대로다. 정산 검토 에이전트는 GPT가 3~5줄 요약을 쓰고, 입력에 없는 숫자가 나오면 규칙 요약으로 대체한다.
- (2026-12-10 추가) OpenRouter 크레딧도 쓸 수 있다. `OPENROUTER_API_KEY`가 있으면 그 키가 우선하고, 주소는 `https://openrouter.ai/api/v1`, 기본 모델은 `openai/gpt-5.4-mini`, 음성 인식은 OpenRouter STT(`openai/gpt-4o-transcribe`, base64 JSON)다. 추론 강도는 OpenRouter 형식(`reasoning.effort=low`)으로 보낸다.
- 사용자는 D-27의 패치 선행 `git apply --check` 실패를 예외로 승인했다. 해당 패치는 pre-D27 기준으로 만들어졌고, 적용 전 master `ba208a2`에서 apply-check 통과가 확인되었으며, 최신 master 또는 이미 적용된 브랜치에서 `already exists`가 발생하는 것은 정상이다.
- D-27의 최종 완료 기준은 (1) feature 브랜치에 `d04b528`와 `d7658d4` 두 패치 커밋이 존재함, (2) `make check` 통과, (3) `backend/tests/test_gpt_classify.py` 전체 통과 및 실제 snapshot 원문 5건 검증 커밋 `6ce47bc` 포함 여부다. 최신 master에서 패치 파일을 다시 `git apply --check`하는 항목은 완료 기준에서 제거한다.
- 실제 OpenRouter 품질 평가는 D-27 check 범위에서 제외한다. 서버 배포 후 사용자가 서버 키로 `/try`에서 확인한다. 키 값과 실제 응답은 저장소·로그·카드에 기록하지 않는다.
