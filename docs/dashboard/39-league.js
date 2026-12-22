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
  function leagueHtml(j, F, now) {   // F = 잠금 해제한 원본 브리핑 (잠겨 있으면 null)
    const g = j.gauge, t = g.trend, m = g.macro, u = g.uup, q = g.quarter;
    const p1 = v => `${v >= 0 ? '+' : ''}${(v * 100).toFixed(1)}%`, pp = v => `${v >= 0 ? '+' : ''}${(v * 100).toFixed(2)}%p`, bp = v => `${v >= 0 ? '+' : ''}${v.toFixed(1)}bp`;
    const mix = w => Object.entries(w).filter(x => x[1] >= .005).sort((a, b) => b[1] - a[1]).map(([a, x]) => `${esc(a)} ${Math.round(x * 100)}%`).join(' · ') || '없음';
    const goal = w => mix({ ...w, SGOV: 1 - Object.values(w).reduce((a, x) => a + x, 0) });
    const next = x => `${x.signalToday ? '<b>오늘이 신호일</b> · 그다음 ' : ''}<b>D-${num(x.nextIn)}</b> 거래일 <small class="muted">${esc(md(x.nextSignal))} 종가 → ${esc(md(x.nextFill))} 시가</small>`;
    const row = (k, v) => `<div><dt>${k}</dt><dd>${v}</dd></div>`;
    const px = r => F ? ` <small class="muted">$${(F.gauge.trend.close * (1 + r)).toFixed(2)}</small>` : '';

    const groups = new Map();   // 선수·칸마다 한 줄
    j.actions.forEach((a, i) => { const k = `${a.name}${a.cell ? ` ${a.cell}` : ''}`; groups.set(k, [...(groups.get(k) || []), { ...a, f: F && F.actions[i] }]); });
    const acts = [...groups].map(([k, z]) => `<li><span>${esc(k)} <small class="muted">${esc(z[0].reason)}</small></span><span>${z.map(a =>
      `<span class="lg-o"><b class="${a.side === 'buy' ? 'up' : 'down'}">${a.side === 'buy' ? '매수' : '매도'}</b> ${esc(a.symbol)} <span class="mono">${a.f ? `${num(a.f.qty)}주 <small class="muted">약 $${Math.round(a.f.qty * a.f.ref_close).toLocaleString('en-US')}</small>` : `${(a.weight * 100).toFixed(0)}%`}</span></span>`).join('')}</span></li>`)
      .concat(j.moves.map((v, i) => `<li><span>①+② 조합 칸 사이 이동</span><span>${v.to2 ? '①→②' : '②→①'} ${F ? `$${Math.round(F.moves[i].amount).toLocaleString('en-US')}` : `${(v.weight * 100).toFixed(1)}%`}</span></li>`)).join('');
    const opened = now >= Date.parse(j.nextOpen);
    const spot = Math.max(0, Math.min(100, 50 + t.gap * 250));   // 게이지: 200일선 ±20%, 가운데가 200일선
    const top = Math.max(...m.rank.map(a => Math.abs(m.scores[a])), 1e-9), s = j.slippage;
    return `<section class="card"><h2>오늘의 액션 <small class="muted">${opened ? '이미 지난 개장' : '다음 개장'} 한국 ${esc(j.nextOpenKst)}${j.nextEarlyClose ? ' · 새벽 3시 조기 마감' : ''}</small></h2>
        <div class="lg-act${acts ? ' on' : ''}">${acts ? `<b>${opened ? '시가 예약 (결과는 다음 브리핑에)' : '다음 시가 예약'} ${j.actions.length}건</b><ul>${acts}</ul>` : '<b>관망</b> <span>다음 시가에 할 매매가 없어요</span>'}</div>
        ${j.actions.some(a => a.late) ? '<p class="src">⚠ 개장 뒤에 계산된 예약이 있어요 (미리 적은 기록이 아님)</p>' : ''}
        <p class="src">가상 계좌의 예약이에요. 실제 주문은 나가지 않아요${F ? '' : ' · %는 그 선수 자산에서 차지하는 비중, 주수·금액은 무한매수 탭에서 잠금 해제하면 보여요'}</p></section>
      <div class="cols">
      <section class="card"><h2>① SOXX 추세 <span class="pill ${t.on ? 'ok' : 'idle'}">${t.on ? '상승 · 보유' : '하락 · SGOV'}</span></h2>
        <div class="lg-g" role="img" aria-label="SOXX 는 200일선보다 ${p1(t.gap)}"><i style="left:45%"></i><i style="left:55%"></i><b style="left:${spot}%"></b></div>
        <div class="lg-x"><span>-20%</span><span>200일선</span><span>+20%</span></div>
        <dl class="kv">${row('200일선 대비', `<span class="mono">${p1(t.gap)}</span>${px(0)}`)}${row('20일 변동성', `<span class="mono">${(t.vol20 * 100).toFixed(0)}%</span>`)}
          ${row('상승 전환 기준까지', `<span class="mono">${p1(t.toUp)}</span>${px(t.toUp)}${t.on && t.toUp <= 0 ? ' <small class="muted">이미 위</small>' : ''}`)}${row('하락 전환 기준까지', `<span class="mono">${p1(t.toDown)}</span>${px(t.toDown)}${!t.on && t.toDown >= 0 ? ' <small class="muted">이미 아래</small>' : ''}`)}
          ${row(t.on ? '규칙이 원하는 비중' : '상승 전환 시 비중', goal(t.ifUp))}${row('지금 상태 시작', esc(t.since))}</dl></section>
      <section class="card"><h2>② 4자산 모멘텀 <small class="muted">1·3·6개월 평균 수익률</small></h2>
        <table class="lg-m"><tbody>${m.rank.map((a, i) => `<tr><td>${i + 1}</td><th scope="row">${esc(a)}</th><td><div class="bar"><span class="${m.scores[a] > 0 ? '' : 'neg'}" style="width:${Math.abs(m.scores[a]) / top * 100}%"></span></div></td><td class="num mono ${sign(m.scores[a])}">${p1(m.scores[a])}</td></tr>`).join('')}</tbody></table>
        <dl class="kv">${row('다음 신호', next(m))}${row('오늘 점수로 고르면', m.ifToday.map(esc).join(' + ') || '없음 (SGOV)')}${row('현재 목표 · 원형', goal(m.held))}${row('현재 목표 · 안전판', goal(m.heldNoUup))}</dl></section>
      <section class="card"><h2>UUP 면제 만료 <span class="pill ${LG_UUP[u.state] || 'bad'}">${esc(u.state)}</span></h2>
        <dl class="kv">${row(`만료 ${esc(u.until)}`, `<b>${u.daysLeft >= 0 ? `D-${num(u.daysLeft)}` : `${-num(u.daysLeft)}일 지남`}</b>`)}${row('면제로 팔 마지막 날', esc(u.lastSell))}</dl>
        ${u.state === '정상' ? '' : `<p class="notice ${LG_UUP[u.state] || 'bad'}" style="margin:8px 0 0">${u.state === '차단' ? 'UUP 새 매수를 막고 SGOV 로 대신해요.' : '만료가 가까워요.'} 토스증권에서 새 면제 날짜를 확인하세요.</p>`}</section>
      <section class="card"><h2>①+② 분기 50:50</h2>
        <div class="bar"><span style="width:${q.share1 * 100}%"></span></div>
        <dl class="kv">${row('지금 ① : ②', `<span class="mono">${(q.share1 * 100).toFixed(1)} : ${(q.share2 * 100).toFixed(1)}</span>`)}${row('치우침', `<span class="mono">${(q.drift * 100 >= 0 ? '+' : '') + (q.drift * 100).toFixed(1)}%p</span>`)}${row('다음 리밸런싱', next(q))}</dl></section>
      </div>
      <section class="card"><h2>전진 리그 순위 <small class="muted">${esc(j.startDay)} 종가부터</small></h2>
        <div class="table-wrap"><table class="lg-r"><thead><tr><th>선수</th><th class="num">누적</th><th class="num">하루<small>어제 대비</small></th><th class="num">낙폭<small>지금/최대</small></th><th class="num">BM 대비<small>BM1/BM2</small></th><th class="num">체결<small>SGOV 빼면</small></th></tr></thead><tbody>
        ${j.ranking.map((r, i) => `<tr><th scope="row">${1 + j.ranking.filter(x => x.ret > r.ret + 1e-12).length}. ${esc(r.name)}<small>${mix(r.cash >= .005 ? { ...r.weight, 현금: r.cash } : r.weight)}</small></th>
          <td class="num mono"><span class="${sign(r.ret)}">${pct(r.ret)}</span>${F ? `<small>$${Math.round(F.ranking[i].equity).toLocaleString('en-US')}</small>` : ''}</td>
          <td class="num mono">${r.dayRet == null ? '–' : `<span class="${sign(r.dayRet)}">${pct(r.dayRet)}</span>`}${F && F.ranking[i].dayPnl != null ? `<small>${F.ranking[i].dayPnl < 0 ? '-' : '+'}$${Math.round(Math.abs(F.ranking[i].dayPnl)).toLocaleString('en-US')}</small>` : ''}</td>
          <td class="num mono">${(r.dd * 100).toFixed(1)}%<small>${(r.mdd * 100).toFixed(1)}%</small></td>
          <td class="num mono">${pp(r.vsBm1)}<small>${pp(r.vsBm2)}</small></td><td class="num mono">${num(r.fills)}<small>${num(r.riskFills)}</small></td></tr>`).join('')}</tbody></table></div>
        <p class="src">BM1 = SOXX 절반 + SGOV 절반 · BM2 = QQQ 전부 · SGOV = 초단기 미국 국채 ETF</p></section>
      <section class="card"><h2>실체결 슬리피지 관측</h2>${s.observed ? `
        <dl class="kv">${row('실측 평균 <small class="muted">호가·5분봉</small>', `<b class="mono">${bp(s.avgBps)}</b>`)}${row('최악 가정', `<span class="mono">${bp(s.avgWorstBps)}</span>`)}${row('최악 가정의', `<span class="mono">${(s.position * 100).toFixed(0)}%</span> 수준`)}${row('관측', `${num(s.observed)} / 체결 ${num(s.fills)}건`)}</dl>
        <p class="src">시가보다 불리하게 산(판) 만큼, 1bp = 0.01% · 호가 ${num(s.byBook)}건, 5분봉 ${num(s.byBars)}건 · ${Object.entries(s.bySymbol).map(([a, x]) => `${esc(a)} ${bp(x.avgBps)}(${num(x.n)}건)`).join(', ')}</p>`
        : `<p class="muted" style="margin:0">아직 관측이 없어요 (가상 체결 ${num(s.fills)}건)</p>`}</section>`;
  }
  function leaguePage(j, F, fail, now) {
    let warn = leagueAlert(j, fail, now), body = '';
    try { body = j && j.ok ? leagueHtml(j, F, now) : ''; } catch (e) { warn = warn || `브리핑 형식이 달라 그리지 못했어요.`; }
    const list = (j && j.warnings || []).map((w, i) => `<li>${esc([w.day, w.kind].filter(Boolean).join(' '))}: ${esc(F && F.warnings[i] ? F.warnings[i].message : w.message || '자세한 내용은 무한매수 탭에서 잠금 해제하면 보여요')}</li>`).join('');
    return `<div class="card lg-top"><b>모의 리그</b> <span class="pill idle">모의 · 주문 없음</span>${warn ? '<span class="pill bad">데이터 미갱신 / 수집 실패</span>' : j ? '<span class="pill ok">최신</span>' : ''}
        <span>${j ? `기준 거래일 <b>${esc(j.signalDay)}</b> 종가 · 만든 시각 ${esc(kst(j.at))} (${esc(ago(j.at))})` : warn ? '' : '불러오는 중…'}</span></div>
      ${warn ? `<div class="notice bad" role="alert">⚠ ${esc(warn)}</div>` : ''}${list ? `<div class="notice warn"><b>브리핑 경고</b><ul class="lg-w">${list}</ul></div>` : ''}${body}`;
  }
  function renderLeague() {
    if (!password) leagueFull = leagueMac = null;
    else if (league && league.secret && leagueMac !== league.secret.mac) {
      const mac = leagueMac = league.secret.mac;
      decrypt(password, league.secret).then(v => { if (password && leagueMac === mac) { leagueFull = v; renderLeague(); } }, () => {});   // 못 풀면 공개분만
    }
    el('league').innerHTML = leaguePage(league, league && leagueFull && leagueFull.at === league.at ? leagueFull : null, leagueFail, Date.now());
  }
  async function loadLeague() {
    if (DEMO) league = league || demoLeague();
    else try {
      const r = await fetch(`${source('league-data', 'league.json')}?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
      if (!r.ok) throw new Error(r.status === 404 ? '파일 없음' : `HTTP ${r.status}`);
      league = await r.json(); leagueFail = '';
    } catch (e) { leagueFail = e.message; }
    renderLeague();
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
