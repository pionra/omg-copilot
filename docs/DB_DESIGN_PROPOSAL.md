# OMG 중계 일정·정산 코파일럿 DB 설계 제안

- 상태: **승인됨 (2026-12-05, 사용자 Pion)** — 7장 미결 10개는 SPEC 11-2장 결정으로 확정
- 범위: SQLAlchemy로 감싼 SQLite 논리 설계. 실제 테이블·DDL·마이그레이션은 만들지 않는다.
- 기준: [SPEC.md](SPEC.md), [DECISIONS.md](DECISIONS.md), [AGENTS.md](../AGENTS.md)
- 승인 게이트: 이 문서는 `check`의 독립 검수와 PM의 사용자 승인 전까지 제안으로만 취급한다. 승인 전에는 migration을 생성하지 않는다.

## 1. 설계 원칙과 범위

1. Google Calendar가 일정의 단일 원천이다. 캘린더에서 받은 원문은 변경하거나 덮어쓰지 않고 보존한다.
2. 파서 결과는 `raw`와 `normalized`를 분리한다. `normalized`는 [DECISIONS.md의 확정 JSON 키](DECISIONS.md)를 따른다.
3. 이벤트 버전은 최초 동기화부터 모든 변경을 순서대로 보존한다. 되돌리기도 새 버전으로 기록한다.
4. 정산 확정, 보완 발송 여부, 중복 배치 확인 완료처럼 캘린더에 쓸 필요가 없는 값은 앱 전용 상태 영역에 둔다.
5. 금액은 정수 만원 단위로 저장하고 계산은 애플리케이션 코드가 수행한다. LLM은 값 추출만 담당한다.
6. SQLite에서 시작하되 SQLAlchemy 타입·관계·제약은 PostgreSQL 전환을 막지 않도록 특정 SQLite 기능에 의존하지 않는다.
7. 모든 시각은 UTC 저장을 기본으로 하고 표시 시 `Asia/Seoul`로 변환한다. 시간대 자체가 명세에서 확정되지 않은 부분은 아래 미결 사항으로 표시한다.

## 2. 논리 영역 요약

검수 누락을 막기 위해 확정된 논리 영역을 다음 **8개**로 나눈다.

| 번호 | 논리 영역 | 책임 | 캘린더 원문과의 관계 |
|---|---|---|---|
| 1 | 캘린더 이벤트 원문·동기화 | Google Calendar 식별자, 원문, etag, syncToken 상태 보존 | 원천 데이터. 수정하지 않음 |
| 2 | 표준화·파싱 결과 | 분류, 필드 추출, `raw`/`normalized`, 신뢰도와 플래그 보존 | 한 이벤트 버전에서 생성 |
| 3 | 이벤트 버전·변경 이력 | v1부터 순서·차이·출처·승인·사유 기록 | 원문 스냅샷을 포함하는 불변 이력 |
| 4 | 인물·단가 마스터 | 인물/별칭/역할/이메일과 감독 단가표 | 파싱·정산의 참조 데이터 |
| 5 | 장비·업체·차량 마스터 | 보유 장비, 렌탈 업체, 차량과 수량/상태 | 기술 준비·수요 집계의 참조 데이터 |
| 6 | 보완 요청·발송 기록 | 누락 항목, 책임자, 이메일 발송·응답 상태 | 앱 전용 상태. 캘린더 원문과 분리 |
| 7 | 정산 계산 근거·마감 | 이벤트 버전별 금액 근거, 월별 상태, 마감 후 변경 | 앱 전용 상태. 지급·송금은 하지 않음 |
| 8 | 에이전트 처리 로그 | 오케스트레이션·파싱·검수·알림 등 실행 추적 | 앱 전용 상태. 비밀값은 저장하지 않음 |

## 3. 공통 매핑 규칙

- PK 후보: SQLAlchemy `Uuid`를 바로 전제하지 않고 `String(36)` UUID를 애플리케이션에서 생성한다. SQLite와 PostgreSQL에서 동일한 외부 식별자를 유지하기 위한 제안이다. 최종 PK 타입은 미결이다.
- 외부 식별자: Google의 `event.id`, `calendar.id`, `etag`는 별도 컬럼에 보존한다. Google ID를 내부 PK로 사용하지 않는다.
- 시간: `DateTime(timezone=True)` 후보. SQLite에서는 SQLAlchemy 변환을 사용하고, DB에 저장할 값은 UTC로 정규화한다.
- JSON: 원문/normalized/diff/플래그처럼 구조가 바뀔 수 있는 값은 `JSON` 후보로 둔다. 핵심 조회·조인 필드는 별도 컬럼으로 중복 보관한다.
- 금액: `Integer` 후보, 단위는 만원. 부가세 계산 결과도 정수 만원 단위로 저장하며 반올림 규칙은 미결이다.
- 상태·출처·역할: Python `enum.Enum`을 애플리케이션 검증에 사용하되 DB에는 문자열을 저장하는 방향을 제안한다. 신규 상태 추가 때 migration 부담을 줄인다.
- 모든 엔터티에 `created_at`, 변경 가능한 엔터티에 `updated_at`을 둔다. 삭제 대신 `is_active` 또는 상태 전환을 우선한다.
- FK 삭제 정책은 원문 이력을 보존해야 하므로 기본 `RESTRICT`/보존 방향을 제안한다. 정확한 cascade 정책은 migration 전에 확정한다.

## 4. 영역별 엔터티 제안

### 4.1 캘린더 이벤트 원문·동기화

**후보 엔터티**

- `calendar_sources`: `id` PK, `google_calendar_id` UNIQUE, `display_name`, `source_kind`, `is_write_allowed`, `created_at`, `updated_at`.
  - 쓰기 허용 여부는 설정값일 뿐이며, AGENTS.md가 허용한 테스트 캘린더 외에는 쓰지 않는다.
- `calendar_sync_states`: `id` PK, `calendar_source_id` FK, `sync_token` nullable, `last_full_sync_at`, `last_success_at`, `last_error`, `status`, `updated_at`.
  - `calendar_source_id`에 UNIQUE를 두어 소스별 현재 동기화 상태를 하나로 제한한다.
- `calendar_events`: `id` 내부 PK, `calendar_source_id` FK, `google_event_id`, `ical_uid` nullable, `creator_email` nullable, `google_etag`, `google_updated_at`, `raw_title`, `raw_location`, `raw_description`, `raw_start`, `raw_end`, `raw_timezone`, `raw_extended_properties` JSON, `is_deleted`, `last_seen_at`, `created_at`, `updated_at`.
  - `(calendar_source_id, google_event_id)` UNIQUE. 삭제 이벤트도 이력 연결을 위해 행을 지우지 않고 `is_deleted`로 표시한다.

**인덱스**

- `calendar_events(calendar_source_id, google_event_id)` UNIQUE
- `calendar_events(google_updated_at)`
- `calendar_events(creator_email)`
- `calendar_events(raw_start, raw_end)`
- `calendar_events(is_deleted, last_seen_at)`

원문 컬럼은 API 응답의 제목·위치·설명·날짜와 작성자·etag를 그대로 담는다. `This is an event reminder` 제거 등 표준화는 이 영역에서 수행하지 않는다.

### 4.2 표준화·파싱 결과

**후보 엔터티**

- `event_parses`: `id` PK, `calendar_event_id` FK, `event_version_id` FK nullable(버전 생성 순서상 nullable 허용 후보), `parser_version`, `raw` JSON, `normalized` JSON, `confidence` JSON, `flags` JSON, `parse_status`, `error_message` nullable, `created_at`.
  - `raw`에는 파서 입력 원문 투영을 보존하고, `normalized`에는 `category`, `pm`, `status`, `td[{name,fee}]`, `pay[{name,amount,kind,role}]`, `internal`, `vendor`, `overseas`, `quote`, `flags`를 저장한다.
  - `event_version_id`를 통해 어느 버전에 대한 결과인지 추적한다. 파서 재실행 결과는 UPDATE가 아니라 새 행으로 남기는 방향이다.

**관계·인덱스**

- `calendar_events 1:N event_parses`
- `event_versions 1:N event_parses` 또는 대표 결과를 `event_versions.parse_id`로 연결하는 방식 중 하나를 migration 전에 확정한다.
- `event_parses(calendar_event_id, created_at)` 및 `event_parses(parse_status)` 인덱스.

파싱 결과의 구조 상세와 golden case 비교는 코드 계약으로 두며, 이 문서는 JSON 스키마를 새로 확정하지 않는다.

### 4.3 이벤트 버전·변경 이력

**후보 엔터티**

- `event_versions`: `id` PK, `calendar_event_id` FK, `version_number` Integer, `raw_snapshot` JSON, `normalized_snapshot` JSON nullable, `diff` JSON nullable, `change_source`, `changed_by_person_id` FK nullable, `approved_by_person_id` FK nullable, `changed_at`, `approved_at` nullable, `reason` nullable, `google_etag` nullable, `app_edit_id` nullable, `is_current`, `created_at`.
  - `(calendar_event_id, version_number)` UNIQUE. 최초 동기화는 `version_number=1`.
  - `change_source` 후보: `calendar_sync`, `pm_calendar_edit`, `app_correction`, `input_assistant`, `agent_proposal_approved`, `rollback`.
  - `raw_snapshot`에는 제목·위치·설명·날짜 원문을, `normalized_snapshot`에는 해당 시점 파싱 결과를 함께 둔다.
- `event_change_links`: `id` PK, `calendar_event_id` FK, `from_version_id` FK nullable, `to_version_id` FK, `change_kind`, `created_at`.
  - `diff`만으로 충분한지, 화면 조회를 위해 별도 연결 행이 필요한지는 미결이다. 제안은 타임라인 조회와 rollback 감사 추적을 위해 둔다.

**인덱스**

- `event_versions(calendar_event_id, version_number)` UNIQUE
- `event_versions(calendar_event_id, is_current)`
- `event_versions(changed_at)`
- `event_versions(change_source)`

정정 확정 → 테스트 캘린더 write-back → 새 버전 기록의 순서를 서비스 계층에서 보장한다. etag 충돌이면 덮어쓰지 않고 재동기화 및 확인 필요 큐로 보내며, DB는 충돌 시도 로그를 남길 수 있도록 `agent_runs`와 연결한다.

### 4.4 인물·단가 마스터

**후보 엔터티**

- `people`: `id` PK, `display_name`, `email` nullable, `person_type`, `settlement_type` nullable, `is_active`, `created_at`, `updated_at`.
  - `person_type` 후보: `pm`, `td`, `freelancer`, `internal`, `vendor_contact`, `director`.
- `person_aliases`: `id` PK, `person_id` FK, `alias` UNIQUE 후보, `source`, `created_at`.
- `director_rates`: `id` PK, `person_id` FK, `rate_kind`, `amount_manwon`, `effective_from`, `effective_to` nullable, `style` nullable, `genre_strength` nullable, `good_directors` JSON nullable, `created_at`, `updated_at`.
  - 기간이 겹치는 단가를 허용할지와 유형별 단가 컬럼을 별도 행으로 둘지는 미결이다. 기간별 행 모델을 제안한다.

**인덱스·관계**

- `person_aliases(alias)` UNIQUE 후보, `people(email)`, `director_rates(person_id, effective_from)`.
- `people 1:N person_aliases`, `people 1:N director_rates`.
- 이벤트의 `creator_email`은 원문에 문자열로 보존하고, 인물 매칭 FK는 nullable로 둔다. 마스터 누락이 원문 저장을 막지 않아야 한다.

### 4.5 장비·업체·차량 마스터

**후보 엔터티**

- `equipment_items`: `id` PK, `name`, `alias` nullable, `quantity`, `unit`, `is_active`, `created_at`, `updated_at`.
- `equipment_vendors`: `id` PK, `name`, `vendor_kind`, `contact_email` nullable, `priority`, `is_active`, `created_at`, `updated_at`.
  - `vendor_kind` 후보: `primary`, `emergency`.
- `vehicles`: `id` PK, `name`, `vehicle_type` nullable, `quantity`, `is_active`, `created_at`, `updated_at`.
- `equipment_aliases`: `id` PK, `equipment_item_id` FK, `alias`, `created_at`.

장비·차량의 일정별 수요, 렌탈, 충돌은 확정 이벤트 버전에서 계산하는 앱 상태로 두며 마스터에 원문을 덮어쓰지 않는다. 장비 수요와 대여 이력의 구체적인 엔터티는 명세에 없는 추가 설계이므로 M1 이후 별도 승인 대상으로 보류한다.

**인덱스**

- `equipment_items(alias)`, `equipment_aliases(alias)`, `equipment_vendors(vendor_kind, priority)`, `vehicles(vehicle_type)`.

### 4.6 보완 요청·발송 기록

**후보 엔터티**

- `supplement_requests`: `id` PK, `calendar_event_id` FK, `event_version_id` FK nullable, `stage`, `missing_items` JSON, `assignee_person_id` FK nullable, `assignee_email` nullable, `status`, `due_at` nullable, `response_at` nullable, `approved_at` nullable, `input_payload` JSON nullable, `created_at`, `updated_at`.
  - `stage` 후보: `intake`, `td_assignment`, `operations`, `technical`, `change_management`.
  - `status` 후보: `open`, `sent`, `responded`, `approved`, `dismissed`.
- `notification_deliveries`: `id` PK, `supplement_request_id` FK nullable, `calendar_event_id` FK nullable, `recipient_email`, `channel`, `subject` nullable, `sent_at` nullable, `delivery_status`, `responded_at` nullable, `provider_message_id` nullable, `error_message` nullable, `created_at`.
  - 채널은 현재 `email`만 확정하고, 어댑터 확장을 위해 문자열 후보로 둔다. 카카오톡은 보류이며 구현하지 않는다.

**관계·인덱스**

- `calendar_events 1:N supplement_requests`, `supplement_requests 1:N notification_deliveries`.
- `supplement_requests(calendar_event_id, stage, status)`, `notification_deliveries(recipient_email, sent_at)`, `notification_deliveries(delivery_status)`.

수신자 우선순위는 미결이다. 확정 전에는 `creator_email`을 기본 근거로 저장하고, 단계 책임자 매칭 결과는 nullable FK/이메일로 남긴다. TEST_EMAIL_ALLOWLIST 밖으로 발송하지 않는 안전장치는 설정·서비스 계층에서 강제한다.

### 4.7 정산 계산 근거·마감 상태

**후보 엔터티**

- `settlement_periods`: `id` PK, `period_month` DATE 또는 `YYYY-MM` 문자열 후보, `status`, `confirmed_by_person_id` FK nullable, `confirmed_at` nullable, `closed_by_person_id` FK nullable, `closed_at` nullable, `created_at`, `updated_at`.
  - `(period_month)` UNIQUE. `status` 후보: `draft`, `review`, `confirmed`, `closed`.
- `settlement_lines`: `id` PK, `settlement_period_id` FK, `person_id` FK nullable, `vendor_id` FK nullable, `calendar_event_id` FK, `event_version_id` FK, `line_kind`, `amount_manwon`, `vat_manwon` nullable, `settlement_type` nullable, `comparison_status`, `notes` nullable, `created_at`.
  - `vendor_id`는 `equipment_vendors.id`를 참조하는 FK 후보로 제안한다.
  - `line_kind` 후보: `freelance_labor`, `td_fee`, `equipment`, `vendor`.
  - 개인 외주와 업체 단위 정산을 같은 표에서 표현하되 `person_id`와 `vendor_id` 중 하나만 채우는 제약을 제안한다.
- `settlement_adjustments`: `id` PK, `settlement_line_id` FK, `from_amount_manwon`, `to_amount_manwon`, `reason`, `source_version_id` FK nullable, `approved_by_person_id` FK nullable, `created_at`.

**관계·인덱스**

- `settlement_periods 1:N settlement_lines`; 각 line은 계산에 사용한 `event_version_id`를 반드시 가진다.
- `settlement_lines(settlement_period_id, person_id)`, `settlement_lines(event_version_id)`, `settlement_lines(comparison_status)`.
- 마감 후 이벤트 버전이 바뀌면 기존 line을 덮어쓰지 않고 새 계산 후보를 만들며 `post_close_change` 플래그 또는 adjustment로 표시한다.

정산 화면의 비밀번호 인증·접근 기록은 인증 구현 카드에서 다룬다. 지급·송금·회계 API나 자동 지급 상태는 이 설계에 포함하지 않는다. 부가세 반올림, 원천/계산서 판정의 정확한 enum, 마감 후 재계산 UX는 미결이다.

### 4.8 에이전트 처리 로그

**후보 엔터티**

- `agent_runs`: `id` PK, `agent_name`, `trigger_type`, `calendar_event_id` FK nullable, `event_version_id` FK nullable, `status`, `started_at`, `finished_at` nullable, `input_summary` JSON nullable, `output_summary` JSON nullable, `error_code` nullable, `error_message` nullable, `correlation_id` nullable, `created_at`.
  - `agent_name` 후보: `orchestrator`, `collector_parser`, `review_supplement`, `change_notification`, `equipment_vehicle`, `director_assignment`, `settlement`, `input_assistant`.
- `agent_run_steps`: `id` PK, `agent_run_id` FK, `step_name`, `status`, `started_at`, `finished_at` nullable, `detail` JSON nullable, `created_at`.

로그에는 API 키, OAuth 토큰, 비밀번호, 원문 음성 파일 등 비밀값을 저장하지 않는다. 상세 원문은 관련 원문/버전 테이블의 FK로 참조하고 로그에는 요약만 둔다.

**인덱스**

- `agent_runs(correlation_id)`, `agent_runs(calendar_event_id, created_at)`, `agent_runs(agent_name, status)`, `agent_run_steps(agent_run_id, started_at)`.

## 5. 전체 관계와 앱 전용 상태 분리

```text
calendar_sources 1──N calendar_events 1──N event_versions 1──N event_parses
                                      ├──N supplement_requests 1──N notification_deliveries
                                      ├──N settlement_lines N──1 settlement_periods
                                      └──N agent_runs 1──N agent_run_steps

people 1──N person_aliases
people 1──N director_rates
people 1──N settlement_lines (nullable)
equipment_items 1──N equipment_aliases
equipment_vendors 1──N settlement_lines (nullable)
```

- **원문 영역:** `calendar_sources`, `calendar_sync_states`, `calendar_events`의 Google 응답 값.
- **파생·불변 이력 영역:** `event_parses`, `event_versions`, `event_change_links`.
- **마스터 영역:** `people`, `person_aliases`, `director_rates`, `equipment_items`, `equipment_aliases`, `equipment_vendors`, `vehicles`.
- **앱 전용 상태 영역:** `supplement_requests`, `notification_deliveries`, `settlement_periods`, `settlement_lines`, `settlement_adjustments`, `agent_runs`, `agent_run_steps`.

앱 전용 상태를 원문 행의 `status` 컬럼에 섞지 않는 것이 핵심이다. 화면 배지(초안/보완 요청/확정/정산 완료)는 여러 앱 상태와 현재 버전에서 계산하는 projection으로 제안하며, 캘린더 원문을 변경하지 않는다.

## 6. SQLAlchemy 매핑 방향

- `DeclarativeBase` 하위 모델을 영역별 모듈로 나누고, 관계는 `Mapped[...]`와 `mapped_column(...)`으로 선언한다.
- 공통 `TimestampMixin`과 UUID 생성 함수를 두되, 이 문서 단계에서는 코드 파일을 만들지 않는다.
- 세션은 FastAPI 의존성으로 주입하고, SQLite URL과 PostgreSQL URL을 환경 설정으로 교체한다.
- JSON 컬럼은 SQLAlchemy `JSON` 타입을 사용하며, SQLite JSON 함수에 의존하는 조회는 피한다. 자주 필터링하는 `category`, `status`, `version_number`, `period_month`는 일반 컬럼으로 둔다.
- 외래키는 `ondelete`를 명시하고, 이력 보존이 필요한 관계에는 cascade delete를 사용하지 않는다.
- `UniqueConstraint`, `Index`, `CheckConstraint` 후보를 모델의 `__table_args__`에 선언한다. 다만 실제 선언과 migration은 사용자 승인 후 별도 카드에서 한다.
- enum은 문자열 저장을 제안한다. `Enum` DB 타입을 사용할지 여부는 PostgreSQL 전환 및 운영 마이그레이션 전략 확정 후 결정한다.
- 트랜잭션 경계 후보: (1) 동기화 원문 upsert + 버전 기록, (2) 승인된 정정의 write-back 결과 + 새 버전 기록, (3) 정산 마감 + 사용 버전 snapshot. 외부 API 성공과 DB commit의 재시도/보상 처리는 구현 카드에서 별도로 설계한다.

## 7. 보류·미결 결정

> 2026-12-05 승인: 아래 10개는 SPEC 11-2장(1 문자열 UUID, 2 `event_version_id`만, 3 단일 timestamp, 4 책임자→작성자→관리자, 5 `YYYY-MM`·세금 미계산, 6 기간 겹침 오류, 7 장비·차량 보류, 8 DB CHECK, 9 90일·이메일 마스킹, 10 문자열+CHECK)대로 확정됐다.

다음은 명세에 없는 값을 확정하지 않고 migration 전에 결정할 항목이다.

1. 내부 PK를 문자열 UUID로 할지 PostgreSQL UUID로 할지.
2. 이벤트 parse와 version의 대표 관계를 `event_parses.event_version_id`로만 둘지, version에 대표 parse FK를 둘지.
3. 이벤트 날짜 저장을 `raw_start/raw_end`의 단일 timestamp로 할지 날짜별 세그먼트 테이블로 확장할지.
4. 보완 요청 수신자 우선순위: creator 이메일만 사용할지, 단계 책임자 → creator → 관리자 순으로 할지([SPEC 13장](SPEC.md)).
5. `period_month`의 타입과 정산 월 시간대, 부가세 반올림 규칙.
6. 감독 단가표의 유형별 단가와 기간 중복 정책.
7. 장비·차량 수요, 대여, 충돌을 위한 별도 앱 상태 테이블의 범위.
8. 정산 line에서 개인·업체 상호배타 FK를 DB CHECK로 강제할지 서비스 검증으로 둘지.
9. 로그 보존 기간, `input_summary`/`output_summary`의 개인정보 마스킹 정책.
10. SQLAlchemy enum을 DB enum으로 생성할지 문자열 제약으로 둘지.

## 8. 구현하지 않는 것과 승인 후 순서

이 카드에서는 다음을 만들지 않는다.

- `CREATE TABLE`/DDL, Alembic 또는 기타 migration 파일
- SQLAlchemy 모델·세션 코드의 실제 구현
- DB 파일·데이터 변경
- API, 파서, 정산 계산, 외부 캘린더·메일 호출
- fixture와 원문 스냅샷 변경

사용자 승인 후 권장 순서는 **모델·제약 구현 → migration 생성 → fixture 연결 → 영역별 테스트 → `make check`**이다. 승인 전에는 이 문서를 기준으로 설계를 수정할 수 있으나 migration 카드는 만들지 않는다.
