  // ---- 국장 급등주 실전봇의 감시 종목: btclive.py /watch 의 암호문. 잠금 해제했을 때만 받아 보여 줌 (올려 두는 파일·GitHub 에는 없음)
  let kw = null, kwFail = false, kwBusy = false;
  // 살 조건: 09:35~10:00 사이에 5분봉이 시가 범위(09:00~09:15) 고가 위에서 끝나고 거래량이 충분, 살 값은 고가 +2% 안 (krsurge-live/live.py, laoer/krtrade/surge.py)
  const KW_WHY = { QUOTE_FAIL: '시세를 못 받아 건너뜀', STALE_QUOTE: '호가가 늦어 안 삼', API_429: '시세를 못 받아 건너뜀', VOLUME_LOW: '넘었지만 거래량 모자람', CHASE: '너무 올라서 안 삼', STALE_SIGNAL: '신호가 늦어 안 삼', WARNING: '경고 종목이라 안 삼', VI: 'VI 발동이라 안 삼' };
  const kwGap = r => r.price && r.high ? (r.price / r.high - 1) * 100 : null;
  // 첫 돌파가 나온 뒤(거절 사유가 거래량·조회 실패가 아님) 15분이 지나면 봇은 그 종목을 그날 다시 안 본다
  const kwDone = (r, min) => !!r.why && !['VOLUME_LOW', 'API_429', 'QUOTE_FAIL'].includes(r.why[1]) && /^\d\d:\d\d/.test(r.why[0] || '') && +r.why[0].slice(0, 2) * 60 + +r.why[0].slice(3, 5) + 15 < min;
  // [묶음, 묶음 안 순서]: 작을수록 위. 0 살 값 칸 안, 1 아직 아래(가까운 것부터), 2 너무 올라감, 3 가격 모름, 4 오늘 끝
  function kwRank(r, min) {
    const g = kwGap(r);
    return r.ordered || kwDone(r, min) ? [4, 0] : g == null ? [3, 0] : g > 2 ? [2, g] : g > 0 ? [0, g] : [1, -g];
  }
  function kwRow(r, shut, buying, done) {
    const gap = kwGap(r), mark = (ok, t) => `${ok == null ? '–' : ok ? '✓' : '✗'} ${t}`;
    const thin = r.why && r.why[1] === 'VOLUME_LOW';
    const checks = r.ordered ? '✓ 오늘 이미 주문함 (다시 안 삼)' : done ? '✗ 첫 돌파가 지나가 오늘은 끝' : [mark(gap == null ? null : gap > 0, '최고가 넘음'), mark(gap == null || gap <= 0 ? null : gap <= 2, '+2% 안'),
      thin ? mark(false, `거래량 모자람 (${esc(r.why[0] || '')})`) : mark(null, '거래량은 5분봉이 끝날 때 봄')].join(' · ');
    const x = v => Math.round((Math.min(4, Math.max(-12, v)) + 12) * 6.25);   // 막대 눈금 -12% ~ +4%
    const say = gap == null ? '가격 확인 못 함' : gap <= 0 ? `돌파까지 ${(-gap).toFixed(1)}%` : gap <= 2 ? `돌파 +${gap.toFixed(1)}%${buying && !done && !r.ordered ? ' (살 수 있는 칸)' : ''}` : `+${gap.toFixed(1)}% 너무 올라감`;
    const why = r.why && !thin && !r.ordered ? `<small class="muted" style="display:block">${esc(r.why[0] || '')} ${esc(KW_WHY[r.why[1]] || '조건에 안 맞아 안 삼')}</small>` : '';
    return `<div class="kw-row"${done || r.ordered ? ' style="opacity:.55"' : ''}><div><b>${esc(r.name)}</b><span class="${gap > 0 ? 'up' : ''}">${say}</span></div>
      <div aria-hidden="true" class="mf-bar kw-bar"><span class="mf-zone" style="left:75%;width:13%;background:color-mix(in srgb, var(--buy) 35%, transparent)"></span><i class="kw-line" style="left:75%"></i>${gap == null ? '' : `<i class="kw-fill${buying && !done && !r.ordered && gap > 0 && gap <= 2 ? ' mf-hit' : ''}" style="width:${x(gap)}%"></i>`}</div><small class="muted" style="display:block">${checks}</small>${why}</div>`;
  }
  function kwHtml(d, fail, now, live) {   // live = 실전 스위치: true 켜짐, false 꺼짐, 그 밖은 모름
    const head = `<h2>국장 급등주 감시 종목 <span class="pill ${live === true ? 'warn' : 'idle'}">${live === true ? '실전' : live === false ? '꺼짐' : '실전 여부 확인 못 함'}</span></h2>`;
    const card = body => `<section class="card">${head}${body}</section>`, muted = t => `<p class="muted" style="margin:0">${t}</p>`;
    if (!d) return card(muted(fail ? '목록을 못 받았어요 (PC 의 btc-live 나 실전봇 기록)' : '불러오는 중…'));
    const at = new Date(d.at * 1000).toISOString(), k = new Date(now + 324e5), min = k.getUTCHours() * 60 + k.getUTCMinutes();
    const old = d.day !== k.toISOString().slice(0, 10), names = a => a.map(esc).join(' · ');
    const time = live !== true ? live === false ? '실전 꺼짐' : '감시 기록' : old || min >= 616 ? '매수 시간 끝남' : min >= 600 ? '새 돌파는 끝' : min >= 575 ? '지금 매수 시간' : '09:35부터 매수';
    const shut = time === '매수 시간 끝남', buying = time === '지금 매수 시간', m = old ? 1440 : min;
    const rows = (d.rows || []).slice().sort((a, b) => { const p = kwRank(a, m), q = kwRank(b, m); return p[0] - q[0] || p[1] - q[1]; });
    // 실전봇은 켜져 있으면 몇 초마다 저장한다. 받은 때(d.got) 기준으로 본다: 탭을 가려 둔 동안 못 받은 것을 멈춤으로 안 침
    const got = d.got || now, gk = new Date(got + 324e5), gm = gk.getUTCHours() * 60 + gk.getUTCMinutes();
    const stuck = live !== false && !old && gm >= 545 && gm < 930 && got / 1000 - d.at > 180;
    return card(`${stuck ? '<div class="notice bad" role="alert">⚠ 실전봇 기록이 멈췄어요. 켜져 있는지 확인하세요</div>' : ''}${fail ? '<div class="notice bad" role="alert">⚠ 새로 받기 실패: 아래는 마지막으로 받은 목록</div>' : ''}
      <p style="margin:0 0 6px">${old ? `지난 장 <span class="muted">${esc(md(d.day))}</span> ` : ''}감시 중 <b>${num(d.on.length)}종목</b> <span class="pill ${time === '지금 매수 시간' ? 'ok' : 'idle'}">${time}</span></p>
      ${live === false ? '<div class="notice warn">실전을 꺼 둬서 새로 안 삽니다. 아래는 감시 기록이에요</div>' : ''}
      ${shut ? '<div class="notice warn">오늘은 더 안 삽니다 (새로 사는 시간은 09:35~10:00)</div>' : ''}
      ${time === '새 돌파는 끝' ? '<div class="notice warn">10:00까지 신호가 난 종목만, 신호 뒤 15분까지 삽니다</div>' : ''}
      <p class="src" style="margin:0 0 4px">살 조건: ① 09:35~10:00 에 끝난 5분봉이 <b>세로선(09:00~09:15 최고가)</b>을 넘음 ② 그 봉 거래량이 첫 15분 평균의 1.5배 이상 ③ 색칠한 칸(최고가 +2% 안)에서 삼 · 하루 3번, 최대 3종목</p>
      <p class="src" style="margin:0 0 8px">순서: 살 값 칸 안 → 최고가에 가까운 순 → 너무 오른 것 → 오늘 끝난 것. 09:35 전에 이미 돌파한 종목은 봇이 안 사는데 여기서는 구분이 안 됩니다</p>
      ${rows.length ? rows.map(r => kwRow(r, shut, buying, kwDone(r, m))).join('') : d.on.length ? `<p style="margin:0">${names(d.on)}</p>` : ''}
      ${d.off.length ? muted(`${old ? '그날' : '오늘'} 빠진 ${num(d.off.length)}종목: ${names(d.off)}`) : ''}
      <p class="src">실전봇 마지막 기록 ${esc(kst(at))} (${esc(ago(at))}) · 지금 가격은 네이버 기준 30초마다</p>`);
  }
  function renderKw() {
    const d = DEMO ? { day: new Date(Date.now() + 324e5).toISOString().slice(0, 10), at: Math.floor(Date.now() / 1000), on: ['예시전자', '예시화학', '예시바이오', '예시통신', '예시제약'], off: ['예시건설'], rows: [['예시전자', 10100], ['예시화학', 9750, ['09:40', 'VOLUME_LOW']], ['예시바이오', 10450], ['예시통신', 10150, ['09:35', 'CHASE']], ['예시제약', 10080, null, true]].map(([name, price, why, ordered]) => ({ name, price, high: 10000, why, ordered })) } : kw;   // 지어낸 종목
    if (!password) { kw = null; kwFail = false; }
    el('dt-watch').innerHTML = DEMO || password ? kwHtml(password || DEMO ? d : null, kwFail, Date.now(), maxfee ? maxfee.surgeLive : null) : '';
    if (password && !kw && !kwFail) loadKw();
  }
  async function loadKw() {
    const pw = password;
    if (DEMO || !pw || kwBusy || document.hidden) return;
    kwBusy = true;
    try {
      const r = await fetch(`${BC_URL}/watch?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(8000) });
      const v = r.ok ? await decrypt(pw, (await r.json()).secret) : null;
      if (pw !== password) return;   // 받는 사이 잠갔으면 버림
      if (v) kw = { ...v, got: Date.now() };
      kwFail = !v;
    } catch { kwFail = true; }
    finally { kwBusy = false; }
    renderKw();
  }
