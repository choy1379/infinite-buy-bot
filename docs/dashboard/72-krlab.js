  // ---- 국장 모의 봇 4개 (주문 없음): docs/dashboard/krlab.py 가 krlab-data 브랜치에 올림. MAX 구독료 카드 아래.
  //      성적표 줄은 39-league.js. 금액·가격·수량은 암호문이라 잠금 해제했을 때만
  let krMac = null, krFail = '';
  function krlabHtml(m, s, fail, now) {
    const muted = t => `<p class="muted" style="margin:0">${t}</p>`, bad = t => `<div class="notice bad" role="alert">⚠ ${esc(t)}</div>`;
    const card = body => `<section class="card"><h2>국장 모의 봇 <span class="pill idle">모의</span></h2>${body}</section>`;
    if (!m) return card(muted(fail ? `기록을 못 받았어요 (${esc(fail)})` : '불러오는 중…'));
    const label = x => x.name === 'kr' ? '갭 따라가기' : (KRLAB[x.name] || x.name).replace('국장 ', ''), what = d => esc(d.name || d.symbol);
    const day = t => new Date(t + 9 * 36e5).toISOString().slice(0, 10), today = day(now);
    const won = v => `${Number(v).toLocaleString('en-US')}원`, gain = v => `<span class="${sign(v)}">${v > 0 ? '+' : ''}${won(v)}</span>`;
    const quiet = x => Date.parse(m.at) - Date.parse(x.seen) > 6e5;   // 봇은 몇 초마다 저장한다
    const warn = [fail ? `새로 받기 실패 (${fail})` : '', now - Date.parse(m.at) > 36e5 ? `${kst(m.at)} 뒤로 새로 확인되지 않았어요` : '',
      ...m.rules.map(x => x.error ? `${label(x)}: ${x.error}` : quiet(x) ? `${label(x)}: ${kst(x.seen)} 뒤로 기록이 없어요. 꺼졌는지 확인하세요` : '')].filter(Boolean).map(bad).join('');
    const rules = m.rules.filter(x => !x.error), money = x => s && s[x.name];
    // 봇 줄을 누르면 펼쳐지는 칸 (모양은 14-league.css 의 순위표 보유 칸). 잠겨 있으면 종목과 % 만
    const none = '<small class="muted">자료 없음</small>', bit = (k, v) => `<span class="lg-o">${k} ${v == null ? none : `<span class="mono">${v}</span>`}</span> `;
    const box = x => {
      const all = x.deals.map((d, i) => ({ ...d, q: money(x) && money(x).deals[i] })), mine = all.filter(d => d.date === today), list = mine.length ? mine : all;
      const line = ({ q, ...d }) => `<div class="ord"><span><b>${what(d)}</b>${q ? `<br>${bit('산 시각', q.at && `${esc(md(q.at.slice(0, 10)))} ${esc(q.at.slice(11))}`)}${bit('수량', `${num(q.qty)}주`)}<br>${bit('매수가', won(q.fill))}${d.open ? '' : bit('판 가격', q.sell == null ? null : won(q.sell))}` : ''}</span>
        <span class="num">${d.open ? '보유 중' : `${q ? `손익 <b class="mono">${gain(q.pnl)}</b><br>` : ''}수익률 ${d.pct == null ? none : `<span class="mono ${sign(d.pct)}">${pct(d.pct, 1)}</span>`}`}</span></div>`;
      return `<div class="day">${list.length ? list.map(line).join('') : '<div class="ord muted">아직 산 적이 없어요</div>'}</div>
        ${list.length ? `<small class="muted">${mine.length ? '오늘 거래' : '오늘은 거래가 없어 최근 거래'}. 수익률 = 손익 ÷ 산 금액 (수수료·세금 뺀 뒤)${money(x) ? '' : password ? '<br>금액·수량: 아직 못 풀었어요' : '<br>금액·수량은 무한매수 탭에서 잠금 해제하면 보여요'}</small>` : ''}`;
    };
    const row = x => {
      const q = money(x), w = x.warn, mine = x.deals.map((d, i) => ({ ...d, q: q && q.deals[i] })).filter(d => d.date === today), sold = mine.filter(d => !d.open);
      // 업로드는 10분 간격: 갭 판단 이유가 올라온 날만 '거래 없음'이라고 말한다
      const none = x.day.date === today && x.day.reason ? `거래 없음<br><small class="muted">${esc(x.day.reason)}</small>` : x.name === 'krsurge' && day(Date.parse(m.at)) === today ? '아직 산 것 없음' : '<span class="muted">판단 기록이 아직 없어요</span>';
      const did = mine.length ? `${mine.length}번 삼${q && sold.length ? `<br>${gain(sold.reduce((a, d) => a + d.q.pnl, 0))}` : ''}` : none;
      const total = x.n ? `${q ? `${gain(q.pnl)}<br>` : ''}<small>${pct(x.pct, 1)} · ${num(x.wins)}승 ${num(x.losses)}패</small>` : '<span class="muted">아직 없음</span>';
      const trouble = day(Date.parse(m.at)) !== today ? '' : w.n ? `오늘 ${w.error ? `오류 ${num(w.error)}번, ` : ''}경고 ${num(w.n - w.error)}번${w.limit ? ` (시세 호출 한도 ${num(w.limit)}번)` : ''}, 마지막 ${esc(w.last)}` : '오늘 오류 없음';
      return `<tr class="lg-row" data-p="${esc(x.name)}"><th scope="row"><button type="button" aria-expanded="${lgOpen.has(x.name)}">${esc(label(x))} <i aria-hidden="true">▾</i></button></th><td>${did}</td><td>${x.hold ? `${num(x.hold)}종목` : '없음'}</td><td class="num">${total}</td></tr>
        <tr class="basis lg-row" data-p="${esc(x.name)}"><td colspan="4" class="muted" style="font-size:0.78rem;padding-top:0">마지막 기록 ${esc(kst(x.seen))}${trouble ? ` · ${trouble}` : ''}</td></tr>
        <tr class="lg-hold" data-p="${esc(x.name)}"${lgOpen.has(x.name) ? '' : ' hidden'}><td colspan="4">${box(x)}</td></tr>`;
    };
    const deals = rules.flatMap(x => x.deals.map((d, i) => { const q = money(x) && money(x).deals[i];
      return `<tr><th scope="row">${esc(md(d.date))} ${what(d)}<br><small class="muted">${esc(label(x))} · ${d.open ? '보유 중' : '팔았음'}</small></th>${q ? `<td class="num mono">${won(q.fill)}</td><td class="num mono">${won(q.avg)}</td><td class="num mono">${num(q.qty)}주</td><td class="num mono">${q.pnl == null ? '–' : gain(q.pnl)}</td>` : `<td colspan="4" class="muted">${password ? '아직 못 풀었어요' : '무한매수 탭에서 잠금 해제'}</td>`}</tr>`; })).join('');
    return card(`${warn}${rules.length ? `<div class="table-wrap"><table><thead><tr><th>봇</th><th>오늘</th><th>보유</th><th class="num">지금까지</th></tr></thead><tbody>${rules.map(row).join('')}</tbody></table></div>` : ''}
      <details class="more" data-fold="krlab"${openAttr('krlab')}><summary>최근 거래 (봇마다 5건까지)</summary>${deals ? `<div class="table-wrap"><table><thead><tr><th>날짜·종목</th><th class="num">매수 체결가</th><th class="num">평단가</th><th class="num">수량</th><th class="num">손익</th></tr></thead><tbody>${deals}</tbody></table></div>` : muted('아직 산 적이 없어요')}
      <p class="src">모의는 한 번에 체결돼 체결가와 평단가가 같아요.</p></details>
      <p class="src">가상 돈이라 실제 주문은 없어요 · ${kst(m.at)} 기준, 10분쯤 늦을 수 있어요${s ? '' : ' · 금액은 잠금 해제하면 보여요'}</p>`);
  }
  function renderKrlab() {
    if (!password || (krlab && !krlab.secret)) krlabFull = krMac = null;
    else if (krlab && krMac !== krlab.secret.mac) {
      const mac = krMac = krlab.secret.mac;
      krlabFull = null;
      decrypt(password, krlab.secret).then(v => { if (password && krMac === mac) { krlabFull = v; renderKrlab(); if (data && data.daytrade) renderDaytrade(); } }, () => {});
    }
    const box = el('dt-kr');
    try { box.innerHTML = krlabHtml(krlab, DEMO ? demoKrlab().money : password ? krlabFull : null, krFail, Date.now()); } catch (e) { box.innerHTML = krlabHtml(null, null, '형식이 달라요', 0); }
    box.onclick = ev => {
      const key = (ev.target.closest('tr.lg-row') || { dataset: {} }).dataset.p;
      if (!key) return;
      const [top, , hold] = box.querySelectorAll(`tr[data-p="${key}"]`), open = !lgOpen.has(key);
      lgOpen[open ? 'add' : 'delete'](key);
      hold.hidden = !open;
      top.querySelector('button').setAttribute('aria-expanded', open);
    };
  }
  async function loadKrlab() {
    if (DEMO) krlab = demoKrlab().open;
    else try {
      const r = await fetch(`${source('krlab-data', 'krlab.json')}?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
      if (!r.ok) throw new Error(r.status === 404 ? '파일 없음' : `HTTP ${r.status}`);
      krlab = await r.json(); krFail = '';
    } catch (e) { krFail = e.message; }
    renderKrlab();
    if (data && data.daytrade) renderDaytrade();   // 성적표 줄
  }
  function demoKrlab() {   // 지어낸 숫자
    const at = new Date().toISOString(), today = new Date(Date.now() + 9 * 36e5).toISOString().slice(0, 10), day = { date: today, gapPct: '0.40', reason: '갭 +0.40% < ±1.5%, 안 삼' };
    const R = (name, n, wins, pct, deals = [], x = {}) => ({ name, error: null, n, wins, losses: n - wins, pct, hold: deals.filter(d => d.open).length, seen: at, warn: { n: 0, limit: 0, error: 0, last: null }, day, deals, ...x });
    return { open: { at, rules: [R('kr', 0, 0, null), R('krlev', 2, 1, 0.8, [{ date: '2027-01-15', symbol: '233740', open: false, pct: 0.81 }]), R('krgap1', 3, 2, 1.1),
        R('krsurge', 4, 1, -0.5, [{ date: today, symbol: '000001', name: '예시전자', open: true }, { date: today, symbol: '000002', name: '예시화학', open: false, pct: -1.06 }], { day: { date: null, reason: null }, warn: { n: 3, limit: 2, error: 0, last: '10:15' } })] },
      money: { kr: { pnl: 0, deals: [] }, krlev: { pnl: 8000, deals: [{ fill: 12340, avg: 12340, qty: 80, pnl: 8000, sell: 12460, at: '2027-01-15 09:01' }] }, krgap1: { pnl: 11000, deals: [] },
        krsurge: { pnl: -25000, deals: [{ fill: 45600, avg: 45600, qty: 10, pnl: null, sell: null, at: `${today} 10:20` }, { fill: 7890, avg: 7890, qty: 50, pnl: -4200, sell: 7820, at: `${today} 09:25` }] } } };
  }
