  // ---- 단타 탭: 금액이라 secret.daytrade (잠금 해제해야 보임). 단타를 안 켰으면 탭 버튼도 숨김
  // journal 집계: 셋업·시간대·돌파 %·거래량 배수·손절 규칙·목표 R 별 표본·승률·평균 R, 누적 R 곡선과 최대 낙폭
  // 봇 기록의 시각은 뉴욕 기준(거래일 + HH:MM) → 화면은 한국 시각. 서머타임은 브라우저 시간대 정보로 판단
  function kt(date, t) {
    const m = /^(\d\d):(\d\d)/.exec(t || ''), d = /^(\d{4})-(\d\d)-(\d\d)/.exec(date || '');
    if (!m || !d) return t || '';
    for (const off of [4, 5]) {
      const u = Date.UTC(+d[1], d[2] - 1, +d[3], +m[1] + off, +m[2]);
      if (+new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', hour: '2-digit', hourCycle: 'h23' }).format(u) === +m[1])
        return new Date(u + 9 * 3600e3).toISOString().slice(11, 16);
    }
    return t;
  }

  // 'R'(질 때 잃는 돈의 배수)을 쉬운 말로: 잠금 풀면 1건 최대 손실(dtRUsd) 기준 대략 달러, 아니면 '배'. 국장(kr)은 예전 R 그대로
  let dtRUsd = null;
  function rv(x, kr = dtMarketNow() === 'kr', d = 2) {   // 토론방 dbR 처럼 두 시장이 같이 쓰는 곳은 지금 보는 시장으로
    const n = Number(x);
    if (x === null || x === undefined || x === '' || !Number.isFinite(n)) return esc(x ?? '');
    if (kr) return `${n > 0 ? '+' : ''}${n.toFixed(d)}R`;
    const sg = n > 0 ? '+' : n < 0 ? '-' : '';
    const r = `${Math.abs(n).toFixed(1)}R`;   // 금액 먼저, R 은 괄호 (비밀번호 전엔 R 만). '배'는 거래량 배수에만
    return dtRUsd ? `${sg}$${Math.round(Math.abs(n) * dtRUsd).toLocaleString('en-US')} (${r})` : `${sg}${r}`;
  }
  const rtx = (t, kr = false) => kr ? t : String(t).replace(/([+-]?\d+(?:\.\d+)?)R\b/g, (_, x) => rv(x));   // 봇이 쓴 문장 속 '0.50R'
  const rUnit = kr => kr ? ' (R)' : '';
  const rNote = () => dtRUsd ? `손익은 1건 최대 손실 $${dtRUsd} 기준 대략 금액, 괄호는 R (실제 금액은 '최근 거래' 표)` : '손익은 R (질 때 잃는 돈 1건 최대 손실의 몇 배) · 비밀번호 넣으면 달러로 보여요';
  const STOPW = { 'or-mid': '개장 15분 범위 중간', 'or-low': '개장 15분 범위 아래', 'atr:1': '평균 변동폭 1배 아래', 'day-low': '그날 저점 (15:55까지만 감시)' };
  const ruleTxt = (stop, target) => { const r = /^([\d.]+)R$/i.exec(String(target || ''));
    return `손절 ${esc(STOPW[stop] || stop || '?')} · ${r ? `익절은 손절까지 거리의 ${esc(r[1])}배${dtRUsd ? ` (이기면 약 +$${Math.round(r[1] * dtRUsd)})` : ''}` : target === 'next-open' ? '15:00 매수 → 다음 거래일 시가 매도 (목표가 없음)' : `익절 ${esc(target || '?')}`}`; };

  // 긴 경과 시간 (분이 아니라 시간·일로) + 한국 요일·시각. 휴장 때 '2191분 전' 대신 '1일 12시간 전'
  function agoLong(sec) { const m = Math.floor(sec / 60), h = Math.floor(m / 60); return sec < 60 ? `${sec}초` : m < 60 ? `${m}분 ${sec % 60}초` : h < 24 ? `${h}시간 ${m % 60}분` : `${Math.floor(h / 24)}일 ${h % 24}시간`; }
  const wdHm = t => { const p = Object.fromEntries(new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', weekday: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).formatToParts(new Date(t)).map(x => [x.type, x.value])); return `${p.weekday} ${p.hour}:${p.minute}`; };
  const CLOSED_SEC = 6 * 3600;   // 마지막 확인이 이만큼 지났으면 장이 닫힌 것 (주말·휴장일·밤)
  // 감시 현황 라이브 표시: 마지막 스캔(한국 시각)·몇 초 전·다음 스캔까지, 늦거나 멈추면 색이 바뀜. 1초마다 이 줄만 다시 씀
  function dtPulseHtml() {
    const W = data && data.daytradeLog && data.daytradeLog.watch;
    if (!W || !W.atIso) return '';
    const now = Date.now(), at = Date.parse(W.atIso), until = W.until ? Date.parse(W.until) : null;
    const live = dtLiveAt && now - dtLiveAt < 60000, slack = live ? 90 : 600;   // 공개본은 올림(≤5분)+GitHub 캐시(≤5분)만큼 늦음
    const age = Math.max(0, Math.round((now - at) / 1000)), hms = t => new Date(t).toLocaleTimeString('en-GB', { timeZone: 'Asia/Seoul', hourCycle: 'h23' });
    const dur = agoLong, ago = `${dur(age)} 전`;
    const next = Math.floor(at / 300e3) * 300e3 + 300e3 + 5e3 + (W.scanSec || 0) * 1000;   // 다음 봉 종료 + 5초 + 이번 스캔 시간
    const ended = until && now > until + 120e3, last = until && next > until + 60e3;   // 진입 시간(until)이 지나면 스캔은 원래 멈춤
    const state = ended ? 'idle' : age > 900 + slack ? 'bad' : age > 300 + slack || W.note === 'late' || (W.scanSec || 0) > 45 ? 'warn' : 'ok';
    if (ended && age > CLOSED_SEC) return `<span class="pill idle">휴장</span> <span class="mono">마지막 스캔 ${wdHm(at)}</span> <span class="muted">(${agoLong(age)} 전)</span>`;
    const label = { ok: '도는 중', warn: '늦음', bad: '멈춘 듯', idle: '오늘 확인 끝' }[state];
    const nx = ended || last ? `오늘 스캔은 한국 ${hms(until).slice(0, 5)}까지` : next > now ? `다음 스캔 ${hms(next)} 무렵 (${dur(Math.ceil((next - now) / 1000))} 후)`
      : live ? '다음 스캔 결과 기다리는 중' : '다음 결과 올라오는 중';
    return `<span class="pill ${state}">${label}</span> <span class="mono">마지막 스캔 ${hms(at)}</span> <span class="muted">(${ago})</span>
      ${Number.isFinite(W.scanSec) ? `· <span class="mono ${W.scanSec > 45 ? 'down' : ''}">스캔 ${Number(W.scanSec)}초</span><span class="muted">/60초</span>` : ''} · <span class="muted">${nx}</span>
      <span class="muted">· ${live ? '실시간' : '공개본 (최대 약 10분 늦음)'}</span>`;
  }
  setInterval(() => { const b = document.getElementById('dt-pulse'); if (b && !document.hidden) b.innerHTML = dtPulseHtml(); }, 1000);

  // 주간 규칙 제안 + 사기 직전 AI 의견 점수 (공개 daytradeLog / krtradeLog). 제안만, 적용은 사용자가
  function weeklyCard(L, kr = false) {
    const w = L && L.weekly, s = L && L.aiScore, av = x => x.n ? `${x.n}건 평균 ${rv(x.avgR, kr)}` : '0건';
    return `<section class="card"><h2>주간 규칙 제안 <small class="muted">${w ? esc(w.week) : '토요일마다'} · 항목별 30건 이상만 · 자동으로 바꾸지 않음</small></h2>
      ${w ? `<ul style="margin:0;padding-left:18px;font-size:0.85rem">${w.notes.map(n => `<li class="${/^제안:|^검토 제안/.test(n) ? '' : 'muted'}">${rtx(esc(n), kr)}</li>`).join('')}</ul>` : '<p class="muted" style="margin:0">아직 주간 점검 기록이 없어요</p>'}
      ${s ? `<p class="muted" style="margin:8px 0 0;font-size:0.85rem">사기 직전 AI 의견: ${s.n}건 중 ${s.hits}건 맞음 (진입 ${av(s.go)} · 보류 ${av(s.skip)}) · 의견만 내고 매매는 규칙대로 · 진입 의견은 이익, 보류 의견은 손실·본전이면 맞음${s.n < s.minSamples ? ' · 표본 부족' : ''}</p>` : ''}</section>`;
  }

  // ---- 오늘 갭 판단 + 실전·모의 비교 표. 공개 데이터는 % 만, 금액·종목은 잠금 해제(v)했을 때만
  const labOpen = new Set(), GAP_MIN_PCT = 2;
  const nyDay = () => new Date().toLocaleDateString('en-CA', { timeZone: 'America/New_York' });
  const isWd = d => ![0, 6].includes(new Date(d + 'T12:00:00Z').getUTCDay());
  const nextWd = d => { const t = new Date(d + 'T12:00:00Z'); do t.setUTCDate(t.getUTCDate() + 1); while (!isWd(t.toISOString().slice(0, 10))); return t.toISOString().slice(0, 10); };
  function nyAt(date, t) {   // 뉴욕 date t(HH:MM) 의 실제 시각(ms). 서머타임은 브라우저 시간대 정보로 판단 (kt 와 같은 방식)
    const m = /^(\d\d):(\d\d)/.exec(t || ''), d = /^(\d{4})-(\d\d)-(\d\d)/.exec(date || '');
    if (!m || !d) return NaN;
    for (const off of [4, 5]) {
      const u = Date.UTC(+d[1], d[2] - 1, +d[3], +m[1] + off, +m[2]);
      if (+new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', hour: '2-digit', hourCycle: 'h23' }).format(u) === +m[1]) return u;
    }
    return NaN;
  }
  const kh = t => new Date(t).toLocaleTimeString('en-GB', { timeZone: 'Asia/Seoul', hourCycle: 'h23' }).slice(0, 5);
  const GAP_NOTE = { late: '봇이 늦게 깨어 오늘은 건너뛰었어요', paused: '신규 진입이 멈춘 상태라 판단하지 않았어요', max_trades: '오늘 진입을 이미 해서 판단하지 않았어요',
    no_open: 'SOXX 09:30 시가를 못 받아 건너뛰었어요', no_daily: '전날 일봉을 못 받아 건너뛰었어요' };
  // 다음 판단 시각 (휴장일은 몰라서 주말만 건너뜀: 휴장이면 그다음 날로 밀림)
  function nextSlot(slot, done) {
    const td = nyDay(); let d = td;
    if (!isWd(td) || done || nyAt(td, slot) <= Date.now()) d = nextWd(td);
    return wdHm(nyAt(d, slot));
  }
  // 오늘 갭 판단 한 줄 (SOXX 시가 갭 %, 기준, 전날 MACD 방향, 신호·주문 여부)
  function gapLine(L) {
    const td = nyDay(), g = L.date === td ? L.gap : null;
    if (!g) return { pill: ['idle', '판단 전'], text: `오늘 판단은 ${nextSlot('09:31', false)} 에 해요 (뉴욕 09:31)` };
    if ((g.gapPct === null || g.gapPct === undefined) && !g.note) return { pill: ['idle', '판단 중'], text: '지금 판단하는 중이에요' };
    if (g.gapPct === null || g.gapPct === undefined) return { pill: ['warn', '건너뜀'], text: GAP_NOTE[g.note] || esc(g.note || '판단하지 못했어요') };
    const big = Math.abs(num(g.gapPct)) >= GAP_MIN_PCT, dir = g.macd > 0 ? '위' : '아래';
    const gap = `SOXX 시가 갭 <b class="mono ${sign(g.gapPct)}">${pct(g.gapPct, 1)}</b> (기준 ±${GAP_MIN_PCT}%) · 전날 MACD ${dir}`;
    if (!g.side) return { pill: ['idle', '신호 없음'], text: `${gap} → ${big ? '갭은 컸지만 MACD 방향이 달라 ' : '기준 미달이라 '}신호 없음 · 주문 없음` };
    return { pill: [L.entries > 0 ? 'ok' : 'warn', L.entries > 0 ? '주문함' : '신호 있음'],
      text: `${gap} → ${g.side > 0 ? '상승 갭 따라가기 (롱 ETF 매수)' : '하락 갭 따라가기 (인버스 ETF 매수)'} · ${L.entries > 0 ? '주문 냈어요' : '주문은 안 났어요 (건너뜀 사유 참고)'}` };
  }
  const gapCard = L => { if (!L || !L.gapFollow) return '';
    const g = gapLine(L);
    return `<section class="card"><h2>오늘 갭 판단 <small class="muted">${L.date ? md(L.date) : ''} · 한국 ${esc(kh(nyAt(nyDay(), '09:31')))} 에 하루 한 번</small> <span class="pill ${g.pill[0]}">${g.pill[1]}</span></h2>
      <p style="margin:0;font-size:0.9rem">${g.text}</p></section>`; };
  const reasonCounts = (xs, show) => { const m = new Map(); xs.forEach(x => { const k = `${show(x)}`; m.set(k, (m.get(k) || 0) + 1); });
    return [...m].map(([k, n]) => `${k}${n > 1 ? ` × ${n}` : ''}`); };
  function compareHtml(L, v) {
    if (!L) return '';
    const td = nyDay(), now = Date.now(), lock = !v, SL = new Map(((v && v.labs) || []).map(x => [x.name, x]));
    const todayN = (date, n) => date === td ? n : 0;   // 엔진 날짜가 지난 거래일이면 오늘 진입은 0
    const money = (amt, p, D) => D && D.date !== td ? '–' : lock ? pct(p, 1) : `${usd(amt)} <small class="${sign(p)}">${pct(p, 1)}</small>`;
    const posTxt = (ps, kr) => ps.length ? `<ul style="margin:2px 0;padding-left:16px">${ps.map(q => `<li>${q.symbol ? `<strong>${esc(q.symbol)}</strong> ${qty(q.qty)}주 · 진입 ${usd(q.entry)} · 현재 ${usd(q.last)} · 손절 ${usd(q.stop)}` : `1종목`} <span class="muted">· 한국 ${esc(/T/.test(q.opened || '') ? kh(Date.parse(q.opened)) : kt(td, q.opened) || '?')} 진입</span></li>`).join('')}</ul>` : '없음';
    const skipTxt = (xs, sym) => xs.length ? `<ul style="margin:2px 0;padding-left:16px">${reasonCounts(xs, k => `${k.at ? `${kt(td, k.at)} ` : ''}${sym && k.symbol ? `${esc(k.symbol)} · ` : ''}${esc(dbWhyTxt(k.reason))}`).map(t => `<li>${t}</li>`).join('')}</ul>` : '없음';
    const retest = x => { const s = nyAt(td, '09:50'), e = nyAt(td, '12:00');
      return isWd(td) && now < s ? wdHm(s) : isWd(td) && now < e ? `5분마다 · 다음 ${kh(Math.ceil((now - 5000) / 300e3) * 300e3 + 5000)}` : nextSlot('09:50', true); };
    const open = (D, n) => D.date === td ? n : 0;
    const rows = [];
    const lp = plist(v || L).map(q => lock ? { opened: q.opened } : q);
    rows.push({ key: 'gap', name: '실전 (갭)', mock: false, book: money(v && v.equity, L.pct), ent: `${todayN(L.date, L.entries)}/${L.maxTrades}`,
      day: money(v && v.todayPnl, L.todayPct, L), pos: lp.length, next: lp.length ? `${wdHm(nyAt(td, '15:58'))} 정리` : L.gapFollow ? nextSlot('09:31', L.gapDone && L.date === td) : '–',
      body: [['보유', posTxt(lp)], ['감시 현황', gapLine(L).text], ['건너뛴 후보', skipTxt(L.date === td ? (L.skipped || []) : [], !lock)]] });
    [['retest', '되돌림 (retest)'], ['lasthour', '마지막 1시간 (lasthour)']].forEach(([id, label]) => {
      const x = ((L.labs || []).find(q => q.name === id)); if (!x) return;
      const s = SL.get(id), ps = s ? s.positions : x.positions, sk = s ? s.skipped : x.skipped, n = todayN(x.date, x.entries);
      const hold = ps.length, next = id === 'lasthour' ? (hold ? `${wdHm(nyAt(isWd(td) && now < nyAt(td, '09:30') ? td : nextWd(td), '09:30'))} 시가 매도` : nextSlot('15:00', false)) : retest(x);
      const watch = id === 'lasthour' ? `한국 ${esc(kh(nyAt(td, '15:00')))} (뉴욕 15:00) 에 한 번 판단해요 · 그 전엔 기록이 안 바뀌는 게 정상`
        : `5분 봉마다 되돌림 확인 (뉴욕 12:00까지) · 마지막 확인 봉 ${x.lastBar ? `한국 ${esc(kt(td, x.lastBar))}` : '아직 없음'} · 되돌림 기다리는 후보 ${open(x, x.pend)}종목`;
      rows.push({ key: id, name: label, mock: true, book: money(s && s.equity, x.pct), ent: `${n}/${x.maxTrades}`, day: money(s && s.todayPnl, x.todayPct, x), pos: hold, next,
        body: [['보유', posTxt(ps)], ['감시 현황', `${watch} · <span class="muted">마지막 기록 한국 ${esc(kh(Date.parse(x.updatedAt)))}</span>`], ['건너뛴 후보', skipTxt(x.date === td ? sk : [], !lock)]] });
    });
    return `<section class="card"><h2>실전·모의 비교 <small class="muted">장부 ${lock ? '누적 %' : '금액·누적 %'} · 줄을 누르면 펼쳐져요 · 모의는 가상 장부(수수료 0.1%), 실전 아님</small></h2>
      <div class="table-wrap"><table><thead><tr><th>규칙</th><th class="num">장부</th><th class="num">오늘 진입</th><th class="num">그날 손익</th><th class="num">보유</th><th>다음 판단</th></tr></thead><tbody>
      ${rows.map(r => `<tr><td><button type="button" class="ghost" data-lab="${r.key}" aria-expanded="${labOpen.has(r.key)}">${labOpen.has(r.key) ? '▾' : '▸'} ${esc(r.name)}</button> ${r.mock ? '<span class="pill idle">모의</span>' : '<span class="pill ok">실전</span>'}</td>
        <td class="num mono">${r.book}</td><td class="num mono">${r.ent}</td><td class="num mono">${r.day}</td><td class="num mono">${r.pos ? `${r.pos}종목` : '없음'}</td><td class="mono">${r.next}</td></tr>
        ${labOpen.has(r.key) ? `<tr><td colspan="6" style="background:var(--soft);font-size:0.85rem">${r.body.map(([k, t]) => `<div style="margin:4px 0"><b>${k}</b> ${t}</div>`).join('')}</td></tr>` : ''}`).join('')}
      </tbody></table></div></section>`;
  }

  // J 없이 부르면 미장 공개 journal. 국장은 (krtradeLog.journal, true): 시각은 서울 그대로, 거래량 기록은 없음
  // laoer/daytrade/journal.py recaps() 와 같은 계산 (모의 줄만)
  function paperRecaps(rows) {
    const f = v => v === null || v === undefined || v === '' || !Number.isFinite(+v) ? null : +v, KO = { target: '목표가', stop: '손절', flat: '마감 정리', manual: '전량 매도', open: '다음 날 시가' };
    return [...new Set(rows.map(r => r.date).filter(Boolean))].map(date => {
      const T = rows.filter(r => r.date === date && r.kind === 'trade'), C = rows.filter(r => r.date === date && r.kind === 'candidate');
      const rs = T.map(r => f(r.pnl_r)).filter(x => x !== null), notes = [], why = {};
      T.forEach(r => { const who = `${r.symbol} ${r.entry_time || ''}`.trim(), pnl = f(r.pnl_r), mae = f(r.mae_r), mfe = f(r.mfe_r), slip = f(r.slippage), sg = x => (x >= 0 ? '+' : '') + x.toFixed(2);
        if (r.rule_violation) notes.push(`${who}: 규칙 위반 (${r.rule_violation})`);
        if (slip !== null && Math.abs(slip) >= 0.3) notes.push(`${who}: 체결이 신호 종가보다 ${sg(slip)}%`);
        if (mae !== null && mae <= -0.8 && r.exit_reason !== 'stop') notes.push(`${who}: 손절 근처까지 밀림 (가장 나빴을 때 ${rv(mae)})`);
        if (mfe !== null && pnl !== null && mfe >= 1 && mfe - pnl >= 1) notes.push(`${who}: 최대 ${rv(mfe)} 까지 갔다가 ${rv(pnl)} 로 끝남`); });
      C.forEach(c => { const k = c.reject_reason || '사유 없음'; why[k] = (why[k] || 0) + 1; });
      return { paper: true, date, trades: T.length, wins: rs.filter(x => x > 0).length, losses: rs.filter(x => x <= 0).length,
        totalR: rs.length ? rs.reduce((a, b) => a + b, 0).toFixed(2) : null,
        list: T.map(r => ({ symbol: r.symbol, entry: r.entry_time, exit: KO[r.exit_reason] || r.exit_reason, r: r.pnl_r ?? null })), notes, skipped: C.length,
        topReasons: Object.entries(why).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, 3).map(([reason, n]) => ({ reason, n })) };
    });
  }
  // laoer/daytrade/tuning.py volume_rows 와 같은 표본 (거래 + 샀다면 첫 줄). 판단 열은 봇 몫이라 '모의'만 적음
  function paperVolume(rows, head, row) {
    const seen = new Set(), known = [];
    rows.forEach(r => {
      if (r.kind === 'whatif') { const k = `${r.date}|${r.symbol}`; if (r.pnl_r === null || r.pnl_r === undefined || seen.has(k)) return; seen.add(k); }
      else if (r.kind !== 'trade') return;
      const x = parseFloat((r.entry_evidence || {}).volX), R = parseFloat(r.pnl_r);
      if (Number.isFinite(x) && Number.isFinite(R)) known.push([x, R]); });
    if (!known.length) return '';
    const st = (lo, hi) => { const a = known.filter(([x]) => x >= lo && x < hi).map(k => k[1]), n = a.length, s = a.reduce((p, q) => p + q, 0);
      return { n, win: n ? a.filter(v => v > 0).length / n : 0, avgR: n ? s / n : 0, totalR: s }; };
    return `<h3 style="margin:14px 0 4px;font-size:0.9rem"><span class="pill idle">모의</span> 기간 기록 <small class="muted">위 표는 실거래만 · 규칙 판단에 안 씀</small></h3>
      <div class="table-wrap"><table>${head(false)}<tbody>${[['<0.5배', -Infinity, 0.5], ['0.5–1배', 0.5, 1], ['1–1.5배', 1, 1.5], ['1.5–2배', 1.5, 2], ['≥2배', 2, Infinity]].map(([k, lo, hi]) => row(esc(k), st(lo, hi))).join('')}</tbody></table></div>
      <div class="table-wrap" style="margin-top:8px"><table>${head(true)}<tbody>${[0, 0.5, 1, 1.5, 2].map(x => row(`${x}배 이상`, st(x ? x : -Infinity, Infinity), '모의')).join('')}</tbody></table></div>`;
  }
  // 2026-12-18 에 5분봉으로 한 번 돌린 결과 (고정값). 봇 기록·주간 제안 계산과 섞지 않는다
  function backtestVolume(kr = false) {
    const t = (first, rows) => `<div class="table-wrap" style="margin-top:6px"><table><thead><tr><th>${first}</th><th class="num">건수</th><th class="num">승률</th><th class="num">평균 손익${rUnit(kr)}</th><th class="num">총 손익${rUnit(kr)}</th></tr></thead><tbody>${rows.map(([k, n, w, a, tot]) =>
      `<tr><td>${k}</td><td class="num mono">${n}</td><td class="num mono">${w}%</td><td class="num mono ${sign(a)}">${rv(a, kr)}</td><td class="num mono ${sign(tot)}">${rv(tot, kr, 1)}</td></tr>`).join('')}</tbody></table></div>`;
    const h = x => `<h4 style="margin:14px 0 0;font-size:0.85rem">${x}</h4>`, p = x => `<p class="muted" style="margin:6px 0 0;font-size:0.85rem">${x}</p>`;
    const box = (b, x) => `<div style="margin-top:10px;padding:10px;border:1px solid currentColor;border-radius:8px;font-size:0.88rem"><b>${b}</b><br>${x}</div>`;
    if (kr) return `<h3 style="margin:4px 0;font-size:0.9rem"><span class="pill idle">백테스트</span> 2026-10-19 ~ 12-17 · 44일 · 참고용</h3>
      ${p('실제 거래가 아님 · 봇은 토스 실시간 거래대금 상위 100에서 찾지만 여기는 Yahoo 5분봉으로 근사 (12-17 봇 후보 47종목 중 22종목만 겹침, 겹친 종목은 손익 부호 21/22 일치) · 수수료·매도세·미끄러짐 0.1% 포함 · 타임머신·공시·위험 점검은 빠짐 · 규칙 판단에 안 씀')}
      ${box('결론: 기준은 그대로 두지만 근거는 약해요 (지금 1.5배)', '아래 ① 표에서는 1.5배가 가장 나쁘고(-16.2R) 0배가 가장 덜 나빠요(-4.6R). 0·0.5·1배가 같은 126건인 건 하루 3건 상한이 먼저 차서예요. 다만 차이가 작고 앞 절반은 손실 · 뒤 절반은 이익이라 장세를 많이 타서, 기준을 바꿀 만큼의 근거도 못 돼요. 모든 돌파를 구간별로 보면(②) 거래량이 클수록 덜 나빴어요.')}
      ${h('① 기준별 · 첫 15분 평균 대비, 하루 3건')}
      ${t('기준', [['0배 이상', 126, 44, -0.04, -4.6], ['0.5배 이상', 126, 44, -0.05, -6.2], ['1배 이상', 126, 41, -0.11, -13.8], ['1.5배 이상', 117, 41, -0.14, -16.2], ['2배 이상', 104, 39, -0.10, -10.5]])}
      ${p('1.5배: 앞 22일 -0.43R, 뒤 22일 +0.16R.')}
      ${h('② 돌파 봉 거래량 구간별 · 모든 돌파')}
      ${t('구간', [['0.5배 미만', 506, 29, -0.37, -186.5], ['0.5–1배', 789, 37, -0.21, -163.4], ['1–1.5배', 379, 42, -0.08, -30.7], ['1.5–2배', 163, 40, -0.05, -8.5], ['2배 이상', 208, 41, -0.04, -8.6]])}
      ${h('③ 돌파한 시간대 (서울) · 모든 돌파')}
      ${t('시간', [['10:00 전', 1435, 38, -0.15, -221.6], ['10:00–11:30', 400, 33, -0.31, -125.1], ['11:30–13:30', 132, 29, -0.26, -34.4], ['13:30 이후', 78, 32, -0.21, -16.6]])}
      ${p('미장과 반대로 첫 한 시간이 가장 나았어요. 두 시장 규칙을 섞으면 안 되는 이유예요.')}
      ${h('④ 비용 가정에 따라 · 1.5배 이상, 하루 3건')}
      ${t('가정', [['비용 없음', 117, 44, -0.04, -4.2], ['수수료 + 매도세', 117, 41, -0.10, -11.7], ['+ 미끄러짐 0.1%', 117, 41, -0.14, -16.2]])}`;
    return `<h3 style="margin:18px 0 4px;font-size:0.9rem"><span class="pill idle">백테스트</span> 2026-10-19 ~ 12-16 · 42일</h3>
      ${p('실제 거래가 아님 · 5분봉으로 봇 규칙을 재현 · 지정가 +0.2%에 다 체결됐다고 가정 · 뉴스·주문 직전 재확인·손실 한도는 빠짐 · 규칙 판단(주간 제안)에 안 씀')}
      <div style="margin-top:10px;padding:10px;border:1px solid currentColor;border-radius:8px;font-size:0.88rem"><b>결론: 거래량 기준을 바꿀 근거 없음 (1.5배 유지)</b><br>
        어떤 배수로 해도 평균이 마이너스였어요. 기준을 높이면 덜 잃는 건 거래 수가 줄어서예요. 거래량 배수보다 이 전략(첫 15분 돌파)이 비용을 빼고 남는지를 먼저 봐야 해요.</div>
      ${h('① 기준별 · 첫 15분 평균 대비, 하루 3건')}
      ${t('기준', [['0배 이상', 126, 30, -0.30, -37.4], ['0.5배 이상', 126, 29, -0.30, -37.8], ['1배 이상', 110, 26, -0.39, -43.3], ['1.5배 이상', 62, 34, -0.27, -16.5], ['2배 이상', 38, 37, -0.25, -9.7], ['3배 이상 (표본 부족)', 14, 43, -0.24, -3.3]])}
      ${p('2배는 앞 21일 +0.09R, 뒤 21일 -0.54R 로 앞뒤가 반대라 믿기 어려워요.')}
      ${h('② 돌파 봉 거래량 구간별 · 첫 15분 평균 대비, 모든 돌파')}
      ${t('구간', [['0.5배 미만', 619, 33, -0.25, -151.9], ['0.5–1배', 546, 29, -0.35, -191.7], ['1–1.5배', 117, 24, -0.45, -52.8], ['1.5–2배', 40, 28, -0.32, -12.9], ['2배 이상', 40, 38, -0.25, -9.9]])}
      ${h('③ 같은 시간대 평소 대비 · 모든 돌파')}
      ${t('구간', [['0.75배 미만', 335, 27, -0.39, -129.9], ['0.75–1배', 249, 35, -0.21, -51.8], ['1–1.5배', 349, 33, -0.29, -101.4], ['1.5–2배', 165, 24, -0.38, -63.4], ['2–3배', 146, 32, -0.26, -38.4], ['3배 이상', 118, 36, -0.29, -34.3]])}
      ${p('시간대를 맞춰도 거래량이 클수록 좋아지는 모양은 없었어요.')}
      ${h('④ 돌파한 시간대 (뉴욕) · 모든 돌파')}
      ${t('시간', [['10:30 전', 909, 29, -0.35, -320.3], ['10:30–12:00', 279, 34, -0.22, -62.6], ['12:00–14:00', 130, 35, -0.22, -29.1], ['14:00 이후', 44, 41, -0.16, -7.1]])}
      ${p('첫 한 시간 돌파가 가장 나빴어요. 하루 3건은 대부분 이 시간에 다 차요. 지켜볼 가설이고 아직 규칙은 아니에요.')}
      ${h('⑤ 체결가 가정에 따라 · 1.5배 이상, 하루 3건')}
      ${t('체결가', [['돌파 봉 종가 그대로', 62, 39, 0.00, 0.0], ['종가 +0.1%', 62, 35, -0.15, -9.2], ['종가 +0.2% (봇 지정가)', 62, 34, -0.27, -16.5]])}
      ${p('미끄러짐 0.2% 가 본전과 손실을 갈라요. 실거래 체결가가 지정가보다 얼마나 좋은지가 중요해요.')}`;
  }
  // 건너뛴 사유 표: 숫자만 다른 사유('손익비 부족 0.26 < 1', '… 0.31 < 1')는 한 줄로, 영어 분류어는 한국어로
  const skipNorm = r => String(r || '사유 없음').replace(/\d[\d.,]*(?:\s*[<>]=?\s*\d[\d.,]*)?/g, '').replace(/\s{2,}/g, ' ').replace(/(?:\s*·\s*)+$/, '').trim() || '사유 없음';
  const skipEn = r => String(r).replace(/\bBLOCK\b/g, '위험 점검 걸림').replace(/\bwaiting\b/g, '기다리는 중').replace(/\bexpired\b/g, '시간 끝남').replace(/\bno-data\b/g, '데이터 없음');
  function journalCard(J = dtJournal, kr = false) {
    const tm = kr ? (dt, t) => t || '' : kt, why = kr ? (r => krWhy(r) || krWhy(String(r).split(' · ')[0]) || skipEn(r)) : (r => dbWhy(r) ? `${dbWhy(r)} (${skipEn(r)})` : skipEn(r || '사유 없음'));
    if (!J || !Array.isArray(J.rows)) return '';
    const rows = J.rows.filter(r => r.paper === undefined || r.paper === null || r.paper === J.paper);   // 지금 모드(모의/실거래)만
    const T = rows.filter(r => r.kind === 'trade' && r.pnl_r !== null && r.pnl_r !== undefined);
    const ev = r => r.entry_evidence || {};
    const hm = t => { const m = /^(\d\d):(\d\d)/.exec(t || ''); return m ? +m[1] * 60 + +m[2] : null; };
    const buckets = {
      '매매 방식 (셋업)': r => r.setup === 'orb' ? '초반 고점 돌파 (orb)' : r.setup || '?',
      [kr ? '진입 시간대 (서울)' : '진입 시간대 (한국)']: r => { const k = tm(r.date, r.entry_time); return hm(k) === null ? '모름' : `${k.slice(0, 2)}시대`; },
      '초반 고점을 넘은 정도 (돌파 %)': r => { const v = num(ev(r).pctOver); return v === null ? '모름' : v < 0.25 ? '<0.25%' : v < 0.5 ? '0.25–0.5%' : v < 1 ? '0.5–1%' : '≥1%'; },
      ...(kr ? {} : { '거래량 (평소 대비 배수)': r => { const v = num(ev(r).volX); return v === null ? '모름' : v < 0.5 ? '<0.5배' : v < 1 ? '0.5–1배' : v < 1.5 ? '1–1.5배' : v < 2 ? '1.5–2배' : '≥2배'; } }),
      '손절 규칙': r => r.stop_rule || '?',
      [kr ? '목표 (R)' : '익절 위치 (손절까지 거리의 배수)']: r => r.target_r === null || r.target_r === undefined ? '?' : kr ? `${r.target_r}R` : `${r.target_r}배`,
    };
    const group = f => { const g = {}; T.forEach(r => { const k = f(r); (g[k] = g[k] || []).push(num(r.pnl_r)); }); const O = ['22시대', '23시대', '00시대', '01시대', '02시대', '03시대', '04시대', '05시대', '<0.25%', '0.25–0.5%', '0.5–1%', '≥1%', '<0.5배', '0.5–1배', '1–1.5배', '1.5–2배', '≥2배', '모름'];
      const o = k => O.includes(k) ? O.indexOf(k) : 0;
      return Object.entries(g).sort((a, b) => o(a[0]) - o(b[0]) || a[0].localeCompare(b[0])); };
    const row = (k, rs) => { const n = rs.length, avg = rs.reduce((a, b) => a + b, 0) / n, win = rs.filter(x => x > 0).length / n;
      return `<tr><td>${esc(k)}</td><td class="num mono">${n}</td><td class="num mono">${(win * 100).toFixed(0)}%</td><td class="num mono ${sign(avg)}">${rv(avg, kr)}</td></tr>`; };
    const tables = Object.entries(buckets).map(([name, f]) => `<div><h3 style="margin:10px 0 4px;font-size:0.9rem">${esc(name)}</h3><div class="table-wrap"><table>
      <thead><tr><th>구간</th><th class="num">건수</th><th class="num">승률</th><th class="num">평균 손익${rUnit(kr)}</th></tr></thead><tbody>${group(f).map(([k, rs]) => row(k, rs)).join('')}</tbody></table></div></div>`).join('');
    // 누적 R (오래된 것부터) + 최대 낙폭
    let cum = 0, peak = 0, mdd = 0;
    const pts = T.map(r => { cum += num(r.pnl_r); peak = Math.max(peak, cum); mdd = Math.min(mdd, cum - peak); return cum; });
    const lo = Math.min(0, ...pts), hi = Math.max(0, ...pts), W = 600, H = 120, sx = i => pts.length < 2 ? W / 2 : i * W / (pts.length - 1), sy = v => H - (v - lo) / ((hi - lo) || 1) * H;
    const curve = pts.length ? `<svg viewBox="0 -4 ${W} ${H + 8}" style="width:100%;height:130px" role="img" aria-label="누적 손익 ${rv(cum, kr)}, 최대 낙폭 ${rv(mdd, kr)}">
      <line x1="0" x2="${W}" y1="${sy(0)}" y2="${sy(0)}" stroke="var(--line)"/><polyline fill="none" stroke="var(--accent)" stroke-width="2" points="${pts.map((v, i) => `${sx(i).toFixed(1)},${sy(v).toFixed(1)}`).join(' ')}"/></svg>` : '';
    const list = T.slice().reverse().filter(r => !dtOnlyBad || r.rule_violation).slice(0, 60);
    const C = rows.filter(r => r.kind === 'candidate'), wseen = new Set(), WI = rows.filter(r => { const k = `${r.date}|${r.symbol}`; return r.kind === 'whatif' && num(r.pnl_r) !== null && !wseen.has(k) && wseen.add(k); });
    const wg = {}; WI.forEach(r => { const k = skipNorm(r.reject_reason); (wg[k] = wg[k] || []).push(num(r.pnl_r)); });
    const whatif = WI.length ? `<h3 style="margin:12px 0 4px;font-size:0.9rem">건너뛴 후보를 샀다면 <small class="muted">장 마감 뒤 그날 실제 가격(5분봉)으로 다시 계산 · 같은 날 같은 종목은 첫 번만 · ${kr ? '신호 봉 종가에 체결 가정 · 수수료·세금 전' : '지정가에 바로 체결 가정'} · 실제 거래 아님, 규칙은 안 바뀜</small></h3>
      <div class="table-wrap"><table><thead><tr><th>건너뛴 사유</th><th class="num">건수</th><th class="num">승률</th><th class="num">평균 손익${rUnit(kr)}</th></tr></thead><tbody>
      ${row('전체', WI.map(r => num(r.pnl_r)))}${Object.entries(wg).sort((a, b) => b[1].length - a[1].length).map(([k, rs]) => row(why(k), rs)).join('')}</tbody></table></div>` : '';
    const LW = !kr && J.whatifLive && Array.isArray(J.whatifLive.rows) ? J.whatifLive : null;   // 장중 '샀다면' (봇이 봉마다 갱신, journal 에는 안 들어감)
    const lwDone = LW ? LW.rows.filter(x => x.exit_reason === 'target' || x.exit_reason === 'stop') : [];
    const live = LW && LW.rows.length ? `<h3 style="margin:12px 0 4px;font-size:0.9rem">지금까지 샀다면 <small class="muted">장중 · ${esc(md(LW.date))} · 마지막 계산 ${esc(new Date(LW.at).toLocaleTimeString('ko-KR', { timeZone: 'Asia/Seoul', hour: '2-digit', minute: '2-digit' }))} · 끝난 ${lwDone.length}건(목표 ${lwDone.filter(x => x.exit_reason === 'target').length} · 손절 ${lwDone.filter(x => x.exit_reason === 'stop').length}) · 미결 ${LW.rows.length - lwDone.length}건은 지금 가격 기준 · 마감 뒤 위 표로 확정 · 실제 거래 아님</small></h3>
      <div class="table-wrap"><table><thead><tr><th>종목</th><th>돌파 시각</th><th class="num">거래량 배수</th><th>상태</th><th class="num">지금까지</th></tr></thead><tbody>
      ${LW.rows.map(x => `<tr><td>${esc(x.symbol)}</td><td class="mono">${esc(tm(LW.date, x.entry_time) || '?')}</td><td class="num mono">${x.volX ? esc(Number(x.volX).toFixed(2)) + '배' : '–'}</td><td>${x.exit_reason === 'target' ? '목표 도달' : x.exit_reason === 'stop' ? '손절' : '미결'}</td><td class="num mono ${sign(x.pnl_r)}">${rv(x.pnl_r)}</td></tr>`).join('')}</tbody></table></div>` : '';
    const url = f => esc(source(BRANCH, f));
    return `<section class="card"><h2>거래 기록 분석 <small class="muted">(journal) 거래 ${T.length} · 건너뛴 후보 ${new Set(C.map(r => `${r.date}|${r.symbol}|${r.entry_time}`)).size}${WI.length ? ` · 샀다면 재현 ${WI.length}` : ''}</small></h2>
      <p class="muted" style="margin:0 0 6px">${kr ? 'R = 처음 정한 손절까지 잃는 금액(산 가격−손절 가격 = 1R) 기준 손익' : rNote()}, ${kr ? '수수료·세금 뺀 뒤 · 시각은 서울 · 국장 모의투자 최근 200줄 기준' : `수수료 전 · 시각은 한국 · 원본 <a href="${url('daytrade-journal.json')}" target="_blank" rel="noopener">JSON</a> · <a href="${url('daytrade-journal.csv')}" download>CSV</a>`}</p>
      ${T.length ? `<dl class="kv"><div><dt>누적 손익</dt><dd class="mono ${sign(cum)}">${rv(cum, kr)}</dd></div><div><dt>가장 크게 빠진 폭 <small>(최대 낙폭)</small></dt><dd class="mono down">${rv(mdd, kr)}</dd></div></dl>${curve}
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:0 16px">${tables}</div>${kr ? '<p class="muted" style="margin:6px 0 0;font-size:0.85rem">거래량 배수: 국장은 아직 이 기록이 없어요</p>' : ''}
      <h3 style="margin:12px 0 4px;font-size:0.9rem">거래 <label style="font-weight:normal;margin-left:8px"><input type="checkbox" id="dtBad" ${dtOnlyBad ? 'checked' : ''}> 규칙 위반만</label></h3>
      <div class="table-wrap"><table><thead><tr><th>날짜</th><th>종목</th><th>산 시각 → 판 시각</th><th class="num">손익${rUnit(kr)}</th><th class="num">가장 나빴을 때 / 좋았을 때</th><th>규칙 위반</th></tr></thead><tbody>
      ${list.map(r => `<tr><td class="mono">${esc(md(r.date))}</td><td>${esc(r.symbol)}</td><td class="mono">${esc(tm(r.date, r.entry_time) || '?')} → ${esc(tm(r.date, r.exit_time) || '?')}</td>
        <td class="num mono ${sign(r.pnl_r)}">${rv(r.pnl_r, kr)}</td><td class="num mono">${r.mae_r == null ? '–' : rv(r.mae_r, kr)} / ${r.mfe_r == null ? '–' : rv(r.mfe_r, kr)}</td><td class="muted" style="font-size:0.85rem">${esc(r.rule_violation || '')}</td></tr>`).join('') || '<tr><td colspan="6" class="muted">없음</td></tr>'}
      </tbody></table></div>` : '<p class="muted" style="margin:0">아직 끝난 거래가 없어요</p>'}${live}${whatif || (kr ? `<h3 style="margin:12px 0 4px;font-size:0.9rem">건너뛴 후보를 샀다면</h3><p class="muted" style="margin:0">국장은 아직 이 기록이 없어요 (장 마감 뒤 15:40에 계산돼요)</p>` : '')}</section>`;
  }

  function demoMorning() {
    const q = (symbol, name, close, prev) => ({ symbol, name, close, prev, pct: close === null ? null : +((close / prev - 1) * 100).toFixed(2), date: '2026-12-15' });
    return { version: 1, at: new Date().toISOString(), session: '2026-12-15',
      indices: [q('^GSPC', 'S&P 500', 6893.46, 6984.58), q('^IXIC', '나스닥', 23106.43, 23308.75), q('^SOX', '필라델피아 반도체', 8840.19, 8886.08), q('^TNX', '미 10년물 금리', 4.839, 4.859), q('^VIX', 'VIX', null, null)],
      semis: [q('NVDA', '엔비디아', 119.22, 123.62), q('AVGO', '브로드컴', 349.95, 348.12)],
      news: [{ title: 'Demo headline about chips', link: 'https://finance.yahoo.com/', time: new Date().toISOString(), ticker: 'SOXX', tags: ['macro'] }], newsNote: null,
      calendar: [{ at: new Date(Date.now() + 15 * 3600e3).toISOString(), title: 'Retail Sales m/m', impact: 'High', forecast: '0.0%', previous: '0.2%' }],
      sources: '데모 데이터' };
  }

  function demoJournal() {
    const rows = [], syms = ['NVDA', 'AMD', 'TSLA', 'META', 'PLTR'], rs = ['2.00', '-1.00', '-1.00', '2.00', '0.45', '-1.00', '2.00', '-1.31', '2.00', '-0.20'];
    rs.forEach((r, i) => rows.push({ kind: 'trade', date: `2026-12-${String(1 + i).padStart(2, '0')}`, symbol: syms[i % 5], setup: 'orb',
      entry_time: ['09:50', '10:05', '10:20', '10:40', '11:15'][i % 5], exit_time: '11:40', exit_reason: num(r) > 1 ? 'target' : num(r) < -0.9 ? 'stop' : 'flat',
      pnl_r: r, mae_r: '-0.40', mfe_r: '1.10', stop_rule: 'or-mid', target_r: 2, approved: true, slippage: '0.05',
      entry_evidence: { bar: '10:00', pctOver: ['0.12', '0.40', '0.70', '1.30'][i % 4], tossPctOver: '0.40', volX: ['0.8', '1.2', '1.7', '2.4', null][i % 5], minVolX: '0' },
      rule_violation: r === '-1.31' ? '손절 미끄러짐 (-1.31R)' : '' }));
    rows.push({ kind: 'candidate', date: '2026-12-10', symbol: 'AAPL', setup: 'orb', entry_time: '10:10', approved: false, reject_reason: 'risk BLOCK', risk_why: ['loss', 'reward'] });
    rows.push({ kind: 'candidate', date: '2026-12-10', symbol: 'TSLA', setup: 'orb', entry_time: '10:10', approved: false, reject_reason: '하루 진입 수 한도',
      entry_evidence: { bar: '10:05', pctOver: '0.31' } });
    rows.push({ kind: 'whatif', date: '2026-12-10', symbol: 'TSLA', setup: 'orb', entry_time: '10:10', approved: false, reject_reason: '하루 진입 수 한도',
      entry_evidence: { bar: '10:05', pctOver: '0.31' }, exit_time: '11:20', exit_reason: 'target', pnl_r: '2.00', mae_r: '-0.35', mfe_r: '2.00' });
    return { version: 1, paper: true, rows };
  }

  // 보유 목록: positions (여러 종목). 예전 봇이 올린 데이터면 position 하나
  const plist = o => (o && (o.positions || (o.position ? [o.position] : []))) || [];
  function dtMarketNow() {
    if (dtMarket === 'us' || dtMarket === 'kr') return dtMarket;
    const [, nm, wd] = ofNy(undefined, 'Asia/Seoul');
    return !/Sat|Sun/.test(wd) && nm >= 540 && nm < 930 ? 'kr' : 'us';
  }
  const krShown = v => { const K = krView(v); return (K && K.hidden ? '<p class="src">국장은 실전이라 산 종목·진입 수는 잠금 해제하면 보여요</p>' : '') + krTabHtml(K, v); };
  function dtMarketTabs(market, L, K) {
    const us = L ? `미장 진입 ${L.entries}건 · 보유 ${plist(L).length}종목` : '미장 기록 없음';
    const kr = K && K.hidden ? '국장 실전 · 잠금 해제하면 보여요' : K ? `국장 진입 ${K.entries}건 · 보유 ${(K.positions || []).length}종목` : '국장 기록 없음';
    return `<section class="card" style="padding:10px 12px"><div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
      <div class="tabs mini" role="tablist" aria-label="단타 시장">
        <button type="button" role="tab" data-dt-market="us" aria-selected="${market === 'us'}">미장</button>
        <button type="button" role="tab" data-dt-market="kr" aria-selected="${market === 'kr'}">국장</button>
      </div><div class="tabs mini mode" role="tablist" aria-label="화면 종류">
        <button type="button" role="tab" data-dt-mode="live" aria-selected="${dtMode === 'live'}">실시간</button>
        <button type="button" role="tab" data-dt-mode="review" aria-selected="${dtMode === 'review'}">복기</button>
        <button type="button" role="tab" data-dt-mode="ref" aria-selected="${dtMode === 'ref'}">백테스트·참고</button>
      </div><span class="muted" style="font-size:0.85rem">${us} · ${kr}</span></div></section>`;
  }
  // 복기 화면: 위는 최근 거래·일일 복기 요약, 아래 접힌 곳에 거래 기록 분석 표 (미장·국장 같은 구조, 본문은 호출하는 쪽이 만듦)
  const reviewCard = (recent, recap, analysis, kr) => `<section class="card"><h2>복기 <small class="muted">지난 거래 · ${kr ? '한국 거래일 · 시각은 서울' : '미국 거래일 · 시각은 한국'}</small></h2>
    <h3 style="margin:8px 0 4px;font-size:0.95rem">최근 거래</h3>${recent}
    <h3 style="margin:14px 0 4px;font-size:0.95rem">일일 복기</h3>${recap}
    <details class="fold-tables" style="margin-top:12px"><summary>자세한 표 보기 <small class="muted">거래 기록 분석</small></summary>${analysis}</details></section>`;
  // 백테스트·참고 모드 머리말: 실제 거래가 아님을 한눈에
  const refBanner = kr => `<section class="card refnote" role="note"><h2 style="margin:0 0 4px">백테스트·참고 <span class="pill idle">실제 거래 아님</span></h2>
    <p class="muted" style="margin:0;font-size:0.85rem">${kr ? '국장' : '미장'} 과거 기록으로 계산한 가상 통계·고정 백테스트 표예요. 오늘 봇이 한 판단·보유·주문은 <b>실시간</b>, 지난 거래 복기는 <b>복기</b> 화면에 있어요. 여기 숫자는 규칙 판단에 쓰이지 않고, 규칙은 자동으로 바뀌지 않아요.</p></section>`;
  function wireDtMarket() {
    document.querySelectorAll('[data-dt-fold]').forEach(b => b.onclick = () => { dtFold = !dtFold; renderDaytrade(); });
    document.querySelectorAll('[data-lab]').forEach(b => b.onclick = () => { const k = b.dataset.lab; labOpen.has(k) ? labOpen.delete(k) : labOpen.add(k); renderDaytrade(); });
    document.querySelectorAll('[data-dt-mode]').forEach(b => b.onclick = () => { dtMode = b.dataset.dtMode; renderDaytrade(); });
    document.querySelectorAll('[data-dt-market]').forEach(b => b.onclick = () => {   // 안 바뀐 카드는 그대로 남으므로 addEventListener 면 겹쳐 쌓임
      dtMarket = b.dataset.dtMarket;
      try { localStorage.setItem('ibb-dt-market', dtMarket); } catch (e) {}
      renderDaytrade();
    });
  }
  // 폴링(5~15초)마다 바뀐 카드만 교체. 통째로 갈면 새 사무실 캔버스가 빈 채로, 이름표는 구석에 몰린 채로 보여 깜빡임
  function dtPaint(box, html) {
    const t = document.createElement('template'); t.innerHTML = html;
    const nu = [...t.content.children], old = [...box.children];
    nu.forEach(n => { n._src = n.dataset.sig || n.outerHTML; });
    if (nu.length !== old.length) return box.replaceChildren(...nu);
    nu.forEach((n, i) => { const o = old[i];
      if (o._src === n._src) return;
      const os = n.matches('.office') && o.querySelector('.of-scene'), ns = os && n.querySelector('.of-scene');
      if (ns && ns.className === os.className && ns.firstElementChild.id === os.firstElementChild.id) {   // 글만 바뀐 사무실: 그리던 캔버스·이름표는 옮겨 심음
        os.firstElementChild.setAttribute('aria-label', ns.firstElementChild.getAttribute('aria-label')); os.hidden = ns.hidden;
        const led = ns.querySelector('.of-led'); if (led) os.querySelector('.of-led')?.replaceWith(led);   // 전광판 글자는 새 것
        ns.replaceWith(os);
      }
      o.replaceWith(n); });
  }
  let dtFold = false;   // 모의 봇 카드 아래(오늘 판단·감시·건너뛴 후보 …)는 접어 둠
  function renderDaytrade() {
    renderKrlab();   // 잠금이 바뀌면 같이 바뀌게
    renderOffice();
    const box = el('dt');
    el('tabbtn-daytrade').classList.toggle('off', !data.daytrade);   // 탭은 늘 보임, 기록이 없으면 흐리게만
    if (!data.daytrade) { box.innerHTML = '<section class="card"><p class="muted" style="margin:0">단타 기록이 아직 없어요 (봇이 올리면 여기에 나타나요)</p></section>'; return; }
    const v = secret && secret.daytrade, L = data.daytradeLog;
    dtRUsd = v && Number(v.maxLoss) > 0 ? Number(v.maxLoss) : null;
    dbOld = document.getElementById('dt-debate');   // 5초마다 다시 그려도 같은 토론이면 돌던 애니메이션을 그대로 둠
    dbT0 = dbOld?.querySelector('.db-line')?.getAnimations?.()[0]?.startTime ?? null;
    const st = x => x.status === 'half' && x.gapOnly && !x.gapRiskLimits ? '재개 (장부 전액)' : ({ active: '정상', half: '절반 한도로 재개', paused: '쉬는 중' }[x.status] || x.status);
    const why = { target: '목표가', stop: '손절', flat: '마감 정리', open: '다음 날 시가' };
    // 금액 없는 공개 기록 (복기용): 근거는 % 로만
    const pbasis = (b, dt) => !b ? '근거 기록 없음' : b.entryMode === 'lasthour' ? `근거 한국 ${esc(kt(dt, b.bar))} 봉 마감 기준 시가 대비 +${esc(b.movePct)}% · 그날 고점 대비 ${esc(b.pctOver)}% · ${ruleTxt(b.stopRule, b.target)}` : '근거 ' + [`한국 ${esc(kt(dt, b.bar))}에 초반 고점(개장 15분 고가)을 넘고 마감 +${esc(b.pctOver)}%`,
      b.tossPctOver ? `토스 +${esc(b.tossPctOver)}%` : '',
      b.volX ? `거래량 ${num(b.volX).toFixed(2)}배 (기준 ${num(b.minVolX)}배)` : '거래량 조건 없음',
      ruleTxt(b.stopRule, b.target)].filter(Boolean).join(' · ');
    const nd = L ? skipDay({ date: L.date, skipped: 0, paper: false }, (dtJournal && dtJournal.rows) || []).n : 0;
    const skippedCard = !L ? '' : `<section class="card"><h2>${L.date ? md(L.date) : '오늘'} 건너뛴 후보 <small class="muted">${(nl => nd > nl ? `${nd}건 · 표는 최근 ${nl}건만` : `${nl}건`)(skipN(L.skipped, k => kt(L.date, bar5(k.at))))}</small></h2>
        <div class="db-strip"><b>규칙 판단 기록</b><small>봇이 규칙대로 남긴 판단 사유 · AI 의견 아님</small></div>${L.skipped.length
      ? skipTable(L.skipped, k => kt(L.date, bar5(k.at)), k => { const li = dbSkipLines(k); return esc(dbWhyTxt(k.reason)) + (li.length ? `<ul style="margin:2px 0;padding-left:16px">${li.map(t => `<li>${esc(t)}</li>`).join('')}</ul>` : ''); })
      : '<p class="muted" style="margin:0">없음</p>'}</section>`;
    // 감시 현황 (봇이 5분 봉마다 남김, % 와 배수만): 마지막 확인 시각·지켜보는 종목·진입까지 남은 조건
    // 보유 중에도 스캔·진입 (daytrader 스킬엔 동시 보유 제한이 없음). 진입 주문 결과를 확인하는 동안만 건너뜀
    const W = L && L.watch;
    const wnote = { pending: '진입 주문 결과를 확인하는 중이라 이 봉은 건너뛰었어요', paused: '신규 진입을 멈춘 상태예요 (손실 한도 등)',
      max_trades: '오늘 진입 횟수를 다 써서 감시를 끝냈어요', no_watchlist: '오늘 감시 목록이 비었어요',
      late: '스캔이 늦게 끝나 이 봉은 건너뛰었어요 (늦은 진입 방지)', no_signal: '15:00에 조건(시가 대비 +2%·그날 고점 근처·QQQ 상승)에 맞는 종목이 없어 오늘은 안 샀어요' };
    // 엔진 진입 조건 그대로: 5분봉 종가가 타점 위로 처음 마감(돌파·첫 돌파) + 거래량 기준 + 진입 시간 안 (그 뒤 스킬 size·risk)
    const wout = !!(W && W.until && Date.now() > Date.parse(W.until));
    const wconds = it => it.error ? [] : [['돌파', it.breakout || it.spent], ['첫 돌파', !it.spent], ['거래량', it.volumeOk], ['진입 시간', !wout]].concat(it.news ? [['뉴스', false]] : []);
    // 진입 직전 뉴스 확인(야후 24시간 헤드라인)에서 건너뛴 이유
    const wnews = { earnings: '뉴스에 실적 소식이 있어 사지 않았어요', halt: '뉴스에 거래정지 소식이 있어 사지 않았어요', fail: '뉴스를 확인하지 못해 사지 않았어요' };
    const wchips = it => wconds(it).map(([k, ok]) => `<span class="pill ck ${ok ? 'ok' : 'bad'}">${ok ? '✓' : '✗'} ${esc(k)}</span>`).join(' ');
    const wneed = it => it.error ? '<span class="muted">시세 못 받음</span>' : [
      it.news ? esc(wnews[it.news] || '') : '',
      wout ? '진입 시간 밖' : '',
      it.spent ? '이미 돌파함 (처음 돌파한 봉에만 진입)' : it.breakout ? '' : wgap(it),
      it.volumeOk ? '' : `거래량 ${esc(it.volX ?? '?')}배 (기준 ${esc(it.needVolX)}배)`].filter(Boolean).join(' · ') || '<span class="up">조건 충족 (진입 안 했으면 건너뛴 후보 참고)</span>';
    // 거래량 배수 막대: 기준 배수에 닿으면 가득
    const wvol = it => { const v = num(it.volX), n = num(it.needVolX); if (!Number.isFinite(v)) return '';
      return `<span class="mono">${esc(it.volX)}배</span>${Number.isFinite(n) && n > 0 ? ` <small class="den">/ ${esc(it.needVolX)}배</small>
        <div style="height:6px;min-width:60px;border-radius:3px;background:var(--soft)"><div style="width:${(Math.min(1, v / n) * 100).toFixed(0)}%;height:100%;border-radius:3px;background:${v >= n ? 'var(--ok)' : 'var(--accent)'}"></div></div>` : ' <small class="muted">(기준 없음)</small>'}`; };
    // 1분 갱신 (표시 전용): 상위 후보 몇 종목의 가격 위치·거래량 배수만 1분마다 덮어씀. 진입 판단은 닫힌 5분봉 그대로
    const FW = W && W.fast, fmap = new Map(((FW && FW.items) || []).map(x => [x.symbol, x]));
    const wlive = ((W && W.items) || []).map(it => fmap.has(it.symbol) ? { ...it, ...fmap.get(it.symbol), fast: true } : it).sort((a, b) => (a.spent - b.spent) || ((num(b.pctOver) ?? -1e9) - (num(a.pctOver) ?? -1e9)));
    const watchCard = !L || L.entryMode === 'none' ? '' : `<section class="card"><h2>감시 현황 <small class="muted">${W && W.bar ? `${esc(kt(L.date, W.bar))} 봉 · 한국 시각` : ''}</small>${FW ? (fOld => ` <small class="pill ${fOld ? 'idle' : 'ok'}" title="사는 가격에 가까운 상위 종목만 1분마다 가격 위치·거래량 배수를 갱신해요 (표시만, 진입 판단은 5분봉)">${fOld ? `1분 갱신 멈춤 (휴장) · 마지막 ${wdHm(FW.atIso)}` : `1분 갱신 · 마지막 ${esc(new Date(FW.atIso).toLocaleTimeString('en-GB', { timeZone: 'Asia/Seoul', hourCycle: 'h23' }))}`}</small>`)(Date.now() - Date.parse(FW.atIso) > 600e3) : ''}</h2>
      <div id="dt-pulse" style="margin:0 0 8px;font-size:0.85rem">${dtPulseHtml()}</div>${!W
      ? `<p class="muted" style="margin:0">아직 확인 전이에요 (한국 ${esc(kt(L.date || new Date().toISOString().slice(0, 10), '09:50'))}부터 5분 봉마다)</p>`
      : `${W.note ? `<p class="muted" style="margin:0 0 6px">${esc(wnote[W.note] || '')}</p>` : ''}${wlive.length ? `${wTable('us', wlive, it => it.spent || it.error, it => `<tr${it.spent ? ' style="opacity:0.6"' : ''}><td class="sym"><strong>${esc(it.symbol)}</strong>${it.fast ? ' <small class="muted" title="1분 갱신">⟳</small>' : ''}</td><td>${it.error ? '' : wbar(it)}</td><td>${it.error ? '' : wspark(it)}</td>
            <td>${it.error ? '' : wvol(it)}</td><td class="why" style="font-size:0.85rem"><div>${wneed(it)}</div><div style="margin-top:3px">${wchips(it)}</div></td></tr>`)}` : ''}${W.items.length
          ? '<p class="muted" style="margin:6px 0 0;font-size:0.78rem">사는 가격 = 장 시작 뒤 15분 동안의 고점 (타점·레인지 고가). 토스 1분 가격으로 낸 근사치이고, 실제로 살지는 5분마다 종목 찾기·토스 가격 재확인·위험 점검으로 정해요.</p>'
          : (W.note ? '' : '<p class="muted" style="margin:0">지켜볼 종목 없음</p>')}`}</section>`;
    // 날짜별 복기 (봇이 journal 로 규칙 기반 계산, 금액 없음)
    // 실거래 중엔 봇 recaps·거래량 표가 실거래 줄만이라, 모의 줄은 공개 journal 로 화면에서 계산해 '모의' 표시와 같이 보여줌
    const JR = (dtJournal && dtJournal.rows) || [], PR = L && L.paper === false ? JR.filter(r => r.paper === true) : [];
    const rc = ((L && L.recaps) || []).concat(paperRecaps(PR)).sort((a, b) => b.date.localeCompare(a.date));
    const recapBody = !L ? '' : `${rc.length ? rc.map(d => `
      <div style="padding:8px 0;border-top:1px solid var(--line)"><div><strong>${md(d.date)}</strong> ${d.paper ? '<span class="pill idle">모의</span> ' : ''}<span class="muted">거래 ${d.trades}건 · ${d.wins}승 ${d.losses}패${d.totalR === null ? '' : ` · 합계 <span class="mono ${sign(d.totalR)}">${rv(d.totalR)}</span>`}</span></div>
        ${d.list.length ? `<div class="mono" style="font-size:0.85rem">${d.list.map(t => `${esc(t.symbol)} ${esc(kt(d.date, t.entry) || '?')} ${esc(t.exit || '')} ${t.r === null ? '' : rv(t.r)}`).join(' · ')}</div>` : ''}
        ${d.notes.length ? `<ul style="margin:4px 0 0;padding-left:18px;font-size:0.85rem">${d.notes.map(n => `<li class="down">${rtx(esc(n.replace(/\b\d\d:\d\d\b/g, x => kt(d.date, x))))}</li>`).join('')}</ul>` : (d.trades ? '<div class="muted" style="font-size:0.85rem">이상 거래 없음</div>' : '')}
        ${stopCtxHtml(PR.length ? JR.filter(r => (r.paper === true) === !!d.paper) : JR, d.date, t => kt(d.date, t), '뉴스')}
        <div class="muted" style="font-size:0.85rem">${skipLine(d, JR, dbWhyTxt)}</div></div>`).join('')
      : '<p class="muted" style="margin:0">아직 기록이 없어요</p>'}`;
    // 거래량 기준 (봇이 journal+샀다면으로 계산, R 만): 자동으로 바뀌지 않고 config 에서 사용자가 바꾼다
    const VT = L && L.volume, rr = x => rv(x);
    const vrow = (k, b, extra) => `<tr><td>${k}</td><td class="num mono">${b.n}</td><td class="num mono">${b.n ? (b.win * 100).toFixed(0) + '%' : '–'}</td>
      <td class="num mono ${b.n ? sign(b.avgR) : ''}">${b.n ? rr(b.avgR) : '–'}</td><td class="num mono ${b.n ? sign(b.totalR) : ''}">${b.n ? rr(b.totalR) : '–'}</td>${extra === undefined ? '' : `<td>${esc(extra)}</td>`}</tr>`;
    const vhead = last => `<thead><tr><th>${last ? '기준' : '구간'}</th><th class="num">건수</th><th class="num">승률</th><th class="num">평균 손익</th><th class="num">총 손익</th>${last ? '<th>판단</th>' : ''}</tr></thead>`;
    const volCard = !VT ? '' : `<section class="card"><h2>거래량 기준 <small class="muted">지금은 고점을 넘을 때 거래량이 평소의 ${esc(VT.minVolX)}배 이상</small></h2>
      <h3 style="margin:4px 0;font-size:0.9rem"><span class="pill ok">지금 규칙</span> 봇 기록 기준</h3>
      <p class="muted" style="margin:0 0 6px;font-size:0.85rem">거래 + 건너뛴 후보 '샀다면' 기준 · 비교에 걸린 구간 중 하나라도 ${esc(VT.minSamples)}건 미만이면 데이터 부족 · 거래량에 걸린 후보도 샀다면으로 포함 · 평균 ${rv(VT.minGain)} 이상 나을 때만 주간 제안 · 자동으로 바꾸지 않음</p>
      <div class="table-wrap"><table>${vhead(false)}<tbody>${VT.buckets.map(b => vrow(esc(b.label), b)).join('')}</tbody></table></div>
      <h3 style="margin:10px 0 4px;font-size:0.9rem">거래량 기준 후보 <small class="muted">(min_volume_x)</small></h3>
      <div class="table-wrap"><table>${vhead(true)}<tbody>${VT.thresholds.map(c => vrow(`${esc(c.x)}배 이상`, c, c.verdict + (c.thin ? ` (${c.thin.join(', ')})` : ''))).join('')}</tbody></table></div>${paperVolume(PR, vhead, vrow)}${backtestVolume()}</section>`;
    const volAll = VT ? volCard : `<section class="card"><h2>거래량 기준 <small class="muted">고정 백테스트</small></h2>${backtestVolume()}</section>`;
    const usRefHtml = `${refBanner(false)}${longEasyCard()}${volAll}${weeklyCard(L)}`;
    if (!v) {
      if (!L) {
        box.innerHTML = secret ? '<div class="empty"><strong>단타 정보 없음</strong>봇이 아직 단타 장부를 올리지 않았어요</div>'
          : '<div class="empty"><strong>잠겨 있어요</strong>무한매수 탭에서 비밀번호를 넣으면 보여요</div>';
        return;
      }
      const recentL = `${L.trades.length ? `<div class="table-wrap"><table>
          <thead><tr><th>날짜</th><th>종목</th><th>산 시각 → 판 시각</th><th class="num">결과</th><th>사유</th></tr></thead><tbody>
          ${L.trades.map(t => `<tr><td class="mono">${md(t.date)}</td><td>${esc(t.symbol)}</td><td class="mono">${esc(kt(t.date, t.opened) || '?')} → ${esc(kt(t.date, t.closed) || '?')}</td>
            <td class="num mono ${sign(t.r)}">${t.r === null ? '' : rv(t.r)}</td><td>${esc(why[t.reason] || t.reason || '')}</td></tr>
            <tr class="basis"><td></td><td colspan="4" class="muted" style="font-size:0.78rem;padding-top:0">${pbasis(t.basis, t.date)}</td></tr>`).join('')}
          </tbody></table></div>` : '<p class="muted" style="margin:0">아직 거래가 없어요</p>'}`;  // 실제 거래 화면엔 안 넣고 '백테스트·참고'에만 보여줌
      const market = dtMarketNow();
      dtPaint(box, foldHtml(dtFold) + (!dtFold ? '' : dtMarketTabs(market, L, krView(secret && secret.krtrade)) + (market === 'kr' ? krShown(secret && secret.krtrade) : dtMode === 'ref' ? usRefHtml : dtMode === 'review' ? reviewCard(recentL, recapBody, journalCard(), false) : `
      <section class="card">
        <div style="display:flex;align-items:center;gap:8px;margin-bottom:8px"><h2 style="margin:0">단타 기록</h2>
          <span class="pill ${L.paper ? 'idle' : 'ok'}">${L.paper ? '모의' : '실거래'}</span><span class="muted" style="margin-left:auto">${esc(st(L))}</span></div>
        <p class="muted" style="margin:0">${L.date ? md(L.date) : '오늘'} 진입 ${L.entries}/${L.maxTrades}회 · 금액은 무한매수 탭에서 비밀번호를 넣으면 보여요 · 시각은 한국${dtLiveAt ? ` · 실시간 ${seoulHms(dtLiveAt)}` : ''}</p>
      </section>
      ${gapCard(L)}${compareHtml(L, null)}${swingCard()}
      <section class="card"><h2>보유 <small class="muted">${plist(L).length ? `${plist(L).length}종목` : ''}</small></h2>${plist(L).length ? plist(L).map(q => `<div style="margin-bottom:6px"><div><strong>${esc(q.symbol)}</strong> <span class="muted mono">${esc(kt(L.date, q.opened) || '?')} 진입</span></div>
        <div class="muted" style="font-size:0.85rem">${pbasis(q.basis, L.date)}</div></div>`).join('') : '<p class="muted" style="margin:0">보유 없음</p>'}</section>
      ${watchCard}${skippedCard}${debateHtml(L, null)}${infraHtml()}
      `)));
      wireDtMarket();
      wireJournal();
      return;
    }
    const ret = num(v.budget) ? num(v.realized) / num(v.budget) : null;
    const rel = (x, base) => num(x) !== null && num(base) ? num(x) / num(base) - 1 : null;  // base 대비 (수수료 전)
    // 진입 근거 한 줄 (디스코드 진입 알림과 같은 모양). 근거를 남기기 전 거래·재시작으로 이어받은 거래는 없음
    const basis = (b, dt) => !b ? '' : b.entryMode === 'lasthour' ? `한국 ${esc(kt(dt, b.bar))}에 ${usd(b.close)}로 마감, 시가 대비 +${esc(b.movePct)}% · 그날 고점 ${usd(b.orHigh)} · 저점 ${usd(b.orLow)} · ${ruleTxt(b.stopRule, b.target)}` : [`한국 ${esc(kt(dt, b.bar))}에 ${usd(b.close)}로 마감, 초반 고점 ${usd(b.orHigh)}보다 +${esc(b.pctOver)}%`,
      b.tossClose ? `토스 ${usd(b.tossClose)} &gt; ${usd(b.tossOrHigh)}` : '',
      b.volX ? `거래량 ${num(b.volX).toFixed(2)}배 (기준 ${num(b.minVolX)}배)` : '거래량 조건 없음',
      ruleTxt(b.stopRule, b.target)].filter(Boolean).join(' · ');
    const recentV = `${v.trades.length ? `<div class="table-wrap"><table>
          <thead><tr><th>날짜</th><th>종목</th><th class="num">수량</th><th class="num">산 시각 → 판 시각</th><th class="num">손익</th><th>사유</th></tr></thead><tbody>
          ${v.trades.map(t => `<tr><td class="mono">${md(t.date)}</td><td>${esc(t.symbol)}</td><td class="num mono">${qty(t.qty)}</td>
            <td class="num mono">${usd(t.entry)} → ${usd(t.exit)}</td><td class="num mono ${sign(t.pnl)}">${usd(t.pnl)}</td><td>${esc(why[t.reason] || t.reason || '')}</td></tr>
            <tr class="basis"><td></td><td colspan="5" class="muted" style="font-size:0.78rem;padding-top:0">${t.basis ? `근거 ${basis(t.basis, t.date)}` : '근거 기록 없음'}</td></tr>`).join('')}
          </tbody></table></div>` : '<p class="muted" style="margin:0">아직 거래가 없어요</p>'}`;  // 실제 거래 화면엔 안 넣고 '백테스트·참고'에만 보여줌
    const market = dtMarketNow();
    dtPaint(box, foldHtml(dtFold) + (!dtFold ? '' : dtMarketTabs(market, L, krView(secret && secret.krtrade)) + (market === 'kr' ? krShown(secret && secret.krtrade) : dtMode === 'ref' ? usRefHtml : dtMode === 'review' ? reviewCard(recentV, recapBody, journalCard(), false) : `
      <section class="card">
        <div style="display:flex;align-items:center;gap:8px;margin-bottom:8px"><h2 style="margin:0">단타 장부</h2>
          <span class="pill ${v.paper ? 'idle' : 'ok'}">${v.paper ? '모의' : '실거래'}</span><span class="muted" style="margin-left:auto">${esc(st(v))}</span></div>
        <dl class="kv">
          <div><dt>장부</dt><dd class="mono">${usd(v.equity)} <small class="${sign(v.realized)}">${ret === null ? '' : pct(ret)}</small></dd></div>
          <div><dt>예산</dt><dd class="mono">${usd(v.budget)}</dd></div>
          <div><dt>${v.date ? md(v.date) : '오늘'} 진입</dt><dd class="mono">${v.entries}/${v.maxTrades}회 · 건너뜀 ${v.skipped}</dd></div>
          <div><dt>그날 손익</dt><dd class="mono"><span class="${sign(v.todayPnl)}">${usd(v.todayPnl)}</span> <small class="muted">${v.gapOnly && !v.gapRiskLimits ? '한도 없음 (장부 전액)' : `한도 -${usd(v.maxDailyLoss)}`}</small></dd></div>
        </dl>
      </section>
      ${gapCard(L)}${compareHtml(L, v)}${swingCard()}
      <section class="card"><h2>보유 <small class="muted">${plist(v).length ? `${plist(v).length}종목` : ''}${dtSecretAt ? ` · 실시간 ${seoulHms(dtSecretAt)}` : ''}</small></h2>${plist(v).length ? plist(v).map(p => {
          const now = p.last || null;  // 손절·목표까지 거리는 현재가 기준 (없으면 진입가 기준)
          return `<dl class="kv" style="margin-bottom:6px">
          <div><dt>종목</dt><dd class="mono">${esc(p.symbol)} <strong style="font-size:1.15em;color:var(--accent)">${qty(p.qty)}주</strong></dd></div>
          <div><dt>진입</dt><dd class="mono">${usd(p.entry)}</dd></div>
          <div><dt>현재가</dt><dd class="mono">${now ? `${usd(now)} <small class="${sign(rel(now, p.entry))}">진입 대비 ${pct(rel(now, p.entry))}</small> <small class="muted">${esc(kst(p.last_at))}</small>` : '<span class="muted">아직 못 받음</span>'}</dd></div>
          ${now ? `<div><dt>평가금액</dt><dd class="mono"><strong>${usd(num(p.qty) * num(now))}</strong></dd></div>` : ''}
          <div><dt>손절</dt><dd class="mono down">${usd(p.stop)} <small>${now ? `현재가에서 ${pct(rel(p.stop, now))} · 진입 대비` : '진입가에서'} ${pct(rel(p.stop, p.entry))}</small></dd></div>
          ${num(p.target) > 0 ? `<div><dt>목표</dt><dd class="mono up">${usd(p.target)} <small>${now ? '현재가에서' : '진입가에서'} ${pct(rel(p.target, now || p.entry))}</small></dd></div>` : `<div><dt>매도</dt><dd class="mono">다음 거래일 시가 <small class="muted">${esc(kst(p.flat_by))}</small></dd></div>`}</dl>
          ${now && num(p.target) > num(p.stop) ? (f => `<div class="gauge" role="img" aria-label="손절과 목표 사이 ${f}% 위치"><span style="width:${f}%"></span></div><div class="gl"><span class="down">손절</span><span class="up">목표</span></div>`)(Math.round(Math.max(0, Math.min(1, (num(now) - num(p.stop)) / (num(p.target) - num(p.stop)))) * 100)) : ''}
        <div class="muted" style="font-size:0.85rem;margin:0 0 10px">${p.basis ? `근거 ${basis(p.basis, v.date)}` : '근거 기록 없음'}</div>`; }).join('') : '<p class="muted" style="margin:0">보유 없음</p>'}</section>
      ${watchCard}${skippedCard}${debateHtml(L, v)}${infraHtml()}
      `)));
    wireDtMarket();
    wireJournal();
  }

  let dbOld = null, dbT0 = null;
  function wireJournal() {
    const cb = el('dtBad');
    if (cb) cb.onchange = () => { dtOnlyBad = cb.checked; renderDaytrade(); };
    const nu = el('dt-debate');
    if (dbOld && nu && dbOld !== nu && dbOld.dataset.sig && dbOld.dataset.sig === nu.dataset.sig) {
      nu.replaceWith(dbOld);   // 다시 붙이면 CSS 애니메이션이 0초부터 새로 시작함 → 원래 시작 시각으로 되돌림
      if (dbT0 !== null) dbOld.getAnimations({ subtree: true }).forEach(a => { a.startTime = dbT0; });
    }
    dbOld = null;
    const pick = el('dbPick'), again = el('dbAgain');
    if (pick) pick.onchange = () => { dbPick = pick.value; renderDaytrade(); };
    const fold = el('dbFold');
    if (fold) fold.ontoggle = () => { try { localStorage.setItem(DB_OPEN_KEY, fold.open ? '1' : '0'); } catch (e) {} };
    const day = el('dbDay');
    if (day) day.onchange = () => { dbDay = day.value; dbPick = null; renderDaytrade(); };
    if (again) again.onclick = () => { const n = el('dt-debate'); if (n) dbMark(n.dataset.key, false); dbRun++; renderDaytrade(); };
  }

