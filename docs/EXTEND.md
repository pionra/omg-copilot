# 운영 확장 가이드

## 두 번째 캘린더를 로컬에서 확인하기

외부 쓰기 없이 fixture 또는 읽기 전용 동기화만 사용합니다. 환경 파일에서 대상과 기간만 바꿉니다.

```dotenv
OMG_CALENDAR_ID=second-calendar-id
OMG_EVENT_RANGE_START=2026-10-01
OMG_EVENT_RANGE_END=2026-12-31
MAIL_ADAPTER=fake
```

현재 앱의 호환 변수명은 `GOOGLE_CALENDAR_ID`이며, 배포 환경에서는 이 이름을 사용합니다. `OMG_CALENDAR_ID`를 사용하는 실행 래퍼는 시작 전에 `GOOGLE_CALENDAR_ID`로 매핑하고, 두 변수 모두 비밀값이 아닌 캘린더 식별자만 담습니다. `SYNC_POLL_MODE=fixture`는 캘린더 API 호출 없이 합성 snapshot을 읽습니다.

## 요약과 처리량

`GET /ops/summary`는 대상 기간의 동기화 snapshot을 파서로 다시 투영해 누락 일정 수와 7일 내 누락을 계산하고, SQLite의 미응답 보완 요청·확인 필요 큐·최근 24시간 오류를 합칩니다. 기본 브리핑 우선순위는 임박 공연 누락 → 미응답 보완 → 확인 필요 → 에이전트 오류입니다.

처리량은 로컬 1 프로세스 기준 2,000건 snapshot 전체 파싱을 품질 게이트로 사용합니다. 실제 처리 시간은 하드웨어·DB·LLM 응답에 따라 달라지므로 운영 기록의 `duration_ms`를 측정값으로 사용하며, 임의의 SLA를 보장하지 않습니다. Gemini 호출은 규칙 파서 fallback을 두고 실패율을 기록합니다.

## 비용 가정(월)

- Gemini: 수업 시연은 무료 AI Studio 키의 쿼터 내에서 실행합니다. 운영 유료 비용은 모델·입력 토큰·호출 수에 따라 달라지므로 Gemini 가격표의 현재 단가를 곱해 산정합니다. 이 저장소에는 키나 확정 청구액을 기록하지 않습니다.
- Oracle Cloud: Always Free E2.1.Micro를 사용할 수 있는 리전·쿼터라는 가정입니다. 유료 리소스를 만들면 Oracle 가격표로 별도 확인합니다.
- Cloudflare Tunnel/Access: 사용 플랜과 도메인 등록기관 정책에 따라 달라지며, 무료 범위 사용을 기본 가정으로 합니다.
- 도메인: 등록기관의 연간 등록비를 월할 계산합니다. 자동 결제·지급은 앱에서 수행하지 않습니다.

비용은 공급자 가격표와 실제 사용량을 검수 시 대조해야 하며, 이 문서의 무료/월할 표현은 예산 확정값이 아닙니다.
