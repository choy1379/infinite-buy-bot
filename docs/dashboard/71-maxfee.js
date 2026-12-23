  // ---- MAX 구독료 벌기 (실제 돈, 손으로 주문): docs/dashboard/maxfee.py 가 maxfee-data 브랜치에 올림.
  //      공개분은 횟수·승패만. 금액은 암호문(secret)이라 무한매수 탭에서 잠금 해제했을 때만
  let maxfee = null, maxFull = null, maxMac = null, maxFail = '';
  function maxfeeHtml(m, s, fail, now) {
    const head = '<h2>MAX 구독료 벌기 <span class="pill warn">실전</span></h2>';
    if (!m) return `<section class="card">${head}<p class="muted" style="margin:0">${fail ? `기록을 못 받았어요 (${esc(fail)})` : '불러오는 중…'}</p></section>`;
    const warn = [m.error, m.bad ? `못 읽은 줄 ${num(m.bad)}개 (아래 숫자에서 빠졌어요)` : '',
      now - Date.parse(m.at) > 864e5 ? `${kst(m.at)} 뒤로 새로 확인되지 않았어요` : '', fail ? `새로 받기 실패 (${fail})` : ''].filter(Boolean);
    const usd = v => v == null ? '–' : `<span class="${sign(v)}">${v < 0 ? '-' : v > 0 ? '+' : ''}$${Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>`;
    const locked = m.n == null ? '–' : `<small class="muted">${password ? '금액을 아직 못 풀었어요' : '잠금 해제하면 보여요'}</small>`;
    const cell = (k, v) => `<div><dt>${k}</dt><dd class="mono">${v}</dd></div>`;
    return `<section class="card">${head}${warn.map(t => `<div class="notice bad" role="alert">⚠ ${esc(t)}</div>`).join('')}
      <dl class="kv">${cell('횟수', m.n == null ? '–' : `${num(m.n)}/30번`)}${cell('승패', m.n == null ? '–' : `${num(m.win)}승 ${num(m.loss)}패${m.n - m.win - m.loss ? ` ${num(m.n - m.win - m.loss)}무` : ''}`)}
        ${cell('누적 손익', s ? usd(s.pnl) : locked)}${cell('보유 중 최대 손실', s ? (s.worst == null ? '기록 없음' : usd(s.worst)) + (s.noWorst && s.worst != null ? ` <small class="muted">${num(s.noWorst)}번 기록 없음</small>` : '') : locked)}</dl>
      <p class="src">SOXX 프리장 -4~-7%인 날 SOXL${s && s.budget ? `, ${esc(s.budget)}` : ''}, 한국 01:00 매수 → 04:00 매도, 주문은 손으로</p></section>`;
  }
  function renderMaxfee() {
    const box = el('dt-max');
    if (!password || (maxfee && !maxfee.secret)) maxFull = maxMac = null;   // 못 읽음으로 올라오면 예전 금액도 지움
    else if (maxfee && maxMac !== maxfee.secret.mac) {
      const mac = maxMac = maxfee.secret.mac;
      maxFull = null;   // 새 횟수 옆에 예전 금액이 보이지 않게
      decrypt(password, maxfee.secret).then(v => { if (password && maxMac === mac) { maxFull = v; renderMaxfee(); } }, () => {});
    }
    const s = DEMO ? demoMaxfee().money : password ? maxFull : null;
    try { box.innerHTML = maxfeeHtml(maxfee, s, maxFail, Date.now()); } catch (e) { box.innerHTML = maxfeeHtml(null, null, '형식이 달라요', 0); }
  }
  async function loadMaxfee() {
    if (DEMO) maxfee = demoMaxfee().open;
    else try {
      const r = await fetch(`${source('maxfee-data', 'maxfee.json')}?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
      if (!r.ok) throw new Error(r.status === 404 ? '파일 없음' : `HTTP ${r.status}`);
      maxfee = await r.json(); maxFail = '';
    } catch (e) { maxFail = e.message; }
    renderMaxfee();
  }
  function demoMaxfee() {   // 지어낸 숫자 (실제 계좌와 무관)
    return { open: { at: new Date().toISOString(), error: null, n: 4, win: 3, loss: 1, bad: 0 }, money: { pnl: 12.34, worst: -45.67, noWorst: 1, budget: '$500' } };
  }
