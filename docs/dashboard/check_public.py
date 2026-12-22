"""잠금 안 푼 화면의 성적표·사무실 말풍선에 실전 줄이 안 나오는지 (가짜 표식으로만 확인). node 필요.
tests/ 가 아니라 여기 두는 이유: tests/ 가 바뀌면 서버 자동 배포가 봇을 재시작한다."""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

page = (Path(__file__).resolve().parents[2] / "index.html").read_text(encoding="utf-8")
block = re.search(r"  const LAB_NAME = .*?(?=\n  function renderOffice\(\))", page, re.S).group(0)

JS = r"""
const esc = s => String(s), md = d => d, sign = () => '', pct = (v, mul = 100) => v === null ? '–' : `${(v * mul).toFixed(2)}%`;
const DEMO = false, num = Number, kst = String; let password = null;
__BLOCK__
const assert = (ok, why) => { if (!ok) throw new Error(why); };
const gap = (symbol, r) => ({ symbol, r, date: '2000-01-03', basis: { entryMode: 'gap' } });
const row = (symbol, paper, pnl_r) => ({ kind: 'trade', paper, setup: 'gap', date: '2000-01-03', symbol, pnl_r });
const real = { paper: false, gapFollow: true, maxTrades: 1, entries: 7, pct: '98.76', trades: [gap('REALMARK', '9')], positions: [{ symbol: 'REALMARK' }], skipped: [{ symbol: 'REALMARK' }], watch: { items: [{ symbol: 'REALMARK' }] } };
const kr = { paper: true, journal: [row('PAPERONE', true, '1'), row('REALMARK', false, '9')] };

// 실전 장부: 성적표에 미장 줄이 없고, 사무실에는 종목·진입 수를 안 넘김
let rows = scoreRows(real, { paper: false, journal: kr.journal }, null, null);
assert(rows.length === 0, '실전 규칙이 성적표에 나옴');
const P = officeLog(real, null);
assert(!JSON.stringify(P).includes('REALMARK') && P.entries === 0 && !P.watch, '실전 기록이 사무실로 감');

// 잠긴 화면: 모의 줄만 세고 금액 없음
rows = scoreRows({ paper: true, gapFollow: true, pct: '1.00', trades: [gap('PAPERONE', '1')], labs: [{ name: 'retest', trades: 2, wins: 1, pct: '0.50' }] }, kr, null, null);
assert(rows.map(r => r.n).join() === '1,2,1', '건수: ' + rows.map(r => r.n));
const j = { ok: true, actions: [], nextOpen: '2000-01-04', gauge: { macro: { nextSignal: '2000-01-31', nextIn: 3, signalToday: false } }, slippage: { fills: 0 }, ranking: [{ name: 'A', ret: 0, dd: 0, dayRet: null }] };
const out = scoreHtml(rows, false) + JSON.stringify(officeRoles(j, '', rows, 0)) + JSON.stringify(officeRoles(null, '', [], 0));
assert(!/REALMARK|[$₩]|98\.76/.test(out), '공개 화면에 실전 표식·금액: ' + out);

// 잠금 해제: 모의 줄에만 금액
rows = scoreRows({ paper: true, gapFollow: true, trades: [] }, kr, { paper: true, budget: '100', trades: [{ pnl: '2', basis: { entryMode: 'gap' } }] },
  { budget: 1000, trades: [{ date: '2000-01-03', symbol: 'PAPERONE', pnl: 10 }, { date: '2000-01-03', symbol: 'REALMARK', pnl: 500 }] });
assert(rows[0].money === '+$2' && rows[0].pct === 2 && rows[1].money === '+₩10' && rows[1].pct === 1, JSON.stringify(rows));

// 추세·자산배분 반반: 잠겨 있으면 받아 둔 내용이 남아 있어도 카드·말풍선에 아무것도 안 나옴
const at = h => new Date(Date.now() + h * 36e5).toISOString(), order = { symbol: 'REALMARK', side: 'buy', qty: 98.76 };
const mine = { at: at(0), started: true, signalDay: '2000-01-03', openAt: at(1), closeAt: at(2), staleAfter: at(3), sheet: 'REALMARK', ban: '', warn: [], orders: [order], nextSignal: '2000-01-31', nextIn: 3, fills: 0, lastFill: null, sleeves: [{ cash: 1, cashWeight: 1, rows: [] }] };
comboFull = mine;
assert(comboHtml(comboNow(), '', Date.now()) === '' && JSON.stringify(comboRoles(comboNow(), Date.now())) === '{}', '잠긴 화면에 반반 정보가 나옴');
password = 'x';
assert(comboHtml(comboNow(), '', Date.now()).includes('REALMARK') && comboRoles(comboNow(), 0)[8], '잠금을 풀어도 반반 카드가 안 나옴');

// 오늘 할 일: 오래됐거나 확인할 것이 있으면 주문을 보여 주지 않음
const today = x => comboToday({ ...mine, ...x }, Date.now());
assert(!today({}).stop && today({}).text.includes('살 것') && today({ orders: [] }).text === '오늘 할 일 없음', '오늘 할 일');
assert(today({ openAt: at(-1) }).stop && today({ openAt: at(-1) }).text.includes('다시 내지 말고'), '개장 뒤 두 번 주문 막기');
assert(comboHtml(mine, '', Date.now()).includes('확인 전 주문 금지'), '알림 확인 안내');
for (const t of [today({ at: at(-1) }), today({ staleAfter: at(-1) }), today({ closeAt: at(-1) }), today({ ban: 'x' }), today({ warn: ['x'] }), today({ sheet: null })]) assert(t.stop && !t.text.includes('살 것'), '막아야 할 주문: ' + t.text);
console.log('ok');
""".replace("__BLOCK__", block)

with tempfile.TemporaryDirectory() as d:
    f = Path(d) / "t.js"
    f.write_text(JS, encoding="utf-8")
    sys.exit(subprocess.run(["node", str(f)], timeout=60).returncode)
