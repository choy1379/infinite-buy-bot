  // ---- 모의 리그 탭 (보기 전용, 주문 없음): paper_league/share.py 가 미장 마감 뒤 league-data 브랜치에 올린 브리핑.
  //      공개분은 %·비중·날짜만. 금액·주수·가격은 암호문(secret)이라 무한매수 탭에서 잠금 해제했을 때만 풀어서 보여 줌
  let league = null, leagueFull = null, leagueMac = null, leagueFail = '';
  const LG_UUP = { 정상: 'ok', 경고: 'warn', 차단: 'bad' };
  function leagueAlert(j, fail, now) {   // 데이터를 못 믿을 때 맨 위에 띄울 글. 정상이면 ''
    if (!j) return fail ? `브리핑을 못 읽었어요 (${fail}). 아직 한 번도 안 올렸거나 서버 PC 의 daily-close 가 실패했을 수 있어요.` : '';
    if (!j.ok) return `${j.signalDay} 시세 수집에 실패해 숫자가 없어요. 전날 값으로 대신 채우지 않았어요.`;
    if (!(now <= Date.parse(j.staleAfter))) return `${j.signalDay} 종가 뒤로 새 브리핑이 안 들어왔어요. 아래는 지난 값이에요.`;
    return fail ? `방금 새로 받기에 실패했어요 (${fail}). 아래는 마지막으로 받은 값이에요.` : '';
  }
  // 순위표 줄을 누르면 펼쳐지는 보유 종목 칸 (docs/dashboard/holdings.py 가 holdings-data 브랜치에 올림). 공개분은 % 만, 주수·종가는 암호문
  let lgHold = null, lgHoldFull = null, lgHoldMac = null; const lgOpen = new Set();
  function holdHtml(h, key, day, F) {   // F = 잠금 해제한 주수·종가 (잠겨 있으면 null)
    const list = h && h.players && h.players[key];
    if (!list) return '<small class="muted">자료 없음</small>';
    const none = '<small class="muted">자료 없음</small>', cash = v => `$${v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    const ret = v => v == null ? none : `<span class="${sign(v)}">${pct(v)}</span>`;
    const line = x => {
      const { qty = null, price = null } = (F && F[key] && F[key][x.symbol]) || {};
      return `<div class="ord"><span><b>${esc(x.symbol)}</b> <small class="muted">${esc(CB_NAME[x.symbol] || '')}</small>${F ? `<br><span class="lg-o">보유 ${qty === null ? none : `<span class="mono">${qty.toLocaleString('en-US')}주</span>`}</span> <span class="lg-o">현재가 ${price === null ? none : `<span class="mono">${cash(price)}</span>`}</span>` : ''}</span>
        <span class="num">${F ? `평가 ${qty === null || price === null ? none : `<b class="mono">${cash(qty * price)}</b>`}<br>` : ''}수익률 <span class="mono">${ret(x.ret)}</span></span></div>`;
    };
    return `${h.date !== day ? `<p class="down" style="margin:0 0 4px">⚠ 순위표(${esc(md(day))})와 날짜가 달라요 (갱신 전 자료)</p>` : ''}<div class="day">${list.length ? list.map(line).join('') : '<div class="ord muted">지금 든 종목이 없어요</div>'}</div>
      <small class="muted">${esc(md(h.date))} 종가 기준, 실시간 아님 (모의 장부). 수익률 = 종가 ÷ 평균 매수가, 수수료·배당 제외${F || !list.length ? '' : password ? '<br>주수·금액: 자료 없음' : '<br>주수·금액은 무한매수 탭에서 잠금 해제하면 보여요'}</small>`;
  }
  // 4자산: 지금 든 것과, 점수가 이대로면 다음 신호 때 바뀔 것 한 줄. 신호 당일엔 held 가 이미 새 목표라(체결은 다음 개장) 말을 바꾼다
  function macroNext(m, uupState) {
    const held = Object.keys(m.held), want = m.ifToday.filter(a => a !== 'UUP' || uupState !== '차단'), names = z => z.map(a => `<b>${esc(a)}</b>`).join(' + ') || '<b>SGOV</b>';
    if (m.signalToday) return `오늘이 신호일이에요. 다음 개장부터 ${names(held)}`;
    const out = held.filter(a => !want.includes(a)), into = want.filter(a => !held.includes(a));
    return `지금 보유: ${names(held)}<br>점수가 이대로면 ${esc(md(m.nextSignal))} 신호 때 ${out.length || into.length ? `${[out.length ? `${names(out)} 팔고` : '', into.length || want.length < held.length ? `${names(into)}${into.length && want.length < held.length ? ' + <b>SGOV</b>' : ''} 사요` : ''].filter(Boolean).join(' ')}` : '그대로예요'}`;
  }
  function leagueHtml(j, F, now) {   // F = 잠금 해제한 원본 브리핑 (잠겨 있으면 null)
    const g = j.gauge, t = g.trend, m = g.macro, u = g.uup, q = g.quarter;
    const p1 = v => `${v >= 0 ? '+' : ''}${(v * 100).toFixed(1)}%`, pp = v => `${v >= 0 ? '+' : ''}${(v * 100).toFixed(2)}%p`, bp = v => `${v >= 0 ? '+' : ''}${v.toFixed(1)}bp`;
    const mix = w => Object.entries(w).filter(x => x[1] >= .005).sort((a, b) => b[1] - a[1]).map(([a, x]) => `${esc(a)} ${Math.round(x * 100)}%`).join(' · ') || '없음';
    const goal = w => mix({ ...w, SGOV: 1 - Object.values(w).reduce((a, x) => a + x, 0) });
    const next = x => `${x.signalToday ? '<b>오늘이 신호일</b> · 그다음 ' : ''}<b>D-${num(x.nextIn)}</b> 거래일 <small class="muted">${esc(md(x.nextSignal))} 종가 → ${esc(md(x.nextFill))} 시가</small>`;
    const row = (k, v) => `<div><dt>${k}</dt><dd>${v}</dd></div>`;
    const px = r => F ? ` <small class="muted">$${(F.gauge.trend.close * (1 + r)).toFixed(2)}</small>` : '';

    const mine = r => F && r.player === 'combo_50_50_qtr';   // 실제로 쓰는 방식이라 잠금을 풀었을 때만 표시
    const groups = new Map();   // 선수·칸마다 한 줄
    j.actions.forEach((a, i) => { const k = `${a.name}${a.cell ? ` ${a.cell}` : ''}`; groups.set(k, [...(groups.get(k) || []), { ...a, f: F && F.actions[i] }]); });
    const acts = [...groups].map(([k, z]) => `<li><span>${esc(k)} <small class="muted">${esc(z[0].reason)}</small></span><span>${z.map(a =>
      `<span class="lg-o"><b class="${a.side === 'buy' ? 'up' : 'down'}">${a.side === 'buy' ? '매수' : '매도'}</b> ${esc(a.symbol)} <span class="mono">${a.f ? `${num(a.f.qty)}주 <small class="muted">약 $${Math.round(a.f.qty * a.f.ref_close).toLocaleString('en-US')}</small>` : `${(a.weight * 100).toFixed(0)}%`}</span></span>`).join('')}</span></li>`)
      .concat(j.moves.map((v, i) => `<li><span>①+② 조합 칸 사이 이동</span><span>${v.to2 ? '①→②' : '②→①'} ${F ? `$${Math.round(F.moves[i].amount).toLocaleString('en-US')}` : `${(v.weight * 100).toFixed(1)}%`}</span></li>`)).join('');
    const opened = now >= Date.parse(j.nextOpen);
    const spot = Math.max(0, Math.min(100, 50 + t.gap * 250));   // 게이지: 200일선 ±20%, 가운데가 200일선
    const top = Math.max(...m.rank.map(a => Math.abs(m.scores[a])), 1e-9), s = j.slippage;
    const asof = `<small class="muted" style="white-space:nowrap">${esc(j.signalDay.slice(5).replace('-', '/'))} 종가 기준 · 하루 한 번</small>`;
    return `<div class="cols">
      <section class="card"><h2>① SOXX 추세 <span class="pill ${t.on ? 'ok' : 'idle'}">${t.on ? '상승 · 보유' : '하락 · SGOV'}</span> ${asof}</h2>
        <p class="lg-big">SOXX, 200일선보다 <b class="${sign(t.gap)}">${Math.abs(t.gap * 100).toFixed(1)}% ${t.gap < 0 ? '아래' : '위'}</b></p>
        <div class="lg-g" data-play="trend" role="img" aria-label="SOXX 는 200일선보다 ${p1(t.gap)}"><i class="dn"></i><i class="mid"></i><i class="up"></i><b style="--x:${spot}%"></b></div>
        <div class="lg-x"><span>하락</span><span>200일선 ±2%</span><span>상승</span></div>
        <dl class="kv">${t.on ? row('하락으로 바뀌려면', `<b class="mono">${p1(t.toDown)}</b>`) : row('상승으로 바뀌려면', `<b class="mono">${p1(t.toUp)}</b>`)}</dl>
        <details class="more" data-fold="lg-trend"${openAttr('lg-trend')}><summary>자세히</summary><dl class="kv">${row('200일선 대비', `<span class="mono">${p1(t.gap)}</span>${px(0)}`)}${row('20일 변동성', `<span class="mono">${(t.vol20 * 100).toFixed(0)}%</span>`)}
          ${row('상승 전환 기준까지', `<span class="mono">${p1(t.toUp)}</span>${px(t.toUp)}${t.on && t.toUp <= 0 ? ' <small class="muted">이미 위</small>' : ''}`)}${row('하락 전환 기준까지', `<span class="mono">${p1(t.toDown)}</span>${px(t.toDown)}${!t.on && t.toDown >= 0 ? ' <small class="muted">이미 아래</small>' : ''}`)}
          ${row(t.on ? '규칙이 원하는 비중' : '상승 전환 시 비중', goal(t.ifUp))}${row('지금 상태 시작', esc(t.since))}</dl></details></section>
      <section class="card"><h2>② 4자산 모멘텀 ${asof}</h2>
        <p class="lg-big">1등 <b>${esc(m.rank[0])}</b> <b class="${sign(m.scores[m.rank[0]])}">${p1(m.scores[m.rank[0]])}</b> · 0% 위 ${m.rank.filter(a => m.scores[a] > 0).length}개</p>
        <p class="lg-now">${macroNext(m, u.state)}</p>
        <p class="lg-cap">점수 = 1·3·6개월 평균 수익률</p>
        <table class="lg-m" data-play="macro"><tbody>${m.rank.map((a, i) => `<tr${m.ifToday.includes(a) ? ' class="pick"' : ''}><td>${i + 1}</td><th scope="row">${esc(a)}${m.held[a] && !m.signalToday ? '<small>보유 중</small>' : ''}</th><td><div class="lg-z"><span class="${m.scores[a] > 0 ? 'p' : 'n'}" style="width:${Math.abs(m.scores[a]) / top * 50}%;--i:${i}"></span></div></td><td class="num mono ${sign(m.scores[a])}">${p1(m.scores[a])}</td></tr>`).join('')}<tr class="lg-zx" aria-hidden="true"><td></td><td></td><td><div class="lg-x"><span>← 내림</span><span>0%</span><span>오름 →</span></div></td><td></td></tr></tbody></table>
        <p class="src">1·3·6개월 전 가격과 견준 수익률 셋의 평균이에요. 기간을 다르게 잡으면 값도 달라지고, 최근 한 달은 세 기간에 모두 들어가 더 크게 반영돼요.</p>
        <dl class="kv">${row('다음 신호', next(m))}</dl>
        <details class="more" data-fold="lg-macro"${openAttr('lg-macro')}><summary>자세히</summary><dl class="kv">${row('오늘 점수로 고르면', m.ifToday.map(esc).join(' + ') || '없음 (SGOV)')}${row('현재 목표 · 원형', goal(m.held))}${row('현재 목표 · 안전판', goal(m.heldNoUup))}</dl></details></section>
      </div>
      <div id="lg-min"></div>
      <section class="card"><h2>UUP 면제 만료 <span class="pill ${LG_UUP[u.state] || 'bad'}">${esc(u.state)}</span></h2>
        <dl class="kv">${row(`만료 ${esc(u.until)}`, `<b>${u.daysLeft >= 0 ? `D-${num(u.daysLeft)}` : `${-num(u.daysLeft)}일 지남`}</b>`)}${row('면제로 팔 마지막 날', esc(u.lastSell))}</dl>
        ${u.state === '정상' ? '' : `<p class="notice ${LG_UUP[u.state] || 'bad'}" style="margin:8px 0 0">${u.state === '차단' ? 'UUP 새 매수를 막고 SGOV 로 대신해요.' : '만료가 가까워요.'} 토스증권에서 새 면제 날짜를 확인하세요.</p>`}</section>
      <div class="card lg-top"><b>모의 비교</b> <span class="pill idle">모의 · 주문 없음</span> <span>다른 방식이면 어땠는지 가상 돈으로 견줘요</span></div>
      <section class="card"><h2>모의 리그 순위 <small class="muted">${esc(j.startDay)} 종가부터</small></h2>
        <div class="table-wrap"><table class="lg-r"><thead><tr><th>선수</th><th class="num">누적</th><th class="num">하루<small>어제 대비</small></th><th class="num">낙폭<small>지금/최대</small></th><th class="num">BM 대비<small>BM1/BM2</small></th><th class="num">체결<small>SGOV 빼면</small></th></tr></thead><tbody>
        ${j.ranking.map((r, i) => `<tr class="lg-row${mine(r) ? ' lg-mine' : ''}" data-p="${esc(r.player || r.name)}"><th scope="row"><button type="button" aria-expanded="${lgOpen.has(r.player || r.name)}">${1 + j.ranking.filter(x => x.ret > r.ret + 1e-12).length}. ${esc(r.name)} <i aria-hidden="true">▾</i></button>${mine(r) ? ' <span class="pill ok">내 방식</span>' : ''}<small>${mix(r.cash >= .005 ? { ...r.weight, 현금: r.cash } : r.weight)}</small></th>
          <td class="num mono"><span class="${sign(r.ret)}">${pct(r.ret)}</span>${F ? `<small>$${Math.round(F.ranking[i].equity).toLocaleString('en-US')}</small>` : ''}</td>
          <td class="num mono">${r.dayRet == null ? '–' : `<span class="${sign(r.dayRet)}">${pct(r.dayRet)}</span>`}${F && F.ranking[i].dayPnl != null ? `<small>${F.ranking[i].dayPnl < 0 ? '-' : '+'}$${Math.round(Math.abs(F.ranking[i].dayPnl)).toLocaleString('en-US')}</small>` : ''}</td>
          <td class="num mono">${(r.dd * 100).toFixed(1)}%<small>${(r.mdd * 100).toFixed(1)}%</small></td>
          <td class="num mono">${pp(r.vsBm1)}<small>${pp(r.vsBm2)}</small></td><td class="num mono">${num(r.fills)}<small>${num(r.riskFills)}</small></td></tr><tr class="lg-hold"${lgOpen.has(r.player || r.name) ? '' : ' hidden'}><td colspan="6">${holdHtml(lgHold, r.player || r.name, j.signalDay, DEMO ? lgHold && lgHold.full : password ? lgHoldFull : null)}</td></tr>`).join('')}</tbody></table></div>
        ${j.ranking.some(mine) ? '<p class="src"><b>내 방식</b> = 실제 돈으로 굴리는 반반과 같은 규칙. 이 줄의 금액은 모의 돈이고, 실제 돈은 위의 실전 카드에 있어요</p>' : ''}
        <p class="src">BM1 = SOXX 절반 + SGOV 절반 · BM2 = QQQ 전부 · SGOV = 초단기 미국 국채 ETF</p></section>
      <section class="card"><h2>①+② 분기 50:50</h2>
        <p class="lg-big"><b>${Math.abs(q.drift) < .0005 ? '딱 절반씩' : `${q.drift > 0 ? '①' : '②'} 쪽으로 ${Math.abs(q.drift * 100).toFixed(1)}%p 치우침`}</b></p>
        <div class="lg-s" data-play="half" role="img" aria-label="① ${(q.share1 * 100).toFixed(1)} 대 ② ${(q.share2 * 100).toFixed(1)}"><span style="width:${q.share1 * 100}%">① ${(q.share1 * 100).toFixed(1)}</span><span>② ${(q.share2 * 100).toFixed(1)}</span></div>
        <dl class="kv">${row('지금 ① : ②', `<span class="mono">${(q.share1 * 100).toFixed(1)} : ${(q.share2 * 100).toFixed(1)}</span>`)}${row('치우침', `<span class="mono">${(q.drift * 100 >= 0 ? '+' : '') + (q.drift * 100).toFixed(1)}%p</span>`)}${row('다음 리밸런싱', next(q))}</dl></section>
      <section class="card"><h2>모의 예약 <small class="muted">${opened ? '이미 지난 개장' : '다음 개장'} 한국 ${esc(j.nextOpenKst)}${j.nextEarlyClose ? ' · 새벽 3시 조기 마감' : ''}</small></h2>
        <div class="lg-act${acts ? ' on' : ''}">${acts ? `<b>${opened ? '시가 예약 (결과는 다음 브리핑에)' : '다음 시가 예약'} ${j.actions.length}건</b><ul>${acts}</ul>` : '<b>관망</b> <span>다음 시가에 할 매매가 없어요</span>'}</div>
        ${j.actions.some(a => a.late) ? '<p class="src">⚠ 개장 뒤에 계산된 예약이 있어요 (미리 적은 기록이 아님)</p>' : ''}
        <p class="src">가상 계좌의 예약이에요. 실제 주문은 나가지 않아요${F ? '' : ' · %는 그 선수 자산에서 차지하는 비중, 주수·금액은 무한매수 탭에서 잠금 해제하면 보여요'}</p></section>
      <div id="lg-month"></div>
      <section class="card"><h2>실체결 슬리피지 관측</h2>${s.observed ? `
        <dl class="kv">${row('실측 평균 <small class="muted">호가·5분봉</small>', `<b class="mono">${bp(s.avgBps)}</b>`)}${row('최악 가정', `<span class="mono">${bp(s.avgWorstBps)}</span>`)}${row('최악 가정의', `<span class="mono">${(s.position * 100).toFixed(0)}%</span> 수준`)}${row('관측', `${num(s.observed)} / 체결 ${num(s.fills)}건`)}</dl>
        <p class="src">시가보다 불리하게 산(판) 만큼, 1bp = 0.01% · 호가 ${num(s.byBook)}건, 5분봉 ${num(s.byBars)}건 · ${Object.entries(s.bySymbol).map(([a, x]) => `${esc(a)} ${bp(x.avgBps)}(${num(x.n)}건)`).join(', ')}</p>`
        : `<p class="muted" style="margin:0">아직 관측이 없어요 (가상 체결 ${num(s.fills)}건)</p>`}</section>`;
  }
  function leaguePage(j, F, fail, now) {
    let warn = leagueAlert(j, fail, now), body = '';
    try { body = j && j.ok ? leagueHtml(j, F, now) : ''; } catch (e) { warn = warn || `브리핑 형식이 달라 그리지 못했어요.`; }
    const fixed = w => j.ok && w.kind === '시세 수집 실패' && w.day <= j.signalDay; // 그날 순위표가 나중에 만들어졌으면 수집은 해결된 것
    const solved = [...new Set((j && j.warnings || []).filter(fixed).map(w => w.day))].map(d => `${esc(d)} 시세 수집: 처음엔 실패했지만 해결됨`).join(' · ');
    const list = (j && j.warnings || []).map((w, i) => fixed(w) ? '' : `<li>${esc([w.day, w.kind].filter(Boolean).join(' '))}: ${esc(F && F.warnings[i] ? F.warnings[i].message : w.message || '자세한 내용은 무한매수 탭에서 잠금 해제하면 보여요')}</li>`).join('');
    return `<div class="card lg-top"><b>신호</b> ${warn ? '<span class="pill bad">데이터 미갱신 / 수집 실패</span>' : j ? '<span class="pill ok">최신</span>' : ''}
        <span>${j ? `기준 거래일 <b>${esc(j.signalDay)}</b> 종가 · 만든 시각 ${esc(kst(j.at))} (${esc(ago(j.at))})` : warn ? '' : '불러오는 중…'}</span></div>
      ${warn ? `<div class="notice bad" role="alert">⚠ ${esc(warn)}</div>` : ''}${list ? `<div class="notice warn"><b>브리핑 경고</b><ul class="lg-w">${list}</ul></div>` : ''}${solved ? `<p class="src">✓ ${solved}</p>` : ''}${body || '<div id="lg-month"></div>'}`;
  }
  // ---- 단타 모의 성적표와 사무실 말풍선. 모의 기록만 읽음: 실전 줄(paper:false)은 세지도 보여 주지도 않음
  const LAB_NAME = { gaporb: '갭 + 첫 60분 돌파', gaptqqq: '갭 + TQQQ 반등', lasthour: '마지막 1시간', regime: '장 상태 따라', retest: '되돌림' };
  const KRLAB = { krlev: '국장 갭 따라가기, 오르는 날만', krgap1: '국장 갭 따라가기, 갭 1%부터', krsurge: '국장 급등주 돌파' };
  let krlab = null, krlabFull = null;   // 국장 모의 실험실 (72-krlab.js 가 채움)
  function scoreRows(L, K, v, kv) {   // v·kv = 잠금 해제한 미장·국장 장부 (잠겨 있으면 null → % 와 승패만)
    const rows = [], tally = xs => { const k = xs.filter(x => x !== null && x !== undefined), wins = k.filter(x => Number(x) > 0).length; return { wins, losses: k.length - wins }; };   // 손익을 모르는 거래는 승패에서 뺌
    const money = (m, cur) => `${m < 0 ? '-' : '+'}${cur}${Math.abs(m).toLocaleString('en-US', { maximumFractionDigits: cur === '$' ? 2 : 0 })}`;
    if (L && L.paper !== false && L.gapFollow) {
      const V = v && v.paper ? v : null, all = (V || L).trades || [], g = all.filter(t => t.basis && t.basis.entryMode === 'gap');
      const sum = V ? g.reduce((a, t) => a + Number(t.pnl), 0) : null;
      // shortcut: 공개본엔 거래별 % 가 없어 장부에 갭 거래만 있을 때만 장부 % 를 씀 (예전 규칙 거래가 섞이면 승패만)
      rows.push({ name: '미장 갭 따라가기', n: g.length, ...tally(g.map(t => V ? t.pnl : t.r)), money: V && g.length ? money(sum, '$') : '',
        pct: !g.length ? null : V ? sum / Number(V.budget) * 100 : g.length === all.length ? Number(L.pct) : null });
    }
    for (const x of (L && L.labs) || []) {
      const s = v && (v.labs || []).find(q => q.name === x.name);
      rows.push({ name: `미장 ${LAB_NAME[x.name] || x.name}`, n: x.trades, wins: x.wins, losses: x.trades - x.wins, pct: x.trades ? Number(x.pct) : null, money: s && x.trades ? money(Number(s.equity) - Number(s.budget), '$') : '' });
    }
    if (K && K.paper !== false) {
      // shortcut: 공개 journal 은 최근 200줄, 금액은 최근 30거래까지만. 30건 판정 전에 넘치면 봇이 건수를 따로 올려야 함
      const J = (K.journal || []).filter(r => r.kind === 'trade' && r.paper === true && String(r.setup).startsWith('gap'));
      for (const [setup, name] of [['gap', '국장 갭 따라가기'], ['gap-fade', '국장 갭 반대로']]) {
        const g = J.filter(r => r.setup === setup);
        if (setup !== 'gap' && !g.length) continue;
        const mine = kv ? (kv.trades || []).filter(t => g.some(r => r.date === t.date && r.symbol === t.symbol)) : [], sum = mine.reduce((a, t) => a + Number(t.pnl), 0);
        rows.push({ name, n: g.length, ...tally(g.map(r => r.pnl_r)), pct: mine.length ? sum / Number(kv.budget) * 100 : null, money: mine.length ? money(sum, '₩') : '' });
      }
    }
    for (const x of (krlab && krlab.rules) || []) {
      if (x.error || x.name === 'kr') continue;   // 못 읽은 것을 0건으로 꾸미지 않는다 (카드에 표시). kr 은 위에서 이미 셈
      const s = kv && krlabFull && krlabFull[x.name];
      rows.push({ name: KRLAB[x.name] || x.name, n: x.n, wins: x.wins, losses: x.losses, pct: x.pct, money: s && x.n ? money(s.pnl, '₩') : '' });
    }
    return rows;
  }
  function scoreHtml(rows, open) {
    const line = r => `<tr${r.n ? '' : ' class="muted"'}><td>${esc(r.name.slice(3))}</td><td class="num mono">${r.n}/30</td>
        <td class="num mono"><span class="${sign(r.pct)}">${r.money || (r.pct === null ? '–' : pct(r.pct, 1))}</span> <small class="muted">${r.money && r.pct !== null ? `${pct(r.pct, 1)} · ` : ''}${res(r)}</small></td></tr>`;
    const part = m => { const g = rows.filter(r => r.name.startsWith(m)); return g.length ? `<tr><th colspan="3" scope="colgroup">${m} ${g.length}개</th></tr>${g.map(line).join('')}` : ''; };
    const res = r => r.n ? `${r.wins}승 ${r.losses}패` : '아직 없음';
    return `<section class="card"><h2>모의 규칙 성적표 <span class="pill idle">모의</span></h2>
      <p class="muted" style="margin:0 0 8px;font-size:0.85rem">30건 차면 살릴지 결정해요</p>
      ${rows.length ? `<div class="table-wrap"><table><thead><tr><th>규칙</th><th class="num">건수</th><th class="num">손익</th></tr></thead><tbody>${part('미장')}${part('국장')}</tbody></table></div>`
      : '<p class="muted" style="margin:0">모의로 도는 규칙 기록이 없어요</p>'}
      <button type="button" class="ghost" data-dt-fold aria-expanded="${open}" style="margin-top:8px">${open ? '▾' : '▸'} 오늘 판단 · 감시 · 건너뛴 후보 (보유 · 복기 · 토론룸 포함)</button></section>`;
  }
  // ---- 추세·자산배분 반반 (실제 돈): 잠금을 풀었을 때만. 공개 저장소의 card.json 에는 암호문만 있음
  let combo = null, comboFull = null, comboMac = null, comboFail = '';
  const comboNow = () => DEMO ? demoCombo() : password ? comboFull : null;   // 잠겨 있으면 언제나 null
  const CB_NAME = { SOXX: '반도체', SOXL: '반도체 3배', QQQ: '나스닥', GLD: '금', TLT: '장기 국채', UUP: '달러', SGOV: '초단기 국채' };
  function comboToday(c, now) {   // 오늘 할 일 한 줄. stop = 주문하면 안 되거나 확인이 먼저
    if (!c.sheet) return { stop: true, text: '아직 주문표가 없어요' };
    if (!(now - Date.parse(c.at) < 40 * 6e4)) return { stop: true, text: `카드가 ${kst(c.at)} 뒤로 안 바뀌었어요. 주문하지 말고 알림을 확인하세요` };
    if (!(now <= Date.parse(c.staleAfter))) return { stop: true, text: '새 주문표가 안 왔어요. 지난 주문표로 주문하지 마세요' };
    if (c.ban || c.warn.length) return { stop: true, text: '확인 전 주문 금지' };
    if (!c.orders.length) return { text: '오늘 할 일 없음' };
    if (now >= Date.parse(c.closeAt)) return { stop: true, text: `지난 개장 주문 ${c.orders.length}건이 기록 안 됐어요. 토스에서 체결을 확인하세요` };
    const list = ['sell', 'buy'].map(s => [s, c.orders.filter(o => o.side === s)]).filter(x => x[1].length).map(([s, z]) => `${s === 'sell' ? '팔 것' : '살 것'} ${z.map(o => `${o.symbol} ${o.qty}주`).join(', ')}`).join(' → ');
    // 개장 뒤에는 이미 낸 주문일 수 있음 (기록이 카드에 오기까지 늦음) → 두 번 내지 않게
    return now >= Date.parse(c.openAt) ? { stop: true, text: `아직 기록 안 된 주문: ${list}. 이미 냈으면 다시 내지 말고 기록하세요 (기록 뒤 여기 바뀌기까지 최대 20분쯤)` } : { text: list };
  }
  // 토스 보유에서 그 줄 몫의 금액·손익. 토스는 종목별 평단 하나라 두 칸이 같이 든 종목은 주수대로 나누고, 장부 합계와 주수가 다르면 다른 몫이 섞인 것이라 null
  function comboHold(r, c, items) {
    const it = items.find(x => String(x.symbol).toUpperCase() === r.symbol), n = c.sleeves.flatMap(s => s.rows).reduce((t, x) => t + (x.symbol === r.symbol ? num(x.qty) : 0), 0);
    if (!it || num(it.qty) !== n) return null;
    const k = num(r.qty) / n;
    return { value: num(it.value) * k, pl: num(it.pl) * k, cost: num(it.purchase) * k, rate: num(it.plRate), day: num(it.dayRate) };
  }
  function comboHtml(c, fail, now, acct) {   // acct = { items, stamp } 토스 보유 (없으면 금액·손익 없이)
    const title = '추세·자산배분 반반 <span class="pill warn">실전</span>';
    if (!c) return fail ? `<section class="card"><h2>${title}</h2><div class="notice bad" role="alert" style="margin:0">⚠ 실전 카드를 못 받았어요 (${esc(fail)}). 주문은 알림을 보고 하세요.</div></section>` : '';
    const t = comboToday(c, now);
    if (!c.sheet) return `<section class="card"><h2>${title}</h2><p style="margin:0">${esc(t.text)}</p></section>`;
    const on = new Set(c.sleeves.flatMap(s => s.rows.filter(r => r.goal > .005).map(r => r.symbol))), w = v => `${Math.round(v * 100)}%`;
    const hold = r => acct && num(r.qty) > 0 ? comboHold(r, c, acct.items) : undefined, plTxt = (pl, rate) => `<span class="${sign(pl)}">${sgnMoney(pl, 'USD')} (${pct(rate)})</span>`;
    const holdTxt = h => h === undefined ? '' : `<span class="mono">${h ? `${usd(h.value)} · ${plTxt(h.pl, h.rate)}${h.day === null ? '' : ` · 오늘 <span class="${sign(h.day)}">${pct(h.day)}</span>`}` : '토스 주수와 달라 손익 안 냄'}</span>`;
    const hs = c.sleeves.flatMap(s => s.rows).map(hold).filter(h => h !== undefined), ok = hs.filter(Boolean), sum = k => ok.reduce((t, h) => t + h[k], 0);
    const total = ok.length ? `<p class="mono" style="margin:12px 0 0"><b>보유 종목 합계 ${usd(sum('value'))} · ${plTxt(sum('pl'), sum('cost') ? sum('pl') / sum('cost') : null)}</b> <small class="muted">${ok.length < hs.length ? '주수가 다른 종목 빼고 · ' : ''}현금 빼고 · ${esc(acct.stamp)}</small></p>` : '';
    const side = (s, i) => `<div><h3>${['추세', '자산배분'][i]}</h3>${s.rows.map(r => `<div class="cb-r"><div><b>${esc(r.symbol)}</b> <small class="muted">${esc(CB_NAME[r.symbol] || '')}</small><span class="mono">${num(r.qty)}주 · ${w(r.weight)}</span></div><div class="bar"><span style="width:${Math.min(100, r.weight * 100)}%"></span></div><div class="cb-g"><small class="muted">목표 ${w(r.goal)}</small>${holdTxt(hold(r))}</div></div>`).join('')}
      <div class="cb-r"><div><b>현금</b><span class="mono">$${Math.round(s.cash).toLocaleString('en-US')} · ${w(s.cashWeight)}</span></div></div></div>`;
    return `<section class="card"><h2>${title} <small class="muted">${esc(md(c.signalDay))} 종가 기준</small></h2>
      <div class="lg-act${t.stop || c.orders.length ? ' on' : ''}"><b>${t.stop ? '⚠ ' : ''}${esc(t.text)}</b><br><small>${c.orders.length ? `개장 한국 ${esc(kst(c.openAt))} · 최종 주수와 지정가는 개장 알림을 따르세요<br>토스 보유 대조는 알림에서만 해요. 알림에 '확인 전 주문 금지'가 있으면 주문하지 마세요<br>` : ''}자산배분 다음 신호 ${esc(md(c.nextSignal))} (${num(c.nextIn)}거래일 뒤)</small>
        ${[c.ban, ...c.warn].filter(Boolean).map(x => `<p style="margin:8px 0 0">${esc(x)}</p>`).join('')}</div>
      ${total}<div class="cols" style="margin-top:14px">${c.sleeves.map(side).join('')}</div>
      <div class="cb-c">${Object.entries(CB_NAME).map(([a, x]) => `<span class="${on.has(a) ? 'on' : ''}">${a} <small>${x}</small></span>`).join('')}</div>
      <details style="margin-top:12px"${c.started ? '' : ' open'}><summary>주문표 원문 · 체결 기록 ${num(c.fills)}건</summary><p style="white-space:pre-line;margin:8px 0 0">${esc(c.sheet)}</p></details></section>`;
  }
  function comboRoles(c, now) {   // 실제 정보 말풍선 셋. 잠겨 있으면 {} → 모의 말풍선 그대로
    if (!c || !c.sheet) return {};
    const n = s => c.orders.filter(o => o.side === s).length, f = c.lastFill;
    return { 8: ['오늘 할 일 (실전)', comboToday(c, now).text], 2: ['자산배분 신호 (실전)', `다음 신호 ${md(c.nextSignal)} · D-${c.nextIn}`],
      6: ['주문표·체결 (실전)', `남은 매수 ${n('buy')}건 · 매도 ${n('sell')}건 · 체결 ${c.fills}건${f ? ` (최근 ${md(f.date)} ${f.symbol} ${f.qty}주 ${f.side === 'buy' ? '매수' : '매도'})` : ''}`] };
  }
  // 실전 단타를 잠금 없이 볼 때는 사무실에 실전 종목·진입 수를 넘기지 않음
  const officeLog = (L, v) => L.paper === false && !v ? { hidden: true, paper: true, status: 'active', entries: 0, maxTrades: L.maxTrades, positions: [], skipped: [] } : L;
  // 새 역할 말풍선 (장부 숫자 → 문장, AI 호출 없음). 담당 번호는 OF_TAG 순
  function officeRoles(j, warn, rows, now) {
    const ok = j && j.ok, late = warn ? '브리핑 갱신 안 됨 · ' : '', no = warn ? '브리핑을 못 받았어요' : '모의 브리핑 기다리는 중';
    const say = text => ok ? late + text : no, a = ok ? j.actions : [], m = ok ? j.gauge.macro : null;
    const buys = a.filter(x => x.side === 'buy').length, top = ok ? [...j.ranking].sort((x, y) => y.ret - x.ret)[0] : null;
    const low = ok ? [...j.ranking].sort((x, y) => Math.abs(y.dd) - Math.abs(x.dd))[0] : null;
    const n = rows.reduce((s, r) => s + r.n, 0), w = rows.reduce((s, r) => s + r.wins, 0), l = rows.reduce((s, r) => s + r.losses, 0);
    return {
      8: ['오늘 할 일 (모의)', say(!a.length ? '모의 리그는 관망' : `리그 전체 ${now >= Date.parse(j.nextOpen) ? '지난 개장' : '다음 개장'} 예약 ${a.length}건`)],
      2: ['자산배분 신호 (모의)', say(m && m.signalToday ? '오늘이 자산배분 신호일' : m ? `다음 신호 ${md(m.nextSignal)} · D-${m.nextIn}` : '')],
      6: ['주문표·체결 (모의)', say(`모의 예약 매수 ${buys}건 · 매도 ${a.length - buys}건 · 가상 체결 ${ok ? j.slippage.fills : 0}건`)],
      3: ['리그 순위', say(!top ? '' : j.ranking.every(r => r.ret === top.ret) ? '아직 순위 차이 없음' : `1등 ${top.name} ${pct(top.ret)} · 어제 대비 ${top.dayRet == null ? '–' : pct(top.dayRet)}`)],
      5: ['낙폭 경고 (모의)', say(!low || !low.dd ? '내려간 선수 없음' : `${Math.abs(low.dd) >= .1 ? '⚠ 경고 · ' : ''}${low.name} 고점 대비 ${(Math.abs(low.dd) * 100).toFixed(1)}% 내려감`)],
      1: ['단타 모의 결과', n ? `단타 모의 ${n}건 · ${w}승 ${l}패` : '단타 모의 거래 아직 없음'],
    };
  }
  function renderOffice() {
    const box = el('lg-office'), L = data && data.daytradeLog;
    if (!L) return box.replaceChildren();
    try {
      const v = (secret && secret.daytrade) || null, P = officeLog(L, v), W = P.watch, wout = !!(W && W.until && Date.now() > Date.parse(W.until));
      const roles = officeRoles(league, leagueAlert(league, leagueFail, Date.now()), scoreRows(L, data.krtradeLog, null, null), Date.now());
      Object.assign(roles, comboRoles(comboNow(), Date.now()));
      dtPaint(box, officeHtml(P, v, W, wout, roles));
      const om = el('ofMeet');   // 사무실 회의 → 단타 실험 탭 토론룸에서 펼쳐 봄
      if (om) om.onclick = () => { dbDay = om.dataset.day; dbPick = om.dataset.key; dtFold = true; dtMode = 'live'; dtMarket = 'us'; try { localStorage.setItem(DB_OPEN_KEY, '1'); } catch (e) {} showTab('daytrade', true); renderDaytrade();
        const n = el('dt-debate'); if (n) n.scrollIntoView({ behavior: ofReduce() ? 'auto' : 'smooth', block: 'start' }); };
    } catch (e) { console.warn('사무실 그리기 실패', e); }   // 사무실 오류가 순위표를 막지 않게
  }
  // 토론룸 · 반반 회의록: 회의실(같은 주소의 /room) 기록에서 읽음. 봇 PC 주소에서 회의실에 로그인했을 때만 보이고, GitHub 주소에는 없음 (만드는 곳: meeting-room/scripts/minutes.js)
  let lgMin = null;   // null 아직·없음, 'login' 로그인 필요, 아니면 [{day, text}] 최신 먼저
  const minHtml = t => t.split('\n').map(l => { const x = esc(l).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>'); return !l.trim() ? '' : l.startsWith('### ') ? `<h3>${x.slice(4)}</h3>` : l.startsWith('- ') ? `<p class="lg-ml">${x.slice(2)}</p>` : `<p class="lg-big">${x}</p>`; }).join('');
  // 대사 줄 '- **이름** (입장): 말' → 토론룸 대사. 뮤즈는 리서처 자리에 앉힘
  const LM_ROLE = { 트레이더: 'entry', 애널리스트: 'scan', 퀀트: 'tm', 펀드매니저: 'budget', 리스크매니저: 'risk', 뮤즈: 'news' }, LM_ST = { 찬성: 'pro', 반대: 'con', 중립: 'neutral', 사회: 'neutral' };
  const lmLines = t => [...t.matchAll(/^- \*\*(.+?)\*\* \((찬성|반대|중립|사회)\): (.+)$/gm)].filter(x => LM_ROLE[x[1]]).map(x => ({ role: LM_ROLE[x[1]], stance: LM_ST[x[2]], text: x[3] }));
  let lmDay = null, lmS = null, lmNode = null, lmT0 = null;   // 고른 날, 지금 장면, 재생 중인 카드와 시작 시각 (다시 그려도 이어서)
  function renderMinutes() {
    const n = el('lg-min'), z = lgMin;
    if (!n || !z || !z.length) return;
    if (z === 'login') { n.innerHTML = '<section class="card"><h2>토론룸 · 반반 투자</h2><p class="src">회의실에 로그인하면 보여요. <a href="/room/" target="_blank" rel="noopener">회의실 열기</a></p></section>'; return; }
    const m = z.find(x => x.day === lmDay) || z[0], sig = z.map(x => x.day).join() + m.text, ln = lmLines(m.text), key = 'lm|' + m.day + '|' + m.text.length;
    if (lmNode && lmNode.dataset.sig === sig) {
      if (lmNode.parentNode !== n) { n.replaceChildren(lmNode); if (lmT0 !== null) lmNode.getAnimations({ subtree: true }).forEach(a => { a.startTime = lmT0; }); }
      return;
    }
    const [top, talk] = m.text.split('### 토론\n'), room = ln.length ? dbRoom(ln, 'lmc', '#3d7bd9', { news: '뮤즈' }) : null, end = (/^\*\*결론: (.+)\*\*$/m.exec(top) || [])[1] || '';
    lmS = room && room.S;
    const done = !room || dbSeen().includes(key), box = document.createElement('section');
    box.className = 'card'; box.dataset.sig = sig;
    box.innerHTML = `<h2>토론룸 · 반반 투자 <small class="muted">${esc(m.day)} 종가</small></h2><div class="db${done ? ' db-done' : ''}">
      <div class="ctl"><label for="lmDay">날짜</label><span class="db-sel"><span aria-hidden="true">${esc(m.day)}</span><select id="lmDay">${z.map(x => `<option${x === m ? ' selected' : ''}>${esc(x.day)}</option>`).join('')}</select></span>${room ? '<button type="button" class="ghost" id="lmAgain">다시 보기</button>' : ''}</div>
      ${room ? `<div class="db-strip"><b>안건: 오늘도 규칙 신호대로 간다</b><small>AI 토론이에요 · 뮤즈 말고는 Claude 가 역할을 나눠 말해요 · 참고용이고 주문은 바꾸지 않아요</small></div>${room.html}
      <div class="db-verdict" style="--i:${ln.length}"><b class="db-stamp ${/관망이에요/.test(top) ? '' : 'go'}">${/관망이에요/.test(top) ? '관망' : '매매'}</b><div><b>결론 · 찬성 ${room.p}개 : 반대 ${room.c}개</b><small>${esc(end)}</small></div></div>
      <details class="more" data-fold="lg-min"${openAttr('lg-min')}><summary>숫자로 보기</summary>${minHtml(top.replace(/^\*\*결론.*$/m, ''))}</details>` : minHtml(m.text)}</div>`;
    n.replaceChildren(lmNode = box);
    lmT0 = document.timeline ? document.timeline.currentTime : null;
    box.querySelector('#lmDay').onchange = ev => { lmDay = ev.target.value; renderMinutes(); };
    const again = box.querySelector('#lmAgain');
    if (again) again.onclick = () => { dbMark(key, false); lmNode = null; renderMinutes(); };
    if (!done) { dbMark(key, true); setTimeout(() => box.querySelector('.db').classList.add('db-done'), (ln.length + 1) * 1400); }
  }
  async function loadMinutes() {
    if (DEMO || ON_PAGES) return;
    try {
      const r = await fetch(`/room/api/history?full=1&q=${encodeURIComponent('[반반 회의록]')}`, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
      if (r.status === 401) lgMin = 'login';
      else if (r.ok) { const seen = new Set(); lgMin = (await r.json()).rows.map(x => ({ day: (/^\[반반 회의록\] (\d{4}-\d\d-\d\d)$/.exec(x.qfull) || [])[1], text: x.full })).filter(x => x.day && x.text.startsWith('**결론') && !seen.has(x.day) && seen.add(x.day)); }
    } catch (e) {}   // 회의실이 꺼져 있으면 마지막 것 그대로
    renderMinutes();
  }
  function renderCombo() {
    if (!password) comboFull = comboMac = null;
    else if (combo && comboMac !== combo.secret.mac) {
      const mac = comboMac = combo.secret.mac;
      decrypt(password, combo.secret).then(v => { if (password && comboMac === mac) { comboFull = v; renderLeague(); } }, () => { comboFail = '잠금을 못 풀었어요'; });
    }
    const box = el('lg-combo'), was = box.querySelector('details'), open = was && was.open, fail = password ? comboFail : '';
    const acct = secret && secret.account && { items: secret.account, stamp: acctLive ? `${acctOk ? '실시간' : '연결 끊김'} ${kst(acctLive)}` : data && data.updatedAt ? `${kst(data.updatedAt)} 기준` : '' };
    try { box.innerHTML = comboHtml(comboNow(), fail, Date.now(), acct); } catch (e) { box.innerHTML = comboHtml(null, '형식이 달라요', 0); }
    const d = box.querySelector('details');
    if (was && d) d.open = open;   // 다시 그려도 펼친 채로
  }
  // 차트가 처음 화면에 들어올 때 한 번만 자라나게. 평소 모습이 진짜 값이라 못 움직여도 틀린 값은 안 보임
  const lgSeen = new Set();
  const lgEye = 'IntersectionObserver' in window ? new IntersectionObserver(es => es.forEach(e => {
    if (!e.isIntersecting) return;
    lgEye.unobserve(e.target); lgSeen.add(e.target.dataset.play + league.signalDay); e.target.classList.add('go');
  })) : null;
  function lgPlay() {
    if (!lgEye) return;
    lgEye.disconnect();
    el('lg-main').querySelectorAll('[data-play]').forEach(x => { if (!lgSeen.has(x.dataset.play + league.signalDay)) lgEye.observe(x); });
  }
  function renderLeague() {
    renderCombo();
    if (!password) leagueFull = leagueMac = null;
    else if (league && league.secret && leagueMac !== league.secret.mac) {
      const mac = leagueMac = league.secret.mac;
      decrypt(password, league.secret).then(v => { if (password && leagueMac === mac) { leagueFull = v; renderLeague(); } }, () => {});   // 못 풀면 공개분만
    }
    if (!password || (lgHold && !lgHold.secret)) lgHoldFull = lgHoldMac = null;
    else if (lgHold && lgHoldMac !== lgHold.secret.mac) {
      const mac = lgHoldMac = lgHold.secret.mac;
      lgHoldFull = null;
      decrypt(password, lgHold.secret).then(v => { if (password && lgHoldMac === mac) { lgHoldFull = v; renderLeague(); } }, () => {});
    }
    renderOffice();
    el('lg-main').innerHTML = leaguePage(league, league && leagueFull && leagueFull.at === league.at ? leagueFull : null, leagueFail, Date.now());
    lgPlay();
    renderMinutes();
    renderMonth();   // 순위표 아래 월말 결산 (39-month.js)
    el('lg-main').onclick = ev => {
      const tr = ev.target.closest('tr.lg-row');
      if (!tr) return;
      const key = tr.dataset.p, open = !lgOpen.has(key);
      lgOpen[open ? 'add' : 'delete'](key);
      tr.nextElementSibling.hidden = !open;
      tr.querySelector('button').setAttribute('aria-expanded', open);
    };
  }
  async function loadHold() {
    if (DEMO) lgHold = demoHold();
    else try {
      const r = await fetch(`${source('holdings-data', 'holdings.json')}?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
      if (r.ok) lgHold = await r.json();
    } catch (e) {}   // 못 받으면 마지막 것 (날짜가 칸에 적혀 있음), 처음이면 '자료 없음'
    if (league) renderLeague();
  }
  async function loadLeague() {
    loadMonth();
    loadMinutes();
    loadHold();   // 기다리지 않음: 늦어도 순위표·실전 카드는 먼저
    if (DEMO) league = league || demoLeague();
    else try {
      const r = await fetch(`${source('league-data', 'league.json')}?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
      if (!r.ok) throw new Error(r.status === 404 ? '파일 없음' : `HTTP ${r.status}`);
      league = await r.json(); leagueFail = '';
    } catch (e) { leagueFail = e.message; }
    if (!DEMO) try {
      const r = await fetch(`${source('card-data', 'card.json')}?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      combo = await r.json(); comboFail = '';
    } catch (e) { comboFail = e.message; }
    renderLeague();
  }
  function demoCombo() {   // 지어낸 숫자 (실제 계좌와 무관)
    const at = h => new Date(Date.now() + h * 36e5).toISOString(), row = (symbol, qty, weight, goal) => ({ symbol, qty, weight, goal });
    return { at: at(-.1), started: true, signalDay: '2027-02-26', openAt: at(12), closeAt: at(18.5), staleAfter: at(20), sheet: '(데모) 2027-02-26 종가 기준 → 2027-03-01 개장\n매도: GLD 11주 → 매수: QQQ 7주', ban: '', warn: [],
      orders: [{ symbol: 'GLD', side: 'sell', qty: 11 }, { symbol: 'QQQ', side: 'buy', qty: 7 }], nextSignal: '2027-03-12', nextIn: 10, fills: 5, lastFill: { date: '2027-02-16', symbol: 'UUP', side: 'buy', qty: 90 },
      sleeves: [{ cash: 111, cashWeight: .01, rows: [row('SOXX', 33, .78, .79), row('SGOV', 22, .21, .21)] }, { cash: 222, cashWeight: .02, rows: [row('QQQ', 0, 0, .5), row('GLD', 11, .49, 0), row('UUP', 90, .49, .5)] }] };
  }
  function demoHold() {   // 지어낸 숫자
    const H = (...z) => z.map(([symbol, ret]) => ({ symbol, ret }));
    const f = { SOXX: { qty: 12, price: 234.56 }, QQQ: { qty: 5, price: 512.3 }, UUP: { qty: 60, price: 28.4 }, SGOV: { qty: 7, price: 100.46 } };
    const d = { date: '2027-02-26', players: { '① 추세·변동성형': H(['SOXX', .041], ['SGOV', .002]), 'BM1 SOXX 50%+SGOV': H(['SOXX', .041], ['SGOV', .002]), '①+② 분기 50:50': H(['SOXX', .041], ['QQQ', -.012], ['UUP', .006], ['SGOV', null]),
      'BM2 QQQ 100%': H(['QQQ', -.012]), '② 안전판(UUP 없음)': H(['SGOV', .002], ['QQQ', -.012]), '② 자산배분형 원형': H() } };
    return { ...d, full: Object.fromEntries(Object.keys(d.players).map(k => [k, f])) };
  }
  function demoLeague() {
    const at = h => new Date(Date.now() + h * 36e5).toISOString(), P = (name, ret, dd, mdd, weight, fills, riskFills) => ({ name, ret, dayRet: ret / 20, dd, mdd, weight, cash: .01, vsBm1: ret - .021, vsBm2: ret - .012, fills, riskFills });
    return { ok: true, at: at(-2), signalDay: '2027-02-26', startDay: '2026-12-21', staleAfter: at(20), nextOpen: at(12), nextOpenKst: '03-01 23:30', nextEarlyClose: false,
      warnings: [{ day: '2027-02-26', kind: '배당 확인', message: '(데모) TLT 2027-02-01 무렵 배당이 자료에 없음' }],
      actions: [{ name: '② 자산배분형 원형', cell: '', symbol: 'GLD', side: 'sell', weight: .49, reason: '월 2회 신호', late: false }, { name: '② 자산배분형 원형', cell: '', symbol: 'QQQ', side: 'buy', weight: .48, reason: '월 2회 신호', late: false }], moves: [],
      gauge: { trend: { on: true, since: '2027-01-14', gap: .043, toUp: -.022, toDown: -.06, vol20: .38, ifUp: { SOXX: .79 } },
        macro: { scores: { QQQ: .051, UUP: .022, TLT: -.004, GLD: -.031 }, rank: ['QQQ', 'UUP', 'TLT', 'GLD'], held: { QQQ: .5, UUP: .5 }, heldNoUup: { QQQ: .5 }, ifToday: ['QQQ', 'UUP'], nextSignal: '2027-03-12', nextFill: '2027-03-15', nextIn: 10, signalToday: true },
        uup: { until: '2027-03-11', daysLeft: 13, lastSell: '2027-03-10', state: '경고' }, quarter: { share1: .524, share2: .476, drift: .024, nextSignal: '2027-03-31', nextFill: '2027-04-01', nextIn: 23, signalToday: false } },
      ranking: [P('① 추세·변동성형', .034, .004, .021, { SOXX: .78, SGOV: .21 }, 4, 2), P('BM1 SOXX 50%+SGOV', .021, .006, .033, { SOXX: .5, SGOV: .49 }, 2, 1), P('①+② 분기 50:50', .018, .003, .017, { SOXX: .39, QQQ: .25, UUP: .24, SGOV: .11 }, 9, 6),
        P('BM2 QQQ 100%', .012, .011, .048, { QQQ: .99 }, 2, 1), P('② 안전판(UUP 없음)', .006, .005, .019, { QQQ: .49, SGOV: .5 }, 5, 3), P('② 자산배분형 원형', -.003, .008, .022, { QQQ: .49, UUP: .5 }, 6, 6)],
      slippage: { fills: 28, observed: 26, byBook: 22, byBars: 4, avgBps: 3.4, avgWorstBps: 31.8, position: .107, bySymbol: { SOXX: { n: 4, avgBps: 4.1 }, SGOV: { n: 9, avgBps: 1.2 } } } };
  }
