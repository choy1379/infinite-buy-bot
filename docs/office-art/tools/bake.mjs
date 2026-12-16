// 캐릭터 시트 굽기: pixel-agents 렌더러를 그대로 불러 cast.json 의 9명을 char_N.png 로. 사용법은 ../README.md
// 사용: node --import ./reg.mjs bake.mjs <pixel-agents 폴더> <출력 폴더>
import fs from 'node:fs'; import path from 'node:path'; import { pathToFileURL } from 'node:url';
import { readPng, writePng } from './png.mjs';
const [, , PA, OUT] = process.argv, core = pathToFileURL(path.join(PA, 'core/src/')).href;
const { decodeWardrobe, parseWardrobeManifest } = await import(core + 'characters/wardrobe.ts');
const { EYE_FOLDERS } = await import(core + 'characters/slots.ts');
const { CharacterRenderer } = await import(core + 'characters/renderer.ts');
const { CHARACTER_PROFILE_VERSION } = await import(core + 'characterProfiles.ts');
const dir = path.join(PA, 'core/src/characters/art'), files = new Map();
for (const f of fs.readdirSync(dir, { recursive: true, encoding: 'utf-8' })) if (f.endsWith('.png')) files.set(f.split(path.sep).join('/').replace(/\.png$/, ''), readPng(fs.readFileSync(path.join(dir, f))));
const w = decodeWardrobe(parseWardrobeManifest(JSON.parse(fs.readFileSync(path.join(dir, 'wardrobe.json'), 'utf-8'))), files, EYE_FOLDERS);
const R = new CharacterRenderer(w), C = (h, s, b, c = 0) => ({ h, s, b, c, colorize: true }), P = n => ({ h: 0, s: 0, b: 0, c: 0, palette: n });
const CAST = JSON.parse(fs.readFileSync(new URL('./cast.json', import.meta.url), 'utf-8'));
fs.mkdirSync(OUT, { recursive: true });
CAST.forEach((p, i) => {
  const colors = Object.fromEntries(Object.entries(p.colors || {}).map(([k, v]) => [k, typeof v === 'string' ? P(v) : C(...v)]));
  const sheet = R.sheet({ id: `c${i}`, ...p, colors, v: CHARACTER_PROFILE_VERSION });
  fs.writeFileSync(path.join(OUT, `char_${i}.png`), writePng(128, 96, sheet));
});
console.log('baked', CAST.length);
