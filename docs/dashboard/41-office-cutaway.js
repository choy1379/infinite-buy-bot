  // ---- 단면(cutaway) 사무실 (?cutaway=1): pixtuoid 처럼 옆에서 본 사무실. 위층 = 업무 공간(책상 줄), 아래층 = 회의 공간 · 휴게 공간
  // 상태·동작 계산(ofSet·ofLife·탑다운 길찾기)은 그대로 돌리고, 목표 칸(c.goal)만 단면 자리 [층, x(캐릭터 가운데), 방향]으로 바꿔 그림. 층 사이는 왼쪽 엘리베이터
  const CUT_W = 440, CUT_FH = 130, CUT_H = 2 * CUT_FH, CUT_Y = 116, CUT_DOOR = 22;   // CUT_Y: 층 안 바닥선 (그 아래 14px 가 바닥 띠)
  const cutDesk = i => 60 + i * 38 + (OF.narrow && i > 4 ? 12 : 0);   // 담당 i 의자 자리 (캐릭터 가운데). 휴대폰: 5번부터 12px 띄워 4번 책상이 접는 경계(240)를 안 넘게
  // [x, 방향, 보는 쪽]. down = 테이블 뒤에 앉음 (옆모습 그림이라 서로 마주 보게 번갈아)
  const CUT_MEET = [[62, 'right'], [196, 'left'], [86, 'down', 'right'], [104, 'down', 'left'], [122, 'down', 'right'], [140, 'down', 'left'], [158, 'down', 'right'], [176, 'down', 'left']];   // OF_MEET 순서
  const CUT_SOFA = [298, 316, 331, 349, 364, 382];   // OF_SOFA 순서. 둘씩 마주 보게 짝지어 앉음
  const CUT_AT = new Map([
    ...OF_SEAT.map(([c, r]) => [`${c},${r}`, [0, 'desk', 'right']]),
    ...OF_MEET.map(([c, r], k) => [`${c},${r}`, [1, ...CUT_MEET[k]]]),
    ...OF_SOFA.map(([c, r], k) => [`${c},${r}`, [1, CUT_SOFA[k], 'down', k % 2 ? 'left' : 'right']]),
    ...OF_LIFE.pace.map(([c, r]) => [`${c},${r}`, [0, 'desk', 'right']]),   // 자기 책상 앞에 서서
    ['18,10', [1, 386, 'up', 'right']], ['19,10', [1, 412, 'up', 'right']], ['13,2', [1, 128, 'up', 'right']], ['10,2', [1, 240, 'up', 'right']], ['10,3', [0, 396, 'right']],   // 커피·정수기·전광판·책장·창턱 화분
    ['16,11', [1, 252, 'down']], ['13,10', [0, 22, 'right']], ['13,8', [0, 412, 'left']], ['6,11', [1, 200, 'down']],   // 서성이기
    ['13,9', [1, 226, 'left']], ['12,12', [1, 120, 'right']], ['3,12', [1, 170, 'left']], ['9,11', [0, 424, 'left']],   // 고양이만
  ]);
  const cutGoal = (c, i) => { const s = (c.goal && CUT_AT.get(c.goal.join())) || [1, 252, 'down']; return s[1] === 'desk' ? [0, cutDesk(i), 'right'] : s; };
  function cutMove(c, i, snap) {   // 가로로만 걷고, 층이 다르면 엘리베이터까지 가서 층만 바꿈. cl = 그릴 때 보는 쪽 (그림이 전부 옆모습)
    const [f, x, face, look] = cutGoal(c, i), stop = { cw: false, cd: face, cl: look || (face === 'left' ? 'left' : 'right') };
    if (snap || c.cf === undefined) { Object.assign(c, { cf: f, cx: x }, stop); return; }
    const tx = c.cf === f ? x : CUT_DOOR, dx = tx - c.cx, sp = 2.4;
    if (Math.abs(dx) <= sp) { c.cx = tx; if (c.cf !== f) c.cf = f; else Object.assign(c, stop); return; }
    Object.assign(c, { cw: true, cd: dx > 0 ? 'right' : 'left', cx: c.cx + Math.sign(dx) * sp });
  }
  // 모니터 빛: 작업 중 · 대기 · 확인 필요 · 회의 중 (봇 상태 want 그대로)
  const CUT_GLOW = { work: '#6fd3ff', idle: '#2b3350', alert: '#ff4d5e', meet: '#f2b533' };
  const cutGlow = w => !w ? 'idle' : w.alert ? 'alert' : w.at === 'meet' ? 'meet' : w.at === 'desk' || w.lit ? 'work' : 'idle';
  // 좁은 화면(휴대폰): 넓은 장면을 4줄로 접어 붙임 (업무 0~4 · 업무 5~8 · 회의 · 휴게). [원본 x, y, 폭, 붙일 x, y, 폭, 빈 벽에서] — 빈칸은 사람·가구 없는 벽 그림(bare)에서 이어 붙임
  const CUT_NW = 240, CUT_FOLD = [[0, 0, 240, 0, 0, 240], [200, 0, 44, 0, 130, 44, 1], [244, 0, 196, 44, 130, 196], [0, 130, 240, 0, 260, 240], [212, 130, 28, 0, 390, 28, 1], [240, 130, 200, 28, 390, 200], [184, 130, 12, 228, 390, 12, 1]];
  const cutSeam = f => f ? 240 : 242;   // 접는 자리: 위층은 0~240 | 244~, 아래층은 0~240 | 240~
  const cutFold = (f, x) => x < cutSeam(f) ? [f * 2, x] : [f * 2 + 1, x - (f ? 212 : 200)];   // 넓은 장면 [층, x] → 접은 [줄, x]
  // PixelLab 으로 만든 그림 (docs/office-art/cutaway). furniture.png 안 자리 [x, y, 폭, 높이]
  const CUT_F = { sofa: [6, 5, 100, 33], table: [123, 10, 111, 29], chair: [6, 54, 23, 43], coffee: [37, 50, 24, 47], water: [70, 45, 18, 52], plant: [97, 45, 24, 52], pot: [126, 73, 20, 24], shelf: [154, 45, 38, 52], lift: [202, 46, 41, 50], clock: [10, 103, 22, 22], lamp: [47, 102, 23, 22], led: [88, 107, 71, 13] };
  // 캐릭터 그림 위치 (바닥선 기준 위로 몇 px): 앉음 = 발 Y-5 (의자 좌판 Y-9), 서거나 걸음 = 발 Y+2 (바닥 띠 가운데). 카구라는 32×64 시트 그대로
  const cutTop = (s, i) => i === 3 ? (s ? -68 : -61) : (s ? -57 : -55);
  const cutHead = (s, i) => cutTop(s, i) + (i === 3 ? (s ? 10 : 4) : (s ? 9 : 6));
  function cutDraw(cv) {
    const narrow = OF.narrow = cv.parentElement.clientWidth < 520, wide = narrow ? OF.wide || (OF.wide = document.createElement('canvas')) : cv, bare = narrow ? OF.bare || (OF.bare = document.createElement('canvas')) : null;
    cv.parentElement.classList.toggle('narrow', narrow);
    [[cv, narrow ? CUT_NW : CUT_W, narrow ? 4 * CUT_FH : CUT_H], [wide, CUT_W, CUT_H], [bare, CUT_W, CUT_H]].forEach(([c, w, h]) => { if (c && (c.width !== w * OF_X || c.height !== h * OF_X)) { c.width = w * OF_X; c.height = h * OF_X; } });
    const g = wide.getContext('2d'), px = (x, y, w, h, c) => { g.fillStyle = c; g.fillRect(x, y, w, h); }, n = OF.chars.length, night = OF.ph === 'night';
    const FU = OF_IMG['cutaway/furniture'], CA = OF_IMG['cutaway/cast'];
    const put = (k, x, y, L) => { const [sx, sy, w, h] = CUT_F[k]; if (!L) return g.drawImage(FU, sx, sy, w, h, x, y, w, h); g.save(); g.translate(2 * x + w, 0); g.scale(-1, 1); g.drawImage(FU, sx, sy, w, h, x, y, w, h); g.restore(); };
    const on = (k, x, base, L) => put(k, x, base - CUT_F[k][3], L);   // 맨 아랫줄이 base-1 에 오게
    g.setTransform(OF_X, 0, 0, OF_X, 0, 0); g.imageSmoothingEnabled = false;
    const sit = c => !c.cw && c.pose !== 'stand' && c.pose !== 'hi5' && c.cd !== 'up';   // 뒤돌아 선 자리(책장·정수기·전광판)는 서 있는 것으로
    const look = c => c.cw ? c.cd : c.cl || 'right';
    const side = (f, x) => !narrow ? [0, CUT_W] : x < cutSeam(f) ? [0, 240] : [f ? 240 : 244, CUT_W];   // 휴대폰: 접는 경계 근처는 자기 줄 쪽만 그려 두 줄에 겹쳐 안 보이게
    const clip = (f, x) => { const [a, b] = side(f, x); g.beginPath(); g.rect(a, f * CUT_FH, b - a, CUT_FH); g.clip(); };
    // 1) 배경: 창밖 도시(창유리는 그림에서 투명) 뒤에 깔고 벽·창·바닥 조각을 가로로 이어 붙임
    for (let f = 0; f < 2; f++) { const o = f * CUT_FH;
      g.drawImage(OF.sky, 0, (f ? 18 : 0) * OF_X, CUT_W * OF_X, 58 * OF_X, 0, o + 14, CUT_W, 58);   // 아래층은 건물 쪽이 더 보임
      px(0, o, CUT_W, 1, '#341d1f'); for (let x = 0; x < CUT_W; x += 128) g.drawImage(OF_IMG['cutaway/wall'], 0, 0, 128, 129, x, o + 1, 128, 129); }
    if (bare) { const b = bare.getContext('2d'); b.setTransform(1, 0, 0, 1, 0, 0); b.drawImage(wide, 0, 0); }
    // 2) 붙박이: 엘리베이터 · 벽시계(그 사무실 시각) · 화분 · 전광판 · 펜던트 등 · 책장 · 소파 · 커피머신 · 정수기
    for (let f = 0; f < 2; f++) on('lift', 2, f * CUT_FH + CUT_Y + 1);
    { const m = OF.ny[1], hand = (a, len, c) => { for (let k = 1; k <= len; k++) px(Math.round(384 + Math.sin(a) * k), Math.round(37 - Math.cos(a) * k), 1, 1, c); };
      put('clock', 373, 26); hand(m % 60 / 60 * 2 * Math.PI, 7, '#3a3f55'); hand(m % 720 / 720 * 2 * Math.PI, 4, '#d8443a'); px(384, 37, 1, 1, '#1f2a44');
      on('plant', 414, CUT_Y + 1); on('pot', 404, 66); }   // 큰 화분 · 창턱 작은 화분
    { const o = CUT_FH, Y = o + CUT_Y;
      put('led', 92, o + 5); put('lamp', 195, o + 1); put('lamp', 325, o + 1);
      on('shelf', 248, Y + 1); on('coffee', 394, Y + 1); on('water', 420, Y + 1); put('sofa', 290, Y - 25); }
    // 3) 의자 → 테이블 뒤에 앉은 사람 → 회의 테이블 → 앉은 사람 → 책상·모니터 → 선 사람 · 걷는 사람 · 고양이
    for (let i = 0; i < n; i++) put('chair', cutDesk(i) - 12, CUT_Y - 31);
    { const Y = CUT_FH + CUT_Y; CUT_MEET.forEach(([x, d]) => { if (d !== 'down') put('chair', d === 'left' ? x - 11 : x - 12, Y - 31, d === 'left'); }); }
    const person = (c, i) => { const Y = c.cf * CUT_FH + CUT_Y, s = sit(c), L = look(c), t = OF.t; g.save(); clip(c.cf, c.cx);
      const hop = i === 3 ? 0 : c.pose === 'hi5' && Math.floor(t / 10) % 2 ? 4 : c.cw && Math.floor(t / 5) % 2 ? 1 : 0;   // 하이파이브 깡충 · 걸을 때 1px 출렁
      g.translate(Math.round(c.cx) - 16, Y + cutTop(s, i) - hop);
      if (i === 3) { g.scale(2, 2); ofChar(g, c, i, { walk: c.cw, d: L }); return g.restore(); }   // 카구라: muse/kagura-sitting 시트 그대로 (걷기·타이핑·앉기 프레임)
      const k = i < 3 ? i : i - 1, sy = s ? 0 : 56;   // cast.png: 위 줄 = 앉아 타이핑, 아래 줄 = 걷기 (둘 다 오른쪽 봄)
      g.save(); if (L === 'left') { g.translate(32, 0); g.scale(-1, 1); }
      g.drawImage(CA, k * 32, sy, 32, 64, 0, 0, 32, 64);
      if (s && c.pose === 'type' && Math.floor(t / 6) % 2) g.drawImage(CA, k * 32 + 22, 33, 8, 9, 22, 32, 8, 9);   // 타이핑: 손만 1px 들썩
      g.restore(); g.scale(2, 2); ofProp(g, c, 0, 0, 0, L); g.restore(); };
    const seated = OF.chars.map((c, i) => [c, i]).filter(([c]) => sit(c)), up = OF.chars.map((c, i) => [c, i]).filter(([c]) => !sit(c));
    seated.filter(([c]) => c.cd === 'down').forEach(([c, i]) => person(c, i));   // 테이블 뒤 · 소파
    on('table', 72, CUT_FH + CUT_Y + 5);
    seated.filter(([c]) => c.cd !== 'down').forEach(([c, i]) => person(c, i));
    for (let i = 0; i < n; i++) {   // 책상 · 모니터 (옆면 한 줄을 상태 색으로)
      const x = cutDesk(i), Y = CUT_Y, st = cutGlow(OF.want[i]), col = st === 'alert' && Math.floor(OF.t / 15) % 2 ? '#7a2630' : CUT_GLOW[st];
      g.drawImage(OF_IMG['cutaway/desk'], x - 7, Y - 40);
      for (let k = 0; k < 10; k++) px(x + 15, Y - 29 + k, 1, 1, st === 'work' && (k + Math.floor(OF.t / 4)) % 5 === 0 ? '#e8fbff' : col);
    }
    up.forEach(([c, i]) => person(c, i));
    { const C = OF.cat, nap = !C.cw && C.sleep, Y = C.cf * CUT_FH + CUT_Y; g.save(); clip(C.cf, C.cx); g.translate(Math.round(C.cx) - 8, nap ? Y - 32 : Y - 26); g.scale(2, 2); ofCatDraw(g, { walk: C.cw, d: C.cd }); g.restore(); }
    const sp = ofSpeaker();
    if (sp) { const i = OF.chars.indexOf(sp); g.save(); clip(sp.cf, sp.cx); g.translate(Math.round(sp.cx) + (sp.cx > CUT_W - 40 ? -26 : 8), sp.cf * CUT_FH + CUT_Y + cutHead(sit(sp), i) - 14); g.scale(2, 2); px(0, 0, 9, 6, '#fff8e7'); px(1, 6, 2, 1, '#fff8e7');
      g.fillStyle = '#1f2a44'; [1, 4, 7].forEach((d, k) => { if (Math.floor(OF.t / 8) % 4 > k) g.fillRect(d, 2, 1, 2); }); g.restore(); }
    // 4) 밤: 어둡게, 모니터 · 펜던트 불빛만 (따뜻한 밤)
    if (night) { px(0, 0, CUT_W, CUT_H, 'rgb(20 12 30 / .55)'); }
    g.save(); g.globalCompositeOperation = 'lighter';
    const glow = (x, y, r, c, a) => { const gr = g.createRadialGradient(x, y, 1, x, y, r); gr.addColorStop(0, `rgb(${c} / ${a})`); gr.addColorStop(1, `rgb(${c} / 0)`); g.fillStyle = gr; g.fillRect(x - r, y - r, 2 * r, 2 * r); };
    for (let i = 0; i < n; i++) { const st = cutGlow(OF.want[i]); if (st !== 'idle') { g.save(); clip(0, cutDesk(i)); glow(cutDesk(i) + 13, CUT_Y - 25, 22, { work: '111 211 255', alert: '255 77 94', meet: '242 181 51' }[st], night ? .45 : .18); g.restore(); } }
    if (night) [206, 336].forEach(x => glow(x, CUT_FH + 22, 44, '255 200 110', .35));
    g.restore();
    if (narrow) { const o = cv.getContext('2d'); o.setTransform(1, 0, 0, 1, 0, 0); o.imageSmoothingEnabled = false;
      CUT_FOLD.forEach(([sx, sy, sw, dx, dy, dw, b]) => { o.drawImage(b ? bare : wide, sx * OF_X, sy * OF_X, sw * OF_X, CUT_FH * OF_X, dx * OF_X, dy * OF_X, dw * OF_X, CUT_FH * OF_X);
        if (b && night) { o.fillStyle = 'rgb(20 12 30 / .55)'; o.fillRect(dx * OF_X, dy * OF_X, dw * OF_X, CUT_FH * OF_X); } }); }
    pxTags(cv, narrow ? CUT_NW : CUT_W, OF.chars.map((c, i) => { const [f, x] = narrow ? cutFold(c.cf, c.cx) : [c.cf, c.cx], o = f * CUT_FH, s = sit(c);
      return { o: o + (s ? 0 : 1), x, y: o + CUT_Y + cutHead(s, i), b: o + CUT_Y + 12, cls: !c.cw && c.alert ? 'alert' : c === sp ? 'say' : '' }; }));
  }
  const ofWH = () => OF_TD ? `width="${OF_W * OF_X}" height="${OF_H * OF_X}"` : OF_CUT ? `width="${CUT_W * OF_X}" height="${CUT_H * OF_X}"` : `width="${OF_W * OF_X}" height="${OF_H * OF_X}"`;
  const OF_TAG_S = ['애널', '트레이더', '전략가', '퀀트', '펀드', '리스크', '딜러', '리서처', 'PM'];   // 단면 + 좁은 화면 이름표
  const ofTagHtml = (i, c) => OF_CUT || OF_TD ? `<span style="--c:${c}" data-s="${OF_TAG_S[i]}"><b>${OF_TAG[i]}</b></span>` : `<span style="--c:${c}">${OF_TAG[i]}</span>`;
  const cutHtml = () => OF_CUT || OF_TD ? `<div class="cut-zone" aria-hidden="true"><span class="z0">업무 공간</span><span class="z1">${OF_TD ? '회의실' : '회의 공간'}</span><span class="z2">휴게 공간</span></div>` : '';
  const cutKey = () => OF_TD || OF_CUT ? `<p class="cut-key">모니터 빛 ${Object.entries({ work: '작업 중', idle: '대기', alert: '확인 필요', meet: '회의 중' }).map(([k, t]) => `<i style="--k:${CUT_GLOW[k]}"></i>${t}`).join(' ')}</p>${OF_TD ? tdWxHtml() : ''}` : '';
  const tdWxHtml = () => `<div class="td-wx" role="group" aria-label="창밖 날씨">${['auto', ...TD_WX].map((k, i) => `<button type="button" class="ghost" data-wx="${k}" aria-pressed="${k === tdWxMode}">${['자동(서울)', '맑음', '흐림', '비', '눈'][i]}</button>`).join('')}</div>`;
  if (OF_TD) document.addEventListener('click', e => { const b = e.target.closest('[data-wx]'); if (!b || b.dataset.wx !== 'auto' && !TD_WX.includes(b.dataset.wx)) return;
    tdWxMode = b.dataset.wx; if (tdWxMode !== 'auto') tdWx = tdWxMode; try { tdWxMode === 'auto' ? localStorage.removeItem(TD_WX_KEY) : localStorage.setItem(TD_WX_KEY, tdWx); } catch (er) {}
    if (tdWxMode === 'auto') tdWxFetch();
    document.querySelectorAll('[data-wx]').forEach(x => x.setAttribute('aria-pressed', String(x.dataset.wx === tdWxMode)));
    ['ofc', 'ofk'].forEach(id => { const cv = el(id); if (cv) delete cv.dataset.drawn; });   // 동작 줄이기에서도 한 번 다시 그림
  });
  const OF_SPEED = OF_TD ? 3 : 48 / 30;   // pixel-agents 걷기 48px/초, 30프레임
