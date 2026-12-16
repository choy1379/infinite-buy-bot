// 탑다운(?topdown=1) 지도 점검: 모든 자리(책상·회의·소파·생활 동작·고양이)가 벽·가구를 뚫지 않고 걸어서 닿는지.
// 실행: node docs/office-art/tools/topdown-check.js  (index.html 의 지도·길찾기 코드를 그대로 잘라 돌림)
const fs = require('fs'), src = fs.readFileSync(process.argv[2] || require('path').join(__dirname, '../../../index.html'), 'utf8');
const cut = (a, b) => { const i = src.indexOf(a), j = src.indexOf(b, i); if (i < 0 || j < 0) throw a; return src.slice(i, j); };
const code = cut('  const OF_TD =', '  const OF_IDLE') + cut('  function ofPath', '  // 시트:') + cut('  const OF_CAT =', '  function ofCat');
const location = { search: '?topdown=1' };
eval(code + `
const spots = [...OF_SEAT, ...OF_MEET, ...OF_SOFA, ...Object.values(OF_LIFE).flat(), ...OF_CAT], bad = [];
for (const s of spots) { const p = ofPath(28, 10, s[0], s[1]), last = p[p.length - 1];
  if (!'s.'.includes(OF_MAP[s[1]][s[0]])) bad.push('spot on wall/furniture ' + s);
  if (p.length < Math.abs(s[0] - 28) + Math.abs(s[1] - 10) || p.slice(0, -1).some(([c, r]) => '#xs'.includes(OF_MAP[r][c]))) bad.push('bad path ' + s); }
console.log(spots.length, 'spots', bad.length ? bad : 'OK'); if (bad.length) process.exit(1);`);
