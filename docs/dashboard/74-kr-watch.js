  // ---- 국장 급등주 실전봇의 감시 종목: btclive.py /watch 의 암호문. 잠금 해제했을 때만 받아 보여 줌 (올려 두는 파일·GitHub 에는 없음)
  let kw = null, kwFail = false, kwBusy = false;
  function kwHtml(d, fail, now) {
    const head = '<h2>국장 급등주 감시 종목 <span class="pill warn">실전</span></h2>';
    const card = body => `<section class="card">${head}${body}</section>`, muted = t => `<p class="muted" style="margin:0">${t}</p>`;
    if (!d) return card(muted(fail ? '목록을 못 받았어요 (PC 의 btc-live 나 실전봇 기록)' : '불러오는 중…'));
    const at = new Date(d.at * 1000).toISOString(), old = d.day !== new Date(now + 324e5).toISOString().slice(0, 10);
    const names = a => a.map(esc).join(' · ');
    return card(`${fail ? '<div class="notice bad" role="alert">⚠ 새로 받기 실패: 아래는 마지막으로 받은 목록</div>' : ''}
      <p style="margin:0 0 8px">${old ? `지난 장 <span class="muted">${esc(md(d.day))}</span> ` : ''}감시 중 <b>${num(d.on.length)}종목</b>${d.on.length ? `<br>${names(d.on)}` : ''}</p>
      ${d.off.length ? muted(`${old ? '그날' : '오늘'} 빠진 ${num(d.off.length)}종목: ${names(d.off)}`) : ''}
      <p class="src">실전봇 마지막 기록 ${esc(kst(at))} (${esc(ago(at))})</p>`);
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
      if (v) kw = v;
      kwFail = !v;
    } catch { kwFail = true; }
    finally { kwBusy = false; }
    renderKw();
  }
