  // ---- 비트코인 실시간 차트 (모의 세 봇): 가격은 거래소 공개 시세, 화살표·금액은 docs/dashboard/btclive.py 가 주는 암호문(잠금 해제 때만)
  const BC_URL = 'https://moonz.tail2383cb.ts.net/btc';
  const BC_LIB = 'https://cdn.jsdelivr.net/npm/lightweight-charts@4.2.3/dist/lightweight-charts.standalone.production.js';
  const BC_SRI = 'sha256-x92oB9ZiqVs9JXEZ7TFc7GaeO99ars51xICjkwfyNUA=';   // 비밀번호를 넣는 페이지라 바뀐 파일은 안 씀
  const BC_KINDS = {
    scalp: { name: '초단타 · 1분', label: '초단타', step: 60, rest: 'https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=1m&limit=1000', ws: 'wss://fstream.binance.com/market/ws/btcusdt@kline_1m' },
    flow: { name: '수급 추세 · 1시간', label: '수급 추세', step: 3600, rest: 'https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=1h&limit=1000', ws: 'wss://fstream.binance.com/market/ws/btcusdt@kline_1h' },
    daily: { name: '1·3·6개월 · 일봉', label: '1·3·6개월', rest: 'https://www.bitstamp.net/api/v2/ohlc/btcusd/?step=86400&limit=365' },
  };
  let bcKind = 'scalp', bcLib = null, bcChart = null, bcSeries = null, bcBars = [], bcSock = null, bcData = null, bcMac = '';
  let bcPriceAt = 0, bcFeedAt = 0, bcNext = 0, bcNextFeed = 0, bcLoading = false;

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
  // 손익 칸: 확정 + 지금 값으로 친 보유분 (초단타의 나갈 때 수수료·밀림 0.07% 포함)
  function bcNumbers(kind, data, price) {
    const d = data && data[kind];
    if (!d) return `<p class="muted">${d === undefined && kind === 'flow' ? `${BC_KINDS[kind].label} 거래는 서버 PC 의 btc-live 를 다시 켜면 보여요` : `${BC_KINDS[kind].label} 기록을 못 읽었어요`}</p>`;
    const gain = v => `<b class="mono ${sign(v)}">${v > 0 ? '+' : ''}${usd(v)}</b>`;
    if (kind === 'daily') {
      const eq = price ? d.cash + d.btc * price : null;
      return `<p>지금 평가 ${eq === null ? '–' : `<b class="mono">${usd(eq)}</b> (${gain(eq - d.base)})`} <span class="muted">· ${d.btc} BTC + 현금 ${usd(d.cash)}${d.fills.length ? '' : ' · 아직 산 적이 없어 화살표가 없어요'}</span></p>`;
    }
    if (kind === 'flow') {
      const p = d.pos, s = p && p.side === '롱' ? 1 : -1, known = !p || price;
      const before = d.before + (p && price ? s * p.qty * (price - p.raw) : 0), after = d.eq - d.base + (p && price ? s * p.qty * (price - p.price) - p.qty * price * 0.0007 : 0);
      const last = d.trades[d.trades.length - 1];
      return `<p>지금 방향 <b>${p ? esc(p.side) : '빈손'}</b> <span class="muted">· 지금까지(들고 있는 것 포함) 비용 전</span> ${known ? gain(before) : '–'} <span class="muted">/ 비용 뒤</span> ${known ? gain(after) : '–'}</p>
        <p class="muted">${p ? `${p.qty.toFixed(3)} BTC, ${usd(p.price)} 에 들어감` : '지금 들고 있는 것 없음'}${last ? ` · 마지막 거래 ${esc(last.side)} ${usd(last.buy)} → ${usd(last.sell)} ${gain(last.pnl)}` : ''}</p>`;
    }
    const p = d.pos, open = p && price ? (p.side === '롱' ? 1 : -1) * p.qty * (price - p.price) - p.qty * price * 0.0007 : 0;
    const last = d.trades[d.trades.length - 1];
    return `<p>지금까지${p ? '(들고 있는 것 포함)' : ''} ${gain(d.eq - d.base + open)} <span class="muted">· 오늘 ${num(d.today.n)}번, 비용 전</span> ${gain(d.today.before)} <span class="muted">/ 비용 뒤</span> ${gain(d.today.after)}</p>
      <p class="muted">${p ? `${esc(p.side)} 보유 중: ${p.qty.toFixed(3)} BTC, ${usd(p.price)} 에 들어감 → 지금 ${gain(open)}` : '지금 들고 있는 것 없음'}${last ? ` · 마지막 거래 ${esc(last.side)} ${usd(last.buy)} → ${usd(last.sell)} ${gain(last.pnl)}` : ''}</p>`;
  }
  function bcDraw() {
    const box = el('dt-btc');
    if (!box.firstChild) return;
    const price = bcBars.length ? bcBars[bcBars.length - 1].close : 0, open = !!password || DEMO;
    if (bcSeries) bcSeries.setMarkers(open ? bcMarkers(bcKind, bcData, bcBars.length ? bcBars[0].time : undefined) : []);
    el('bc-num').innerHTML = !open ? '<p class="muted">매수·매도 화살표와 금액은 무한매수 탭에서 잠금 해제하면 보여요</p>' : bcData ? bcNumbers(bcKind, bcData, price) : '<p class="muted">거래 기록을 받는 중…</p>';
    const stale = !DEMO && Date.now() - bcPriceAt > 30000, d = bcData && bcKind !== 'daily' && bcData[bcKind];
    const notes = [!price ? '시세를 받는 중…' : stale ? '⚠ 시세 연결이 끊겼어요. 다시 접속하는 중' : `지금 ${usd(price)}`];
    if (open && !DEMO && Date.now() - bcFeedAt > 20000) notes.push('⚠ 거래 기록을 못 받고 있어요 (PC 의 btc-live)');
    if (open && d) notes.push(d.off ? `${BC_KINDS[bcKind].label} 봇은 꺼 둠` : !DEMO && Date.now() / 1000 - d.seen > 600 ? `⚠ ${BC_KINDS[bcKind].label} 봇 기록이 10분 넘게 없어요` : '');
    el('bc-stat').textContent = notes.filter(Boolean).join(' · ');
  }
  function bcShow(bars) {
    bcBars = bars;
    bcSeries.setData(bars);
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
      bcSeries.update(bar);
      bcPriceAt = Date.now();
    };
    sock.onclose = () => { if (bcSock === sock) bcSock = null; };
  }
  function bcSelect(kind) {
    bcKind = kind; bcBars = []; bcNext = 0;
    if (bcSock) { bcSock.close(); bcSock = null; }
    bcSeries.setMarkers([]); bcSeries.setData([]);
    bcChart.applyOptions({ timeScale: { timeVisible: kind !== 'daily' } });
    for (const b of el('dt-btc').querySelectorAll('button[data-k]')) b.setAttribute('aria-pressed', b.dataset.k === kind);
  }
  function bcCard() {
    const box = el('dt-btc'), css = getComputedStyle(document.documentElement), v = n => css.getPropertyValue(n).trim();
    box.innerHTML = `<section class="card"><h2>비트코인 실시간 차트 <span class="pill idle">모의</span></h2>
      <div class="bc-tabs">${Object.entries(BC_KINDS).map(([k, x]) => `<button type="button" data-k="${k}">${x.name}</button>`).join('')}</div>
      <p class="muted" id="bc-stat"></p><div id="bc-num"></div><div id="bc-chart" style="height:320px"></div>
      <p class="src">↑ 빨강 = 산 것, ↓ 파랑 = 판 것 · 화살표와 손익은 매매 몇 초 뒤 반영 (위 카드들은 10분쯤 늦어요) · 초단타·수급 추세는 바이낸스 선물, 일봉은 비트스탬프 값 · 가상 돈이라 실제 주문은 없어요 · 차트: <a href="https://www.tradingview.com/" target="_blank" rel="noopener">TradingView Lightweight Charts</a></p></section>`;
    bcChart = LightweightCharts.createChart(el('bc-chart'), { autoSize: true, layout: { background: { color: 'transparent' }, textColor: v('--muted') || '#888' },
      grid: { vertLines: { visible: false }, horzLines: { color: v('--line') || '#8884' } }, rightPriceScale: { borderVisible: false }, timeScale: { borderVisible: false } });
    bcSeries = bcChart.addCandlestickSeries({ upColor: '#e5484d', downColor: '#2f6fed', borderVisible: false, wickUpColor: '#e5484d', wickDownColor: '#2f6fed' });
    for (const b of box.querySelectorAll('button[data-k]')) b.onclick = () => bcSelect(b.dataset.k);
    bcSelect(bcKind);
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
    const step = BC_KINDS[kind].step || 60, bars = [...Array(120)].map((_, i) => { const t = now - (119 - i) * step, o = 50000 + Math.sin(i / 9) * 180, c = 50000 + Math.sin((i + 1) / 9) * 180; return { time: bcTime(kind === 'daily' ? 'scalp' : kind, t), open: o, high: Math.max(o, c) + 30, low: Math.min(o, c) - 30, close: c }; });
    const data = { scalp: { base: 1000, eq: 996.5, seen: now, off: false, today: { day: new Date(now * 1000).toISOString().slice(0, 10), n: 2, before: 1.2, after: -1.5 }, pos: { side: '숏', t: now - 300, price: 50040, qty: 0.019 },
        trades: [{ o: now - 4800, c: now - 4500, side: '롱', buy: 49900, sell: 50060, qty: 0.019, pnl: 1.6 }, { o: now - 2400, c: now - 2100, side: '숏', buy: 50120, sell: 50230, qty: 0.019, pnl: -3.1 }] },
      daily: { base: 1000, cash: 1000, btc: 0, fills: [] },
      flow: { base: 1000, eq: 1011.2, seen: now, off: false, before: 14.5, pos: { side: '롱', t: now - 18000, price: 49950, raw: 49940, qty: 0.02 },
        trades: [{ o: now - 260000, c: now - 140000, side: '숏', buy: 50400, sell: 49700, qty: 0.019, pnl: 12.1 }] } };
    return { bars, data };
  }
  async function bcFeed() {
    const box = (await (await fetch(`${BC_URL}?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(8000) })).json()).secret, pw = password;
    if (!pw) return;
    if (box.mac !== bcMac) {
      const v = await decrypt(pw, box);
      if (password !== pw) return;      // 푸는 동안 다시 잠갔으면 버림
      bcData = v; bcMac = box.mac;
      renderKrlab();
    }
    bcFeedAt = Date.now();
  }
  async function bcTick() {
    if (!password && !DEMO && bcData) { bcData = null; bcMac = ''; bcFeedAt = 0; bcDraw(); }      // 잠그면 바로 지움
    const box = el('dt-btc');
    if (document.hidden || !box.offsetParent) { if (bcSock) { bcSock.close(); bcSock = null; } return; }
    if (bcLoading) return;
    bcLoading = true;
    try {
      if (!bcChart) { await (bcLib || (bcLib = bcLoadLib().catch(e => { bcLib = null; throw e; }))); bcCard(); }
      const now = Date.now();
      if (DEMO) { const d = demoBc(Math.floor(now / 1000), bcKind); bcData = d.data; bcShow(bcKind === 'daily' ? [] : d.bars); }
      else {
        // 1분·1시간봉은 웹소켓이 조용할 때만 다시 받고, 일봉은 5초마다
        if (now >= bcNext && (bcKind === 'daily' || now - bcPriceAt > 15000 || !bcBars.length)) { bcNext = now + 5000; await bcPrices(bcKind).catch(() => {}); }
        bcStream();
        if (password && now >= bcNextFeed) { bcNextFeed = now + 2500; await bcFeed().catch(() => {}); }
      }
      bcDraw();
    } catch (e) {
      if (!bcChart) box.innerHTML = `<section class="card"><h2>비트코인 실시간 차트</h2><p class="muted" style="margin:0">${esc(e.message)}. 다시 받는 중…</p></section>`;
    } finally { bcLoading = false; }
  }
  setInterval(bcTick, 1000);
