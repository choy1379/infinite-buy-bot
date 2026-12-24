"""CLI: python -m laoer {run|daytrade|krtrade|live|market|plan|order|report|status|dashboard|notify|notify-test|kakao-login}"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
import urllib.parse
from decimal import Decimal
from logging.handlers import RotatingFileHandler, TimedRotatingFileHandler
from pathlib import Path

from .bot import Bot
from .config import Config, ConfigError, load_config
from . import dashboard as dashboard_mod
from .dashboard import Dashboard, GitHubPublisher, live_account_fetcher, live_daytrade_fetcher
from .live import LiveServer
from .market import Market
from .tunnel import QuickTunnel
from .notify import (
    DiscordNotifier,
    KakaoNotifier,
    KakaoTokenStore,
    Message,
    Notifier,
    PaperNotifier,
    NotifyError,
    kakao_authorize_url,
    kakao_exchange_code,
)
from .state import State
from .toss import READ_LIMITS, TossClient, TossError

log = logging.getLogger("laoer")


def setup_logging(state_dir: Path, verbose: bool, logname: str = "bot.log") -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root.addHandler(console)
    if logname in ("daytrade.log", "krtrade.log"):  # 단타 로그: 날짜별 파일 (daytrade.log.2026-12-21), 90일 보관
        file = TimedRotatingFileHandler(state_dir / logname, when="midnight", backupCount=90, encoding="utf-8")
    else:
        file = RotatingFileHandler(state_dir / logname, maxBytes=1_000_000, backupCount=5, encoding="utf-8")
    file.setFormatter(fmt)
    root.addHandler(file)


def kakao_token_path(cfg: Config) -> Path:
    return cfg.run.state_dir / "kakao_token.json"


CLAUDE_NAME = "Claude"  # `notify` 로 보내는 글의 보낸 이름 (봇 자동 알림은 설정의 이름 그대로)
CLAUDE_AVATAR = "https://choy1379.github.io/infinite-buy-bot/assets/claude-avatar.png?v=2"  # 같은 글의 디스코드 프로필 사진 (이 저장소의 assets/, ?v= 는 디스코드가 못 불러온 결과를 캐시했을 때 새로 받게 하는 번호)


def build_notifier(cfg: Config, *, username: str | None = None, avatar_url: str | None = None) -> Notifier:
    channels = []
    if cfg.discord:
        channels.append(DiscordNotifier(cfg.discord.webhook_url, username=username or cfg.discord.username, avatar_url=avatar_url))
    if cfg.kakao:
        channels.append(
            KakaoNotifier(
                cfg.kakao.rest_api_key,
                kakao_token_path(cfg),
                client_secret=cfg.kakao.client_secret,
                link_url=cfg.kakao.link_url,
            )
        )
    if not channels:
        log.warning("알림 채널이 설정되지 않았습니다 — 콘솔/로그에만 남습니다.")
    return Notifier(channels)


def toss_token_path(cfg: Config) -> Path:
    """토스 토큰은 키당 하나만 유효 (새로 받으면 앞 토큰이 무효). 국장 스킬과 키가 같으면 스킬 파일(~/.tossinvest/token.json,
    HOME=state/krtrade/home)을 TECL·미장도 같이 써서 서로 밀어내지 않게 한다. 스킬 원본은 고치지 않으니 이쪽이 맞춘다."""
    kt = getattr(cfg, "krtrade", None)
    state = cfg.paper.live_state_dir if getattr(cfg, "paper", None) else cfg.run.state_dir  # 모의 실험실은 실전의 토큰 파일을 같이 쓴다
    if kt is not None and kt.enabled and (kt.toss_client_id or cfg.toss.client_id) == cfg.toss.client_id:
        return state / "krtrade" / "home" / ".tossinvest" / "token.json"
    return state / "toss_token.json"


def build_bot(cfg: Config) -> Bot:
    toss = TossClient(
        cfg.toss.client_id,
        cfg.toss.client_secret,
        base_url=cfg.toss.base_url,
        token_path=toss_token_path(cfg),
        account_seq=cfg.toss.account_seq,
    )
    bot = Bot(cfg, toss, build_notifier(cfg), State(cfg.run.state_dir / "state.json"))
    bot.fx_rate = lambda: Market().quote("yahoo", "KRW=X")["price"]
    if cfg.dashboard:
        d = cfg.dashboard
        bot.dashboard = Dashboard(GitHubPublisher(d.github_token, d.repo, d.branch), d.password, d.heartbeat_minutes, d.account_minutes, d.alive_minutes)
    return bot


def pid_alive(pid: int) -> bool:
    """그 pid 의 프로세스가 살아 있는지. (Windows 의 os.kill(pid, 0) 은 프로세스를 죽이므로 쓰지 않는다)"""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(k.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            k.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def pid_cmdline(pid: int) -> str | None:
    """프로세스 명령줄 (못 알아내면 None)."""
    try:
        if sys.platform == "win32":
            import subprocess

            r = subprocess.run(
                ["powershell", "-NoProfile", "-Command", f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine"],
                capture_output=True, text=True, timeout=20, errors="replace",
            )
            return r.stdout.strip() or None if r.returncode == 0 else None
        return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace") or None
    except Exception:
        return None


def live_daytrade_pid(pidfile: Path, marker: str = "daytrade") -> int | None:
    """daytrade.pid 가 가리키는 살아 있는 프로세스 pid (없거나 죽었거나 나 자신/부모(py 런처)면 None)."""
    try:
        pid = int(pidfile.read_text().strip())
    except (OSError, ValueError):
        return None
    if pid in (os.getpid(), os.getppid()):
        return None
    if not pid_alive(pid):
        return None
    cmd = pid_cmdline(pid)
    if cmd is not None and marker not in cmd:  # 다른 프로세스가 pid 를 재사용한 경우
        return None
    return pid


def _start_paper_summaries(notifier) -> None:
    """모의 하루 요약을 10분마다 확인해 보낸다."""
    import threading

    def _summaries():
        while True:
            try:
                notifier.flush_summaries()
            except Exception:  # noqa: BLE001 — 요약 실패가 모의를 멈추지 않게
                log.exception("모의 하루 요약 실패")
            time.sleep(600)
    threading.Thread(target=_summaries, daemon=True, name="paper-summary").start()


def cmd_daytrade(cfg: Config, args) -> int:
    from .daytrade.engine import DayTrader, StartRefused
    from .daytrade.tuning import revert

    dt = cfg.daytrade
    if dt is None and args.status:
        print("[daytrade] 설정이 없습니다 (config.example.toml 참고)")
        return 2
    if dt is None or not (dt.enabled or args.status):
        print("단타가 꺼져 있습니다. config.toml 에 [daytrade] enabled = true 를 넣으세요. (기본은 꺼짐·모의)")
        return 2
    if args.once and not dt.dry_run:
        print("--once 는 모의(dry_run = true)에서만 씁니다. 실거래 설정에서는 실제 주문이 나갈 수 있어 실행하지 않습니다.")
        return 2
    pidfile = cfg.run.state_dir / "daytrade.pid"
    live = live_daytrade_pid(pidfile)
    if args.revert and live:
        print(f"단타 프로세스(PID {live})가 돌고 있어 되돌리지 않습니다. 먼저 stop-daytrade.cmd 로 멈추세요.")
        return 1
    if not (args.status or args.revert) and live:  # --sell-all 도 여기서 막힌다
        print(f"단타가 이미 실행 중입니다 (PID {live}). 중복 실행하지 않습니다.")
        return 1
    lab = getattr(cfg, "paper", None)
    if lab and (args.sell_all or args.revert):
        print("모의 실험실에서는 쓰지 않는 명령입니다 (주문 기능 없음).")
        return 2
    kw = dict(base_url=cfg.toss.base_url, token_path=toss_token_path(cfg), account_seq=cfg.toss.account_seq, **READ_LIMITS)
    if lab:  # 시세 조회만·토큰은 읽기만·호출 간격 늘림 (papertoss.py). 주문 API 는 이 객체로 부를 수 없다
        from .daytrade.papertoss import QuoteOnlyToss
        toss = QuoteOnlyToss(cfg.toss.client_id, cfg.toss.client_secret, min_gap=lab.min_gap_sec, yield_gap=lab.yield_gap_sec, **kw)
        notifier = PaperNotifier(build_notifier(cfg).channels, lab.name, cfg.run.state_dir / "outbox.jsonl")
    else:
        toss = TossClient(cfg.toss.client_id, cfg.toss.client_secret, **kw)
        notifier = build_notifier(cfg)
    eng = DayTrader.create(cfg, toss, notifier)
    if lab and not (args.status or args.once):
        _start_paper_summaries(notifier)
    if args.revert:
        print(revert(eng.ledger))
    elif args.status:
        print(eng.status().text())
    elif args.sell_all:
        problems = eng.sell_all()
        print(eng.status().text())
        for p in problems:
            print(f"[!] {p}")
        return 3 if eng.busy() else (4 if problems else 0)  # cmd 는 0·4 가 아니면(예외 포함) 봇을 다시 켜 감시를 잇는다
    elif args.once:
        try:
            eng.refuse_if_other_mode()
        except StartRefused as e:
            print(e)
            return 1
        eng.reconcile()
        wait = eng.tick()
        print(eng.status().text())
        print(f"다음 확인까지 {wait:.0f}초 (--once 라서 여기서 종료)")
    else:
        pidfile.write_text(str(os.getpid()))
        try:
            eng.run_forever()
        except StartRefused as e:  # 다른 모드에 포지션: 알림은 엔진이 보냈다
            print(e)
            return 1
        finally:
            try:
                if pidfile.read_text().strip() == str(os.getpid()):
                    pidfile.unlink()
            except OSError:
                pass
    return 0


def cmd_krtrade(cfg: Config, args) -> int:
    """국장 단타: 미장 단타·TECL 봇과 별도 프로세스 (state/krtrade.pid, state/krtrade.log, state/krtrade/).
    실제 주문은 [krtrade] live_orders = true 일 때만 (갭 따라가기, 토스 원화)."""
    from .krtrade.engine import KrTrader
    from .krtrade.skill import KrSkill

    kt = cfg.krtrade
    if kt is None or not (kt.enabled or args.status):
        print("국장 단타가 꺼져 있습니다. config.toml 에 [krtrade] enabled = true 를 넣으세요. (기본은 모의, live_orders = true 면 실제 주문)")
        return 2
    pidfile = cfg.run.state_dir / "krtrade.pid"
    live = live_daytrade_pid(pidfile, "krtrade")
    if not args.status and live:
        print(f"국장 단타가 이미 실행 중입니다 (PID {live}). 중복 실행하지 않습니다.")
        return 1
    lab = getattr(cfg, "paper", None)
    if lab:  # 모의 실험실: 시세 조회만, 주문 연결·AI 토론 없음 (load_config 가 live_orders 를 끈다)
        from .daytrade.papertoss import QuoteOnlyToss
        from .krtrade.skill import PaperKrSkill
        quotes_cls, trader_cls = QuoteOnlyToss, KrTrader
        if kt.entry_mode == "surge":
            from .krtrade.surge import SurgeQuotes as quotes_cls, SurgeTrader as trader_cls
        quotes = quotes_cls(cfg.toss.client_id, cfg.toss.client_secret, base_url=cfg.toss.base_url, token_path=toss_token_path(cfg),
                               min_gap=lab.min_gap_sec, yield_gap=lab.yield_gap_sec, **READ_LIMITS)
        notifier = PaperNotifier(build_notifier(cfg).channels, lab.name, cfg.run.state_dir / "outbox.jsonl")
        eng = trader_cls(kt, PaperKrSkill(cfg.run.state_dir / "krtrade", kt, quotes), notifier, cfg.run.state_dir)
        if not (args.status or args.once):
            _start_paper_summaries(notifier)
    else:
        skill = KrSkill(cfg.run.state_dir / "krtrade", kt, cfg.toss.client_id, cfg.toss.client_secret)
        eng = KrTrader(kt, skill, build_notifier(cfg), cfg.run.state_dir)
    if kt.live_orders:  # 실거래 (갭 따라가기만): 미장과 같은 주문 클래스·같은 토큰 파일 (toss_token_path 가 국장 스킬 파일을 같이 씀)
        from .daytrade.broker import DtBroker
        from .krtrade.skill import kst_now
        toss = TossClient(cfg.toss.client_id, cfg.toss.client_secret, base_url=cfg.toss.base_url,
                          token_path=toss_token_path(cfg), account_seq=cfg.toss.account_seq, **READ_LIMITS)
        eng.broker = DtBroker(toss, kst_now, time.sleep)
    if not lab:
        from .aigate import Gate
        eng.gate = Gate("kr", cfg.run.state_dir / "krtrade", eng.notifier)
    if args.status:
        print(eng.status().text())
    elif args.once:
        wait = eng.tick()
        if eng.today_proc is not None:  # 스캔을 띄웠으면 결과까지 보고 끝낸다 (자식을 남기지 않게)
            eng.today_proc.wait()
            wait = eng.tick()
        print(eng.status().text())
        print(f"다음 확인까지 {wait:.0f}초 (--once 라서 여기서 종료)")
    else:
        pidfile.write_text(str(os.getpid()))
        try:
            eng.run_forever()
        finally:
            try:
                if pidfile.read_text().strip() == str(os.getpid()):
                    pidfile.unlink()
            except OSError:
                pass
    return 0


def start_live(cfg: Config, bot: Bot, *, port: int | None = None, serve: bool = True) -> LiveServer | None:
    port = cfg.live.port if port is None else port
    if not port:
        return None
    dash = cfg.dashboard
    url = f"https://raw.githubusercontent.com/{dash.repo}/{dash.branch}/dashboard.json" if dash else None
    try:
        account = live_account_fetcher(bot.toss, dash.password) if dash else None
        dt = getattr(cfg, "daytrade", None)
        daytrade = live_daytrade_fetcher(cfg.run.state_dir, dt, dash.password if dash else "", cfg.krtrade) if dt and dt.enabled else None
        srv = LiveServer(bot.toss, cfg.symbol, host=cfg.live.host, port=port, dashboard_url=url, account=account,
                         market=Market(toss=bot.toss), daytrade=daytrade, live_dir=cfg.run.state_dir / "live")
    except OSError as e:  # 포트가 이미 쓰이는 중 등 — 봇은 그대로 돈다
        log.warning("실시간 호가 페이지를 못 띄웠습니다 (포트 %s): %s", port, e)
        return None
    if serve:  # `live` 명령은 직접 serve_forever() 하므로 serve=False
        srv.start()
    log.info("실시간 호가 페이지: http://localhost:%s/ (같은 와이파이의 폰은 http://<이 PC IP>:%s/)", srv.port, srv.port)
    if cfg.live.public_url:  # 고정 주소: 재시작해도 같아서 터널을 띄울 필요 없음. 봇 시작 때 올리는 대시보드에 실림
        bot.live_url = cfg.live.public_url
    elif cfg.live.tunnel:
        def on_url(url):
            bot.live_url = url
            bot._publish("tunnel")  # 새 주소를 대시보드(잠금 칸)에 올려 GitHub 페이지가 찾게 함

        QuickTunnel(srv.port, on_url).start()
    return srv


def cmd_kakao_login(cfg: Config) -> int:
    if not cfg.kakao:
        print("config.toml 의 [notify.kakao] rest_api_key 를 먼저 채우세요.")
        return 2
    print("1) 아래 주소를 브라우저에서 열어 카카오 로그인 후 '카카오톡 메시지 전송'에 동의하세요.\n")
    print("   " + kakao_authorize_url(cfg.kakao.rest_api_key, cfg.kakao.redirect_uri) + "\n")
    print(f"2) {cfg.kakao.redirect_uri} 로 이동하면(페이지가 안 열려도 괜찮음) 주소창 URL 전체를 복사해 붙여넣으세요.")
    raw = input("URL 또는 code: ").strip()
    code = urllib.parse.parse_qs(urllib.parse.urlparse(raw).query).get("code", [raw])[0] if "code=" in raw else raw
    try:
        tok = kakao_exchange_code(cfg.kakao.rest_api_key, cfg.kakao.redirect_uri, code, client_secret=cfg.kakao.client_secret)
        KakaoTokenStore(kakao_token_path(cfg)).save(tok)
        KakaoNotifier(
            cfg.kakao.rest_api_key, kakao_token_path(cfg), client_secret=cfg.kakao.client_secret, link_url=cfg.kakao.link_url
        ).send(Message("✅ 카카오톡 알림 연결 완료", ["앞으로 무매봇 알림이 '나와의 채팅'으로 옵니다."]))
    except NotifyError as e:
        print(f"실패: {e}")
        return 1
    print(f"완료! 토큰 저장 위치: {kakao_token_path(cfg)}")
    return 0


def cmd_market() -> int:
    rows = Market().snapshot()["rows"]
    for r in rows:
        if "error" in r:
            print(f"✗ {r['name']}: {r['error']}")
        else:
            print(f"✓ {r['name']}: {r['price']} ({r.get('change')}, {r.get('pct')}%) @ {r.get('at')}")
    return 0 if all("error" not in r for r in rows) else 1


def cmd_realized(bot: Bot, days: int, raw: bool) -> int:
    from datetime import datetime, timedelta

    from .realized import KST, RealizedLog, sync

    if raw:
        start = (datetime.now(KST) - timedelta(days=days)).date().isoformat()
        for o in bot.toss.closed_orders(start=start):
            ex = o.get("execution") or {}
            print(
                f"{o.get('orderedAt', '')[:19]}  {o.get('symbol'):<6} {o.get('side'):<4} {o.get('status'):<9} "
                f"주문 {o.get('quantity')}@{o.get('price')}  체결 {ex.get('filledQuantity')}@{ex.get('averageFilledPrice')} "
                f"수수료 {ex.get('commission')} 세금 {ex.get('tax')}  {o.get('orderId')}"
            )
        return 0
    rlog = RealizedLog(bot.cfg.run.state_dir / "realized.json")
    new = sync(bot.toss, rlog, skip_symbol=bot.symbol, days=days)
    print(f"새로 기록한 매도 {len(new)}건")
    view = rlog.view()
    for r in view["items"]:
        pl_usd = f"${r['plUsd']}" if r.get("plUsd") is not None else "–"
        pl_krw = f"{int(Decimal(r['plKrw'])):,}원" if r.get("plKrw") is not None else "–"
        print(f"  {r['date']} {r['symbol']} {r['qty']}주 매도 {r['price']} (평단 {r['cost']}) → 손익 {pl_usd} / {pl_krw} (환율 {r['fx']})")
    tu = f"${view['totalUsd']}" if view["totalUsd"] is not None else "–"
    tk = f"{int(Decimal(view['totalKrw'])):,}원" if view["totalKrw"] is not None else "–"
    print(f"합계: {tu} / {tk}")
    return 0


def cmd_tax(bot: Bot) -> int:
    from .tax import TaxLog, refresh

    r = refresh(bot.toss, TaxLog(bot.cfg.run.state_dir / "tax.json"))
    won = lambda v: f"{int(Decimal(v)):,}원"
    print(f"{r['year']}년 해외주식 양도차익(대략): {won(r['gainKrw'])}")
    for sym, v in r["bySymbol"].items():
        print(f"  {sym}: {won(v)}")
    print(f"기본공제 {won(r['deductionKrw'])} → 과세 {won(r['taxableKrw'])} → 예상 양도세 {won(r['taxKrw'])} (22%)")
    if r["unknown"]:
        print("평단을 몰라 뺀 매도(올해 이전에 산 물량):", ", ".join(f"{s} {n}건" for s, n in r["unknown"].items()))
    return 0


def latest_day(bot: Bot) -> str | None:
    days = [d for d, v in bot.state.days.items() if v.get("status") in ("placed", "dry_run", "alert", "placing")]
    return max(days) if days else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m laoer", description="라오어 무한매수법 TECL 봇 (토스증권 Open API)")
    ap.add_argument("-c", "--config", default="config.toml", help="설정 파일 경로 (기본: config.toml)")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run", help="상시 실행: 매 정규장 주문 → 마감 후 체결 알림")
    p.add_argument("--quiet", action="store_true", help="시작 알림을 보내지 않음 (절전 해제 시 재시작용)")
    p = sub.add_parser("live", help="실시간 호가 페이지만 띄움 (run 은 자동으로 같이 띄움)")
    p.add_argument("--port", type=int, help="포트 (기본: config [live] port, 8765)")
    sub.add_parser("plan", help="다음 정규장에 낼 주문을 계산만 해서 보여줌 (주문/상태 변경 없음)")
    p = sub.add_parser("order", help="다음(진행 중) 정규장 주문을 지금 바로 냄")
    p.add_argument("--force", action="store_true", help="이미 낸 날이어도 봇 주문을 취소하고 다시 냄")
    p = sub.add_parser("report", help="체결 결과를 지금 확인해 알림")
    p.add_argument("--date", help="미국 영업일 YYYY-MM-DD (기본: 가장 최근 주문일)")
    p = sub.add_parser("status", help="보유/T값/사이클 상태")
    p.add_argument("--notify", action="store_true", help="상태를 알림으로도 보냄")
    sub.add_parser("dashboard", help="모니터링 페이지 데이터를 지금 갱신")
    sub.add_parser("notify-test", help="디스코드/카톡 테스트 메시지")
    p = sub.add_parser("notify", help="설정된 알림 채널로 문구를 그대로 보냄 (예: 승인 필요)")
    p.add_argument("text", nargs="+", help="보낼 문구 (첫 줄이 제목, 여러 단어는 따옴표로 묶기)")
    p.add_argument("--level", choices=["info", "success", "warn", "error"], default="info")
    p = sub.add_parser("attrib", help="어제 SOXL vs TECL 차이 원인(비중 80%%까지 종목 기여도)을 보여주고 대시보드용으로 저장")
    p.add_argument("--notify", action="store_true", help="알림으로도 보냄")
    p = sub.add_parser("daytrade", help="미장 단타 봇 (TECL 봇과 별도 프로세스, 기본은 모의). 인자 없이 쓰면 상시 실행")
    p.add_argument("--status", action="store_true", help="상태만 보여줌 (주문 없음)")
    p.add_argument("--revert", action="store_true", help="주간 자기조정을 직전 설정으로 되돌림 (단타가 멈춘 상태에서만)")
    p.add_argument("--once", action="store_true", help="시작 정리 + 한 번 확인 + 상태 출력 후 종료 (모의 리허설용, dry_run = true 일 때만)")
    p.add_argument("--sell-all", action="store_true", help="단타 보유분만 걸린 주문을 취소하고 전부 시장가로 팜 (단타가 멈춘 상태에서. sell-stop-daytrade.cmd)")
    p.add_argument("--enabled-check", action="store_true", help=argparse.SUPPRESS)  # start.cmd 용: 켜져 있으면 0, 아니면 1
    p = sub.add_parser("krtrade", help="국장 단타 봇 (미장 단타·TECL 봇과 별도 프로세스, 기본은 모의). 인자 없이 쓰면 상시 실행")
    p.add_argument("--status", action="store_true", help="상태만 보여줌")
    p.add_argument("--once", action="store_true", help="한 번 확인 + 상태 출력 후 종료")
    p.add_argument("--enabled-check", action="store_true", help=argparse.SUPPRESS)  # start.cmd 용
    sub.add_parser("kakao-login", help="카카오 '나에게 보내기' 토큰 발급")
    sub.add_parser("market", help="'시장' 탭 선물 시세가 받아지는지 확인 (설정 불필요)")
    p = sub.add_parser("realized", help="봇 밖에서 판 종목의 실현 손익을 기록하고 보여줌")
    p.add_argument("--days", type=int, default=14, help="최근 며칠의 종료 주문을 볼지 (기본 14)")
    p.add_argument("--raw", action="store_true", help="기록하지 않고 종료된 주문을 그대로 나열 (토스 앱 주문이 목록에 나오는지 확인용)")
    sub.add_parser("tax", help="올해 해외주식 양도세 대략치를 계산해서 보여줌")
    args = ap.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass

    if args.cmd == "market":
        return cmd_market()

    try:
        cfg = load_config(args.config, require_toss=args.cmd not in ("notify", "notify-test", "kakao-login", "attrib"))
        if args.cmd in ("run", "live", "dashboard"):
            dashboard_mod.DT_CONFIG = Path(args.config)
    except ConfigError as e:
        print(f"설정 오류: {e}", file=sys.stderr)
        return 1 if getattr(args, "enabled_check", False) else 2
    if args.cmd == "daytrade" and args.enabled_check:  # start.cmd 가 단타도 켤지 묻는다 (로그·토스 호출 없음)
        on = cfg.daytrade is not None and cfg.daytrade.enabled and not cfg.daytrade_error
        return 0 if on else 1
    if args.cmd == "krtrade" and args.enabled_check:
        return 0 if cfg.krtrade is not None and cfg.krtrade.enabled and not cfg.krtrade_error else 1
    setup_logging(cfg.run.state_dir, args.verbose, {"daytrade": "daytrade.log", "krtrade": "krtrade.log"}.get(args.cmd, "bot.log"))

    if args.cmd == "krtrade":
        if cfg.krtrade_error:
            print(f"설정 오류: {cfg.krtrade_error}", file=sys.stderr)
            return 2
        return cmd_krtrade(cfg, args)

    if args.cmd == "daytrade":
        if getattr(cfg, "daytrade_error", None):
            print(f"설정 오류: {cfg.daytrade_error}", file=sys.stderr)
            return 2
        try:
            return cmd_daytrade(cfg, args)
        except TossError as e:
            print(f"토스증권 API 오류: {e}", file=sys.stderr)
            return 1

    if args.cmd == "kakao-login":
        return cmd_kakao_login(cfg)
    if args.cmd == "notify-test":
        notifier = build_notifier(cfg)
        notifier.send(Message("🔔 무매봇 알림 테스트", [f"{cfg.symbol} 봇 알림이 정상적으로 연결됐습니다."], "success"))
        return 0 if notifier.channels else 1

    if args.cmd == "attrib":
        from .attrib import Attrib, message, record, save
        day, a, moves, source = Attrib().fetch()
        save(cfg.run.state_dir / "attrib.json", record(day, a, moves, source))  # 대시보드 카드용 (다음 갱신 때 올라감)
        msg = message(day, a, moves, source)
        print(msg.text())
        if args.notify:
            build_notifier(cfg).send(msg)
        return 0

    if args.cmd == "notify":
        notifier = build_notifier(cfg, username=CLAUDE_NAME, avatar_url=CLAUDE_AVATAR)  # 웹훅 주소 같은 설정값은 출력하지 않는다
        lines = " ".join(args.text)[:1500].splitlines() or [""]
        notifier.send(Message(f"[{CLAUDE_NAME}] {lines[0]}", lines[1:], args.level))  # 봇 자동 알림과 구분(카톡은 이름을 못 바꿔 제목 머리말로)
        return 0 if notifier.channels else 1

    bot = build_bot(cfg)
    try:
        if args.cmd == "run":
            start_live(cfg, bot)
            bot.run_forever(quiet=args.quiet)
        elif args.cmd == "live":
            srv = start_live(cfg, bot, port=args.port or cfg.live.port or 8765, serve=False)
            if not srv:
                return 1
            print(f"실시간 호가 페이지: http://localhost:{srv.port}/  (Ctrl+C 로 종료)")
            try:
                srv.serve_forever()
            except KeyboardInterrupt:
                pass
        elif args.cmd == "plan":
            print(bot.preview().text())
        elif args.cmd == "status":
            msg = bot.status()
            print(msg.text())
            if args.notify:
                bot.notifier.send(msg)
        elif args.cmd == "order":
            s = bot.next_session()
            if not s:
                print("예정된 미국 정규장이 없습니다.")
                return 1
            if bot.clock() >= bot.cutoff_time(s):
                print(f"정규장 마감 {cfg.run.order_cutoff_minutes}분 전이 지나 주문하지 않습니다.")
                return 1
            prev = bot.state.days.get(s.date)
            if prev and not args.force:
                print(f"{s.date} 은 이미 처리됨 ({prev.get('status')}). 다시 내려면 --force")
                return 1
            print(json.dumps(bot.place(s, force=args.force), ensure_ascii=False, indent=1))
        elif args.cmd == "realized":
            return cmd_realized(bot, args.days, args.raw)
        elif args.cmd == "tax":
            return cmd_tax(bot)
        elif args.cmd == "dashboard":
            if not bot.dashboard:
                print("config.toml 의 [dashboard] github_token / password 를 먼저 채우세요.")
                return 1
            bot.dashboard.publish(bot, "manual")
            owner, repo = cfg.dashboard.repo.split("/", 1)
            print(f"갱신 완료 → https://{owner}.github.io/{repo}/")
        elif args.cmd == "report":
            date = args.date or latest_day(bot)
            if not date or date not in bot.state.days:
                print("리포트할 주문 기록이 없습니다.")
                return 1
            bot.report(date, final=True)
    except TossError as e:
        print(f"토스증권 API 오류: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
