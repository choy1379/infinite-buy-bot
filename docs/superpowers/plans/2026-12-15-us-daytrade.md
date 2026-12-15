# 미장 단타 봇 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** TECL 봇 옆에서 따로 도는 `python -m laoer daytrade` 프로세스를 만든다. day-trader-skill 규칙으로 미국 주식을 단타하고, 토스로 자동 주문하며, Claude API 로 진입 판단·복기·주간 자기조정을 한다.

**Architecture:** 스킬 스크립트는 `vendor/` 에 원본 그대로 두고 서브프로세스로 부른 뒤 JSON 출력을 읽는다. `laoer/daytrade/` 패키지가 일정·장부·주문/감시·AI·자기조정을 맡고, `DayTrader.tick()` 루프가 이것들을 엮는다. TECL `Bot` 과는 상태 파일·프로세스·주문 ID 접두사(`dt-`)로 완전히 분리한다.

**Tech Stack:** Python 3.11+ 표준 라이브러리, 단타 AI 모듈만 `anthropic` SDK (선택 의존성), 테스트는 `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-15-us-daytrade-design.md`

## Global Constraints

- TECL 봇 코드(`laoer/bot.py`, `laoer/strategy.py`, `laoer/state.py`)의 동작은 바꾸지 않는다. 읽기 전용 참조만.
- `anthropic` 은 `laoer/daytrade/ai.py` 안에서만, 함수 안에서 import. 없으면 AI 를 끈 채로 동작.
- 모델 `claude-opus-5-5`, `thinking={"type": "adaptive"}`, `output_config={"effort": "medium"}`, 서버측 fallback `betas=["server-side-fallback-2026-07-01"]` + `fallbacks="default"`.
- 위험 한도 기본값: `max_loss_per_trade=50`, `max_daily_loss=150`, `max_trades_per_day=3`, `max_order_usd=4000`, `max_position_pct=75`, `cash_buffer_pct=10`. 자기조정 대상이 아님.
- 전략 기본값: `stop="or-mid"`, `target="2R"`, `min_volume_x=0`. 자기조정 메뉴: stop ∈ {or-mid, or-low, atr:1}, target ∈ {1.5R, 2R, 2.5R, 3R}, min_volume_x ∈ {0, 1.5, 2}.
- `budget_usd=4440`, `stop_equity_pct=80`, `pause_days=5`, 재개 후 1회 손실 한도 절반.
- 시각(ET): 스캔 09:50~, 진입 마감 15:30, 청산 15:55. 조기 폐장일은 진입 마감 = 폐장 −30분, 청산 = 폐장 −5분.
- 진입: 돌파 봉 종가 +0.2% 지정가(DAY), 2분 미체결 시 취소. 손절 감시는 5초 간격, 60초 가격 못 받으면 경고.
- 단타 주문 `clientOrderId` 는 `dt-` 로 시작하고 36자 이하, `[A-Za-z0-9_-]` 만.
- 기본값 `enabled=false`, `dry_run=true`. 알림 제목 머리말은 `[단타]`.
- 테스트 실행: `py -3 -m unittest discover -s tests -v` (전체), 개별은 `py -3 -m unittest tests.test_dt_xxx -v`.
- 작업은 별도 worktree 에서 한다 (이 폴더는 실서버 봇이 돌고 있는 checkout). 커밋 전에 git 사용자 정보가 설정돼 있어야 한다 (현재 미설정 → 사용자에게 확인).

## Review Focus

1. **장중에 PC 가 재부팅·절전 후 돌아옴** → 포지션을 이어서 감시하고, 청산 시각이 지났으면 즉시 매도한다 (Task 9 `test_restart_after_flat_time_sells`).
2. **야후가 429·빈 데이터를 줌** → 새 진입만 멈추고, 토스 가격으로 하는 손절 감시는 계속한다 (Task 9 `test_yahoo_down_keeps_stop_watch`).
3. **진입이 일부만 체결된 채 2분이 지남** → 체결분만 들고 목표·손절을 그 수량으로 건다 (Task 6 `test_partial_fill_keeps_filled_qty`).
4. **토스가 그 종목 주문을 거절함** (토스 미지원 종목 등) → 그 후보를 건너뛰고 다음 후보로 간다 (Task 9 `test_rejected_symbol_tries_next`).
5. **서머타임 전환 주간·조기 폐장일** → 스캔·진입 마감·청산 시각이 그날 장에 맞는다 (Task 5 `test_early_close_window`, `test_dst_window`).

---

### Task 1: 토스 주문 유형 확인 + 클라이언트 보강

**Files:**
- Modify: `laoer/toss.py`
- Modify: `docs/superpowers/specs/2026-12-15-us-daytrade-design.md` (확인 결과 한 줄)
- Test: `tests/test_toss.py`

**Interfaces:**
- Produces: `TossClient.place_order(..., order_type: str = "LIMIT")` 는 그대로. 확인 결과에 따라 상수 `MARKET_SELL_SUPPORTED: bool`, `STOP_ORDER_SUPPORTED: bool` 을 `laoer/toss.py` 에 둔다.

- [ ] **Step 1:** 토스 개발자센터 문서(https://developers.tossinvest.com)에서 미국 주식 주문의 `orderType`·`timeInForce` 허용값을 확인한다. 실제 주문은 내지 않는다. 결과(시장가 가능 여부, 스톱 가능 여부)를 spec 의 "제약" 항목에 한 줄로 적는다.
- [ ] **Step 2:** `tests/test_toss.py` 에 `test_place_order_market_body` 를 추가한다. 시장가가 가능하면 `order_type="MARKET"` 일 때 body 에 `price` 가 없는지 확인하고, 불가능하면 이 테스트 대신 상수가 `False` 인지 확인한다.
- [ ] **Step 3:** `place_order` 를 확인 결과에 맞게 고친다. 시장가면 `price` 를 생략한다. 상수 두 개를 추가한다.
- [ ] **Step 4:** `py -3 -m unittest tests.test_toss -v` → PASS
- [ ] **Step 5:** 커밋 `토스 주문 유형 확인 결과 반영 (단타 즉시 매도용)`

### Task 2: 스킬 vendor + 어댑터

**Files:**
- Create: `vendor/day-trader-skill/` (trader-scanner, trader-news, trader-entry, trader-exit, trader-timemachine, trader-budget, trader-risk, LICENSE, tests 의 오프라인 fixture, `VERSION` = 커밋 해시)
- Create: `laoer/daytrade/__init__.py`, `laoer/daytrade/skill.py`
- Test: `tests/test_dt_skill.py`

**Interfaces:**
- Produces (`laoer/daytrade/skill.py`):
  - `@dataclass(frozen=True) class Hit: symbol: str; bar_end: datetime; close: Decimal; range_high: Decimal; range_low: Decimal`
  - `@dataclass(frozen=True) class ExitPlan: symbol: str; entry: Decimal; stop: Decimal; target: Decimal; risk_per_share: Decimal`
  - `class Skill(workdir: Path, python: str = sys.executable, runner=subprocess.run)`
    - `refresh_universe() -> None`
    - `daily_watchlist() -> list[str]`
    - `orb_hits(symbols: list[str]) -> list[Hit]` (스킬 출력 순서 유지)
    - `exit_plan(hit: Hit, stop: str, target: str, min_volume_x: float) -> ExitPlan | None` (스킬이 거부하면 None)
    - `timemachine(plan: ExitPlan) -> str` (판정 문자열)
    - `size(plan: ExitPlan, cash: Decimal, limits: Limits) -> int`
    - `risk_check(plan: ExitPlan, qty: int, limits: Limits) -> tuple[bool, list[str]]`
    - `news(symbol: str) -> str` (SEC 부분은 꺼서 호출)
    - `replay_rule(params: dict, symbols: list[str], days: int = 60) -> tuple[float, int]` — timemachine 의 과거 세션 재현으로 (평균 R, 표본 수). Task 8 의 `replay` 로 쓴다
    - `write_state(entries_today: list[dict], positions: list[dict], cash: Decimal, prices: dict[str, Decimal]) -> None` — `workdir/trader/state/broker.json`, `portfolio.json`, `prices.json` 를 스킬 형식으로 쓴다
  - `@dataclass(frozen=True) class Limits` — Global Constraints 의 위험 한도 6개 필드

- [ ] **Step 1:** 원본 저장소를 받아 위 폴더를 수정 없이 복사하고 `VERSION` 에 해시를 적는다. 스킬 자체 테스트를 돌려 통과하는지 확인한다: `py -3 -m unittest discover -s vendor/day-trader-skill/tests -v`
- [ ] **Step 2:** 각 스크립트의 CLI 인자와 출력 JSON 경로·형식을 읽어 `skill.py` 상단 주석에 표로 적는다. `check.py` 가 읽는 state 파일 형식도 적는다.
- [ ] **Step 3:** 실패하는 테스트를 쓴다. 가짜 `runner` 가 스킬의 실제 출력 형식 JSON 을 workdir 에 써 주는 방식이다.
  - `test_orb_hits_parses_in_skill_order` — 2건 출력이면 `[Hit(AAA…), Hit(BBB…)]` 순서
  - `test_exit_plan_rejected_returns_none`
  - `test_risk_check_block_reasons`
  - `test_write_state_roundtrip_read_by_check` — vendor 의 실제 `check.py` 를 불러 오늘 3건이 기록돼 있으면 BLOCK (trades/day) 인지 확인
  - `test_offline_fixture_orb` — vendor 의 TSLA 오프라인 fixture 로 실제 스크립트를 돌려 Hit 1건 이상
- [ ] **Step 4:** `skill.py` 를 구현한다. 서브프로세스를 `cwd=workdir` 로 돌리고, 0이 아닌 종료 코드면 `SkillError(stderr)` 를 낸다.
- [ ] **Step 5:** `py -3 -m unittest tests.test_dt_skill -v` → PASS
- [ ] **Step 6:** 커밋 `day-trader-skill vendor + 서브프로세스 어댑터`

### Task 3: 설정 `[daytrade]`, `[daytrade.ai]`

**Files:**
- Modify: `laoer/config.py`, `config.example.toml`
- Test: `tests/test_dt_config.py`

**Interfaces:**
- Produces: `@dataclass class DaytradeConfig` (spec 의 `[daytrade]` 키 전부 + `entry_slip_pct=0.2`, `entry_timeout_sec=120`, `watch_sec=5`), `@dataclass class AIConfig: enabled: bool; model: str; api_key: str` (`api_key` 비면 환경변수 `ANTHROPIC_API_KEY`, 그것도 없으면 빈 문자열 → SDK 기본 자격증명 사용), `Config.daytrade: DaytradeConfig | None = None` (섹션 없으면 None), `DaytradeConfig.limits() -> Limits`

- [ ] **Step 1:** 테스트를 쓴다: `test_no_section_is_none`, `test_defaults_match_spec` (위 기본값 전부 assert), `test_bad_stop_value_rejected` (메뉴 밖 stop → `ConfigError`), `test_example_toml_parses` (`config.example.toml` 을 읽어 `enabled is False and dry_run is True`)
- [ ] **Step 2:** 실행 → FAIL
- [ ] **Step 3:** `load_config` 에 파싱을 추가한다. `config.example.toml` 에 spec 의 블록을 주석과 함께 추가한다.
- [ ] **Step 4:** 실행 → PASS. 기존 `tests.test_bot` 도 PASS
- [ ] **Step 5:** 커밋

### Task 4: 장부 · 현금 · 자동 정지/재개

**Files:**
- Create: `laoer/daytrade/ledger.py`
- Test: `tests/test_dt_ledger.py`

**Interfaces:**
- Produces:
  - `class Ledger(path: Path, budget: Decimal, paper: bool)` — `state/daytrade.json` 의 `live` 또는 `paper` 키. 필드 `realized`, `trades: list[dict]`, `mode: "active"|"paused"|"half"`, `paused_until: str|None`, `params: dict` (현재 stop/target/min_volume_x), `params_prev: dict|None`
  - `equity() -> Decimal` = budget + realized
  - `record_exit(trade: dict, pnl: Decimal) -> list[str]` — 상태 변화 알림 문구를 돌려준다
  - `on_new_session(date: str, trading_days_since: Callable[[str], int]) -> list[str]` — paused → half 전환
  - `loss_limit(base: Decimal) -> Decimal` — half 면 base/2
  - `can_enter() -> bool`
  - `def available_cash(equity, buying_power, tecl_budget_left, tecl_open_buy_amount, paper: bool) -> Decimal` (모듈 함수)

- [ ] **Step 1:** 테스트를 쓴다.
  - `test_equity_budget_plus_realized` — 4440 + (−12.5) = 4427.5
  - `test_drop_below_80pct_pauses` — 실현 −889 → mode paused, 알림 1줄
  - `test_resume_after_5_trading_days_half` — 5 거래일 뒤 `on_new_session` → mode half, `loss_limit(50)==25`
  - `test_recover_to_active` — half 에서 equity ≥ 3552 → active
  - `test_cash_subtracts_tecl_reserve_minus_open_orders` — `available_cash(4440, 6000, 2060, 2060, False) == 4440`, `available_cash(4440, 3000, 2060, 0, False) == 940`, 음수 → 0
  - `test_paper_cash_is_equity` — paper 면 buying_power 0 이어도 equity
  - `test_paper_and_live_separate`
- [ ] **Step 2:** 실행 → FAIL
- [ ] **Step 3:** 구현한다. 저장은 `State.save` 와 같은 tmp + `os.replace` 방식.
- [ ] **Step 4:** 실행 → PASS
- [ ] **Step 5:** 커밋

### Task 5: 장 일정 창

**Files:**
- Create: `laoer/daytrade/schedule.py`
- Test: `tests/test_dt_schedule.py`

**Interfaces:**
- Consumes: `laoer.bot.Session`, `laoer.bot.parse_sessions`
- Produces: `@dataclass(frozen=True) class Window: date: str; open: datetime; close: datetime; scan_start: datetime; entry_end: datetime; flat_by: datetime`, `def window(s: Session) -> Window`, `def next_bar_close(now: datetime, w: Window) -> datetime` (09:30 ET 기준 5분 격자의 다음 봉 종료 + 5초)

- [ ] **Step 1:** 테스트를 쓴다: `test_regular_window` (09:50 / 15:30 / 15:55 ET), `test_early_close_window` (13:00 폐장 → entry_end 12:30, flat_by 12:55), `test_dst_window` (11월 서머타임 해제 주의 KST 환산), `test_next_bar_close_grid`
- [ ] **Step 2:** 실행 → FAIL
- [ ] **Step 3:** 구현한다. 정규 폐장 여부는 `close - open == 6h30m` 로 판단하고, ET 변환은 `zoneinfo("America/New_York")`. (Windows 는 `tzdata` 가 없을 수 있으므로, 없으면 장 시작 시각 오프셋으로 계산.)
- [ ] **Step 4:** 실행 → PASS
- [ ] **Step 5:** 커밋

### Task 6: 주문·감시 (실거래 / 모의 공통 인터페이스)

**Files:**
- Create: `laoer/daytrade/broker.py`
- Test: `tests/test_dt_broker.py`

**Interfaces:**
- Consumes: `TossClient` (`place_order`, `get_order`, `cancel_order`, `price`, `orderbook`), Task 1 상수
- Produces:
  - `@dataclass class Position: symbol: str; qty: int; entry: Decimal; stop: Decimal; target: Decimal; target_order_id: str|None; opened: str; entry_order_id: str|None`
  - `class DtBroker(toss, clock, sleep)` / `class PaperBroker(toss, clock, sleep)` 둘 다:
    - `enter(symbol: str, qty: int, limit: Decimal, timeout_sec: int, date: str, n: int) -> Position | None` — 미체결 취소, 일부 체결이면 체결분
    - `arm_target(pos: Position) -> Position`
    - `check(pos: Position, flat_by: datetime) -> tuple[str, Decimal] | None` — `("stop"|"target"|"flat", 체결가)` 이면 청산 완료
    - `flatten(pos: Position, reason: str) -> Decimal` — 목표 주문 취소 후 즉시 매도, 체결가 반환
  - `def client_id(date: str, symbol: str, n: int, leg: str) -> str` → 예 `dt-20261215-NVDA-1-buy`

- [ ] **Step 1:** 가짜 토스(`tests/test_bot.py` 의 `FakeBroker` 스타일, 새 파일 안에 작성)로 테스트를 쓴다.
  - `test_entry_timeout_cancels` — 2분 미체결 → cancel 호출, None
  - `test_partial_fill_keeps_filled_qty` — 10주 중 4주 체결 → Position.qty == 4, 목표 주문 4주
  - `test_stop_hit_cancels_target_then_sells`
  - `test_target_fill_detected`
  - `test_flat_by_sells`
  - `test_client_id_format` — 접두사 `dt-`, 36자 이하, 허용 문자만
  - `test_paper_never_calls_place_order`
  - `test_price_gap_60s_warns` — 가격 조회 실패가 60초 이어지면 `check` 가 경고 플래그를 세운다 (`broker.stale: bool`)
- [ ] **Step 2:** 실행 → FAIL
- [ ] **Step 3:** 구현한다. 즉시 매도는 시장가가 되면 시장가, 아니면 `orderbook` 최우선 매수호가 −0.5% 지정가 DAY 로 내고 10초 안에 안 채워지면 한 번 더 낮춰 다시 낸다.
- [ ] **Step 4:** 실행 → PASS
- [ ] **Step 5:** 커밋

### Task 7: AI 판단 · 복기 · 제안

**Files:**
- Create: `laoer/daytrade/ai.py`
- Test: `tests/test_dt_ai.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Decision: go: bool; reason: str`
  - `@dataclass(frozen=True) class Change: key: str; value: str; reason: str`
  - `class AI(cfg: AIConfig, client=None)` — `client` 가 None 이면 `anthropic.Anthropic(api_key=cfg.api_key or None)` 를 늦게 만든다. import 가 실패하면 `available == False`
    - `decide(ctx: dict, timeout: float = 60) -> Decision` — 실패·타임아웃·refusal·파싱 오류면 `Decision(False, "AI 응답 없음: …")`
    - `review(day: dict) -> str` — 실패 시 빈 문자열
    - `propose(week: dict) -> list[Change]` — 실패 시 []
    - `cost_usd_today -> Decimal` — `usage` 로 누적
- 응답 형식: `output_config.format` JSON 스키마 (`decide`: `{decision: "go"|"skip", reason: string}`, `propose`: `{changes: [{key, value, reason}]}`). 시스템 프롬프트는 AI 가 허락/거절만 할 수 있고 가격·수량·종목은 정할 수 없다고 명시한다.

- [ ] **Step 1:** 가짜 client(`messages.create` 를 흉내내는 객체)로 테스트를 쓴다: `test_decide_go`, `test_decide_timeout_skips`, `test_decide_refusal_skips` (`stop_reason="refusal"`), `test_decide_bad_json_skips`, `test_missing_sdk_unavailable` (`anthropic` import 를 막아 `available is False`), `test_request_uses_spec_model_and_fallbacks` (전달된 kwargs 에 `model="claude-opus-5-5"`, `thinking={"type":"adaptive"}`, `fallbacks="default"`)
- [ ] **Step 2:** 실행 → FAIL
- [ ] **Step 3:** 구현한다. SDK 호출 방식은 claude-api 스킬의 `python/claude-api/README.md` 를 보고 정한다 (structured outputs, refusal fallback 부분).
- [ ] **Step 4:** 실행 → PASS
- [ ] **Step 5:** 커밋

### Task 8: 주간 자기조정

**Files:**
- Create: `laoer/daytrade/tuning.py`
- Test: `tests/test_dt_tuning.py`

**Interfaces:**
- Consumes: `Change` (Task 7), `Ledger.params` / `params_prev` (Task 4), `Skill.timemachine` 재현 (Task 2)
- Produces:
  - `MENU: dict[str, tuple[str, ...]]` = Global Constraints 의 메뉴
  - `def valid(change: Change) -> bool` — 키가 메뉴에 없거나(위험 한도 키 포함) 값이 메뉴 밖이면 False
  - `def evaluate(current: dict, candidate: dict, replay: Callable[[dict], tuple[float, int]]) -> tuple[bool, str]` — `replay(params) -> (기대값 R, 표본 수)`. 표본 < 30 이면 미적용, 기대값이 현재보다 0.02R 이상 나을 때만 적용
  - `def apply_week(ledger, ai, replay, week: dict) -> list[str]` — 알림 문구
  - `def revert(ledger) -> str`

- [ ] **Step 1:** 테스트를 쓴다: `test_rejects_risk_limit_change` (`Change("max_loss_per_trade","100",…)` → False), `test_rejects_off_menu_value` (`target="5R"`), `test_small_sample_not_applied`, `test_better_replay_applied_and_prev_saved`, `test_revert_restores_prev`
- [ ] **Step 2:** 실행 → FAIL
- [ ] **Step 3:** 구현한다
- [ ] **Step 4:** 실행 → PASS
- [ ] **Step 5:** 커밋

### Task 9: 엔진 (`DayTrader.tick`) + 알림 문구 + 재시작 정리

**Files:**
- Create: `laoer/daytrade/engine.py`, `laoer/daytrade/messages.py`
- Test: `tests/test_dt_engine.py`

**Interfaces:**
- Consumes: Task 2~8 전부, `Notifier`, `Message`, TECL 상태 파일 읽기(`State(cfg.run.state_dir / "state.json")` 의 `cycle` 과 `toss.holding(cfg.symbol)`, `toss.open_orders(cfg.symbol)` 중 BUY 금액 합)
- Produces: `class DayTrader(cfg, toss, notifier, skill, ai, ledger, broker, clock, sleep)` — `tick() -> float` (다음에 깨어날 때까지의 초), `run_forever()`, `reconcile()`; `messages.py` 의 `entry_msg`, `skip_msg`, `exit_msg`, `day_msg`, `week_msg`, `state_msg` (spec 예시 문구 형식, 제목 `[단타] …`)

tick 순서: 열린 포지션이 있으면 `broker.check` (5초 대기 반환) → 진입 가능 시각이고 봉이 닫혔으면 스캔 → 후보 처리 (exit→timemachine→size→risk→AI→enter→arm_target) → 장 마감 뒤 하루 결과·복기(하루 1번, 복기는 `state/daytrade/journal/YYYY-MM-DD.md` 에도 저장, 알림에 그날 AI 비용 표시) → 토요일 KST 주간 조정(주 1번). 차단 목록 = `cfg.symbol` + 토스 보유 중 단타 포지션이 아닌 종목. 후보는 `hit.bar_end` 가 방금 닫힌 봉과 같은 것만.

- [ ] **Step 1:** 가짜 skill/ai/broker/toss 와 고정 시계로 테스트를 쓴다.
  - `test_full_day_one_trade_target` — 진입 → 목표 → 하루 결과 알림, 장부 +
  - `test_stale_hit_ignored` — 30분 전 돌파 Hit 은 후보가 아님
  - `test_blocked_symbols` — TECL, 사용자가 직접 든 종목이 Hit 이어도 진입 안 함
  - `test_ai_skip_tries_next_candidate`
  - `test_risk_block_tries_next_candidate`
  - `test_rejected_symbol_tries_next` — `enter` 가 TossError → 다음 후보
  - `test_no_entry_after_entry_end`
  - `test_three_trades_then_stops` — 4번째 Hit 은 risk BLOCK (vendor check.py 결과 흉내)
  - `test_yahoo_down_keeps_stop_watch` — `orb_hits` 가 `SkillError` 를 내도 열린 포지션의 `check` 는 계속 불린다
  - `test_restart_mid_session_resumes_watch` / `test_restart_after_flat_time_sells` / `test_restart_mismatch_only_warns`
  - `test_paused_no_entries_but_review_runs`
  - `test_tecl_skip_if_open_orders_unaffected` — 단타 미체결이 있어도 `Bot` 의 `open_orders("TECL")` 결과는 비어 있음 (가짜 토스가 symbol 로 거름)
  - `test_ai_unavailable_runs_rules_only` — 시작 알림에 "AI 꺼짐" 표시
- [ ] **Step 2:** 실행 → FAIL
- [ ] **Step 3:** 구현한다. 오류 알림은 `Bot._notify_error` 처럼 같은 오류는 1시간에 한 번. `keep_awake(True)` 는 포지션을 들고 있는 동안 유지한다.
- [ ] **Step 4:** 실행 → PASS
- [ ] **Step 5:** 커밋

### Task 10: CLI · 실행 스크립트 · 문서

**Files:**
- Modify: `laoer/__main__.py`, `start.cmd`, `stop.cmd`, `README.md`
- Test: `tests/test_cli_help.py`

**Interfaces:**
- Produces: `python -m laoer daytrade [--status] [--revert] [--once]` — 인자가 없으면 상시 실행. 로그는 `state/daytrade.log` 이고 pid 는 `state/daytrade.pid` 에 쓴다.

- [ ] **Step 1:** `test_cli_help.py` 에 `self.assertIn("daytrade", CMDS)` 를 추가한다 → FAIL
- [ ] **Step 2:** 서브커맨드를 추가한다. 도움말에 단독 `%` 를 쓰지 않는다(`%%`). `start.cmd` 는 `[daytrade] enabled = true` 일 때만 두 번째 프로세스를 띄우고 pid 를 따로 저장한다. `stop.cmd` 는 두 pid 를 모두 끈다.
- [ ] **Step 3:** README 에 "미장 단타 (선택)" 절을 추가한다. 켜는 법, `pip install anthropic`, `ant auth login` 또는 `ANTHROPIC_API_KEY`, 모의→실거래 전환, 알림 예시, 위험 고지를 적는다.
- [ ] **Step 4:** 전체 테스트 `py -3 -m unittest discover -s tests -v` → PASS. `cmd /c check.cmd` 출력이 정상이다 (TECL 봇 영향 없음).
- [ ] **Step 5:** 커밋

### Task 11: 모의 실행 리허설

- [ ] **Step 1:** worktree 에서 `py -3 -m laoer daytrade --once` 를 장외 시각에 실행한다. 시작 알림, 스케줄 계산, 감시 목록 생성(야후 호출)이 오류 없이 되는지 로그로 확인한다.
- [ ] **Step 2:** 결과를 사용자에게 보고한다. 머지·서버 배포·`enabled = true` 는 사용자 확인 후에 한다 (배포 순서는 메모리의 server-deploy 절차를 따른다).
