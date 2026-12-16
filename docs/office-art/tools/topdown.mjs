// 탑다운 사무실(기본 화면) 배경 굽기 + 걷는 지도 출력. 사용: node topdown.mjs <pixel-agents 폴더> <출력 폴더>
// 바닥·벽·가구 그림은 pixel-agents(MIT) webview-ui/public/assets 그대로 (색 입히기는 office.mjs 와 같은 식).
// 통창 틀·전광판 틀은 이 스크립트가 직접 찍는 자체 픽셀. 엘리베이터·벽시계·커피머신·정수기는 화면이 cutaway/furniture.png(PixelLab)에서 얹음. 창유리는 투명으로 남겨 화면이 그 뒤에 하늘(ofSky)을 그림.
// 출력: <출력>/topdown/office.png, 그리고 index.html 의 OF_MAP 에 붙일 지도 (# 못 지나감, x 가구, s 의자·소파(도착지로만)).
// 자체 점검: 모든 칸이 엘리베이터 앞에서 걸어서 닿는지, index.html 의 지도·자리가 이 그림과 맞는지 확인하고, 어긋나면 실패로 끝남.
import fs from 'node:fs'; import path from 'node:path';
import { readPng, writePng } from './png.mjs';
const [, , PA, OUT] = process.argv, A = path.join(PA, 'webview-ui/public/assets');
const C = 30, R = 19, T = 16, W = C * T, H = R * T;
// 바닥 구역: w 업무 · m 회의실 · l 휴게실 · # 벽 · W 통창 벽
const zone = (c, r) => r < 3 ? 'W' : r === R - 1 || c === 0 || c === C - 1 ? '#'
  : c === 19 ? ([7, 8, 9, 13, 14, 15].includes(r) ? 'w' : '#')
  : c < 19 ? 'w' : r <= 11 ? (r === 11 ? 'm' : 'm') : r === 12 ? '#' : 'l';
const walk = Array.from({ length: R }, (_, r) => Array.from({ length: C }, (_, c) => '#W'.includes(zone(c, r)) ? '#' : '.'));
// 벽 그림은 한 칸 위까지 덮음: 회의실·휴게실 사이 벽 윗줄, 맨 아래 벽 윗줄, 문 아래 칸은 못 지나감 (문은 7~8행, 13~14행)
for (let c = 1; c <= 28; c++) { walk[17][c] = 'x'; if (c >= 20) walk[11][c] = 'x'; }
walk[9][19] = walk[15][19] = 'x';
const F = [];   // [이름, 열, 행, 막는 칸 [열, 행, 폭, 높이], 의자 칸들]
const put = (name, c, r, block, seats = []) => { F.push([name, c, r]); if (block) for (let y = block[1]; y < block[1] + block[3]; y++) for (let x = block[0]; x < block[0] + block[2]; x++) walk[y][x] = 'x'; seats.forEach(([x, y]) => { walk[y][x] = 's'; }); };
// 업무 공간: 책상 4개 × 3줄. 의자는 책상 아래 (담당은 위를 보고 앉음)
const DESK_C = [2, 6, 10, 14], DESK_R = [4, 8, 12];
for (const r of DESK_R) for (const c of DESK_C) { put('DESK_FRONT', c, r, [c, r, 3, 2]); put('CUSHIONED_CHAIR_BACK', c + 1, r + 2, null, [[c + 1, r + 2]]); }
put('DOUBLE_BOOKSHELF', 1, 15, [1, 15, 2, 2]); put('DOUBLE_BOOKSHELF', 3, 15, [3, 15, 2, 2]); put('PLANT_2', 5, 15, [5, 15, 1, 2]);
put('WHITEBOARD', 8, 15, [8, 15, 2, 2]); put('POT', 11, 16, [11, 16, 1, 1]); put('BIN', 13, 16, [13, 16, 1, 1]); put('LARGE_PLANT', 17, 14, [17, 14, 2, 3]);
// 회의실: 큰 테이블(48×64 두 개) + 의자 8개 (왼쪽 2 · 오른쪽 2 · 아래 4)
put('TABLE_FRONT', 21, 5, [21, 5, 6, 4]); put('TABLE_FRONT', 24, 5);
put('CUSHIONED_CHAIR_SIDE', 20, 6, null, [[20, 6]]); put('CUSHIONED_CHAIR_SIDE', 20, 7, null, [[20, 7]]);
put('CUSHIONED_CHAIR_SIDE:left', 27, 6, null, [[27, 6]]); put('CUSHIONED_CHAIR_SIDE:left', 27, 7, null, [[27, 7]]);
for (const c of [22, 23, 24, 25]) put('CUSHIONED_CHAIR_BACK', c, 9, null, [[c, 9]]);
put('PLANT', 28, 9, [28, 9, 1, 2]);
// 휴게실: 소파 3개 + 낮은 탁자, 커피 카운터, 정수기, 화분
put('SOFA_FRONT', 22, 13, null, [[22, 13], [23, 13]]); put('COFFEE_TABLE', 22, 14, [22, 14, 2, 2]);
put('SOFA_SIDE', 21, 14, null, [[21, 14], [21, 15]]); put('SOFA_SIDE:left', 24, 14, null, [[24, 14], [24, 15]]);
for (const c of [26, 27, 28]) walk[13][c] = 'x';   // 커피머신 · 정수기 (단면 PixelLab 그림을 화면이 얹음)
put('POT', 28, 16, [28, 16, 1, 1]);

// ---- 굽기
const img = new Uint8ClampedArray(W * H * 4);
const load = f => readPng(fs.readFileSync(path.join(A, f)));
const hsl = (h, s, l) => { const c = (1 - Math.abs(2 * l - 1)) * s, hp = h / 60, x = c * (1 - Math.abs(hp % 2 - 1)), m = l - c / 2;
  const [r, g, b] = hp < 1 ? [c, x, 0] : hp < 2 ? [x, c, 0] : hp < 3 ? [0, c, x] : hp < 4 ? [0, x, c] : hp < 5 ? [x, 0, c] : [c, 0, x]; return [r + m, g + m, b + m].map(v => Math.round(v * 255)); };
const tint = (im, { h, s, b, c }) => { const d = new Uint8ClampedArray(im.data);
  for (let i = 0; i < d.length; i += 4) { if (!d[i + 3]) continue; let l = (0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2]) / 255;
    if (c) l = 0.5 + (l - 0.5) * (100 + c) / 100; if (b) l += b / 200; [d[i], d[i + 1], d[i + 2]] = hsl(h, s / 100, Math.max(0, Math.min(1, l))); }
  return { ...im, data: d }; };
const blit = (im, dx, dy, sx = 0, sy = 0, w = im.width, h = im.height, flip = false) => {
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { const X = dx + x, Y = dy + y; if (X < 0 || Y < 0 || X >= W || Y >= H) continue;
    const s = ((sy + y) * im.width + sx + (flip ? w - 1 - x : x)) * 4, o = (Y * W + X) * 4, a = im.data[s + 3] / 255; if (a < 0.01) continue;
    for (let k = 0; k < 3; k++) img[o + k] = im.data[s + k] * a + img[o + k] * (1 - a); img[o + 3] = 255; } };
const hex = s => [1, 3, 5].map(i => parseInt(s.slice(i, i + 2), 16));
const px = (x, y, w, h, col) => { const [r, g, b] = col ? hex(col) : [0, 0, 0]; for (let Y = y; Y < y + h; Y++) for (let X = x; X < x + w; X++) { const o = (Y * W + X) * 4; img[o] = r; img[o + 1] = g; img[o + 2] = b; img[o + 3] = col ? 255 : 0; } };
const FLOOR = { w: [7, { h: 28, s: 50, b: -38, c: -85 }], m: [9, { h: 212, s: 12, b: -10, c: -20 }], l: [1, { h: 160, s: 30, b: -28, c: -80 }] };
for (let r = 0; r < R; r++) for (let c = 0; c < C; c++) { const f = FLOOR[zone(c, r)]; if (f) blit(tint(load(`floors/floor_${f[0] - 1}.png`), f[1]), c * T, r * T); }
// 벽 (office.mjs 와 같은 비트마스크). 통창 벽(W)도 이웃 벽으로 셈
const wall = tint(load('walls/wall_0.png'), { h: 214, s: 30, b: -100, c: -55 }), isW = (c, r) => '#W'.includes(zone(c, r) || '') && c >= 0 && c < C && r >= 0 && r < R;
for (let r = 0; r < R; r++) for (let c = 0; c < C; c++) if (zone(c, r) === '#') {
  const m = (isW(c, r - 1) ? 1 : 0) | (isW(c + 1, r) ? 2 : 0) | (isW(c, r + 1) ? 4 : 0) | (isW(c - 1, r) ? 8 : 0);
  blit(wall, c * T, r * T - T, (m % 4) * 16, Math.floor(m / 4) * 32, 16, 32); }
// 통창 벽 (0~47행): 벽 띠 · 투명 유리 · 창틀 · 창턱. 유리 = 업무 공간 위(16~255), 회의실 위(320~463)
px(0, 0, W, 48, '#33394d'); px(0, 0, W, 3, '#262b3b');
for (const [x0, x1] of [[16, 256], [320, 464]]) {
  px(x0 - 2, 3, x1 - x0 + 4, 40, '#20253a'); px(x0, 5, x1 - x0, 35);   // 틀 + 유리(투명)
  for (let x = x0 + 48; x < x1; x += 48) px(x - 1, 5, 2, 35, '#20253a');   // 세로살
  px(x0, 21, x1 - x0, 1, '#20253a');   // 가로살
  px(x0 - 2, 40, x1 - x0 + 4, 4, '#9aa6bb'); px(x0 - 2, 44, x1 - x0 + 4, 2, '#5d6780');   // 창턱
}
px(256, 0, 64, 48, '#3c4359');   // 기둥 벽: 엘리베이터 + 벽시계 자리
// 가구 (위에서 아래 순서로)
const PFX = ['_FRONT', '_BACK', '_SIDE'];
for (const [name, c, r] of F.sort((a, b) => a[2] - b[2])) {
  const [id, side] = name.split(':'), dir = PFX.reduce((s, p) => s.replace(new RegExp(p + '$'), ''), id);
  const f = fs.existsSync(path.join(A, 'furniture', dir, id + '.png')) ? `furniture/${dir}/${id}.png` : `furniture/${id}/${id}.png`;
  blit(load(f), c * T, r * T, 0, 0, undefined, undefined, side === 'left'); }
px(322, 186, 88, 16, '#14182a'); px(324, 188, 84, 12, '#0f1a33');   // 휴게실 벽 전광판 틀 (글자는 화면의 .of-led)
fs.mkdirSync(path.join(OUT, 'topdown'), { recursive: true });
fs.writeFileSync(path.join(OUT, 'topdown/office.png'), writePng(W, H, img));
// ---- 자체 점검: 엘리베이터 앞(16,3)에서 모든 의자·바닥 칸까지 걸어서 닿나 (의자는 도착지로만)
const seen = new Set(['16,3']), q = [[16, 3]];
while (q.length) { const [c, r] = q.shift(); if (walk[r][c] === 's') continue;
  for (const [dc, dr] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) { const x = c + dc, y = r + dr, k = `${x},${y}`; if (seen.has(k) || !walk[y] || !'.s'.includes(walk[y][x] || '#')) continue; seen.add(k); q.push([x, y]); } }
const miss = []; walk.forEach((row, r) => row.forEach((ch, c) => { if ('.s'.includes(ch) && !seen.has(`${c},${r}`)) miss.push(`${c},${r}`); }));
console.log(JSON.stringify(walk.map(r => r.join(''))));
if (miss.length) { console.error('닿지 않는 칸:', miss.join(' ')); process.exit(1); }
// index.html 과 맞나: OF_MAP 이 이 지도와 같고, 자기 자리·회의·소파·생활 동작·고양이 자리가 모두 걸을 수 있는 칸이며 서로 닿나
const page = fs.readFileSync(new URL('../../../index.html', import.meta.url), 'utf-8');
const V = new Function(page.slice(page.indexOf('  const OF_T = 16, OF_COLS'), page.indexOf('  const OF_IDLE = ')).replace(/const OF_X = [^\n]*\n/, '')
  + page.match(/const OF_CAT = [^\n]*/)[0] + '\nreturn { OF_MAP, OF_SEAT, OF_MEET, OF_SOFA, OF_LIFE, OF_CAT, OF_PC };')();
const at = (c, r) => (V.OF_MAP[r] || '')[c], bad = [];
if (JSON.stringify(V.OF_MAP) !== JSON.stringify(walk.map(r => r.join('')))) bad.push('index.html OF_MAP 이 굽는 지도와 다름 (위 출력으로 바꿀 것)');
const spots = [...V.OF_SEAT, ...V.OF_MEET, ...Object.values(V.OF_LIFE).flat(), ...V.OF_CAT];
for (const [c, r] of [...V.OF_SEAT, ...V.OF_MEET, ...V.OF_SOFA]) if (at(c, r) !== 's') bad.push(`의자 아님 ${c},${r}`);
for (const [c, r] of V.OF_PC) if (at(c, r) !== 'x' || at(c, r + 2) !== 's') bad.push(`모니터·의자 어긋남 ${c},${r}`);
const [c0, r0] = V.OF_SEAT[0], got = new Set([`${c0},${r0}`]), q2 = [[c0, r0]];
while (q2.length) { const [c, r] = q2.shift(); if ((c !== c0 || r !== r0) && at(c, r) === 's') continue;
  for (const [dc, dr] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) { const x = c + dc, y = r + dr, k = `${x},${y}`; if (got.has(k) || !'.s'.includes(at(x, y) || '#')) continue; got.add(k); q2.push([x, y]); } }
for (const [c, r] of spots) if (!got.has(`${c},${r}`)) bad.push(`벽·가구 위거나 못 닿는 자리 ${c},${r}`);
if (bad.length) { console.error(bad.join('\n')); process.exit(1); }
console.error('ok', W, H, 'seats', walk.flat().filter(c => c === 's').length, 'spots', spots.length);
