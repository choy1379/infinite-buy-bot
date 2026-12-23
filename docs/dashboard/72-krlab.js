  // ---- 국장 모의 실험실 (주문 없음): docs/dashboard/krlab.py 가 krlab-data 브랜치에 올림.
  //      성적표 줄은 39-league.js, 카드는 '오르는 날만'(krlev). 체결가·평단가·수량은 암호문이라 잠금 해제했을 때만
  let krMac = null, krFail = '';
  function krlabHtml(m, s, fail, now) {
    const head = '<h2>국장 모의: 레버리지만 사기 <span class="pill idle">모의 · 실제 주문 아님</span></h2>';
    const card = body => `<section class="card">${head}${body}</section>`, muted = t => `<p class="muted" style="margin:0">${t}</p>`;
    if (!m) return card(muted(fail ? `기록을 못 받았어요 (${esc(fail)})` : '불러오는 중…'));
    const x = m.rules.find(r => r.name === 'krlev'), warn = [...m.rules.filter(r => r.error).map(r => `${KRLAB[r.name] || r.name}: ${r.error}`), fail ? `새로 받기 실패 (${fail})` : '',
      now - Date.parse(m.at) > 36e5 ? `${kst(m.at)} 뒤로 새로 확인되지 않았어요` : ''].filter(Boolean).map(t => `<div class="notice bad" role="alert">⚠ ${esc(t)}</div>`).join('');
    if (!x || x.error) return card(warn || muted('기록이 없어요'));
    const today = new Date(now + 9 * 36e5).toISOString().slice(0, 10), mine = s && s.krlev;
    // 업로드는 10분 간격: 갭 판단 이유가 올라온 날만 '거래 없음'이라고 말한다
    const none = x.deals.some(d => d.date === today) ? '' : x.day.date === today && x.day.reason ? `<p style="margin:0 0 8px"><b>오늘 거래 없음</b> <small class="muted">${esc(x.day.reason)}</small></p>`
      : '<p class="muted" style="margin:0 0 8px">오늘 판단 기록이 아직 없어요 (09:01 전, 휴장, 또는 갱신 전)</p>';
    const won = v => `${Number(v).toLocaleString('en-US')}원`;
    const rows = x.deals.map((d, i) => { const q = mine && mine.deals[i];
      return `<tr><th scope="row">${esc(md(d.date))} ${esc(d.symbol)}<br><small class="muted">${d.open ? '보유 중' : '팔았음'}</small></th>${q ? `<td class="num mono">${won(q.fill)}</td><td class="num mono">${won(q.avg)}</td><td class="num mono">${num(q.qty)}주</td>` : `<td colspan="3" class="muted">${password ? '아직 못 풀었어요' : '무한매수 탭에서 잠금 해제'}</td>`}</tr>`; }).join('');
    return card(`${warn}${none}${rows ? `<div class="table-wrap"><table><thead><tr><th>날짜·종목</th><th class="num">매수 체결가</th><th class="num">평단가</th><th class="num">수량</th></tr></thead><tbody>${rows}</tbody></table></div>` : muted('아직 산 적이 없어요')}
      <p class="src">코스닥150 이 1.5% 이상 올라 시작한 날만 233740 을 가상으로 삽니다. 모의는 한 번에 체결돼 체결가와 평단가가 같아요.</p>`);
  }
  function renderKrlab() {
    const box = el('dt-krlab');
    if (!password || (krlab && !krlab.secret)) krlabFull = krMac = null;
    else if (krlab && krMac !== krlab.secret.mac) {
      const mac = krMac = krlab.secret.mac;
      krlabFull = null;
      decrypt(password, krlab.secret).then(v => { if (password && krMac === mac) { krlabFull = v; renderKrlab(); if (data && data.daytrade) renderDaytrade(); } }, () => {});
    }
    try { box.innerHTML = krlabHtml(krlab, DEMO ? demoKrlab().money : password ? krlabFull : null, krFail, Date.now()); } catch (e) { box.innerHTML = krlabHtml(null, null, '형식이 달라요', 0); }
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
    const at = new Date().toISOString(), day = { date: at.slice(0, 10), gapPct: '0.40', reason: '갭 +0.40% < ±1.5%, 안 삼' };
    const R = (name, n, wins, pct) => ({ name, error: null, n, wins, losses: n - wins, pct, day, deals: n ? [{ date: '2027-01-15', symbol: '233740', open: false }] : [] });
    return { open: { at, rules: [R('krlev', 2, 1, 0.8), R('krgap1', 3, 2, 1.1)] }, money: { krlev: { pnl: 8000, deals: [{ fill: 12340, avg: 12340, qty: 80 }] }, krgap1: { pnl: 11000, deals: [] } } };
  }
