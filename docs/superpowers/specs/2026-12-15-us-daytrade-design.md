# 미장 단타 봇 설계 (day-trader-skill 기반, 토스 자동주문, AI 판단·자기조정)

날짜: 2026-12-15 · 상태: 사용자 "3번으로, 문제없으면 그대로" (2026-12-15)

## 의도와 이유

TECL 무한매수 봇은 그대로 두고, **TECL 배당금(예상 $4,440, 2026-12-17 입금 예정)만으로** 미국 주식 단타를 자동으로 돌린다.
사람이 다시 켜거나 승인하지 않아도 **스스로 판단하고, 결과를 돌아보고, 조정하는** 매매 프로그램이 목표.

- 매매 규칙의 바탕은 사용자가 고른 [jakeschincariol/day-trader-skill](https://github.com/jakeschincariol/day-trader-skill) (MIT) 을 **그대로** 쓴다.
- 원래 스킬에서 대화 중 Claude 가 하던 "생각하는" 부분(진입 전 판단, 결과 복기)은 봇이 Claude API 를 불러서 한다.
- 주문은 스킬이 전제한 Alpaca/IBKR 대신 이 봇의 토스증권 연동으로 낸다.
- 다음 프로젝트로 국장용 [sinkytiger/day-trader-skill-kr](https://github.com/sinkytiger/day-trader-skill-kr) 을 같은 틀에 붙인다 →
  토스 주문·장중 감시·장부·AI 판단·알림은 시장에 묶이지 않게 만든다.

## 목표

- 매 미국 정규장마다 스킬 규칙으로 종목을 찾고 → AI 가 진입 여부 판단 → 진입 → 손절/목표/장 마감 전 청산까지 사람 손 없이.
- 장 마감 뒤 AI 복기 알림, 주 1회 AI 가 설정 조정을 제안하고 봇이 과거 재현으로 검증해 통과한 것만 적용.
- 단타 돈은 $4,440 + 누적 단타 손익 안에서만.
- 멈춤·재개도 자동 (아래 "자동 정지와 재개").
- 기본값은 모의 실행(dry_run). 12/17 배당 입금 전까지 모의로 돌린다. 실거래 전환은 사용자가 직접 지시.
- 알림은 기존 디스코드/카톡, 제목 머리말 `[단타]`.

## 하지 않는 것 (non-goals)

- 국장 (다음 프로젝트). 공매도·옵션·신용·오버나잇 보유.
- 스킬의 pelosi / analyst / alerts 스킬 (사람용 부가 기능).
- 1차에는 대시보드 칸 없음 (알림·로그로 확인).
- 데이터 소스 변경 (토스 분봉 등). 1차는 스킬대로 야후.

## 실패로 치는 것 (anti-goals)

- TECL 봇의 동작·상태·주문에 영향 (T값, 평단, 현금, `skip_if_open_orders` 차단 포함).
- 단타가 연 적 없는 보유 종목(TECL, 사용자가 직접 산 종목)을 사고팔거나 주문을 건드리는 것.
- 장 마감 뒤까지 단타 포지션이 남는 것.
- $4,440 + 누적 손익을 넘는 돈을 쓰는 것.
- **AI 가 위험을 키우는 것**: AI 는 진입을 막거나 허락만 하고, 가격·수량·종목을 바꾸지 못하며, 위험 한도($50/$150/3회/$4,000/75%/10%)는 자기조정 대상이 아니다.

## 제약

- 토스 Open API: 현재 코드는 지정가(`LIMIT`+`DAY`)와 LOC(`LIMIT`+`CLS`)만 씀. **확인 결과(2026-12-15, openapi.tossinvest.com/openapi-docs/latest/openapi.json)**: 주문 `orderType` 은 `LIMIT`/`MARKET` 뿐, `timeInForce` 는 `DAY`/`CLS`/`OPG`(`CLS` 는 미국 LIMIT 만, `OPG` 는 국내 전용). 미국 시장가 매도(`MARKET`+`SELL`)는 가능(price 금지) → 손절·청산은 시장가 매도. 일반 주문에 STOP 유형은 없음(서버 조건주문 API `/api/v1/conditional-orders` 는 있으나 쓰지 않고 봇이 5초 간격으로 직접 감시).
- 토스 잔고는 계좌 단위 → 단타 장부를 따로 둔다. 2026-12-15 현재 USD 매수가능 $0.00 (배당 입금 전).
- 기존 봇은 표준 라이브러리만 씀. **AI 부분만 공식 `anthropic` 파이썬 SDK 를 선택 의존성으로** 쓴다 (단타 AI 모듈 안에서만 import, TECL 봇·`setup.cmd` 기본 흐름은 그대로 설치 없이 동작). 단타를 켤 때 `pip install anthropic` 한 번.
- Claude API 인증: 이 PC 에서 `ant auth login` (권장) 또는 `ANTHROPIC_API_KEY` 환경변수 / `config.toml [daytrade.ai] api_key`.
- PC 가 장중(한국 밤~새벽) 켜져 있어야 함. 손절을 봇이 감시하므로 꺼지면 손절이 안 걸린다.
- 야후 데이터는 비공식: 늦거나 429 가능. 스킬 재시도 규칙 그대로.

## 검토한 방법 (Approaches)

- **A. 스킬 스크립트를 저장소에 그대로 가져와(vendor) 봇이 호출 — 선택.** 판단 규칙이 스킬과 똑같고, 업데이트는 파일 교체. 봇 쪽은 일정·토스 주문·감시·장부·AI·알림만 새로.
- B. 스킬 규칙을 봇 코드로 새로 옮겨 쓰기 — 규칙이 미묘하게 달라질 위험, 업데이트를 손으로 따라가야 함. 사용자가 "스킬대로"를 원해 탈락.
- (탈락) 기존 `run` 루프 안에 넣기 — `tick` 이 최대 30분씩 자고, 단타 오류가 TECL 주문을 멈출 수 있음.

"생각하면서 피드백" 방식: 1) 결과 보고 설정 자기조정, 2) 매 진입 전 AI 판단 + 하루 복기, 3) 둘 다 — **사용자 선택: 3**.

사용자 결정 요약: A, 봇 자동 주문, 토스 연동, 예산 TECL 배당 $4,440, 종목 기준은 스킬 기본(미국 보통주 universe, ETF 제외), AI 판단 + 자기조정 둘 다, 재개도 자동, 12/17 까지 모의.

## 설계

### 구성

- `vendor/day-trader-skill/` — 원본의 trader-scanner, trader-news, trader-entry, trader-exit, trader-timemachine, trader-budget, trader-risk 와 LICENSE 를 **수정 없이** 복사. 커밋 해시를 `VERSION` 에 기록.
- `laoer/daytrade/` — 새 패키지: 일정, 스킬 어댑터, 토스 주문/감시, 장부, AI(`ai.py`), 자기조정, 알림 문구.
- `python -m laoer daytrade` — **TECL 봇과 별도 프로세스**. 상태 `state/daytrade.json`, 로그 `state/daytrade.log`, pid `state/daytrade.pid`, 스킬 작업 폴더 `state/daytrade/trader/`.
- `start.cmd` / `stop.cmd` 가 두 프로세스를 같이 켜고 끈다. `[daytrade] enabled = false` 면 단타는 안 켠다.
- 공유: `TossClient`, 알림, 설정 로더, 장 운영 시간 API.

### 설정 (`[daytrade]`)

```toml
[daytrade]
enabled = false
dry_run = true
budget_usd = 4440            # TECL 배당금
# 위험 한도 — 스킬 기본값. 자기조정 대상 아님
max_loss_per_trade = 50
max_daily_loss = 150
max_trades_per_day = 3
max_order_usd = 4000
max_position_pct = 75
cash_buffer_pct = 10
# 전략 설정 — 스킬 기본값에서 출발, 주간 자기조정이 바꿀 수 있음 (허용 범위는 아래)
stop = "or-mid"
target = "2R"
min_volume_x = 0
# 자동 정지/재개
stop_equity_pct = 80         # 장부 < 예산의 80% → 정지
pause_days = 5               # 정지 후 N 거래일 쉬고 자동 재개

[daytrade.ai]
enabled = true
model = "claude-opus-5-5"
api_key = ""                 # 비우면 ant auth login / ANTHROPIC_API_KEY
```

### 하루 흐름 (미국 동부시간 ET, 정규장 날만)

1. 장 운영 시간은 토스 `/market-calendar/US` (서머타임·휴장·조기 폐장). 조기 폐장일은 진입 마감 = 폐장 30분 전, 청산 = 폐장 5분 전.
2. 장 전: universe 파일 주 1회 갱신 (`scan.py universe`, ETF 제외 → TECL 자동 제외). 이어서 스킬이 권하는 빠른 길대로 **`scan.py daily` 로 그날 감시 목록**을 만든다. 차단 목록 = `[strategy] symbol` + 단타 밖에서 들고 있는 모든 종목(토스 보유 중 단타 상태에 없는 것).
3. 09:50~15:30 ET, 5분봉이 닫힐 때마다: 진입 가능 상태(포지션 없음, 정지 아님)면 감시 목록으로 `orb --watchlist` 스캔. **돌파 봉이 방금 닫힌 봉인 종목만** 후보 (스킬: "늦은 진입은 다른 거래"). 여럿이면 스킬 순서.
4. 후보마다: 스킬 exit(현재 설정의 stop/target) → timemachine(판정 기록) → budget(수량) → risk(PASS/BLOCK). BLOCK 이나 0주면 다음 후보.
5. **AI 진입 판단** (아래). "skip" 이면 다음 후보.
6. 진입: 토스 지정가 매수(DAY), 가격 = 돌파 봉 종가 +0.2%, 2분 안에 안 채워지면 취소. 일부 체결이면 체결분만.
7. 체결 후: 목표가 지정가 매도(DAY)를 토스에 건다. 손절은 봇이 5초마다 토스 현재가 확인 → 손절가 이하면 목표 주문 취소 → 즉시 매도 (시장가 지원 시 시장가, 아니면 매수호가 아래 지정가). 토스에 스톱 주문이 있으면 그것을 쓸지 첫 단계 확인 결과로 결정.
8. 15:55 ET: 남은 포지션 즉시 매도. 15:30 ET 이후 새 진입 없음.
9. 장 마감 뒤: 하루 결과 + **AI 복기** 알림.

### 스킬 위험 점검을 스킬대로 돌리기

스킬 `check.py` 는 `trader/state/broker.json`·`portfolio.json`·`prices.json` 을 읽어 하루 거래 수·중복·계획 손실 합·현금을 본다. 봇이 토스 결과로 **이 파일들을 스킬 형식 그대로 써 준다**. 그래서 하루 손실 한도도 스킬 정의(오늘 낸 진입들의 손절 시 계획 손실 합)를 따르고, 미체결 취소된 진입을 몇 번째 거래로 세는지도 스킬 규칙을 따른다.

### AI 판단 (`laoer/daytrade/ai.py`, Claude API)

- **진입 판단** (후보마다 1회): 종목, ORB 수치, 손절·목표·수량, timemachine 판정, 최근 일봉, 스킬 trader-news 가 주는 오늘 뉴스·공시 요약을 보내고 구조화 출력 `{decision: "go"|"skip", reason}` 을 받는다. AI 는 허락/거절만. 60초 안에 답이 없거나 오류·거절(refusal)이면 **skip** (안전 쪽).
- **하루 복기** (장 마감 뒤 1회): 오늘 진입·청산, AI 가 거른 후보와 그 뒤 실제 가격 흐름, 장부 → 한국어 복기 알림, `state/daytrade/journal/` 에 저장.
- **주간 자기조정** (매주 토요일 KST): 지난 거래·복기를 보내고 허용 메뉴 안에서 설정 변경 제안을 받는다.
  - 허용 메뉴: `stop` ∈ {or-mid, or-low, atr:1}, `target` ∈ {1.5R, 2R, 2.5R, 3R}, `min_volume_x` ∈ {0, 1.5, 2}.
  - 봇이 각 제안을 스킬 timemachine 의 과거 세션 재현으로 현재 설정과 비교해 **나을 때만** 적용 (구체 기준은 빌더가 정하되 재현 표본이 적으면 적용 안 함).
  - 적용·미적용과 이유를 알림. `python -m laoer daytrade --revert` 로 직전 설정 복귀.
- 모델 `claude-opus-5-5`, adaptive thinking, effort 명시, 서버측 refusal fallback 켬. 예상 사용량은 하루 수 회 호출이라 월 몇~십여 달러 수준 (실측해서 알림에 표시).
- AI 가 꺼져 있거나 키가 없으면: 진입 판단 없이 스킬 규칙만으로 돌고, 복기·자기조정은 건너뛴다 (시작 알림에 표시).

### 장부와 현금 (`state/daytrade.json`)

- `equity = budget_usd + 누적 실현 손익(수수료 포함)`. 실현 손익은 토스 체결 조회 기준 (TECL 봇 `report` 방식).
- 진입에 쓸 현금 = min(`equity`, 토스 USD 매수가능 − TECL 예비분). TECL 예비분 = TECL 사이클 `seed − 보유×평단` (`make_plan` 의 `budget_left`) 에서 **이미 걸려 있는 TECL 매수 주문 금액은 뺀다** (토스 매수가능이 그 주문만큼 이미 줄어 있으므로 이중 차감 방지). 음수면 0.
- dry_run 장부는 실거래와 분리(`paper`). dry_run 체결은 신호 가격 진입, 감시 가격 기준 청산으로 가정. 모의 실행 중엔 토스 매수가능 대신 `equity` 를 현금으로 본다 (12/17 전 매수가능 $0 이어도 모의는 돈다).

### 자동 정지와 재개

- 하루 손실·거래 횟수 한도: 다음 정규장에 자동으로 풀림.
- `equity < budget_usd × stop_equity_pct%`: 정지 + 알림 → `pause_days` 거래일 쉼 → **자동 재개, 1회 손실 한도 절반($25)** → 장부가 정지선 위로 회복하면 원래 한도. 단계마다 알림.
- 정지 상태에서도 장 마감 복기·주간 자기조정은 계속 (쉬는 동안 바꿀 설정을 찾게).

### 주문 식별과 안전장치

- 단타 주문 `clientOrderId` 는 `dt-` 로 시작 (TECL 봇은 `lab-`). 단타는 자기 상태에 기록된 `dt-` 포지션만 팔고 취소.
- TECL 봇 `skip_if_open_orders` 는 TECL 만 보므로 단타 주문에 막히지 않는다 — 테스트로 고정.
- 재시작 시: 상태의 열린 포지션을 토스 보유·미체결과 맞춘다. 장중이면 감시 재개, 청산 시각 지났으면 즉시 매도, 불일치면 알림만 하고 손대지 않음.
- 감시 루프가 60초 넘게 가격을 못 받으면 경고 알림.
- 같은 오류 알림은 1시간에 한 번.

### 알림 문구 (예)

- `[단타] 진입 NVDA 12주 @ $131.40 · 손절 $129.90 · 목표 $134.40 (위험 $18) · AI: 거래량 동반 돌파, 악재 공시 없음`
- `[단타] AI 거름 AMD · 실적 발표 전날, 갭 위험`
- `[단타] 청산 NVDA 목표 도달 +$36.00 · 장부 $4,476.00`
- `[단타] 오늘 결과 12/15 · 2건 · +$21.50 · 장부 $4,461.50` + 복기 요약
- `[단타] 주간 조정: target 2R → 2.5R (재현 60세션 기대값 +0.08R → +0.12R)`

### 테스트

- 기존 `tests/` 방식(가짜 토스, 고정 시계): 일정(서머타임·조기 폐장), 후보 선택(방금 닫힌 봉만, 차단 목록), 스킬 상태 파일 생성, 장부·현금(TECL 예비분과 걸린 주문 차감), 진입 미체결 취소, 손절/목표/청산 시각, 재시작 정리, `dt-` 아닌 보유 안 건드림, TECL `skip_if_open_orders` 비간섭, 자동 정지/재개 단계.
- AI: 가짜 클라이언트로 go/skip/타임아웃/refusal, 자기조정이 메뉴 밖 값·위험 한도 변경을 거부, 재현이 나쁘면 적용 안 함.
- vendor 된 스킬 자체 테스트도 같이 돌림. `daytrade --help` 를 `test_cli_help.py` 에 추가.

## 빌더에게 맡기는 것

- 스킬 스크립트를 import 로 부를지 서브프로세스+JSON 으로 부를지 (원본은 수정하지 않음).
- 진입 여유폭·미체결 대기 시간·감시 주기의 정확한 기본값 (위 값은 출발점).
- 토스 주문 유형 확인 결과에 따른 즉시 매도 방식.
- AI 프롬프트 문구, 자기조정 적용 기준의 정확한 수치.
- 단타 프로세스 내부 대기/깨우기 방식.
- trader-news 가 SEC 사용자 정보(이름·이메일)를 요구하는 부분은 기본 꺼짐 (사용자가 설정하면 켬).
