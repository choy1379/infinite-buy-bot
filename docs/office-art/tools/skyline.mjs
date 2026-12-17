// 창밖 스카이라인 굽기 (탑다운 v2). Quantiset 의 CC0 그림 3장 → 360×62 흰 실루엣 3줄(먼·중간·가까운)을 한 장으로.
// 실행: node docs/office-art/tools/skyline.mjs <cityfar.png·citymid.png·cityclose.png 가 있는 폴더>
import fs from 'node:fs';
import { readPng, writePng } from './png.mjs';
const W = 360, H = 62, S = 8, BOTTOM = 664, out = new Uint8ClampedArray(W * H * 3 * 4);
[['far', 200, 0], ['mid', 900, 7], ['close', 400, 8]].forEach(([n, x0, drop], k) => {
  const im = readPng(fs.readFileSync(`${process.argv[2]}/city${n}.png`)), top = BOTTOM - (H - drop) * S;
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    let a = 0;
    for (let j = 0; j < S; j++) for (let i = 0; i < S; i++) { const sy = Math.min(top + y * S + j, BOTTOM - 1); if (sy >= 0) a += im.data[(sy * im.width + x0 + x * S + i) * 4 + 3]; }
    if (a / (S * S) > 127) out.fill(255, ((k * H + y) * W + x) * 4, ((k * H + y) * W + x) * 4 + 4);
  }
});
fs.writeFileSync(new URL('../topdown/v2/skyline.png', import.meta.url), writePng(W, H * 3, out));
