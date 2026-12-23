"""모의 리그 선수가 지금 든 종목과 종목별 수익률(%)을 올린다 (순위표를 누르면 펼쳐지는 칸). 장부는 읽기만, 주문 기능 없음.

py -3 -B docs/dashboard/holdings.py     (예약 dashboard-cards: 10분마다)

수익률 = 장부 마지막 날 종가 / 평균 매수가(가상 체결가, 수수료·배당 제외) - 1. 공개분은 종목과 % 뿐이고 주수·종가는 암호문(secret).
순위표의 가상 평가액이 잠금 해제한 화면에만 나와서 같은 범위로 맞춘 것.
분할처럼 체결 기록과 보유 주수가 안 맞으면 None(자료 없음)."""
import datetime as dt
import json
import sys

from maxfee import publish
from monthly import LEAGUE, ro

BRANCH, FILE = "holdings-data", "holdings.json"


def holdings(db):
    last = db.execute("SELECT value FROM meta WHERE key='last_day'").fetchone()[0]
    books = {}      # (선수, 칸, 종목) -> [주수, 평균 매수가]
    for player, sleeve, symbol, side, n, price in db.execute(
            "SELECT player, sleeve, symbol, side, filled_qty, neutral FROM orders WHERE filled_qty>0 AND fill_date<=? ORDER BY fill_date, side<>'sell', id", (last,)):
        b = books.setdefault((player, sleeve, symbol), [0, 0.0])
        if side == "buy":
            b[1] = (b[0] * b[1] + n * price) / (b[0] + n)
            b[0] += n
        else:
            b[0] -= n
    out, secret = {}, {}
    for player, equity, detail in db.execute("SELECT player, equity, detail FROM equity WHERE date=?", (last,)).fetchall():
        d, rows = json.loads(detail), []
        for symbol, qty in d["pos"].items():
            if not qty:
                continue
            mine = [b for (p, _, s), b in books.items() if p == player and s == symbol and b[0] > 0]
            ret, close = None, d["weight"][symbol] * equity / qty if symbol in d["weight"] else None
            if sum(b[0] for b in mine) == qty and close is not None:
                ret = round(close / (sum(b[0] * b[1] for b in mine) / qty) - 1, 6)
            rows.append(dict(symbol=symbol, ret=ret))
            secret.setdefault(player, {})[symbol] = dict(qty=qty, price=None if close is None else round(close, 4))
        out[player] = sorted(rows, key=lambda r: -d["weight"].get(r["symbol"], 0))
    return dict(date=last, players=out), secret


def pack(lg, now, password, encrypt):
    with ro(lg / "paper_league" / "paper_league.db") as db:
        doc, secret = holdings(db)
    box = encrypt(password, json.dumps(secret, allow_nan=False).encode("utf-8").ljust(4096))
    return json.dumps(dict(at=now.isoformat(timespec="seconds"), **doc, secret=box), ensure_ascii=False, allow_nan=False).encode("utf-8")


if __name__ == "__main__":
    sys.exit(publish(BRANCH, FILE, lambda now, pw, enc: pack(LEAGUE, now, pw, enc), dt.datetime.now(dt.timezone.utc)))
