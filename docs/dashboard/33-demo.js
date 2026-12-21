  // ---- 가짜 데이터 (?demo=1): 실제 봇 데이터 없이 화면을 미리 보기 위한 모의 매매. 매번 같은 결과
  const DEMO = new URLSearchParams(location.search).get('demo') === '1';
  function demoData() {
    let seed = 7;
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const gauss = () => Math.sqrt(-2 * Math.log(rnd() + 1e-9)) * Math.cos(2 * Math.PI * rnd());
    const r2 = v => Math.round(v * 100) / 100;
    const SEED = 10000, SPLITS = 20, UNIT = SEED / SPLITS, TARGET = 15;
    const dates = [];
    for (let t = new Date(Date.UTC(2026, 6, 1)); t <= new Date(Date.UTC(2026, 9, 6)); t.setUTCDate(t.getUTCDate() + 1))
      if (t.getUTCDay() % 6) dates.push(t.toISOString().slice(0, 10));
    let close = 92, qty = 0, avg = 0, bought = 0, sold = 0, cycleId = 1, cycleStart = null, cycleDays = 0;
    const pub = [], sec = [], hist = [], hsec = [];
    let nextPub = null, nextSec = null;
    dates.forEach((date, i) => {
      const lastDay = i === dates.length - 1;
      const p0 = close;
      if (qty === 0) { cycleStart = date; cycleDays = 0; bought = sold = 0; }
      cycleDays++;
      const t = qty ? qty * avg / UNIT : 0;
      const legs = [];
      if (!qty) legs.push({ leg: 'first', side: 'BUY', tif: 'CLS', price: r2(p0 * 1.12), qty: Math.floor(UNIT / p0) });
      else {
        const star = TARGET - 1.5 * t, starPx = r2(avg * (1 + star / 100));
        if (t < SPLITS / 2) {   // 전반전: 절반은 평단 LOC, 절반은 별 LOC
          legs.push({ leg: 'avg', side: 'BUY', tif: 'CLS', price: r2(avg), qty: Math.max(1, Math.floor(UNIT / 2 / avg)) });
          legs.push({ leg: 'star', side: 'BUY', tif: 'CLS', price: r2(starPx - 0.01), qty: Math.max(1, Math.floor(UNIT / 2 / starPx)) });
        } else legs.push({ leg: 'star', side: 'BUY', tif: 'CLS', price: r2(starPx - 0.01), qty: Math.max(1, Math.floor(UNIT / starPx)) });   // 후반전: 전부 별 LOC
        const q4 = Math.floor(qty / 4);
        if (q4) legs.push({ leg: 'quarter', side: 'SELL', tif: 'CLS', price: starPx, qty: q4 });
        legs.push({ leg: 'target', side: 'SELL', tif: 'DAY', price: r2(avg * 1.15), qty: qty - q4 });
      }
      const phase = !qty ? 'first' : t < SPLITS / 2 ? 'first_half' : 'second_half';
      const dayT = qty ? t.toFixed(2) : null, starPct = qty ? (TARGET - 1.5 * t).toFixed(2) : null;
      if (lastDay) {   // 다음 정규장: 아직 주문 전 → 다음 주문 계획
        nextPub = { date, phase, t: dayT, starPct, orders: legs.map(o => ({ leg: o.leg, side: o.side, tif: o.tif })) };
        nextSec = { avg: qty ? avg.toFixed(4) : '0', lastPrice: String(p0), unit: String(UNIT), starPrice: qty ? String(r2(avg * (1 + (TARGET - 1.5 * t) / 100))) : null,
          orders: legs.map(o => ({ leg: o.leg, price: String(o.price), qty: o.qty })), notes: [] };
        return;
      }
      close = r2(p0 * (1 + 0.035 * gauss() + 0.003));   // TECL 은 3배 레버리지라 하루 ±3~4% 가 흔함
      const high = r2(Math.max(close, p0) * (1 + rnd() * 0.025));
      const qty0 = qty, avg0 = avg;
      let buyAmt = 0, sellAmt = 0, left = qty;
      const fills = legs.map(o => {
        let px = null;
        if (o.tif === 'CLS') px = (o.side === 'BUY' ? close <= o.price : close >= o.price) ? close : null;
        else px = high >= o.price ? o.price : null;
        let q = px === null ? 0 : o.qty;
        if (o.side === 'SELL') { q = Math.min(q, left); left -= q; }
        if (q && o.side === 'BUY') { avg = (qty * avg + q * px) / (qty + q); qty += q; buyAmt += q * px; }
        if (q && o.side === 'SELL') { qty -= q; sellAmt += q * px; }
        return { q, px };
      });
      bought += buyAmt; sold += sellAmt;
      const v0 = qty0 * p0, pnl = qty * close - v0 - buyAmt + sellAmt, base = v0 + buyAmt;
      pub.push({ date, status: 'placed', phase, t: dayT, starPct, reported: true, dailyPct: base ? (pnl / base * 100).toFixed(2) : null,
        orders: legs.map((o, k) => ({ leg: o.leg, side: o.side, tif: o.tif, status: fills[k].q ? 'filled' : 'unfilled' })) });
      sec.push({ date, price: String(p0), qtyBefore: String(qty0), avgBefore: qty0 ? avg0.toFixed(4) : '0', qtyAfter: String(qty), avgAfter: qty ? avg.toFixed(4) : '0', close: String(close), prevClose: String(p0), fx: String(1380 + Math.round(rnd() * 20)), pnl: pnl.toFixed(2),
        orders: legs.map((o, k) => ({ leg: o.leg, price: String(o.price), qty: o.qty, filledQty: String(fills[k].q), filledAvg: fills[k].px === null ? null : String(fills[k].px) })) });
      if (qty0 && !qty) {   // 다 팔림 → 사이클 완료
        const profit = sold - bought;
        hist.unshift({ id: cycleId, started: cycleStart, ended: date, tradingDays: cycleDays, returnPct: (profit / SEED * 100).toFixed(2) });
        hsec.unshift({ id: cycleId, seed: String(SEED), bought: bought.toFixed(2), sold: sold.toFixed(2), profit: profit.toFixed(2) });
        cycleId++; avg = 0;
      }
    });
    const now = new Date();
    const tNow = qty ? qty * avg / UNIT : null;
    return {
      public: {
        version: 1, symbol: 'TECL', updatedAt: now.toISOString(), mode: '가짜 데이터(DEMO)', splits: SPLITS, targetPct: String(TARGET), bot: {},
        position: { hasPosition: qty > 0, t: tNow === null ? null : tNow.toFixed(4), plRate: qty ? String(close / avg - 1) : null },
        cycle: { id: cycleId, started: cycleStart, tradingDays: cycleDays },
        nextSession: { date: dates[dates.length - 1], orderAt: `${dates[dates.length - 1]}T13:45:00Z`, start: `${dates[dates.length - 1]}T13:30:00Z`, end: `${dates[dates.length - 1]}T20:00:00Z` },
        nextPlan: nextPub, days: pub.reverse(), history: hist, secret: null, daytrade: true,
        krtradeLog: { market: 'KR', paper: true, tz: 'Asia/Seoul', date: now.toLocaleDateString('en-CA', { timeZone: 'Asia/Seoul' }), entries: 1,
          watch: { atIso: new Date(Date.now() - 180e3).toISOString(), until: new Date(Date.now() + 3600e3).toISOString(), scanSec: 95, items: [
            { symbol: '294570', pctOver: '0.42', volX: '2.10', hitAt: '10:05', age: 5, bars: ['-1.2', '-0.6', '-0.2', '0.42'] },
            { symbol: '005930', pctOver: '-0.63', volX: '0.80', hitAt: null, age: null, bars: ['-1.5', '-1.1', '-0.9', '-0.63'] },
            { symbol: '000660', pctOver: '-0.20', volX: '1.30', hitAt: '09:35', age: 40, bars: ['0.3', '0.1', '-0.1', '-0.20'] }] },
          positions: [{ symbol: '005930', name: '삼성전자', entry_time: '10:20', flat_by: '15:10', stop_rule: 'or-low', target_r: 2, odds: '목표 쪽으로 기웁니다', evidence: { bar: '10:15', pctOver: '0.33' } }],
          closed: [], skipped: [{ symbol: '000660', time: '09:40', reason: 'BLOCK', risk: ['손실', '손익비'] }, { symbol: '035720', time: '09:55', reason: '늦은 신호' }],
          lastScan: new Date(Date.now() - 120e3).toISOString().slice(0, 11) + new Date(Date.now() - 120e3).toLocaleTimeString('en-GB', { timeZone: 'Asia/Seoul', hourCycle: 'h23' }),
          recaps: [{ date: '2026-12-16', trades: 1, wins: 1, losses: 0, totalR: '1.62', list: [{ symbol: '035420', entry: '09:35', exit: '목표가', r: '1.62' }], notes: [], skipped: 2, topReasons: [{ reason: 'DART 주요 공시', n: 1 }, { reason: '타임머신 손절 쪽', n: 1 }] }],
          journal: [
            { kind: 'candidate', paper: true, date: '2026-12-16', symbol: '000270', setup: 'orb', entry_time: '09:25', entry_evidence: { bar: '09:25', pctOver: '0.40' }, timemachine_odds: '손절 쪽으로 기웁니다', reject_reason: '타임머신 손절 쪽' },
            { kind: 'trade', paper: true, date: '2026-12-16', symbol: '035420', setup: 'orb', entry_time: '09:35', entry_evidence: { bar: '09:30', pctOver: '0.62' }, timemachine_odds: '목표 쪽으로 기웁니다', stop_rule: 'or-low', target_r: 2, exit_time: '11:05', exit_reason: 'target', pnl_r: '1.62', mae_r: '-0.30', mfe_r: '1.70', rule_violation: '' },
            { kind: 'candidate', paper: true, date: '2026-12-16', symbol: '051910', setup: 'orb', entry_time: '10:10', entry_evidence: { bar: '10:10', pctOver: '0.21' }, timemachine_odds: '목표 쪽으로 기웁니다', reject_reason: 'DART 주요 공시' },
            { kind: 'candidate', paper: true, date: now.toLocaleDateString('en-CA', { timeZone: 'Asia/Seoul' }), symbol: '000660', setup: 'orb', entry_time: '09:40', entry_evidence: { bar: '09:40', pctOver: '0.35' }, reject_reason: 'BLOCK', risk_why: ['손실', '손익비'] },
            { kind: 'candidate', paper: true, date: now.toLocaleDateString('en-CA', { timeZone: 'Asia/Seoul' }), symbol: '035720', setup: 'orb', entry_time: '09:55', entry_evidence: { bar: '09:25', pctOver: '0.80' }, reject_reason: '늦은 신호' }] },
        daytradeLog: { paper: true, status: 'active', date: '2026-12-16', entries: 1, maxTrades: 3, entryMode: 'first', gapFollow: true, gapOnly: false, gapRiskLimits: false, gapDone: true, pct: '0.10', todayPct: '0.27',
          gap: { gapPct: '-0.56', macd: 1, side: 0, note: '갭 -0.56% (기준 ±2% 미만)' }, labs: [{ name: 'retest', entryMode: 'retest', status: 'active', date: '2026-12-16', entries: 1, maxTrades: 3, trades: 2, wins: 1, pct: '0.42', todayPct: '0.10', lastBar: '10:30', pend: 2, updatedAt: new Date(Date.now() - 90e3).toISOString(), positions: [{ opened: '10:05', basis: { bar: '10:00', stopRule: 'or-mid', target: '0.5R', entryMode: 'retest' } }], skipped: [{ at: '10:05', reason: '되돌림 기다림' }] }, { name: 'lasthour', entryMode: 'lasthour', status: 'active', date: '2026-12-16', entries: 0, maxTrades: 3, trades: 2, wins: 1, pct: '0.42', todayPct: '0.00', lastBar: null, pend: 0, updatedAt: new Date(Date.now() - 90e3).toISOString(), positions: [], skipped: [] }],
          positions: [{ symbol: 'TSLA', opened: '10:40', basis: { bar: '10:35', pctOver: '0.22', tossPctOver: '0.25', stopRule: 'or-mid', target: '2R', minVolX: '0', volX: '1.8' } },
                      { symbol: 'SHOP', opened: '11:05', basis: null }],
          trades: [{ date: '2026-12-16', symbol: 'NVDA', opened: '10:05', closed: '11:40', reason: 'target', r: '2.00',
                     basis: { bar: '10:05', pctOver: '0.51', tossPctOver: '0.53', stopRule: 'or-mid', target: '2R', minVolX: '0', volX: null } },
                   { date: '2026-12-15', symbol: 'AMD', opened: '10:20', closed: '15:55', reason: 'flat', r: '-0.31', basis: null }],
          skipped: [{ symbol: 'TSLA', at: '10:10', reason: '토스 돌파 아님' }],
          watch: { at: '10:35', bar: '10:30', note: null, atIso: new Date(Date.now() - 40e3).toISOString(), until: new Date(Date.now() + 3 * 3600e3).toISOString(), scanSec: 20.1, items: [
            { symbol: 'AMD', pctOver: '-0.42', volX: '1.10', needVolX: '1.5', breakout: false, volumeOk: false, spent: false, bars: ['-1.8', '-1.2', '-1.5', '-0.9', '-0.6', '-0.42'] },
            { symbol: 'AAPL', pctOver: '0.18', volX: '0.90', needVolX: '1.5', breakout: true, volumeOk: false, spent: false, bars: ['-0.9', '-0.5', '-0.2', '0.18'] },
            { symbol: 'META', pctOver: '-1.05', volX: '2.10', needVolX: '1.5', breakout: false, volumeOk: true, spent: false, bars: ['-0.4', '-0.7', '-1.3', '-1.05'] },
            { symbol: 'NVDA', pctOver: '1.40', volX: '1.30', needVolX: '1.5', breakout: true, volumeOk: false, spent: true, bars: ['0.3', '0.8', '1.4'] }] },
          volume: { minVolX: 1.5, minSamples: 30, minGain: 0.02,
            buckets: [{ label: '<0.5배', n: 3, win: 0, avgR: -0.6, totalR: -1.8 }, { label: '0.5–1배', n: 4, win: 0.25, avgR: -0.15, totalR: -0.6 }, { label: '1–1.5배', n: 5, win: 0.6, avgR: -0.02, totalR: -0.1 }, { label: '1.5–2배', n: 9, win: 0.56, avgR: 0.31, totalR: 2.8 }, { label: '≥2배', n: 6, win: 0.5, avgR: 0.18, totalR: 1.1 }],
            thresholds: [{ x: 0, n: 27, win: 0.44, avgR: 0.05, totalR: 1.4, verdict: '데이터 부족' }, { x: 0.5, n: 24, win: 0.5, avgR: 0.13, totalR: 3.2, verdict: '데이터 부족', thin: ['0.5–1배', '1–1.5배'] }, { x: 1, n: 20, win: 0.55, avgR: 0.19, totalR: 3.8, verdict: '데이터 부족', thin: ['1–1.5배'] }, { x: 1.5, n: 15, win: 0.53, avgR: 0.26, totalR: 3.9, verdict: '현재' }, { x: 2, n: 6, win: 0.5, avgR: 0.18, totalR: 1.1, verdict: '데이터 부족' }] },
          recaps: [{ date: '2026-12-16', trades: 1, wins: 1, losses: 0, totalR: '2.00', list: [{ symbol: 'NVDA', entry: '10:05', exit: '목표가', r: '2.00' }],
                     notes: [], skipped: 3, topReasons: [{ reason: '토스 돌파 아님', n: 2 }, { reason: 'risk BLOCK', n: 1 }] },
                   { date: '2026-12-15', trades: 1, wins: 0, losses: 1, totalR: '-0.31', list: [{ symbol: 'AMD', entry: '10:20', exit: '마감 정리', r: '-0.31' }],
                     notes: ['AMD 10:20: 최대 +1.40R 까지 갔다가 -0.31R 로 끝남', 'AMD 10:20: 규칙 위반 (근거 없음 (재시작으로 이어받은 포지션))'], skipped: 0, topReasons: [] }] },
      },
      secret: {
        holding: qty ? { qty: String(qty), avg: avg.toFixed(4), lastPrice: String(close), purchaseAmount: (qty * avg).toFixed(2) } : null,
        price: String(close), cash: (SEED - bought + sold).toFixed(2),
        cycle: { seed: String(SEED), unit: String(UNIT), bought: bought.toFixed(2), sold: sold.toFixed(2) },
        days: sec.reverse(), history: hsec, nextPlan: nextSec,
        realized: { items: [{ symbol: 'KO', name: '코카콜라', currency: 'USD', date: '2026-10-08', qty: '120', price: '87.00', cost: '87.74', plUsd: '-89.40', plKrw: '-124000', fx: '1388.5' }], totalUsd: '-89.40', totalKrw: '-124000' },
        tax: { year: 2026, gainKrw: '3800000', deductionKrw: '2500000', taxableKrw: '1300000', taxKrw: '286000', bySymbol: { TECL: '3900000', KO: '-100000' }, unknown: { DE: 2 }, sells: [
          { symbol: 'KO', date: '2026-10-09', plUsd: '-92.40', costUsd: '2896.00', plKrw: '-131500', costKrw: '4040000' },
          { symbol: 'SOXL', date: '2026-10-15', plUsd: '172.24', costUsd: '14353.00', plKrw: '-52000', costKrw: '20380000' },
          { symbol: 'TECL', date: '2026-09-22', plUsd: '2810.00', costUsd: '20600.00', plKrw: '3900000', costKrw: '28220000' },
        ], fills: [
          { symbol: 'KO', side: 'BUY', qty: '120', price: '72.40', currency: 'USD', at: '2026-09-15T14:02:00Z' },
          { symbol: 'KO', side: 'SELL', qty: '40', price: '70.10', currency: 'USD', at: '2026-10-08T15:44:00Z' },
          { symbol: 'KO', side: 'BUY', qty: '40', price: '67.20', currency: 'USD', at: '2026-10-09T19:30:00Z' },
          { symbol: '005930', side: 'BUY', qty: '10', price: '61200', currency: 'KRW', at: '2026-10-02T01:10:00Z' },
        ], open: qty ? { TECL: { qty: String(qty), costKrw: String(Math.round(qty * avg * 1395)), costUsd: (qty * avg).toFixed(2) } } : {} },
        fx: '1380',
        krtrade: { budget: 5000000, equity: 5041500, cash: 1380000, date: '2026-12-16', todayPnl: 12300, closedToday: 1,
          positions: [{ symbol: '005930', name: '삼성전자', qty: 50, entry: 72400, stop: 71700, target: 0, entry_time: '10:21', flat_by: '15:15', last: 73050, last_at: '2026-12-16T11:02:05' }],
          trades: [{ date: '2026-12-16', symbol: '035420', qty: 12, entry: 214500, exit: 219000, pnl: 46800, reason: 'target' }] },
        daytrade: { paper: true, status: 'active', budget: '4440', maxLoss: '50', equity: '4444.20', realized: '4.20', date: '2026-12-16', entries: 1, skipped: 4, maxTrades: 3, maxDailyLoss: '150', gapOnly: false, gapRiskLimits: false, labs: [{ name: 'retest', entryMode: 'retest', status: 'active', date: '2026-12-16', entries: 1, maxTrades: 3, trades: 2, wins: 1, pct: '0.42', todayPct: '0.10', lastBar: null, pend: 0, updatedAt: new Date(Date.now() - 90e3).toISOString(), budget: '7200', equity: '7230.24', todayPnl: '7.20', positions: [{ opened: '10:05', basis: {}, symbol: 'AXON', entry: '440.10', stop: '436.00', last: '441.20', qty: 12 }], skipped: [] }, { name: 'lasthour', entryMode: 'lasthour', status: 'active', date: '2026-12-16', entries: 0, maxTrades: 3, trades: 2, wins: 1, pct: '0.42', todayPct: '0.10', lastBar: null, pend: 0, updatedAt: new Date(Date.now() - 90e3).toISOString(), budget: '7200', equity: '7230.24', todayPnl: '7.20', positions: [], skipped: [] }], todayPnl: '12.30',
          positions: [{ symbol: 'SHOP', qty: 17, entry: '171.13', stop: '168.24', target: '175.89', last: '172.40', last_at: new Date().toISOString() },
                      { symbol: 'TSLA', qty: 5, entry: '400.10', stop: '398.00', target: '404.30',
                      basis: { bar: '10:35', close: '400.05', orHigh: '399.17', pctOver: '0.22', tossClose: '400.00', tossOrHigh: '399.00', stopRule: 'or-mid', target: '2R', minVolX: '0', volX: '1.8' } }],
          trades: [{ date: '2026-12-16', symbol: 'NVDA', qty: 12, entry: '181.20', exit: '183.80', pnl: '12.30', reason: 'target',
                     basis: { bar: '10:05', close: '181.02', orHigh: '180.10', orLow: '178.40', pctOver: '0.51', tossClose: '181.00', tossOrHigh: '180.05', stopRule: 'or-mid', target: '2R', minVolX: '0', volX: null } },
                   { date: '2026-12-15', symbol: 'AMD', qty: 10, entry: '150.00', exit: '149.19', pnl: '-8.10', reason: 'flat' }] },
        account: [
          ...(qty ? [{ symbol: 'TECL', name: 'Direxion Daily Technology Bull 3X', market: 'US', currency: 'USD', qty: String(qty), avg: avg.toFixed(4), last: String(close),
            purchase: (qty * avg).toFixed(2), value: (qty * close).toFixed(2), pl: (qty * (close - avg)).toFixed(2), plRate: String(close / avg - 1), dayRate: '0.0131' }] : []),
          { symbol: 'KO', name: '코카콜라', market: 'US', currency: 'USD', qty: '120', avg: '72.40', last: '66.85', purchase: '8688.00', value: '8022.00', pl: '-666.00', plRate: '-0.0767', dayRate: '-0.0042' },
          { symbol: '005930', name: '삼성전자', market: 'KR', currency: 'KRW', qty: '10', avg: '61200', last: '58900', purchase: '612000', value: '589000', pl: '-23000', plRate: '-0.0376', dayRate: '0.0068' },
        ],
      },
    };
  }

  function demoAlt() {   // 가짜 TECL 종가를 비틀어 만든 모의 SOXL·TQQQ
    const closes = { TECL: {}, SOXL: {}, TQQQ: {} };
    for (const d of secret.days) {
      closes.TECL[d.date] = num(d.close);
      closes.SOXL[d.date] = Math.round(Math.pow(num(d.close) / 92, 1.4) * 3000) / 100;
      closes.TQQQ[d.date] = Math.round(Math.pow(num(d.close) / 92, 0.7) * 8000) / 100;
    }
    return { closes };
  }

