  // ---- 국장 급등주 실전봇의 감시 종목: btclive.py /watch 의 암호문. 잠금 해제했을 때만 받아 보여 줌 (올려 두는 파일·GitHub 에는 없음)
  let kw = null, kwFail = false, kwBusy = false;
  // 살 조건: 09:35~10:00 사이에 5분봉이 시가 범위(09:00~09:15) 고가 위에서 끝나고 거래량이 충분, 살 값은 고가 +2% 안 (krsurge-live/live.py, laoer/krtrade/surge.py)
  const KW_WHY = { QUOTE_FAIL: '시세를 못 받아 건너뜀', STALE_QUOTE: '호가가 늦어 안 삼', API_429: '시세를 못 받아 건너뜀', VOLUME_LOW: '넘었지만 거래량 모자람', CHASE: '너무 올라서 안 삼', STALE_SIGNAL: '신호가 늦어 안 삼', WARNING: '경고 종목이라 안 삼', VI: 'VI 발동이라 안 삼' };
  function kwRow(r, shut) {
    const gap = r.price && r.high ? (r.price / r.high - 1) * 100 : null;
    const x = v => Math.round((Math.min(4, Math.max(-12, v)) + 12) * 6.25);   // 막대 눈금 -12% ~ +4%
    const say = gap == null ? '가격 확인 못 함' : gap <= 0 ? `돌파까지 ${(-gap).toFixed(1)}%` : gap <= 2 ? `돌파 +${gap.toFixed(1)}%${shut ? '' : ' (살 수 있는 칸)'}` : `+${gap.toFixed(1)}% 너무 올라감`;
    const why = r.why ? `<small class="muted">${esc(r.why[0] || '')} ${esc(KW_WHY[r.why[1]] || '조건에 안 맞아 안 삼')}</small>` : '';
    return `<div class="kw-row"><div><b>${esc(r.name)}</b><span class="${gap > 0 ? 'up' : ''}">${say}</span></div>
      <div aria-hidden="true" class="mf-bar kw-bar"><span class="mf-zone" style="left:75%;width:13%;background:color-mix(in srgb, var(--buy) 35%, transparent)"></span><i class="kw-line" style="left:75%"></i>${gap == null ? '' : `<i class="kw-fill${!shut && gap > 0 && gap <= 2 ? ' mf-hit' : ''}" style="width:${x(gap)}%"></i>`}</div>${why}</div>`;
  }
  function kwHtml(d, fail, now) {
    const head = '<h2>국장 급등주 감시 종목 <span class="pill warn">실전</span></h2>';
    const card = body => `<section class="card">${head}${body}</section>`, muted = t => `<p class="muted" style="margin:0">${t}</p>`;
    if (!d) return card(muted(fail ? '목록을 못 받았어요 (PC 의 btc-live 나 실전봇 기록)' : '불러오는 중…'));
    const at = new Date(d.at * 1000).toISOString(), k = new Date(now + 324e5), min = k.getUTCHours() * 60 + k.getUTCMinutes();
    const old = d.day !== k.toISOString().slice(0, 10), names = a => a.map(esc).join(' · ');
    const time = old || min >= 600 ? '매수 시간 끝남' : min >= 575 ? '지금 매수 시간' : '09:35부터 매수';
    const rows = (d.rows || []).slice().sort((a, b) => (b.price / b.high || 0) - (a.price / a.high || 0));   // 고가에 가까운(넘은) 것부터
    // 실전봇은 켜져 있으면 몇 초마다 저장한다. 받은 때(d.got) 기준으로 본다: 탭을 가려 둔 동안 못 받은 것을 멈춤으로 안 침
    const got = d.got || now, gk = new Date(got + 324e5), gm = gk.getUTCHours() * 60 + gk.getUTCMinutes();
    const stuck = !old && gm >= 545 && gm < 930 && got / 1000 - d.at > 180;
    return card(`${stuck ? '<div class="notice bad" role="alert">⚠ 실전봇 기록이 멈췄어요. 켜져 있는지 확인하세요</div>' : ''}${fail ? '<div class="notice bad" role="alert">⚠ 새로 받기 실패: 아래는 마지막으로 받은 목록</div>' : ''}
      <p style="margin:0 0 6px">${old ? `지난 장 <span class="muted">${esc(md(d.day))}</span> ` : ''}감시 중 <b>${num(d.on.length)}종목</b> <span class="pill ${time === '지금 매수 시간' ? 'ok' : 'idle'}">${time}</span></p>
      <p class="src" style="margin:0 0 8px">살 조건: ① 09:35~10:00 ② 5분봉이 <b>세로선(09:00~09:15 최고가)</b>을 넘어 끝남 ③ 거래량 충분 ④ 색칠한 칸(최고가 +2% 안)에서 삼</p>
      ${rows.length ? rows.map(r => kwRow(r, time === '매수 시간 끝남')).join('') : d.on.length ? `<p style="margin:0">${names(d.on)}</p>` : ''}
      ${d.off.length ? muted(`${old ? '그날' : '오늘'} 빠진 ${num(d.off.length)}종목: ${names(d.off)}`) : ''}
      <p class="src">실전봇 마지막 기록 ${esc(kst(at))} (${esc(ago(at))}) · 지금 가격은 네이버 기준 30초마다</p>`);
  }
  function renderKw() {
    const d = DEMO ? { day: new Date(Date.now() + 324e5).toISOString().slice(0, 10), at: Math.floor(Date.now() / 1000), on: ['예시전자', '예시화학'], off: ['예시건설'] } : kw;   // 지어낸 종목
    if (!password) { kw = null; kwFail = false; }
    el('dt-watch').innerHTML = DEMO || password ? kwHtml(password || DEMO ? d : null, kwFail, Date.now()) : '';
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
