  // ---- 토론룸 (7안): 매수·건너뛰기 판단마다 봇이 이미 남긴 규칙 기록을 역할별 대사로 바꿔 보여줌 (새 계산·AI 호출 없음, 지어낸 의견 없음)
  // 대사 한 줄 = { role, text, stance: 'pro'|'con'|'neutral' }. 나중에 AI 토론이 같은 모양의 lines 를 주면 화면은 그대로 씀
  // 역할 = 픽셀 오피스 담당 (DESKS 번호, 같은 캐릭터 그림). 진입 타이머가 사회 (오피스 회의에서도 한 번 걸러 말함)
  const DB_ROLES = { scan: 0, entry: 1, exit: 2, tm: 3, budget: 4, risk: 5, order: 6, news: 7 };
  // 토론 장면: 탑다운 v2 사무실의 회의실을 그대로 잘라 씀 (사무실 그림 px 768~1232 × 0~352)
  const DB_X = 768, DB_W = 464, DB_H = 352;
  const DB_SEATS = {   // [열, 행, 방향, 서 있음] 사무실 16px 칸. 앉는 자리는 TD_MEET, 모자라면 옆·앞에 서서
    pro: [[51, 16, 'right'], [57, 13, 'down'], [57, 19, 'up'], [49, 20, 'right', 1]],
    con: [[72, 16, 'left'], [66, 13, 'down'], [66, 19, 'up'], [74, 20, 'left', 1]],
    mid: [[61, 13, 'down'], [54, 21, 'up', 1], [69, 21, 'up', 1], [59, 21, 'up', 1], [64, 21, 'up', 1]],
  };
  // 공개 사유 분류(':' 앞) → 엔진 _try 단계: 0 차트 계획(trader-exit) · 1 수량(trader-budget) · 2 위험(trader-risk) · 3 토스 재확인 · 4 뉴스 · 5 AI · 6 시간 · 7 주문.
  // 그 앞 단계는 통과한 것, 뒤 단계는 안 간 것 (단계 순서는 engine.py _try 그대로)
  const DB_STAGE = [[/^(토스 거절|주문 상태 모름|미체결 취소)/, 7], [/^(exit 실패|스킬 진입 조건 미달)/, 0], [/^(size 실패|수량 0)/, 1], [/^risk/, 2], [/^토스/, 3], [/^뉴스/, 4], [/^AI/, 5], [/^후보 처리 시간 초과/, 6]];
  // 진입 판단(재현·수량·리스크) 전에 빠진 후보: 공개 journal 은 ':'·'(' 앞 분류만 남는다
  const DB_PRE = [[/^하루 진입 수 한도/, 'risk', '오늘 살 수 있는 횟수를 다 써서 점검 없이 건너뛰었어요.', 'trader-risk 하루 진입 수'],
    [/^스캔 늦음/, 'scan', '5분 구간이 끝나고 60초 넘게 지나서야 확인이 끝났어요. 늦게 사면 다른 거래라 건너뛰었어요.', '스캔 늦음'],
    [/^처리 못 함/, 'entry', '같은 시각의 앞 종목을 처리하다 시간이 다 돼, 이 종목은 점검까지 가지 못했어요.', '처리 못 함']];
  const dbStage = r => (DB_STAGE.find(([re]) => re.test(r || '')) || [null, -1])[1];
  const DB_STAGE_KO = ['사는 조건·손절 목표 계획', '수량 계산', '위험 점검', '토스 가격 재확인', '뉴스 확인', 'AI 확인', '시간 제한', '주문'];   // DB_STAGE 번호 순
  // 건너뜀 사유(봇 기록 원문의 분류) → 쉬운 말. 표현만 바꿈, 원문은 작은 글씨로 따로
  const DB_WHY = [[/^risk BLOCK/, '위험 점검에서 걸렸어요'], [/^risk/, '위험 점검을 끝내지 못했어요'],
    [/^하루 진입 수 한도/, '오늘 살 수 있는 횟수를 다 썼어요'], [/^스캔 늦음/, '확인이 늦게 끝나 놓쳤어요'],
    [/^처리 못 함/, '앞 종목을 처리하다 시간이 다 됐어요'], [/^후보 처리 시간 초과/, '점검하다 시간이 다 됐어요'],
    [/^토스 돌파 아님/, '토스 가격으로 다시 보니 초반 고점을 못 넘었어요'], [/^토스·야후 가격 차이/, '토스와 야후 가격이 서로 달랐어요'],
    [/^토스 거절/, '토스가 주문을 거절했어요'], [/^토스/, '토스 가격을 확인하지 못했어요'],
    [/^주문 상태 모름/, '주문이 됐는지 확인이 안 됐어요'], [/^미체결 취소/, '주문이 체결되지 않아 취소했어요'], [/^주문 직전 재확인/, '주문 직전 다시 확인에서 걸렸어요'],
    [/^뉴스 확인 실패/, '뉴스를 확인하지 못했어요'], [/^뉴스 실적/, '뉴스에 실적 발표 소식이 있었어요'], [/^뉴스 거래정지/, '뉴스에 거래정지 소식이 있었어요'],
    [/^AI/, 'AI 확인에서 빠졌어요'], [/^스킬 진입 조건 미달 · 계획 거부/, '손절·목표 계획을 스킬이 거절했어요'],
    [/^스킬 진입 조건 미달 · (진입 미발동|첫 돌파 봉 아님|돌파 봉 다름)/, '진입 신호가 나오지 않았어요'], [/^exit 실패/, '손절·목표 가격을 정하지 못했어요'], [/^스킬 진입 조건 미달/, '사는 조건이 맞지 않았어요'],
    [/^거래량 미달/, '거래량이 기준보다 적었어요'], [/^timemachine/, '과거 비슷한 날을 다시 돌려 보지 못했어요'],
    [/^size 실패/, '살 수량을 계산하지 못했어요'], [/^수량 0/, '살 수 있는 수량이 0주였어요']];
  const dbWhy = r => { const s = sizeWhy(r); if (s) return s; const m = DB_WHY.find(([re]) => re.test(r || '')); return m ? m[1] : null; };
  const dbWhyTxt = r => dbWhy(r) ? `${dbWhy(r)} (${r})` : (r || '사유 없음');   // 표·목록용 한 줄
  // 위험 점검(trader-risk) 막힘 세부 이유: 봇이 공개한 분류 단어(journal risk_why · 대시보드 skipped.risk)만 쉬운 말로 (금액·수량·계좌 없음)
  const DB_RISK = { stop: '손절 가격이 없거나 맞지 않아요', loss: '손절까지 거리가 너무 멀어 한 번에 잃을 수 있는 돈이 한도를 넘어요',
    target: '목표 가격이 맞지 않아요', reward: '노릴 수 있는 이익이 감수할 손실에 비해 너무 작아요', 'daily loss': '오늘 손실 한도를 넘을 수 있어요',
    trades: '오늘 살 수 있는 횟수를 넘어요', 'daily limit': '오늘 살 수 있는 횟수를 넘어요', pdt: '잦은 단타를 막는 규제(PDT)에 걸릴 수 있어요',
    duplicate: '같은 종목을 이미 주문했어요', cash: '남는 현금이 부족해요', position: '한 종목에 너무 많이 담게 돼요',
    size: '주문 크기가 허용 범위를 벗어나요', price: '수량을 잴 가격 정보가 없어요', blocked: '사지 않기로 정해 둔 종목이에요',
    window: '지금은 새로 살 수 없는 시간이에요', asset: '거래할 수 없는 종목이에요', short: '공매도는 하지 않아요', format: '주문 형식이 맞지 않아요' };
  // '스킬 진입 조건 미달 · <분류> · …' (laoer/daytrade/skill.py 가 나눈 분류)와 거래량 배수 → 국장 건너뛴 후보처럼 세부 줄
  const DB_SKILL = { 'waiting': '스킬 상태: 아직 기다리는 중', 'expired': '스킬 상태: 오늘 진입 시간이 끝남', 'no-data': '스킬 상태: 가격 데이터 없음',
    '고점 위 종가 없음': '5분봉 종가가 초반 고점 위로 올라오지 않았어요', '거래량 기준 미달': '고점은 넘었지만 거래량이 기준보다 적었어요',
    '진입 시작 시각 전': '새로 살 수 있는 시각 전이었어요', '범위 형성 중': '초반 15분 범위를 만드는 중이었어요', '장 시작 전': '장이 열리기 전이었어요',
    '마감까지 돌파 없음': '진입 마감 시각까지 초반 고점을 못 넘었어요', '야후 봉 없음': '야후에서 5분봉을 받지 못했어요', '휴장': '장이 쉬는 날이에요',
    '첫 돌파 봉 아님': '더 앞의 봉에서 이미 돌파해서, 이 봉은 첫 돌파가 아니에요', '돌파 봉 다름': '스킬이 본 돌파 봉이 이 봉과 달라요',
    '손절이 진입가 이상': '손절 가격이 사는 가격보다 낮지 않아요', '손절 폭 너무 좁음': '손절 가격이 사는 가격과 너무 가까워요',
    '목표가 진입가 이하': '목표 가격이 사는 가격보다 높지 않아요', '정리 시각 이후': '당일 정리 시각이 지나 들고 있을 시간이 없어요',
    'ATR 봉 부족': '손절 폭(ATR)을 잴 5분봉이 모자라요', '야후 데이터 문제': '야후 가격 데이터를 쓸 수 없었어요', '기타': '그 밖의 이유로 거절했어요' };
  const dbSkipLines = k => [...(/^스킬 진입 조건 미달 · /.test(k.reason || '') ? k.reason.split(' · ').slice(1).map(p => DB_SKILL[p]).filter(Boolean) : []),
    ...(k.vol ? [`돌파 봉 거래량 ${k.vol.replace(' < ', ' (기준 ')})`] : []), ...dbRiskWhy(k.risk)];
  // 건너뛴 후보 표 (미장·국장 공통): 사유 종류별 색 배지 + 맨 위 건수 요약. body = 이미 esc 된 사유 HTML
  const SKIP_CAT = [['risk', '위험', /^(risk |위험 점검 다시 )?BLOCK/], ['vol', '거래량 미달', /^거래량 미달|거래량 기준 미달/],
    ['entry', '진입 조건 미달', /^스킬 진입 조건 미달|^신호 아님/], ['toss', '토스 돌파 아님', /^토스 돌파 아님/], ['etc', '기타', /^/]];
  const skipKey = (k, time) => `${k.symbol || ''}|${time(k)}`, skipN = (rows, time) => new Set(rows.map(k => skipKey(k, time))).size; // 제목 건수 = 묶은 뒤 줄 수
  const bar5 = t => { const m = /^(\d\d):(\d\d)$/.exec(t || ''); if (!m) return t; const x = (+m[1] * 60 + +m[2] + 1435) % 1440; return `${String(x / 60 | 0).padStart(2, '0')}:${String(x % 60).padStart(2, '0')}`; };   // 봇 표의 시각(봉 마감) → 봉 시작 (journal 과 같은 기준, -5분)
  // 건너뛴 후보 = 같은 종목·같은 신호 봉 시각이 한 건 (스캔이 같은 후보를 다시 봐도 1건). 복기·제목·표가 모두 이 기준.
  // 공개 journal 이 그날 줄을 전부 갖고 있을 때만 다시 세고(봇 recaps 는 스캔 때마다 센 값), 못 맞추면 봇 값 그대로 + 'n번 판단'
  function skipDay(d, rows, paper = !!d.paper) {
    const C = (rows || []).filter(r => r.date === d.date && r.kind === 'candidate' && !!r.paper === paper);
    if (!C.length || C.length < d.skipped) return { n: d.skipped, top: d.topReasons || [], raw: C.length < d.skipped };
    const m = new Map(C.map(r => [`${r.symbol}|${r.entry_time}`, r.reject_reason || '사유 없음'])), top = {};
    m.forEach(r => { top[r] = (top[r] || 0) + 1; });
    return { n: m.size, top: Object.entries(top).sort((a, b) => b[1] - a[1]).slice(0, 3).map(([reason, n]) => ({ reason, n })) };
  }
  const skipLine = (d, rows, why, paper) => { const s = skipDay(d, rows, paper); return `${s.raw ? `건너뛴 판단 ${s.n}번 (같은 후보를 다시 본 것 포함)` : `건너뛴 후보 ${s.n}건`}${s.top.length ? ' · ' + s.top.map(k => `${esc(why(k.reason))} ${k.n}${s.raw ? '번' : '건'}`).join(', ') : ''}`; };
  const skipTable = (rows, time, bodyOne) => {
    // 같은 신호(종목+시각)가 사유별로 여러 줄 남은 것은 한 줄로: 사유는 중복 빼고 모두 보여 줌 (봇 기록 방식은 그대로)
    const grp = {}, uniq = [];
    rows.forEach(k => { const g = skipKey(k, time); if (grp[g]) grp[g].more.push(k); else uniq.push(grp[g] = { ...k, more: [] }); });
    const bodyOf = k => { const hs = [...new Set([k, ...k.more].map(bodyOne))]; return hs.length > 1 ? `<ul style="margin:2px 0;padding-left:16px">${hs.map(h => `<li>${h}</li>`).join('')}</ul>` : hs[0]; };
    rows = uniq; const body = bodyOf;
    const cats = rows.map(k => [...new Set([k, ...k.more].map(m => SKIP_CAT.find(c => c[2].test(m.reason || ''))))]), tag = ([id, label], n = '') => `<span class="skip-tag ${id}">${label}${n}</span>`;
    return `<div class="skip-sum">${SKIP_CAT.map(c => [c, cats.filter(x => x.includes(c)).length]).filter(([, n]) => n).sort((a, b) => b[1] - a[1]).map(([c, n]) => tag(c, ` ${n}`)).join('')}</div>
      <div class="table-wrap"><table class="skip-tbl"><tbody>${rows.map((k, i) => { const h = body(k); return `<tr><td class="mono">${esc(time(k))}</td><td>${esc(k.symbol || '')}</td><td>${cats[i].map(c => tag(c)).join(' ')} ${cats[i].length === 1 && cats[i][0][0] === 'vol' ? h.replace(/\d+(?:\.\d+)?배/, '<b>$&</b>') : h}</td></tr>`; }).join('')}</tbody></table></div>`;
  };
  // 일일 복기의 '손절 정황' 줄: 공개 journal 손절 거래 줄의 ctx_* (봇이 장 마감 뒤 채움). 없는 값은 그 칸만 빠짐
  // 정황 숫자 → 말로 읽은 추정 (화면 전용, 봇 판단과 무관). 기준: 지수 -0.5% / -0.2%, 거래량 1.5배 / 0.5배, 최대 수익 +1R
  const stopWhy = (r, p, v, news) => {
    const out = [], idx = r.ctx_index && Number.isFinite(p), hi = num(r.mfe_r);
    if (idx) out.push(p <= -0.5 ? '시장이 같이 크게 밀려서 손절됐을 가능성이 커요' : p <= -0.2 ? '시장도 약했지만, 시장 탓만으로 보기는 어려워요' : '시장은 버텼는데 이 종목만 밀렸어요');
    if (r.ctx_news === '있음') out.push(`그날 ${news}가 있어서 종목 자체 소식 때문일 수 있어요`);
    if (Number.isFinite(v)) out.push(v >= 1.5 ? '손절 직전에 거래가 몰렸어요 (급하게 밀린 모양)' : v <= 0.5 ? '거래가 한산한 채로 서서히 흘러내렸어요' : '손절 직전 거래량은 보통이었어요');
    if (Number.isFinite(hi) && hi >= 1) out.push(`한때 ${rv(hi)} 까지 올랐다가 되밀렸어요`);
    return out.join(' · ');
  };
  const stopCtxHtml = (rows, date, tm, news) => {
    const li = (Array.isArray(rows) ? rows : []).filter(r => r.kind === 'trade' && r.exit_reason === 'stop' && r.date === date).map(r => {
      const p = num(r.ctx_index_pct), v = num(r.ctx_exit_vol_x);
      const parts = [r.ctx_index && Number.isFinite(p) ? `${r.ctx_index} ${p > 0 ? '+' : ''}${p.toFixed(2)}%` : '',
        Number.isFinite(v) ? `팔기 직전 5분 거래량 ${v.toFixed(2)}배` : '', r.ctx_news ? `${news} ${r.ctx_news}` : ''].filter(Boolean);
      const why = stopWhy(r, p, v, news);
      return parts.length ? `<li>${esc(`${r.symbol} ${tm(r.entry_time) || ''}→${tm(r.exit_time) || ''} · ${parts.join(' · ')}`)}${why ? `<div class="muted">→ ${esc(why)}</div>` : ''}</li>` : '';
    }).join('');
    return li ? `<div style="margin-top:4px;font-size:0.85rem"><b>손절 정황</b> <small class="muted">산 뒤 팔 때까지 지수 변화 · 거래량은 장 초반 15분 평균 대비 · → 는 이 숫자로 읽은 추정</small><ul style="margin:2px 0 0;padding-left:18px">${li}</ul></div>` : '';
  };
  const dbRiskWhy = ks => [...new Set((Array.isArray(ks) ? ks : []).map(k => DB_RISK[k] || '다른 위험 규칙에 걸렸어요'))];
  // R(처음 정한 손절까지의 손실 = 1R) 결과를 쉬운 말로
  const dbSize = x => { const r = num(x); return r === null ? '결과를 모르는 채로' : r >= 1 ? '큰 이익으로' : r > 0 ? '작은 이익으로' : r === 0 ? '본전으로'
    : r > -0.95 ? '작은 손실로' : r >= -1.05 ? '정해 둔 만큼의 손실로' : '정해 둔 것보다 큰 손실로'; };
  const NEWS_SINCE = '2026-12-16';   // 진입 직전 뉴스 확인(trader-news)이 들어간 첫 뉴욕 거래일
  // 최근 판단: 공개 journal 의 거래·탈락 후보 + 아직 journal 에 없는 보유(청산 때 거래 줄이 생김). 잠금 해제(v)면 수량·최대 손실·재현 판정을 더함
  function dbDecisions(L, v) {
    const J = dtJournal, out = [];
    const rows = J && Array.isArray(J.rows) ? J.rows.filter(r => r.paper === undefined || r.paper === null || r.paper === J.paper) : [];
    const one = (list, date, sym) => { const m = (list || []).filter(t => t.symbol === sym && (!date || t.date === date)); return m.length === 1 ? m[0] : null; };
    const wi = {};   // 장 마감 뒤 봇이 그날 실제 5분봉으로 재현한 '샀다면' (journal kind whatif)
    rows.forEach(r => { if (r.kind === 'whatif') wi[`${r.date}|${r.symbol}|${r.entry_time}`] = r; });
    const wiTake = k => { const x = wi[k] || null; delete wi[k]; return x; };   // 같은 후보 줄이 둘이어도 한 번만 붙임 (합계 두 번 안 셈)
    rows.forEach(r => {
      if (r.kind === 'trade') { const t = v && one(v.trades, r.date, r.symbol);
        out.push({ kind: 'trade', date: r.date, time: r.entry_time, symbol: r.symbol, ev: r.entry_evidence, odds: r.timemachine_odds, stopRule: r.stop_rule,
          targetR: r.target_r, exitReason: r.exit_reason, exitTime: r.exit_time, pnlR: r.pnl_r, maeR: r.mae_r, mfeR: r.mfe_r, bad: r.rule_violation, qty: t && t.qty }); }
      else if (r.kind === 'candidate') out.push({ kind: 'skip', date: r.date, time: r.entry_time, symbol: r.symbol, ev: r.entry_evidence, reason: r.reject_reason || '사유 없음', riskWhy: r.risk_why, wi: wiTake(`${r.date}|${r.symbol}|${r.entry_time}`) });
    });
    plist(L).forEach(q => {
      if (out.some(d => d.kind === 'trade' && d.date === L.date && d.symbol === q.symbol && d.time === q.opened)) return;   // 막 청산돼 journal 에도 있음
      const p = v && one(plist(v), null, q.symbol), b = q.basis || null;
      out.push({ kind: 'open', date: L.date, time: q.opened, symbol: q.symbol, ev: b, odds: p && p.basis && p.basis.odds, stopRule: b && b.stopRule,
        targetR: b && b.target ? num(String(b.target).replace(/R$/i, '')) : null, qty: p && p.qty,
        maxLoss: p && num(p.entry) !== null && num(p.stop) !== null && num(p.qty) ? (num(p.entry) - num(p.stop)) * num(p.qty) : null });
    });
    return dbKeyed(out);
  }
  // 최근 것부터, 안건마다 고유 key (같은 시각·종목·종류가 둘이면 번호)
  function dbKeyed(out) {
    const seen = {};
    const fold = {};   // 같은 신호(날짜·시각·종목)로 사유만 다른 건너뜀 줄은 한 안건으로: 첫 줄에 나머지 사유를 alt 로 모음
    out = out.filter(d => { if (d.kind !== 'skip') return true; const k = [d.date, d.time, d.symbol].join('|'); if (!fold[k]) { fold[k] = d; d.alt = []; return true; } if (fold[k].reason !== d.reason && !fold[k].alt.some(a => a.reason === d.reason)) fold[k].alt.push(d); return false; });
    return out.sort((a, b) => `${b.date} ${b.time || ''}`.localeCompare(`${a.date} ${a.time || ''}`))
      .map(d => { const k = [d.date, d.time, d.symbol, d.kind].join('|'); seen[k] = (seen[k] || 0) + 1; return { ...d, key: `${k}|${seen[k]}` }; });
  }
  // trader-timemachine 판정 첫 줄의 숫자: 'at 1.65R the target has to come first in 38 % ...; it did in 30 % (target first 17.5 % vs stop first 41.8 %)'
  const dbOddsNum = o => { const m = /at ([\d.]+)R the target has to come first in ([\d.]+) %.*?it did in ([\d.]+) %(?:.*?target first ([\d.]+) % vs stop first ([\d.]+) %)?/i.exec(o || '');
    return m && { r: m[1], need: m[2], did: m[3], tgt: m[4], stp: m[5] }; };
  const DB_EXIT = { target: '목표가', stop: '손절', flat: '장마감 정리' };
  const dbR = x => num(x) === null ? '?' : rv(x);
  function dbLines(d) {
    // tech = 작은 글씨 괄호에 남길 전문 용어·원문 (큰 문구는 쉬운 말). 판단·숫자는 봇 기록 그대로
    const out = [], say = (role, stance, text, tech) => out.push({ role, stance, text, tech });
    const e = d.ev || {}, enter = d.kind !== 'skip', st = enter ? 9 : dbStage(d.reason), past = k => st > k;
    const sp = x => `${num(x) > 0 ? '+' : ''}${num(x).toFixed(2)}%`;
    const raw = String(d.reason || '').split(':')[0].trim();   // 원문 분류만 (세부 숫자는 안 보임)
    say('entry', 'neutral', `${d.symbol}를 살지 검토했어요.${e.bar ? ` 한국시간 ${kt(d.date, e.bar)}에 초반 고점을 넘었어요.` : ''}`, '5분봉 돌파 후보');
    if (enter && !d.ev) {
      say('risk', 'neutral', '봇을 다시 켤 때 이어받은 종목이라 사기 전 근거 기록이 없어요. 점검 내용은 말할 수 없어요.', '재시작으로 이어받은 포지션');
      say('entry', 'neutral', '봇은 이 종목을 갖고 있었어요.');
    } else {
      if (num(e.pctOver) !== null) say('scan', num(e.pctOver) > 0 ? 'pro' : 'con', num(e.pctOver) > 0 ? `초반 고점을 ${num(e.pctOver) < 0.5 ? '살짝 ' : ''}넘고 버텼어요 (${sp(e.pctOver)}).` : `초반 고점 대비 ${sp(e.pctOver)}에서 마감했어요.`, '5분 가격 마감 vs 장 시작 15분 고점 (5분봉 종가 vs 레인지 고가)');
      if (num(e.volX) !== null) say('scan', !num(e.minVolX) ? 'neutral' : num(e.volX) >= num(e.minVolX) ? 'pro' : 'con', `거래량은 평소의 ${num(e.volX).toFixed(2)}배예요 (${num(e.minVolX) ? `기준 ${num(e.minVolX)}배` : '기준 없음'}).`, '돌파 봉 거래량 배수');
      const o = enter ? koOdds(d.odds) : '', on = enter ? dbOddsNum(d.odds) : null;
      const onum = on ? ` 목표가 먼저인 경우 ${on.did}% (본전이려면 ${on.need}% 필요${on.tgt ? `, 전체로는 목표 먼저 ${on.tgt}% · 손절 먼저 ${on.stp}%` : ''}).` : '';
      const tmTxt = { '목표 쪽': '과거 60일을 다시 돌려 보니 목표가에 먼저 닿은 경우가 더 많았어요.', '손절 쪽': '과거 60일을 다시 돌려 보니 손절 가격에 먼저 닿은 경우가 더 많았어요.',
        '반반': '과거 60일을 다시 돌려 보니 목표와 손절이 비슷했어요.', '재현 없음': '과거 60일에 비슷한 경우가 없어 다시 돌려 보지 못했어요.' }[o];
      if (tmTxt) say('tm', o === '목표 쪽' ? 'pro' : o === '손절 쪽' ? 'con' : 'neutral', tmTxt + onum, `trader-timemachine${on ? ` · 목표 ${rv(on.r)} 기준, 한쪽에 닿은 재현 중` : ''}`);
      if (past(1)) say('budget', 'pro', d.qty ? `살 수량은 ${qty(d.qty)}주로 정했어요.` : '살 수 있는 수량은 문제없어요.', 'trader-budget');
      if (past(2)) say('risk', 'pro', `위험 점검도 통과했어요. ${d.maxLoss !== null && d.maxLoss !== undefined ? `이 거래에서 최대 ${usd(d.maxLoss)}까지 잃을 수 있고, ` : '한 번에 잃을 돈, '}종목 비중·남는 현금·오늘 손실·살 수 있는 횟수 모두 한도 안이에요.`, 'trader-risk');
      else if (st === 2) { const rw = dbRiskWhy(d.riskWhy);
        say('risk', 'con', /^risk BLOCK/.test(d.reason) ? `위험 점검에서 걸려서 사지 않았어요. ${rw.length ? rw.join('. ') + '.' : '자세한 이유는 공개 기록에 남지 않았어요.'}` : '위험 점검을 끝내지 못해 사지 않았어요.', `trader-risk · ${raw}`); }
      if (past(3)) say('scan', 'pro', num(e.tossPctOver) !== null ? `토스 가격으로 다시 봐도 초반 고점을 넘었어요 (${sp(e.tossPctOver)}).` : '토스 가격으로 다시 확인해도 문제없었어요.', '토스 1분봉 재확인');
      if (past(4)) say('news', 'neutral', d.date >= NEWS_SINCE ? '최근 24시간 뉴스에 실적 발표·거래정지 소식이 없어요.' : '이때는 사기 직전 뉴스 확인 단계가 없었어요.', d.date >= NEWS_SINCE ? '야후 헤드라인' : '');
      else if (st === 4) say('news', 'con', `${dbWhy(d.reason) || d.reason} → 사지 않아요.`, dbWhy(d.reason) ? raw : '');
      if (enter) {
        if (num(d.targetR) !== null) say('exit', 'pro', `맞으면 감수한 손실의 ${num(d.targetR)}배를 노려요 (+${num(d.targetR)}R).`, 'R = 손절까지 잃는 금액 단위');
        if (d.stopRule) say('exit', 'con', '틀리면 정해 둔 손절 가격에서 팔아 감수한 만큼 잃어요 (-1R).', `손절 규칙 ${d.stopRule}`);
      } else if (st !== 2 && st !== 4) { const pre = DB_PRE.find(([re]) => re.test(d.reason));
        if (pre) say(pre[1], 'con', pre[2], pre[3]); else say(st === 7 ? 'order' : st === 1 ? 'budget' : st === 3 ? 'scan' : /^exit/.test(d.reason) ? 'exit' : 'entry', 'con', `건너뛴 이유: ${dbWhy(d.reason) || d.reason}.`, dbWhy(d.reason) ? raw : ''); }
      say('entry', 'neutral', enter ? '결론은 사는 거예요. 규칙 점검을 모두 통과했어요.' : d.reason === '주문 상태 모름' ? '주문은 냈지만 됐는지 확인이 안 돼 건너뜀으로 적었어요. 체결됐는지는 토스에서 다시 확인해요.'
        : `결론은 보류예요. ${st >= 0 ? `${DB_STAGE_KO[st]}에서 멈췄어요.` : `${dbWhy(d.reason) || d.reason}.`}`, enter ? '' : raw);
    }
    // 복기 (청산 뒤 journal 값 그대로, 찬반에는 안 셈)
    if (d.kind === 'trade') {
      say('entry', 'neutral', `복기: ${dbSize(d.pnlR)} 끝났어요 (${dbR(d.pnlR)}). 갖고 있는 동안 가장 나빴을 때 ${dbR(d.maeR)}, 가장 좋았을 때 ${dbR(d.mfeR)}.`,
        `${d.exitTime ? `한국 ${kt(d.date, d.exitTime)} ` : ''}${DB_EXIT[d.exitReason] || d.exitReason || '청산'} · 최대 불리/유리`);
      if (d.bad) say('risk', 'neutral', `규칙을 어긴 기록이 있어요: ${d.bad}`);
    }
    if (d.wi) say('entry', 'neutral', `복기: 샀다면 ${dbSize(d.wi.pnl_r)} 끝났을 거예요 (${dbR(d.wi.pnl_r)}). 가장 나빴을 때 ${dbR(d.wi.mae_r)}, 가장 좋았을 때 ${dbR(d.wi.mfe_r)}. 그날 가격으로 다시 계산한 것이고 실제 거래는 아니에요.`,
      `${d.wi.exit_time ? `한국 ${kt(d.date, d.wi.exit_time)} ` : ''}${DB_EXIT[d.wi.exit_reason] || d.wi.exit_reason} · 그날 봉 재현`);
    return out;
  }
  let dbPick = null, dbDay = null, dbRun = 0;
  let dbS = null;   // 지금 토론 장면: people [담당 번호, 열, 행, 방향, 서 있음], spk 대사마다 말하는 사람 (people 번호)
  // 회의실 그림 + 차트 액자 + 캐릭터. sp = 말하는 사람 (-1 없음), t = 프레임
  function dbDraw(cv, sp, t, S) {
    const g = cv.getContext('2d'), I = TD_IM;
    g.setTransform(OF_X, 0, 0, OF_X, -DB_X * OF_X, 0); g.imageSmoothingEnabled = false;
    if (!TD_BG) tdBg();
    g.drawImage(TD_BG, 0, 0);
    const list = [], put = (s, x, y, key) => list.push([key, () => { g.drawImage(I[s], x, y); if (s === 'chart') tdTv(g, x, y, t); }]);
    put('chart', 908, 4, 0); put('plant', 776, 92, 196); put('plant', 1140, 92, 196); put('table', 862, 204, 291);
    const at = S.people.map(([i, c, r, f, stand], k) => ({ i, f, stand, k, x: c * 16 + 8, y: r * 16 + 12 - (k === sp && Math.floor(t / 8) % 2 ? 2 : 0) }));
    TD_MEET.forEach(([c, r, f]) => { const im = I[{ down: 'chair-s', up: 'chair', right: 'chair-e', left: 'chair-w' }[f]];
      if (!S.people.some(p => !p[4] && p[1] === c && p[2] === r)) list.push([r * 16 + 12, () => g.drawImage(im, c * 16 + 8 - (im.width >> 1), r * 16 + 12 - im.height)]); });
    at.forEach(({ i, f, stand, x, y }) => { const [col, row] = !stand ? [TD_ROW[f], 5] : f === 'down' ? [5, 5] : [0, TD_ROW[f]];
      list.push([y, () => { if (stand) { g.fillStyle = 'rgb(0 0 0 / .25)'; g.beginPath(); g.ellipse(x, y - 2, 22, 7, 0, 0, 7); g.fill(); }
        g.drawImage(I[TD_CAST[i]], col * 192, row * 192, 192, 192, x - 96, y - 178, 192, 192); }]); });
    list.sort((a, b) => a[0] - b[0]).forEach(([, f]) => f());
    if (sp >= 0) { const X = at[sp].x, Y = at[sp].y, x = X + 64 > DB_X + DB_W ? X - 64 : X + 28, y = Y - 108;   // 말풍선 (오피스 회의와 같은 점 세 개)
      g.fillStyle = '#fff8e7'; g.fillRect(x, y, 36, 24); g.fillRect(x + 4, y + 24, 8, 4);
      g.fillStyle = '#1f2a44'; [4, 16, 28].forEach((d, k) => { if (Math.floor(t / 8) % 4 > k) g.fillRect(x + d, y + 8, 4, 8); }); }
    pxTags(cv, DB_W, at.map(p => ({ o: p.y, x: p.x - DB_X, y: p.y - (p.stand ? 104 : 116), b: p.y + 6, cls: p.k === sp ? 'say' : '' })), true);
  }
  // 대사 하나 1.4초: 아래 대화 첫 줄의 CSS 애니메이션 시작 시각에 맞춤 (화면 밖이어도 같은 박자). 다 끝났거나 동작 줄이기면 정지 그림 한 번만
  function dbFrame(cv, ts, S) {
    if (!cv || !S || !cv.offsetParent) return;
    if (!TD_IM) tdLoad();
    if (!TD_OK) return;
    const b = cv.getBoundingClientRect(); if (b.bottom < 0 || b.top > innerHeight) return;
    if (ofReduce() || cv.closest('.db').classList.contains('db-done')) {
      if (cv.dataset.drawn !== String(cv.clientWidth)) { dbDraw(cv, -1, 0, S); cv.dataset.drawn = String(cv.clientWidth); }
      return;
    }
    if (ts - (cv._last || 0) < 33) return;
    const l1 = cv._t0 ? null : cv.closest('.db').querySelector('.db-line'), a = l1 && l1.getAnimations ? l1.getAnimations()[0] : null;
    cv._last = ts; cv._t0 = cv._t0 || (a && a.startTime !== null ? a.startTime : ts); cv.dataset.drawn = '';
    const i = Math.floor((ts - cv._t0) / 1400);
    dbDraw(cv, i < S.spk.length ? S.spk[i] : -1, Math.floor((ts - cv._t0) / 33), S);
  }
  const DB_OPEN_KEY = 'db-open';   // 접힌 상태를 브라우저에 기억
  // 한 번 끝까지 나온 안건은 다시 그려도(데이터 갱신·탭 전환·접었다 펴기·새로고침) 애니메이션 없이 다 보인 상태로. 최근 50개 기억
  const DB_SEEN_KEY = 'db-seen';
  const dbSeen = () => { try { return JSON.parse(localStorage.getItem(DB_SEEN_KEY)) || []; } catch (e) { return []; } };
  const dbMark = (k, on) => { try { const a = dbSeen().filter(x => x !== k); if (on) a.push(k); localStorage.setItem(DB_SEEN_KEY, JSON.stringify(a.slice(-50))); } catch (e) {} };
  const dbOpen = () => { try { return localStorage.getItem(DB_OPEN_KEY) !== '0'; } catch (e) { return true; } };
  const DB_DAYS = 10;   // 고를 수 있는 최근 거래일 수
  // 회의실 장면 + 찬반 게이지 + 대사: 단타 토론룸과 반반 회의록(39-league.js)이 같이 씀. names = 이름표를 바꿀 담당
  function dbRoom(lines, id, color, names = {}) {
    const nm = r => names[r] || OF_TAG[DB_ROLES[r]];
    let p = 0, c = 0;
    const g = lines.map(l => { p += l.stance === 'pro'; c += l.stance === 'con'; return p + c ? Math.round(p / (p + c) * 100) : 50; });
    const tag = l => l.role === 'entry' && l.stance === 'neutral' ? ['mod', '사회'] : [l.stance, { pro: '찬성', con: '반대', neutral: '중립' }[l.stance]];
    // 자리: 진입 타이머(사회)는 앞 벤치 가운데 (스스로 찬반을 말한 안건이면 그쪽 자리), 나머지는 이 안건에서 한 말의 찬반이 많은 쪽 (같으면 가운데 벤치)
    const roles = [...new Set(lines.map(l => l.role))].filter(r => r !== 'entry'), free = { pro: [...DB_SEATS.pro], con: [...DB_SEATS.con], mid: [...DB_SEATS.mid] };
    const lean = r => { const n = s => lines.filter(l => l.role === r && l.stance === s).length; return n('pro') > n('con') ? 'pro' : n('con') > n('pro') ? 'con' : 'mid'; };
    const el0 = lean('entry');
    const people = [{ role: 'entry', side: 'mod', seat: el0 === 'mid' ? [61, 19, 'up'] : free[el0].shift() }, ...roles.map(r => {
      const want = lean(r), from = [want, 'mid', 'pro', 'con'].find(k => free[k].length);
      return { role: r, side: from === 'mid' ? 'mod' : from, seat: free[from].shift() }; })];
    const who = r => people.find(x => x.role === r);
    const S = { people: people.map(x => [DB_ROLES[x.role], ...x.seat]), spk: lines.map(l => people.indexOf(who(l.role))) };
    const av = r => `<i class="db-av" style="background-image:url(${OF_ART}topdown/v2/${TD_CAST[DB_ROLES[r]] === 'analyst' && TD_NEW_ANALYST ? 'analyst-new' : TD_CAST[DB_ROLES[r]]}.png)" aria-hidden="true"></i>`;
    const talk = lines.map((l, i) => { const [cls, word] = tag(l), side = l.stance === 'neutral' ? who(l.role).side : l.stance;
      const say = `<div class="db-say"><div class="db-who"><b>${nm(l.role)}</b><span class="db-tag ${cls}">${word}</span></div><p class="db-b ${cls}">${esc(l.text)}${l.tech ? ` <small class="db-tech">(${esc(l.tech)})</small>` : ''}</p></div>`;
      return `<div class="db-line ${side}" style="--i:${i}">${side === 'con' ? say + av(l.role) : av(l.role) + say}</div>`; }).join('');
    const seated = s => people.filter(x => (x.role === 'entry' && el0 !== 'mid' ? el0 : x.side) === s).map(x => nm(x.role)).join('·') || '없음';
    const scene = `<div class="of-scene db-scene"${OF_US.fail ? ' hidden' : ''}><canvas id="${id}" width="${DB_W * OF_X}" height="${DB_H * OF_X}" role="img" aria-label="토론룸 회의 테이블: 찬성 쪽 ${seated('pro')}, 반대 쪽 ${seated('con')}, 가운데 ${seated('mod')} (진입 타이머가 사회)"></canvas>
      <div class="db-sign pro" aria-hidden="true">찬성</div><div class="db-sign con" aria-hidden="true">반대</div>
      <div class="of-tags" style="--m:${color}" aria-hidden="true">${people.map(x => { const i = DB_ROLES[x.role], m = x.role === 'entry' ? '·사회' : ''; return `<span style="--c:${DESKS[i][2]}" data-s="${names[x.role] || OF_TAG_S[i]}${m}"><b>${nm(x.role)}${m}</b></span>`; }).join('')}</div></div>`;
    return { S, p, c, html: `${scene}
      <div><div class="db-gl"><span style="color:var(--sell)">찬성</span><span style="font-weight:600">찬성·반대 근거</span><span style="color:var(--buy)">반대</span></div>
        <div class="db-g" role="img" aria-label="찬성·반대 근거, 최종 찬성 ${p} 대 반대 ${c}">${g.map((w, i) => `<i style="--i:${i};--w:${w}%"></i>`).join('')}</div></div>
      <div class="db-talk">${talk}</div>` };
  }
  function debateHtml(L, v, K) {
    const kr = !!K, tm = kr ? (dt, t) => t || '' : kt, why = kr ? krWhy : dbWhy, EX = kr ? KR_EXIT : DB_EXIT, zone = kr ? '서울' : '한국';   // 국장: 시각은 서울 그대로, 사유·청산 문구는 국장 것
    const all = kr ? krDecisions(K) : dbDecisions(L, v);
    if (!all.length) return `<section class="card db" id="dt-debate"><h2>토론룸</h2><p class="muted" style="margin:0">아직 매수·건너뛰기 판단 기록이 없어요</p></section>`;
    const days = [...new Set(all.map(x => x.date))].slice(0, DB_DAYS), day = days.includes(dbDay) ? dbDay : days[0];
    const list = all.filter(x => x.date === day), d = list.find(x => x.key === dbPick) || list.find(x => x.time) || list[0], lines = dbAi((kr ? krDbLines(d, K) : dbLines(d)).concat((d.alt || []).map(a => ({ role: 'entry', stance: 'con', text: `같은 신호의 다른 건너뛴 이유: ${why(a.reason) || a.reason}.` }))), d, ((kr ? K : L) || {}).ai), enter = d.kind !== 'skip';
    const dayStat = dt => { const xs = all.filter(x => x.date === dt), tr = xs.filter(x => x.kind === 'trade'), op = xs.filter(x => x.kind === 'open').length;
      const R = tr.reduce((a, x) => a + (num(x.pnlR) || 0), 0), w = tr.filter(x => num(x.pnlR) > 0).length;
      const ws = [...new Set(xs.map(x => x.wi).filter(Boolean))].map(w => num(w.pnl_r)).filter(x => x !== null), wR = ws.reduce((a, b) => a + b, 0);
      return `매수 ${tr.length + op}${op ? `(보유 ${op})` : ''} · 건너뜀 ${xs.filter(x => x.kind === 'skip').length}${ws.length ? ` (샀다면 ${dbR(wR)})` : ''}${tr.length ? ` · ${w}승 ${tr.length - w}패 · 합계 ${dbR(R)}` : ''}`; };
    // 뉴욕 거래일 하루 = 한국 그날 밤 ~ 다음 날 아침
    const dayLabel = dt => kr ? `서울 ${md(dt)} 장 · ${dayStat(dt)}` : `뉴욕 ${md(dt)} 장 (한국 ${md(new Date(Date.parse(dt) + 864e5).toISOString().slice(0, 10))} 아침) · ${dayStat(dt)}`;
    const room = dbRoom(lines, 'dbc', kr ? '#e8546a' : '#3d7bd9'), { p, c } = room;
    dbS = room.S;
    const did = d.kind === 'open' ? '샀고 지금 갖고 있어요' : d.kind === 'trade' ? '샀어요' : d.reason === '주문 상태 모름' ? '주문이 됐는지 확인이 안 돼 따로 적었어요 (토스에서 다시 확인, 결과는 최근 거래 참고)' : '사지 않았어요';
    const result = d.wi && num(d.wi.pnl_r) === null ? '샀다면: 계산 불가 (진입가·손절·목표가 나오지 않은 후보)' : d.wi ? `샀다면 ${dbSize(d.wi.pnl_r)} 끝났을 거예요 <b class="${sign(d.wi.pnl_r)}">${dbR(d.wi.pnl_r)}</b> · 가장 나빴을 때 ${dbR(d.wi.mae_r)}, 가장 좋았을 때 ${dbR(d.wi.mfe_r)} · ${esc(EX[d.wi.exit_reason] || d.wi.exit_reason)}${d.wi.exit_time ? ` ${zone} ${esc(tm(d.date, d.wi.exit_time))}` : ''} · 그날 가격으로 다시 계산, 실제 거래 아님` : d.kind === 'trade' ? `결과: ${dbSize(d.pnlR)} 끝났어요 <b class="${sign(d.pnlR)}">${dbR(d.pnlR)}</b> · 가장 나빴을 때 ${dbR(d.maeR)}, 가장 좋았을 때 ${dbR(d.mfeR)} · ${esc(EX[d.exitReason] || d.exitReason || '청산')}${d.exitTime ? ` ${zone} ${esc(tm(d.date, d.exitTime))}` : ''}` : '';
    const label = x => `${x.time ? `${tm(x.date, x.time)} ` : ''}${x.symbol} · ${x.kind === 'skip' ? `건너뜀 (${[x, ...(x.alt || [])].map(m => why(m.reason) || m.reason).join(' · ')})${x.wi ? ` → ${kr ? krWiTxt(x.wi) : `샀다면 ${dbR(x.wi.pnl_r)}`}` : ''}` : x.kind === 'open' ? '매수 (보유 중)' : `매수 → ${EX[x.exitReason] || x.exitReason || '청산'} ${dbR(x.pnlR)}`}`;
    const done = dbSeen().includes(d.key);
    if (!done) {   // 이번이 처음: 다 나오면 끝난 상태로 고정 (그 사이 다른 안건으로 바뀌었으면 건드리지 않음)
      dbMark(d.key, true);
      const run = dbRun;   // 그 사이 '다시 보기'를 또 눌렀으면 이 타이머가 새 재생을 끊지 않게
      setTimeout(() => { const n = el('dt-debate'); if (n && run === dbRun && n.dataset.key === d.key) n.querySelector('.db').classList.add('db-done'); }, (lines.length + 1) * 1400);
    }
    const sig = [d.key, dbRun, all.map(x => x.key).join(','), lines.map(l => l.text).join('/'), did].join('#');
    return `<section class="card" id="dt-debate" data-key="${esc(d.key)}" data-sig="${esc(sig)}" aria-label="토론룸, 규칙 판단 기록"><details id="dbFold"${dbOpen() ? ' open' : ''}>
      <summary class="db-sum"><h2 style="margin:0;display:inline">토론룸 · 안건 ${esc(d.symbol)}</h2> <small class="muted">${esc(dayStat(day))} · 눌러서 접기/펼치기</small></summary><div class="db${done ? ' db-done' : ''}">
      <div class="ctl"><label for="dbDay">날짜</label><span class="db-sel"><span aria-hidden="true">${esc(dayLabel(day))}</span><select id="dbDay">${days.map(x => `<option value="${esc(x)}"${x === day ? ' selected' : ''}>${esc(dayLabel(x))}</option>`).join('')}</select></span></div>
      <div class="ctl"><label for="dbPick">판단 <small>(${zone} 시각)</small></label><span class="db-sel"><span aria-hidden="true">${esc(label(d))}</span><select id="dbPick">${(opt => opt(list.filter(x => x.time)) + (nt => nt.length ? `<optgroup label="신호 시각 없이 건너뜀 (${nt.length}건)">${opt(nt)}</optgroup>` : '')(list.filter(x => !x.time)))(xs => xs.map(x => `<option value="${esc(x.key)}"${x.key === d.key ? ' selected' : ''}>${esc(label(x))}</option>`).join(''))}</select></span>
        <button type="button" class="ghost" id="dbAgain">다시 보기</button></div>
      <div class="db-strip"><b>규칙 판단 기록</b><small>봇이 ${kr ? '국장 규칙대로 (모의) ' : '규칙대로 '}남긴 판단 근거 · 'AI' 표시만 Claude 토론</small></div>
      ${room.html}
      <div class="db-verdict" style="--i:${lines.length}"><b class="db-stamp ${enter ? 'go' : ''}">${enter ? '매수' : d.reason === '주문 상태 모름' ? '모름' : '보류'}</b>
        <div><b>결론 · 찬성 근거 ${p}개 : 반대 근거 ${c}개</b><small>봇이 실제로 한 것: ${esc(did)}</small>${result ? `<small>${result}</small>` : ''}</div></div>
    </div></details></section>`;
  }

