  // ---- 국장 모의 봇 4개·미장 모의 봇 6개 (주문 없음, 카드 두 장): docs/dashboard/krlab.py 가 krlab-data 브랜치에 올림. MAX 구독료 카드 아래.
  //      금액·가격·수량(미장은 종목도)은 암호문이라 잠금 해제했을 때만
  let krMac = null, krFail = '';
  function krlabHtml(m, s, fail, now, us = false) {
    const muted = t => `<p class="muted" style="margin:0">${t}</p>`, bad = t => `<div class="notice bad" role="alert">⚠ ${esc(t)}</div>`;
    const card = body => `<section class="card"><h2>${us ? '미장' : '국장'} 모의 봇 <span class="pill idle">모의</span></h2>${body}</section>`;
    if (!m) return card(muted(fail ? `기록을 못 받았어요 (${esc(fail)})` : '불러오는 중…'));
    const all = us ? (m.us || []).filter(x => x.name !== 'us' || !(data && data.daytradeLog && data.daytradeLog.paper === false)) : m.rules;   // 갭 봇이 실전이면 모의 줄은 옛 기록이라 뺌
    if (!all.length) return card(muted('아직 올라온 기록이 없어요'));
    const label = x => (us ? LAB_NAME : KRLAB)[x.name] || '갭 따라가기', what = d => esc(d.name || d.symbol || (d.q && d.q.symbol) || '종목은 잠금 해제하면 보여요');
    const day = t => us ? new Date(t).toLocaleDateString('en-CA', { timeZone: 'America/New_York' }) : new Date(t + 9 * 36e5).toISOString().slice(0, 10), today = day(now);   // 미장은 뉴욕 날짜라 아침에도 간밤 장이 '오늘'
    const won = v => us ? usd(v) : `${Number(v).toLocaleString('en-US')}원`, gain = v => `<span class="${sign(v)}">${v > 0 ? '+' : ''}${won(v)}</span>`;
    // 국장 봇은 몇 초마다 저장한다. 미장 봇은 장이 끝나면 저장을 멈추므로 다른 미장 봇과 견준다
    // shortcut: 미장 봇이 한꺼번에 멈추면 여기선 모른다 (마지막 기록 시각만 보임). 필요하면 장 시간표로 견줄 것
    const base = us ? Math.max(...all.filter(x => !x.error).map(x => Date.parse(x.seen))) : Date.parse(m.at), quiet = x => base - Date.parse(x.seen) > 6e5;
    const warn = [fail ? `새로 받기 실패 (${fail})` : '', now - Date.parse(m.at) > 36e5 ? `${kst(m.at)} 뒤로 새로 확인되지 않았어요` : '',
      ...all.map(x => x.error ? `${label(x)}: ${x.error}` : quiet(x) ? `${label(x)}: ${kst(x.seen)} 뒤로 기록이 없어요. 꺼졌는지 확인하세요` : '')].filter(Boolean).map(bad).join('');
    const rules = all.filter(x => !x.error), money = x => s && s[x.name];
    // 봇 줄을 누르면 펼쳐지는 칸: 최근 거래 상자 하나 + 봇 상태 한 줄. 잠겨 있으면 종목과 % 만
    const none = '<small class="muted">자료 없음</small>', pc = v => v == null ? none : `<span class="mono ${sign(v)}">${pct(v, 1)}</span>`;
    const line = d => { const q = d.q, at = q && q.at ? q.at.slice(11) : '', cell = (k, v) => `<span class="lg-o">${k} <span class="mono">${v}</span></span>`;   // 순위표 보유 종목 상자(holdHtml)와 같은 모양
      return `<div class="ord"><span><b>${what(d)}</b> <small class="muted lg-o">${esc(md(d.date))}${at ? ` ${esc(at)}에 삼` : ''}</small>${q ? `<br><span class="lg-o mono">${num(q.qty)}주</span> ${cell('산 값', won(q.fill))}${d.open ? '' : ` ${cell('판 값', q.sell == null ? none : won(q.sell))}`}` : ''}</span>
        <span class="num">${d.open ? '<b>보유 중</b>' : `${q ? `손익 <b class="mono">${gain(q.pnl)}</b><br>` : ''}수익률 ${pc(d.pct)}`}</span></div>`; };
    const box = (x, all, trouble) => `${all.length ? `<div class="day">${all.map(line).join('')}</div>` : '<p class="muted">아직 산 적이 없어요</p>'}
      <p class="muted">${all.length ? `최근 ${num(all.length)}건 · 손익은 ${us ? '수수료' : '수수료·세금'} 뺀 뒤${!money(x) && password ? ' · 금액은 아직 못 풀었어요' : ''}<br>` : ''}마지막 기록 ${esc(kst(x.seen))}${trouble ? ` · ${trouble}` : ''}</p>`;
    const row = x => {
      const q = money(x), w = x.warn, deals = x.deals.map((d, i) => ({ ...d, q: q && q.deals[i] })), mine = deals.filter(d => (d.day || d.date) === today), sold = mine.filter(d => !d.open), live = day(Date.parse(m.at)) === today;
      const gap = /^갭 (\S+) < (\S+), 안 삼$/.exec(x.day.reason || '');   // '갭 +1.28% < ±1.5%, 안 삼' → 쉬운 말
      // 업로드는 10분 간격: 갭 판단 이유가 올라온 날만 '안 샀어요'라고 말한다
      const idle = x.day.date === today && x.day.reason ? `안 샀어요<small class="muted">${esc(gap ? `갭 ${gap[1]} (${gap[2]} 넘어야 삼)` : x.day.reason)}</small>` : (us ? x.day.date === today : x.name === 'krsurge' && live) ? '아직 산 것 없음' : '<span class="muted">판단 기록이 아직 없어요</span>';
      const did = mine.length ? `${num(mine.length)}번 삼${mine.length > sold.length ? ` · ${num(mine.length - sold.length)}개 보유 중` : ''}${q && sold.length ? `<small>${gain(sold.reduce((a, d) => a + d.q.pnl, 0))}</small>` : ''}` : idle + (x.hold ? `<small>${num(x.hold)}개 보유 중</small>` : '');
      const total = `${x.n ? q ? gain(q.pnl) : pc(x.pct) : '<span class="muted">–</span>'}<small>${num(x.n)}/30건${x.n ? `${q ? ` · ${pct(x.pct, 1)}` : ''} · ${num(x.wins)}승 ${num(x.losses)}패` : ''}</small>${q && q.base ? `<small><span class="lg-o">시작 ${won(q.base)}</span> <span class="lg-o">지금 ${won(q.base + q.pnl)}</span></small>` : ''}`;
      const when = us ? '장중' : '오늘', trouble = !live ? '' : w.n ? `${when} ${w.error ? `오류 ${num(w.error)}번, ` : ''}경고 ${num(w.n - w.error)}번${w.limit ? ` (시세 호출 한도 ${num(w.limit)}번)` : ''}, 마지막 ${esc(w.last)}` : `${when} 오류 없음`;
      return `<tr class="lg-row" data-p="${esc(x.name)}"><th scope="row"><button type="button" aria-expanded="${lgOpen.has(x.name)}">${esc(label(x))} <i aria-hidden="true">▾</i></button>${live && w.error ? `<small class="down">${when} 오류 ${num(w.error)}번</small>` : ''}</th><td>${did}</td><td class="num mono">${total}</td></tr>
        <tr class="lg-hold" data-p="${esc(x.name)}"${lgOpen.has(x.name) ? '' : ' hidden'}><td colspan="3">${box(x, deals, trouble)}</td></tr>`;
    };
    return card(`${warn}${rules.length ? `<div class="table-wrap"><table class="lg-r kr-t"><thead><tr><th>봇</th><th>${us ? `${esc(md(today))} 장` : '오늘'}</th><th class="num">지금까지</th></tr></thead><tbody>${rules.map(row).join('')}</tbody></table></div>` : ''}
      <p class="src">봇 이름을 누르면 산 종목이 펼쳐져요 · 30건 차면 살릴지 결정해요${s ? ' · 지금 금액 = 시작 금액 + 판 거래 손익' : ''} · 가상 돈이라 실제 주문은 없어요 · ${kst(m.at)} 기준, 10분쯤 늦을 수 있어요${s ? '' : ' · 금액은 무한매수 탭에서 잠금 해제하면 보여요'}</p>`);
  }
  // 비트코인 초단타 모의 봇: 하루에 여러 번 사고팔아 '오늘'을 건수로 적음. 하루는 한국 09:00(UTC 자정)부터
  function btcHtml(m, s, fail, now) {
    const muted = t => `<p class="muted" style="margin:0">${t}</p>`, bad = t => `<div class="notice bad" role="alert">⚠ ${esc(t)}</div>`;
    const card = body => `<section class="card"><h2>비트코인 모의 봇 <span class="pill idle">모의</span></h2>${body}</section>`;
    if (!m) return card(muted(fail ? `기록을 못 받았어요 (${esc(fail)})` : '불러오는 중…'));
    const x = m.btc, q = s && s.btcscalp, open = lgOpen.has('btcscalp');
    if (!x) return card(muted('아직 올라온 기록이 없어요'));
    if (x.error) return card(bad(`초단타: ${x.error}`));
    const gain = v => `<span class="${sign(v)}">${v > 0 ? '+' : ''}${usd(v)}</span>`, pc = v => `<span class="${sign(v)}">${pct(v, 1)}</span>`;
    const t = x.today.date === new Date(now).toISOString().slice(0, 10) ? x.today : null;
    const warn = [fail ? `새로 받기 실패 (${fail})` : '', now - Date.parse(m.at) > 36e5 ? `${kst(m.at)} 뒤로 새로 확인되지 않았어요` : '',
      !x.off && Date.parse(m.at) - Date.parse(x.seen) > 6e5 ? `초단타: ${kst(x.seen)} 뒤로 기록이 없어요. 꺼졌는지 확인하세요` : ''].filter(Boolean).map(bad).join('');
    const did = (t && t.n ? `${num(t.n)}번 거래<small>${q ? gain(q.today) : pc(t.pct)}</small>` : t ? '아직 끝난 거래 없음' : '<span class="muted">오늘 기록이 아직 없어요</span>')
      + (x.off ? '<small>꺼 둠</small>' : x.hold ? `<small>${esc(x.hold)} 보유 중</small>` : t && t.halt ? '<small>하루 3% 잃어서 쉬는 중</small>' : '');
    const total = `${x.n ? q ? gain(q.pnl) : pc(x.pct) : '<span class="muted">–</span>'}<small>${q && q.pos ? '끝난 거래만 · ' : ''}${num(x.n)}건${x.n ? `${q ? ` · ${pct(x.pct, 1)}` : ''} · ${num(x.wins)}승 ${num(x.n - x.wins)}패` : ''}</small>${q ? `<small><span class="lg-o">시작 ${usd(q.base)}</span> <span class="lg-o">지금 ${usd(q.base + q.pnl)}</span></small>` : ''}`;
    const line = (d, i) => { const z = q && q.deals[i], cell = (k, v) => `<span class="lg-o">${k} <span class="mono">${v}</span></span>`;
      return `<div class="ord"><span><b>${esc(d.side)}</b> <small class="muted lg-o">${esc(md(d.date))}${z ? ` ${esc(z.at.slice(11))}` : ''}</small>${z ? `<br><span class="lg-o mono">${z.qty.toFixed(3)} BTC</span> ${cell('들어감', usd(z.fill))} ${cell('나옴', usd(z.sell))}` : ''}</span>
        <span class="num">${z ? `손익 <b class="mono">${gain(z.pnl)}</b><br>` : ''}수익률 <span class="mono">${pc(d.pct)}</span></span></div>`; };
    const p = q && q.pos;
    const box = `${p ? `<p class="muted">지금 ${esc(p.side)}: <span class="mono">${p.qty.toFixed(3)} BTC</span>, <span class="mono">${usd(p.price)}</span> 에 들어감</p>` : ''}${x.deals.length ? `<div class="day">${x.deals.map(line).join('')}</div>` : '<p class="muted">아직 끝난 거래가 없어요</p>'}
      <p class="muted">${t && t.n ? `오늘 비용 전 ${q ? gain(q.before) : pc(t.before)}, 수수료·밀림 ${q ? usd(q.cost) : `${(t.before - t.pct).toFixed(2)}%`} 빼면 ${q ? gain(q.today) : pc(t.pct)}<br>` : ''}${x.days.length ? `지난 하루: ${x.days.map(d => `<span class="lg-o">${esc(md(d.date))} ${num(d.n)}번 ${pc(d.pct)}</span>`).join(' ')}<br>` : ''}롱은 오르면, 숏은 내리면 버는 거래예요 · 마지막 기록 ${esc(kst(x.seen))}</p>`;
    return card(`${warn}<div class="table-wrap"><table class="lg-r kr-t"><thead><tr><th>봇</th><th>오늘</th><th class="num">지금까지</th></tr></thead><tbody>
        <tr class="lg-row" data-p="btcscalp"><th scope="row"><button type="button" aria-expanded="${open}">초단타 <i aria-hidden="true">▾</i></button></th><td>${did}</td><td class="num mono">${total}</td></tr>
        <tr class="lg-hold" data-p="btcscalp"${open ? '' : ' hidden'}><td colspan="3">${box}</td></tr></tbody></table></div>
      <p class="src">과거 2주로 확인했을 때 35% 손해였던 규칙이라, 앞으로도 그런지 모의로 지켜보는 중이에요 · 봇 이름을 누르면 최근 거래가 펼쳐져요 · 하루는 한국 09:00부터 · 가상 돈이라 실제 주문은 없어요 · ${kst(m.at)} 기준, ${s ? '잠금 해제 중엔 차트와 같이 몇 초 안에 반영' : '10분쯤 늦을 수 있어요 · 금액은 무한매수 탭에서 잠금 해제하면 보여요'}</p>`);
  }
  // 비트코인 1·3·6개월 모의: 하루 한 번(09:01) 판단. 12-25 줄은 설치하며 남긴 것이라 첫 판단은 12-26
  function btcmHtml(m, s, fail, now) {
    const muted = t => `<p class="muted" style="margin:0">${t}</p>`, bad = t => `<div class="notice bad" role="alert">⚠ ${esc(t)}</div>`;
    const card = body => `<section class="card"><h2>비트코인 1·3·6개월 모의 <span class="pill idle">모의</span></h2>${body}</section>`;
    if (!m) return card(muted(fail ? `기록을 못 받았어요 (${esc(fail)})` : '불러오는 중…'));
    const x = m.btcm, q = s && s.btcm, open = lgOpen.has('btcm');
    if (!x) return card(muted('아직 올라온 기록이 없어요'));
    if (x.error) return card(bad(`1·3·6개월: ${x.error}`));
    const gain = v => `<span class="${sign(v)}">${v > 0 ? '+' : ''}${usd(v)}</span>`, pc = v => `<span class="${sign(v)}">${pct(v, 1)}</span>`;
    // 09:00(UTC 자정)에서 20분이 지났는데 그날 줄이 없으면 멈춘 것
    const warn = [fail ? `새로 받기 실패 (${fail})` : '', now - Date.parse(m.at) > 36e5 ? `${kst(m.at)} 뒤로 새로 확인되지 않았어요` : '',
      x.day < new Date(Date.parse(m.at) - 12e5).toISOString().slice(0, 10) ? `1·3·6개월: ${md(x.day)} 뒤로 판단 기록이 없어요. PC 와 예약 작업을 확인하세요` : ''].filter(Boolean).map(bad).join('');
    const last = x.deals[0] && x.deals[0].date === x.day ? x.deals[0].side : '';
    const did = x.day < '2026-12-26' ? '첫 판단 전<small>12-26 09:01에 시작</small>'
      : `${x.target ? `${num(x.target)}% 들고 있음` : '전부 현금'}<small>${esc(md(x.day))} · 오른 것 ${num(x.up)}/3 · ${last ? `${esc(last)}함` : '거래 없음'}</small>`;
    const total = `${q ? gain(q.equity - q.base) : pc(x.pct)}<small>${q ? `${pct(x.pct, 1)} · ` : ''}${num(x.n)}일 기록</small>${q ? `<small><span class="lg-o">시작 ${usd(q.base)}</span> <span class="lg-o">지금 ${usd(q.equity)}</span></small>` : ''}`;
    const line = (d, i) => { const z = q && q.deals[i];
      return `<div class="ord"><span><b>${esc(d.side)}</b> <small class="muted lg-o">${esc(md(d.date))}</small>${z ? `<br><span class="lg-o mono">${z.qty.toFixed(3)} BTC</span> <span class="lg-o">체결 값 <span class="mono">${usd(z.fill)}</span></span> <span class="lg-o">수수료 <span class="mono">${usd(z.fee)}</span></span>` : ''}</span><span class="num">그 뒤 ${num(d.target)}%</span></div>`; };
    const box = `${x.deals.length ? `<div class="day">${x.deals.map(line).join('')}</div>` : '<p class="muted">아직 산 적이 없어요</p>'}
      <p class="muted">${q ? `지금 ${q.btc} BTC + 현금 ${usd(q.cash)} · 09:00 값 ${usd(q.price)} · 더 불리하게 체결됐다면 ${usd(q.bad)}<br>` : `더 불리하게 체결됐다면 ${pc(x.bad)}<br>`}마지막 기록 ${esc(kst(x.seen))}</p>`;
    return card(`${warn}<div class="table-wrap"><table class="lg-r kr-t"><thead><tr><th>봇</th><th>오늘</th><th class="num">지금까지</th></tr></thead><tbody>
        <tr class="lg-row" data-p="btcm"><th scope="row"><button type="button" aria-expanded="${open}">1·3·6개월 <i aria-hidden="true">▾</i></button></th><td>${did}</td><td class="num mono">${total}</td></tr>
        <tr class="lg-hold" data-p="btcm"${open ? '' : ' hidden'}><td colspan="3">${box}</td></tr></tbody></table></div>
      <p class="src">30·90·180일 전보다 오른 개수만큼(3분의 1씩) 사 두고, 내리면 팔아 현금으로 둬요 (내리는 쪽에 걸지는 않음) · 과거 확인에서 가장 잘된 거래 3번을 빼면 손해라 모의로만 봐요 · 평가금액은 그날 09:00 값 기준 · 가상 돈이라 실제 주문은 없어요${s ? '' : ' · 금액은 무한매수 탭에서 잠금 해제하면 보여요'}</p>`);
  }
  // 초단타 카드는 10분 간격 자료라 차트와 어긋난다. 잠금 해제 중이면 차트가 받는 실시간 기록(btc-live)으로 덮어씀
  function btcLive(m, s, d) {
    if (!d || !m || !m.btc || m.btc.error || !s || !s.btcscalp || d.seen * 1000 < Date.parse(m.btc.seen) - 6e4) return [m, s];
    const all = d.trades.length < 200, last = d.trades.slice(-5).reverse(), pc = v => Math.round(v / d.base * 10000) / 100;      // 200건이 넘으면 다 안 오므로 건수·승패는 카드 것
    const pnl = d.eq - d.base, at = t => new Date(t * 1000 + 32400000).toISOString().slice(0, 19).replace('T', ' ');
    const x = { ...m.btc, off: d.off, hold: d.pos ? d.pos.side : null, seen: new Date(d.seen * 1000).toISOString(), pct: pc(pnl),
      n: all ? d.trades.length : m.btc.n, wins: all ? d.trades.filter(t => t.pnl > 0).length : m.btc.wins,
      today: { ...m.btc.today, date: d.today.day, n: d.today.n, pct: pc(d.today.after), before: pc(d.today.before) },
      deals: last.map(t => ({ date: at(t.o).slice(0, 10), side: t.side, pct: Math.round(t.pnl / (t.qty * t.buy) * 10000) / 100 })) };
    const q = { ...s.btcscalp, pnl, today: d.today.after, before: d.today.before, cost: d.today.before - d.today.after, pos: d.pos,
      deals: last.map(t => ({ at: at(t.o), qty: t.qty, fill: t.buy, sell: t.sell, pnl: t.pnl })) };
    return [{ ...m, btc: x }, { ...s, btcscalp: q }];
  }
  // 비트코인 수급 추세 롱·숏 모의: 매시간 판단, 반대 신호까지 들고 감. 공개 %는 끝난 거래만
  function btcfHtml(m, s, fail, now) {
    const muted = t => `<p class="muted" style="margin:0">${t}</p>`, bad = t => `<div class="notice bad" role="alert">⚠ ${esc(t)}</div>`;
    const card = body => `<section class="card"><h2>비트코인 수급 추세 모의 <span class="pill idle">모의</span></h2>${body}</section>`;
    if (!m) return card(muted(fail ? `기록을 못 받았어요 (${esc(fail)})` : '불러오는 중…'));
    const x = m.flow, q = s && s.btcflow, open = lgOpen.has('btcflow');
    if (!x) return card(muted('아직 올라온 기록이 없어요'));
    if (x.error) return card(bad(`수급 추세: ${x.error}`));
    const gain = v => `<span class="${sign(v)}">${v > 0 ? '+' : ''}${usd(v)}</span>`, pc = v => `<span class="${sign(v)}">${pct(v, 1)}</span>`;
    const warn = [fail ? `새로 받기 실패 (${fail})` : '', now - Date.parse(m.at) > 36e5 ? `${kst(m.at)} 뒤로 새로 확인되지 않았어요` : '',
      !x.off && Date.parse(m.at) - Date.parse(x.seen) > 6e5 ? `수급 추세: ${kst(x.seen)} 뒤로 기록이 없어요. 꺼졌는지 확인하세요` : ''].filter(Boolean).map(bad).join('');
    const did = `<b>${esc(x.hold || '빈손')}</b>${x.off ? '<small>꺼 둠</small>' : x.halt ? '<small>하루 5% 잃어서 쉬는 중</small>' : ''}`;
    const total = `${q ? gain(q.after) : x.n ? pc(x.pct) : '<span class="muted">–</span>'}<small>${q ? `비용 전 ${gain(q.before)}` : x.n ? `비용 전 ${pc(x.before)}` : ''}</small><small>끝난 거래 ${num(x.n)}건${x.n ? ` · ${num(x.wins)}승 ${num(x.n - x.wins)}패` : ''}</small>${q ? `<small><span class="lg-o">시작 ${usd(q.base)}</span> <span class="lg-o">지금 ${usd(q.base + q.after)}</span></small>` : ''}`;
    const line = (d, i) => { const z = q && q.deals[i], cell = (k, v) => `<span class="lg-o">${k} <span class="mono">${v}</span></span>`;
      return `<div class="ord"><span><b>${esc(d.side)}</b> <small class="muted lg-o">${esc(md(d.date))}${z ? ` · ${esc(z.at.slice(5))}에 들어감` : ''}</small>${z ? `<br><span class="lg-o mono">${z.qty.toFixed(3)} BTC</span> ${cell('들어감', usd(z.fill))} ${cell('나옴', usd(z.sell))}` : ''}</span>
        <span class="num">${z ? `손익 <b class="mono">${gain(z.pnl)}</b><br>` : ''}수익률 <span class="mono">${pc(d.pct)}</span></span></div>`; };
    const p = q && q.pos;
    const box = `${p ? `<p class="muted">지금 ${esc(x.hold)}: <span class="mono">${p.qty} BTC</span>, <span class="mono">${usd(p.fill)}</span> 에 들어감 (${esc(p.at.slice(5))})</p>` : ''}${x.deals.length ? `<div class="day">${x.deals.map(line).join('')}</div>` : '<p class="muted">아직 끝난 거래가 없어요</p>'}
      <p class="muted">롱은 오르면, 숏은 내리면 버는 거래예요 · 마지막 기록 ${esc(kst(x.seen))}</p>`;
    return card(`${warn}<div class="table-wrap"><table class="lg-r kr-t"><thead><tr><th>봇</th><th>지금 방향</th><th class="num">지금까지 (비용 뒤)</th></tr></thead><tbody>
        <tr class="lg-row" data-p="btcflow"><th scope="row"><button type="button" aria-expanded="${open}">수급 추세 <i aria-hidden="true">▾</i></button></th><td>${did}</td><td class="num mono">${total}</td></tr>
        <tr class="lg-hold" data-p="btcflow"${open ? '' : ' hidden'}><td colspan="3">${box}</td></tr></tbody></table></div>
      <p class="src">거래량이 늘며 사자(또는 팔자)가 쏠리고 값도 같은 쪽이면 따라 타요 · 2020~2026년 과거 확인에서 64% 손해였던 규칙이라 모의로만 봐요 · 가상 돈이라 실제 주문은 없어요 · ${kst(m.at)} 기준, 10분쯤 늦을 수 있어요${s ? '' : ' · %는 끝난 거래만 · 금액은 무한매수 탭에서 잠금 해제하면 보여요'}</p>`);
  }
  function demoBtcf() {   // 지어낸 숫자
    const at = new Date().toISOString(), date = at.slice(0, 10);
    return { open: { at, flow: { name: 'btcflow', error: null, off: false, n: 3, wins: 1, pct: 0.6, before: 1.4, hold: '롱', halt: false, seen: at, deals: [{ date, side: '숏', pct: 1.3 }] } },
      money: { btcflow: { base: 1000, before: 19.8, after: 11.2, pos: { qty: 0.02, fill: 49950, at: `${date} 09:00` }, deals: [{ at: `${date} 03:00`, qty: 0.019, fill: 50400, sell: 49700, pnl: 12.1 }] } } };
  }
  function demoBtcm() {   // 지어낸 숫자
    const at = new Date().toISOString(), date = at.slice(0, 10);
    return { open: { at, btcm: { name: 'btcm', error: null, day: date, n: 20, up: 2, target: 67, pct: 1.8, bad: 1.6, seen: at, deals: [{ date: '2027-01-10', side: '매수', target: 67 }] } },
      money: { btcm: { base: 1000, equity: 1018, bad: 1016, cash: 330, btc: 0.012, price: 57000, deals: [{ qty: 0.012, fill: 55000, fee: 0.33 }] } } };
  }
  function demoBtc() {   // 지어낸 숫자
    const at = new Date().toISOString(), date = at.slice(0, 10);
    return { open: { at, btc: { name: 'btcscalp', error: null, off: false, n: 12, wins: 4, pct: -1.2, hold: '숏', seen: at, today: { date, n: 2, pct: 0.11, before: 0.39, halt: false },
        days: [{ date: '2027-01-14', n: 10, pct: -1.31 }], deals: [{ date, side: '롱', pct: 0.26 }, { date, side: '숏', pct: -0.15 }] } },
      money: { btcscalp: { base: 1000, pnl: -12, today: 1.1, before: 3.9, cost: 2.8, deals: [{ at: `${date} 10:20:30`, qty: 0.01, fill: 50000, sell: 50200, pnl: 2.6 }, { at: `${date} 09:25:10`, qty: 0.01, fill: 50100, sell: 50140, pnl: -1.5 }] } } };
  }
  function renderKrlab() {
    if (!password || (krlab && !krlab.secret)) krlabFull = krMac = null;
    else if (krlab && krMac !== krlab.secret.mac) {
      const mac = krMac = krlab.secret.mac;
      krlabFull = null;
      decrypt(password, krlab.secret).then(v => { if (password && krMac === mac) { krlabFull = v; renderKrlab(); } }, () => {});
    }
    const box = el('dt-kr');
    const money = DEMO ? demoKrlab().money : password ? krlabFull : null;
    box.innerHTML = [false, true].map(us => { try { return krlabHtml(krlab, money, krFail, Date.now(), us); } catch (e) { return krlabHtml(null, null, '형식이 달라요', 0, us); } }).join('');
    const demo = DEMO && demoBtc();
    try { const [m, s] = demo ? btcLive(demo.open, demo.money, demoBc(Math.floor(Date.now() / 1000), 'scalp').data.scalp) : btcLive(krlab, password ? krlabFull : null, bcData && bcData.scalp); box.innerHTML += btcHtml(m, s, krFail, Date.now()); } catch (e) { box.innerHTML += btcHtml(null, null, '형식이 달라요', 0); }
    const dm = DEMO && demoBtcm();
    try { box.innerHTML += btcmHtml(dm ? dm.open : krlab, dm ? dm.money : password ? krlabFull : null, krFail, Date.now()); } catch (e) { box.innerHTML += btcmHtml(null, null, '형식이 달라요', 0); }
    const df = DEMO && demoBtcf();
    try { box.innerHTML += btcfHtml(df ? df.open : krlab, df ? df.money : password ? krlabFull : null, krFail, Date.now()); } catch (e) { box.innerHTML += btcfHtml(null, null, '형식이 달라요', 0); }
    box.onclick = ev => {
      const key = (ev.target.closest('tr.lg-row') || { dataset: {} }).dataset.p;
      if (!key) return;
      const [top, hold] = box.querySelectorAll(`tr[data-p="${key}"]`), open = !lgOpen.has(key);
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
    if (data && data.daytrade) renderDaytrade();   // 사무실 말풍선 건수
  }
  function demoKrlab() {   // 지어낸 숫자
    const at = new Date().toISOString(), today = new Date(Date.now() + 9 * 36e5).toISOString().slice(0, 10), day = { date: today, gapPct: '0.40', reason: '갭 +0.40% < ±1.5%, 안 삼' };
    const R = (name, n, wins, pct, deals = [], x = {}) => ({ name, error: null, n, wins, losses: n - wins, pct, hold: deals.filter(d => d.open).length, seen: at, warn: { n: 0, limit: 0, error: 0, last: null }, day, deals, ...x });
    return { open: { at, rules: [R('kr', 0, 0, null), R('krlev', 2, 1, 0.8, [{ date: '2027-01-15', symbol: '233740', open: false, pct: 0.81 }]), R('krgap1', 3, 2, 1.1),
        R('krsurge', 4, 1, -0.5, [{ date: today, symbol: '000001', name: '예시전자', open: true }, { date: today, symbol: '000002', name: '예시화학', open: false, pct: -1.06 }], { day: { date: null, reason: null }, warn: { n: 3, limit: 2, error: 0, last: '10:15' } })],
        us: ['us', 'gaporb', 'gaptqqq', 'regime', 'retest'].map(n => R(n, 0, 0, null)).concat(R('lasthour', 2, 1, 0.3, [{ date: '2027-01-15', day: '2027-01-14', open: false, pct: 0.9 }], { day: { date: null, reason: null } })) },
      money: { lasthour: { base: 5000, pnl: 12.5, deals: [{ symbol: 'EXMP', fill: 12.34, qty: 80, pnl: 8.5, sell: 12.46, at: '2027-01-15 05:00' }] }, kr: { pnl: 0, deals: [] }, krlev: { pnl: 8000, deals: [{ fill: 12340, avg: 12340, qty: 80, pnl: 8000, sell: 12460, at: '2027-01-15 09:01' }] }, krgap1: { pnl: 11000, deals: [] },
        krsurge: { pnl: -25000, deals: [{ fill: 45600, avg: 45600, qty: 10, pnl: null, sell: null, at: `${today} 10:20` }, { fill: 7890, avg: 7890, qty: 50, pnl: -4200, sell: 7820, at: `${today} 09:25` }] } } };
  }
