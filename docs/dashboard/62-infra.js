  // ---- 인프라룸 (토론룸 바로 밑 접이식 방): 서버 PC 의 tools/meeting_infra.py 가 30초마다 infra-data 브랜치에 올린 상태(번호·단계·숫자만, 질문 글 없음)를 그림.
  //      그림은 office-art/infra/ (PixelLab). 랙 불빛: 초록 정상·노랑 작업 중·빨강 멈춤
  const INF_STEPS = ['접수', '토론', '결론', '승인', '처리', '완료'];
  const INF_KIND = { debate: '토론', duet: '작업', muse: '감사', etc: '' };
  const INF_W = 320, INF_H = 256, INF_STALE = 5 * 60000;
  const INF_PLACE = { rack: [12, 0], claude: [92, 100], muse: [156, 100], wait: [40, 182], duet: [214, 24] };   // 논리 좌표 (그림 왼쪽 위)
  const INF_LED = [[19, 22], [19, 32], [19, 42], [19, 52], [19, 62]];   // 랙 불빛 자리 (랙 그림 기준)
  let infra = null, infIm = null, infOk = false, infTimer = null;
  function infLoad() {
    infIm = {};
    let left = 5;
    ['rack', 'claude', 'muse', 'wait', 'duet'].forEach(n => { const im = infIm[n] = new Image();
      im.onload = () => { if (!--left) { infOk = true; infDraw(); } };
      im.src = `${OF_ART}infra/${n}.png`; });
  }
  const infStale = () => !infra || Date.now() - Date.parse(infra.at) > INF_STALE;
  function infWho() {   // 사람별 말풍선 글과 색 (stale 이면 모두 회색 '멈춤')
    const I = infra || {}, n = v => Number(v) || 0;
    const lim = (usage && usage.limits || []).find(x => x.name === '현재 세션');
    const cl = I.claude || {}, mu = I.muse || {}, wa = I.watcher || {}, du = I.duet || {};
    return {
      claude: [cl.state === 'debate' ? `토론 ${n(cl.round)}/${n(cl.max) || 3}` : cl.writing ? '답 쓰는 중' : '대기', cl.state === 'debate' || cl.writing],
      muse: [mu.state === 'writing' ? '답 쓰는 중' : n(mu.waiting) ? `대기 ${n(mu.waiting)}` : '쉬는 중', mu.state === 'writing'],
      wait: [wa.watching ? `감시 중${lim ? ` · 한도 ${n(lim.pct)}%` : ''}` : '감시 멈춤', false, !wa.watching],
      duet: [`승인 대기 ${n(du.approvals)}`, n(du.approvals) > 0 || n(du.handoffs) > 0],
    };
  }
  function infDraw(t = 0) {
    const cv = el('infc'); if (!cv || !infOk) return;
    cv.width = INF_W; cv.height = INF_H;
    const g = cv.getContext('2d'), px = (x, y, w, h, c) => { g.fillStyle = c; g.fillRect(x, y, w, h); }, stale = infStale(), I = infra || {};
    for (let y = 56, k = 0; y < INF_H; y += 10, k++) for (let x = -(k * 31 % 64), j = 0; x < INF_W; x += 64, j++) { px(x, y, 63, 9, ['#9a5c2b', '#8f5327', '#a2632f'][(k * 7 + j * 13) % 3]); px(x + 63, y, 1, 9, '#6e3f1c'); }
    px(0, 0, INF_W, 52, '#2b3350'); px(0, 52, INF_W, 4, '#1b2038'); for (let x = 0; x < INF_W; x += 40) px(x, 0, 2, 52, '#252c46');
    const bob = ofReduce() ? 0 : Math.floor(t / 600) % 2, [rx, ry] = INF_PLACE.rack;
    g.drawImage(infIm.rack, rx, ry);
    const lc = stale ? '#7d8590' : { green: '#3fb950', yellow: '#f2b533', red: '#f85149' }[I.rack] || '#7d8590';
    INF_LED.forEach(([lx, ly], i) => { const on = I.rack !== 'yellow' || (Math.floor(t / 250) + i) % 3 !== 0; if (on) { px(rx + lx, ry + ly, 3, 3, lc); px(rx + lx + 4, ry + ly, 3, 3, I.rack === 'red' && i % 2 ? '#7d8590' : lc); } });
    const who = infWho(), act = { claude: who.claude[1], muse: who.muse[1], wait: false, duet: who.duet[1] };
    ['claude', 'muse', 'wait', 'duet'].forEach(n => g.drawImage(infIm[n], INF_PLACE[n][0], INF_PLACE[n][1] - (act[n] ? bob : 0)));
    g.fillStyle = 'rgb(0 0 0 / .18)'; if (stale) g.fillRect(0, 0, INF_W, INF_H);
    const box = el('inf-tags'), nm = { rack: 'AI 회의실', claude: '토론 Claude', muse: 'Muse', wait: '회의실_대기', duet: 'Duet' }, sz = { rack: [64, 82], claude: [64, 64], muse: [64, 64], wait: [80, 64], duet: [80, 64] };
    if (box && box.dataset.k !== (stale ? 's' : 'o')) { box.dataset.k = stale ? 's' : 'o'; box.innerHTML = ''; }
    if (box) {
      const sp = (key, x, y, txt, cls) => { let s = box.querySelector(`[data-k="${key}"]`); if (!s) { s = document.createElement('span'); s.dataset.k = key; box.appendChild(s); }
        s.textContent = txt; s.className = cls; s.style.left = `${x / INF_W * 100}%`; s.style.top = `${y / INF_H * 100}%`; };
      Object.keys(nm).forEach(n => { const [x, y] = INF_PLACE[n], [w, h] = sz[n]; sp(`n-${n}`, x + w / 2, y + h - 2, nm[n], 'nm');
        if (n !== 'rack') { const [txt, active, bad] = who[n]; sp(`b-${n}`, x + w / 2, y + 6, stale ? '멈춤' : txt, stale || bad ? 'bad' : active ? 'say' : ''); } });
    }
  }
  const INF_KEY = 'inf-open';
  const infOpen = () => { try { return localStorage.getItem(INF_KEY) !== '0'; } catch (e) { return true; } };
  document.addEventListener('toggle', e => { if (e.target.id === 'infFold') try { localStorage.setItem(INF_KEY, e.target.open ? '1' : '0'); } catch (x) {} }, true);
  const INF_SHOW = false;   // 2026-12-19 일단 숨김 (켜려면 true)
  function infraHtml() {
    if (!INF_SHOW) return '';   // data-sig 가 늘 같아 dtPaint 가 다시 안 그림(캔버스 유지). 글·그림은 renderInfra 가 채움
    if (!infra && !infTimer) setTimeout(loadInfra, 0);
    return `<section class="card" id="dt-infra" data-sig="infra" aria-label="인프라룸, AI 회의실 상태"><details id="infFold"${infOpen() ? ' open' : ''}>
      <summary class="db-sum"><h2 style="margin:0;display:inline">인프라룸 · 회의실 상태</h2> <small class="muted" id="inf-sum">불러오는 중</small></summary>
      <p class="src">AI 회의실(서버 PC)이 지금 어떻게 돌아가는지 · 질문 제목·내용은 안 나오고 번호·단계·숫자만 보여요</p>
      <div class="inf"><div class="inf-scene"><canvas id="infc" width="320" height="256" role="img" aria-label="인프라룸: 서버 랙과 토론 Claude, Muse, 회의실_대기, Duet"></canvas><div class="inf-tags" id="inf-tags" aria-hidden="true"></div></div><div class="inf-side" id="inf-side"></div></div>
    </details></section>`;
  }
  function infSide() {
    const I = infra, side = el('inf-side'); if (!side) return;
    if (!I) { side.innerHTML = '<p class="muted">상태를 아직 못 받았어요 (서버 PC 의 meeting_infra.py 가 꺼져 있을 수 있어요).</p>'; return; }
    const n = v => Number(v) || 0, T = I.today || {}, tk = I.tasks || [];
    const bar = q => `<div class="inf-bar">${INF_STEPS.map((_, i) => `<i class="${i < q.step || q.step === 5 ? 'on' : i === q.step ? (q.bad ? 'bad' : 'cur') : ''}${q.kind !== 'debate' && i >= 1 && i <= 3 && i < q.step ? ' skip' : ''}"></i>`).join('')}</div>`;
    const q = tk.map(x => `<div class="inf-q"><b>#${n(x.id)}</b> ${esc(x.step === 1 && x.round ? `토론 ${n(x.round)}/3` : `${INF_KIND[x.kind] ? `${INF_KIND[x.kind]} · ` : ''}${INF_STEPS[n(x.step)] || ''}`)}${x.bad ? ' <span class="pill bad">멈춤</span>' : ''}${x.live ? '' : ' <small class="muted">끝남</small>'}
      ${bar(x)}<div class="inf-lab">${INF_STEPS.map(s => `<span>${s}</span>`).join('')}</div></div>`).join('') || '<p class="muted">진행 중인 질문이 없어요.</p>';
    const num = (k, v, bad) => `<div class="${bad && n(v) ? 'bad' : ''}"><b>${n(v)}</b><small>${k}</small></div>`;
    side.innerHTML = `<h3>진행 중인 질문 ${infStale() ? '<span class="pill bad">갱신 멈춤</span>' : ''}</h3>${q}
      <h3 style="margin-top:12px">오늘</h3><div class="inf-nums">${num('Muse 대기', T.museWaiting)}${num('승인 대기', T.approvals)}${num('토론 끝', T.debatesDone)}${num('처리 끝', T.handoffsDone)}${num('실패', T.failed, 1)}</div>
      <p class="src">서버 PC 기준 · 갱신 ${esc(ago(I.at))}</p>`;
  }
  function renderInfra() {
    if (!el('infc')) return;
    if (!infIm) infLoad();
    const sm = el('inf-sum'), T = infra && infra.today, n = v => Number(v) || 0;
    if (sm) sm.textContent = !infra ? '상태 못 받음' : infStale() ? '갱신 멈춤' : `승인 대기 ${n(infra.duet && infra.duet.approvals)} · 실패 ${n(T && T.failed)} · 눌러서 접기/펼치기`;
    infSide(); infDraw(performance.now());
  }
  function demoInfra() {
    return { at: new Date().toISOString(), rack: 'yellow', claude: { state: 'debate', round: 2, max: 3, writing: true }, muse: { state: 'waiting', waiting: 1 }, watcher: { watching: true }, duet: { approvals: 2, handoffs: 1 },
      tasks: [{ id: 81, kind: 'debate', step: 1, round: 2, bad: false, live: true }, { id: 80, kind: 'duet', step: 4, bad: true, live: true }, { id: 79, kind: 'debate', step: 3, bad: false, live: true }, { id: 77, kind: 'duet', step: 5, bad: false, live: false }],
      today: { museWaiting: 1, approvals: 2, debatesDone: 3, handoffsDone: 5, failed: 1 } };
  }
  async function loadInfra() {
    clearTimeout(infTimer);
    if (!el('infc') || document.hidden) { infTimer = setTimeout(loadInfra, 30000); return; }
    if (DEMO) { infra = infra || demoInfra(); if (!usage) usage = { limits: [{ name: '현재 세션', pct: 42 }] }; }
    else try { const r = await fetch(`${source('infra-data', 'infra.json')}?t=${Date.now()}`, { cache: 'no-store' }); if (r.ok) infra = await r.json(); } catch (e) {}
    renderInfra();
    infTimer = setTimeout(loadInfra, 30000);
  }

  setInterval(() => { if (el('infc') && !document.hidden) infDraw(performance.now()); }, 250);
