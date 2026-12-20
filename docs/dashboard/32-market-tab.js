  function loadHeat() {
    if (heatLoaded) return;
    heatLoaded = true;
    const box = document.createElement('div');
    box.className = 'tradingview-widget-container';
    box.innerHTML = '<div class="tradingview-widget-container__widget"></div>';
    const sc = document.createElement('script');
    sc.src = 'https://s3.tradingview.com/external-embedding/embed-widget-stock-heatmap.js';
    sc.async = true;
    sc.textContent = JSON.stringify({
      dataSource: 'NASDAQ100', grouping: 'sector', blockSize: 'market_cap_basic', blockColor: 'change',
      exchanges: [], locale: 'kr', symbolUrl: '', colorTheme: dark() ? 'dark' : 'light',
      hasTopBar: true, isDataSetEnabled: true, isZoomEnabled: true, hasSymbolTooltip: true,
      isMonoSize: false, width: '100%', height: '100%',
    });
    box.appendChild(sc);
    el('heat').appendChild(box);
  }

  const fmt = (v, d = 2) => num(v) === null ? '–' : num(v).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
  const sgn = (v, s) => num(v) === null ? '–' : `${num(v) > 0 ? '+' : ''}${s}`;
  const isCmp = r => String(r.id || '').startsWith('cmp:');
  function renderMarket(m) {
    const rows = (m.rows || []).filter(r => !isCmp(r));
    // 선물은 받아 온 시각이 아니라 값이 정해진 시각(r.at)으로: 주말·휴장엔 마지막 거래 시각을 보여줌
    const lastAt = Math.max(0, ...rows.filter(r => !r.error && r.at).map(r => Date.parse(r.at))), lagS = Math.round((Date.now() - lastAt) / 1000);
    el('mkt-at').textContent = lastAt && lagS > 3 * 3600 ? `휴장 · 마지막 ${wdHm(lastAt)} (${agoLong(lagS)} 전)` : m.fetchedAt ? `${kst(m.fetchedAt)} 기준` : '';
    const pmax = Math.max(...rows.map(r => Math.abs(num(r.pct) || 0)), 0.01);
    el('mkt').innerHTML = `<div class="rl" aria-label="선물·환율 시세">${rows.map(r => r.error
      ? `<div><div class="n">${esc(r.name)}</div><span></span><div class="v muted">못 받았어요</div></div>`
      : `<div title="${r.at ? kst(r.at) : ''}"><div class="n">${esc(r.name)}<small class="mono"><span class="${sign(r.change)}">${fmt(r.price)}</span> ${sgn(r.change, fmt(r.change))}</small></div>
        <span><span class="hb10 ${num(r.change) >= 0 ? 'up' : 'down'}" style="width:${Math.abs(num(r.pct) || 0) / pmax * 100}%"></span></span>
        <div class="v mono ${sign(r.change)}">${sgn(r.pct, fmt(r.pct) + '%')}</div></div>`).join('')}</div>`;
  }
  function demoMarket() {
    const at = h => `2026-10-07T${h}:00+09:00`;
    return { fetchedAt: at('22:40'), rows: [
      { name: '코스피200 야간선물', price: 1055.2, change: -23.55, pct: -2.18, at: at('22:40') },
      { name: 'WTI 원유', price: 90.55, change: 1.11, pct: 1.24, at: at('22:30') },
      { name: 'S&P500 E-mini', price: 7839.5, change: -34.5, pct: -0.44, at: at('22:30') },
      { name: '나스닥100 E-mini', price: 31232.5, change: -250.75, pct: -0.80, at: at('22:30') },
      { id: 'usdkrw', name: '원/달러 환율', price: 1418.35, change: 3.2, pct: 0.23, at: at('22:39') },
      { id: 'jpykrw', name: '원/엔 환율 (100엔)', price: 935.12, change: -1.48, pct: -0.16, at: at('22:39') },
    ] };
  }
  // 전광판: 시장 탭 선물·환율 시세를 한 줄로 흘림 (같은 /api/market 응답). 같은 내용을 두 번 이어 붙여 끊김 없이 돌림
  let fxHtml = '';
  function renderFx(m) {
    livePx = {};
    for (const r of m.rows || []) if (isCmp(r) && !r.error && r.price) livePx[r.id.slice(4)] = { price: r.price, at: r.at };
    if (heroSym) renderStats();
    if (!usWeekend()) pollPerp();   // 실시간 SOXL이 오면 10초 안 기다리고 바로
    fxHtml = (m.rows || []).filter(r => !r.error && !isCmp(r)).map(r =>
      `<span><i>${esc(r.name)}</i> <b>${fmt(r.price)}</b> <span class="${sign(r.change)}">${sgn(r.change, fmt(r.change))} (${sgn(r.pct, fmt(r.pct) + '%')})</span></span>`).join('');
    renderTicker();
  }
  function renderTicker() {
    const one = fxHtml;
    const box = el('ticker'), track = el('track');
    box.hidden = !one;
    if (!one || track.dataset.html === one) return;
    track.dataset.html = one;
    track.innerHTML = `<div class="run">${one}</div><div class="run" aria-hidden="true" inert>${one}</div>`;
    updateLed();
    const sec = Math.max(12, track.firstChild.offsetWidth / 50);   // 초당 약 50px
    if (Math.abs(sec - (parseFloat(track.style.getPropertyValue('--dur')) || 0)) > 2) track.style.setProperty('--dur', `${sec.toFixed(0)}s`);   // 값만 조금 바뀔 땐 속도 그대로 (위치 튐 방지)
  }
  async function pollMarket() {
    clearTimeout(mktTimer);
    if (document.hidden) return;
    if (DEMO) { const m = demoMarket(); renderFx(m); if (marketOpen()) renderMarket(m); return; }
    try {
      const res = await fetch(`${LIVE}api/market?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(8000) });
      if (res.status === 404 && !marketOpen()) return;   // 봇이 띄운 페이지가 아님 → 환율 줄 숨긴 채 끝
      const m = await res.json();
      if (!res.ok) throw new Error(m.error || res.status);
      renderFx(m);
      if (marketOpen()) renderMarket(m);
    } catch (e) {
      fxHtml = ''; renderTicker();
      if (!marketOpen()) { mktTimer = setTimeout(pollMarket, MKT_MS); return; }
      if (!el('mkt').querySelector('table'))
        el('mkt').innerHTML = '<div class="err">선물 시세: 봇 PC 켜짐 + 잠금 해제 필요</div>';
    }
    mktTimer = setTimeout(pollMarket, MKT_MS);
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) pollMarket(); });
  // 탭 줄 오른쪽 칸: 평일은 SOXL(봇 실시간, 없으면 alt.json 종가), 주말은 바이낸스 SOXLUSDT 무기한 선물
  // 주말 = 뉴욕 금 20시(애프터 끝)~일 20시(토스 데이장 시작). shortcut: 미국 휴장일은 평일 취급, 필요하면 휴장일 목록 추가
  function usWeekend(t = new Date()) {
    const p = Object.fromEntries(new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', weekday: 'short', hour: 'numeric', hourCycle: 'h23' }).formatToParts(t).map(x => [x.type, x.value]));
    const h = +p.hour;
    return p.weekday === 'Sat' || (p.weekday === 'Fri' && h >= 20) || (p.weekday === 'Sun' && h < 20);
  }
  let perpTimer = null;
  async function pollPerp() {
    clearTimeout(perpTimer);
    if (document.hidden) return;
    try {
      if (!usWeekend()) {
        // 토스 현재가(cmp:SOXL)는 정규장 밖엔 종가에 멈춰 있어서, 데이장·프리·애프터 가격은 봇 호가 중간값으로
        let lv = null;
        try {
          const b = DEMO ? null : await (await fetch(`${LIVE}api/orderbook?symbol=SOXL&t=${Date.now()}`, { cache: 'no-store' })).json();
          const ask = b && b.asks && num(b.asks[0] && b.asks[0].price), bid = b && b.bids && num(b.bids[0] && b.bids[0].price);
          if (ask && bid) lv = { price: (ask + bid) / 2, at: b.fetchedAt };
        } catch (e) {}
        lv = lv || livePx.SOXL;
        const px = alt && alt.closes && alt.closes.SOXL;
        const now = lv ? num(lv.price) : px ? px[Object.keys(px).sort().pop()] : null, r = dayRate('SOXL', lv);
        el('perp').innerHTML = now ? `<small title="계좌 카드의 '오늘'은 토스 기준(애프터장 마감가 대비)이라 다를 수 있음">SOXL ${lv ? '실시간' : '종가'} · 정규장 종가 대비</small><br><b>${fmt(now)}</b> ${dropLv(r) ? dropBadge(r) : `<span class="${sign(r)}">${pct(r)}</span>`}` : '';
      } else {
        const r = DEMO ? { lastPrice: 98.4, priceChange: -2.1, priceChangePercent: -2.09 }
          : await (await fetch('https://fapi.binance.com/fapi/v1/ticker/24hr?symbol=SOXLUSDT', { cache: 'no-store', signal: AbortSignal.timeout(8000) })).json();
        el('perp').innerHTML = num(r.lastPrice) ? `<small>SOXLUSDT 24h (바이낸스)</small><br><b>${fmt(r.lastPrice)}</b> <span class="${sign(r.priceChange)}">${sgn(r.priceChangePercent, fmt(r.priceChangePercent) + '%')}</span>` : '';
      }
    } catch (e) { el('perp').innerHTML = ''; }   // 바이낸스 등이 막히거나 실패하면 칸을 숨김 (빈칸·옛 숫자 안 남김)
    el('perp').hidden = !el('perp').innerHTML;
    perpTimer = setTimeout(pollPerp, MKT_MS);
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) pollPerp(); });

