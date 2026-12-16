// 픽셀 오피스 배경(벽·바닥·가구) 한 장 굽기. 사용: node office.mjs <pixel-agents 폴더> <출력 폴더>
// 그림은 pixel-agents(MIT) webview-ui/public/assets. 색 입히기는 그 저장소 colorize.ts 와 같은 식 (밝기 → HSL)
import fs from 'node:fs'; import path from 'node:path';
import { readPng, writePng } from './png.mjs';
const [, , PA, OUT] = process.argv, A = path.join(PA, 'webview-ui/public/assets');
const L = JSON.parse(fs.readFileSync(new URL('./layout.json', import.meta.url), 'utf-8')), T = 16, W = L.cols * T, H = L.rows * T;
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
const grid = L.map.map(r => [...r]), at = (c, r) => grid[r] && grid[r][c];
// 바닥
grid.forEach((row, r) => row.forEach((ch, c) => { const f = L.floors[ch]; if (f) blit(tint(load(`floors/floor_${f.pattern - 1}.png`), f.color), c * T, r * T); }));
// 벽: 이웃 벽 비트마스크(N1 E2 S4 W8)로 wall_0 의 4×4 조각 고름, 조각은 16×32 (타일 위로 16 올라감)
const wall = tint(load('walls/wall_0.png'), L.wallColor), isW = (c, r) => at(c, r) === '#';
for (let r = 0; r < L.rows; r++) for (let c = 0; c < L.cols; c++) if (isW(c, r)) {
  const m = (isW(c, r - 1) ? 1 : 0) | (isW(c + 1, r) ? 2 : 0) | (isW(c, r + 1) ? 4 : 0) | (isW(c - 1, r) ? 8 : 0);
  blit(wall, c * T, r * T - T, (m % 4) * 16, Math.floor(m / 4) * 32, 16, 32); }
// 가구 (모니터는 켜고 끄려고 화면에서 따로 그림). 이름:left = 좌우 뒤집기
for (const [name, c, r] of L.furniture.sort((a, b) => a[2] - b[2])) {
  const [id, side] = name.split(':'), dir = id.replace(/_(FRONT|BACK|SIDE)$/, ''), f = fs.existsSync(path.join(A, 'furniture', dir, id + '.png')) ? `furniture/${dir}/${id}.png` : `furniture/${id}/${id}.png`;
  blit(load(f), c * T, r * T, 0, 0, undefined, undefined, side === 'left'); }
fs.mkdirSync(OUT, { recursive: true });
fs.writeFileSync(path.join(OUT, 'office.png'), writePng(W, H, img));
for (const f of ['PC_FRONT_OFF', 'PC_FRONT_ON_1', 'PC_FRONT_ON_2', 'PC_FRONT_ON_3', 'PC_SIDE']) fs.copyFileSync(path.join(A, 'furniture/PC', f + '.png'), path.join(OUT, f.toLowerCase() + '.png'));
console.log('office', W, H);
