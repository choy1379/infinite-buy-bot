  function ofMove(c, sp) {
    if (!c.path.length) return;
    const tx = c.path[0][0] * OF_T, ty = c.path[0][1] * OF_T, dx = tx - c.x, dy = ty - c.y, dist = Math.hypot(dx, dy);
    if (dist <= sp) { c.x = tx; c.y = ty; c.path.shift(); return; }
    c.dir = Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? 'right' : 'left') : dy > 0 ? 'down' : 'up';
    c.x += dx / dist * sp; c.y += dy / dist * sp;
  }
  const ofDur = d => d === Infinity ? Infinity : (d === 'short' ? 60 : 240) * (1 + Math.random());   // 프레임 (30/초): 보통 8~16초, 서성이기 2~4초
  function ofLife() {   // 생활 동작: 시간이 되면 잠깐 일어났다가 목록의 다음 동작 자리로
    OF.chars.forEach((ch, i) => {
      const w = OF.want[i];
      if (w.at !== 'life' || ch.path.length || OF.t < ch.until || (OF_TD && i === 4)) return;
      if (!ch.leaving && ch.pose !== 'stand') { Object.assign(ch, { leaving: true, pose: 'stand', prop: '', until: OF.t + 40 }); return; }
      ch.leaving = false; ofGo(ch, ofPick(ch, i, w.list)); ch.until = OF.t + ofDur(w.dur);
    });
    ofCat();
  }
  // 라벨용 두 도시 시각. 서머타임은 브라우저 시간대 정보가 알아서 반영
  function ofClock(t = new Date()) {
    const at = (tz) => { const [h, m] = new Intl.DateTimeFormat('en-US', { timeZone: tz, hour: 'numeric', minute: '2-digit', hourCycle: 'h23' }).format(t).split(':').map(Number);
      return `${h < 6 ? '새벽' : h < 11 ? '아침' : h < 17 ? '낮' : h < 20 ? '저녁' : '밤'} ${h % 12 || 12}:${String(m).padStart(2, '0')}`; };
    return `뉴욕 ${at('America/New_York')} · 서울 ${at('Asia/Seoul')}`;
  }
  function ofLoop(ts) {
    requestAnimationFrame(ofLoop);
    [['ofc', OF_US], ['ofk', OF_KR]].forEach(([id, S]) => { OF = S; ofFrame(el(id), ts); });
    OF = OF_US; dbFrame(el('dbc'), ts);
  }
  function ofFrame(cv, ts) {
    if (!cv || !OF_US.ready || !OF.chars || !cv.offsetParent || ts - (OF.last || 0) < 33) return;   // 안 보이면 안 그림
    const b = cv.getBoundingClientRect(); if (b.bottom < 0 || b.top > innerHeight) return;   // 스크롤로 화면 밖이어도
    OF.last = ts;
    if (!OF.nyAt || ts - OF.nyAt > 10000) { OF.ny = ofNy(undefined, OF.tz); OF.nyAt = ts; const ck = cv.closest('.office').querySelector('.of-clock'); if (ck) ck.textContent = ofClock(); }
    if ((OF_CUT || OF_TD) && !OF.sky) { OF.sky = Object.assign(document.createElement('canvas'), { id: OF === OF_KR ? 'skyk' : 'skyc', width: (OF_TD ? TD_WIN[2] : CUT_W) * OF_X, height: (OF_TD ? TD_WIN[3] : 90) * OF_X }); OF.sky.dataset.cut = 1; }   // 단면: 통창 안에 그릴 도시 (화면에 안 붙임)
    (OF_TD ? tdSky : ofSky)(OF_CUT || OF_TD ? OF.sky : cv.closest('.office').querySelector('.of-sky'));   // 매 프레임: 목록이 다시 그려져 새 캔버스가 생겨도 바로 채움 (분이 같으면 그냥 넘어감)
    if (ofReduce()) { if (cv.dataset.drawn === String(cv.clientWidth)) return; [...OF.chars, OF.cat].forEach(c => { const p = c.path.pop(); if (p) [c.x, c.y] = [p[0] * OF_T, p[1] * OF_T]; c.path = []; }); OF.t = 0; }   // 동작 줄이기: 바로 자리로, 정지 그림
    else { OF.t++; ofLife(); OF.chars.forEach(c => ofMove(c, OF_SPEED)); ofMove(OF.cat, OF_SPEED / 2); }
    if (OF_CUT) { [...OF.chars, OF.cat].forEach((c, i) => cutMove(c, c === OF.cat ? -1 : i, ofReduce())); cutDraw(cv); } else if (OF_TD) tdDraw(cv); else ofDraw(cv);
    cv.dataset.drawn = String(cv.clientWidth);   // 폭이 바뀌면(화면 회전) 동작 줄이기에서도 이름표 다시 놓음
  }
  requestAnimationFrame(ofLoop);
  // 자리로 가기. 다른 사람이 서 있거나 가려는 칸은 돌아감
  function ofGo(ch, [c, r, face, pose, prop = ''], walk = true) {
    Object.assign(ch, { goal: [c, r], face, pose, prop });
    if (!walk) { [ch.x, ch.y, ch.path] = [c * OF_T, r * OF_T, []]; return; }
    const at = [Math.round(ch.x / OF_T), Math.round(ch.y / OF_T)], end = ch.path.length ? ch.path[ch.path.length - 1] : at;
    if (end[0] === c && end[1] === r) return;
    const avoid = new Set(OF.chars.filter(o => o !== ch && o.goal).flatMap(o => [o.goal.join(), [Math.round(o.x / OF_T), Math.round(o.y / OF_T)].join()]));
    ch.path = ofPath(at[0], at[1], c, r, avoid);
  }
  const ofSpots = (k, i) => { const [c, r, f] = OF_SEAT[i];
    if (OF_TD && i === 4) return [[c, r, f, 'type']];   // 탑다운: 펀드매니저는 쉬는 때도 자기 책상에 앉아 일함 (통로에 세우지 않음)
    if (OF_TD && ['calc', 'phone', 'bag', 'quiet'].includes(k)) return [...OF_LIFE.sofa, ...OF_LIFE.rest, ...OF_LIFE.pace];   // 탑다운: 책상에 앉은 사람 = 헤더의 '근무 중' 이라 쉬는 사람은 안 앉힘   // 자기 책상에서 하는 생활 동작 (모니터는 꺼진 채)
    return { calc: [[c, r, f, 'type', 'calc']], phone: [[c, r, f, 'sit', 'phone']], bag: [[c, r, f, 'sit', 'bag']], quiet: [[c, r, f, 'sit']] }[k] || OF_LIFE[k]; };
  function ofPick(ch, i, keys) {   // 다른 사람·고양이가 안 쓰는 칸. 같은 동작이 이어지면 다른 칸 (서성이기)
    const used = new Set(OF.chars.filter(o => o !== ch && o.goal).map(o => o.goal.join()));
    if (OF.cat) used.add(OF.cat.goal.join());
    // 탑다운 캐릭터는 폭 4칸·키 7칸이라 그 안은 쓰는 자리. 모든 자리가 막혔을 때만 겹침을 허용
    const near = s => OF_TD && OF.chars.some(o => o !== ch && o.goal && Math.abs(o.goal[0] - s[0]) < 5 && Math.abs(o.goal[1] - s[1]) < 7);
    for (const strict of [true, false]) for (const k of [...keys.slice(ch.li), ...keys.slice(0, ch.li), ...(OF_TD && strict ? ['rest', 'sofa', 'shelf', 'board', 'plant', 'pace'] : []), 'floor']) {
      const ok = ofSpots(k, i).filter(s => !used.has(`${s[0]},${s[1]}`) && !(strict && near(s))), s = ok.find(s => !ch.goal || `${s[0]},${s[1]}` !== ch.goal.join()) || ok[0];
      if (s) { ch.li = (keys.indexOf(k) + 1) % keys.length; return s; }
    }
    return [...ch.goal, ch.face, 'stand'];
  }
  // 새 상태 → 목표 자리. 처음 열 때는 걷지 않고 바로 그 자리 (봇이 안 한 이동을 보이지 않게)
  // want: { at: 'desk'|'meet'|'life', pose, seat, list(생활 동작), dur, lit(모니터 켬), alert }
  function ofSet(want, ph) {
    const init = !OF.chars;
    if (init) OF.chars = want.map(() => ({ x: 0, y: 0, path: [], face: 'down', dir: 'down', li: 0 }));
    OF.want = want; OF.ph = ph;
    want.map((w, i) => i).sort((a, b) => (want[a].at === 'life') - (want[b].at === 'life')).forEach(i => {   // 일하는 자리 먼저, 생활 자리는 남은 칸에서
      const w = want[i], ch = OF.chars[i];
      Object.assign(ch, { alert: !!w.alert, talk: w.at === 'meet' ? w.seat : -1 });
      if (w.at !== 'life') { Object.assign(ch, { sig: '', leaving: false }); const [c, r, f] = w.at === 'desk' ? OF_SEAT[i] : OF_MEET[w.seat]; ofGo(ch, [c, r, f, w.pose || 'sit'], !init); return; }
      const sig = `${w.list}|${w.dur}`;
      if (ch.sig === sig) return;   // 같은 생활 목록이면 하던 동작 계속
      Object.assign(ch, { sig, li: 0, leaving: false }); ofGo(ch, ofPick(ch, i, w.list), !init); ch.until = OF.t + ofDur(w.dur);
    });
    const e = want[1].at === 'meet' ? want[1].seat : -1, rest = want.filter((w, i) => i !== 1 && w.at === 'meet').map(w => w.seat);
    OF.talk = e < 0 ? rest : rest.length ? rest.flatMap(k => [e, k]) : [e];   // 회의 때 진입 담당이 한 번 걸러 말함
    if (init) ofCat(true);
  }
  const ofNy = (t = new Date(), tz = 'America/New_York') => { const p = Object.fromEntries(new Intl.DateTimeFormat('en-CA', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', weekday: 'short', hourCycle: 'h23' }).formatToParts(t).map(x => [x.type, x.value]));
    return [`${p.year}-${p.month}-${p.day}`, +p.hour * 60 + +p.minute, p.weekday]; };
  const OF_MEET_MIN = 10;   // 봇이 진입 판단을 남긴 뒤 몇 분 동안 회의 테이블에 모여 있나
  // 지금 회의 중인 판단: 오늘(뉴욕) journal·보유에 남은 가장 최근 판단이 10분 안. 참석자는 그 판단이 실제로 거친 단계 담당만 (engine _try 순서, DB_STAGE)
  function ofMeeting(L, v) {
    const [day, now] = ofNy(), d = dbDecisions(L, v).find(x => x.date === day && /^\d\d:\d\d/.test(x.time || ''));
    if (!d) return null;
    const age = now - (+d.time.slice(0, 2) * 60 + +d.time.slice(3, 5));
    if (age < 0 || age > OF_MEET_MIN) return null;
    const st = d.kind === 'skip' ? dbStage(d.reason) : 9, who = [0, 1];
    if (st < 0) { if (/^하루 진입 수 한도/.test(d.reason)) who.push(5); }
    else { who.push(2); if (d.odds) who.push(3); if (st >= 1) who.push(4); if (st >= 2) who.push(5); if (st >= 4) who.push(7); if (st >= 7) who.push(6); }
    return { d, who, age };
  }
  // 일이 없을 때 시간대별 생활 동작 (k = 몇 번째로 쉬는 사람). null 이면 역할별 기본 동작
  const ofRest = (k, ph, today) => ph === 'off' ? (k ? { at: 'life', list: ['sofa'], dur: Infinity, word: '쉬는 날' } : { at: 'life', list: ['plant', 'sofa'], word: '식물 물주기' })
    : ph === 'post' && today ? { at: 'life', list: ['sofa', 'coffee', 'water', 'shelf'], dur: Infinity, word: '오늘 판단 복기' }   // 회의 테이블은 실제 회의(meet)만
    : ph === 'pre' ? { at: 'life', list: ['bag', 'coffee'], word: '출근 · 커피 준비' }
    : ph === 'lunch' && k % 2 === 0 ? { at: 'life', list: ['lunch'], dur: Infinity, word: '점심' } : null;
  // 국장 팀 (서울 방): 공개 krtradeLog(금액·수량·가격 없음)만 보고 움직임. 같은 사무실 그림을 서울 시각으로 하나 더 그림. TECL 자리 빼고 8명 (trader-kr-* 같은 역할)
