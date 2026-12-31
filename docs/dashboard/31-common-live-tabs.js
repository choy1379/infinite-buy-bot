  // ---- 실시간 연결: 봇 PC가 띄운 서버(python -m laoer run / live)의 /api/* (시장·계좌·SOXL 시세).
  //      봇 PC가 띄운 페이지면 같은 서버, GitHub Pages 면 이 기기의 http://localhost:8765 (봇 PC에서만 응답).
  //      다른 주소(예: https 터널)는 ?live=https://... 로 한 번 열면 이 브라우저에 기억 (?live=off 로 지움).
  const LIVE_KEY = 'tecl-dashboard-live';
  //      봇이 Cloudflare 터널을 켜 두면 그 주소가 잠금 칸에 실려 와서, 잠금 해제하면 자동으로 그 주소를 씀.
  const ON_PAGES = /\.github\.io$/i.test(location.hostname);
  const LIVE_PARAM = new URLSearchParams(location.search).get('live');
  // 봇 PC 주소(moonz 등)에서 보면 서버 PC 의 사본(/live/<이름>)을 먼저 읽고, 안 되면 GitHub 브랜치 파일 (GitHub 캐시 5분 때문)
  async function liveJson(branch, file) {
    if (!ON_PAGES && !DEMO) try { const r = await fetch(`${LIVE}live/${file}?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(5000) }); if (r.ok) return r; } catch (e) {}
    return fetch(`${source(branch, file)}?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
  }
  const liveBase = b => `${(b || 'http://localhost:8765').replace(/\/+$/, '')}/`;
  let LIVE = (() => {
    if (!ON_PAGES) return '';
    let base = LIVE_PARAM;
    try {
      if (base === 'off') { localStorage.removeItem(LIVE_KEY); base = null; }
      else if (base) localStorage.setItem(LIVE_KEY, base);
      else base = localStorage.getItem(LIVE_KEY);
    } catch (e) {}
    return liveBase(base);
  })();
  // 잠금 해제된 데이터에 봇의 터널 주소가 있으면 그걸로 (직접 ?live= 로 준 주소가 우선)
  function useTunnel(url) {
    if (!ON_PAGES || !url || (LIVE_PARAM && LIVE_PARAM !== 'off') || liveBase(url) === LIVE) return;
    LIVE = liveBase(url);
    try { localStorage.setItem(LIVE_KEY, url); } catch (e) {}
    pollMarket();
  }

  // ---- 실시간 계좌: 봇 PC가 암호화해서 주는 /api/account 를 비밀번호를 푼 동안만 30초마다 받음 (실패하면 올려둔 데이터 그대로)
  const ACCT_MS = 31000;  // 봇 PC 캐시(30초)보다 살짝 길게 → 매번 새 데이터
  let acctTimer = null, acctLive = null, acctOk = false, acctFlash = false;  // acctLive = 마지막으로 실시간 갱신된 시각(ISO), acctOk = 지금 연결 중인지
  let acctData = null, acctWait = false;  // acctData = 마지막 실시간 응답, acctWait = 첫 실시간 응답 기다리는 중
  function applyLive(live) {
    secret.account = live.account;
    if (live.cash != null) secret.cash = live.cash;
    if (live.fx != null) secret.fx = live.fx;
  }
  // 서버 PC 메모리 칸: 잠금 해제 뒤 /api/account 암호문에 실려 오는 값만 (올려둔 파일에는 없음)
  function renderPc(pc, at) {
    const gb = b => (b / 2 ** 30).toFixed(1);
    const row = (name, v) => v ? `${name} <b>${gb(v[0])} / ${gb(v[1])} GB</b> (${Math.round(v[0] / v[1] * 100)}%)` : `${name} 못 읽음`;
    el('pcmem').hidden = !pc;
    if (pc) el('pcmem').innerHTML = `서버 PC · ${row('RAM', pc.ram)} · ${row('VRAM(그래픽)', pc.vram)} <small class="muted">${new Date(at).toLocaleTimeString('ko-KR')} 기준</small>`;
  }
  async function pollAccount() {
    clearTimeout(acctTimer);
    if (!password || !secret || DEMO) return;
    if (!document.hidden) {
      try {
        const res = await fetch(`${LIVE}api/account?t=${Date.now()}`, { cache: 'no-store' });
        if (res.status === 404) { if (acctWait) { acctWait = false; renderStats(); } return; }   // 봇이 띄운 페이지/터널이 아니거나 계좌 조회를 안 함 → 올려둔 데이터만
        const box = await res.json();
        if (!res.ok) throw new Error(box.error || res.status);
        const live = await decrypt(password, box);
        if (password && secret) {
          applyLive(live); acctData = live; acctWait = false; renderPc(live.pc, live.at);
          acctLive = live.at; acctOk = true; acctFlash = true;
          renderStats(); renderAccount(); renderCombo(); renderSecret(); renderTax();
        }
      } catch (e) {
        const stamp = el('pcmem').querySelector('small');
        if (stamp && acctOk) stamp.textContent += ' · 연결 끊김';
        if (acctLive && acctOk) { acctOk = false; renderAccount(); renderCombo(); }   // 끊기면 마지막 실시간 데이터라고 표시
        if (acctWait) { acctWait = false; renderStats(); }   // 못 받으면 스냅샷 숫자를 그대로 보여 줌
      }
    }
    acctTimer = setTimeout(pollAccount, ACCT_MS);
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden && password) pollAccount(); });

  // ---- 시장 탭: 선물 시세(봇 PC의 /api/market) + TradingView 미국 주식 히트맵
  const TABS = ['league', 'daytrade', 'bot', 'market', 'room'];
  // ---- 회의실 탭: 관리자 전용. #room 으로 한 번 들어오면 이 브라우저에 기억해 탭을 보여 줌 (공개 화면엔 기본 숨김)
  const ROOM_URL = 'https://moonz.tail2383cb.ts.net/room/';
  if (location.hash === '#room') localStorage.setItem('mrAdmin', '1');
  if (localStorage.getItem('mrAdmin') === '1') el('tabbtn-room').hidden = false;
  const MKT_MS = 10000;
  let mktTimer = null, heatLoaded = false;
  const marketOpen = () => !el('tab-market').hidden;
  function showTab(name, save) {
    for (const t of TABS) {
      el(`tab-${t}`).hidden = t !== name;
      el(`tabbtn-${t}`).setAttribute('aria-selected', String(t === name));
    }
    document.querySelector('main').classList.toggle('wide', name === 'market');
    if (save) {
      history.replaceState(null, '', `#${name}`);
    }
    if (name === 'market') loadHeat();
    if (name === 'room' && !el('room-frame').getAttribute('src')) el('room-frame').src = ROOM_URL;
    pollMarket();
    pollDaytrade();
  }

  // ---- 단타 탭 실시간: 봇 PC의 /api/daytrade(공개 기록, 금액 없음)를 탭을 보는 동안 15초마다 (보유 중엔 5초).
  //      잠금을 풀었으면 같이 오는 암호문(secret)을 풀어 보유 현재가·손절·목표도 갱신. 안 되면 올려둔 기록(최대 약 5분 늦음) 그대로
  const DT_MS = 15000, DT_HOLD_MS = 5000;  // 봇 PC 캐시 5초, 엔진이 현재가를 watch_sec(5초)마다 적음
  let dtTimer = null, dtLiveAt = null, dtLive = null, dtSecretAt = null, dtSecret = null, krLive = null, krSecret = null;
  async function pollDaytrade() {
    clearTimeout(dtTimer);
    if (DEMO || document.hidden || (el('tab-daytrade').hidden && el('tab-league').hidden) || !data || !data.daytrade) return;
    try {
      const res = await fetch(`${LIVE}api/daytrade?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(10000) });
      if (res.status === 404) return;   // 봇 PC 페이지/터널이 아님 → 올려둔 기록만
      const j = await res.json();
      if (res.ok && j && Array.isArray(j.trades)) {
        const box = j.secret, K = j.krtradeLog; delete j.secret; delete j.krtradeLog;
        if (K) data.krtradeLog = krLive = K;
        data.daytradeLog = dtLive = j; dtLiveAt = new Date();
        krFix();
        if (box && password && secret) {
          try {
            const s = await decrypt(password, box);
            if (password && secret && s && s.daytrade) { secret.daytrade = dtSecret = s.daytrade; dtSecretAt = new Date(); }
            if (password && secret && s && s.krtrade) secret.krtrade = krSecret = s.krtrade;
          } catch (e) {}   // 비밀번호가 바뀐 봇 등: 올려둔 금액 데이터 그대로
        }
        renderDaytrade();
      }
    } catch (e) {}
    dtTimer = setTimeout(pollDaytrade, plist(data.daytradeLog).length || plist(data.krtradeLog).length || plist(secret && secret.krtrade).length ? DT_HOLD_MS : DT_MS);
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) pollDaytrade(); });
  for (const t of TABS) el(`tabbtn-${t}`).addEventListener('click', () => showTab(t, true));

  // ---- 탭 순서: 끌어서 바꾸고 이 브라우저에 저장. PC 는 끌기, 휴대폰은 길게 누른 뒤 옆으로 밀기
  const ORDER_KEY = 'tecl-dashboard-tab-order-v3', tabBar = el('tabbar');
  try {
    const saved = JSON.parse(localStorage.getItem(ORDER_KEY) || '[]').filter(t => TABS.includes(t));
    for (const t of [...saved, ...TABS.filter(t => !saved.includes(t))]) tabBar.appendChild(el(`tabbtn-${t}`));
  } catch (e) {}
  let drag = null, dragged = false;
  const startDrag = () => {
    if (!drag) return;
    drag.on = true; drag.b.classList.add('dragging');
    try { tabBar.setPointerCapture(drag.id); } catch (e) {}
  };
  const endDrag = () => {
    if (!drag) return;
    clearTimeout(drag.timer);
    if (drag.on) {
      drag.b.classList.remove('dragging');
      try { localStorage.setItem(ORDER_KEY, JSON.stringify([...tabBar.children].map(b => b.id.replace('tabbtn-', '')))); } catch (e) {}
      dragged = true; setTimeout(() => { dragged = false; }, 0);  // 끌기 끝의 click 은 탭 전환으로 치지 않음
    }
    drag = null;
  };
  tabBar.addEventListener('pointerdown', e => {
    const b = e.target.closest('[role=tab]');
    if (!b || e.button) return;
    drag = { b, x: e.clientX, id: e.pointerId, on: false, mouse: e.pointerType === 'mouse' };
    if (!drag.mouse) drag.timer = setTimeout(startDrag, 350);  // 휴대폰: 길게 눌러야 끌기 (짧게 누르면 그냥 탭 전환)
  });
  tabBar.addEventListener('pointermove', e => {
    if (!drag || e.pointerId !== drag.id) return;
    if (!drag.on) {
      const dx = Math.abs(e.clientX - drag.x);
      if (drag.mouse && dx > 6) startDrag();
      else if (!drag.mouse && dx > 10) { clearTimeout(drag.timer); drag = null; }  // 길게 누르기 전에 움직이면 끌기 아님
      if (!drag || !drag.on) return;
    }
    e.preventDefault();
    const after = [...tabBar.children].find(x => x !== drag.b && !x.hidden && e.clientX < x.getBoundingClientRect().left + x.offsetWidth / 2);
    if (after !== drag.b.nextElementSibling) tabBar.insertBefore(drag.b, after || null);
  });
  tabBar.addEventListener('pointerup', endDrag);
  tabBar.addEventListener('pointercancel', endDrag);
  tabBar.addEventListener('contextmenu', e => { if (drag) e.preventDefault(); });
  tabBar.addEventListener('click', e => { if (dragged) { e.stopPropagation(); e.preventDefault(); } }, true);
  el('stats').addEventListener('click', ev => {
    const b = ev.target.closest('button[data-sym]');
    if (b) { heroSym = b.dataset.sym || null; renderStats(); }
  });

  const dark = () => document.documentElement.dataset.theme === 'dark' ||
    (document.documentElement.dataset.theme !== 'light' && matchMedia('(prefers-color-scheme: dark)').matches);
  function paintThemeBtn() { el('theme-btn').textContent = dark() ? '밝게 보기' : '어둡게 보기'; }
  el('theme-btn').addEventListener('click', () => {
    const next = dark() ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem('ibb-theme', next); } catch (e) {}
    paintThemeBtn();
    if (heatLoaded) { heatLoaded = false; el('heat').innerHTML = ''; if (!el('tab-market').hidden) loadHeat(); }
  });
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', paintThemeBtn);
  paintThemeBtn();
