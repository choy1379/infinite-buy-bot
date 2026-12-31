"""잠금 안 푼 화면의 성적표·사무실 말풍선에 실전 줄이 안 나오는지 (가짜 표식으로만 확인). node 필요.
tests/ 가 아니라 여기 두는 이유: tests/ 가 바뀌면 서버 자동 배포가 봇을 재시작한다."""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

page = (Path(__file__).resolve().parents[2] / "index.html").read_text(encoding="utf-8")
btc_chart = re.search(r"\n  const BC_URL = .*?(?=\n  function bcShow)", page, re.S).group(0)
block = re.search(r"  const LAB_NAME = .*?(?=\n  function renderOffice\(\))", page, re.S).group(0) + re.search(r"\n  let mon = null.*?(?=\n  function renderMonth\(\))", page, re.S).group(0) + re.search(r"\n  let maxfee = null.*?(?=\n  async function loadMaxfee)", page, re.S).group(0) + re.search(r"\n  let krMac = null.*?(?=\n  async function loadKrlab)", page, re.S).group(0) + re.search(r"\n  let kw = null.*?(?=\n  async function loadKw)", page, re.S).group(0) + re.search(r"\n  let lgHold = null.*?(?=\n  function leagueHtml)", page, re.S).group(0) + re.search(r"\n  function renderLeague\(\).*?(?=\n  async function loadHold)", page, re.S).group(0)

JS = r"""
const openAttr = () => ""; const esc = s => String(s), md = d => d, sign = () => '', pct = (v, mul = 100) => v === null ? '–' : `${(v * mul).toFixed(2)}%`;
const DEMO = false, num = Number, kst = t => String(t).slice(0, 10), usd = v => (v < 0 ? '-$' : '$') + Math.abs(v).toFixed(2); let password = null;
__BLOCK__
const assert = (ok, why) => { if (!ok) throw new Error(why); };
const gap = (symbol, r) => ({ symbol, r, date: '2000-01-03', basis: { entryMode: 'gap' } });
const row = (symbol, paper, pnl_r) => ({ kind: 'trade', paper, setup: 'gap', date: '2000-01-03', symbol, pnl_r });
const real = { paper: false, gapFollow: true, maxTrades: 1, entries: 7, pct: '98.76', trades: [gap('REALMARK', '9')], positions: [{ symbol: 'REALMARK' }], skipped: [{ symbol: 'REALMARK' }], watch: { items: [{ symbol: 'REALMARK' }] } };
const kr = { paper: true, journal: [row('PAPERONE', true, '1'), row('REALMARK', false, '9')] };

// 실전 장부: 성적표에 미장 줄이 없고, 사무실에는 종목·진입 수를 안 넘김
let rows = scoreRows(real, { paper: false, journal: kr.journal });
assert(rows.length === 0, '실전 규칙이 성적표에 나옴');
const P = officeLog(real, null);
assert(!JSON.stringify(P).includes('REALMARK') && P.entries === 0 && !P.watch, '실전 기록이 사무실로 감');

// 잠긴 화면: 모의 줄만 세고 금액 없음
rows = scoreRows({ paper: true, gapFollow: true, pct: '1.00', trades: [gap('PAPERONE', '1')], labs: [{ name: 'retest', trades: 2, wins: 1, pct: '0.50' }] }, kr);
assert(rows.map(r => r.n).join() === '1,2,1', '건수: ' + rows.map(r => r.n));
const j = { ok: true, actions: [], nextOpen: '2000-01-04', gauge: { macro: { nextSignal: '2000-01-31', nextIn: 3, signalToday: false } }, slippage: { fills: 0 }, ranking: [{ name: 'A', ret: 0, dd: 0, dayRet: null }] };
const out = JSON.stringify(rows) + JSON.stringify(officeRoles(j, '', rows, 0)) + JSON.stringify(officeRoles(null, '', [], 0));
assert(!/REALMARK|[$₩]|98\.76/.test(out), '공개 화면에 실전 표식·금액: ' + out);

// 추세·자산배분 반반: 잠겨 있으면 받아 둔 내용이 남아 있어도 카드·말풍선에 아무것도 안 나옴
const at = h => new Date(Date.now() + h * 36e5).toISOString(), order = { symbol: 'REALMARK', side: 'buy', qty: 98.76 };
const mine = { at: at(0), started: true, signalDay: '2000-01-03', openAt: at(1), closeAt: at(2), staleAfter: at(3), sheet: 'REALMARK', ban: '', warn: [], orders: [order], nextSignal: '2000-01-31', nextIn: 3, fills: 0, lastFill: null, sleeves: [{ cash: 1, cashWeight: 1, rows: [] }] };
comboFull = mine;
assert(comboHtml(comboNow(), '', Date.now()) === '' && JSON.stringify(comboRoles(comboNow(), Date.now())) === '{}', '잠긴 화면에 반반 정보가 나옴');
password = 'x';
assert(comboHtml(comboNow(), '', Date.now()).includes('REALMARK') && comboRoles(comboNow(), 0)[8], '잠금을 풀어도 반반 카드가 안 나옴');

// 반반 카드 손익: 두 칸이 같이 든 종목은 주수대로 나누고, 토스 주수가 장부와 다르면 손익을 안 냄
const two = { sleeves: [{ rows: [{ symbol: 'A', qty: 1 }] }, { rows: [{ symbol: 'A', qty: 3 }] }] }, toss = { symbol: 'A', qty: '4', value: '400', pl: '-8', purchase: '408', plRate: '-0.02', dayRate: '0.01' };
assert(comboHold(two.sleeves[1].rows[0], two, [toss]).value === 300 && comboHold(two.sleeves[1].rows[0], two, [toss]).pl === -6, '반반 손익 나누기');
assert(comboHold(two.sleeves[0].rows[0], two, [{ ...toss, qty: '5' }]) === null && comboHold(two.sleeves[0].rows[0], two, []) === null, '주수가 다른데 손익을 냄');

// 오늘 할 일: 오래됐거나 확인할 것이 있으면 주문을 보여 주지 않음
const today = x => comboToday({ ...mine, ...x }, Date.now());
assert(!today({}).stop && today({}).text.includes('살 것') && today({ orders: [] }).text === '오늘 할 일 없음', '오늘 할 일');
assert(today({ openAt: at(-1) }).stop && today({ openAt: at(-1) }).text.includes('다시 내지 말고'), '개장 뒤 두 번 주문 막기');
assert(comboHtml(mine, '', Date.now()).includes('확인 전 주문 금지'), '알림 확인 안내');
for (const t of [today({ at: at(-1) }), today({ staleAfter: at(-1) }), today({ closeAt: at(-1) }), today({ ban: 'x' }), today({ warn: ['x'] }), today({ sheet: null })]) assert(t.stop && !t.text.includes('살 것'), '막아야 할 주문: ' + t.text);

// 월말 결산: 공개분에는 금액·실제 반반이 없고, 잠금을 푼 원본에만 나옴 (공개분에 뭐가 들어가는지는 test_monthly.py)
const part = (n, money) => ({ n, miss: 2, pct: .01 * n, mdd: .02, cost: .001, ...(money ? { pnl: 777, fee: 77 } : {}) });
const rec = (month, n, money) => ({ month, end: month + '-28', rows: [{ id: 'us', group: '미장', name: '갭', hold: 1, verdict: '계속 보기', month: part(n, money), total: part(n + 5, money) }],
  ...(money ? { combo: { month: { start: 'a', end: 'b', real: .0777, mock: .01, usd: 777 }, total: null } } : {}) });
const doc = money => ({ at: at(0), rule: '기준 한 줄', fail: null, trial: null, months: [rec('2026-12', 3, money), rec('2027-01', 4, money)] });
const shut = monthHtml(doc(false), '', '', 'month') + monthHtml(doc(false), '', '2026-12', 'total');
assert(!/[$₩]|777|7\.77|실제|실전 장부/.test(shut), '잠긴 결산에 금액·실제 정보: ' + shut);
assert(shut.includes('4번') && shut.includes('전달 3번') && shut.includes('8번') && shut.includes('기록 없음 2일') && shut.includes('안 판 것 1건') && shut.includes('기준 한 줄'), '결산 칸: ' + shut);
const free = monthHtml(doc(true), '', '2027-01', 'month');
assert(free.includes('+$777') && free.includes('7.77%'), '잠금을 풀어도 금액·실제 비교가 안 나옴');
assert(monthHtml({ ...doc(false), months: [], trial: rec('2026-12', 3) }, '', '', 'month').includes('[시험] 월말 결산') && !shut.includes('[시험]'), '시험 표시');
const day = (s, x) => monthAlert({ ...doc(false), ...x }, '', Date.parse(s + '+09:00'));
assert(!day('2027-02-01T10:00') && day('2027-02-01T10:40', { months: [rec('2026-12', 3)] }).includes('2027년 1월') && !day('2027-02-28T23:00') && day('2027-03-01T11:00'), '안 나온 결산 알아채기');
assert(!day('2026-12-31T23:00', { months: [], trial: rec('2026-12', 3) }) && day('2027-02-01T09:00', { fail: { month: '2027-01', at: 'x' } }).includes('실패'), '실패 표시');
// MAX 구독료 벌기: 잠긴 화면엔 금액이 없고, 다시 잠그면 풀어 둔 값도 안 남음
const box = {}; var el = () => box; var decrypt = () => new Promise(() => {});
maxfee = { at: at(0), error: null, n: 2, win: 1, loss: 1, bad: 0, secret: { mac: 'm' }, soxs: { n: 1, win: 0, loss: 1, bad: 0 }, today: { day: '2000-01-03', skip: false, slot: 'buy', drop: -4.5, fail: false, check: '23:29', soxs: '23:31', again: '00:50', soxl: '01:00' }, dip: { n: 1, win: 1, loss: 0 }, dipLive: true, dipSoxx: { at: '2000-01-04 05:55', pct: -2.22, fail: false } };
password = 'x'; maxMac = 'm'; maxFull = { pnl: 777, worst: -555, noWorst: 0, soxsPnl: -333, pot: 999, today: { deal: { sym: 'SOXL', state: 'held', qty: 88, buy: '$66.60', at: '01:00' } }, dip: { pnl: 444, held: [{ day: '2000-01-03', qty: 66, due: '2000-01-10', left: false }] } };
renderMaxfee();
assert(box.innerHTML.includes('+$777.00') && box.innerHTML.includes('-$555.00') && box.innerHTML.includes('$999') && box.innerHTML.includes('-$333.00') && box.innerHTML.includes('88주') && box.innerHTML.includes('2/30번') && box.innerHTML.includes('SOXL 66주') && box.innerHTML.includes('+$444.00') && box.innerHTML.includes('01/10에 팜'), '잠금을 풀어도 금액이 안 나옴: ' + box.innerHTML);
password = null; renderMaxfee();
assert(box.innerHTML.includes('켜짐</span>') && box.innerHTML.includes('-2.22%') && box.innerHTML.includes('01/04 05:55'), '잠긴 화면에 켜짐·SOXX 가 안 나옴: ' + box.innerHTML);
assert(maxFull === null && !/[$]|777|555|999|333|88|444|66주|보유 중 ·/.test(box.innerHTML) && box.innerHTML.includes('1번 끝남') && box.innerHTML.includes('1승 1패') && box.innerHTML.includes('SOXL 사는 칸 안') && box.innerHTML.includes('규칙 자세히'), '잠긴 화면에 금액: ' + box.innerHTML);
const gauge = (drop, x) => maxfeeGauge({ drop, slot: 'open', again: '00:50', ...x }).replace(/<[^>]*>/g, ' ');
assert(['확인 때 -1.09%', 'SOXL 삼', 'SOXS 삼', 'SOXL 칸까지 2.91%', '00:50에 다시'].every(t => gauge(-1.09).includes(t)) && gauge(-4).includes('SOXL 사는 칸 안') && gauge(-7).includes('안 사요') && gauge(4).includes('SOXS 사는 칸 안'), '남은 거리: ' + gauge(-1.09));
assert([{ late: true }, { past: true }, { fail: true }, { slot: 'buy' }].every(x => gauge(-1.09, x).includes('지난 확인 값') && !/더 내려야|다시 확인/.test(gauge(-1.09, x))), '살 때가 지난 값');
const broken = maxfeeHtml({ at: at(0), error: '기록 파일이 없음', n: null, win: null, loss: null, bad: null }, null, '', Date.now());
assert(broken.includes('기록 파일이 없음') && !broken.includes('0/30') && maxfeeHtml({ ...maxfee, bad: 2 }, null, '', Date.now()).includes('못 읽은 줄 2개'), '못 읽음 표시');
password = 'x'; maxMac = 'm'; maxFull = { pnl: 777, worst: -555 }; maxfee = { at: at(0), error: '기록 파일이 없음', n: null, win: null, loss: null, bad: null };
renderMaxfee();
assert(!/777|555/.test(box.innerHTML) && box.innerHTML.includes('기록 파일이 없음'), '못 읽었는데 예전 금액이 남음: ' + box.innerHTML);
// 국장 급등주 감시 종목: 잠긴 화면에는 카드 자체가 없고, 다시 잠그면 받아 둔 목록도 지움
var loadKw = () => {}, ago = () => '방금';
password = 'x'; kw = { day: '2000-01-03', at: 946900000, on: ['비밀전자'], off: ['비밀화학'], rows: [{ name: '비밀전자', price: 10500, high: 10000, why: ['09:40', 'VOLUME_LOW'] }] }; renderKw();
assert(box.innerHTML.includes('비밀전자') && box.innerHTML.includes('비밀화학') && box.innerHTML.includes('마지막 기록'), '잠금을 풀어도 감시 종목이 안 나옴: ' + box.innerHTML);
assert(box.innerHTML.includes('너무 올라감') && box.innerHTML.includes('거래량 모자람'), '돌파 표시: ' + box.innerHTML);
password = null; renderKw();
assert(box.innerHTML === '' && kw === null, '잠긴 화면에 감시 종목: ' + box.innerHTML);
{ const t = (hm, ago) => { const got = Date.parse(`2027-01-04T${hm}:00+09:00`); return kwHtml({ day: '2027-01-04', at: got / 1000 - ago, got, on: [], off: [] }, false, got + 36e5, true); };
  const at = Date.parse('2027-01-04T09:50:00+09:00'), R = (name, price, why) => ({ name, price, high: 10000, why });
  const h = kwHtml({ day: '2027-01-04', at: at / 1000, got: at, on: [], off: [], rows: [R('많이오름', 10500), R('끝난것', 10100, ['09:30', 'CHASE']), R('아래', 9800), R('칸안', 10100), R('더아래', 9000, ['09:40', 'VOLUME_LOW'])] }, false, at);
  const pos = ['칸안', '아래', '더아래', '많이오름', '끝난것'].map(n => h.indexOf(`<b>${n}</b>`));
  assert(pos.every((v, i) => v > 0 && (!i || v > pos[i - 1])) && h.includes('오늘은 끝') && h.includes('거래량 모자람 (09:40)') && !h.includes('더 안 삽니다') && kwHtml({ day: '2027-01-04', at: at / 1000, on: [], off: [], rows: [] }, false, at + 36e5, true).includes('더 안 삽니다'), '살 순서·조건: ' + h);
  const view = (hm, rows) => { const n = Date.parse(`2027-01-04T${hm}:00+09:00`); return kwHtml({ day: '2027-01-04', at: n / 1000, got: n, on: [], off: [], rows }, false, n, true); };
  const two = [{ ...R('주문함', 10100), ordered: true }, R('아래둘', 9000), R('칸안둘', 10100)], v = view('09:40', two);
  assert(v.indexOf('칸안둘') < v.indexOf('아래둘') && v.indexOf('아래둘') < v.indexOf('주문함') && v.includes('이미 주문함') && v.split('살 수 있는 칸').length === 2, '주문한 종목은 맨 아래: ' + v);
  assert(!view('09:20', two).includes('살 수 있는 칸') && view('10:05', two).includes('신호 뒤 15분까지') && !view('10:05', two).includes('살 수 있는 칸'), '시간대 표시');
  assert(t('09:30', 600).includes('멈췄어요') && !t('09:30', 30).includes('멈췄어요') && !t('16:00', 600).includes('멈췄어요'), '실전봇 멈춤 경고'); }
// 새 칸: 비교표·시간외 산 것은 잠그면 금액·종목이 없고, 급등주는 꺼짐·모름을 실전이라 안 함, 옛 자료도 그려짐
{ const c = { since: '11/2', until: '12/28', rows: [{ name: '예시', n: 10, win: 8 }] }, h = { pre: { pnl: 4321, held: [{ day: '2027-01-04', sym: 'SOXL', qty: 987, state: 'held' }], last: null } };
  const e = { live: false, pre: null, aft: null, score: { pre: { n: 1, win: 1, loss: 0 }, aft: { n: 0, win: 0, loss: 0 } } };
  password = null;
  const shut = cmpHtml(c, null) + extHtml(e, null, '2027-01-04') + krLiveHtml({ krLive: true, krFirst: '2027-01-05' }, null, Date.parse('2027-01-01T00:00:00Z'));
  assert(shut.includes('8/10') && shut.includes('가정 값') && shut.includes('잠금 해제') && !/[$]|4321|987|SOXL 987|원화 [0-9]/.test(shut), '잠긴 새 칸: ' + shut);
  const open = cmpHtml(c, [[111, null, -22]]) + extHtml(e, { ext: h }, '2027-01-04') + krLiveHtml({ krLive: true, krFirst: '2027-01-05' }, { krw: { v: 12345, at: '1/1' } }, Date.parse('2027-01-01T00:00:00Z'));
  assert(['+$111', '-$22', '987주', '+$4,321.00', '12,345원', '첫 거래 예정'].every(x => open.includes(x)), '푼 새 칸: ' + open);
  assert(!krLiveHtml({ krLive: true, krFirst: '2027-01-05' }, { krw: { v: 12345, at: '1/1' } }, Date.parse('2027-01-09T00:00:00Z')).includes('12,345') && krLiveHtml({ krLive: false }, null, 0) === '' && cmpHtml(undefined, null) === '', '지난 메모·옛 자료');
  assert(extHtml(undefined, null, '') && extHtml({ live: true, pre: null, aft: null }, null, '').includes('확인 못 함'), '옛 시간외 자료');
  const got = Date.parse('2027-01-04T09:40:00+09:00'), k = live => kwHtml({ day: '2027-01-04', at: got / 1000 - 600, got, on: [], off: [], rows: [{ name: '칸안', price: 10100, high: 10000 }] }, false, got, live);
  assert(k(false).includes('꺼짐') && !/>실전<|지금 매수 시간|살 수 있는 칸|멈췄어요/.test(k(false)) && k(null).includes('확인 못 함') && !/>실전<|지금 매수 시간|살 수 있는 칸/.test(k(null)) && k(true).includes('>실전<'), '급등주 꺼짐: ' + k(false)); }
// 국장 실전: 잠긴 화면의 국장 기록에는 보유·진입·거래가 없음
data = { krtradeLog: { paper: false, entries: 7, positions: [{ symbol: 'REALMARK' }], closed: [{ symbol: 'REALMARK' }], skipped: [], journal: [{ kind: 'trade', paper: false, symbol: 'REALMARK' }], gap: { gapPct: '2', symbol: 'REALMARK', side: 'long' } } };
assert(!JSON.stringify(krView(null)).includes('REALMARK') && krView(null).entries === 0 && krView({}).positions.length === 1 && data.krtradeLog.entries === 7, '잠긴 국장 실전: ' + JSON.stringify(krView(null)));
data = { krtradeLog: { paper: true, journal: [] } };
assert(krView({ log: { journal: [1] } }).journal.length === 1 && data.krtradeLog.journal.length === 0, '풀면 암호문의 실전 기록을 덮어씀');
data = null;
// 국장 모의 실험실: 잠긴 화면엔 체결가·평단가·수량·원이 없고, 다시 잠그면 안 남음. 성적표에 두 규칙 줄
var data = null;
krlab = { at: new Date().toISOString(), secret: { mac: 'k' }, rules: [{ name: 'krlev', error: null, n: 1, wins: 1, losses: 0, pct: 1.5, day: { date: '2000-01-03', gapPct: '0.55', reason: '갭 +0.55% < ±1.5%, 안 삼' }, hold: 0, seen: new Date().toISOString(), warn: { n: 3, limit: 2, error: 1, last: '09:12' }, deals: [{ date: '2000-01-03', symbol: '233740', open: false, pct: 1.23 }] }, { name: 'krgap1', error: '못 읽음' }] };
password = 'x'; krMac = 'k'; krlabFull = { krlev: { pnl: 7777, deals: [{ fill: 8881, avg: 8882, qty: 777, pnl: 7777, sell: 8883, at: '2000-01-03 09:01' }] } };
renderKrlab();
assert(['8,881원', '8,883원', '777주', '09:01', '1.23%', '모의'].every(t => box.innerHTML.includes(t)), '잠금을 풀어도 체결 정보가 안 나옴: ' + box.innerHTML);
assert(scoreRows(null, null).some(r => r.n === 1 && r.wins === 1), '사무실 건수');
password = null; renderKrlab();
assert(krlabFull === null && !/888|777|₩|09:01|에 삼|→/.test(box.innerHTML), '잠긴 화면에 체결 정보: ' + box.innerHTML);
assert(box.innerHTML.includes('233740') && box.innerHTML.includes('1.23%') && box.innerHTML.includes('잠금 해제') && box.innerHTML.includes('오류 1번, 경고 2번 (시세 호출 한도 2번), 마지막 09:12'), '잠긴 카드: ' + box.innerHTML);
krlab.rules[0].deals = [];
const krDay = d => krlabHtml(krlab, null, '', Date.parse(d + 'T10:00:00+09:00'));
assert(krDay('2000-01-03').includes('안 샀어요') && krDay('2000-01-03').includes('갭 +0.55% (±1.5% 넘어야 삼)'), '안 산 이유');
assert(krDay('2000-01-04').includes('판단 기록이 아직 없') && !krDay('2000-01-04').includes('안 샀어요'), '판단 전·휴장 표시');
assert(krDay('2000-01-03').includes('갭 1%부터: 못 읽음'), '다른 규칙 오류 표시');
krlab.rules[0].seen = new Date(Date.now() - 36e5).toISOString();
assert(krDay('2000-01-03').includes('꺼졌는지 확인'), '멈춘 봇 표시');
krlab.rules = [{ ...krlab.rules[0], name: 'kr' }];
assert(!scoreRows(null, null).length, '갭 봇은 건수에 두 번 안 셈');
// 미장 모의 봇: 잠그면 종목도 없음. 뉴욕 날짜로 '오늘', 갭 봇이 실전이면 그 줄은 뺌
const usAt = '2000-01-04T07:00:00+09:00', usR = (name, x) => ({ name, error: null, n: 0, wins: 0, losses: 0, pct: null, hold: 0, seen: '2000-01-03T18:00:00Z', warn: { n: 0, limit: 0, error: 0, last: null }, day: { date: '2000-01-03', reason: '갭 -0.42% (기준 ±2% 미만)' }, deals: [], ...x });
const usM = { at: usAt, rules: [], us: [usR('us'), usR('lasthour', { n: 1, wins: 1, pct: 0.1, deals: [{ date: '2000-01-04', day: '2000-01-03', open: false, pct: 0.76 }] }), usR('regime', { seen: '2000-01-03T15:00:00Z' })] };
const usS = { lasthour: { base: 7200, pnl: 6.99, deals: [{ symbol: 'USMARK', fill: 27.14, qty: 34, pnl: 6.99, sell: 27.4, at: '2000-01-04 05:00' }] } }, usH = s => krlabHtml(usM, s, '', Date.parse(usAt), true);
assert(['미장 모의 봇', 'USMARK', '$27.14', '$27.40', '34주', '05:00에 삼', '+$6.99', '1/30건', '1번 삼', '0/30건', '안 샀어요', '손익은 수수료 뺀 뒤', '시작 $7200.00', '지금 $7206.99'].every(t => usH(usS).includes(t)), '미장 펼친 칸: ' + usH(usS));
assert(!/USMARK|[$]|34주|05:00|시작 /.test(usH(null)) && usH(null).includes('0.76%') && usH(null).includes('잠금 해제하면'), '잠긴 미장 카드: ' + usH(null));
assert((usH(null).match(/꺼졌는지 확인/g) || []).length === 1 && usH(null).includes('장 상태 따라: '), '멈춘 미장 봇만 표시');
krAlive = { kr: 3, krlev: 600 };
const mark = (t, n = 'kr') => krAliveMark(n, Date.parse(t + '+09:00'));
assert(['2027-01-04T09:00:00', '2027-01-04T15:29:00'].every(t => mark(t).includes('작동 중 · 3초 전')), '장중 표시');
assert(['2027-01-04T08:59:00', '2027-01-04T15:30:00', '2027-01-09T11:00:00', '2027-01-10T11:00:00'].every(t => mark(t).includes('장 마감 · 대기 중')), '장 밖 표시');
assert(mark('2027-01-09T11:00:00', 'krlev').includes('멈춤 · 10분 전'), '장 밖에도 멈춘 봇은 멈춤'); krAlive = null;
const upd = a => krlabHtml({ ...usM, us: usM.us.map(x => ({ ...x, alive: x.name !== a })) }, null, '', Date.parse(usAt), true);
assert(!upd('').includes('꺼졌는지 확인') && (upd('lasthour').match(/꺼졌는지 확인/g) || []).length === 1 && upd('lasthour').includes('마지막 1시간: '), '켜져 있으면 오래 조용해도 안 띄우고, 꺼진 봇만 띄움');
data = { daytradeLog: { paper: false } }; assert(!usH(null).includes('data-p="us"'), '실전인데 모의 줄이 남음'); data = null;
assert(krlabHtml({ at: usAt, rules: [] }, null, '', 0, true).includes('아직 올라온 기록이 없'), '옛 자료');
// 4자산 카드 한 줄: 팔 것·살 것, 그대로, 신호 당일, UUP 차단
const mn = (held, ifToday, st, sig) => macroNext({ held: Object.fromEntries(held.map(a => [a, .5])), ifToday, nextSignal: '2000-01-31', signalToday: !!sig }, st).replace(/<[^>]*>/g, ' ').replace(/ +/g, ' ').trim();
for (const [got, want] of [[mn(['UUP', 'TLT'], ['UUP']), 'TLT 팔고 SGOV 사요'], [mn(['UUP', 'TLT'], ['UUP', 'QQQ']), 'TLT 팔고 QQQ 사요'], [mn(['UUP', 'TLT'], ['TLT', 'UUP']), '그대로예요'], [mn(['UUP'], ['UUP', 'TLT']), 'TLT 사요'], [mn([], []), '지금 보유: SGOV'],
  [mn(['GLD', 'TLT'], ['QQQ']), 'GLD + TLT 팔고 QQQ + SGOV 사요'], [mn(['TLT'], ['UUP', 'TLT'], '차단'), '그대로예요'], [mn(['UUP'], ['UUP'], '정상', 1), '다음 개장부터 UUP']]) assert(got.includes(want), '4자산 한 줄: ' + got + ' / ' + want);
// 4자산 카드: 전날보다 변한 점수·순위. 옛 브리핑(prev 없음)이면 빈칸
const mv = { rank: ['UUP', 'QQQ', 'TLT'], scores: { UUP: .027, QQQ: -.0162, TLT: -.0186 }, prev: { UUP: .02702, QQQ: -.021, TLT: -.015 } };
assert(macroMove(mv, 'QQQ').rank.includes('▲1') && macroMove(mv, 'QQQ').score.includes('+0.5%p') && macroMove(mv, 'TLT').rank.includes('▼1') && macroMove(mv, 'TLT').score.includes('-0.4%p'), '4자산 변화');
assert(macroMove(mv, 'UUP').rank === '' && macroMove(mv, 'UUP').score.includes('그대로') && macroMove({ ...mv, prev: undefined }, 'UUP').score === '', '4자산 그대로·옛 자료');
// 순위표 보유 칸: 값이 없으면 0 이 아니라 '자료 없음'
const held = { date: '2000-01-03', players: { p: [{ symbol: 'AAA', ret: .0123 }, { symbol: 'BBB', ret: null }], q: [] } };
assert(holdHtml(held, 'p', '2000-01-03').includes('1.23%') && holdHtml(held, 'p', '2000-01-03').includes('자료 없음') && !holdHtml(held, 'p', '2000-01-03').includes('0.00%'), '보유 칸');
assert(holdHtml(held, 'q', '2000-01-03').includes('지금 든 종목이 없어요') && holdHtml(null, 'p', '2000-01-03').includes('자료 없음') && !holdHtml(held, 'p', '2000-01-03').includes('$'), '빈 보유 칸');
const heldFull = { p: { AAA: { qty: 1234, price: 56.78 }, BBB: { qty: 7, price: null } } }, openHold = holdHtml(held, 'p', '2000-01-03', heldFull);
assert(['1,234주', '$56.78', '$70,066.52', '1.23%', '자료 없음', '실시간 아님'].every(t => openHold.includes(t)) && !openHold.includes('$0'), '잠금을 푼 보유 칸: ' + openHold);
// 달러 손익: 100주 x $101.59, +1.59% 면 산 금액 $10,000 -> +$159. 주수·종가가 없으면 0 달러가 아니라 '자료 없음'
const gainOf = (ret, f) => holdHtml({ date: '2000-01-03', players: { p: [{ symbol: 'AAA', ret }] } }, 'p', '2000-01-03', { p: { AAA: f } });
assert(/>[+][$]159[.]00</.test(gainOf(.0159, { qty: 100, price: 101.59 })) && />-[$]200[.]00</.test(gainOf(-.02, { qty: 100, price: 98 })) && gainOf(.01, { qty: 1, price: 1 }).includes('아직 안 판'), '달러 손익');
assert([[.01, { qty: 5, price: null }], [.01, { qty: null, price: 9 }], [.01, undefined], [null, { qty: 5, price: 9 }]].every(([r, f]) => gainOf(r, f).includes('자료 없음') && !/[$]0[.]00|NaN|[+-][$]/.test(gainOf(r, f))), '달러 손익 자료 없음');
// 누적 칸: 총액 $7,296, +1.3333% 면 시작 $7,200 -> +$96. 잠겨 있으면 달러가 없고, 값이 없으면 0 달러가 아니라 '자료 없음'
assert(lgTotal(.013333, { equity: 7296 }) === '<small>+$96</small><small>$7,296</small>' && lgTotal(-.05, { equity: 6840 }).includes('>-$360<') && lgTotal(.01, null) === '', '누적 달러 손익');
assert([lgTotal(null, { equity: 7296 }), lgTotal(.01, {}), lgTotal(.01, { equity: null })].every(t => t.includes('자료 없음') && !/[$]0|NaN|[+-][$]/.test(t)), '누적 달러 손익 자료 없음');
// 잠금 풀기 -> 다시 잠그기: 주수·금액이 안 남고, 실제 반반 보유는 어느 쪽에도 안 나옴
renderCombo = renderOffice = renderMonth = renderMinutes = lgPlay = () => {}; leaguePage = () => holdHtml(lgHold, 'p', '2000-01-03', lgHoldFull);
comboFull = mine; leagueFull = null; leagueFail = ''; league = { at: at(0) }; lgHold = { ...held, secret: { mac: 'h' } }; password = 'x'; lgHoldMac = 'h'; lgHoldFull = heldFull; renderLeague();
assert(box.innerHTML.includes('1,234주') && !box.innerHTML.includes('REALMARK'), '잠금을 풀어도 주수가 안 나옴: ' + box.innerHTML);
assert(!holdHtml(held, 'p', '2000-01-03').includes('잠금 해제') && holdHtml(held, 'p', '2000-01-03').includes('주수·금액: 자료 없음'), '이미 풀었는데 잠금 해제하라고 함');
password = null; renderLeague();
assert(lgHoldFull === null && !/[$]|1,234|현재가/.test(box.innerHTML) && box.innerHTML.includes('잠금 해제') && !box.innerHTML.includes('REALMARK'), '잠긴 보유 칸: ' + box.innerHTML);
assert(holdHtml(held, 'p', '2000-01-04').includes('날짜가 달라요') && !holdHtml(held, 'p', '2000-01-03').includes('날짜가 달라요'), '날짜 어긋남 표시');
// 비트코인 카드: 고른 봇의 손익·거래 기록. 잠그면 금액·가격·수량이 없고 %만
const bView = (kind, m, s = null, live = null, price = 0, now = m && m.at, fail = '') => ({ ...bcView(kind, m, s, live, price, fail, Date.parse(now)), warn: bcWarn(m, live, fail, Date.parse(now)) }), bAll = v => v.warn.join() + v.num + v.log + v.src + Object.values(v.hold || {}).join('');
const bAt = '2027-01-04T10:00:00Z', bM = x => ({ at: bAt, btc: { name: 'btcscalp', error: null, off: false, n: 3, wins: 1, pct: -0.7, hold: null, seen: bAt, today: { date: '2027-01-04', n: 2, pct: -0.5, before: -0.22, halt: false }, days: [{ date: '2027-01-03', n: 1, pct: -0.2 }], deals: [{ date: '2027-01-04', side: '숏', pct: -0.34 }], ...x } });
const bS = { btcscalp: { base: 1000, pnl: -7.77, today: -5.55, before: -2.22, cost: 3.33, deals: [{ at: '2027-01-04 18:30:15', out: '2027-01-04 18:41:22', qty: 0.019, fill: 66666, sell: 66888, pnl: -4.44 }] } }, bH = (x, s) => bAll(bView('scalp', bM(x), s));
assert(['-$7.77', '-$5.55', '-$2.22', '$66666.00', '$66888.00', '0.019 BTC', '수량', '18:30:15', '18:41:22', '시작 $1000.00', '1승 2패'].every(t => bH({}, bS).includes(t)), '초단타 기록: ' + bH({}, bS));
assert(!/[$]|66666|0\.019|18:30|18:41/.test(bH({})) && ['오늘 2번', '-0.70%', '-0.34%', '2027-01-03 1번', '3건'].every(t => bH({}).includes(t)), '잠긴 초단타: ' + bH({}));
assert(bH({ off: true, seen: '2027-01-01T00:00:00Z' }).includes('꺼 둠') && !bH({ off: true, seen: '2027-01-01T00:00:00Z' }).includes('꺼졌는지') && bH({ seen: '2027-01-04T09:00:00Z' }).includes('꺼졌는지 확인'), '초단타 꺼짐 표시');
assert(bH({ today: { date: '2027-01-04', n: 2, pct: -3.1, before: 0, halt: true } }).includes('쉬는 중') && bH({ today: { date: '2027-01-03', n: 2 } }).includes('오늘 기록이 아직') && bAll(bView('scalp', { at: bAt })).includes('아직 올라온') && bH({ error: '못 읽음' }).includes('초단타: 못 읽음'), '초단타 오늘 칸');
assert(bView('scalp', null, null, null, 0, bAt, 'HTTP 500').log.includes('HTTP 500') && bView('scalp', null, null, null, 0, bAt).log.includes('받는 중'), '기록을 못 받음');
// 나온 날이 다르면 날짜도, 옛 자료처럼 나온 시각이 없으면 값만
{ const row = out => bcDeals({ deals: [{ date: '2027-01-04', side: '롱', pct: 1 }] }, { deals: [{ at: '2027-01-02 23:10', out, qty: 1, fill: 5, sell: 6, pnl: 1 }] });
  assert(row('2027-01-04 01:20').includes('2027-01-04 01:20 · $6.00') && row('2027-01-02 23:50').includes('>23:50 · $6.00') && row().includes('>$6.00') && !/undefined|null|NaN/.test(row() + row(null)), '나온 시각: ' + row()); }
// 초단타 바로 옆에 반대 칸. 채움 표시, 잠그면 금액 없음
{ const x = { ...bM({}).btc, name: 'btcrev', n: 7, wins: 3, waiting: 2, skipped: 3, deals: [{ date: '2027-01-04', side: '롱', pct: 0.12, filled: true }] }, m = { ...bM({}), btcr: x };
  const shut = bAll(bView('scalp', m)), opened = bAll(bView('scalp', m, { ...bS, btcrev: { base: 1000, pnl: 8.88, gross: 9.99, today: 1.11, before: 2.22, cost: 1, deals: [{ at: '2027-01-04 18:30:15', out: '2027-01-04 18:41:22', qty: 0.019, fill: 55555, sell: 55777, pnl: 4.21 }] } }));
  assert(['지금 초단타', '반대로', '채움', '2건은 아직 계산 전', '신호 3번은 건너뜀', '7건', '3승 4패', '-0.34%', '0.12%'].every(t => shut.includes(t)) && !/55555|[$]/.test(shut), '잠긴 반대: ' + shut);
  assert(['+$8.88', '+$9.99', '$55555.00', '+$4.21', '-$7.77'].every(t => opened.includes(t)), '반대 기록: ' + opened);
  assert(bAll(bView('scalp', { ...bM({}), btcr: { error: '못 읽음' } })).includes('반대 모의를 못 읽었어요') && !bAll(bView('scalp', bM({}))).includes('<h4>'), '반대 없음');
  const old = { base: 1000, eq: 990, today: { n: 2, before: 1, after: -2 }, pos: { side: '숏', t: 1798161000, price: 50000, qty: 0.019 } }, om = bM({}); delete om.btc.before;      // 옛 코드가 올린 자료
  assert(![bAll(bView('scalp', om)), bAll(bView('scalp', om, bS)), bcNumbers('scalp', old, 50000)].some(t => /NaN|undefined/.test(t)), '옛 자료'); }
// 1·3·6개월: 첫 판단 전·멈춤을 구별
// 초단타 학습 모의: 소급과 실시간을 따로, 잠그면 금액 없음, 깨져도 원본은 남음
{ const set = (n, b, a) => ({ n, before: b, after: a }), x = { error: null, n: 45, old: 40, first: 41, last: 60, rule: '숏만 / 익절 0.6%', waiting: 2, stuck: 0, sets: { all: [set(45, -1.11, -2.22), set(20, 3.33, 4.44)], live: [set(0, 0, 0), set(0, 0, 0)] } };
  const q = { btclearn: { sets: { all: [set(0, -11.1, -22.5), set(0, 33.3, 44.4)], live: [set(0, 0, 0), set(0, 0, 0)] } } }, view = (y, z) => bAll(bView('scalp', { ...bM({}), btcl: y }, z));
  assert(['실시간만', '아직 없음', '앞 40건은 소급', '41~60번째', '숏만 / 익절 0.6%', '시작한 돈의 1.11% 잃었음', '시작한 돈의 4.44%', '2건은 아직 계산 전', '원래 규칙: 45번 사고팔았어요', '학습: 20번만 사고팔았어요', '학습은 덜 사고팔아서 벌었고, 한 번 할 때는 벌었어요', '(소급 계산 포함)', '지금까지 잃은 돈', '지금까지 번 돈', '시작한 돈의 2.22%'].every(t => view(x).includes(t)) && !/[$]|⚠/.test(view(x)), '잠긴 학습: ' + view(x));
  assert(['$11.10 잃었음', '>$22.50</b>', '평균 $0.50 잃었음', '$33.30 벌었음', '>$44.40</b>', 'width:50.6'].every(t => view(x, { ...bS, ...q }).includes(t)), '학습 기록: ' + view(x, { ...bS, ...q }));
  assert(view({ ...x, stuck: 3 }).includes('거래 3건이 1시간') && [{ error: '못 읽음' }, { ...x, sets: null }].every(y => view(y).includes('못 읽었어요') && view(y).includes('-0.70%')) && !bH({}).includes('학습'), '학습 멈춤·깨짐·없음'); }
{ const line = (a, na, b, nb) => bcLearnLine([{ n: na }, { n: nb }], [{ after: a }, { after: b }]);
  for (const [got, want] of [[line(-80, 40, -50, 20), '학습은 덜 사고팔아서 덜 잃었지만, 한 번 할 때는 더 잃었어요'], [line(-10, 10, -12, 5), '학습은 덜 사고팔았는데 더 잃었고, 한 번 할 때는 더 잃었어요'],
    [line(10, 10, 8, 4), '학습은 덜 사고팔았는데 덜 벌었지만, 한 번 할 때는 더 벌었어요'], [line(-5, 4, -5, 4), '학습은 똑같이 잃었고, 한 번 할 때는 똑같이 잃었어요'], [line(-5, 4, 0, 0), '학습은 아직 사고판 게 없어요']]) assert(got === want, '학습 한 줄: ' + got); }
// 손익 표기: 모든 비트코인 칸이 '실제 손익'을 크게, '수수료 빼기 전'을 그 아래 작게. 옛 표현은 안 남음
{ const g = v => `<b class="mono ">${v}</b>`, big = (t, a, b) => `<p class="bc-net"><span class="muted">${t}</span><br>${g(a)}<br><small class="muted">수수료 빼기 전 ${g(b)}</small>`;
  const live = { base: 1000, eq: 1011, before: 22.5, today: { n: 2, before: 3.5, after: -4.5 }, pos: null }, held = { ...live, pos: { side: '롱', t: 1, price: 50000, raw: 50000, qty: 0.02 } };
  const f = { error: null, off: false, n: 1, wins: 1, pct: 0.1, before: 0.2, hold: null, halt: false, seen: bAt, deals: [] };
  const shown = [bcNumbers('scalp', live, 0), bcNumbers('flow', live, 0), bcNumbers('scalp', held, 0), bAll(bView('scalp', { ...bM({}), btcr: bM({}).btc })), bAll(bView('scalp', bM({}), bS)), bAll(bView('flow', { at: bAt, flow: f }))];
  assert(shown[0].includes(big('지금까지 실제 손익', '+$11.00', '+$22.50')) && shown[0].includes(big('오늘 2번 실제 손익', '-$4.50', '+$3.50')) && shown[1] === big('지금까지 실제 손익', '+$11.00', '+$22.50') + '</p>', '실시간 손익 표기: ' + shown[0]);
  assert(shown[2].includes('(들고 있는 것 포함)</span><br>–<br><small class="muted">수수료 빼기 전 –'), '시세가 없을 때: ' + shown[2]);
  assert(shown[3].split('오늘 2번 실제 손익').length === 3 && shown[4].includes(big('오늘 2번 실제 손익', '-$5.55', '-$2.22')) && shown[5].includes(big('지금까지 실제 손익', '0.10%', '0.20%')), '손익 표기: ' + shown.slice(3).join('\n'));
  assert(!shown.some(t => /비용 전|비용 뒤|한 번에/.test(t)), '옛 표현이 남음'); }
const mAt = '2027-01-06T01:00:00Z', mX = x => ({ name: 'btcm', error: null, day: '2027-01-06', n: 13, up: 2, target: 67, pct: 1.23, bad: 1.21, seen: mAt, deals: [{ date: '2027-01-05', side: '매수', target: 67 }], ...x });
const mS = { btcm: { base: 1000, equity: 1012.34, bad: 1012.14, cash: 333.21, btc: 0.01354, price: 49199.68, deals: [{ qty: 0.01354, fill: 49209.52, fee: 0.33 }] } }, mH = (x, s, at = mAt) => bAll(bView('daily', { at, btcm: mX(x) }, s));
assert(['+$12.34', '$1000.00', '$1012.14', '$333.21', '$49209.52', '0.014 BTC', '67% 들고 있음', '2/3', '거래 없음', '13일 기록'].every(t => mH({}, mS).includes(t)), '1·3·6개월 기록: ' + mH({}, mS));
assert(!/[$]|49209|0\.014|1012|333/.test(mH({})) && ['1.23%', '1.21%'].every(t => mH({}).includes(t)) && !mH({}).includes('판단 기록이 없어요'), '잠긴 1·3·6개월: ' + mH({}));
const first = mH({ day: '2026-12-25', target: 0, deals: [] }, null, '2026-12-25T05:00:00Z');
assert(first.includes('12-26 09:01') && !first.includes('전부 현금') && !first.includes('판단 기록이 없어요'), '첫 판단 전: ' + first);
assert(mH({ day: '2027-01-05' }).includes('판단 기록이 없어요') && !mH({ day: '2027-01-05' }, null, '2027-01-06T00:10:00Z').includes('판단 기록이 없어요') && mH({ target: 0 }).includes('전부 현금') && mH({ error: '못 읽음' }).includes('1·3·6개월: 못 읽음'), '1·3·6개월 멈춤');
// 고르지 않은 봇의 멈춤도 보임
{ const w = bView('scalp', { ...bM({}), flow: { error: null, off: false, seen: '2027-01-04T09:00:00Z' }, btcm: mX({ day: '2027-01-02' }) }).warn;
  assert(w.length === 2 && w[0].startsWith('수급 추세:') && w[1].startsWith('1·3·6개월:'), '다른 봇 경고: ' + w); }
// 비트코인 차트: 화살표는 봉 시각순, 봉보다 오래된 거래는 뺌, 기록이 없으면 0개
const bcT = 1798160400, bcD = { scalp: { base: 1000, eq: 990, today: { n: 2, before: 1, after: -2 }, pos: { side: '숏', t: bcT + 600, price: 50000, qty: 0.019 },
  trades: [{ o: bcT - 7200, c: bcT - 7100, side: '롱', buy: 1, sell: 2, qty: 1, pnl: 1 }, { o: bcT + 61, c: bcT + 300, side: '롱', buy: 49000, sell: 49100, qty: 0.019, pnl: 1.5 }] }, daily: { base: 1000, cash: 1000, btc: 0, fills: [] } };
const bcM = bcMarkers('scalp', bcD, bcTime('scalp', bcT));
assert(bcM.map(m => m.text).join() === '롱,정리,숏 보유' && bcM.map(m => m.shape).join() === 'arrowUp,arrowDown,arrowDown' && bcM[0].time === bcTime('scalp', bcT + 60), '차트 화살표: ' + JSON.stringify(bcM));
assert(bcMarkers('scalp', null, 0).length === 0 && bcMarkers('daily', bcD, '2027-01-01').length === 0 && bcMarkers('scalp', bcD, undefined).length === 0, '빈 화살표');
assert(['-$10.6', '2번'].every(t => bcNumbers('scalp', bcD.scalp, 50000).includes(t)) && bcNumbers('daily', bcD.daily, 49000).includes('$1000.00') && bcNumbers('daily', bcD.daily, 0).includes('–'), '차트 손익: ' + bcNumbers('scalp', bcD.scalp, 0));
// 수급 추세(1시간봉): 화살표는 그 시간 봉에, 들고 있는 것까지 비용 전후
const bcF = { flow: { base: 1000, eq: 999, before: 10, pos: { side: '롱', t: bcT + 3700, price: 50010, raw: 50000, qty: 0.02 }, trades: [{ o: bcT - 100, c: bcT + 3700, side: '숏', buy: 1, sell: 2, qty: 1, pnl: 1 }] } };
const bcFm = bcMarkers('flow', bcF, bcTime('flow', bcT - 3600));
assert(bcFm.map(m => m.text).join() === '숏,정리,롱 보유' && bcFm[0].time === bcTime('flow', bcT - 3600) && bcFm[2].time === bcTime('flow', bcT + 3600), '수급 화살표: ' + JSON.stringify(bcFm));
assert(['+$20.00', '+$8.09'].every(t => bcNumbers('flow', bcF.flow, 50500).includes(t)), '수급 손익: ' + bcNumbers('flow', bcF.flow, 50500));
{ const x = { name: 'btcflow', error: null, off: false, n: 1, wins: 1, pct: 0.1, before: 0.2, hold: '숏', halt: false, seen: '2027-01-05T00:00:00Z', deals: [{ date: '2027-01-05', side: '롱', pct: 0.1 }] }, m = { at: x.seen, flow: x };
  const shut = bAll(bView('flow', m)), opened = bAll(bView('flow', m, { btcflow: { base: 1000, before: 3, after: 2, pos: { qty: 0.02, fill: 50010, at: '2027-01-05 09:00' }, deals: [] } }));
  assert(shut.includes('숏 보유 중') && !/\$[0-9]/.test(shut) && opened.includes('$50010.00'), '수급 기록: ' + shut); }
// 잠금 해제 중엔 거래 기록도 실시간. 손익은 한 번만 나오고, 올린 자료가 오래돼도 실시간이 살아 있으면 멈춤 경고 없음
{ const m = { at: '2026-12-25T01:20:00Z', btc: { error: null, seen: new Date(bcT * 1000).toISOString(), n: 0, wins: 0, pct: 0, today: { halt: false }, days: [], deals: [] } }, live = { scalp: { ...bcD.scalp, seen: bcT + 700, off: false, today: { day: '2026-12-25', n: 2, before: 1, after: -2 } } };
  const v = bView('scalp', m, { btcscalp: { base: 1000, deals: [] } }, live, 50000, new Date((bcT + 710) * 1000).toISOString());
  assert(v.log.includes('2건') && v.log.includes('2승 0패') && v.log.includes('$49000.00') && !v.log.includes('지금까지') && v.hold.scalp.includes('$50000.00') && !v.warn.some(t => t.includes('꺼졌는지')) && v.src.includes('몇 초 뒤'), '실시간 기록: ' + bAll(v));
  assert(bView('scalp', m, { btcscalp: { base: 1000, deals: [] } }, live, 50000, new Date((bcT + 1400) * 1000).toISOString()).warn.some(t => t.includes('초단타')), '실시간 기록 멈춤');
  assert(bView('scalp', m, null, live, 50000).log.includes('$49000.00') && !bAll(bView('scalp', m)).includes('$'), '10분 자료를 풀기 전에도 실시간 기록'); }
// 잠그면 화살표 0개·금액 없음
{ const els = {}, seen = []; el = id => els[id] || (els[id] = { firstChild: 1 });
  bcSeries = { setMarkers: m => seen.push(m.length) }; bcBars = [{ time: bcTime('scalp', bcT), close: 50000 }]; bcData = { ...bcD, scalp: { ...bcD.scalp, seen: bcT } }; krlab = bM({}); krlabFull = bS;
  const text = () => Object.values(els).map(e => (e.innerHTML || '') + (e.textContent || '')).join().replace('지금 $50000.00', '');
  password = 'x'; bcDraw(); assert(text().includes('$66666.00') && text().includes('-$10.6'), '잠금을 풀어도 기록이 안 나옴: ' + text());
  password = null; bcDraw();
  assert(seen.join() === '3,0' && !/[$]|66666|0\.019/.test(text()) && text().includes('잠금 해제') && text().includes('-0.34%'), '잠긴 카드: ' + seen + text());
  krlab = { ...bM({ seen: '2027-01-04T09:00:00Z' }), btcm: mX({ day: '2027-01-01', deals: null }) }; bcKind = 'daily'; bcDraw();
  assert(els['bc-log'].innerHTML.includes('형식이 달라요') && els['bc-warn'].innerHTML.includes('초단타:') && els['bc-warn'].innerHTML.includes('1·3·6개월:'), '기록이 깨져도 경고: ' + text());
  krlab = bM({}); bcKind = 'scalp';
  assert(bcWarn(null, { scalp: { seen: bcT, off: false }, flow: { seen: bcT + 1400, off: false } }, 'x', (bcT + 1410) * 1000).join().startsWith('초단타:'), '올린 자료가 없어도 멈춤 경고');
  bcSeries = null; bcBars = []; bcDraw(); assert(els['bc-log'].innerHTML.includes('-0.34%') && els['bc-nochart'].textContent, '차트·시세가 없어도 거래 기록'); }
// 보유 줄: 롱·숏 부호, 시세 없음·끊김, 잠금은 방향만
{ const p = side => ({ pos: { side, qty: 0.02, price: 50000, t: 1798161000 } }), long = bcHold(p('롱'), null, null, 50500), short = bcHold(p('숏'), null, null, 50500, true);
  assert(['롱 보유 중', '+$9.29', '$50000.00', '$50500.00', '0.020 BTC'].every(t => long.includes(t)) && !long.includes('끊긴'), '롱 보유: ' + long);
  assert(short.includes('-$10.71') && short.includes('(끊긴 값)'), '숏 보유: ' + short);
  assert(bcHold(p('롱'), null, null, 0).includes('–') && !bcHold(p('롱'), null, null, 0).includes('$0.00') && bcHold({ pos: null }, { hold: '롱' }).includes('없음'), '시세 없음·보유 없음');
  assert(bcHold(null, { hold: '숏' }, null, 50500).includes('숏 보유 중') && !/[$]|BTC/.test(bcHold(null, { hold: '숏' }, null, 50500)), '잠긴 보유'); }
console.log('ok');
""".replace("__BLOCK__", block + btc_chart)

with tempfile.TemporaryDirectory() as d:
    f = Path(d) / "page.js"      # 조각끼리 이름이 겹치면 페이지 전체가 멈춘다
    f.write_text(re.search(r"\n<script>\n(.*?)\n</script>", page, re.S).group(1), encoding="utf-8")
    subprocess.run(["node", "--check", str(f)], timeout=60, check=True)
    f = Path(d) / "t.js"
    f.write_text(JS, encoding="utf-8")
    sys.exit(subprocess.run(["node", str(f)], timeout=60).returncode)
