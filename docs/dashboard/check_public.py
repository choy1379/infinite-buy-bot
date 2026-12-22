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
console.log('ok');
""".replace("__BLOCK__", block)

with tempfile.TemporaryDirectory() as d:
    f = Path(d) / "t.js"
    f.write_text(JS, encoding="utf-8")
    sys.exit(subprocess.run(["node", str(f)], timeout=60).returncode)
