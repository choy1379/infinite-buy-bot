"""config.toml 로딩. 비밀값은 환경변수로도 줄 수 있다 (파일 값이 비어 있을 때)."""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from .strategy import Params
from .toss import DEFAULT_BASE_URL


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class TossConfig:
    client_id: str
    client_secret: str = field(repr=False)
    account_seq: int | None
    base_url: str


@dataclass(frozen=True)
class RunConfig:
    alert_only: bool  # mode = "alert": 주문 없이 오늘 낼 주문만 알려줌 (직접 주문용)
    dry_run: bool
    order_offset_minutes: int
    order_cutoff_minutes: int
    report_offset_minutes: int
    report_not_before_kst: tuple[int, int] | None
    skip_if_open_orders: bool
    state_dir: Path


@dataclass(frozen=True)
class DiscordConfig:
    webhook_url: str
    username: str


@dataclass(frozen=True)
class KakaoConfig:
    rest_api_key: str
    client_secret: str
    redirect_uri: str
    link_url: str


@dataclass(frozen=True)
class DashboardConfig:
    github_token: str
    repo: str
    branch: str
    password: str
    heartbeat_minutes: int
    account_minutes: int = 5
    alive_minutes: int = 5


@dataclass(frozen=True)
class LiveConfig:
    host: str
    port: int  # 0 = 끔
    tunnel: bool = False  # Cloudflare 임시 터널로 밖에서도 보기 (cloudflared 필요)
    public_url: str = ""  # 고정 외부 주소 (Tailscale Funnel). 있으면 이걸 알리고 임시 터널은 안 켬


@dataclass(frozen=True)
class AIConfig:
    enabled: bool
    model: str
    api_key: str = field(repr=False)  # 비면 ANTHROPIC_API_KEY, 그것도 없으면 "" (SDK 기본 자격증명)


STOP_MENU = ("or-mid", "or-low", "atr:1")
TARGET_MENU = ("1.5R", "2R", "2.5R", "3R")
MIN_VOLUME_MENU = (0, 1, 1.5, 2)
RETEST_TARGET_MENU = ("0.5R", "0.75R", "1R", "1.5R", "2R")


@dataclass(frozen=True)
class DaytradeConfig:
    enabled: bool
    dry_run: bool
    budget_usd: Decimal
    max_loss_per_trade: Decimal
    max_daily_loss: Decimal
    max_trades_per_day: int
    max_order_usd: Decimal
    max_position_pct: int
    cash_buffer_pct: int
    stop: str
    target: str
    min_volume_x: float
    stop_equity_pct: int
    pause_days: int
    ai: AIConfig
    reserve_tecl: bool = True  # 실거래 현금에서 TECL 사이클 잔여 예산을 뺄지
    entry_slip_pct: Decimal = Decimal("0.2")
    entry_timeout_sec: int = 120
    watch_sec: int = 5
    fast_watch_n: int = 5  # 감시 현황 상위 N종목만 1분마다 가격·거래량 배수 갱신 (표시만, 0 = 끔)
    paper_fee_pct: Decimal = Decimal("0.1")  # 모의 수수료 (한쪽 %, 매수·매도 각각)
    volume_basis: str = "open"  # 거래량 배수 기준: "open"=개장 15분 봉 평균(스킬 기본), "rvol"=지난 rvol_days 세션 같은 시각 5분봉 평균 (스킬 이탈)
    rvol_days: int = 20
    # 되돌림 진입 (스킬 이탈, 2026-12-19 사용자 결정: 미장 단타 진입·익절은 이 규칙이 스킬보다 우선, 위험 한도는 스킬 그대로).
    # "first"=스킬 그대로(첫 돌파 봉). "retest"=첫 돌파 봉 거래량이 retest_min_volume_x 이상인 종목이 범위 고가까지 내려왔다
    # 다시 위로 마감한 첫 봉에서 진입, 목표 retest_target, 진입 retest_until 까지. 손절·위험 한도는 위 설정 그대로.
    # "lasthour"=마지막 1시간 (2026-12-20 사용자 결정): 15:00 에 시가 대비 가장 많이 오른 종목 하나를 사고, 손절은 그날 저점
    # (15:55 까지만 감시), 다음 거래일 시가에 판다. 근거: market-data analysis-lasthour-extend-2026-12-20.txt
    # "none" = 이 진입들은 안 함 (2026-12-20 사용자 결정 "갭 규칙만": gap_follow 만 돈다)
    entry_mode: str = "first"
    retest_target: str = "0.5R"
    retest_min_volume_x: float = 1.5
    retest_until: str = "12:00"
    # 갭 따라가기 (2026-12-20 사용자 결정, entry_mode 와 따로 켬): 09:30 SOXX 시가가 전날 종가 대비 ±2% 이상이고 전날 일봉
    # MACD 방향과 같으면 09:31 에 위로는 SOXL·아래로는 SOXS 를 산다. 손절 = SOXX 가 갭 절반을 되돌리면, 15:58 정리, 하루 1번.
    # gap_risk_limits=true 면 스킬 위험 한도(1R·주문 상한·비중·하루 손실), false 면 그때 단타 장부 현금 전부. 근거:
    # market-data analysis-soxl-daytrade-1m-2026-12-20.txt, analysis-lasthour-gap-mix-2026-12-20.txt
    gap_follow: bool = False
    gap_risk_limits: bool = False
    # 모의 전용 (2026-12-22 사용자 결정, dry_run 만): 갭 신호 없는 날 QQQ 전날 -2% 이하·200일선 위면 TQQQ 를 장부 현금 전부로 사서
    # 5거래일째 15:58 정리, 갭 날엔 들고 있던 TQQQ 를 먼저 팔고 갭 거래 (한 장부 갭 우선). 근거 market-data analysis-gap-complement-2026-12-22
    gap_tqqq: bool = False
    # 모의 전용 (2026-12-22, dry_run 만): 오르는 장 QQQ 보유 · 횡보장 쉬기 · 내리는 장만 갭 규칙. 근거 market-data analysis-regime-flip-2026-12-22
    gap_regime: bool = False
    # 모의 전용 (2026-12-22, dry_run 만): 갭 신호 없는 날만 첫 60분 돌파 + MACD, 익절 2배. 근거 market-data analysis-gap-complement-2026-12-22
    gap_orb: bool = False
    gap_max_pct: float = 15.0  # 갭이 이보다 크면(±%) 시세 이상으로 보고 그날은 안 산다 + 경보 (2026-12-22 감사 5번)

    def limits(self):
        from .daytrade.skill import Limits  # 지연 import: 순환 방지

        return Limits(
            max_loss_per_trade=self.max_loss_per_trade,
            max_daily_loss=self.max_daily_loss,
            max_trades_per_day=self.max_trades_per_day,
            max_order_usd=self.max_order_usd,
            max_position_pct=self.max_position_pct,
            cash_buffer_pct=self.cash_buffer_pct,
        )


@dataclass(frozen=True)
class KrtradeConfig:
    """국장 단타 (python -m laoer krtrade). 미장 단타·TECL 봇과 별도 프로세스·별도 상태. 주문은 live_orders = true 일 때만 토스로 나간다."""
    enabled: bool
    budget_krw: int
    skill: dict                 # vendor 국장 스킬 설정 (trader-kr/config.json 에 그대로). send_orders 는 늘 false
    toss_client_id: str = field(default="", repr=False)      # 시세 읽기 전용. 비면 [toss] 키
    toss_client_secret: str = field(default="", repr=False)
    dart_api_key: str = field(default="", repr=False)
    watch_sec: int = 5          # 손절 감시 간격(초)
    scan_sec: int = 300         # today.py 스캔 간격(초)
    # 실거래 스위치 (2026-12-21 사용자 결정 "따라가기 1.5% + 절반 손절 이거로 국장 실전", 100만원). 갭 따라가기만 실거래:
    # true 면 gap_follow=true·entry_mode="none"·gap_fade=false·gap_stop_back 0.5 또는 0(손절 없음, 2026-12-30 결정) 이어야 하고, 장부는 live_budget_krw 에서 시작 (모의 budget_krw 와 따로)
    live_orders: bool = False
    live_budget_krw: int = 0
    min_volume_x: float = 1.5   # 신호 봉 거래량 ≥ 시가 범위 봉 평균의 N배 (스킬 entry --min-volume-x). 0 = 안 봄
    # 2026-12-21 사용자 결정 "갭따라가기로 바꿔 모의 해보자" (스킬 이탈): 코스닥150 갭 따라가기만 돈다.
    # 09:00 KODEX 코스닥150(229200) 시가가 전날 종가 대비 ±1.5% 이상이면 09:01 에 위 233740(레버리지)·아래 251340(인버스),
    # 손절 229200 이 갭 절반 되돌리면, 15:18 정리, 하루 1번, 모의 현금 전부. 근거 market-data analysis-kr-1m-gap-kosdaq-2026-12-21.txt
    # entry_mode "first" = 스킬 그대로(시초 돌파), "none" = 스킬 진입 안 함, "surge" = 거래대금 상위 돌파 (모의 실험실 전용, krtrade/surge.py)
    gap_follow: bool = True
    entry_mode: str = "none"
    # surge 전용 (krtrade/surge.py): 손절·목표 %, 돌파 봉이 끝난 시각이 from~until 인 것만 삼 ("" = 제한 없음)
    surge_stop_pct: float = 5
    surge_target_pct: float = 6
    surge_from: str = ""
    surge_until: str = ""
    # gap_fade=true 면 반대로 (위 갭 → 인버스, 아래 갭 → 레버리지, 손절 없이 15:18 정리; 2026-12-21 잠깐 모의, 실거래 불가).
    # 기본은 따라가기 1.5% (2026-12-21 최종 결정). 근거 같은 파일 '갭따라가기 갭1.5% MACDX 손절절반'
    gap_fade: bool = False
    gap_min_pct: float = 1.5
    # 모의 전용 변형 (2026-12-22, 근거 market-data analysis-kr-gap-variants-2026-12-22): 위 갭만 레버리지 / 손절선 = 갭의 이만큼 되돌림
    gap_long_only: bool = False
    gap_stop_back: float = 0.5
    gap_max_pct: float = 12.0  # 갭이 이보다 크면(±%) 시세 이상으로 보고 그날은 안 산다 + 경보 (2026-12-22 감사 5번)


@dataclass(frozen=True)
class PaperLab:
    """모의 실험실 프로세스 (설정 파일의 [base]·[paper]). 실전과 토큰 파일만 같이 쓰고 나머지는 전부 따로."""
    name: str
    live_state_dir: Path  # 실전 state_dir — 토큰 파일이 여기 있다 (읽기만)
    min_gap_sec: float = 3.0    # 토스 시세 호출 사이 최소 간격
    yield_gap_sec: float = 10.0  # 실전이 바쁜 시각·429 뒤 10분의 간격


@dataclass(frozen=True)
class Config:
    toss: TossConfig
    symbol: str
    capital_usd: Decimal
    compound: bool
    params: Params
    run: RunConfig
    discord: DiscordConfig | None
    kakao: KakaoConfig | None
    dashboard: DashboardConfig | None = None
    live: LiveConfig = LiveConfig("0.0.0.0", 8765)
    daytrade: DaytradeConfig | None = None
    daytrade_error: str | None = None  # [daytrade] 설정 오류 — daytrade 명령만 멈춘다 (TECL 봇은 그대로)
    krtrade: KrtradeConfig | None = None
    krtrade_error: str | None = None   # [krtrade] 설정 오류 — krtrade 명령만 멈춘다
    paper: PaperLab | None = None      # 모의 실험실이면 (없으면 실전 설정 그대로)


def _val(section: dict, key: str, env: str | None = None, default=None):
    v = section.get(key)
    if (v is None or v == "") and env:
        v = os.environ.get(env) or None
    return default if v is None or v == "" else v


def _dec(v, name: str) -> Decimal:
    try:
        return Decimal(str(v))
    except Exception as e:
        raise ConfigError(f"{name} 값이 숫자가 아닙니다: {v!r}") from e


def _hhmm(v) -> tuple[int, int] | None:
    if not v:
        return None
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(v))
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        raise ConfigError(f"report_not_before_kst 는 HH:MM 형식이어야 합니다: {v!r}")
    return int(m[1]), int(m[2])


def _int(v, name: str) -> int:
    try:
        return int(v)
    except (TypeError, ValueError) as e:
        raise ConfigError(f"[daytrade] {name} 값이 정수가 아닙니다: {v!r}") from e


def _bool(d: dict, name: str, default: bool) -> bool:
    v = d.get(name, default)
    if not isinstance(v, bool):  # "false" 같은 문자열이 켜짐으로 읽히지 않게
        raise ConfigError(f"[daytrade] {name} 는 true 또는 false 여야 합니다: {v!r}")
    return v


def _load_daytrade(dt: dict) -> DaytradeConfig:
    if not isinstance(dt, dict):
        raise ConfigError(f"[daytrade] 는 표(섹션)여야 합니다: {dt!r}")
    stop = str(dt.get("stop", "or-mid"))
    if stop not in STOP_MENU:
        raise ConfigError(f"[daytrade] stop 은 {', '.join(STOP_MENU)} 중 하나여야 합니다: {stop!r}")
    target = str(dt.get("target", "2R"))
    if target not in TARGET_MENU:
        raise ConfigError(f"[daytrade] target 은 {', '.join(TARGET_MENU)} 중 하나여야 합니다: {target!r}")
    mv = dt.get("min_volume_x", 0)
    if isinstance(mv, bool) or mv not in MIN_VOLUME_MENU:
        raise ConfigError(f"[daytrade] min_volume_x 는 0, 1, 1.5, 2 중 하나여야 합니다: {mv!r}")
    basis = dt.get("volume_basis", "open")
    if basis not in ("open", "rvol"):
        raise ConfigError(f"[daytrade] volume_basis 는 open 또는 rvol 이어야 합니다: {basis!r}")
    rvd = _int(dt.get("rvol_days", 20), "rvol_days")
    if not 5 <= rvd <= 40:
        raise ConfigError(f"[daytrade] rvol_days 는 5~40 이어야 합니다: {rvd!r}")
    mode = dt.get("entry_mode", "first")
    if mode not in ("first", "retest", "lasthour", "none"):
        raise ConfigError(f"[daytrade] entry_mode 는 first, retest, lasthour, none 중 하나여야 합니다: {mode!r}")
    rtg = str(dt.get("retest_target", "0.5R"))
    if rtg not in RETEST_TARGET_MENU:
        raise ConfigError(f"[daytrade] retest_target 은 {', '.join(RETEST_TARGET_MENU)} 중 하나여야 합니다: {rtg!r}")
    rmv = dt.get("retest_min_volume_x", 1.5)
    if isinstance(rmv, bool) or rmv not in MIN_VOLUME_MENU:
        raise ConfigError(f"[daytrade] retest_min_volume_x 는 0, 1, 1.5, 2 중 하나여야 합니다: {rmv!r}")
    rut = str(dt.get("retest_until", "12:00"))
    if not re.fullmatch(r"\d\d:\d\d", rut) or not "09:50" <= rut <= "15:30":
        raise ConfigError(f"[daytrade] retest_until 은 09:50~15:30 사이 HH:MM 이어야 합니다: {rut!r}")
    ai = dt.get("ai", {})
    if not isinstance(ai, dict):
        raise ConfigError(f"[daytrade] ai 는 표([daytrade.ai])여야 합니다: {ai!r}")
    cfg = DaytradeConfig(
        enabled=bool(dt.get("enabled", False)),
        dry_run=bool(dt.get("dry_run", True)),
        budget_usd=_dec(dt.get("budget_usd", 4440), "budget_usd"),
        max_loss_per_trade=_dec(dt.get("max_loss_per_trade", 50), "max_loss_per_trade"),
        max_daily_loss=_dec(dt.get("max_daily_loss", 150), "max_daily_loss"),
        max_trades_per_day=_int(dt.get("max_trades_per_day", 3), "max_trades_per_day"),
        max_order_usd=_dec(dt.get("max_order_usd", 4000), "max_order_usd"),
        max_position_pct=_int(dt.get("max_position_pct", 75), "max_position_pct"),
        cash_buffer_pct=_int(dt.get("cash_buffer_pct", 10), "cash_buffer_pct"),
        stop=stop,
        target=target,
        min_volume_x=mv,
        stop_equity_pct=_int(dt.get("stop_equity_pct", 80), "stop_equity_pct"),
        pause_days=_int(dt.get("pause_days", 5), "pause_days"),
        reserve_tecl=bool(dt.get("reserve_tecl", True)),
        ai=AIConfig(
            enabled=bool(ai.get("enabled", True)),
            model=str(ai.get("model") or "claude-opus-5-5"),
            api_key=str(_val(ai, "api_key", "ANTHROPIC_API_KEY", "")),
        ),
        entry_slip_pct=_dec(dt.get("entry_slip_pct", "0.2"), "entry_slip_pct"),
        entry_timeout_sec=_int(dt.get("entry_timeout_sec", 120), "entry_timeout_sec"),
        watch_sec=_int(dt.get("watch_sec", 5), "watch_sec"),
        fast_watch_n=_int(dt.get("fast_watch_n", 5), "fast_watch_n"),
        volume_basis=basis,
        rvol_days=rvd,
        entry_mode=mode,
        retest_target=rtg,
        retest_min_volume_x=rmv,
        retest_until=rut,
        gap_follow=_bool(dt, "gap_follow", False),
        gap_risk_limits=_bool(dt, "gap_risk_limits", False),
        gap_tqqq=_bool(dt, "gap_tqqq", False),
        gap_regime=_bool(dt, "gap_regime", False),
        gap_orb=_bool(dt, "gap_orb", False),
        gap_max_pct=_gap_max(dt, "daytrade", 15.0, 2.0),
        paper_fee_pct=_dec(dt.get("paper_fee_pct", "0.1"), "[daytrade] paper_fee_pct"),
    )
    if cfg.budget_usd <= 0:
        raise ConfigError("[daytrade] budget_usd 는 0보다 커야 합니다.")
    if cfg.paper_fee_pct < 0:
        raise ConfigError("[daytrade] paper_fee_pct 는 0 이상이어야 합니다.")
    if cfg.gap_tqqq and not (cfg.dry_run and cfg.gap_follow and cfg.entry_mode == "none"):
        raise ConfigError("[daytrade] gap_tqqq 는 모의 전용: dry_run = true, gap_follow = true, entry_mode = \"none\" 일 때만.")
    if cfg.gap_orb and not (cfg.dry_run and cfg.gap_follow and cfg.entry_mode == "none" and not (cfg.gap_tqqq or cfg.gap_regime)):
        raise ConfigError("[daytrade] gap_orb 은 모의 전용: dry_run = true, gap_follow = true, entry_mode = \"none\", gap_tqqq·gap_regime 꺼짐일 때만.")
    if cfg.gap_regime and not (cfg.dry_run and cfg.gap_follow and cfg.entry_mode == "none" and not cfg.gap_tqqq):
        raise ConfigError("[daytrade] gap_regime 은 모의 전용: dry_run = true, gap_follow = true, entry_mode = \"none\", gap_tqqq 꺼짐일 때만.")
    return cfg


def _gap_max(sec: dict, name: str, default: float, low: float) -> float:
    v = sec.get("gap_max_pct", default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not low < v <= 100:
        raise ConfigError(f"[{name}] gap_max_pct 는 갭 기준 {low:g} 보다 크고 100 이하인 % 숫자여야 합니다: {v!r}")
    return float(v)


def _try_daytrade(raw: dict) -> tuple[DaytradeConfig | None, str | None]:
    """[daytrade] 오타가 TECL 봇 설정 로딩을 막지 않게: (설정, 오류 문구). 오류는 daytrade 명령에서만 낸다."""
    if "daytrade" not in raw:
        return None, None
    try:
        return _load_daytrade(raw["daytrade"]), None
    except ConfigError as e:
        msg = str(e)
        return None, msg if msg.startswith("[daytrade]") else f"[daytrade] {msg}"
    except Exception as e:  # noqa: BLE001 — 예상 못 한 형식도 TECL 을 막지 않는다
        return None, f"[daytrade] 설정을 읽지 못했습니다: {type(e).__name__}: {e}"


def _load_krtrade(kt: dict) -> KrtradeConfig:
    if not isinstance(kt, dict):
        raise ConfigError(f"[krtrade] 는 표(섹션)여야 합니다: {kt!r}")
    live = kt.get("live_orders", False)
    if not isinstance(live, bool):
        raise ConfigError(f"[krtrade] live_orders 는 true/false 여야 합니다: {live!r}")
    back = kt.get("gap_stop_back", 0.5)
    if not isinstance(back, (int, float)) or isinstance(back, bool) or not 0 <= back <= 1:
        raise ConfigError(f"[krtrade] gap_stop_back 은 0(손절 없음)~1 숫자여야 합니다: {back!r}")
    if live and (kt.get("gap_long_only", False) is not False or back not in (0, 0.5)):  # 0 = 손절 없음 (2026-12-30 사용자 결정으로 실전 허용)
        raise ConfigError("[krtrade] live_orders = true 면 gap_long_only 는 못 쓰고 gap_stop_back 은 0.5(절반)나 0(손절 없음)만 됩니다.")
    if live and not (kt.get("gap_follow", True) is True and kt.get("entry_mode", "none") == "none" and kt.get("gap_fade", False) is False):
        raise ConfigError("[krtrade] live_orders = true 는 갭 따라가기만 됩니다 (gap_follow = true, entry_mode = \"none\", gap_fade = false).")
    lb = kt.get("live_budget_krw", 0)
    if isinstance(lb, bool) or not isinstance(lb, int) or lb < 0 or (live and lb <= 0):
        raise ConfigError(f"[krtrade] live_orders = true 면 live_budget_krw(실전 예산, 원) 를 0 보다 큰 정수로 넣으세요: {lb!r}")
    skill = kt.get("skill", {})
    if not isinstance(skill, dict):
        raise ConfigError(f"[krtrade] skill 은 표([krtrade.skill])여야 합니다: {skill!r}")
    from .krtrade.skill import SKILL_KEYS  # 지연 import: vendor 경로
    bad = sorted(set(skill) - SKILL_KEYS)
    if bad:
        raise ConfigError(f"[krtrade.skill] 모르는 키: {', '.join(bad)} (vendor/day-trader-skill-kr/trader-kr-budget/config.example.json 참고)")
    if "send_orders" in skill or "budget" in skill:
        raise ConfigError("[krtrade.skill] 에는 send_orders 와 budget 을 넣지 않습니다 (예산은 budget_krw, 주문은 늘 모의).")
    cap = skill.get("max_loss_per_trade_krw", 0)  # 갭 매수 수량 상한에도 쓴다 (엔진 _gap_step). 0·없음 = 안 씀
    if isinstance(cap, bool) or not isinstance(cap, (int, float)) or not 0 <= cap < float("inf"):
        raise ConfigError(f"[krtrade.skill] max_loss_per_trade_krw 는 0 이상 숫자(원)여야 합니다: {cap!r}")
    try:
        budget = int(kt.get("budget_krw", 0))
        watch, scan = int(kt.get("watch_sec", 5)), int(kt.get("scan_sec", 300))
    except (TypeError, ValueError) as e:
        raise ConfigError(f"[krtrade] budget_krw / watch_sec / scan_sec 는 정수여야 합니다: {e}") from e
    if budget <= 0:
        raise ConfigError("[krtrade] budget_krw 는 0보다 커야 합니다.")
    if watch < 1 or scan < 60:
        raise ConfigError("[krtrade] watch_sec 는 1 이상, scan_sec 는 60 이상이어야 합니다.")
    mv = kt.get("min_volume_x", 1.5)
    if isinstance(mv, bool) or not isinstance(mv, (int, float)) or not 0 <= mv < float("inf"):
        raise ConfigError(f"[krtrade] min_volume_x 는 0(안 봄) 또는 양수여야 합니다: {mv!r}")
    return KrtradeConfig(
        enabled=bool(kt.get("enabled", False)),
        budget_krw=budget,
        skill=dict(skill),
        toss_client_id=str(_val(kt, "toss_client_id", None, "")),
        toss_client_secret=str(_val(kt, "toss_client_secret", None, "")),
        dart_api_key=str(_val(kt, "dart_api_key", "DART_API_KEY", "")),
        watch_sec=watch,
        scan_sec=scan,
        min_volume_x=float(mv),
        gap_follow=_kbool(kt, "gap_follow", True),
        entry_mode=_kmode(kt),
        **_ksurge(kt),
        gap_fade=_kbool(kt, "gap_fade", False),
        gap_min_pct=_kpct(kt),
        gap_long_only=_kbool(kt, "gap_long_only", False),
        gap_stop_back=float(back),
        gap_max_pct=_gap_max(kt, "krtrade", 12.0, _kpct(kt)),
        live_orders=live,
        live_budget_krw=lb,
    )


def _kpct(kt: dict) -> float:
    v = kt.get("gap_min_pct", 1.5)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v < 30:
        raise ConfigError(f"[krtrade] gap_min_pct 는 0 보다 크고 30 보다 작은 % 숫자여야 합니다: {v!r}")
    return float(v)


def _kbool(kt: dict, key: str, default: bool) -> bool:
    v = kt.get(key, default)
    if not isinstance(v, bool):
        raise ConfigError(f"[krtrade] {key} 는 true/false 여야 합니다: {v!r}")
    return v


def _kmode(kt: dict) -> str:
    v = kt.get("entry_mode", "none")
    if v not in ("first", "none", "surge"):
        raise ConfigError(f"[krtrade] entry_mode 는 \"first\" 또는 \"none\" 이어야 합니다 (모의 실험실은 \"surge\" 도): {v!r}")
    if v == "surge" and kt.get("gap_follow", True) is not False:
        raise ConfigError("[krtrade] entry_mode = \"surge\" 는 gap_follow = false 와 같이 써야 합니다 (한 장부에 규칙 하나).")
    return v


def _ksurge(kt: dict) -> dict:
    out = {}
    for key, default in (("surge_stop_pct", 5), ("surge_target_pct", 6)):
        v = kt.get(key, default)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v < 30:
            raise ConfigError(f"[krtrade] {key} 는 0 보다 크고 30 보다 작은 % 숫자여야 합니다: {v!r}")
        out[key] = v
    for key in ("surge_from", "surge_until"):
        v = kt.get(key, "")
        if not isinstance(v, str) or (v and not re.fullmatch(r"(09|1[0-5]):[0-5]\d", v)):
            raise ConfigError(f"[krtrade] {key} 는 \"09:35\" 같은 장중 시각이어야 합니다: {v!r}")
        out[key] = v
    return out


def _try_krtrade(raw: dict) -> tuple[KrtradeConfig | None, str | None]:
    """[krtrade] 오타가 TECL 봇·미장 단타 설정 로딩을 막지 않게: (설정, 오류 문구)."""
    if "krtrade" not in raw:
        return None, None
    try:
        return _load_krtrade(raw["krtrade"]), None
    except ConfigError as e:
        return None, str(e) if str(e).startswith("[krtrade") else f"[krtrade] {e}"
    except Exception as e:  # noqa: BLE001
        return None, f"[krtrade] 설정을 읽지 못했습니다: {type(e).__name__}: {e}"


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _overlay_paper(raw: dict, here: Path) -> tuple[dict, PaperLab]:
    """모의 설정 파일([base] path = 실전 설정) → (겹친 설정, PaperLab). 안전 조건이 하나라도 어긋나면 시작하지 않는다."""
    b, p = raw.get("base"), raw.get("paper")
    if not isinstance(b, dict) or not b.get("path") or not isinstance(p, dict) or not p.get("name"):
        raise ConfigError("모의 설정에는 [base] path 와 [paper] name 이 필요합니다.")
    base_path = (here / str(b["path"])).resolve()
    if not base_path.exists():
        raise ConfigError(f"[base] path 의 실전 설정이 없습니다: {base_path}")
    with base_path.open("rb") as f:
        base = tomllib.load(f)
    if "base" in base or "paper" in base:
        raise ConfigError("[base] 는 모의 설정이 아닌 실전 설정을 가리켜야 합니다.")
    name = str(p["name"])
    if not re.fullmatch(r"[a-z0-9_-]{1,20}", name):
        raise ConfigError(f"[paper] name 은 영소문자·숫자·-_ 20자 이하: {name!r}")
    live_state = Path(base.get("run", {}).get("state_dir", "state"))
    live_state = (live_state if live_state.is_absolute() else base_path.parent / live_state).resolve()
    over = {k: v for k, v in raw.items() if k not in ("base", "paper")}
    mine = over.get("run", {}).get("state_dir")
    if not mine:
        raise ConfigError("모의 설정에는 [run] state_dir 이 필요합니다 (실전 state 와 다른 폴더).")
    mine = Path(mine)
    mine = (mine if mine.is_absolute() else here / mine).resolve()
    if mine.parent.name != "state-paper" or mine == live_state or live_state in mine.parents:
        raise ConfigError(f"모의 state_dir 은 'state-paper/<이름>' 이어야 합니다 (실전 장부를 건드리지 않게): {mine}")
    over["run"] = {**over.get("run", {}), "state_dir": str(mine), "dry_run": True}
    merged = _merge(base, over)
    if isinstance(merged.get("krtrade"), dict):
        merged["krtrade"]["live_orders"] = False  # 모의는 실전 설정을 읽어도 국장 실주문이 절대 안 켜진다
    dt = merged.get("daytrade")
    if not isinstance(dt, dict) or dt.get("dry_run") is not True or (dt.get("gap_follow") and not (dt.get("gap_tqqq") or dt.get("gap_regime") or dt.get("gap_orb"))):
        raise ConfigError("모의 설정의 [daytrade] 는 dry_run = true 이고 gap_follow = false 여야 합니다 "
                          "(갭 규칙은 실전만, gap_tqqq·gap_regime·gap_orb 조합 모의만 예외).")
    n = merged.setdefault("notify", {})
    n["kakao"] = {}  # 카카오 끔 (토큰도 state_dir 기준이라 꼬일 수 있음)
    d = dict(n.get("discord") or {})
    d["username"] = f"[모의] {name}"
    n["discord"] = d
    merged["dashboard"] = {}  # 공개 데이터는 만지지 않는다
    merged["live"] = {"port": 0}
    lab = PaperLab(name, live_state, float(p.get("min_gap_sec", 3)), float(p.get("yield_gap_sec", 10)))
    if lab.min_gap_sec < 1 or lab.yield_gap_sec < lab.min_gap_sec:
        raise ConfigError("[paper] min_gap_sec 는 1 이상, yield_gap_sec 는 그보다 같거나 커야 합니다.")
    return merged, lab


def load_config(path: str | Path, *, require_toss: bool = True) -> Config:
    path = Path(path)
    if not path.exists():
        raise ConfigError(f"설정 파일이 없습니다: {path} — config.example.toml 을 복사해서 만드세요.")
    with path.open("rb") as f:
        raw = tomllib.load(f)
    base_dir = path.resolve().parent
    paper = None
    if "base" in raw:  # 모의 실험실: 실전 설정(비밀 값 포함)을 읽어 차이만 겹쳐 쓴다 (복사본을 만들지 않음)
        raw, paper = _overlay_paper(raw, base_dir)

    t = raw.get("toss", {})
    toss = TossConfig(
        client_id=str(_val(t, "client_id", "TOSS_CLIENT_ID", "")),
        client_secret=str(_val(t, "client_secret", "TOSS_CLIENT_SECRET", "")),
        account_seq=int(t["account_seq"]) if t.get("account_seq") else None,
        base_url=str(t.get("base_url") or DEFAULT_BASE_URL),
    )
    if require_toss and (not toss.client_id or not toss.client_secret):
        raise ConfigError("[toss] client_id / client_secret 이 필요합니다 (또는 TOSS_CLIENT_ID / TOSS_CLIENT_SECRET).")

    s = raw.get("strategy", {})
    symbol = str(s.get("symbol", "TECL")).upper()
    if not re.fullmatch(r"[A-Z0-9.\-]+", symbol):
        raise ConfigError(f"symbol 형식이 잘못됐습니다: {symbol!r}")
    capital = _dec(s.get("capital_usd", 0), "capital_usd")
    if capital <= 0:
        raise ConfigError("[strategy] capital_usd(1사이클 원금, 달러)를 0보다 크게 설정하세요.")
    splits = int(s.get("splits", 20))
    if splits < 2:
        raise ConfigError("splits 는 2 이상이어야 합니다.")
    params = Params(
        splits=splits,
        target_pct=_dec(s.get("target_pct", 15), "target_pct"),
        star_base_pct=_dec(s["star_base_pct"], "star_base_pct") if "star_base_pct" in s else None,
        star_slope=_dec(s["star_slope"], "star_slope") if "star_slope" in s else None,
        first_buy_premium_pct=_dec(s.get("first_buy_premium_pct", 12), "first_buy_premium_pct"),
        extra_buy_levels=int(s.get("extra_buy_levels", 0)),
        quarter_sell=bool(s.get("quarter_sell", True)),
        buy=s.get("buy", True),
    )
    if not isinstance(params.buy, bool):
        raise ConfigError("[strategy] buy 는 true 또는 false 이어야 합니다 (따옴표 없이).")
    if params.target_pct <= 0:
        raise ConfigError("target_pct 는 0보다 커야 합니다.")

    r = raw.get("run", {})
    state_dir = Path(r.get("state_dir", "state"))
    mode = str(r.get("mode", "trade")).lower()
    if mode not in ("trade", "alert"):
        raise ConfigError(f'[run] mode 는 "trade" 또는 "alert" 이어야 합니다: {mode!r}')
    run = RunConfig(
        alert_only=mode == "alert",
        dry_run=bool(r.get("dry_run", True)),
        order_offset_minutes=int(r.get("order_offset_minutes", 15)),
        order_cutoff_minutes=int(r.get("order_cutoff_minutes", 20)),
        report_offset_minutes=int(r.get("report_offset_minutes", 20)),
        report_not_before_kst=_hhmm(r.get("report_not_before_kst", "")),
        skip_if_open_orders=bool(r.get("skip_if_open_orders", True)),
        state_dir=state_dir if state_dir.is_absolute() else base_dir / state_dir,
    )

    n = raw.get("notify", {})
    d = n.get("discord", {})
    webhook = str(_val(d, "webhook_url", "DISCORD_WEBHOOK_URL", ""))
    discord = DiscordConfig(webhook, str(d.get("username", f"{symbol} 무매봇"))) if webhook else None

    k = n.get("kakao", {})
    kakao_key = str(_val(k, "rest_api_key", "KAKAO_REST_API_KEY", ""))
    kakao = (
        KakaoConfig(
            rest_api_key=kakao_key,
            client_secret=str(_val(k, "client_secret", "KAKAO_CLIENT_SECRET", "")),
            redirect_uri=str(k.get("redirect_uri", "https://localhost")),
            link_url=str(k.get("link_url", "https://tossinvest.com")),
        )
        if kakao_key
        else None
    )

    db = raw.get("dashboard", {})
    gh_token = str(_val(db, "github_token", "TECL_DASHBOARD_TOKEN", ""))
    dashboard = None
    if gh_token:
        password = str(_val(db, "password", "TECL_DASHBOARD_PASSWORD", ""))
        if len(password) < 8:
            raise ConfigError("[dashboard] password 는 8자 이상으로 정하세요 (공개 페이지의 금액 정보를 잠그는 비밀번호).")
        dashboard = DashboardConfig(
            github_token=gh_token,
            repo=str(db.get("repo", "choy1379/infinite-buy-bot")),
            branch=str(db.get("branch", "tecl-data")),
            password=password,
            heartbeat_minutes=int(db.get("heartbeat_minutes", 180)),
            account_minutes=int(db.get("account_minutes", 5)),
            alive_minutes=int(db.get("alive_minutes", 5)),
        )

    lv = raw.get("live", {})
    try:
        live = LiveConfig(host=str(lv.get("host", "0.0.0.0")), port=int(lv.get("port", 8765)), tunnel=bool(lv.get("tunnel", False)),
                          public_url=str(lv.get("public_url", "")).strip().rstrip("/"))
    except (TypeError, ValueError) as e:
        raise ConfigError(f"[live] port 는 숫자여야 합니다: {e}") from e
    if live.public_url and not live.public_url.startswith("https://"):  # GitHub 페이지(https)는 http 주소를 못 부름
        raise ConfigError("[live] public_url 은 https:// 로 시작해야 합니다")
    if not 0 <= live.port <= 65535:
        raise ConfigError("[live] port 는 0~65535 (0 = 끔)")

    daytrade, daytrade_error = _try_daytrade(raw)
    krtrade, krtrade_error = _try_krtrade(raw)
    if krtrade and krtrade.entry_mode == "surge" and paper is None:
        krtrade, krtrade_error = None, "[krtrade] entry_mode = \"surge\" 는 모의 실험실(paper-lab) 전용입니다."
    return Config(
        toss=toss,
        symbol=symbol,
        capital_usd=capital,
        compound=bool(s.get("compound", False)),
        params=params,
        run=run,
        discord=discord,
        kakao=kakao,
        dashboard=dashboard,
        live=live,
        daytrade=daytrade,
        daytrade_error=daytrade_error,
        krtrade=krtrade,
        krtrade_error=krtrade_error,
        paper=paper,
    )
