  // ---- 비트코인 카드 한 장 (모의 세 봇): 고른 봇의 손익·차트·거래 기록. 가격은 거래소 공개 시세,
  //      화살표·실시간 금액은 docs/dashboard/btclive.py 의 암호문(잠금 해제 때만), 잠긴 화면의 %·건수는 krlab.py 가 10분마다 올린 것
  const BC_URL = 'https://moonz.tail2383cb.ts.net/btc';
  const BC_LIB = 'https://cdn.jsdelivr.net/npm/lightweight-charts@4.2.3/dist/lightweight-charts.standalone.production.js';
  const BC_SRI = 'sha256-x92oB9ZiqVs9JXEZ7TFc7GaeO99ars51xICjkwfyNUA=';   // 비밀번호를 넣는 페이지라 바뀐 파일은 안 씀
  const BC_KINDS = {
    scalp: { name: '초단타 · 1분', label: '초단타', step: 60, rest: 'https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=1m&limit=1000', ws: 'wss://fstream.binance.com/market/ws/btcusdt@kline_1m' },
    flow: { name: '수급 추세 · 1시간', label: '수급 추세', step: 3600, rest: 'https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=1h&limit=1000', ws: 'wss://fstream.binance.com/market/ws/btcusdt@kline_1h' },
    daily: { name: '1·3·6개월 · 일봉', label: '1·3·6개월', rest: 'https://www.bitstamp.net/api/v2/ohlc/btcusd/?step=86400&limit=365' },
  };
  let bcKind = 'scalp', bcLib = null, bcChart = null, bcSeries = null, bcBars = [], bcSock = null, bcData = null, bcMac = '';
  let bcPriceAt = 0, bcFeedAt = 0, bcNext = 0, bcNextFeed = 0, bcLoading = false, bcLibFail = '';

  // 1분·1시간봉 시각은 차트에서 한국 시간으로 보이게 9시간 더함 (라이브러리는 UTC 로만 그림)
  const bcTime = (kind, t) => kind === 'daily' ? new Date(t * 1000).toISOString().slice(0, 10) : Math.floor(t / BC_KINDS[kind].step) * BC_KINDS[kind].step + 32400;
  // 불러온 봉보다 오래된 거래는 뺀다 (안 빼면 첫 봉에 몰려 그려짐)
  function bcMarkers(kind, data, first) {
    const d = data && data[kind], out = [];
    if (!d || first === undefined) return out;
    const add = (time, side, buy, text) => { if (time >= first) out.push({ time, position: buy ? 'belowBar' : 'aboveBar', color: buy ? '#e5484d' : '#2f6fed', shape: buy ? 'arrowUp' : 'arrowDown', text }); };
    if (kind === 'daily') for (const f of d.fills) add(f.day, f.side, f.side === '매수', f.side);
    else {
      for (const t of d.trades) { add(bcTime(kind, t.o), t.side, t.side === '롱', t.side); add(bcTime(kind, t.c), t.side, t.side !== '롱', '정리'); }
      if (d.pos) add(bcTime(kind, d.pos.t), d.pos.side, d.pos.side === '롱', `${d.pos.side} 보유`);
    }
    return out.sort((a, b) => a.time < b.time ? -1 : a.time > b.time ? 1 : 0);
  }
  const bcGain = v => `<b class="mono ${sign(v)}">${v > 0 ? '+' : ''}${usd(v)}</b>`, bcPc = v => `<b class="mono ${sign(v)}">${pct(v, 1)}</b>`;
  const bcLine = (...a) => `<p class="muted">${a.filter(Boolean).join(' · ')}</p>`;
  // 손익 한 칸: 수수료·밀림까지 뺀 실제 손익을 크게, 그 아래 작게 수수료 빼기 전(before)과 덧붙일 말
  const bcNet = (label, net, before, more) => `<p class="bc-net"><span class="muted">${label}</span><br>${net}${[before && `수수료 빼기 전 ${before}`, more].filter(Boolean).map(t => `<br><small class="muted">${t}</small>`).join('')}</p>`;
  const bcWhy = t => t.split('\n').filter(Boolean).map(l => `<li>${l}</li>`).join('');      // 설명 글: 줄마다 한 항목
  const BC_COST = '실제 손익은 수수료와 밀림(조금 불리한 값에 사고팔리는 것)까지 뺀 값이에요';
  // 들고 있는 것의 지금 손익 (나갈 때 수수료·밀림 0.07% 포함). 위 손익 칸과 기록 맨 위 줄이 같이 씀
  const bcOpen = (p, price) => (p.side === '롱' ? 1 : -1) * p.qty * (price - p.price) - p.qty * price * 0.0007;
  // 거래 기록 맨 위 '보유 중' 줄. d = 실시간 기록(잠금 해제), x = 공개분(방향만), q = 잠금분
  function bcHold(d, x, q, price, stale) {
    if (!d && !x) return '';
    const side = d ? d.pos && d.pos.side : x.hold;
    if (!side) return '<p class="muted">지금 들고 있는 것 없음</p>';
    const z = d ? d.pos : q && q.pos && { qty: q.pos.qty, price: q.pos.fill, at: q.pos.at };
    const row = (left, right) => `<div class="day"><div class="ord"><span><b>${esc(side)} 보유 중</b>${left}</span>${right}</div></div>`;
    if (!z) return row('', '');
    const at = z.at || new Date(z.t * 1000 + 32400000).toISOString().slice(0, 19).replace('T', ' ');
    const cell = (k, v) => `<br><span class="lg-o"><span class="muted">${k}</span> <span class="mono">${v}</span></span>`;
    const gain = price ? bcOpen({ ...z, side }, price) : null;
    return row(`${cell('들어감', `${esc(md(at.slice(0, 10)))} ${esc(at.slice(11))} · ${usd(z.price)}`)}${cell('현재가', price ? `${usd(price)}${stale ? ' (끊긴 값)' : ''}` : '–')}${cell('수량', `${z.qty.toFixed(3)} BTC`)}`,
      `<span class="num">지금 수익 ${gain === null ? '–' : bcGain(gain)}<br> 수익률 ${gain === null ? '–' : bcPc(gain / (z.qty * z.price) * 100)}</span>`);
  }
  // 손익 칸(잠금 해제 + 실시간): 확정 + 지금 값으로 친 보유분
  function bcNumbers(kind, d, price) {
    if (kind === 'daily') {
      const eq = price ? d.cash + d.btc * price : null;
      return `<p>지금까지 ${eq === null ? '–' : `${bcGain(eq - d.base)} <span class="muted">· 지금 평가 ${usd(eq)}</span>`} <span class="muted">· ${d.btc} BTC + 현금 ${usd(d.cash)}</span></p>`;
    }
    const p = d.pos, s = p && p.side === '롱' ? 1 : -1, open = p && price ? bcOpen(p, price) : 0, known = !p || price;
    const after = known ? bcGain(d.eq - d.base + open) : '–', before = d.before == null ? '' : known ? bcGain(d.before + (p ? s * p.qty * (price - p.raw) : 0)) : '–';
    const all = bcNet(`지금까지 실제 손익${p ? ' (들고 있는 것 포함)' : ''}`, after, before);
    return kind === 'flow' ? all : `<div class="bc-nets">${all}${bcNet(`오늘 ${num(d.today.n)}번 실제 손익`, bcGain(d.today.after), bcGain(d.today.before))}</div>`;
  }
  // 10분 간격 자료는 차트와 어긋난다. 잠금 해제 중이면 차트가 받는 실시간 기록으로 건수·최근 거래를 덮어씀 (일봉은 하루 한 번이라 그대로)
  function bcLive(kind, x, q, d) {
    if (kind === 'daily' || !d || !x || x.error || d.seen * 1000 < Date.parse(x.seen) - 6e4) return [x, q];
    const all = d.trades.length < (kind === 'flow' ? 40 : 200), last = d.trades.slice(-5).reverse(), pc = v => Math.round(v / d.base * 10000) / 100;      // 꽉 차면 다 안 온 것이라 건수·승패·%는 올린 것
    const at = t => new Date(t * 1000 + 32400000).toISOString().slice(0, 19).replace('T', ' ');
    return [{ ...x, off: d.off, hold: d.pos ? d.pos.side : null, seen: new Date(d.seen * 1000).toISOString(),
      ...(all ? { n: d.trades.length, wins: d.trades.filter(t => t.pnl > 0).length, pct: pc(d.trades.reduce((a, t) => a + t.pnl, 0)) } : {}),
      ...(d.today ? { today: { ...x.today, date: d.today.day, n: d.today.n } } : {}),
      deals: last.map(t => ({ date: at(kind === 'flow' ? t.c : t.o).slice(0, 10), side: t.side, pct: Math.round(t.pnl / (t.qty * t.buy) * 10000) / 100, filled: t.filled })) },
      { ...q, base: d.base, deals: last.map(t => ({ at: at(t.o), out: t.c ? at(t.c) : null, qty: t.qty, fill: t.buy, sell: t.sell, pnl: t.pnl })) }];
  }
  // 봇 하나의 [손익 줄(실시간 손익이 없을 때), 거래 기록, 설명]. x = 공개분, q = 잠금분(잠기면 없음). 하루는 한국 09:00(UTC 자정)부터
  function bcDeals(x, q) {
    if (!x.deals.length) return '<p class="muted">아직 끝난 거래가 없어요</p>';
    const cell = (k, v) => `<br><span class="lg-o"><span class="muted">${k}</span> <span class="mono">${v}</span></span>`;
    // 나온 날이 들어간 날과 같으면 시각만. 옛 자료에 나온 시각이 없으면 값만
    const when = (t, day) => t ? `${t.slice(0, 10) === day ? '' : `${esc(md(t.slice(0, 10)))} `}${esc(t.slice(11))} · ` : '';
    return `<div class="day">${x.deals.map((d, i) => { const z = q && q.deals[i];
      return `<div class="ord"><span><b>${esc(d.side)}</b>${d.filled ? ' <small class="muted">채움</small>' : ''}${z ? `${cell('들어감', when(z.at) + usd(z.fill))}${cell('나옴', when(z.out, z.at.slice(0, 10)) + usd(z.sell))}${cell('수량', `${z.qty.toFixed(3)} BTC`)}` : ` <small class="muted lg-o">${esc(md(d.date))}</small>`}</span>
        <span class="num">${z ? `손익 ${bcGain(z.pnl)}<br> ` : ''}수익률 ${bcPc(d.pct)}</span></div>`; }).join('')}</div>`;
  }
  const bcCount = (x, q) => `끝난 거래 ${num(x.n)}건${x.n ? `${q ? ` (${pct(x.pct, 1)})` : ''} · ${num(x.wins)}승 ${num(x.n - x.wins)}패` : ''}`;
  const bcTotal = (x, v) => v != null ? bcGain(v) : x.n ? bcPc(x.pct) : '–';
  const BC_BOTS = {
    scalp(x, q, now) {
      const t = x.today.date === new Date(now).toISOString().slice(0, 10) ? x.today : null;
      const today = t && t.n ? bcNet(`오늘 ${num(t.n)}번 실제 손익`, q ? bcGain(q.today) : bcPc(t.pct), q ? bcGain(q.before) : bcPc(t.before)) : `<p class="muted">${t ? '오늘 끝난 거래 없음' : '오늘 기록이 아직 없어요'}</p>`;
      return [`<div class="bc-nets">${bcNet('지금까지 실제 손익', bcTotal(x, q && q.pnl), q && q.gross != null ? bcGain(q.gross) : x.before != null && x.n ? bcPc(x.before) : '')}${today}</div>`,
        bcLine(x.off ? '꺼 둠' : t && t.halt ? '하루 3% 잃어서 쉬는 중' : '', bcCount(x, q), q && `시작 ${usd(q.base)}`) + bcDeals(x, q)
          + (x.days.length ? `<p class="muted">지난 하루: ${x.days.map(d => `<span class="lg-o">${esc(md(d.date))} ${num(d.n)}번 ${bcPc(d.pct)}</span>`).join(' ')}</p>` : ''),
        `${BC_COST}
과거 2주로 확인했을 때 35% 손해였던 규칙이라, 앞으로도 그런지 모의로 지켜보는 중이에요
롱은 오르면, 숏은 내리면 버는 거래예요
하루는 한국 09:00부터예요`];
    },
    flow(x, q) {   // 공개 %는 끝난 거래만
      return [bcNet('지금까지 실제 손익', bcTotal(x, q && q.after), q ? bcGain(q.before) : x.n ? bcPc(x.before) : ''),
        bcLine(x.off ? '꺼 둠' : x.halt ? '하루 5% 잃어서 쉬는 중' : '', bcCount(x, q), q && `시작 ${usd(q.base)}`) + bcDeals(x, q),
        `${BC_COST}
거래량이 늘며 사자(또는 팔자)가 쏠리고 값도 같은 쪽이면 따라 타요
2020~2026년 과거 확인에서 64% 손해였던 규칙이라 모의로만 봐요
롱은 오르면, 숏은 내리면 버는 거래예요${q ? '' : '\n%는 끝난 거래만 센 거예요'}`];
    },
    daily(x, q) {   // 하루 한 번(09:01) 판단. 12-25 줄은 설치하며 남긴 것이라 첫 판단은 12-26
      const last = x.deals[0] && x.deals[0].date === x.day ? x.deals[0].side : '';
      const line = (d, i) => { const z = q && q.deals[i];
        return `<div class="ord"><span><b>${esc(d.side)}</b> <small class="muted lg-o">${esc(md(d.date))}</small>${z ? `<br><span class="lg-o mono">${z.qty.toFixed(3)} BTC</span> <span class="lg-o">체결 값 <span class="mono">${usd(z.fill)}</span></span> <span class="lg-o">수수료 <span class="mono">${usd(z.fee)}</span></span>` : ''}</span><span class="num">그 뒤 ${num(d.target)}%</span></div>`; };
      return [`<p>지금까지 ${q ? bcGain(q.equity - q.base) : bcPc(x.pct)}${q ? ` <span class="muted">· ${q.btc} BTC + 현금 ${usd(q.cash)}</span>` : ''}</p>`,
        bcLine(x.day < '2026-12-26' ? '첫 판단 전, 12-26 09:01에 시작' : `${esc(md(x.day))} 판단: ${x.target ? `${num(x.target)}% 들고 있음` : '전부 현금'} · 오른 것 ${num(x.up)}/3 · ${last ? `${esc(last)}함` : '거래 없음'}`)
          + bcLine(`${num(x.n)}일 기록`, q && `시작 ${usd(q.base)}`, q && `09:00 값 ${usd(q.price)} 기준 ${pct(x.pct, 1)}`, `더 불리하게 체결됐다면 ${q ? usd(q.bad) : bcPc(x.bad)}`)
          + (x.deals.length ? `<div class="day">${x.deals.map(line).join('')}</div>` : '<p class="muted">아직 산 적이 없어요</p>'),
        `30·90·180일 전보다 오른 개수만큼(3분의 1씩) 사 두고, 내리면 팔아 현금으로 둬요
내리는 쪽에 걸지는 않아요
과거 확인에서 가장 잘된 거래 3번을 빼면 손해라 모의로만 봐요`];
    },
  };
  const BC_DOC = { scalp: ['btc', 'btcscalp'], flow: ['flow', 'btcflow'], daily: ['btcm', 'btcm'] };   // krlab.json 의 공개분·잠금분 이름
  // 초단타 칸은 전부 반대로 한 모의를 바로 옆에. 반대쪽이 없거나 깨져도 원본은 그대로
  function bcPair(out, m, s, live, price, now, stale) {
    const x = m.btcr, two = (a, b) => `<div class="bc-two"><div><h4>지금 초단타</h4>${a}</div><div><h4>반대로</h4>${b}</div></div>`;
    if (!x) return out;
    let top = '', log = '<p class="muted">반대 모의를 못 읽었어요</p>';
    if (!x.error) try {      // 반대쪽이 깨져도 원본 칸은 남김
      const d = live && live.rev, [y, q] = bcLive('scalp', x, s && s.btcrev, d), [head, deals] = BC_BOTS.scalp(y, q, now);
      top = d ? bcNumbers('scalp', d, price) : head;
      out.hold.rev = bcHold(d, x, s && s.btcrev, price, stale);
      const left = d && d.waiting != null ? d.waiting : x.waiting;
      const skipped = d && d.skipped != null ? d.skipped : x.skipped;
      log = '<div id="bc-hold-rev"></div>' + deals + (left ? `<p class="muted">${num(left)}건은 아직 계산 전</p>` : '') + (skipped ? `<p class="muted">들고 있는 중에 온 신호 ${num(skipped)}번은 건너뜀</p>` : '');
    } catch (e) { top = ''; log = '<p class="muted">반대 모의를 못 읽었어요</p>'; }
    return { ...out, num: two(out.num, top), log: two(out.log, log),
      src: `${out.src}
반대로: 지금 초단타가 팔고 나오는 순간 반대쪽으로 들어가요 (롱을 팔면 숏, 숏을 정리하면 롱)
반대로의 정리는 자기 자리에서 따로 해요 (+0.4% 익절 · -0.2% 손절 · 10분)
반대로는 들고 있거나 쉬는 1분에 온 신호를 건너뛰고, 수수료·밀림은 똑같이 빼요
'채움'은 이 규칙을 만들기 전 거래를 지난 시세로 계산한 거예요` };
  }
  // 초단타 학습 모의: 원래 규칙과 같은 거래끼리 나란히. x = 공개분(%), q = 잠금분(금액). 10분마다 올린 것만 씀
  // 초등학생도 읽게: 번 돈·잃은 돈은 말로 하고 값은 부호 없이. 잠긴 화면은 시작한 돈의 %
  const bcVerb = (a, b) => a < 0 && b < 0 ? (b > a ? '덜 잃었' : b < a ? '더 잃었' : '똑같이 잃었') : a > 0 && b > 0 ? (b > a ? '더 벌었' : b < a ? '덜 벌었' : '똑같이 벌었') : b > 0 ? '벌었' : b < 0 ? '잃었' : '본전이었';
  function bcLearnLine(v, z) {      // v·z 는 [원래 규칙, 학습]
    if (!v[1].n) return '학습은 아직 사고판 게 없어요';
    const [a, b] = [z[0].after, z[1].after], [pa, pb] = [0, 1].map(i => Math.round(z[i].after / v[i].n * 100) / 100), better = Math.sign(b - a);
    const fewer = v[1].n < v[0].n ? (better > 0 ? '덜 사고팔아서 ' : '덜 사고팔았는데 ') : '';
    return `학습은 ${fewer}${bcVerb(a, b)}${better * Math.sign(pb - pa) < 0 ? '지만' : '고'}, 한 번 할 때는 ${bcVerb(pa, pb)}어요`;
  }
  function bcLearn(x, q) {
    if (!x) return '';
    const title = '<h3>학습 모의 <small class="muted">초단타 조건을 20건마다 다시 고름</small></h3>';
    if (x.error) return `${title}<p class="muted">학습 모의 기록을 못 읽었어요</p>`;
    const size = v => q ? usd(Math.abs(v)) : `시작한 돈의 ${Math.abs(v).toFixed(2)}%`;
    const did = v => v > 0 ? '벌었음' : v < 0 ? '잃었음' : '본전';
    const side = (name, v, z, only, max) => `<div class="bc-cmp"><h4>${name}: ${num(v.n)}번${only} 사고팔았어요</h4>${v.n ? `<div class="bc-bar" aria-hidden="true"><i class="${sign(z.after)}" style="width:${max ? Math.abs(z.after) / max * 100 : 0}%"></i></div>
      <p class="bc-net"><span class="muted">지금까지 ${z.after > 0 ? '번' : '잃은'} 돈</span> <b class="mono ${sign(z.after)}">${size(z.after)}</b><br>한 번 할 때마다 평균 ${size(z.after / v.n)} ${did(z.after / v.n)}<br><small class="muted">수수료를 내기 전에는 ${size(z.before)} ${did(z.before)}</small></p>` : ''}</div>`;
    const part = (head, k) => { const v = x.sets[k], z = q ? q.sets[k] : v, max = Math.max(Math.abs(z[0].after), Math.abs(z[1].after));
      return `<p><b>${head}</b></p>${v[0].n ? side('원래 규칙', v[0], z[0], '', max) + side('학습', v[1], z[1], v[1].n < v[0].n ? '만' : '', max) : '<p class="muted">아직 없음</p>'}`; };
    const top = x.sets.all[0].n ? `<p class="bc-top"><b>${bcLearnLine(x.sets.all, (q || x).sets.all)}</b>${x.old ? ' <small class="muted">(소급 계산 포함)</small>' : ''}</p>` : '';
    return `${title}${top}${x.stuck ? `<div class="notice bad" role="alert">⚠ 거래 ${num(x.stuck)}건이 1시간 넘게 계산되지 않았어요. 예약 작업 btc-learn 을 확인하세요</div>` : ''}
      <p><span class="muted">지금 쓰는 조건 (${num(x.first)}~${num(x.last)}번째 거래):</span> ${esc(x.rule)}</p>
      ${part('실시간만 (소급 제외)', 'live')}${part(`전체 ${num(x.n)}건${x.old ? ` (앞 ${num(x.old)}건은 소급: 지난 거래로 거꾸로 계산)` : ''}`, 'all')}
      <ul class="src bc-why">${bcWhy(`${x.waiting ? `${num(x.waiting)}건은 아직 계산 전이에요` : ''}
거래가 20건 쌓일 때마다 조건을 다시 골라 다음 20건에 써요
처음부터의 거래에서 실제 손익이 가장 나은 조건을 골라요
원래 규칙과 학습은 같은 거래를 놓고 비교한 거예요. 학습은 조건에 안 맞는 거래를 건너뛰어요
거래가 끝나고 30분쯤 뒤에 들어와요`)}</ul>`;
  }
  // 고르지 않은 봇이 멈춰도 보이게 경고는 세 봇 모두
  function bcWarn(m, live, fail, now) {
    const at = m ? Date.parse(m.at) : now, out = [m && fail ? `거래 기록 새로 받기 실패 (${fail})` : '', now - at > 36e5 ? `${kst(m.at)} 뒤로 새로 확인되지 않았어요` : ''];
    for (const [kind, [key]] of Object.entries(BC_DOC)) {
      const d = live && live[kind], x = m && m[key] || (kind !== 'daily' && d ? { seen: 0 } : null), name = BC_KINDS[kind].label;      // 올린 자료가 없으면 실시간 기록만으로
      if (!x) continue;
      if (x.error) out.push(`${name}: ${x.error}`);
      else if (kind === 'daily') out.push(x.day < new Date(at - 12e5).toISOString().slice(0, 10) ? `${name}: ${md(x.day)} 뒤로 판단 기록이 없어요. PC 와 예약 작업을 확인하세요` : '');   // 09:00(UTC 자정)에서 20분이 지났는데 그날 줄이 없으면 멈춘 것
      else {
        const seen = Math.max(x.seen ? Date.parse(x.seen) : 0, d ? d.seen * 1000 : 0);
        out.push(!(d ? d.off : x.off) && (d ? now : at) - seen > 6e5 ? `${name}: ${kst(new Date(seen).toISOString())} 뒤로 기록이 없어요. 꺼졌는지 확인하세요` : '');
      }
    }
    return out.filter(Boolean);
  }
  // 고른 봇의 { 손익, 거래 기록, 설명 }. s·live 는 잠기면 null
  function bcView(kind, m, s, live, price, fail, now, stale) {
    const d = live && live[kind], [pub, sec] = BC_DOC[kind];
    const out = { num: d ? bcNumbers(kind, d, price) : '', log: '', src: '', hold: {} }, slot = kind === 'daily' ? '' : `<div id="bc-hold-${kind}"></div>`;
    if (slot) out.hold[kind] = bcHold(d, m && m[pub] && !m[pub].error ? m[pub] : null, s && s[sec], price, stale);
    const none = t => ({ ...out, log: `${slot}<p class="muted">${t}</p>` });
    if (!m) return none(fail ? `거래 기록을 못 받았어요 (${esc(fail)})` : '거래 기록을 받는 중…');
    if (!m[pub]) return none('아직 올라온 거래 기록이 없어요');
    if (m[pub].error) return none('거래 기록을 못 읽었어요');
    const [x, q] = bcLive(kind, m[pub], s && s[sec], d), [head, log, src] = BC_BOTS[kind](x, q, now), fresh = kind !== 'daily' && d && q;
    const one = { ...out, num: out.num || head, log: slot + log, src: `${src}\n${fresh ? `거래 기록은 매매 몇 초 뒤 반영` : `거래 기록은 ${kst(m.at)} 기준, 10분쯤 늦을 수 있어요`} · 마지막 기록 ${esc(kst(x.seen))}` };
    if (kind !== 'scalp') return one;
    const pair = bcPair(one, m, s, live, price, now, stale);
    let learn;      // 학습 칸이 깨져도 원본 칸은 남김
    try { learn = bcLearn(m.btcl, s && s.btclearn); } catch (e) { learn = '<p class="muted">학습 모의를 못 읽었어요</p>'; }
    return { ...pair, log: pair.log + learn };
  }
  const bcPut = (id, html) => { const e = el(id); if (e.bcHtml !== html) { e.bcHtml = html; e.innerHTML = html; } };   // 1초마다 부르므로 바뀔 때만 다시 그림
  function bcDraw() {
    if (!el('dt-btc').firstChild) return;
    const now = Date.now(), price = bcBars.length ? bcBars[bcBars.length - 1].close : 0, open = !!password || DEMO, live = open ? bcData : null, demo = DEMO && demoBcDoc();
    if (bcSeries) bcSeries.setMarkers(bcMarkers(bcKind, live, bcBars.length ? bcBars[0].time : undefined));
    const doc = demo ? demo.open : krlab;
    let v;
    try { v = bcView(bcKind, doc, demo ? demo.money : open ? krlabFull : null, live, price, krFail, now, !DEMO && now - bcPriceAt > 30000); }
    catch (e) { v = { num: '', log: '<p class="muted">거래 기록의 형식이 달라요</p>', src: '', hold: {} }; }
    let warn;      // 기록 칸이 깨져도 경고는 따로
    try { warn = bcWarn(doc, live, krFail, now); } catch (e) { warn = ['거래 기록의 형식이 달라 봇이 멈췄는지 확인하지 못했어요']; }
    bcPut('bc-warn', warn.map(t => `<div class="notice bad" role="alert">⚠ ${esc(t)}</div>`).join(''));
    bcPut('bc-num', v.num); bcPut('bc-log', v.log);
    for (const [k, html] of Object.entries(v.hold)) if (el(`bc-hold-${k}`)) bcPut(`bc-hold-${k}`, html);      // 시세마다 끝난 거래 목록은 다시 안 그림
    bcPut('bc-src', bcWhy(`${v.src}\n가상 돈이라 실제 주문은 없어요${open ? '' : '\n매수·매도 화살표와 금액은 무한매수 탭에서 잠금 해제하면 보여요'}`));
    const notes = [!price ? '시세를 받는 중…' : !DEMO && now - bcPriceAt > 30000 ? '⚠ 시세 연결이 끊겼어요. 다시 접속하는 중' : `지금 ${usd(price)}`];
    if (open && !DEMO && now - bcFeedAt > 20000) notes.push(bcFeedAt ? '⚠ 실시간 기록을 못 받고 있어요 (PC 의 btc-live)' : '실시간 기록을 받는 중…');
    else if (live && !live[bcKind]) notes.push('⚠ 실시간 기록을 못 읽었어요');
    el('bc-stat').textContent = notes.join(' · ');
    el('bc-nochart').textContent = bcChart ? '' : bcLibFail || '차트를 불러오는 중…';
  }
  function bcShow(bars) {
    bcBars = bars;
    if (bcSeries) bcSeries.setData(bars);
    bcPriceAt = Date.now();
  }
  async function bcPrices(kind) {
    const j = await (await fetch(BC_KINDS[kind].rest, { cache: 'no-store', signal: AbortSignal.timeout(10000) })).json();
    if (kind !== bcKind) return;
    const bar = (t, o, h, l, c) => ({ time: bcTime(kind, t), open: +o, high: +h, low: +l, close: +c });
    bcShow(kind !== 'daily' ? j.map(k => bar(k[0] / 1000, k[1], k[2], k[3], k[4])) : j.data.ohlc.map(r => bar(+r.timestamp, r.open, r.high, r.low, r.close)));
  }
  function bcStream() {
    if (bcKind === 'daily' || bcSock || !bcBars.length) return;
    const kind = bcKind, sock = bcSock = new WebSocket(BC_KINDS[kind].ws);
    sock.onmessage = e => {
      const k = JSON.parse(e.data).k;
      if (bcSock !== sock || !k) return;
      const bar = { time: bcTime(kind, k.t / 1000), open: +k.o, high: +k.h, low: +k.l, close: +k.c }, last = bcBars[bcBars.length - 1];
      if (bar.time < last.time) return;
      if (bar.time === last.time) bcBars[bcBars.length - 1] = bar; else bcBars.push(bar);
      if (bcSeries) bcSeries.update(bar);
      bcPriceAt = Date.now();
    };
    sock.onclose = () => { if (bcSock === sock) bcSock = null; };
  }
  function bcSelect(kind) {
    bcKind = kind; bcBars = []; bcNext = 0;
    if (bcSock) { bcSock.close(); bcSock = null; }
    if (bcChart) { bcSeries.setMarkers([]); bcSeries.setData([]); bcChart.applyOptions({ timeScale: { timeVisible: kind !== 'daily' } }); }
    for (const b of el('dt-btc').querySelectorAll('button[data-k]')) b.setAttribute('aria-pressed', b.dataset.k === kind);
    bcDraw();
  }
  function bcCard() {   // 차트 도구가 없어도 거래 기록은 보이게 카드부터
    const box = el('dt-btc');
    box.innerHTML = `<section class="card"><h2>비트코인 실시간 차트 <span class="pill idle">모의</span></h2>
      <div id="bc-warn"></div><div class="bc-tabs">${Object.entries(BC_KINDS).map(([k, x]) => `<button type="button" data-k="${k}">${x.name}</button>`).join('')}</div>
      <p class="muted" id="bc-stat"></p><p class="muted" id="bc-nochart"></p><div id="bc-chart"></div>
      <p class="src">↑ 빨강 = 산 것, ↓ 파랑 = 판 것 · 초단타·수급 추세는 바이낸스 선물, 일봉은 비트스탬프 값 · 차트: <a href="https://www.tradingview.com/" target="_blank" rel="noopener">TradingView Lightweight Charts</a></p>
      <div id="bc-num"></div>
      <h3>거래 기록</h3><div id="bc-log"></div><ul class="src bc-why" id="bc-src"></ul></section>`;
    for (const b of box.querySelectorAll('button[data-k]')) b.onclick = () => bcSelect(b.dataset.k);
    bcSelect(bcKind);
  }
  function bcMake() {
    const css = getComputedStyle(document.documentElement), v = n => css.getPropertyValue(n).trim();
    el('bc-chart').style.height = '320px';
    bcChart = LightweightCharts.createChart(el('bc-chart'), { autoSize: true, layout: { background: { color: 'transparent' }, textColor: v('--muted') || '#888' },
      grid: { vertLines: { visible: false }, horzLines: { color: v('--line') || '#8884' } }, rightPriceScale: { borderVisible: false }, timeScale: { borderVisible: false, timeVisible: bcKind !== 'daily' } });
    bcSeries = bcChart.addCandlestickSeries({ upColor: '#e5484d', downColor: '#2f6fed', borderVisible: false, wickUpColor: '#e5484d', wickDownColor: '#2f6fed' });
    bcSeries.setData(bcBars);
  }
  function bcLoadLib() {
    return new Promise((ok, fail) => {
      const s = document.createElement('script');
      s.src = BC_LIB; s.integrity = BC_SRI; s.crossOrigin = 'anonymous';
      s.onload = ok; s.onerror = () => { s.remove(); fail(new Error('차트 도구를 못 받음')); };
      document.head.appendChild(s);
    });
  }
  function demoBc(now, kind) {   // 지어낸 숫자
    const step = BC_KINDS[kind].step || 86400, bars = [...Array(120)].map((_, i) => { const t = now - (119 - i) * step, o = 50000 + Math.sin(i / 9) * 180, c = 50000 + Math.sin((i + 1) / 9) * 180; return { time: bcTime(kind, t), open: o, high: Math.max(o, c) + 30, low: Math.min(o, c) - 30, close: c }; });
    const data = { scalp: { base: 1000, eq: 996.5, seen: now, off: false, today: { day: new Date(now * 1000).toISOString().slice(0, 10), n: 2, before: 1.2, after: -1.5 }, pos: { side: '숏', t: now - 300, price: 50040, qty: 0.019 },
        trades: [{ o: now - 4800, c: now - 4500, side: '롱', buy: 49900, sell: 50060, qty: 0.019, pnl: 1.6 }, { o: now - 2400, c: now - 2100, side: '숏', buy: 50120, sell: 50230, qty: 0.019, pnl: -3.1 }] },
      daily: { base: 1000, cash: 330, btc: 0.0135, fills: [{ day: bcTime('daily', now - 20 * 86400), side: '매수', price: 49600, qty: 0.0135 }] },
      flow: { base: 1000, eq: 1011.2, seen: now, off: false, before: 14.5, pos: { side: '롱', t: now - 18000, price: 49950, raw: 49940, qty: 0.02 },
        trades: [{ o: now - 260000, c: now - 140000, side: '숏', buy: 50400, sell: 49700, qty: 0.019, pnl: 12.1 }] } };
    data.rev = { ...data.scalp, eq: 991.2, before: -1.9, today: { ...data.scalp.today, before: -1.9, after: -4.6 }, pos: null,
      trades: data.scalp.trades.map(t => { const o = t.c, c = o + 150, side = t.side === '롱' ? '숏' : '롱', sell = t.buy + (side === '롱' ? 1 : -1) * 200;      // 반대쪽은 나오는 시각·값이 따로
        return { ...t, o, c, side, sell, pnl: Math.round(((side === '롱' ? 1 : -1) * (sell - t.buy) * t.qty - 1.3) * 100) / 100, filled: true }; }) };
    data.scalp.before = 1.2; data.scalp.pos.raw = data.scalp.pos.price;
    return { bars, data };
  }
  function demoBcDoc() {   // 지어낸 숫자. 초단타·수급 추세의 건수·거래는 demoBc 로 덮임
    const now = Date.now(), at = new Date(now).toISOString(), date = at.slice(0, 10), day = n => new Date(now - n * 864e5).toISOString().slice(0, 10);
    const learn = (a, b, c, d) => [{ n: 45, before: a, after: b }, { n: 21, before: c, after: d }], few = (a, b, c, d) => [{ n: 5, before: a, after: b }, { n: 2, before: c, after: d }];
    return { open: { at, btcl: { name: 'btclearn', error: null, n: 45, old: 40, first: 41, last: 60, rule: '숏만 + 5분 흐름 0.3% 미만 / 익절 0.6% · 손절 0.3% · 최대 15분', waiting: 1, stuck: 0, sets: { all: learn(-1.1, -7.2, 0.4, -2.5), live: few(0.3, -0.4, 0.5, 0.2) } }, btcr: { name: 'btcrev', error: null, off: false, n: 2, wins: 0, pct: -0.88, before: -0.19, hold: null, seen: at, today: { date, n: 2, pct: -0.46, before: -0.19, halt: false }, days: [], deals: [] }, btc: { name: 'btcscalp', error: null, off: false, n: 2, wins: 1, pct: -0.15, hold: '숏', seen: at, today: { date, n: 2, pct: -0.15, before: 0.12, halt: false }, days: [{ date: day(1), n: 10, pct: -0.2 }], deals: [] },
        flow: { name: 'btcflow', error: null, off: false, n: 1, wins: 1, pct: 1.21, before: 1.4, hold: '롱', halt: false, seen: at, deals: [] },
        btcm: { name: 'btcm', error: null, day: date, n: 20, up: 2, target: 67, pct: 0.5, bad: 0.3, seen: at, deals: [{ date: day(20), side: '매수', target: 67 }] } },
      money: { btclearn: { sets: { all: learn(-11, -72, 4, -25), live: few(3, -4, 5, 2) } }, btcscalp: { base: 1000, deals: [] }, btcrev: { base: 1000, deals: [] }, btcflow: { base: 1000, deals: [] },
        btcm: { base: 1000, equity: 1005, bad: 1003, cash: 330, btc: 0.0135, price: 50000, deals: [{ qty: 0.0135, fill: 49600, fee: 0.33 }] } } };
  }
  async function bcFeed() {
    const box = (await (await fetch(`${BC_URL}?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(8000) })).json()).secret, pw = password;
    if (!pw) return;
    if (box.mac !== bcMac) {
      const v = await decrypt(pw, box);
      if (password !== pw) return;      // 푸는 동안 다시 잠갔으면 버림
      bcData = v; bcMac = box.mac;
    }
    bcFeedAt = Date.now();
  }
  async function bcTick() {
    if (!password && !DEMO && bcData) { bcData = null; bcMac = ''; bcFeedAt = 0; bcDraw(); }      // 잠그면 바로 지움
    const box = el('dt-btc');
    if (document.hidden || !box.offsetParent) { if (bcSock) { bcSock.close(); bcSock = null; } return; }
    if (!box.firstChild) bcCard();
    if (bcLoading) return;
    bcLoading = true;
    try {
      if (!bcChart) {   // 기다리지 않음: 도구가 안 와도 시세와 거래 기록은 계속
        if (window.LightweightCharts) {
          try { bcMake(); } catch (e) { bcChart = bcSeries = null; el('bc-chart').innerHTML = ''; bcLibFail = '차트를 못 그렸어요. 다시 하는 중…'; }
        }
        else if (!bcLib) bcLib = bcLoadLib().catch(e => { bcLibFail = `${e.message}. 다시 받는 중…`; setTimeout(() => { bcLib = null; }, 5000); });
      }
      const now = Date.now();
      if (DEMO) { const d = demoBc(Math.floor(now / 1000), bcKind); bcData = d.data; bcShow(d.bars); }
      else {
        // 1분·1시간봉은 웹소켓이 조용할 때만 다시 받고, 일봉은 5초마다
        const jobs = [];   // 시세가 막혀도 거래 기록은 안 기다리게 같이
        if (now >= bcNext && (bcKind === 'daily' || now - bcPriceAt > 15000 || !bcBars.length)) { bcNext = now + 5000; jobs.push(bcPrices(bcKind).catch(() => {})); }
        if (password && now >= bcNextFeed) { bcNextFeed = now + 2500; jobs.push(bcFeed().then(bcDraw).catch(() => {})); }
        bcDraw();
        await Promise.all(jobs);
        bcStream();
      }
      bcDraw();
    } finally { bcLoading = false; }
  }
  setInterval(bcTick, 1000);
