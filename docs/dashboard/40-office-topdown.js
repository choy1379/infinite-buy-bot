  // ---- 트레이딩룸 장식: 전광판은 공개 데이터(T값·감시 종목 %)와 선물 시세 줄, 벽시계 짧은 바늘은 한국 시각
  function updateLed() {
    const box = el('led');
    if (!box || !data) return;
    const p = data.position || {}, W = data.daytradeLog && data.daytradeLog.watch, parts = [];
    if (num(p.t) !== null) parts.push(`${data.symbol} T ${num(p.t).toFixed(2)}/${data.splits}`);
    if (p.hasPosition && num(p.plRate) !== null) parts.push(`${data.symbol} ${pct(p.plRate)}`);
    ((W && W.items) || []).forEach(it => { const v = num(it.pctOver); if (it.error || v === null) return;
      parts.push(`${it.symbol} ${it.spent ? '돌파함' : v > 0 ? `사는 가격 +${v.toFixed(2)}%` : `사는 가격까지 ${(-v).toFixed(2)}%`}`); });
    const run = el('track') && el('track').firstChild;
    const items = [...(parts.length || run ? parts : ['TECL 무한매수 · 단타 트레이딩룸']).map(esc), ...(run ? [...run.children].map(c => c.innerHTML) : [])];
    const one = items.map(h => `<span class="li">${h}</span>`).join('');
    if (box.dataset.t === one) return;
    box.dataset.t = one;
    box.innerHTML = one + one;   // 두 번 이어 붙여 -50% 이동으로 끊김 없이 흐름
    box.style.setProperty('--dur', `${Math.max(12, box.offsetWidth / 2 / 35).toFixed(0)}s`);
  }
  function tickClock() {
    const d = new Date(Date.now() + 9 * 3600e3), h = el('clk-h');
    if (h) h.setAttribute('transform', `rotate(${((d.getUTCHours() % 12) * 30 + d.getUTCMinutes() / 2).toFixed(0)} 5.5 5.5)`);
  }
  setInterval(tickClock, 60000);

  // 단타 탭 위 픽셀 오피스: daytrader 스킬 담당 9명이 봇의 실제 상태에 따라 자기 자리·회의 테이블·휴게실로 걸어감 (공개본 L, 잠금 해제 v)
  // 그림은 docs/office-art/ (pixel-agents MIT, 캐릭터 원본은 JIK-A-4 Metro City CC0). 캐릭터만 바꾸려면 characters/char_0~8.png 를 같은 시트 모양으로 갈아 끼움
  const DESKS = [   // [이름, 스킬, 옷, 머리] — 색은 아래 목록 표시용
    ['차트 스캐너', 'scanner', '#e08a6a', '#2b3a6b'], ['진입 타이머', 'entry', '#7cc3db', '#d8443a'], ['청산 설계', 'exit', '#f2b533', '#2f9e44'],
    ['타임머신', 'timemachine', '#e86a2a', '#be232d'], ['예산 관리', 'budget', '#8fd18f', '#2b3a6b'], ['리스크 관리', 'risk', '#a78bfa', '#2a2636'],
    ['주문 데스크', 'broker', '#f0a35e', '#3d7bd9'], ['뉴스 감시', 'news', '#ffd39b', '#5b6f8f'], ['무한매수', 'TECL 실거래', '#5fc2b0', '#f2b533'],
  ];
  // 지도: 16px 타일 21×14 (office.png 와 같은 배치, docs/office-art/tools/layout.json). # = 못 지나감, s = 의자(도착지로만)
  // ---- 탑다운 사무실 (기본 화면). 77×45 타일 (1232×720). 그림: docs/office-art/topdown/v2/ (PixelLab, README 참고)
  const OF_TD = (q => q.get('topdown') !== '0' && !q.has('cutaway'))(new URLSearchParams(location.search));   // 기본 화면. 백업: ?cutaway=1 단면, ?cutaway=0 옛 탑다운
  const TD_DESK = [160, 336, 512].flatMap(y => [128, 336, 544].map(x => [x, y]));   // 책상 9개 왼쪽 위 px, 3열 3행
  const TD_SEAT = [0, 1, 2, 5, 4, 3, 6, 8, 7].map(k => [TD_DESK[k][0] / 16 + 4, TD_DESK[k][1] / 16 + 9, 'up']);   // 담당(OF_TAG 순) → 샘플 그림의 자리
  const TD_SCR = [[[15, 15], [63, 9], [63, 38], [15, 43]], [[77, 10], [122, 16], [122, 43], [77, 36]]];   // 책상 그림의 두 모니터 화면(테두리 안쪽) 네 모서리. 화면이 비스듬해서 네모 대신 이 모양으로 자름
  const TD_DESKS = ['analyst', 'trader', 'strategist', 'risk', 'fund', 'quant', 'dealer', 'pm', 'researcher'].map(n => 'desk-' + n);   // TD_DESK 순 책상 그림. 되돌리기: 이름을 'desk' 로
  const TD_MEET = [[51, 16, 'right'], [72, 16, 'left'], [57, 13, 'down'], [61, 13, 'down'], [66, 13, 'down'], [57, 19, 'up'], [61, 19, 'up'], [66, 19, 'up']];
  const TD_SOFA = [[54, 30, 'down'], [57, 30, 'down'], [60, 30, 'down'], [51, 38, 'down'], [67, 38, 'down']];   // 소파 3자리 + 안락의자 2
  // 가구 [그림, x, y, 앞뒤 기준 y (클수록 앞), 못 지나가는 px 상자 x0 y0 x1 y1]
  const TD_ITEMS = [
    ...TD_DESK.map(([x, y], k) => [TD_DESKS[k], x, y - (TD_DESKS[k] === 'desk-trader' ? 26 : 0), y + 128, [x, y + 48, x + 150, y + 128]]),
    ['chart', 860, 4, 0], ['board', 1082, 16, 0],
    ['table', 862, 204, 291, [862, 224, 1138, 288]], ['plant', 1140, 92, 196, [1152, 160, 1216, 192]], ['plant', 776, 92, 196, [784, 160, 848, 192]],
    ['sofa', 830, 400, 489, [830, 448, 1010, 480]], ['shelf', 1030, 310, 502, [1030, 448, 1141, 502]], ['plant', 766, 386, 490, [768, 448, 824, 480]],
    ['lowtable', 880, 545, 634, [880, 576, 1000, 634]], ['armchair', 776, 540, 594, null], ['armchair', 1030, 540, 594, null],
    ['counter', 1138, 440, 630, [1138, 528, 1232, 630]], ['cooler', 1160, 556, 717, [1152, 672, 1232, 720]],
    ['plant', 12, 110, 214, [16, 176, 80, 208]], ['plant', 14, 596, 700, [16, 656, 80, 704]], ['plant', 690, 70, 174, [704, 144, 752, 176]],
  ];
  const TD_MAP = (() => {   // 벽: 창문 벽(0~8행), 오른쪽 방 벽(0~7행·22~27행), 둘레, 칸막이 47열 (문 16~19행·32~35행). 가구 → x, 자리 → s
    const door = r => (r >= 16 && r <= 19) || (r >= 32 && r <= 35);
    const m = Array.from({ length: 45 }, (_, r) => Array.from({ length: 77 }, (_, c) => c === 0 || c === 76 || r === 44 || (c < 47 ? r < 9 : c === 47 ? !door(r) : r < 8 || (r >= 22 && r < 28)) ? '#' : '.'));
    TD_ITEMS.forEach(([, , , , b]) => { if (b) for (let r = b[1] >> 4; r <= (b[3] - 1) >> 4 && r < 45; r++) for (let c = b[0] >> 4; c <= (b[2] - 1) >> 4 && c < 77; c++) m[r][c] = 'x'; });
    [...TD_SEAT, ...TD_MEET, ...TD_SOFA].forEach(([c, r]) => { m[r][c] = 's'; });
    return m.map(r => r.join(''));
  })();
  const OF_T = 16, OF_MAP = OF_TD ? TD_MAP : [
    '#####################', '#####################', '#xxxxxxxxx..#..xxx..#', '#xxxxxxxxx.x#.sxxxs.#', '#.s..s..s...#..xxx..#', '#...........#.sxxxs.#', '#...........#.ssss..#',
    '#.xxx...xxx.........#', '#sxxxs.sxxxs...ss..x#', '#.xxx...xxx...sxxs.x#', '#sxxxs.sxxxs..sxxs..#', '#.................xx#', '#x.........x.x....xx#', '#####################'];
  const OF_W = OF_MAP[0].length * OF_T, OF_H = OF_MAP.length * OF_T;
  const OF_X = new URLSearchParams(location.search).get('sharp') === '1' ? 2 : 1;   // 샘플(?sharp=1): 캔버스 내부 2배 해상도라 카구라(32×64 원본)를 줄이지 않고 그림
  const OF_SEAT = OF_TD ? TD_SEAT : [[5, 4, 'up'], [8, 4, 'up'], [1, 8, 'right'], [1, 10, 'right'], [5, 8, 'left'], [5, 10, 'left'], [7, 8, 'right'], [11, 8, 'left'], [2, 4, 'up']];   // 담당별 자기 자리
  const OF_PC = [[2, 2, 0], [5, 2, 0], [8, 2, 0], [2, 7, 1], [2, 9, 1], [4, 7, -1], [4, 9, -1], [8, 7, 1], [8, 9, 1], [10, 7, -1], [10, 9, -1]];   // [열, 행, 0 앞 / 1 옆 / -1 옆 뒤집음]
  const OF_PC_OF = [1, 2, 3, 4, 5, 6, 7, 9, 0];   // 담당 → 자기 모니터 (OF_PC 번호)
  const OF_MEET = OF_TD ? TD_MEET : [[14, 3, 'right'], [18, 3, 'left'], [14, 5, 'right'], [18, 5, 'left'], [15, 6, 'up'], [16, 6, 'up'], [17, 6, 'up'], [14, 6, 'up']];
  // 생활 동작 자리 [열, 행, 방향, 자세, 소품]. 일이 없을 때만 씀 (봇이 안 한 업무로 보이지 않게 모니터는 꺼진 채)
  const OF_SOFA = OF_TD ? TD_SOFA : [[15, 8, 'down'], [16, 8, 'down'], [14, 9, 'right'], [17, 9, 'left'], [14, 10, 'right'], [17, 10, 'left']];
  const OF_LIFE = OF_TD ? {   // 책상 바로 뒤에는 세우지 않음 (반대로 앉은 것처럼 보임)
    coffee: [], water: [],   // 커피머신·정수기 앞은 1인 소파와 붙어 있어 세우면 끼어 보임
    sofa: OF_SOFA.map(s => [...s, 'sit']), paper: OF_SOFA.map(s => [...s, 'read']), lunch: OF_SOFA.slice(2).map(s => [...s, 'sit']),
    board: [[71, 9, 'up', 'stand']], shelf: [[67, 32, 'up', 'read']], plant: [],   // 왼쪽 위 화분 앞은 화분에 가려 안 씀
    pace: [[4, 23, 'up', 'stand'], [4, 34, 'up', 'stand']],   // 'rest'(쉬는 사람 남는 자리) 는 ofSpots 에서 자기 책상
    floor: [[45, 13, 'down', 'stand'], [45, 26, 'down', 'stand'], [45, 40, 'down', 'stand']],   // 통로: 다른 자리가 다 찼을 때만
  } : {
    coffee: [[18, 10, 'down', 'stand', 'cup']], water: [[19, 10, 'up', 'stand', 'cup']],
    sofa: OF_SOFA.map(s => [...s, 'sit']), paper: OF_SOFA.map(s => [...s, 'read', 'paper']), lunch: OF_SOFA.slice(2).map(s => [...s, 'sit', 'lunch']),
    board: [[13, 2, 'right', 'stand']], shelf: [[10, 2, 'up', 'read']], plant: [[10, 3, 'right', 'stand', 'can']],
    pace: [[2, 11, 'up', 'stand'], [4, 11, 'up', 'stand']],
    floor: [[16, 11, 'up', 'stand'], [13, 10, 'down', 'stand'], [13, 8, 'down', 'stand'], [6, 11, 'up', 'stand']],
  };
  const OF_IDLE = [['coffee', 'sofa'], ['water', 'sofa'], ['sofa', 'coffee'], ['shelf', 'sofa'], ['calc', 'water'], ['board', 'sofa'], ['sofa', 'water'], ['paper', 'sofa'], ['quiet']];   // 담당별 (DESKS 순서)
  const OF_RISK_ART = 'data:image/png;base64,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';   // 사용자가 준 리스크 관리 캐릭터 시트 (128×96, 다른 캐릭터와 같은 배치)
  const OF_KAGURA_ART = 'data:image/png;base64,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';   // 타임머신 담당 카구라 캐릭터 시트 (256×192, 칸당 32×64로 다른 캐릭터보다 선명하게 그림)
  const OF_CUT = !OF_TD && new URLSearchParams(location.search).get('cutaway') !== '0';   // 단면(옆모습) 사무실: ?cutaway=1 백업. ?cutaway=0 이면 옛 탑다운
  const OF_KAGURA_SIT = 'data:image/png;base64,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';   // muse/kagura-sitting 브랜치 시트 그대로 (앉기 프레임). 단면에서만 씀
  const OF_ART = /(^|\.)github\.io$|^localhost$|^127\./.test(location.hostname) && location.port !== '8765' ? 'docs/office-art/' : 'https://choy1379.github.io/infinite-buy-bot/docs/office-art/';
  // 사무실 상태는 시장별로 따로 (미장 = 뉴욕 시각, 국장 = 서울 시각). 그리는 함수들은 OF 를 지금 그리는 쪽으로 바꿔 끼워 씀
  const OF_IMG = {}, OF_US = { want: null, chars: null, cat: null, talk: [], ny: ["", 0, ""], ph: "", t: 0, ready: false, tz: 'America/New_York' };
  const OF_KR = { want: null, chars: null, cat: null, talk: [], ny: ["", 0, ""], ph: "", t: 0, tz: 'Asia/Seoul' };
  let OF = OF_US;
  (() => {   // 그림을 다 받으면 그리기 시작. 못 받으면 캔버스만 숨고 아래 목록은 그대로
    const names = OF_TD ? [] : ['office', 'pc_front_off', 'pc_front_on_1', 'pc_front_on_2', 'pc_front_on_3', 'pc_side', ...DESKS.map((_, i) => `characters/char_${i}`), ...(OF_CUT ? ['cutaway/wall', 'cutaway/desk', 'cutaway/furniture', 'cutaway/cast'] : [])];   // 단면 그림은 단면일 때만 받음
    let left = names.length; if (!left) OF_US.ready = true;
    names.forEach(n => { const im = new Image(); im.onload = () => { if (!--left) OF_US.ready = true; };
      im.onerror = () => { OF_US.fail = true; document.querySelectorAll('.of-scene, .of-sky').forEach(s => { s.hidden = true; }); }; im.src = n === 'characters/char_5' ? OF_RISK_ART : n === 'characters/char_3' ? (OF_CUT || OF_TD ? OF_KAGURA_SIT : OF_KAGURA_ART) : `${OF_ART}${n}.png`; OF_IMG[n] = im; });
  })();
  const ofReduce = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  // 타일 길찾기 (BFS). 의자·소파 칸은 도착지일 때만 들어감
  function ofPath(c0, r0, c1, r1, avoid) {   // avoid: 다른 사람이 서 있거나 가려는 칸 (막히면 무시하고 다시 찾음)
    const key = (c, r) => r * 99 + c, prev = new Map([[key(c0, r0), null]]), q = [[c0, r0]];
    while (q.length) {
      const [c, r] = q.shift();
      if (c === c1 && r === r1) break;
      for (const [dc, dr] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
        const nc = c + dc, nr = r + dr, ch = (OF_MAP[nr] || '')[nc], k = key(nc, nr);
        if (prev.has(k) || !ch || ch === '#' || ch === 'x' || (!(nc === c1 && nr === r1) && (ch === 's' || (avoid && avoid.has(`${nc},${nr}`))))) continue;
        prev.set(k, [c, r]); q.push([nc, nr]);
      }
    }
    if (!prev.has(key(c1, r1))) return avoid ? ofPath(c0, r0, c1, r1) : [[c1, r1]];   // 길이 없으면 순간 이동 (지도 실수 대비)
    const out = []; for (let p = [c1, r1]; p && !(p[0] === c0 && p[1] === r0); p = prev.get(key(...p))) out.unshift(p);
    return out;
  }
  // 시트: 128×96, 행 = 아래·위·오른쪽(왼쪽은 뒤집음), 열 = 걷기1-3·타이핑1-2·읽기1-2·앉기 (16×32)
  const ofSitY = c => !c.path.length && c.pose !== 'stand' && c.pose !== 'hi5' ? 6 : 0;   // 앉으면 6px 내려 그림
  function ofChar(g, c, i, at) {   // at: 단면용 {walk, d} (위치는 호출한 쪽이 옮겨 둠)
    const walk = at ? at.walk : c.path.length > 0, d = at ? at.d : walk ? c.dir : c.face, row = { down: 0, up: 1, right: 2, left: 2 }[d], pose = walk ? '' : c.pose;
    const tick = OF.t, col = walk ? [0, 1, 2, 1][Math.floor(tick / 9) % 4] : pose === 'type' ? 3 + Math.floor(tick / 18) % 2 : pose === 'read' ? 5 + Math.floor(tick / 36) % 2 : pose === 'stand' || pose === 'hi5' ? 1 : 7;
    const hop = pose === 'hi5' && Math.floor(tick / 10) % 2 ? -2 : 0;   // 체결 하이파이브: 깡충
    const x = at ? 0 : Math.round(c.x), y = (at ? 0 : Math.round(c.y) - OF_T + ofSitY(c)) + hop;
    const cs = i === 3 ? 2 : 1;   // 카구라 시트만 칸당 32×64
    g.save(); g.imageSmoothingEnabled = i === 3;
    if (d === 'left') { g.translate(x + 16, 0); g.scale(-1, 1); g.drawImage(OF_IMG[`characters/char_${i}`], col * 16 * cs, row * 32 * cs, 16 * cs, 32 * cs, 0, y, 16, 32); }
    else g.drawImage(OF_IMG[`characters/char_${i}`], col * 16 * cs, row * 32 * cs, 16 * cs, 32 * cs, x, y, 16, 32);
    g.restore();
    if (i === 7) ofHeadset(g, x, y, d);   // 뉴스 감시
    if (!walk) ofProp(g, c, x, y, hop, d);
  }
  // 뉴스 감시 담당 에어팟 맥스풍 헤드폰: 큰 타원 이어컵과 밝은 메쉬 헤드밴드, 붐 마이크 없음
  function ofHeadset(g, x, y, d) {
    const px = (dx, dy, w, h, c) => { g.fillStyle = c; g.fillRect(x + dx, y + dy, w, h); };
    const cup = (cx, side = false) => {
      px(cx + 1, 5, 2, 1, '#eef1f6'); px(cx, 6, 4, 6, '#d8dde6'); px(cx + 1, 12, 2, 1, '#c9d0dc');
      px(cx + 1, 7, 2, 4, '#8b93a5'); px(cx, 7, 1, 4, '#f7f9fc');
      if (side) { px(cx + 3, 5, 1, 1, '#aeb6c4'); px(cx + 3, 7, 1, 1, '#6f7788'); }   // 디지털 크라운
    };
    if (d === 'right' || d === 'left') {
      const L = d === 'left', mx = (dx, w) => L ? 16 - dx - w : dx;
      px(mx(5, 6), 2, 6, 2, '#eef1f6'); px(mx(4, 1), 3, 1, 3, '#c9d0dc'); px(mx(6, 4), 3, 4, 1, '#c9d0dc');
      cup(L ? 7 : 5, true);
      return;
    }
    px(4, 2, 8, 2, '#eef1f6'); px(3, 3, 1, 3, '#c9d0dc'); px(12, 3, 1, 3, '#c9d0dc'); px(5, 3, 6, 1, '#c9d0dc');
    cup(1); cup(11);
  }
  // 손에 든 소품 (작은 사각형만, 새 그림 파일 없음)
  function ofProp(g, c, x, y, hop, f) {   // f: 보는 방향 (단면은 단면 방향)
    const px = (dx, dy, w, h, col) => { g.fillStyle = col; g.fillRect(x + dx, y + dy, w, h); }, blink = n => Math.floor(OF.t / n) % 2;
    if (hop) { px(7, 0, 3, 1, '#f2b533'); px(8, -1, 1, 3, '#f2b533'); }
    if (c.prop === 'cup') { const hx = f === 'left' ? 1 : f === 'right' ? 12 : 11; px(hx, 19, 3, 3, '#fff8e7'); if (blink(15)) px(hx + 1, 16, 1, 2, 'rgb(255 255 255 / .6)'); }
    else if (c.prop === 'paper' && f !== 'up') { px(3, 16, 10, 7, '#eeeae0'); px(4, 17, 8, 1, '#5b6f8f'); px(4, 19, 5, 1, '#8e9bb1'); px(4, 21, 6, 1, '#8e9bb1'); }
    else if (c.prop === 'phone') px(f === 'left' ? 3 : 11, 10, 2, 4, '#1f2a44');
    else if (c.prop === 'calc') { const cx = f === 'left' ? -7 : f === 'right' ? 18 : 12, cy = f === 'up' ? 12 : 18;
      px(cx, cy, 5, 6, '#3a3f55'); px(cx + 1, cy + 1, 3, 1, '#8ff0a4'); px(cx + 1, cy + 3, 1, 1, '#c9cde6'); px(cx + 3, cy + 3, 1, 1, '#c9cde6'); if (blink(12)) px(cx + 2, cy + 4, 1, 1, '#f2b533'); }
    else if (c.prop === 'bag') { const bx = f === 'left' ? 13 : -2; px(bx, 22, 5, 5, '#8a5a3a'); px(bx + 1, 21, 3, 1, '#5a3a22'); }
    else if (c.prop === 'can') { const m = (dx, w) => f === 'left' ? 16 - dx - w : dx; px(m(12, 4), 18, 4, 3, '#3d7bd9'); px(m(16, 2), 17, 2, 1, '#3d7bd9'); px(m(18, 1), 18 + Math.floor(OF.t / 8) % 3, 1, 1, '#9fdcef'); }
    else if (c.prop === 'lunch') { const bx = f === 'right' ? 18 : -9; px(bx, 20, 7, 5, '#d8443a'); px(bx + 1, 21, 5, 3, '#fff8e7'); px(bx + 2, 22, 1, 1, '#2f9e44'); }
  }
  // 이름표: 캔버스 위 HTML (휴대폰에서도 읽히게). 겹치면 뒤(위쪽) 사람 것이 위로 비켜 쌓임. 확인 필요 = 빨강, 회의에서 말하는 차례 = 노랑
  const OF_TAG = ['애널리스트', '트레이더', '전략가', '퀀트', '펀드매니저', '리스크매니저', '딜러', '리서처', '포트폴리오매니저'];
  const ofSpeaker = () => OF.talk.length ? OF.chars.find(c => !c.path.length && !c.cw && c.talk >= 0 && c.talk === OF.talk[Math.floor(OF.t / 48) % OF.talk.length]) : null;
  function ofTags(cv, sp) {
    pxTags(cv, OF_W, OF.chars.map(c => ({ o: c.y, x: c.x + 8, y: c.y - OF_T + ofSitY(c) + 3, b: c.y + OF_T + 2, cls: !c.path.length && c.alert ? 'alert' : c === sp ? 'say' : '' })));
  }
  // P[i] = box.children[i] 이름표 자리 (그림 px): x 가운데, y 머리 위, b 발밑, o 앞뒤 순서. 픽셀 오피스·토론룸 같이 씀
  function pxTags(cv, W, P, side) {   // side: 위로 쌓기 전에 옆으로 비켜 봄 (탑다운)
    const box = cv.parentElement.querySelector('.of-tags'), k = cv.clientWidth / W, placed = [];
    if (!box) return;
    P.map((p, i) => [p, i]).sort((a, b) => b[0].o - a[0].o).forEach(([p, i]) => {
      const t = box.children[i], w = t.offsetWidth, h = t.offsetHeight;
      let x = Math.min(Math.max(p.x * k, w / 2), cv.clientWidth - w / 2);   // 가장자리 자리의 이름표가 잘리지 않게
      const hit = (y, xx = x) => placed.some(q => Math.abs(q.x - xx) < (q.w + w) / 2 + 1 && Math.abs(q.y - y) < h + 1);
      let y = p.y * k + (p.down ? h : 0);   // down: p.y 가 이름표 윗변, 겹치면 아래로 쌓음
      const below = p.b * k + h, nx = side && !p.up && hit(y) && [x + w / 2 + 2, x - w / 2 - 2].find(xx => xx > w / 2 && xx < cv.clientWidth - w / 2 && !hit(y, xx));   // 머리 위가 막히면 (옆,) 발밑, 그것도 막히면 위로 쌓음
      if (nx) x = nx;
      else if (p.down) while (hit(y)) y += h + 1;
      else if (!p.up && hit(y) && !hit(below) && below <= cv.clientHeight) y = below;
      else while (hit(y)) y -= h + 1;
      placed.push({ x, y, w });
      t.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) translate(-50%, -100%)`;
      t.className = p.cls;
    });
  }
  // 벽·소품: 창(뉴욕 시각 하늘), 벽시계 바늘(뉴욕 시각), 정수기, 커피머신, 스탠드
  const OF_LAMP = [[20, 36], [140, 36], [38, 114], [134, 114], [313, 191]];
  function ofDecor(g) {
    const m = OF.ny[1], h = m / 60, dark = h < 6 || h >= 20, px = (x, y, w, hh, c) => { g.fillStyle = c; g.fillRect(x, y, w, hh); };
    px(210, 9, 26, 18, '#c9cde6'); px(212, 11, 22, 14, dark ? '#141c3a' : h < 8 ? '#f2b57a' : h < 17 ? '#8fd0f0' : '#e07a5a');
    if (dark) { px(216, 14, 1, 1, '#fff8e7'); px(229, 20, 1, 1, '#fff8e7'); px(226, 13, 2, 2, '#ece6c2'); }
    px(222, 11, 2, 14, '#c9cde6'); px(212, 17, 22, 1, '#c9cde6');
    px(116, 14, 8, 5, '#ededed'); px(117, 13, 4, 1, '#ededed'); px(118, 19, 4, 1, '#ededed');
    const hand = (a, len, c) => { for (let k = 1; k <= len; k++) px(Math.round(119.5 + Math.sin(a) * k - .5), Math.round(16 - Math.cos(a) * k * .7), 1, 1, c); };
    hand(m % 60 / 60 * 2 * Math.PI, 4, '#3a3f55'); hand(m % 720 / 720 * 2 * Math.PI, 2, '#d8443a'); px(119, 16, 1, 1, '#1f2a44');
    px(307, 141, 10, 18, '#e6ecf2'); px(307, 157, 10, 2, '#8e9bb1'); px(308, 132, 8, 9, '#7cc3db'); px(309, 133, 2, 6, '#b8e4f2'); px(309, 147, 2, 2, '#3d7bd9'); px(313, 147, 2, 2, '#d8443a');
    px(290, 177, 11, 14, '#3a3f55'); px(290, 176, 11, 2, '#5b6f8f'); px(292, 179, 7, 3, '#1f2a44'); px(299, 180, 1, 1, '#8fd18f'); px(294, 186, 3, 3, '#fff8e7');
    OF_LAMP.forEach(([x, y]) => { px(x - 2, y - 6, 5, 3, '#f2b533'); px(x, y - 3, 1, 3, '#3a3f55'); px(x - 1, y, 3, 1, '#3a3f55'); });
  }
  // 창밖 도시: pixtuoid(MIT, github.com/pixtuoid/pixtuoid)의 통창 야경을 참고한 자체 그림. 건물은 사무실마다 고정 난수, 하늘·불 켜진 창은 그 사무실 시각
  const OF_SKY_H = 40;
  function ofSky(cv) {
    if (!cv || cv.dataset.m === String(OF.ny[1])) return;
    cv.dataset.m = OF.ny[1];
    const OF_W = cv.width / OF_X, OF_SKY_H = cv.height / OF_X;   // 단면은 더 넓고 높은 캔버스
    const h = OF.ny[1] / 60, night = h < 6 || h >= 19, g = cv.getContext('2d'), px = (x, y, w, hh, c) => { g.fillStyle = c; g.fillRect(x, y, w, hh); };
    let s = cv.id === 'skyk' ? 7 : 3; const rnd = () => (s = s * 16807 % 2147483647) / 2147483647;
    g.setTransform(OF_X, 0, 0, OF_X, 0, 0);
    const [top, low] = night ? ['#0b1030', '#26285a'] : h < 8 ? ['#f2b57a', '#f7d9a8'] : h < 17 ? ['#6fb6e8', '#c4e6f7'] : ['#c9604a', '#f2b57a'];
    const gr = g.createLinearGradient(0, 0, 0, OF_SKY_H); gr.addColorStop(0, top); gr.addColorStop(1, low); g.fillStyle = gr; g.fillRect(0, 0, OF_W, OF_SKY_H);
    const lit = night ? (h >= 19 ? .45 : .15) : .12;   // 늦은 밤일수록 불 꺼진 창이 많음
    for (let x = 0; x < OF_W;) {
      const w = 10 + rnd() * 18 | 0, y0 = 8 + rnd() * 24 | 0;
      px(x, y0, w - 1, OF_SKY_H - y0, night ? '#151a36' : '#5b6f8f'); if (rnd() < .3) px(x + (w >> 1) - 1, y0 - 4, 1, 4, night ? '#151a36' : '#5b6f8f');
      for (let y = y0 + 2; y < OF_SKY_H - 1; y += 3) for (let k = x + 2; k < x + w - 3; k += 3) if (rnd() < lit) px(k, y, 1, 1, night ? '#ffd27a' : '#a9bdd6');
      x += w;
    }
    if (night) { for (let i = 0; i < 16; i++) { const x = rnd() * OF_W | 0, y = rnd() * 14 | 0; const [r, gg] = g.getImageData(x * OF_X, y * OF_X, 1, 1).data; if (!(r === 21 && gg === 26) && r < 200) px(x, y, 1, 1, '#fff8e7'); } px(262, 5, 5, 5, '#ece6c2'); px(262, 5, 2, 2, '#fff8e7'); }   // 별·달은 건물 다음 (건물 난수 순서가 낮·밤 같게), 별은 하늘에만
    for (let x = 0; x <= OF_W; x += 48) px(x - 1, 0, 2, OF_SKY_H, '#2a2f45');   // 창틀 세로살
    if (!cv.dataset.cut) px(OF_T * 12, 0, OF_T, OF_SKY_H, '#2a2f45');   // 두 방 사이 벽
  }
  function ofNight(g) {   // 밤: 어둡게 하고 스탠드 불빛만
    g.fillStyle = 'rgb(20 12 30 / .55)'; g.fillRect(0, 0, OF_W, OF_H);   // 조금 따뜻한 밤
    g.save(); g.globalCompositeOperation = 'lighter';
    OF_LAMP.forEach(([x, y]) => { const r = g.createRadialGradient(x, y - 4, 1, x, y - 4, 30); r.addColorStop(0, 'rgb(255 200 110 / .45)'); r.addColorStop(1, 'rgb(255 200 110 / 0)'); g.fillStyle = r; g.fillRect(x - 30, y - 34, 60, 60); });
    g.restore(); g.fillStyle = '#ffe08a'; OF_LAMP.forEach(([x, y]) => g.fillRect(x - 2, y - 6, 5, 3));
  }
  // 고양이: 가끔 빈 칸으로 걸어가거나 빈 소파에서 잠. 사람이 있거나 가려는 칸은 피함
  const OF_CAT = OF_TD ? [...OF_SOFA, [45, 20], [6, 40], [50, 42], [60, 42], [20, 20], [45, 40]] : [...OF_SOFA, [13, 9], [6, 11], [16, 11], [12, 12], [3, 12], [9, 11]];
  function ofCat(init) {
    const C = OF.cat || (OF.cat = { x: 0, y: 0, path: [], dir: 'right', until: 0 });
    if (!init && (C.path.length || OF.t < C.until)) return;
    const used = new Set(OF.chars.flatMap(o => [o.goal.join(), [Math.round(o.x / OF_T), Math.round(o.y / OF_T)].join()]));
    const free = OF_CAT.filter(([c, r]) => !used.has(`${c},${r}`) && !(C.goal && C.goal.join() === `${c},${r}`)), sofa = free.filter(s => s.length > 2);
    const [c, r] = (init || Math.random() < .5) && sofa.length ? sofa[init ? 0 : Math.floor(Math.random() * sofa.length)] : free[Math.floor(Math.random() * free.length)] || C.goal || [3, 12];
    C.goal = [c, r]; C.sleep = OF_SOFA.some(s => s[0] === c && s[1] === r);
    if (init) [C.x, C.y] = [c * OF_T, r * OF_T]; else C.path = ofPath(Math.round(C.x / OF_T), Math.round(C.y / OF_T), c, r, used);
    C.until = OF.t + 450 + Math.random() * 600;   // 15~35초마다
  }
  function ofCatDraw(g, at) {   // at: 단면용 {walk, d}, 위치는 호출한 쪽이 옮겨 둠
    const C = OF.cat, walk = at ? at.walk : C.path.length > 0, nap = !walk && C.sleep, x = at ? 0 : Math.round(C.x) + 4, y = at ? 0 : Math.round(C.y) + (nap ? 0 : 8), o = '#e8a25a', d = '#b8692e';
    const px = (dx, dy, w, h, c) => { g.fillStyle = c; g.fillRect(x + dx, y + dy, w, h); };
    if (nap) { px(0, 3, 8, 3, o); px(1, 2, 6, 1, o); px(5, 1, 3, 3, o); px(5, 0, 1, 1, o); px(7, 0, 1, 1, o); px(2, 3, 1, 3, d); px(4, 3, 1, 2, d); px(0, 5, 3, 1, d);
      if (Math.floor(OF.t / 30) % 2) px(9, -3, 2, 1, '#fff8e7'); return; }
    const L = (at ? at.d : C.dir) === 'left', step = walk && Math.floor(OF.t / 6) % 2;
    px(0, 2, 7, 3, o); px(L ? -2 : 6, 0, 3, 3, o); px(L ? -2 : 8, -1, 1, 1, o); px(L ? 0 : 6, -1, 1, 1, o); px(L ? 7 : -1, -1, 1, 3, d);
    px(step ? 1 : 0, 5, 1, 2, d); px(step ? 5 : 6, 5, 1, 2, d);
  }
  function ofDraw(cv) {
    const g = cv.getContext('2d'), on = OF.want.map(w => w.at === 'desk' || w.lit);
    g.setTransform(OF_X, 0, 0, OF_X, 0, 0);
    g.imageSmoothingEnabled = false;
    g.drawImage(OF_IMG.office, 0, 0); ofDecor(g);
    OF_PC.forEach(([c, r, side], k) => { const who = OF_PC_OF.indexOf(k), lit = who >= 0 && on[who];
      const im = side ? OF_IMG.pc_side : OF_IMG[lit ? `pc_front_on_${1 + Math.floor(OF.t / 8) % 3}` : 'pc_front_off'];
      g.save(); if (side < 0) { g.translate(c * OF_T * 2 + 16, 0); g.scale(-1, 1); } g.drawImage(im, c * OF_T, r * OF_T); g.restore(); });
    [...OF.chars.map((c, i) => [c.y, () => ofChar(g, c, i)]), [OF.cat.y - 1, () => ofCatDraw(g)]].sort((a, b) => a[0] - b[0]).forEach(([, f]) => f());
    const sp = ofSpeaker();
    if (sp) { const x = Math.round(sp.x) + 13, y = Math.round(sp.y) - OF_T + 4; g.fillStyle = '#fff8e7'; g.fillRect(x, y, 9, 6); g.fillRect(x + 1, y + 6, 2, 1);
      g.fillStyle = '#1f2a44'; [1, 4, 7].forEach((d, k) => { if (Math.floor(OF.t / 8) % 4 > k) g.fillRect(x + d, y + 2, 1, 2); }); }
    if (OF.ph === 'night') ofNight(g);
    ofTags(cv, sp);
  }
  // ---- 탑다운 그리기 (?topdown=1). 캐릭터 시트: 192px 칸 6×6, 발 = (96, 178). 행 0~3 걷기 아래·위·오·왼, 4 타이핑 5프레임, 5 = 앉기 아래·위·오·왼, 소파, 서 있기
  const TD_CAST = ['analyst', 'trader-owner', 'strategist', 'quant', 'fund', 'risk-rm', 'dealer', 'agent-girl', 'pm'];   // OF_TAG 순서
  const TD_WIN = [16, 8, 720, 124];   // 창 [x, y, 폭, 높이]
  const TD_WX = ['clear', 'cloud', 'rain', 'snow'], TD_WX_KEY = 'ibb-office-weather';
  // 창밖 날씨: 기본 '자동' = 서울 실제 날씨 (Open-Meteo, 좌표만 보냄, 20분마다). 버튼으로 고르면 그 값이 우선, '자동(서울)'으로 되돌림. 못 받으면 맑음
  let tdWxMode = (() => { try { const v = localStorage.getItem(TD_WX_KEY); return TD_WX.includes(v) ? v : 'auto'; } catch (e) { return 'auto'; } })(), tdWx = tdWxMode === 'auto' ? 'clear' : tdWxMode;
  const tdWxFromCode = c => c >= 71 && c <= 77 || c === 85 || c === 86 ? 'snow' : c >= 51 && c <= 67 || c >= 80 && c <= 82 || c >= 95 ? 'rain' : c >= 2 ? 'cloud' : 'clear';   // WMO weather_code. 안개·천둥은 흐림·비 효과로
  function tdWxFetch() {
    if (document.hidden || tdWxMode !== 'auto') return;
    fetch('https://api.open-meteo.com/v1/forecast?latitude=37.57&longitude=126.98&current=weather_code', { cache: 'no-store' }).then(r => r.json()).then(j => {
      const c = j && j.current && j.current.weather_code; if (typeof c !== 'number' || tdWxMode !== 'auto') return;
      const k = tdWxFromCode(c); if (k !== tdWx) { tdWx = k; ['ofc', 'ofk'].forEach(id => { const cv = el(id); if (cv) delete cv.dataset.drawn; }); }
    }).catch(() => {});
  }
  if (OF_TD) { tdWxFetch(); setInterval(tdWxFetch, 20 * 60 * 1000); }
  const TD_NEW_ANALYST = new URLSearchParams(location.search).get('analyst') !== 'old';   // 기본 = 새 애널리스트(2026-12-20 사용자 결정). 예전 시트: ?analyst=old
  let TD_IM = null, TD_OK = false, TD_BG = null;
  function tdLoad() {
    TD_IM = {};
    const names = [...TD_CAST, ...TD_DESKS, 'chair', 'chair-s', 'chair-e', 'chair-w', 'table', 'sofa', 'lowtable', 'chart', 'shelf', 'cooler', 'counter', 'armchair', 'board', 'plant'];
    let left = names.length;
    names.forEach(n => { const im = TD_IM[n] = new Image();
      if (TD_CAST.includes(n)) im.crossOrigin = 'anonymous';   // moonz 는 그림을 github.io 에서 받음(허용 헤더 *): 게임할 때 손 픽셀을 읽으려고
      im.onload = () => { if (!--left) { TD_OK = true; ['ofc', 'ofk'].forEach(id => { const cv = el(id); if (cv) delete cv.dataset.drawn; }); } };
      im.onerror = () => document.querySelectorAll('.of-scene').forEach(s => { s.hidden = true; if (!s.nextElementSibling || !s.nextElementSibling.classList.contains('of-fail')) s.insertAdjacentHTML('afterend', '<p class="of-fail muted" style="margin:6px 0">그림을 못 불러왔어요 (아래 목록은 그대로 보여요)</p>'); });
      im.src = `${OF_ART}topdown/v2/${n === 'analyst' && TD_NEW_ANALYST ? 'analyst-new' : n}.png`; });   // 새 애널리스트 시트 = 나노바나나 시안 기반 (analyst.png 는 예전 것)
  }
  function tdBg() {   // 바닥·벽·러그 (안 바뀌는 것만 한 번 그려 둠)
    const cv = TD_BG = document.createElement('canvas'), g = cv.getContext('2d'), px = (x, y, w, h, c) => { g.fillStyle = c; g.fillRect(x, y, w, h); };
    const W = 1232, H = 720; cv.width = W; cv.height = H;   // 토론룸도 쓰므로 백업 화면(OF_W 가 다름)에서도 탑다운 크기
    for (let y = 0, k = 0; y < H; y += 20, k++) for (let x = -(k * 61 % 128), j = 0; x < W; x += 128, j++) { px(x, y, 126, 18, ['#9a5c2b', '#8f5327', '#a2632f'][(k * 7 + j * 13 + (k * j & 5)) % 3]); px(x + 126, y, 2, 18, '#6e3d1c'); px(x, y + 18, 128, 2, '#6e3d1c'); }   // 나무 판자: 줄마다 이음새 어긋남
    const rug = (x, y, w, h) => { px(x, y, w, h, '#8f2a30'); px(x + 6, y + 6, w - 12, h - 12, '#b23a3e'); px(x + 12, y + 12, w - 24, 3, '#e0b25a'); px(x + 12, y + h - 15, w - 24, 3, '#e0b25a'); px(x + 12, y + 12, 3, h - 24, '#e0b25a'); px(x + w - 15, y + 12, 3, h - 24, '#e0b25a'); };
    rug(800, 172, 396, 172); rug(836, 512, 214, 160);
    const wall = (x, y, w, h) => { px(x, y, w, h, '#e6d5b0'); px(x, y, w, 8, '#3b2a22'); px(x, y + h - 14, w, 14, '#6e4527'); px(x, y + h - 14, w, 3, '#8a5a34'); };
    wall(768, 0, 464, 128); wall(768, 352, 464, 96);
    px(0, 0, 752, 144, '#3b2a22'); px(0, 136, 752, 8, '#6e4527');   // 창문 벽
    px(752, 0, 16, 256, '#3b2a22'); px(752, 320, 16, 192, '#3b2a22'); px(752, 576, 16, 144, '#3b2a22');   // 칸막이 (문 두 곳)
    px(0, 0, 10, H, '#2c1e18'); px(W - 8, 0, 8, H, '#2c1e18'); px(0, H - 10, W, 10, '#2c1e18');
  }
  function tdWindow(g) {   // 하늘·도시는 반 크기로 그려 2배로. 비·눈은 창 안에서만 (clip)
    const [X, Y, W, H] = TD_WIN, t = OF.t, px = (x, y, w, h, c) => { g.fillStyle = c; g.fillRect(x, y, w, h); };
    g.save(); g.beginPath(); g.rect(X, Y, W, H); g.clip();
    if (OF.sky) g.drawImage(OF.sky, X, Y, W, H);
    if (tdWx !== 'clear') {
      g.translate(X, Y); g.scale(2, 2);
      const w = W / 2, h = H / 2;
      px(0, 0, w, h, (OF.ny[1] < 360 || OF.ny[1] >= 1140 ? { cloud: 'rgb(48 52 76 / .42)', rain: 'rgb(20 25 42 / .45)', snow: 'rgb(96 106 140 / .28)' } : { cloud: 'rgb(110 116 132 / .5)', rain: 'rgb(36 42 58 / .6)', snow: 'rgb(205 212 226 / .4)' })[tdWx]);
      g.fillStyle = tdWx === 'rain' ? '#4a5064' : tdWx === 'snow' ? '#dfe3ec' : '#9aa1b2';
      for (let k = 0; k < 6; k++) { const cx = ((k * 73 + t * .1) % (w + 80)) - 40, cy = 6 + (k * 7) % 14; g.beginPath(); g.ellipse(cx, cy, 26, 7, 0, 0, 7); g.ellipse(cx + 14, cy - 4, 14, 6, 0, 0, 7); g.fill(); }
      if (tdWx === 'rain') for (let k = 0; k < 90; k++) { const x = (k * 67) % w, y = (k * 29 + t * 3) % h; px(x - (y >> 3), y, 1, 4, 'rgb(170 195 235 / .75)'); }
      if (tdWx === 'snow') { for (let k = 0; k < 70; k++) { const x = (k * 83 + Math.sin((t + k * 20) / 30) * 4) % w, y = (k * 31 + t * .4) % h; px(x, y, k % 3 ? 1 : 2, k % 3 ? 1 : 2, '#fff'); } px(0, h - 2, w, 2, '#f2f4f8'); }
    }
    g.restore();
    for (let k = 1; k < 5; k++) px(X + k * W / 5 - 3, Y, 6, H, '#3b2a22');   // 창살
    px(X, Y + 38, W, 4, '#3b2a22');
  }
  // 창밖 스카이라인: PixelLab 낮·밤 두 장 (720×128, 위 4px 는 창 높이에 맞춰 버림). 새벽·노을은 낮 그림에 색을 곱함. 못 받으면 ofSky 그림.
  // 다른 주소(8765)에서는 그림이 cross-origin 이라 이 캔버스에 getImageData 를 쓰면 안 됨
  let TD_SKY = null;
  function tdSky(cv) {
    if (!TD_SKY) TD_SKY = ['day', 'night'].map(n => { const im = new Image();
      im.onload = () => { [OF_US, OF_KR].forEach(S => { if (S.sky) delete S.sky.dataset.m; }); ['ofc', 'ofk'].forEach(id => { const c = el(id); if (c) delete c.dataset.drawn; }); };
      im.src = `${OF_ART}topdown/v2/skyline-${n}.png`; return im; });
    const h = OF.ny[1] / 60, night = h < 6 || h >= 19, im = TD_SKY[+night];
    if (!im.naturalWidth) return TD_SKY.some(x => x.naturalWidth) ? undefined : ofSky(cv);   // 한 장이라도 그렸으면 캔버스가 cross-origin 이라 ofSky 금지
    if (cv.dataset.m === String(OF.ny[1])) return;
    cv.dataset.m = OF.ny[1];
    const g = cv.getContext('2d'), W = TD_WIN[2], H = TD_WIN[3], kr = cv.id === 'skyk';
    g.setTransform(OF_X, 0, 0, OF_X, 0, 0); g.imageSmoothingEnabled = false;
    g.save(); if (kr) { g.translate(W, 0); g.scale(-1, 1); }   // 국장 방은 좌우를 뒤집어 다른 도시처럼
    g.drawImage(im, 0, 128 - H, W, H, 0, 0, W, H); g.restore();
    const tint = night ? '' : h < 8 ? 'rgb(255 196 176)' : h < 17 ? '' : 'rgb(240 150 140)';
    if (tint) { g.globalCompositeOperation = 'multiply'; g.fillStyle = tint; g.fillRect(0, 0, W, H); g.globalCompositeOperation = 'source-over'; }
  }
  // 자세: 걷기, 서 있기, 앉기 = 자리 종류 (책상 = 타이핑, 회의 테이블, 소파·안락의자)
  const tdAt = (c, L) => L.some(([a, b]) => c.goal && c.goal[0] === a && c.goal[1] === b);
  const tdPose = c => c.path.length ? 'walk' : c.pose === 'stand' || c.pose === 'hi5' ? 'stand' : tdAt(c, OF_SOFA) ? 'sofa' : tdAt(c, OF_MEET) ? 'meet' : tdAt(c, OF_SEAT) ? 'type' : 'stand';
  // 앉은 그림을 방석에 맞추는 px [x, y]: 소파 / 안락의자 왼·오 (두 안락의자는 같은 그림). 그리기와 이름표가 같이 씀
  const tdOff = (c, pose) => pose !== 'sofa' ? [0, 0] : c.goal[1] === 38 ? [c.goal[0] < 60 ? 1 : -1, 25] : [0, 12];
  const TD_ROW = { down: 0, up: 1, right: 2, left: 3 };
  function tdCell(c, pose) {   // [열, 행]
    if (pose === 'walk') return [Math.floor(OF.t / 4) % 6, TD_ROW[c.dir] || 0];
    if (pose === 'type') return [c.pose === 'type' ? Math.floor(OF.t / 8) % 5 : 0, 4];
    if (pose === 'meet') return [TD_ROW[c.face] || 0, 5];
    if (pose === 'sofa') return [4, 5];
    return c.face === 'down' || !(c.face in TD_ROW) ? [5, 5] : [0, TD_ROW[c.face]];
  }
  // 소파에 앉은 사람 손에 소품 (사람마다 책·커피·핸드폰 중 하나). (x, y) = 무릎 가운데
  function tdSofaProp(g, i, x, y) {
    const px = (dx, dy, w, h, c) => { g.fillStyle = c; g.fillRect(x + dx, y + dy, w, h); }, t = OF.t + i * 97;
    const kind = ['book', 'cup', 'phone'][i % 3];
    if (kind === 'book') {   // 펼친 책, 가끔 책장 넘김
      px(-9, -3, 18, 10, '#5a3a22'); px(-8, -3, 7, 8, '#f3ead6'); px(1, -3, 7, 8, '#f3ead6'); px(0, -3, 1, 9, '#8a6a4a');
      for (let k = 0; k < 3; k++) { px(-7, -1 + k * 2, 5, 1, '#b9ad98'); px(2, -1 + k * 2, 5, 1, '#b9ad98'); }
      if (t % 300 < 20) px(1 - Math.floor((t % 300) / 3), -4, 3, 8, '#fffaf0');
    } else if (kind === 'cup') {   // 머그잔: 가끔 입으로 들어 올림, 김
      const up = t % 360 < 70 ? -16 : 0;
      px(-3, -5 + up, 7, 8, '#f2f2f2'); px(-3, -5 + up, 7, 2, '#6b4226'); px(4, -3 + up, 2, 4, '#d8d8d8');
      if (Math.floor(t / 20) % 2) px(-1, -9 + up, 1, 2, 'rgb(255 255 255 / .5)'); else px(1, -10 + up, 1, 2, 'rgb(255 255 255 / .5)');
    } else {   // 핸드폰: 화면 불빛, 엄지 톡톡
      px(-3, -8, 7, 11, '#1b1d24'); px(-2, -7, 5, 8, Math.floor(t / 45) % 3 ? '#7fc4ff' : '#a6e3a1');
      if (Math.floor(t / 10) % 2) px(0, -3, 2, 2, '#e8b896');
    }
  }
  // 쉬는 사람 모니터의 작은 게임 화면 (v: 0 점프 게임 · 1 블록 쌓기 · 2 자동차 경주). 봇 데이터와 무관한 장식
  function tdGame(g, x, y, w, h, v, t) {
    const px = (dx, dy, pw, ph, c) => { g.fillStyle = c; g.fillRect(x + dx, y + dy, pw, ph); };
    g.save(); g.beginPath(); g.rect(x, y, w, h); g.clip();
    if (v === 0) {
      px(0, 0, w, h, '#5c94fc'); px(0, h - 5, w, 5, '#3aa83a'); px(0, h - 5, w, 1, '#7ad27a');
      const s = Math.floor(t / 3) % 24;
      for (let k = -1; k < w / 24 + 1; k++) { px(k * 24 - s + 6, h - 14, 6, 9, '#2f8f2f'); px(k * 24 - s + 16, 5, 6, 2, '#fff'); px(k * 24 - s + 12, h - 19, 3, 3, Math.floor(t / 10) % 2 ? '#ffd23f' : '#e0a800'); }
      const j = Math.abs(Math.sin(t / 14)) * 10; px(8, h - 11 - j, 5, 6, '#e23c3c'); px(9, h - 12 - j, 3, 2, '#f4c08a');
    } else if (v === 1) {
      px(0, 0, w, h, '#14121f'); const cw = 4, cols = Math.floor(w / cw), C = ['#ff5a5a', '#ffd23f', '#58d68d', '#5dade2', '#bb8fce'];
      for (let r = 0; r < 3; r++) for (let c = 0; c < cols; c++) if ((c * 7 + r * 3) % 5) px(c * cw, h - (r + 1) * cw, cw - 1, cw - 1, C[(c + r) % 5]);
      const fy = (Math.floor(t / 12) % Math.max(1, Math.floor(h / cw) - 3)) * cw, fc = Math.floor(t / 150) % cols;
      [[0, 0], [1, 0], [1, 1], [2, 1]].forEach(([a, b]) => px((fc + a) % cols * cw, fy + b * cw, cw - 1, cw - 1, C[Math.floor(t / 150) % 5]));
    } else {
      px(0, 0, w, h, '#3b7d3b'); px(6, 0, w - 12, h, '#555'); px(6, 0, 1, h, '#ddd'); px(w - 7, 0, 1, h, '#ddd');
      const s = Math.floor(t / 2) % 8; for (let r = -8; r < h; r += 8) px((w >> 1) - 1, r + s, 2, 4, '#f5f5f5');
      const cx = (w >> 1) - 3 + Math.round(Math.sin(t / 30) * (w / 5)); px(cx, h - 10, 6, 8, '#e23c3c'); px(cx + 1, h - 8, 4, 2, '#9ad');
      px((w >> 1) + 4 - Math.round(Math.sin(t / 40) * (w / 6)), ((t >> 1) % (h + 20)) - 10, 6, 8, '#3c7de2');
    }
    g.restore();
  }
  // 책상에서 게임하는 사람: 타이핑 그림 첫 장(행 4·열 0)을 몸(손 뺀 것)과 왼손·오른손으로 나눠 두고, 손만 1px 번갈아 들썩 + 가끔 몸을 1px 앞으로 숙임.
  // 손 = 몸 바깥쪽(x<86, x>106) 100~132행의 살색 + 둘레 1px. 손이 안 보이는 그림은 false → 평소처럼 그림
  const TD_GAMER = [];
  function tdGamer(g, i, x, y) {
    const im = TD_IM[TD_CAST[i]];
    if (!TD_GAMER[i]) {
      if (!im.complete || !im.naturalWidth) return false;
      const mk = () => Object.assign(document.createElement('canvas'), { width: 192, height: 192 }), base = mk(), b = base.getContext('2d');
      b.drawImage(im, 0, 768, 192, 192, 0, 0, 192, 192);
      let d; try { d = b.getImageData(0, 0, 192, 192); } catch { TD_GAMER[i] = { base }; }   // 그림이 다른 주소(moonz → github.io)면 픽셀을 못 읽음 → 손 없이 몸만 고정
      if (!d) return tdGamer(g, i, x, y);
      const P = d.data, skin = new Uint8Array(192 * 192), hand = new Uint8Array(192 * 192);
      for (let yy = 100; yy < 132; yy++) for (let xx = 0; xx < 192; xx++) { const o = (yy * 192 + xx) * 4, [r, gg, bb, a] = [P[o], P[o + 1], P[o + 2], P[o + 3]];
        if ((xx < 86 || xx > 106) && a > 200 && r > 170 && gg > 110 && gg < 215 && bb > 60 && bb < 175 && r > gg && gg > bb) skin[yy * 192 + xx] = 1; }
      for (let k = 0; k < skin.length; k++) if (skin[k]) for (let v = -1; v <= 1; v++) for (let u = -1; u <= 1; u++) { const q = k + v * 192 + u; if (q >= 0 && q < hand.length && P[q * 4 + 3] > 0) hand[q] = 1; }
      const part = left => { const c = mk(), cx = c.getContext('2d'), out = cx.createImageData(192, 192);
        for (let k = 0; k < hand.length; k++) if (hand[k] && (k % 192 < 96) === left) for (let n = 0; n < 4; n++) out.data[k * 4 + n] = P[k * 4 + n];
        cx.putImageData(out, 0, 0); return c; };
      const L = part(true), R = part(false);
      for (let k = 0; k < hand.length; k++) if (hand[k]) P[k * 4 + 3] = 0;
      b.putImageData(d, 0, 0);
      TD_GAMER[i] = hand.some(Boolean) ? { base, L, R } : 'no';
    }
    const s = TD_GAMER[i]; if (s === 'no') return false;
    const lean = (OF.t + i * 37) % 160 < 24 ? -1 : 0, tap = Math.floor(OF.t / 3 + i) % 2;   // 숙임: 약 5초에 한 번 0.8초
    g.drawImage(s.base, x, y + lean); if (s.L) { g.drawImage(s.L, x, y + lean - tap); g.drawImage(s.R, x, y + lean - 1 + tap); }
    return true;
  }
  // 일하는 사람 모니터의 움직이는 차트: 몇 초마다 캔들 한 칸씩 왼쪽으로 흐르고 마지막 캔들·가격선이 출렁임. 실제 시세 아님(장식)
  function tdChart(g, x, y, w, h, s, t, alert) {
    const px = (dx, dy, pw, ph, c) => { g.fillStyle = c; g.fillRect(x + dx, y + dy, pw, ph); };
    const P = n => h * (.5 + Math.sin(n * .37 + s * 1.7) * .22 + Math.sin(n * 1.31 + s) * .1 + Math.sin(n * .11 + s * .5) * .1);
    const step = Math.floor(t / 90) + s * 7, cols = Math.ceil(w / 4) + 1, live = Math.sin(t / 9 + s) * 2;
    px(0, 0, w, h, alert ? '#2a0f18' : '#0b1a2e');
    for (let r = 6; r < h; r += 8) px(0, r, w, 1, '#13284a');
    for (let c = 0; c < cols; c++) { const n = step - cols + c + 1, o = P(n - 1), cl = P(n) + (c === cols - 1 ? live : 0), up = cl < o;
      const top = Math.round(Math.min(o, cl)), bot = Math.round(Math.max(o, cl));
      px(c * 4 + 1, top - 2, 1, bot - top + 4, '#5a7090'); px(c * 4, top, 3, Math.max(1, bot - top), up ? '#4ee08a' : '#ff5a6a'); }
    const last = Math.round(P(step) + live); for (let a = 0; a < w; a += 4) px(a, last, 2, 1, '#ffd23f');
  }
  // 벽 TV (그림 chart.png 의 화면 안쪽만 덮어 그림): 캔들 차트가 흐르고, 원그래프·막대는 가끔 조금씩 변함. 실제 시세·금액 아님(장식)
  function tdTv(g, x, y, t) {
    const px = (dx, dy, w, h, c) => { g.fillStyle = c; g.fillRect(x + dx, y + dy, w, h); };
    g.save(); g.beginPath(); g.rect(x + 20, y + 17, 98, 52); g.clip(); tdChart(g, x + 20, y + 17, 98, 52, 40, t, false); g.restore();   // 차트 칸 (그림의 테두리 안쪽)
    px(128, 19, 34, 34, '#04152b');   // 원그래프: 조각 크기가 천천히 변함
    const a = .27 + .04 * Math.sin(t / 170), b = a + .16 + .03 * Math.sin(t / 230 + 1), q = Math.PI * 2, o = -Math.PI / 2;
    [[0, a, '#d19a3a'], [a, b, '#a89f8a'], [b, 1, '#5aa6c4']].forEach(([f, e, c]) => { g.fillStyle = c; g.beginPath(); g.moveTo(x + 145, y + 36); g.arc(x + 145, y + 36, 15, o + f * q, o + e * q); g.fill(); });
    px(127, 56, 31, 27, '#04152b');   // 아래 막대 여섯 줄: 색 막대 길이만 가끔 변함
    ['#e0503f', '#d9a03a', '#4ee08a', '#d9a03a', '#4ee08a', '#5aa6c4'].forEach((c, k) => { px(128, 58 + k * 4, 30, 2, '#2c4a66'); px(128, 58 + k * 4, 8 + Math.round(10 + 9 * Math.sin(t / 150 + k * 2.1)), 2, c); });
  }
  function tdDraw(cv) {
    if (!TD_IM) tdLoad();
    if (!TD_OK) return;
    const g = cv.getContext('2d'), I = TD_IM;
    g.setTransform(OF_X, 0, 0, OF_X, 0, 0); g.imageSmoothingEnabled = false;
    if (!TD_BG) tdBg();
    g.drawImage(TD_BG, 0, 0);
    tdWindow(g);
    const poses = OF.chars.map(tdPose), taken = OF.chars.flatMap((c, i) => ['type', 'meet'].includes(poses[i]) ? [c.goal.join()] : []), list = [];
    TD_ITEMS.forEach(([s, x, y, key]) => list.push([key, () => { g.drawImage(I[s], x, y); if (s === 'chart') tdTv(g, x, y, OF.t); }]));
    OF_SEAT.forEach(([c, r], i) => {
      const [dx, dy] = [c * 16 - 64, r * 16 - 144], glow = cutGlow(OF.want[i]);   // 모니터 = 봇 상태 (단면과 같은 표). 일하지 않으면 화면이 어두움
      const ch = OF.chars[i], play = OF.want[i]?.at === 'life' && ch && !ch.path.length && tdAt(ch, [OF_SEAT[i]]);   // 쉬는 시간에 자기 책상에 앉음 → 게임 화면
      list.push([dy + 128.1, () => { [...TD_SCR, ...(TD_DESKS[TD_DESK.findIndex(d => d[0] === dx && d[1] === dy)] === 'desk-trader' ? [[[57, -22], [94, -22], [94, 2], [57, 2]]] : [])].forEach((q, k) => {
        const p = q.map(([a, b]) => [dx + a, dy + b]), up = n => p.map(([a, b], j) => [a, j > 1 ? b - n : b]);   // 아래 3px 는 상태 줄
        const clip = pts => { g.beginPath(); pts.forEach(([a, b]) => g.lineTo(a, b)); g.closePath(); };
        { g.save(); clip(up(3)); g.clip();
          const xs = p.map(v => v[0]), ys = p.map(v => v[1]), x0 = Math.min(...xs), y0 = Math.min(...ys), bw = Math.max(...xs) - x0, bh = Math.max(...ys) - y0;
          if (play) tdGame(g, x0, y0, bw, bh, (i + k) % 3, OF.t + i * 53);
          else if (glow === 'idle' || glow === 'off') { g.fillStyle = 'rgb(8 10 18 / .78)'; g.fill(); }
          else tdChart(g, x0, y0, bw, bh, i * 3 + k, OF.t, glow === 'alert');   // 일하는 중 → 캔들이 흘러가는 차트
          g.restore(); }
        clip([up(3)[3], up(3)[2], p[2], p[3]]); g.fillStyle = CUT_GLOW[glow] || '#888'; g.fill(); }); }]);
      if (!taken.includes(`${c},${r}`)) list.push([r * 16 + 4, () => g.drawImage(I.chair, c * 16 + 8 - (I.chair.width >> 1), r * 16 + 12 - I.chair.height)]);
    });
    OF_MEET.forEach(([c, r, f]) => { const im = I[{ down: 'chair-s', up: 'chair', right: 'chair-e', left: 'chair-w' }[f]];
      if (!taken.includes(`${c},${r}`)) list.push([r * 16 + 12, () => g.drawImage(im, c * 16 + 8 - (im.width >> 1), r * 16 + 12 - im.height)]); });
    OF.chars.forEach((c, i) => { const [col, row] = tdCell(c, poses[i]), x = Math.round(c.x) + 8, y = Math.round(c.y) + 12;
      const [ox, oy] = tdOff(c, poses[i]);
      list.push([y, () => { if (poses[i] === 'walk' || poses[i] === 'stand') { g.fillStyle = 'rgb(0 0 0 / .25)'; g.beginPath(); g.ellipse(x, y - 2, 22, 7, 0, 0, 7); g.fill(); }
        if (poses[i] === 'type' && OF.want[i]?.at === 'life' && tdGamer(g, i, x - 96 + ox, y - 178 + oy)) return;   // 쉬는 시간 게임: 몸은 고정, 손만 톡톡
        g.drawImage(I[TD_CAST[i]], col * 192, row * 192, 192, 192, x - 96 + ox, y - 178 + oy, 192, 192);
        if (poses[i] === 'sofa') tdSofaProp(g, i, x + ox, y - 40 + oy); }]); });
    list.sort((a, b) => a[0] - b[0]).forEach(([, f]) => f());
    const sp = ofSpeaker();
    if (sp) { const x = Math.round(sp.x) + 36, y = Math.round(sp.y) - 96; g.fillStyle = '#fff8e7'; g.fillRect(x, y, 36, 24); g.fillRect(x + 4, y + 24, 8, 4);
      g.fillStyle = '#1f2a44'; [4, 16, 28].forEach((d, k) => { if (Math.floor(OF.t / 8) % 4 > k) g.fillRect(x + d, y + 8, 4, 8); }); }
    if (OF.ph === 'night') { g.fillStyle = 'rgb(20 12 30 / .3)'; g.fillRect(0, 144, OF_W, OF_H - 144); }
    // 책상에 앉으면 이름표를 모니터 위(벽 쪽)에: 모니터·쉬는 시간 게임 화면을 가리지 않게 (트레이더는 셋째 모니터 위)
    // 회의 윗줄·양 끝 자리는 머리 위에 차트·화이트보드·화분이 있어 이름표를 발밑(테이블·러그 위)에
    pxTags(cv, OF_W, OF.chars.map((c, i) => ({ o: c.y, x: c.x + 8 + tdOff(c, poses[i])[0], up: poses[i] === 'sofa', down: poses[i] === 'meet' && c.face !== 'up', y: c.y + 12 + (poses[i] === 'meet' && c.face !== 'up' ? 4 : poses[i] === 'walk' || poses[i] === 'stand' ? -104 : poses[i] === 'type' ? -158 - (TD_DESKS[TD_DESK.findIndex(d => d[0] === Math.round(c.x / 16) * 16 - 64 && d[1] === Math.round(c.y / 16) * 16 - 144)] === 'desk-trader' ? 26 : 0) : -116 + tdOff(c, poses[i])[1]), b: c.y + 34, cls: (!c.path.length && c.alert ? 'alert' : c === sp ? 'say' : '') + (poses[i] === 'type' && (OF.want[i]?.at === 'desk' || OF.want[i]?.lit) ? ' work' : '') })), true);
  }
