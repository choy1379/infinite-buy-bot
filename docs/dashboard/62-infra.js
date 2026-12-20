  // ---- 인프라룸 (토론룸 바로 밑 접이식 방): 서버 PC 의 tools/meeting_infra.py 가 30초마다 infra-data 브랜치에 올린 상태(번호·단계·숫자만, 질문 글 없음)를 그림.
  //      구성도(칸마다 상태 꼬리표): 초록 정상·노랑 작업 중·빨강 멈춤·회색 갱신 끊김
  const INF_STEPS = ['접수', '토론', '결론', '승인', '처리', '완료'];
  const INF_KIND = { debate: '토론', duet: '작업', muse: '감사', etc: '' };
  const INF_STALE = 5 * 60000;
  // 마지막으로 받은 값을 브라우저에 두고 먼저 보여줌 (공개 저장소 응답이 20초 넘게 걸려도 '불러오는 중' 대신 이전 값, 뒤에서 갱신). 질문 글은 원래 없음
  const INF_LAST = 'ibb-infra-last';
  let infra = (() => { try { const v = JSON.parse(localStorage.getItem(INF_LAST)); return v && v.at ? v : null; } catch (e) { return null; } })(), infTimer = null, infFresh = false;
  const infStale = () => !infra || Date.now() - Date.parse(infra.at) > INF_STALE;
  function infWho() {   // 사람별 말풍선 글과 색 (stale 이면 모두 회색 '멈춤')
    const I = infra || {}, n = v => Number(v) || 0;
    const lim = (usage && usage.limits || []).find(x => x.name === '현재 세션');
    const cl = I.claude || {}, mu = I.muse || {}, wa = I.watcher || {}, du = I.duet || {};
    return {
      claude: [cl.state === 'debate' ? `토론 ${n(cl.round)}/${n(cl.max) || 3}` : cl.writing ? '답 쓰는 중' : '대기', cl.state === 'debate' || cl.writing],
      muse: [mu.state === 'writing' ? '답 쓰는 중' : n(mu.waiting) ? `대기 ${n(mu.waiting)}` : '쉬는 중', mu.state === 'writing'],
      wait: [wa.watching ? `감시 중${lim ? ` · 계정 5시간 사용량 ${n(lim.pct)}%` : ''}` : '감시 멈춤', false, !wa.watching],
      duet: [`승인 대기 ${n(du.approvals)}`, n(du.approvals) > 0 || n(du.handoffs) > 0],
    };
  }
  function infScene() {   // 구성도: 칸마다 지금 상태 꼬리표(초록 정상·노랑 작업 중·빨강 멈춤·회색 갱신 끊김)
    const box = el('inf-scene'); if (!box) return;
    const I = infra || {}, st = infStale(), who = infWho(), rk = st ? 'off' : I.rack || 'off';
    const tag = (w, bad) => { const c = st ? 'off' : bad ? 'red' : w[1] ? 'yellow' : 'green'; return `<span class="ifl ${c}">${st ? '멈춤' : esc(w[0])}</span>`; };
    const art = (n, live) => n ? `<img class="ifi${/yellow/.test(live) ? ' act' : ''}" src="${OF_ART}infra/${n}.png" alt="" loading="lazy">` : '';
    const c = (cls, num, ti, lines, live = '', img = '') => `<div class="ifc ${cls}${img ? ' has' : ''}">${art(img, live)}<div class="ift"><h4>${num ? `<b class="ifn">${num}</b>` : ''}${ti}${live}</h4>${lines.map(l => `<p>${l}</p>`).join('')}</div></div>`;
    box.innerHTML = `<div class="if-row r1">${c('gray', 0, '사용자 (폰 웹앱·웹)', ['로그인 + 2차인증'])}<span class="ifa">→</span>${c('blue', 0, '회의실 서버 (포트 8780)', ['대화 기록 (room.db) 저장'], `<span class="ifl ${rk === 'yellow' ? 'yellow' : rk === 'red' ? 'red' : rk === 'green' ? 'green' : 'off'}">${rk === 'green' ? '정상' : rk === 'yellow' ? '작업 중' : rk === 'red' ? '문제' : '멈춤'}</span>`, 'rack')}<span class="ifa dash">⇢</span>${c('gray', 0, '푸시 알림 (ntfy)', ['내용 없이 한 줄만'])}</div>
      <div class="if-zone"><small>회의실 서버 안 — 누가 답할지 정하는 곳</small>
        ${c('purple', 0, 'Haiku 전달자', ['새 말과 직전 대화를 보고 누구에게 넘길지만 정함 · 답은 쓰지 않음'])}
        <div class="if-row r5">${c('teal', 1, 'Muse가 먼저', ['이름으로 부르거나', '이어 가는 말', 'Muse 답 하나로 끝'])}${c('teal', 2, '잡담 한 바퀴', ['Claude → Muse → Claude · 가벼운 의견', '[토론할까요?] 버튼'])}${c('teal', 3, '토론 (3라운드)', ['결과 파일 근거 자동 첨부', '근거 부족이면 “보류”', '다시 토론 버튼'], tag(who.claude), 'claude')}${c('teal', 4, '감사', ['숫자·근거', '오류 점검'])}${c('orange', 0, '처리 세션 바로', ['조사·코드·검색·계산', '판단 실패·헷갈려도', '처리 세션으로'])}</div>
      </div>
      <div class="if-row r2"><div class="if-col">${c('teal', 0, 'Muse (클라우드 · 대기열 8781)', ['네 갈래 요청을 가져가서 답함'], tag(who.muse), 'muse')}${c('gray', 0, '근거 자료', ['백테스트 결과 목록 (INDEX.md) · 결과 파일 — 토론 요청에 자동 첨부'])}</div><div class="if-col">${c('orange', 0, '처리 세션 (회의실_대기)', ['처리할 건을 가져가 처리·회신', '토론 결론 “작업으로 넘기기”도 여기'], tag(who.wait, who.wait[2]), 'wait')}${c('orange', 0, '처리 세션이 하는 일', ['회의실 화면·서버 고침 (커밋 후 재시작)', '대시보드 고침 (커밋·푸시 후 자동 배포)'], tag(who.duet), 'duet')}</div></div>`;
  }
  const INF_KEY = 'inf-open';
  const infOpen = () => { try { return localStorage.getItem(INF_KEY) !== '0'; } catch (e) { return true; } };
  document.addEventListener('toggle', e => { if (e.target.id === 'infFold') try { localStorage.setItem(INF_KEY, e.target.open ? '1' : '0'); } catch (x) {} }, true);
  const INF_SHOW = true;
  function infraHtml() {
    if (!INF_SHOW) return '';   // data-sig 가 늘 같아 dtPaint 가 다시 안 그림(캔버스 유지). 글·그림은 renderInfra 가 채움
    if (!infTimer) setTimeout(loadInfra, 0);
    else if (infra) setTimeout(renderInfra, 0);   // 이미 받은(또는 저장해 둔) 값이 있으면 응답 기다리지 않고 바로 그림
    return `<section class="card" id="dt-infra" data-sig="infra" aria-label="인프라룸, AI 회의실 상태"><details id="infFold"${infOpen() ? ' open' : ''}>
      <summary class="db-sum"><h2 style="margin:0;display:inline">인프라룸 · 회의실 상태</h2> <small class="muted" id="inf-sum">${infra ? '이전 값 · 갱신 중' : '불러오는 중'}</small></summary>
      <p class="src">AI 회의실(서버 PC)이 지금 어떻게 돌아가는지 · 질문 제목·내용은 안 나오고 번호·단계·숫자만 보여요</p>
      <div class="inf"><div class="inf-scene" id="inf-scene" role="img" aria-label="AI 회의실 전체 구성도"></div><div class="inf-side" id="inf-side"></div></div>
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
      ${I.router ? `<p class="src">전달자 오늘 · Muse ${n(I.router.muse)} · 잡담 ${n(I.router.chat)} · 토론 ${n(I.router.debate)} · 처리 ${n(I.router.work)} · 오분류 표시 ${n(I.router.miss)}</p>` : ''}
      <p class="src">서버 PC 기준 · 갱신 ${esc(ago(I.at))}</p>`;
  }
  function renderInfra() {
    if (!el('inf-scene')) return;
    const sm = el('inf-sum'), T = infra && infra.today, n = v => Number(v) || 0;
    if (sm) sm.textContent = !infra ? '상태 못 받음' : !infFresh ? '이전 값 · 갱신 중' : infStale() ? '갱신 멈춤' : `승인 대기 ${n(infra.duet && infra.duet.approvals)} · 실패 ${n(T && T.failed)} · 눌러서 접기/펼치기`;
    infSide(); infScene();
  }
  function demoInfra() {
    return { at: new Date().toISOString(), rack: 'yellow', claude: { state: 'debate', round: 2, max: 3, writing: true }, muse: { state: 'waiting', waiting: 1 }, watcher: { watching: true }, duet: { approvals: 2, handoffs: 1 },
      tasks: [{ id: 81, kind: 'debate', step: 1, round: 2, bad: false, live: true }, { id: 80, kind: 'duet', step: 4, bad: true, live: true }, { id: 79, kind: 'debate', step: 3, bad: false, live: true }, { id: 77, kind: 'duet', step: 5, bad: false, live: false }],
      today: { museWaiting: 1, approvals: 2, debatesDone: 3, handoffsDone: 5, failed: 1 } };
  }
  async function loadInfra() {
    clearTimeout(infTimer);
    if (!el('inf-scene') || document.hidden) { infTimer = setTimeout(loadInfra, 30000); return; }
    if (infra && !infFresh) renderInfra();   // 저장해 둔 이전 값 먼저
    if (DEMO) { infra = infra || demoInfra(); infFresh = true; if (!usage) usage = { limits: [{ name: '현재 세션', pct: 42 }] }; }
    else try { const r = await fetch(`${source('infra-data', 'infra.json')}?t=${Date.now()}`, { cache: 'no-store' }); if (r.ok) { infra = await r.json(); infFresh = true; try { localStorage.setItem(INF_LAST, JSON.stringify(infra)); } catch (e) {} } } catch (e) {}
    renderInfra();
    infTimer = setTimeout(loadInfra, 30000);
  }

