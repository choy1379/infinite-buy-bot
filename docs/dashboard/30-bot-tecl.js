  const LEG = { first: '첫매수LOC', avg: '평단LOC', star: '별LOC', quarter: '쿼터LOC', target: '목표지정가' };
  const PHASE = { first: '첫 매수', first_half: '전반전', second_half: '후반전', exhausted: '소진' };
  const STATUS = { filled: '체결', partial: '일부 체결', unfilled: '미체결', pending: '대기', planned: '안내만', error: '주문 오류' };
  const DAYSTAT = { placed: '', dry_run: '모의', alert: '알림 전용', blocked: '건너뜀(수동 주문 있음)', missed: '주문 시간 놓침', failed: '주문 실패', placing: '주문 중' };

  let data = null, secret = null, password = null;
  const el = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const num = v => (v === null || v === undefined || v === '') ? null : Number(v);
  const usd = v => num(v) === null ? '–' : (num(v) < 0 ? '-$' : '$') + Math.abs(num(v)).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const qty = v => num(v) === null ? '–' : num(v).toLocaleString('en-US', { maximumFractionDigits: 4 });
  const pct = (v, mul = 100) => num(v) === null ? '–' : `${num(v) * mul >= 0 ? '+' : ''}${(num(v) * mul).toFixed(2)}%`;
  const sign = v => num(v) === null ? '' : (num(v) > 0 ? 'up' : num(v) < 0 ? 'down' : '');
  const kst = iso => {
    if (!iso) return '–';
    const p = Object.fromEntries(new Intl.DateTimeFormat('en-US', { timeZone: 'Asia/Seoul', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
      .formatToParts(new Date(iso)).map(x => [x.type, x.value]));
    return `${p.month}/${p.day} ${p.hour}:${p.minute}`;
  };
  const seoulHms = t => new Date(t).toLocaleTimeString('en-GB', { timeZone: 'Asia/Seoul', hourCycle: 'h23' });   // '실시간 06:32' 같은 시각은 보는 기기가 아니라 늘 한국 시간
  const ago = iso => { const m = Math.round((Date.now() - new Date(iso)) / 60000); return m < 1 ? '방금' : m < 60 ? `${m}분 전` : m < 1440 ? `${Math.floor(m / 60)}시간 전` : `${Math.floor(m / 1440)}일 전`; };
  const md = d => d ? d.slice(5).replace('-', '/') : '';

  function source(branch = BRANCH, file = 'dashboard.json') {
    const q = new URLSearchParams(location.search).get('src');
    if (q && file === 'dashboard.json') return q;
    const m = location.hostname.match(/^([^.]+)\.github\.io$/i);
    const repo = location.pathname.split('/').filter(Boolean)[0];
    if (m && repo) return `https://raw.githubusercontent.com/${m[1]}/${repo}/${branch}/${file}`;
    // 봇 PC 주소(8765·Funnel)는 dashboard.json 만 대신 받아 줌 → journal·alt·아침 요약은 GitHub 에서 직접 (예전엔 404 라 토론룸이 비었음)
    return file === 'dashboard.json' ? file : `https://raw.githubusercontent.com/${REPO}/${branch}/${file}`;
  }

  // ---- '다른 종목이었다면': 이번 사이클에 TECL 보유·평단이 바뀐 날마다 같은 금액을 그 종목 그날 종가로 샀다고(판 날은 같은 비율로 팔았다고) 가정
  // 종가는 GitHub Actions 가 alt-data 브랜치에 올리는 alt.json (봇과 무관). 수동 매수·매도도 보유 변화로 잡힘
  let dtMode = 'live';   // 단타 화면 모드: live(실시간 봇 기록, 기본) / ref(백테스트·참고). 시장 탭을 바꿔도 그대로, 새로 고치면 실시간으로 돌아옴
  let dtJournal = null, dtOnlyBad = false, dtMarket = localStorage.getItem('ibb-dt-market');   // 공개 단타 journal (daytrade-journal.json)
  let alt = null, heroSym = null, livePx = {};   // livePx: 봇 PC /api/market 의 실시간 시세 {종목: {price, at}}
  function whatIf(sym) {
    const px = alt && alt.closes && alt.closes[sym];
    if (!px || !secret || !data.cycle) return null;
    const days = (secret.days || []).filter(d => d.date >= data.cycle.started).sort((a, b) => a.date < b.date ? -1 : 1);
    let q = 0, cost = 0, tq = 0, tc = 0;   // q·cost: 가정 종목, tq·tc: 직전 TECL 수량·매입금액
    for (const d of days) {
      for (const [nq, na] of [[d.qtyBefore, d.avgBefore], [d.qtyAfter, d.avgAfter]]) {
        if (num(nq) === null) continue;
        const nQ = num(nq), nC = nQ * (num(na) ?? (tq ? tc / tq : 0));   // 평단이 비면 직전 평단
        if (nQ > tq) { if (!px[d.date]) return null; q += (nC - tc) / px[d.date]; cost += nC - tc; }
        else if (nQ < tq) { q *= nQ / tq; cost *= nQ / tq; }
        tq = nQ; tc = nC;
      }
    }
    const last = Object.keys(px).sort().pop(), lv = livePx[sym];
    if (!q || !cost) return null;
    const now = lv ? lv.price : px[last];
    return { rate: q * now / cost - 1, pl: q * now - cost, qty: q, avg: cost / q, at: lv ? `${kst(lv.at)} 실시간` : `${md(last)} 시세` };
  }

  // 오늘 등락률: 지금 값(실시간, 없으면 마지막 종가) ÷ 이미 마감한 직전 정규장 종가 - 1
  const DROP_SYMS = ['TECL', 'SOXL'];
  function dayRate(sym, lv = livePx[sym]) {
    const px = alt && alt.closes && alt.closes[sym];
    if (!px) return null;
    const ds = Object.keys(px).sort();
    // 장 마감(미국 16시) 전이면 그 전날 종가가 기준. at-16시간의 뉴욕 날짜 이하 = 이미 마감한 날
    const base = lv && new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(new Date(new Date(lv.at) - 16 * 3600000));
    const prev = lv ? ds.filter(d => d <= base).pop() : ds[ds.length - 2];
    return prev ? (lv ? lv.price : px[ds[ds.length - 1]]) / px[prev] - 1 : null;
  }
  const dropLv = r => r === null || r > -0.01 ? 0 : Math.min(5, Math.floor(-r * 100));
  const dropBadge = r => dropLv(r) ? `<span class="dropb mono" style="--lv:${dropLv(r)}" title="오늘 ${pct(r)}">오늘 ${pct(r)}</span>` : '';

  // ---- 복호화: PBKDF2-SHA256 → HMAC-SHA256 카운터 모드 (봇의 laoer/dashboard.py 와 동일)
  const b64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
  const cat = (a, b) => { const o = new Uint8Array(a.length + b.length); o.set(a); o.set(b, a.length); return o; };
  const keyCache = new Map();  // 30초마다 오는 실시간 계좌는 솔트가 같아서 키를 다시 만들지 않음
  async function decrypt(pw, box) {
    const subtle = crypto.subtle;
    const ck = `${box.iter}:${box.salt}:${pw}`;
    let keys = keyCache.get(ck);
    if (!keys) {
      const base = await subtle.importKey('raw', new TextEncoder().encode(pw), 'PBKDF2', false, ['deriveBits']);
      const bits = new Uint8Array(await subtle.deriveBits({ name: 'PBKDF2', hash: 'SHA-256', salt: b64(box.salt), iterations: box.iter }, base, 512));
      const hk = raw => subtle.importKey('raw', raw, { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
      keys = [await hk(bits.slice(0, 32)), await hk(bits.slice(32))];
      keyCache.clear(); keyCache.set(ck, keys);
    }
    const [ek, mk] = keys;
    const nonce = b64(box.nonce), ct = b64(box.ct), want = b64(box.mac);
    const mac = new Uint8Array(await subtle.sign('HMAC', mk, cat(nonce, ct)));
    if (mac.length !== want.length || mac.some((b, i) => b !== want[i])) throw new Error('bad-password');
    const out = new Uint8Array(ct.length);
    for (let i = 0; i * 32 < ct.length; i++) {
      const ctr = new Uint8Array(4); new DataView(ctr.buffer).setUint32(0, i);
      const ks = new Uint8Array(await subtle.sign('HMAC', ek, cat(nonce, ctr)));
      for (let j = 0; j < 32 && i * 32 + j < ct.length; j++) out[i * 32 + j] = ct[i * 32 + j] ^ ks[j];
    }
    return JSON.parse(new TextDecoder().decode(out));
  }
  window.__teclDecrypt = decrypt; // 테스트용

  async function unlock(pw, quiet) {
    if (!data || !data.secret) { if (!quiet) el('lockmsg').textContent = '잠긴 정보가 없어요 (봇 설정에 비밀번호가 없음).'; return; }
    try {
      secret = await decrypt(pw, data.secret);
      if (acctData && new Date(acctData.at) > new Date(data.updatedAt)) applyLive(acctData);   // 1분마다 다시 받는 스냅샷이 더 새 실시간 값을 덮지 않게
      else acctWait = true;   // 실시간 값 오기 전까진 스냅샷 숫자를 흐리게 (못 받으면 pollAccount가 풂)
      if (dtSecret && dtSecretAt > new Date(data.updatedAt)) { secret.daytrade = dtSecret; if (krSecret) secret.krtrade = krSecret; }   // 단타(미장·국장) 보유 현재가도 같은 이유
      password = pw;
      useTunnel(secret.liveUrl);
      el('lock').hidden = true;
      render();
      pollAccount();
    } catch (e) {
      secret = null;
      if (!quiet) { el('lockmsg').textContent = '비밀번호가 맞지 않아요.'; el('pw').select(); }
    }
  }

  el('unlock').addEventListener('submit', async ev => {
    ev.preventDefault();
    const pw = el('pw').value;
    if (!pw) return;
    await unlock(pw, false);
    if (secret && el('remember').checked) { try { localStorage.setItem(PW_KEY, pw); } catch (e) {} }
  });

  function lockAgain() {
    secret = null; password = null; dtSecret = null; krSecret = null; dtSecretAt = null; acctLive = null; acctOk = false; acctData = null; acctWait = false; clearTimeout(acctTimer);
    try { localStorage.removeItem(PW_KEY); } catch (e) {}
    el('pw').value = '';
    el('lock').hidden = false;
    el('pcmem').hidden = true; el('pcmem').textContent = '';
    render();
  }

  function renderStatus() {
    const stale = (Date.now() - new Date(data.updatedAt)) / 60000 > STALE_MIN;
    let pill = '<span class="pill ok">봇 동작 중</span>';
    if (data.bot && data.bot.lastError) pill = '<span class="pill bad">오류 발생</span>';
    else if (stale) pill = '<span class="pill warn">소식 없음</span>';
    const mode = (String(data.mode).match(/\(([^)]+)\)/) || [])[1] || data.mode;   // '실거래(LIVE)' → 'LIVE'
    if (pill.includes('ok')) pill = `<span class="pill ok">${esc(mode)}</span>`;
    el('status').innerHTML = pill.replace('<span', `<span title="${esc(data.mode)} · 마지막 갱신 ${kst(data.updatedAt)} (${ago(data.updatedAt)})"`);
    let notice = '';
    if (data.bot && data.bot.lastError) notice = `<div class="notice bad">봇 오류 (${kst(data.bot.lastErrorAt)}): ${esc(data.bot.lastError)}</div>`;
    else if (stale) notice = `<div class="notice warn">${Math.floor((Date.now() - new Date(data.updatedAt)) / 3600000)}시간째 갱신이 없어요. 봇 PC가 꺼졌거나 절전 중일 수 있어요.</div>`;
    if (data.buyPaused) notice += `<div class="notice warn">⏸ 매수 중지 — 새 매수 주문을 내지 않아요. 익절 매도는 그대로.</div>`;
    el('notice').innerHTML = notice;
  }

  function renderStats() {
    const p = data.position || {};
    const t = num(p.t), splits = data.splits || 20;
    const tPct = t === null ? 0 : Math.min(100, t / splits * 100);
    const phase = t === null ? '보유 없음' : t >= splits - 1 ? '소진' : t < splits / 2 ? '전반전' : '후반전';
    const ns = data.nextSession;
    const c = data.cycle;
    // 잠금 해제 시: 계좌 실시간 값이 있으면 그걸로 (30초마다), 없으면 올려둔 보유·현재가로
    const syms = alt && secret && data.cycle ? ['SOXL', 'TQQQ'].filter(s => s !== data.symbol && whatIf(s)) : [];
    if (!syms.includes(heroSym)) heroSym = null;
    const w = heroSym && whatIf(heroSym), wBase = w && whatIf(data.symbol);
    const wDay = w && DROP_SYMS.includes(heroSym) ? dayRate(heroSym) : null, wLv = w && w.rate < 0 ? dropLv(wDay) : 0;
    const tabs = syms.length && p.hasPosition ? `<div class="tabs mini" role="tablist" aria-label="비교 종목">${[null, ...syms].map(s =>
      `<button type="button" role="tab" data-sym="${s || ''}" aria-selected="${s === heroSym}">${s ? s + ' 가정' : esc(data.symbol) + ' 실거래'}</button>`).join('')}</div>` : '';
    const live = secret && (secret.account || []).find(it => String(it.symbol).toUpperCase() === String(data.symbol).toUpperCase());
    const h = secret && secret.holding;
    const rate = live ? num(live.plRate) : num(p.plRate);
    const day = live && num(live.dayRate) !== null ? num(live.dayRate) : DROP_SYMS.includes(String(data.symbol).toUpperCase()) ? dayRate(data.symbol) : null;
    const dLv = rate < 0 ? dropLv(day) : 0;
    const plUsd = live ? num(live.pl) : h ? num(h.qty) * (num(secret.price) - num(h.avg)) : null;
    const fx = secret ? num(secret.fx) : null;
    // 원화: 토스 원화 탭처럼 지금 평가액 × 지금 환율 − 산 날 환율 원가 (환차손익 포함). 원가를 모르면 달러 손익 × 지금 환율
    const oc = live && fx ? openCost(live) : null;
    const plKrw = oc && num(live.value) !== null ? num(live.value) * fx - oc.krw : plUsd !== null && fx ? plUsd * fx : null;
    const amt = plUsd === null || Number.isNaN(plUsd) ? '' : `<div class="amt mono ${sign(plUsd)}">${plUsd >= 0 ? '+' : ''}${usd(plUsd)}${plKrw !== null ? ` · <span class="${sign(plKrw)}">${plKrw >= 0 ? '+' : '-'}₩${Math.round(Math.abs(plKrw)).toLocaleString('ko-KR')}</span>` : ''}</div>`;
    const tgt = num(data.targetPct), now = rate === null ? null : rate * 100;
    const toGo = tgt !== null && now !== null ? tgt - now : null;
    const goal = toGo === null ? `목표 +${esc(data.targetPct)}%에서 ¾ 익절`
      : toGo <= 0 ? `목표 +${esc(data.targetPct)}% 도달 · ¾ 익절 주문 나감` : `목표 +${esc(data.targetPct)}%까지 ${toGo.toFixed(2)}%p · ¾ 익절`;
    const gPct = toGo === null ? 0 : Math.max(0, Math.min(100, now / tgt * 100));
    el('stats').innerHTML = `
      <div class="stat hero${w ? ' refnote' : ''}${acctWait && !w ? ' wait' : ''}"${acctWait && !w ? ' aria-busy="true"' : ''}><div class="hl"><div class="label">평가손익${w ? ` · ${heroSym} 가정 <span class="pill idle">가정 · 실제 거래 아님</span>` : ''}</div>${tabs}</div>
      ${w ? `<div class="value mono ${sign(w.rate)}${wLv ? ' drop" style="--lv:' + wLv : ''}">${pct(w.rate)}${dropBadge(wDay)}</div>
        <div class="amt mono ${sign(w.pl)}">${w.pl >= 0 ? '+' : ''}${usd(w.pl)}${fx ? ` · ${w.pl >= 0 ? '+' : '-'}₩${Math.round(Math.abs(w.pl * fx)).toLocaleString('ko-KR')}` : ''}</div>
        <div class="sub"><span class="mono">${w.qty.toFixed(1)}주 · 평단 ${usd(w.avg)}</span> · 같은 날·같은 금액 매수 가정 · ${w.at} 기준${wBase ? ` · 같은 기준 ${esc(data.symbol)} ${pct(wBase.rate)}` : ''}</div></div>` : `
        <div class="value mono ${sign(rate)}${dLv ? ' drop" style="--lv:' + dLv : ''}">${p.hasPosition ? pct(rate) + dropBadge(day) : '–'}</div>
        ${p.hasPosition ? amt : ''}
        ${p.hasPosition && toGo !== null ? `<div class="bar" role="img" aria-label="목표까지 ${gPct.toFixed(0)}% 왔음"><span style="width:${gPct}%"></span></div>` : ''}
        <div class="sub">${goal}</div></div>`}
      <div class="stat"><div class="label">T값</div>
        <div class="value mono">${t === null ? '0' : t.toFixed(2)}<span class="muted" style="font-size:.9rem"> / ${splits}</span></div>
        <div class="bar ${t !== null && t >= splits / 2 ? 'half' : ''}" role="img" aria-label="자금 사용 ${tPct.toFixed(0)}%"><span style="width:${tPct}%"></span></div>
        <div class="sub">${phase}${data.buyPaused ? ' · 매수 중지' : ''}</div></div>
      <div class="stat"><div class="label">사이클</div>
        <div class="value">${c ? `#${c.id}` : '–'}</div>
        <div class="sub">${c ? `${md(c.started)} 시작 · ${c.tradingDays}거래일째` : data.buyPaused ? '매수 중지' : '다음 장에 새로 시작'}</div></div>
      <div class="stat"><div class="label">다음 주문${ns ? ' ' + kst(ns.orderAt).split(' ')[0] : ''}</div>
        <div class="value mono">${ns ? kst(ns.orderAt).split(' ').pop() : '–'}</div>
        <div class="sub">${ns ? `장 ${kst(ns.start).split(' ').pop()}~${kst(ns.end).split(' ').pop()}` : ''}</div></div>`;
  }

  function renderSecret() {
    const box = el('secret');
    if (!secret) { box.hidden = true; el('lock').hidden = !data.secret ? true : false; return; }
    box.hidden = false;
    const h = secret.holding, c = secret.cycle || {};
    const value = h ? num(h.qty) * num(h.lastPrice) : null;
    // 원 탭: 지금 환율로 환산한 대략치 (실현 손익 카드와 같은 $|원 선택을 같이 씀). 평단은 달러 가격이라 그대로
    const fx = num(secret.fx), krw = rCur === 'KRW' && fx;
    const m = v => num(v) === null ? '–' : krw ? money(num(v) * fx, 'KRW') : usd(v);
    box.innerHTML = `
      <div style="display:flex;align-items:center;gap:8px;margin-bottom:8px">
        <h2 style="margin:0">금액 정보</h2>
        ${fx ? `<div class="tabs mini" role="tablist" aria-label="통화">${['USD', 'KRW'].map(c =>
          `<button type="button" role="tab" data-rcur="${c}" aria-selected="${c === (krw ? 'KRW' : 'USD')}">${c === 'USD' ? '$' : '원'}</button>`).join('')}</div>` : ''}
        <button class="ghost" id="relock" type="button" style="margin-left:auto">다시 잠그기</button></div>
      <dl class="kv">
        <div><dt>보유</dt><dd class="mono">${h ? `${qty(h.qty)}주 · 평단 ${usd(h.avg)}` : '0주'}</dd></div>
        <div><dt>평가금액</dt><dd class="mono">${value === null ? '–' : m(value)}</dd></div>
        <div><dt>매수가능</dt><dd class="mono">${m(secret.cash)}</dd></div>
        <div><dt>사이클 원금</dt><dd class="mono">${m(c.seed)} · 1회 ${m(c.unit)}</dd></div>
        <div><dt>누적 매수·매도</dt><dd class="mono">${m(c.bought)} · ${m(c.sold)}</dd></div>
      </dl>${quarterFold(m)}${krw ? `<p class="muted" style="font-size:0.75rem;margin:6px 0 0">환율 ₩${Math.round(fx * 100) / 100} 기준 환산</p>` : ''}`;
    el('relock').addEventListener('click', lockAgain);
  }

  // ---- 쿼터매도 체결만: (체결가 - 그날 주문 전 평단) × 수량. 봇 장부 기준(최근 120일, 수수료 전)이라 실현 손익 카드(토스 평균단가)와 다름
  function quarterFold(m) {
    const rows = [];
    for (const d of secret.days || []) for (const o of d.orders || []) {
      const q = num(o.filledQty), px = num(o.filledAvg), avg = num(d.avgBefore);
      if (o.leg === 'quarter' && q && px && avg) rows.push({ date: d.date, q, px, pl: q * (px - avg), rate: px / avg - 1 });
    }
    if (!rows.length) return '';
    const pl = rows.reduce((a, r) => a + r.pl, 0), cost = rows.reduce((a, r) => a + r.q * r.px - r.pl, 0);
    return `<details class="more" data-fold="quarter"${openAttr('quarter')}><summary>쿼터매도 ${rows.length}번 · <span class="mono ${sign(pl)}">${pl > 0 ? '+' : ''}${m(pl)} (${pct(pl / cost)})</span></summary>
      <div class="table-wrap"><table><thead><tr><th>날짜</th><th class="num">수량</th><th class="num">체결가</th><th class="num">손익</th><th class="num">평단 대비</th></tr></thead>
      <tbody>${rows.map(r => `<tr><td class="mono">${md(r.date)}</td><td class="num mono">${qty(r.q)}</td><td class="num mono">${usd(r.px)}</td>
        <td class="num mono ${sign(r.pl)}">${r.pl > 0 ? '+' : ''}${m(r.pl)}</td><td class="num mono ${sign(r.rate)}">${pct(r.rate)}</td></tr>`).join('')}</tbody></table></div>
      <p class="muted" style="font-size:0.75rem;margin:6px 0 0">봇 장부 평단 기준, 수수료 전, 최근 120일. 실현 손익 카드와 별개.</p></details>`;
  }

  // ---- 계좌 전체: 봇 종목 외 보유 종목까지 (잠금 해제 시). 로고는 공개 로고 이미지, 없으면 글자
  const money = (v, cur) => num(v) === null ? '–' : cur === 'KRW'
    ? `${num(v) < 0 ? '-' : ''}₩${Math.round(Math.abs(num(v))).toLocaleString('ko-KR')}` : usd(v);
  const sgnMoney = (v, cur) => num(v) === null ? '–' : `${num(v) > 0 ? '+' : ''}${money(v, cur)}`;
  function logo(it) {
    const s = String(it.symbol || '');
    const kr = it.market === 'KR' || it.currency === 'KRW' || /^\d{6}$/.test(s);
    const src = kr ? `https://file.alphasquare.co.kr/media/images/stock_logo/kr/${encodeURIComponent(s)}.png`
      : `https://financialmodelingprep.com/image-stock/${encodeURIComponent(s.toUpperCase())}.png`;
    const txt = esc(kr ? (it.name || s).replace(/\s/g, '').slice(0, 2) : s.toUpperCase().slice(0, 4));
    return `<img class="logo" src="${src}" alt="${txt}" loading="lazy" referrerpolicy="no-referrer"
      onerror="this.replaceWith(Object.assign(document.createElement('span'), { className: 'logo txt', textContent: this.alt }))">`;
  }
  function renderAccount() {
    const box = el('acct'), items = secret && secret.account;
    if (!items) { box.hidden = true; return; }
    box.hidden = false;
    if (!items.length) { box.innerHTML = '<h2>계좌 전체</h2><div class="err">보유 종목이 없어요.</div>'; return; }
    const sorted = items.slice().sort((a, b) => (a.currency === b.currency ? 0 : a.currency === 'USD' ? -1 : 1) || (num(b.value) || 0) - (num(a.value) || 0));
    const curSum = {};
    for (const it of items) curSum[it.currency || 'USD'] = (curSum[it.currency || 'USD'] || 0) + (num(it.value) || 0);
    const rows = sorted.map(it => {
      const w = curSum[it.currency || 'USD'] ? (num(it.value) || 0) / curSum[it.currency || 'USD'] * 100 : 0;
      const r = num(it.plRate), dr = num(it.dayRate);
      const isBot = data && String(it.symbol).toUpperCase() === String(data.symbol).toUpperCase();
      const tickerOnly = (it.currency || 'USD') === 'USD' && !/[가-힣]/.test(it.name || '');
      const on = String(it.symbol).toUpperCase() === ordSym;
      return `<div class="row${on ? ' on' : ''}" data-sym="${esc(String(it.symbol).toUpperCase())}" role="button" tabindex="0" aria-pressed="${on}" aria-label="${esc(it.symbol)} 날짜별 주문 보기">${logo(it)}
        <div style="min-width:0"><div class="nm">${tickerOnly ? esc(it.symbol) : `${esc(it.name || it.symbol)}<span class="tk mono">${esc(it.symbol)}</span>`}${isBot ? '<span class="bot">봇</span>' : ''}</div>
          <div class="wt"><span class="hb10 acc" style="width:${w}%"></span><span class="mono">비중 ${w.toFixed(0)}%</span></div></div>
        <div class="rt"><div class="mono">${money(it.value, it.currency)}</div>
          <div class="mono ${sign(r)}" style="font-size:0.85rem">${sgnMoney(it.pl, it.currency)} (${pct(r)})</div>
          ${dr === null ? '' : DROP_SYMS.includes(String(it.symbol).toUpperCase()) && dropLv(dr) ? `<div class="sub">${dropBadge(dr)}</div>`
            : `<div class="sub mono">오늘 <span class="${sign(dr)}">${pct(dr)}</span></div>`}</div>
        <div class="det"><span>보유<b class="mono">${qty(it.qty)}주</b></span>
            <span>평단<b class="mono">${money(it.avg, it.currency)}</b></span>
            <span>현재<b class="mono ${sign((num(it.last) ?? 0) - (num(it.avg) ?? 0))}">${money(it.last, it.currency)}</b></span></div></div>`;
    }).join('');
    const tot = {}, fx = num(secret.fx);  // 원화 환산은 지금 환율 (산 날 환율 아님)
    for (const it of items) {
      const t = tot[it.currency || 'USD'] ||= { value: 0, purchase: 0, pl: 0 };
      t.value += num(it.value) || 0; t.purchase += num(it.purchase) || 0; t.pl += num(it.pl) || 0;
    }
    // 달러 종목 원화 손익: 토스 '내 투자' 원화처럼 산 날 환율 원가 기준 (원가를 모르는 종목이 있으면 지금 환율 환산)
    const hk = fx && secret.tax ? holdKrw(secret.tax) : null, kpl = hk && hk.names && !hk.skipped.length ? hk : null;
    const tots = Object.entries(tot).map(([cur, t]) => `<span>${cur === 'KRW' ? '원화' : '달러'} 합계 <span class="mono">${money(t.value, cur)}</span>
      <span class="mono ${sign(t.pl)}">${sgnMoney(t.pl, cur)} (${t.purchase ? pct(t.pl / t.purchase) : '–'})</span>${cur === 'USD' && fx
        ? `<span class="sub mono" style="display:block">${money(t.value * fx, 'KRW')} (손익 <span class="${sign(kpl ? kpl.pl : t.pl)}">${sgnMoney(kpl ? kpl.pl : t.pl * fx, 'KRW')}${kpl ? ` ${pct(kpl.rate)}` : ''}</span>) · 환율 ${fx.toLocaleString('ko-KR', { maximumFractionDigits: 2 })}원</span>` : ''}</span>`).join('');
    const hm = iso => kst(iso).split(' ')[1];
    const hms = iso => new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Seoul', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' }).format(new Date(iso));
    const flash = acctFlash; acctFlash = false;  // 새 데이터가 막 왔을 때만 시간이 깜박임 (다른 이유로 다시 그릴 땐 가만히)
    const stamp = acctLive ? (acctOk ? `<span class="live-dot${flash ? ' flash' : ''}">실시간 <span class="t">${hms(acctLive)}</span></span>` : `<span class="muted">연결 끊김 · ${hm(acctLive)} 데이터</span>`)
      : (data && data.updatedAt ? `<span class="muted">${kst(data.updatedAt)} 기준</span>` : '');
    box.innerHTML = `<h2>계좌 전체 <span class="muted" style="font-weight:400;font-size:0.85rem">${items.length}종목</span> <span class="stamp">${stamp}</span></h2>${rows}<div class="tot">${tots}</div>`;
  }

  // ---- 실현 손익 (잠금 해제 시): 위는 월별·종목별 합계 (올해 토스 체결, 평균단가 계산 = 토스 앱 방식, 봇 종목 포함),
  //      아래는 봇 밖(토스 앱 등)에서 판 건별 기록. 달러 손익 + 매도 시점 환율로 환산한 원화
  let rMonth = null, rCur = 'USD';
  try { if (localStorage.getItem('tecl-dashboard-realized-cur') === 'KRW') rCur = 'KRW'; } catch (e) {}
  function realizedMonth(sells) {
    if (!sells) return ['<p class="muted" style="font-size:0.85rem;margin:0">월별 보기: 봇 업데이트 필요</p>', null];
    if (!sells.length) return ['<p class="muted" style="font-size:0.85rem;margin:0">올해 판 기록이 아직 없어요.</p>', null];
    const months = [...new Set(sells.map(x => x.date.slice(0, 7)))].sort();
    if (!months.includes(rMonth)) rMonth = months[months.length - 1];
    const i = months.indexOf(rMonth), k = rCur === 'KRW' ? 'Krw' : 'Usd';
    const by = {};
    for (const x of sells.filter(x => x.date.startsWith(rMonth))) {
      const b = by[x.symbol] ||= { pl: 0, cost: 0, stock: 0 };
      b.pl += num(x['pl' + k]) || 0; b.cost += num(x['cost' + k]) || 0;
      // 판 날 환율 = 원화 매도금 ÷ 달러 매도금 (둘 다 수수료·세금 뺀 값이라 tax.py 계산과 같음)
      const usdIn = (num(x.plUsd) || 0) + (num(x.costUsd) || 0), fx = usdIn ? ((num(x.plKrw) || 0) + (num(x.costKrw) || 0)) / usdIn : 0;
      b.stock += (num(x.plUsd) || 0) * fx;
    }
    const f = v => rCur === 'KRW' ? (v > 0 ? '+' : v < 0 ? '-' : '') + '₩' + Math.abs(Math.round(v)).toLocaleString('ko-KR') : sgnMoney(v, 'USD');
    const rows = Object.entries(by).sort((a, b) => b[1].pl - a[1].pl);
    const tot = rows.reduce((t, [, b]) => ({ pl: t.pl + b.pl, cost: t.cost + b.cost, stock: t.stock + b.stock }), { pl: 0, cost: 0, stock: 0 });
    const krw = rCur === 'KRW', fxe = b => `<span class="muted" style="font-size:0.75rem">환율 ${f(b.pl - b.stock)}</span>`;  // 환율 몫은 눈에 덜 띄게 (숫자는 그대로)
    const r = b => b.cost ? b.pl / b.cost : null;
    return [`<div class="cal-head">
        <button type="button" class="ghost nav" data-rm="-1" ${i <= 0 ? 'disabled' : ''} aria-label="이전 달">‹</button>
        <strong>${Number(rMonth.slice(5))}월 실현손익</strong>
        <button type="button" class="ghost nav" data-rm="1" ${i >= months.length - 1 ? 'disabled' : ''} aria-label="다음 달">›</button>
        <div class="tabs mini" role="tablist" aria-label="통화" style="margin-left:auto">${['USD', 'KRW'].map(c =>
          `<button type="button" role="tab" data-rcur="${c}" aria-selected="${c === rCur}">${c === 'USD' ? '$' : '원'}</button>`).join('')}</div></div>
      <div class="mono ${sign(tot.pl)}" style="font-size:1.6rem;font-weight:700;margin:6px 0 2px">${f(tot.pl)} <span style="font-size:0.95rem">(${r(tot) === null ? '–' : pct(r(tot))})</span></div>
      ${krw ? `<div class="mono" style="font-size:0.85rem"><span class="${sign(tot.stock)}">주식 ${f(tot.stock)}</span> · ${fxe(tot)}</div>
        <p class="muted" style="font-size:0.75rem;margin:2px 0 0">환율 몫: 환율 변동분 (원화로 바꿀 때 확정) · 양도세는 원화 합계 기준</p>` : ''}
      <p class="muted" style="font-size:0.85rem;margin:10px 0 0">${Number(rMonth.slice(5))}월 종목별 합계</p>
      ${rows.map(([sym, b]) => `<div class="rrow"><div class="nm">${esc(sym)}</div>
        <div class="rt"><div class="mono ${sign(b.pl)}">${f(b.pl)}</div><div class="sub mono ${sign(b.pl)}">${r(b) === null ? '–' : pct(r(b))}</div>${krw ? `<div class="sub mono">${fxe(b)}</div>` : ''}</div></div>`).join('')}
      <details class="more" data-fold="real-note"${openAttr('real-note')}><summary>계산 방법</summary><p class="muted" style="font-size:0.75rem;margin:6px 0 0">올해 토스 체결 기준 (판 날 기준, 평균단가 = 토스 앱 방식, 양도세 카드는 선입선출). 원화는 산 날·판 날 환율이라 달러와 부호가 다를 수 있음${krw ? ' (주식 = 달러 손익 × 판 날 환율, 환율 = 산 날·판 날 환율 차이)' : ''}. 올해 전에 산 물량·배당금 제외.</p></details>`, `${Number(rMonth.slice(5))}월 <span class="${sign(tot.pl)}">${f(tot.pl)}</span>`];
  }
  function renderRealized() {
    const box = el('realized'), r = secret && secret.realized, sells = secret && secret.tax && secret.tax.sells;
    const items = (r && r.items) || [];
    if (!items.length && !sells) { box.hidden = true; return; }
    box.hidden = false;
    const wonS = v => num(v) === null ? '–' : (num(v) < 0 ? '-' : (num(v) > 0 ? '+' : '')) + '₩' + Math.abs(Math.round(num(v))).toLocaleString('ko-KR');
    const rows = items.map(it => {
      const cur = it.currency || 'USD';
      return `<div class="rrow">
        <div style="min-width:0"><div class="nm">${esc(it.name || it.symbol)}<span class="tk mono">${esc(it.symbol)}</span></div>
          <div class="sub mono">${esc(md(it.date))} · ${qty(it.qty)}주 · 매도 ${money(it.price, cur)}${num(it.cost) === null ? '' : ` · 평단 ${money(it.cost, cur)}`}</div></div>
        <div class="rt"><div class="mono ${sign(cur === 'KRW' ? it.plKrw : it.plUsd)}">${cur === 'KRW' ? wonS(it.plKrw) : sgnMoney(it.plUsd, 'USD')}</div>
          ${cur === 'KRW' ? '' : `<div class="sub mono ${sign(it.plKrw)}">${wonS(it.plKrw)}</div>`}</div></div>`;
    }).join('');
    const tot = r && `<span>합계 <span class="mono ${sign(r.totalUsd)}">${num(r.totalUsd) === null ? '' : sgnMoney(r.totalUsd, 'USD')}</span>
      <span class="mono ${sign(r.totalKrw)}">${num(r.totalKrw) === null ? '' : wonS(r.totalKrw)}</span></span>`;
    const [month, mSum] = realizedMonth(sells);
    const sum = mSum || (r ? `<span class="${sign(r.totalKrw)}">${num(r.totalKrw) === null ? '' : wonS(r.totalKrw)}</span>` : '');
    const list = items.length ? `<details class="more" data-fold="realized-list"${openAttr('realized-list')}><summary>봇 밖에서 판 내역 (건별)</summary>${rows}<div class="tot">${tot}</div>
      <p class="muted" style="font-size:0.75rem;margin:8px 0 0">손익 = (매도가 − 평단) × 수량 − 수수료·세금. 원화는 매도 시점 환율로 환산한 값이라, 토스 앱 숫자와 조금 다를 수 있어요.</p></details>` : '';
    box.innerHTML = fold('realized', '실현 손익', sum, month + list);
  }
  el('realized').addEventListener('click', e => {
    const b = e.target.closest('button[data-rm], button[data-rcur]');
    if (!b) return;
    if (b.dataset.rcur) { rCur = b.dataset.rcur; try { localStorage.setItem('tecl-dashboard-realized-cur', rCur); } catch (er) {} }
    else {
      const months = [...new Set(secret.tax.sells.map(x => x.date.slice(0, 7)))].sort();
      rMonth = months[months.indexOf(rMonth) + Number(b.dataset.rm)] || rMonth;
    }
    renderRealized(); renderSecret();
  });
  el('secret').addEventListener('click', e => {
    const b = e.target.closest('button[data-rcur]');
    if (!b) return;
    rCur = b.dataset.rcur; try { localStorage.setItem('tecl-dashboard-realized-cur', rCur); } catch (er) {}
    renderSecret(); renderRealized();
  });

  // ---- 올해 해외주식 양도세 대략치 (잠금 해제 시): 올해 체결로 원화 손익을 선입선출로 계산, 기본공제 250만원, 22%
  //      + 보유 중인 달러 종목의 원화 실손익: 지금 평가액 × 지금 환율 − 매수일 환율로 산 원화 취득가 (환차손익 포함)
  // 보유 종목 하나의 원화·달러 취득가 (산 날 환율). 올해 전에 산 물량이 있으면 모름 → null
  function openCost(it) {
    const o = secret.tax && (secret.tax.open || {})[it.symbol], q = num(it.qty);
    if (!o || !(q > 0) || num(o.qty) + 1e-9 < q) return null;
    const k = q / num(o.qty);  // 토스 보유 수량만큼만 (먼저 산 것부터 팔렸다고 보고 평균으로 나눔)
    return { krw: num(o.costKrw) * k, usd: num(o.costUsd) * k };
  }
  function holdKrw(t) {
    const fx = num(secret.fx);
    if (fx === null) return null;
    let cost = 0, value = 0, costUsd = 0, valueUsd = 0, names = [], skipped = [];
    for (const it of secret.account || []) {
      if ((it.currency || 'USD') !== 'USD' || !(num(it.qty) > 0)) continue;
      const c = openCost(it);
      if (!c) { skipped.push(it.symbol); continue; }
      cost += c.krw; costUsd += c.usd;
      valueUsd += num(it.value) || 0; names.push(it.symbol);
    }
    if (!names.length) return { skipped };
    value = valueUsd * fx;
    return { names, skipped, cost, value, pl: value - cost, rate: (value - cost) / cost, fxPl: costUsd * fx - cost, usdRate: valueUsd / costUsd - 1, fx };
  }
  function renderTax() {
    const box = el('tax'), t = secret && secret.tax;
    if (!t) { box.hidden = true; return; }
    box.hidden = false;
    const won = v => num(v) === null ? '–' : (num(v) < 0 ? '-' : '') + '₩' + Math.abs(Math.round(num(v))).toLocaleString('ko-KR');
    const wonS = v => num(v) === null ? '–' : (num(v) > 0 ? '+' : '') + won(v);
    const unk = Object.entries(t.unknown || {}).map(([s, n]) => `${esc(s)} ${n}건`).join(', ');
    const h = holdKrw(t);
    const hold = h && h.names ? `
      <div class="rrow"><div>보유 중 원화 손익 <span class="muted">${esc(h.names.join(', '))}</span></div><div class="rt mono ${sign(h.pl)}">${wonS(h.pl)}</div></div>
      <div class="rrow"><div><b>실손익률</b> <span class="muted">환율 포함</span></div><div class="rt mono ${sign(h.rate)}"><b>${pct(h.rate)}</b></div></div>
      <div class="rrow"><div class="muted">└ 환율 영향 <span class="muted">· 달러 기준 ${pct(h.usdRate)}</span></div><div class="rt mono ${sign(h.fxPl)}">${wonS(h.fxPl)}</div></div>
      <div class="rrow"><div>판 것 + 보유 합계</div><div class="rt mono ${sign(num(t.gainKrw) + h.pl)}">${wonS(num(t.gainKrw) + h.pl)}</div></div>` : '';
    const note = h && h.names ? ` 보유 중 손익은 지금 평가액 × 지금 환율(₩${Math.round(h.fx * 100) / 100}) − 산 날 환율로 계산한 원화 매수금이라 환차손익이 들어가 있고, 아직 안 팔아서 세금엔 안 들어가요.${h.skipped.length ? ` 올해 전에 산 물량이 있어 뺀 종목: ${esc(h.skipped.join(', '))}.` : ''}` : '';
    box.innerHTML = fold('tax', `${esc(t.year)}년 예상 양도세`, won(t.taxKrw), `
      <div class="rrow"><div>올해 양도차익 <span class="muted">판 것</span></div><div class="rt mono ${sign(t.gainKrw)}">${wonS(t.gainKrw)}</div></div>${hold}
      <div class="rrow"><div>기본공제</div><div class="rt mono">${won(t.deductionKrw)}</div></div>
      <div class="rrow"><div>과세 대상</div><div class="rt mono">${won(t.taxableKrw)}</div></div>
      <div class="rrow"><div><b>예상 양도세</b> <span class="muted">22%</span></div><div class="rt mono"><b>${won(t.taxKrw)}</b></div></div>
      <details class="more" data-fold="tax-note"${openAttr('tax-note')}><summary>계산 방법</summary><p class="muted" style="font-size:0.75rem;margin:6px 0 0">양도차익: 올해 매도분, 선입선출 + 매수·매도일 환율.${unk ? ` 평단 몰라 뺀 매도 (올해 전 매수): ${unk}.` : ''}${note} 신고는 증권사 앱 양도세 조회 기준.</p></details>`);
  }

  // ---- 다음 주문 계획: 봇이 아직 안 낸 다음 정규장 주문 (가격·수량은 잠금 해제 시)
  function renderNext() {
    const n = data.nextPlan, box = el('next');
    if (!n) { box.hidden = true; return; }
    box.hidden = false;
    const sp = secret && secret.nextPlan;
    const ns = data.nextSession;
    const when = ns && ns.date === n.date ? `${kst(ns.orderAt)} 주문` : '';
    const head = `${PHASE[n.phase] || ''}${n.t && n.phase !== 'first' ? ` · T ${num(n.t).toFixed(2)}` : ''}${n.starPct && n.phase !== 'first' ? ` · 별% ${pct(n.starPct, 1)}` : ''}`;
    const rows = (n.orders || []).map((o, i) => {
      const so = sp && sp.orders ? sp.orders[i] : null;
      const label = o.leg.startsWith('extra') ? '추가LOC' : (LEG[o.leg] || o.leg);
      const detail = so ? `${so.qty}주 @ ${usd(so.price)}${o.leg === 'first' ? '<span class="est">예상</span>' : ''}` : '';
      return `<div class="ord"><span class="side ${o.side}">${o.side === 'BUY' ? '매수' : '매도'}</span>
        <span>${label}</span><span class="mono">${detail || '<span class="muted">잠김</span>'}</span></div>`;
    }).join('');
    const kv = sp ? `<dl class="kv">
        <div><dt>별지점</dt><dd class="mono">${usd(sp.starPrice)}</dd></div>
        <div><dt>기준 현재가</dt><dd class="mono">${usd(sp.lastPrice)}</dd></div>
      </dl>` : '';
    const notes = sp && sp.notes && sp.notes.length ? `<ul class="notes">${sp.notes.map(t => `<li>${esc(t)}</li>`).join('')}</ul>` : '';
    box.innerHTML = `<h2>다음 주문 계획 · ${md(n.date)}</h2>
      <div class="card next">
        <p class="sub">${esc(head)}${when ? ` · ${when}` : ''}${sp ? '' : ' · 가격·수량 잠김'}</p>
        ${kv}
        <div class="day">${rows || '<div class="ord muted">낼 주문 없음</div>'}</div>
        ${n.orders.some(o => o.leg === 'first') && sp ? '<p class="sub" style="margin:8px 0 0">첫 매수 한도가는 주문 직전 현재가로 다시 정해져요.</p>' : ''}
        ${notes}
      </div>`;
  }

  // ---- 날짜별 주문: 달력(월~금) + 고른 날의 주문 상세
  let calMonth = null, calPick = null;   // 'YYYY-MM', 'YYYY-MM-DD'
  // 계좌 전체에서 고른 종목. 봇 종목이 아니면 달력은 올해 토스 체결(secret.tax.fills)로 그림
  let ordSym = null;
  const isBotSym = s => data && s === String(data.symbol).toUpperCase();
  function pickSym(s) {
    ordSym = ordSym === s ? null : s;
    calMonth = calPick = null;
    renderAccount(); renderDays();
    if (ordSym) el('days').parentElement.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
  el('acct').addEventListener('click', e => { const r = e.target.closest('.row[data-sym]'); if (r) pickSym(r.dataset.sym); });
  el('acct').addEventListener('keydown', e => { const r = e.target.closest('.row[data-sym]'); if (r && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); pickSym(r.dataset.sym); } });
  const mktDate = f => new Intl.DateTimeFormat('en-CA', { timeZone: f.currency === 'KRW' ? 'Asia/Seoul' : 'America/New_York' }).format(new Date(f.at));
  function fillDays(sym) {
    const by = {};
    for (const f of secret.tax.fills) {
      if (String(f.symbol).toUpperCase() !== sym || !f.at) continue;
      const d = by[mktDate(f)] ||= { date: mktDate(f), reported: true, orders: [], fills: [] };
      d.orders.push({ side: f.side, status: 'filled' }); d.fills.push(f);
    }
    return Object.values(by);
  }
  function fillCard(d) {
    const rows = d.fills.map(f => `<div class="ord"><span class="side ${f.side}">${f.side === 'BUY' ? '매수' : '매도'}</span>
      <span class="detail mono">${qty(f.qty)}주 @ ${money(f.price, f.currency)} · ${kst(f.at).split(' ')[1] || ''}</span>
      <span class="tag filled">${STATUS.filled}</span></div>`).join('');
    return `<article class="day"><header><h3>${md(d.date)}</h3><span>${esc(ordSym)} · 토스 체결</span></header>${rows}</article>`;
  }
  const ym = d => d.slice(0, 7);
  const shiftMonth = (m, k) => { const [y, mo] = m.split('-').map(Number); const t = new Date(Date.UTC(y, mo - 1 + k, 1)); return t.toISOString().slice(0, 7); };

  // 일간 수익률이 어디서 나왔는지: 보유분 가격 변동 / 새로 산 몫 / 평단 대비 / 원화 (잠금 해제 시)
  function dayWhy(s) {
    if (!s || num(s.pnl) === null || num(s.close) === null || num(s.prevClose) === null) return '';
    const sg = v => `<span class="${sign(v)}">${v >= 0 ? '+' : '-'}${usd(Math.abs(v))}</span>`;
    const close = num(s.close), prev = num(s.prevClose), pnl = num(s.pnl), q0 = num(s.qtyBefore) || 0, q1 = num(s.qtyAfter) || 0;
    const held = q0 * (close - prev), rest = pnl - held;
    const chg = prev ? (close / prev - 1) * 100 : null;
    const rows = [
      `<div><dt>종가 변동</dt><dd class="mono">${usd(prev)} → ${usd(close)} <span class="${sign(chg)}">${chg === null ? '' : pct(chg, 1)}</span></dd></div>`,
      q0 ? `<div><dt>보유 ${qty(q0)}주 가격 변동</dt><dd class="mono">${sg(held)}</dd></div>` : '',
      `<div><dt>매매·수수료</dt><dd class="mono">${sg(rest)}</dd></div>`,
    ];
    if (q1 && num(s.avgAfter)) {
      const avg = num(s.avgAfter), ev = q1 * (close - avg);
      rows.push(`<div><dt>평단 ${usd(avg)} 대비 (${qty(q1)}주)</dt><dd class="mono">${sg(ev)} <span class="${sign(ev)}">${pct((close / avg - 1) * 100, 1)}</span></dd></div>`);
    }
    if (num(s.fx)) {
      const fx = num(s.fx);
      rows.push(`<div><dt>환율</dt><dd class="mono">${fx.toLocaleString('ko-KR', { maximumFractionDigits: 2 })}원</dd></div>`);
      rows.push(`<div><dt>일간 손익 (원화)</dt><dd class="mono ${sign(pnl)}">${pnl >= 0 ? '+' : '-'}${Math.round(Math.abs(pnl * fx)).toLocaleString('ko-KR')}원</dd></div>`);
    }
    return `<dl class="kv why">${rows.join('')}</dl><p class="whynote">일간 수익률 = 그날 손익 ÷ (전일 종가 평가금 + 그날 매수금) · 달러 기준</p>`;
  }

  function dayCard(d, s) {
    const extra = DAYSTAT[d.status] ? ` · ${DAYSTAT[d.status]}` : '';
    const head = `${PHASE[d.phase] || ''}${d.t && d.phase !== 'first' ? ` · T ${num(d.t).toFixed(2)}` : ''}${d.starPct && d.phase !== 'first' ? ` · 별% ${pct(d.starPct, 1)}` : ''}${extra}`;
    const rows = (d.orders || []).map((o, i) => {
      const so = s && s.orders ? s.orders[i] : null;
      const label = o.leg.startsWith('extra') ? '추가LOC' : (LEG[o.leg] || o.leg);
      let detail = '';
      if (so) {
        detail = `${so.qty}주 @ ${usd(so.price)}`;
        if (num(so.filledQty) > 0) detail += ` → ${qty(so.filledQty)}주 @ ${usd(so.filledAvg)}`;
        if (so.error) detail += ` · ${esc(so.error)}`;
      }
      return `<div class="ord"><span class="side ${o.side}">${o.side === 'BUY' ? '매수' : '매도'}</span>
        <span>${label}${detail ? `<br><span class="detail mono">${detail}</span>` : ''}</span>
        <span class="tag ${o.status}">${STATUS[o.status] || o.status}</span></div>`;
    }).join('');
    const daily = num(d.dailyPct) === null ? '' : `<span class="mono ${sign(d.dailyPct)}">일간 ${pct(d.dailyPct, 1)}${s && num(s.pnl) !== null ? ` (${num(s.pnl) >= 0 ? '+' : ''}${usd(s.pnl)})` : ''}</span>`;
    const why = dayWhy(s);
    const after = s && s.qtyAfter !== undefined && s.qtyAfter !== null
      ? `<div class="after mono">마감 후 ${qty(s.qtyBefore)} → ${qty(s.qtyAfter)}주 · 평단 ${usd(s.avgAfter)}${s.close ? ` · 종가 ${usd(s.close)}` : ''}</div>` : '';
    return `<article class="day"><header><h3>${md(d.date)} ${daily}</h3><span>${esc(head)}</span></header>${rows || '<div class="ord muted">주문 없음</div>'}${after}${why}</article>`;
  }

  function renderDays() {
    const fsym = ordSym && !isBotSym(ordSym) ? ordSym : null;
    el('days-sym').innerHTML = ordSym ? `<span class="muted" style="font-weight:400;font-size:0.85rem">· ${esc(ordSym)}${fsym ? '' : ' (봇)'}</span>
      <button type="button" class="ghost" id="days-all" style="padding:2px 8px;font-size:0.8rem;margin-left:4px">해제</button>` : '';
    if (ordSym) el('days-all').onclick = () => pickSym(ordSym);
    if (fsym && !(secret && secret.tax && secret.tax.fills)) { el('days').innerHTML = '<div class="empty"><strong>체결 기록 모으는 중</strong>보통 몇 분, 길면 6시간</div>'; return; }
    const days = fsym ? fillDays(fsym) : data.days || [];
    if (!days.length) { el('days').innerHTML = fsym ? `<div class="empty"><strong>올해 ${esc(fsym)} 체결 기록 없음</strong>토스 체결 주문만 표시</div>`
      : '<div class="empty"><strong>아직 주문 기록이 없어요</strong>첫 정규장 주문 후에 표시됩니다. 가짜 데이터로 미리 보려면 주소 끝에 <span class="mono">?demo=1</span></div>'; return; }
    const byDate = {}, sec = {};
    for (const d of days) byDate[d.date] = d;
    if (secret && !fsym) for (const d of secret.days || []) sec[d.date] = d;
    const dates = Object.keys(byDate).sort();
    const first = ym(dates[0]), last = ym(dates[dates.length - 1]);
    if (!calMonth || calMonth < first || calMonth > last) calMonth = last;
    if (!calPick || !byDate[calPick]) calPick = dates[dates.length - 1];

    // 이달 요약: 일간 수익률을 이어 붙인 월간 수익률, 거래일, (잠금 해제 시) 손익 합계
    const inMonth = dates.filter(d => ym(d) === calMonth);
    let comp = 1, nPct = 0, pnl = 0, nPnl = 0;
    for (const d of inMonth) {
      const r = num(byDate[d].dailyPct); if (r !== null) { comp *= 1 + r / 100; nPct++; }
      const p = sec[d] ? num(sec[d].pnl) : null; if (p !== null) { pnl += p; nPnl++; }
    }
    const monthPct = nPct ? (comp - 1) * 100 : null;
    const [y, m] = calMonth.split('-').map(Number);

    // 월~금 칸: 그 달 1일이 있는 주의 월요일부터
    // 기록이 하나도 없는 주는 빼서 폰에서 덜 길게
    const weeks = [{ cells: [], has: false }];
    const cells = { push: c => weeks[weeks.length - 1].cells.push(c) };
    const start = new Date(Date.UTC(y, m - 1, 1));
    const lead = (start.getUTCDay() + 6) % 7;   // 월=0
    for (let i = 0; i < Math.min(lead, 5); i++) cells.push('<div class="cal-cell blank"></div>');
    for (let dt = new Date(start); dt.getUTCMonth() === m - 1; dt.setUTCDate(dt.getUTCDate() + 1)) {
      const wd = dt.getUTCDay(); if (wd === 0 || wd === 6) continue;
      if (wd === 1 && weeks[weeks.length - 1].cells.length) weeks.push({ cells: [], has: false });
      const key = dt.toISOString().slice(0, 10), d = byDate[key];
      if (!d) { cells.push(`<div class="cal-cell none"><span class="dn">${dt.getUTCDate()}</span></div>`); continue; }
      weeks[weeks.length - 1].has = true;
      const orders = d.orders || [];
      const buys = orders.filter(o => o.side === 'BUY' && (o.status === 'filled' || o.status === 'partial')).length;
      const sells = orders.filter(o => o.side === 'SELL' && (o.status === 'filled' || o.status === 'partial')).length;
      const r = num(d.dailyPct);
      const note = r === null ? (DAYSTAT[d.status] || (d.reported ? '' : '대기')) : '';
      cells.push(`<button type="button" class="cal-cell${key === calPick ? ' pick' : ''}" data-date="${key}" aria-label="${md(key)} ${r === null ? '' : pct(r, 1)}">
        <span class="dn">${dt.getUTCDate()}</span>
        <span class="pct mono ${sign(r)}">${r === null ? '' : pct(r, 1)}</span>
        <span class="marks">${buys ? `<i class="mk BUY">매수${buys > 1 ? buys : ''}</i>` : ''}${sells ? `<i class="mk SELL">매도${sells > 1 ? sells : ''}</i>` : ''}${note ? `<i class="mk note">${esc(note)}</i>` : ''}</span>
      </button>`);
    }
    el('days').innerHTML = `
      <div class="card cal">
        <div class="cal-head">
          <button type="button" class="ghost nav" id="cal-prev" ${calMonth <= first ? 'disabled' : ''} aria-label="이전 달">‹</button>
          <strong>${y}년 ${m}월</strong>
          <button type="button" class="ghost nav" id="cal-next" ${calMonth >= last ? 'disabled' : ''} aria-label="다음 달">›</button>
          <span class="cal-sum">${monthPct === null ? '' : `월간 <span class="mono ${sign(monthPct)}">${pct(monthPct, 1)}</span>`}${nPnl ? ` · <span class="mono ${sign(pnl)}">${pnl >= 0 ? '+' : ''}${usd(pnl)}</span>` : ''} · ${inMonth.length}거래일</span>
        </div>
        <div class="cal-grid">${['월', '화', '수', '목', '금'].map(w => `<div class="cal-wd">${w}</div>`).join('')}${weeks.filter(w => w.has).flatMap(w => w.cells).join('')}</div>
        <p class="cal-foot">${fsym ? '올해 토스 체결 기준 (봇 밖 매매 포함) · 몇 시간 지연 가능' : '미국 거래일 기준'}</p>
      </div>
      ${fsym ? fillCard(byDate[calPick]) : dayCard(byDate[calPick], sec[calPick])}`;
    el('cal-prev').onclick = () => { calMonth = shiftMonth(calMonth, -1); renderDays(); };
    el('cal-next').onclick = () => { calMonth = shiftMonth(calMonth, 1); renderDays(); };
    for (const b of el('days').querySelectorAll('.cal-cell[data-date]')) b.onclick = () => { calPick = b.dataset.date; renderDays(); };
  }

  function renderHistory() {
    const hs = data.history || [];
    if (!hs.length) { el('history').innerHTML = fold('history', '완료한 사이클', '', '<div class="empty">아직 끝난 사이클이 없어요.</div>'); return; }
    const sec = {};
    if (secret) for (const c of secret.history || []) sec[c.id] = c;
    const lastR = hs[hs.length - 1].returnPct, hmax = Math.max(...hs.map(c => Math.abs(c.returnPct || 0)), 1e-6);
    el('history').innerHTML = fold('history', '완료한 사이클', `${hs.length}번 · 최근 <span class="${sign(lastR)}">${lastR === null ? '–' : pct(lastR, 1)}</span>`, `<div class="rl">${hs.map(c => `<div class="c"><span class="no mono">${c.id}</span>
        <div class="n mono">${md(c.started)}~${md(c.ended)}<small>${c.tradingDays}거래일</small></div>
        <span>${c.returnPct === null ? '' : `<span class="hb10 ${c.returnPct >= 0 ? 'up' : 'down'}" style="width:${Math.abs(c.returnPct) / hmax * 100}%"></span>`}</span>
        <div class="v mono ${sign(c.returnPct)}">${c.returnPct === null ? '–' : pct(c.returnPct, 1)}${secret ? `<small class="${sign(sec[c.id] && sec[c.id].profit)}">${sec[c.id] ? usd(sec[c.id].profit) : '–'}</small>` : ''}</div></div>`).join('')}</div>`);
  }

  // 가끔 보는 카드: 기본은 접힘(제목+핵심 숫자만), 펼친 상태는 이 브라우저에 기억. 1분마다 다시 그려도 유지
  const FOLD_KEY = 'tecl-dashboard-folds';
  let folds = {};
  try { folds = JSON.parse(localStorage.getItem(FOLD_KEY)) || {}; } catch (e) {}
  const openAttr = key => folds[key] ? ' open' : '';
  const fold = (key, title, sum, body) =>
    `<details class="fold" data-fold="${key}"${openAttr(key)}><summary><h2>${title}</h2>${sum ? `<span class="fsum mono">${sum}</span>` : ''}</summary>${body}</details>`;
  document.addEventListener('toggle', e => {
    const k = e.target.dataset && e.target.dataset.fold;
    if (!k) return;
    folds[k] = e.target.open;
    try { localStorage.setItem(FOLD_KEY, JSON.stringify(folds)); } catch (er) {}
  }, true);

  // 모든 탭의 카드·섹션: 제목(h2) 줄을 누르면 접힘. 다시 그려져도(innerHTML) 그리기 직후 같은 상태로. 이미 details 로 접히는 칸·토론룸은 제외
  const CF_KEY = 'card-folds';
  const cfOff = new Set((() => { try { return JSON.parse(localStorage.getItem(CF_KEY)) || []; } catch (e) { return []; } })());
  const cfName = (box, h) => { const tab = box.closest('.panel');   // 날짜·숫자가 바뀌어도 같은 카드로
    return `${tab ? tab.id : 'top'}|${box.id || [...h.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join('').replace(/[\d/.:,%$+·-]|오늘/g, '').replace(/\s+/g, ' ').trim()}`; };
  function cfApply() {
    document.querySelectorAll('section, .card').forEach(box => {
      if (box.id === 'dt-debate' || box.classList.contains('lock') || box.classList.contains('stats')) return;
      const h = [...box.querySelectorAll('h2')].find(x => x.parentElement.closest('section, .card') === box && !x.closest('summary'));
      if (!h) return;
      let head = h; while (head.parentElement !== box) head = head.parentElement;
      const k = cfName(box, h);
      if (!k.split('|')[1]) return;
      head.classList.add('cf-head'); h.classList.add('cf-h'); box.dataset.cf = k;
      if (!h.hasAttribute('tabindex')) { h.tabIndex = 0; h.setAttribute('role', 'button'); }
      const off = cfOff.has(k);
      box.classList.toggle('cf-off', off); h.setAttribute('aria-expanded', String(!off));
    });
  }
  const cfToggle = e => {
    const h = e.target.closest('.cf-h');
    if (!h || e.target.closest('a, input, select, button, label')) return;
    if (e.type === 'keydown') { if (e.key !== 'Enter' && e.key !== ' ') return; e.preventDefault(); }
    const k = h.closest('[data-cf]').dataset.cf;
    cfOff.has(k) ? cfOff.delete(k) : cfOff.add(k);
    try { localStorage.setItem(CF_KEY, JSON.stringify([...cfOff])); } catch (er) {}
    cfApply();
  };
  document.addEventListener('click', cfToggle);
  document.addEventListener('keydown', cfToggle);
  new MutationObserver(cfApply).observe(document.body, { childList: true, subtree: true });   // 마이크로태스크라 화면에 펼친 채로 한 번 비치지 않음
  cfApply();

  // 접기/펼치기 상태는 칸마다 이 브라우저에 기억
  function foldable(id, key, onToggle) {
    const d = el(id);
    try { if (localStorage.getItem(key) === 'closed') d.open = false; } catch (e) {}
    d.addEventListener('toggle', () => {
      try { localStorage.setItem(key, d.open ? 'open' : 'closed'); } catch (e) {}
      onToggle();
    });
    return d;
  }


