  function krOfficeHtml(K) {
    if (!K) return '';
    const KM = K.paper === false ? '실전' : '모의', [day, nm, wd] = ofNy(undefined, 'Asia/Seoul'), today = K.date === day, pos = K.positions || [], sk = K.skipped || [];
    // 서울 장 09:00~15:20, 엔진 진입·위험 점검 09:15~14:50 (laoer/krtrade/engine.py). shortcut: 한국 휴장일은 공개 데이터에 없어 평일이면 장 날로 봄
    const ph = /Sat|Sun/.test(wd) ? 'off' : nm < 420 || nm >= 1200 ? 'night' : nm < 540 ? 'pre' : nm >= 720 && nm < 780 ? 'lunch' : nm < 920 ? 'open' : 'post';
    const on = today && ph !== 'off' && nm >= 540 && nm < 920, win = on && nm >= 555 && nm < 890;   // 엔진이 오늘 날짜로 돌고 있을 때만
    // 회의: 오늘 남은 가장 최근 판단(건너뛴 후보 신호 시각·진입 시각)이 10분 안
    const M = [...sk.map(k => ({ symbol: k.symbol, time: k.time, skip: true })), ...pos.map(p => ({ symbol: p.name || p.symbol, time: p.entry_time }))]
      .filter(d => today && /^\d\d:\d\d/.test(d.time || '')).map(d => ({ ...d, age: nm - (+d.time.slice(0, 2) * 60 + +d.time.slice(3, 5)) }))
      .filter(d => d.age >= 0 && d.age <= OF_MEET_MIN).sort((a, b) => a.age - b.age)[0];
    const who = !M ? [] : M.skip ? [0, 1, 5] : [0, 1, 2, 3, 4, 5, 6], fresh = M && !M.skip && M.age <= 3;
    const last = pos[pos.length - 1], odds = koOdds(last && last.odds), newsSkip = sk.filter(k => /^DART/.test(k.reason || '')).slice(-1)[0];
    const lines = [
      [!today ? '장 시작 전 · 대기' : on ? '후보 훑는 중' : '오늘 스캔 끝', on],
      [win ? `오늘 ${KM} 진입 ${K.entries}건` : '진입 시간 밖 (09:15~14:50)', win],
      [pos.length ? `${pos.map(p => p.name || p.symbol).join('·')} 손절·목표 지킴` : '보유 없음 · 대기', pos.length > 0],
      [odds && last ? `${last.name || last.symbol} 과거 비슷한 날 다시 돌려 봄: ${odds}` : '후보마다 과거 비슷한 날 다시 돌려 봄', false],
      [`오늘 ${KM} 진입 ${K.entries}건`, false],
      [win ? '위험 종목 지정·급등락 멈춤(VI)·거래정지 확인' : '쉬는 중', win],
      [pos.length ? pos.map(p => `${p.name || p.symbol} ${p.flat_by || ''} 정리`).join('·') : `오늘 ${KM} 주문 ${K.entries}건`, false],
      [newsSkip ? `${newsSkip.symbol || ''} ${krWhy(newsSkip.reason) || newsSkip.reason}` : '쉬는 중', false],
    ];
    let idle = 0;
    const want = lines.map(([, busy], i) => {
      const seat = who.indexOf(i);
      if (seat >= 0) return fresh && (i === 1 || i === 6) ? { at: 'meet', seat, pose: 'hi5', word: '체결 하이파이브' } : { at: 'meet', seat };
      if (busy && i === 2 && !OF_TD) return { at: 'life', list: ['pace'], dur: 'short', lit: true, word: '책상 앞 서성임' };
      if (busy) return { at: 'desk', pose: i === 0 || i === 3 ? 'read' : 'type' };
      return ofRest(idle++, ph, today && (sk.length || (K.closed || []).length)) || { at: 'life', list: OF_IDLE[i], word: '쉬는 중' };
    });
    OF = OF_KR; ofSet(want, ph); OF = OF_US;
    const work = w => w.at !== 'life' || w.lit, n = want.filter(work).length, m = want.filter(w => w.at === 'meet').length;
    return `<section class="office" aria-label="국장 트레이딩룸 상태">
      <h2 class="sign">국장 트레이딩룸 · 서울 · ${n - m}명 근무 중${m ? ` · ${m}명 회의 중` : ''}</h2>
      ${OF_CUT || OF_TD ? '' : `<canvas class="of-sky" id="skyk" width="${OF_W * OF_X}" height="${OF_SKY_H * OF_X}" aria-hidden="true"${OF_US.fail ? ' hidden' : ''}></canvas>`}<div class="of-scene${OF_CUT ? ' cut' : OF_TD ? ' td' : ''}"${OF_US.fail ? ' hidden' : ''}><canvas id="ofk" ${ofWH()} role="img" aria-label="국장 픽셀 사무실: 일하는 중 ${want.filter(w => work(w) && w.at !== 'meet').length}명, 회의 ${want.filter(w => w.at === 'meet').length}명, 쉬는 중 ${want.filter(w => !work(w)).length}명. 각자 상태는 아래 목록"></canvas><div class="of-tags" style="--m:#e8546a" aria-hidden="true">${lines.map((_, i) => ofTagHtml(i, DESKS[i][2])).join('')}</div>${cutHtml()}</div><p class="of-clock"${OF_US.fail ? ' hidden' : ''}>${ofClock()}</p>${cutKey()}${M ? `<p class="of-meet"><b>회의 중</b> ${esc(M.symbol || '')} ${M.skip ? '건너뛰기' : '진입'} 판단 · 서울 ${esc(M.time)}</p>` : ''}
      <ul class="of-list">${lines.map((l, i) => ofCard(i, want[i], work, want[i].word, l[0])).join('')}</ul></section>`;
  }
  // 국장 건너뜀 사유(laoer/krtrade/engine.py _reject 분류, 공개본은 ':'·'(' 앞만) → 쉬운 말. 표현만 바꿈, 원문은 작은 괄호로
  const KR_WHY = [[/^위험 점검 다시 BLOCK/, '주문 직전 위험 점검을 다시 해 보니 걸렸어요'], [/^BLOCK/, '위험 점검에서 걸렸어요'],
    [/^신호 아님/, '사는 신호가 확인되지 않았어요'], [/^계획 없음/, '손절·목표 가격을 정하지 못했어요'], [/^계획만/, '계획만 세우고 주문까지 가지 않았어요'],
    [/^주문 없음/, '살 수량을 정하지 못했어요'], [/^판정 없음/, '점검 결과를 받지 못했어요'], [/^오늘 이미 거래/, '오늘 이 종목은 이미 거래했어요'],
    [/^늦은 신호/, '신호가 난 지 너무 오래돼 놓쳤어요'], [/^타임머신 실패/, '과거 비슷한 날을 다시 돌려 보지 못했어요'],
    [/^타임머신 손절 쪽/, '다시 돌려 보니 목표보다 손절에 먼저 닿는 쪽으로 기울었어요'], [/^DART 확인 실패/, '공시를 확인하지 못했어요'],
    [/^DART 주요 공시/, '최근 중요한 공시가 있었어요'], [/^진입 시간 밖/, '새로 살 수 있는 시간(09:15~14:50)이 아니었어요'],
    [/^현재가 없음/, '지금 가격을 받지 못했어요'], [/^현재가가 손절가 이하/, '지금 가격이 이미 손절 가격 아래였어요'],
    [/^가격이 올라 손실 한도 초과/, '그사이 가격이 올라 한 번에 잃을 수 있는 돈이 한도를 넘었어요'], [/^모의 현금 부족/, '모의 계좌 현금이 부족했어요'],
    [/^처리 오류/, '처리하다 오류가 났어요']];
  // '주문 없음 · 손익비 부족 0.26 < 1' 처럼 봇이 공개한 수량 단계 분류 (미장 '수량 0 · …' 도 같음)
  const sizeWhy = r => { const m = /^(?:주문 없음|수량 0) · (.+)$/.exec(r || ''); return m && m[1].replace(/^손익비 부족(?: (.+))?$/, (_, v) => `가격 대비 손익비 부족${v ? ` (${v})` : ''} · 목표까지 남은 폭이 손절까지 폭에 비해 작아요`); };
  // '계획 없음 · 상한가 330,500 318,500' 처럼 봇이 스킬(exit.py) 거절 문구를 나눈 분류
  const planWhy = r => { const m = /^계획 없음 · (?:상한가 ([\d,]+) ([\d,]+)$|(손절 폭)$|(범위 없음)$)/.exec(r || ''); return !m ? null : m[1] ? `목표가(${m[1]}원)가 오늘 상한가(${m[2]}원)보다 높아서 사지 않아요` : m[3] ? '손절가가 진입가와 너무 가까워서 사지 않아요' : '장 시작 15분 가격 범위가 없어서 사지 않아요'; };
  const krWhy = r => { const s = sizeWhy(r) || planWhy(r); if (s) return s; const m = KR_WHY.find(([re]) => re.test(r || '')); return m ? m[1] : null; };
  // 국장 위험 점검(trader-kr-risk) 막힘 세부 이유: 봇이 공개한 분류어(krtradeLog skipped.risk)만 쉬운 말로 (금액·수량 없음)
  const KR_RISK = { '상태 모름': '종목 상태를 받지 못했어요', '종목': '거래하지 않는 종류이거나 거래정지·정리매매 종목이에요',
    '유의': '투자경고·위험·과열 같은 위험 종목으로 지정돼 있어요', '형식': '주문 형식이 맞지 않아요', '계획 날짜': '오늘 세운 계획이 아니에요',
    '공매도': '공매도는 하지 않아요', '가격': '가격이 없거나 이미 손절 가격 아래예요', '차단 목록': '사지 않기로 정해 둔 종목이에요',
    '금액': '주문 금액이 허용 범위를 벗어나요', '현금': '남는 현금이 부족해요', '종목 한도': '한 종목에 너무 많이 담게 돼요',
    '손절': '손절 가격이 없거나 맞지 않아요', '비용': '수수료·세금이 감수할 손실에 비해 너무 커요',
    '손실': '손절까지 거리가 멀어 한 번에 잃을 수 있는 돈이 한도를 넘어요', '목표': '목표 가격이 맞지 않아요',
    '손익비': '노릴 수 있는 이익이 감수할 손실에 비해 너무 작아요', '가격제한': '상한가에 막혀 닿을 수 없는 가격이에요',
    '하루 손실': '오늘 손실 한도를 넘을 수 있어요', '거래 수': '오늘 살 수 있는 횟수를 넘어요', '하루 주문': '오늘 낼 수 있는 주문 수를 넘어요',
    '중복': '같은 종목을 이미 주문했어요', '시간': '지금은 새로 살 수 없는 시간이에요', '공시': '확인할 공시가 있어요' };
  const krRiskWhy = ks => [...new Set((Array.isArray(ks) ? ks : []).map(k => KR_RISK[k] || '다른 위험 규칙에 걸렸어요'))];
  const KR_EXIT = { target: '목표가', stop: '손절', flat: '마감 정리' };   // 시각은 옆에 따로 붙으므로 '15:15 정리 서울 15:15' 처럼 겹치지 않게
  // 국장 토론룸: 엔진(laoer/krtrade/engine.py _candidate) 판단 순서. 건너뛴 사유 분류 → 몇 번째 단계에서 멈췄나
  const KR_STAGE = [[/^AI 보류/, 4.5], [/^(BLOCK|신호 아님|계획 없음|계획만|주문 없음|판정 없음)/, 0], [/^오늘 이미 거래/, 1], [/^늦은 신호/, 2], [/^타임머신/, 3],
    [/^DART/, 4], [/^위험 점검 다시/, 5], [/^진입 시간 밖/, 6], [/^(현재가|가격이 올라|모의 현금)/, 7]];
  const KR_STAGE_KO = ['사는 조건·계획·수량·위험 점검', '같은 종목 거래 확인', '신호 시각 확인', '과거 비슷한 날 다시 돌려 보기', '공시 확인', '주문 직전 위험 점검', '진입 시간 확인', '주문'];
  // 국장 판단 목록: 공개 krtradeLog.journal(거래·건너뛴 후보) + 아직 journal 에 없는 보유. journal 이 없던 예전 공개본이면 오늘 건너뛴 후보만
  function krDecisions(K) {
    const rows = Array.isArray(K.journal) ? K.journal : null, out = [], wi = {};   // wi: 장 마감 뒤 '샀다면' (journal kind whatif)
    (rows || []).forEach(r => { if (r.kind === 'whatif') wi[`${r.date}|${r.symbol}|${r.entry_time}`] = r; });
    (rows || []).forEach(r => {
      if (r.kind === 'trade') out.push({ kind: 'trade', date: r.date, time: r.entry_time, symbol: r.symbol, ev: r.entry_evidence, odds: r.timemachine_odds, tm: r.timemachine_stats, stopRule: r.stop_rule,
        targetR: r.target_r, exitReason: r.exit_reason, exitTime: r.exit_time, pnlR: r.pnl_r, maeR: r.mae_r, mfeR: r.mfe_r, bad: r.rule_violation });
      else if (r.kind === 'candidate') out.push({ kind: 'skip', date: r.date, time: r.entry_time, symbol: r.symbol, ev: r.entry_evidence, odds: r.timemachine_odds, tm: r.timemachine_stats, reason: r.reject_reason || '사유 없음', riskWhy: r.risk_why, wi: wi[`${r.date}|${r.symbol}|${r.entry_time}`] || null });
    });
    if (!rows) (K.skipped || []).forEach(k => out.push({ kind: 'skip', date: K.date, time: k.time, symbol: k.symbol, ev: null, reason: k.reason || '사유 없음', riskWhy: k.risk }));
    (K.positions || []).forEach(p => {
      if (out.some(d => d.kind === 'trade' && d.date === K.date && d.symbol === p.symbol && d.time === p.entry_time)) return;
      out.push({ kind: 'open', date: K.date, time: p.entry_time, symbol: p.symbol, ev: p.evidence, odds: p.odds, tm: p.tm, stopRule: p.stop_rule, targetR: p.target_r, flat: p.flat_by });
    });
    return dbKeyed(out);
  }
  const krWiTxt = w => num(w.pnl_r) === null ? '샀다면 계산 불가' : `샀다면 ${dbR(w.pnl_r)} ${{ target: '목표', stop: '손절', flat: '마감' }[w.exit_reason] || ''}`.trim();
  // 타임머신 숫자 (timemachine_stats). 판정은 모의 재생으로만 하고(본전 비율 - 5%p 아래면 '손절 쪽'), 과거 재적용 횟수는 참고
  function krTmTxt(t) {
    if (!t || !(num(t.replays) > 0)) return '';
    const n = x => Math.round(x * t.replays).toLocaleString('ko-KR'), touched = t.p_target + t.p_stop, even = 100 / (1 + t.r), h = t.hist;
    let s = ` 이 종목의 최근 ${t.sessions}거래일 5분봉에서 같은 시각(±10분) 봉을 무작위로 이어 붙여 산 뒤 15:20까지 ${num(t.replays).toLocaleString('ko-KR')}번 돌렸어요: 손절 먼저 ${n(t.p_stop)}번 · 목표 먼저 ${n(t.p_target)}번 · 끝까지 둘 다 안 닿음 ${n(t.p_neither)}번.`;
    if (touched > 0) s += ` 어느 쪽이든 닿은 것 중 목표는 ${(100 * t.p_target / touched).toFixed(0)}% (목표 ${t.r}R의 본전은 ${even.toFixed(0)}%, ${(even - 5).toFixed(0)}% 아래면 사지 않아요).`;
    if (h) s += ` 참고(판정엔 안 씀): 같은 규칙을 지난 ${h.sessions}거래일에 그대로 해 보면 신호 ${h.triggered}번 중 손절 ${h.stop}번 · 목표 ${h.target}번 · 둘 다 안 닿음 ${h.close}번.`;
    return s;
  }
  // 국장 토론 대사: 국장 엔진이 남긴 기록만 (미장 단계·토스·야후 문구 안 씀). 판단·숫자는 봇 기록 그대로
  function krDbLines(d, K) {
    const out = [], say = (role, stance, text, tech) => out.push({ role, stance, text, tech });
    // 갭 따라가기 진입(손절 규칙에 '갭')이면 돌파 대사 대신 실제 갭 숫자로 (오늘 건은 K.gap 의 % · 손절선, 지난 건은 규칙 이름만)
    if (d.kind !== 'skip' && /갭/.test(d.stopRule || '')) {
      const g = K && K.gap && K.gap.date === d.date ? K.gap : null, mode = K && K.paper === false ? '실전' : '모의투자', gp = g && num(g.gapPct), th = K && num(K.gapMin);
      say('entry', 'neutral', `${d.symbol} ${g && g.side ? `${g.side === '위' ? '레버리지' : '인버스'} ` : ''}갭 따라가기를 검토했어요.`, '코스닥150 갭 규칙 · 하루 1번');
      if (gp !== null) say('scan', 'pro', `KODEX 코스닥150이 전날 종가보다 ${gp > 0 ? '+' : ''}${gp.toFixed(2)}% ${gp > 0 ? '높게' : '낮게'} 시작했어요${th ? ` (기준 ±${th}% 이상, 넘은 만큼 ${(Math.abs(gp) - th).toFixed(2)}%p)` : ''}.`, '09:00 시가 vs 전날 종가');
      say('risk', 'pro', '갭 방향 그대로 따라 사요 (위로 갭이면 레버리지, 아래로 갭이면 인버스).', '갭 따라가기');
      say('exit', 'con', `틀리면: ${d.stopRule}${g && num(g.level) ? ` — 코스닥150이 ${num(g.level).toLocaleString('ko-KR')} 밑으로 돌아오면 바로 팔아요` : ''}.`, '손절 규칙');
      say('exit', 'pro', `목표가는 없어요. ${d.flat || '15:18'} 에 시장가로 정리해요.`, '시간 정리');
      say('entry', 'neutral', `결론은 사는 거예요${g ? ` (${mode})` : ''}. 하루 한 번만 해요.`, '');
      if (d.kind === 'trade') say('entry', 'neutral', `복기: ${dbSize(d.pnlR)} 끝났어요 (${dbR(d.pnlR)}).`, '');
      return out;
    }
    const e = d.ev || {}, enter = d.kind !== 'skip', st = enter ? 9 : (KR_STAGE.find(([re]) => re.test(d.reason || '')) || [null, -1])[1], past = k => st > k;
    const raw = String(d.reason || '').split(':')[0].trim(), why = krWhy(d.reason) || d.reason, no = role => say(role, 'con', why.endsWith('사지 않아요') ? `${why}.` : `${why} → 사지 않아요.`, raw);
    const o = String(d.odds || ''), rw = krRiskWhy(d.riskWhy), rwTxt = rw.length ? rw.join('. ') + '.' : '자세한 이유는 공개 기록에 남지 않았어요.';
    say('entry', 'neutral', `${d.symbol}를 살지 검토했어요.${e.bar ? ` 서울 ${e.bar}에 장 초반 고점을 넘었어요.` : ''}`, '장 초반 범위 돌파 후보 · ORB');
    if (num(e.pctOver) !== null) say('scan', 'pro', num(e.pctOver) > 0 ? `장 초반 고점을 넘었어요 (+${num(e.pctOver).toFixed(2)}%).` : `장 초반 고점 대비 ${num(e.pctOver).toFixed(2)}%에서 마감했어요.`, '신호 봉 종가 vs 시가 범위 고가');
    if (st === 0) { if (/^BLOCK/.test(d.reason)) say('risk', 'con', `위험 점검에서 걸려서 사지 않았어요. ${rwTxt}`, `trader-kr-risk · ${raw}`); else no(/^계획/.test(d.reason) ? 'exit' : /^주문 없음/.test(d.reason) ? 'budget' : 'scan'); }
    if (past(0)) say('risk', 'pro', '국장 스킬 점검(사는 조건·손절 목표 계획·살 수량·위험 점검)을 통과했어요.', 'trader-kr check');
    if (st === 1) no('order');
    if (st === 2) no('entry');
    if (st === 3) say('tm', 'con', `${why} → 사지 않아요.${krTmTxt(d.tm)}`, raw);
    else if (past(3) && o) say('tm', /목표 쪽/.test(o) ? 'pro' : /손절 쪽/.test(o) ? 'con' : 'neutral', (/목표 쪽/.test(o) ? '다시 돌려 보니 목표 쪽으로 기울었어요.'
      : /손절 쪽/.test(o) ? '다시 돌려 보니 손절 쪽으로 기울었어요.' : '다시 돌려 보니 본전에 가까웠어요.') + krTmTxt(d.tm), `trader-kr-timemachine · ${o}`);
    if (past(4)) say('news', 'pro', '최근 중요한 공시가 없었어요.', 'DART 공시 확인'); else if (st === 4) no('news');
    if (past(5)) say('risk', 'pro', '주문 직전에 위험 점검을 다시 해도 통과했어요.', 'trader-kr-risk 재확인'); else if (st === 5) say('risk', 'con', `주문 직전에 위험 점검을 다시 해 보니 걸렸어요. ${rwTxt}`, raw);
    if (st === 6) no('entry');
    if (st === 7) no(/^모의 현금/.test(d.reason) ? 'budget' : 'order');
    if (st === -1) say('entry', 'con', `건너뛴 이유: ${why}.`, raw);
    if (enter) {
      if (num(d.targetR) !== null) say('exit', 'pro', `맞으면 감수한 손실의 ${num(d.targetR)}배를 노려요 (+${num(d.targetR)}R).`, 'R = 손절까지 잃는 금액 단위');
      if (d.stopRule) say('exit', 'con', '틀리면 정해 둔 손절 가격에서 팔아 감수한 만큼 잃어요 (-1R).', `손절 규칙 ${d.stopRule}`);
    }
    say('entry', 'neutral', enter ? `결론은 사는 거예요 (${K && K.paper === false ? '실전' : '모의투자'}). 규칙 점검을 모두 통과했어요.` : `결론은 보류예요. ${st >= 0 ? `${KR_STAGE_KO[st] || 'AI 토론'}에서 멈췄어요.` : `${why}.`}`, enter ? '' : raw);
    if (d.kind === 'trade') {
      say('entry', 'neutral', `복기: ${dbSize(d.pnlR)} 끝났어요 (${dbR(d.pnlR)}). 갖고 있는 동안 가장 나빴을 때 ${dbR(d.maeR)}, 가장 좋았을 때 ${dbR(d.mfeR)}.`,
        `${d.exitTime ? `서울 ${d.exitTime} ` : ''}${KR_EXIT[d.exitReason] || d.exitReason || '청산'} · 최대 불리/유리`);
      if (d.bad) say('risk', 'neutral', `규칙을 어긴 기록이 있어요: ${d.bad}`);
    }
    if (d.wi) say('entry', 'neutral', num(d.wi.pnl_r) === null ? '복기: 진입가·손절·목표가 나오지 않은 후보라 샀다면은 계산할 수 없어요.'
      : `복기: 샀다면 ${dbSize(d.wi.pnl_r)} 끝났을 거예요 (${dbR(d.wi.pnl_r)}). 가장 나빴을 때 ${dbR(d.wi.mae_r)}, 가장 좋았을 때 ${dbR(d.wi.mfe_r)}. 그날 가격으로 다시 계산한 것이고 실제 거래는 아니에요.`,
      num(d.wi.pnl_r) === null ? '' : `${d.wi.exit_time ? `서울 ${d.wi.exit_time} ` : ''}${KR_EXIT[d.wi.exit_reason] || d.wi.exit_reason} · 그날 봉 재현, 수수료·세금 전`);
    return out;
  }
  // 사기 직전 AI 토론 (laoer/aigate.py)을 토론룸 대사에 끼운다: 결론 앞에, 찬성/반대 개수에는 안 셈
  function dbAi(lines, d, ai) {
    const a = (ai || []).find(x => x.date === d.date && x.symbol === d.symbol);
    if (!a || (d.kind === 'skip' && !/^AI/.test(d.reason || ''))) return lines;
    const say = (role, who, text) => ({ role, stance: 'neutral', text: `${who}: ${text}`, tech: 'AI 토론 · Claude' });
    const add = [say('scan', 'AI 강세', a.bull), say('tm', 'AI 약세', a.bear), say('risk', 'AI 리스크', a.risk), say('entry', `AI 결론 (${a.go ? '진입' : '보류'} 의견 · 참고만)`, a.conclusion)];
    const i = lines.findIndex(x => /^(결론|봇은 이 종목)/.test(x.text));
    return i < 0 ? [...lines, ...add] : [...lines.slice(0, i), ...add, ...lines.slice(i)];
  }
  const KR_NONE = t => `<p class="muted" style="margin:0">국장은 아직 이 기록이 없어요${t ? ` (${t})` : ''}</p>`;
  // 타점(개장 15분 고가)까지 진행 막대: 3% 아래 = 빈 막대, 타점 이상 = 가득
  // 돌파가(orHigh)는 데이터에 있을 때만 붙임 (지어내지 않음)
  const wgap = (it, kr) => { const p = num(it.pctOver), h = num(it.orHigh); if (!Number.isFinite(p)) return '';
    if (p > 0) return `돌파가 위 +${p.toFixed(2)}%`;
    return `${h > 0 ? `돌파가 ${kr ? `${Math.round(h).toLocaleString('ko-KR')}원` : `$${h.toFixed(2)}`}까지 ` : ''}${(-p).toFixed(2)}% 남음`; };
  const wbar = (it, kr) => { const p = num(it.pctOver); if (!Number.isFinite(p)) return '';
    const f = Math.max(0, Math.min(1, 1 + p / 3)) * 100, hit = p > 0;
    return `<div title="초반 고점(사는 가격) 대비 ${p > 0 ? '+' : ''}${p.toFixed(2)}%" style="position:relative;height:8px;min-width:90px;border-radius:4px;background:var(--soft)">
      <div style="width:${f.toFixed(0)}%;height:100%;border-radius:4px;background:${hit ? 'var(--ok)' : 'var(--accent)'}"></div></div>
      <div class="mono" style="font-size:0.78rem">${wgap(it, kr)}</div>`; };
  // 최근 5분봉 종가 (레인지 고가 대비 %) 작은 그래프, 점선 = 타점
  const wspark = it => { const b = (it.bars || []).map(num).filter(Number.isFinite); if (b.length < 2) return '';
    const w = 120, h = 30, lo = Math.min(0, ...b), hi = Math.max(0, ...b), sx = i => i * w / (b.length - 1), sy = v => h - 2 - (v - lo) / ((hi - lo) || 1) * (h - 4);
    return `<svg viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="img" aria-label="최근 5분 가격 ${b.length}개, 마지막 ${b[b.length - 1]}%">
      <line x1="0" x2="${w}" y1="${sy(0).toFixed(1)}" y2="${sy(0).toFixed(1)}" stroke="var(--low)" stroke-dasharray="3 3"/>
      <polyline fill="none" stroke="var(--accent)" stroke-width="1.5" points="${b.map((v, i) => `${sx(i).toFixed(1)},${sy(v).toFixed(1)}`).join(' ')}"/>
      <circle cx="${sx(b.length - 1).toFixed(1)}" cy="${sy(b[b.length - 1]).toFixed(1)}" r="2.5" fill="var(--accent)"/></svg>`; };
  // 국장 감시 현황 라이브 줄 (미장 dtPulseHtml 자리). 시각은 서울, 스캔은 5분마다 · 진입 시간(until)까지
  function krPulseHtml() {
    const K = krView(secret && secret.krtrade), W = K && K.watch;
    if (!W || !W.atIso) return '';
    const now = Date.now(), at = Date.parse(W.atIso), until = W.until ? Date.parse(W.until) : null;
    const hms = t => new Date(t).toLocaleTimeString('en-GB', { timeZone: 'Asia/Seoul', hourCycle: 'h23' });
    const age = Math.max(0, Math.round((now - at) / 1000)), dur = agoLong;
    const ended = until && now > until;
    if (ended && age > CLOSED_SEC) return `<span class="pill idle">휴장</span> <span class="mono">마지막 스캔 ${wdHm(at)}</span> <span class="muted">(${dur(age)} 전)</span>`;
    const state = ended ? 'idle' : age > 2400 ? 'bad' : age > 1200 ? 'warn' : 'ok';   // 공개본은 최대 약 10분 늦고, 스캔 자체도 몇 분 걸림
    const label = { ok: '도는 중', warn: '늦음', bad: '멈춘 듯', idle: '오늘 확인 끝' }[state];
    return `<span class="pill ${state}">${label}</span> <span class="mono">마지막 스캔 ${hms(at)}</span> <span class="muted">(${dur(age)} 전)</span>
      ${Number.isFinite(W.scanSec) ? `· <span class="mono">스캔 ${dur(W.scanSec)}</span>` : ''}${until ? ` · <span class="muted">오늘 스캔은 서울 ${hms(until).slice(0, 5)}까지</span>` : ''}
      <span class="muted">· 공개본 (최대 약 10분 늦음)</span>`;
  }
  setInterval(() => { const b = document.getElementById('kr-pulse'); if (b && !document.hidden) b.innerHTML = krPulseHtml(); }, 1000);
  // 감시 현황 표 (미장·국장 공용): 오늘 안 살 종목(off)은 아래 접힌 줄로. 펼침은 폴링 재렌더에도 유지
  const wOpen = {};
  document.addEventListener('toggle', e => { const k = e.target.dataset && e.target.dataset.wfold; if (k) wOpen[k] = e.target.open; }, true);
  function wTable(k, items, off, row) {
    const t = L => `<div class="table-wrap"><table class="wtab">
      <thead><tr><th>종목</th><th>사는 가격까지 <small class="muted">(타점)</small></th><th>최근 흐름 <small class="muted">(5분봉) 점선 = 사는 가격</small></th><th>거래량</th><th>왜 아직 진입 안 했나</th></tr></thead><tbody>
      ${L.map(row).join('')}</tbody></table></div>`;
    const on = items.filter(it => !off(it)), no = items.filter(off);
    return (on.length ? t(on) : '<p class="muted" style="margin:0">지금 살 수 있는 종목 없음</p>') +
      (no.length ? `<details class="fold" data-wfold="${k}"${wOpen[k] ? ' open' : ''} style="margin-top:8px"><summary>오늘 진입 안 함 ${no.length}개</summary>${t(no)}</details>` : '');
  }
  // 국장 종목별 표. 국장 스킬 조건 그대로: 첫 15분 고가 위 5분봉 마감 + 신호 15분 안 + 진입 시간. 거래량 조건(기본 1.5배)은 신호 봉 기준이라 표의 배수(마지막 봉)는 참고
  function krWatchHtml(W, J, date) {
    const why = {}; (J || []).forEach(r => { if (r.kind === 'candidate' && r.date === date && r.reject_reason) why[r.symbol] = r.reject_reason; });   // 건너뛴 사유: 공개 journal (symbol 은 re() 로 같은 이름표)
    if (!W) return '<p class="muted" style="margin:0">아직 종목별 확인 전이에요 (09:15~14:50 사이 5분마다)</p>';
    if (!W.items.length) return '<p class="muted" style="margin:0">지켜볼 종목 없음</p>';
    const out = !!(W.until && Date.now() > Date.parse(W.until));
    const conds = it => [['돌파', !!it.hitAt]].concat(it.hitAt ? [['신호 15분 안', it.age <= 15]] : [], [['진입 시간', !out]]);
    const chips = it => conds(it).map(([k, ok]) => `<span class="pill ck ${ok ? 'ok' : 'bad'}">${ok ? '✓' : '✗'} ${esc(k)}</span>`).join(' ');
    const need = it => [out ? '진입 시간 밖' : '', !it.hitAt ? (num(it.pctOver) > 0 ? '' : wgap(it, true))
      : it.age > 15 ? `${esc(it.hitAt)}에 이미 돌파함 (15분 지나 대상 아님)` : `${esc(it.hitAt)} 돌파${why[it.symbol] ? '' : ' (공시·위험 점검 등 결과는 건너뛴 후보 참고)'}`,
      why[it.symbol] ? `건너뜀: ${esc(krWhy(why[it.symbol]) ? `${krWhy(why[it.symbol])} (${why[it.symbol]})` : why[it.symbol])}` : ''].filter(Boolean).join(' · ');
    return `${wTable('kr', W.items, it => it.hitAt && it.age > 15, it => `<tr${it.hitAt && it.age > 15 ? ' style="opacity:0.6"' : ''}><td class="sym"><strong>${esc(it.symbol)}</strong></td><td>${wbar(it, true)}</td><td>${wspark(it)}</td>
        <td>${Number.isFinite(num(it.volX)) ? `<span class="mono">${esc(it.volX)}배</span> <small class="muted">(참고)</small>` : ''}</td><td class="why" style="font-size:0.85rem"><div>${need(it)}</div><div style="margin-top:3px">${chips(it)}</div></td></tr>`)}
      <p class="muted" style="margin:6px 0 0;font-size:0.78rem">사는 가격 = 장 시작 뒤 첫 15분 동안의 고점. 거래량 배수는 마지막 5분봉 ÷ 첫 15분의 5분 평균이에요. 사려면 돌파한 5분봉의 거래량이 이 평균의 1.5배(설정값) 이상이어야 해요. 실제로 살지는 타임머신·DART 공시·위험 점검까지 거쳐 정해요.</p>`;
  }
  // 백테스트·참고 '쉬운 요약' (국장): backtestVolume(true) 의 고정 결과 ④ (2026-10-19 ~ 12-17, 44일, 1.5배 이상 하루 3건)를 풀어 쓴 것. 읽기 전용
  function krEasyCard() {
    const x = [['비용 없음', 117, 44, -0.04, -4.2], ['수수료 + 매도세', 117, 41, -0.10, -11.7], ['미끄러짐 0.1%까지', 117, 41, -0.14, -16.2]];
    return `<section class="card easy"><h2>국장 백테스트 쉬운 요약 <small class="muted">44거래일 · 5분봉 · 참고용 · 지금 실전 규칙(갭 따라가기)은 따로</small></h2>
      <p style="margin:0 0 8px;font-size:1rem"><b>결론: 예전 초반 돌파 규칙은 비용을 빼면 손해였어요.</b> 비용 없이도 살짝 마이너스였고, 수수료·세금·미끄러짐이 더해질수록 손해가 커졌어요.</p>
      <div class="etiles">${x.map(([k, n, w, a, tot]) => `<div class="et"><span>${k}</span><b class="${sign(tot)}">${rv(tot, true, 1)}</b><small>${n}번 · 이긴 비율 ${w}% · 평균 ${rv(a, true)}</small></div>`).join('')}</div>
      <p class="muted" style="margin:6px 0 0;font-size:0.85rem">R = 처음 정한 손절까지 잃는 금액 1회분. 실제 거래가 아닌 과거 계산이에요.</p></section>`;
  }
  // 국장 탭 전체 (공개 krtradeLog 만: 종목·서울 시각·사유 분류·R·%, 금액·수량 없음). 미장 탭과 같은 카드 순서, 미장 데이터와 섞지 않음
  function krTabHtml(K, v) {
    if (!K) return '<section class="card"><h2>국장 단타</h2><p class="muted" style="margin:0">국장 기록이 아직 없어요 (국장 봇이 꺼져 있거나 첫 기록 전)</p></section>';
    // 종목은 '삼성전자(005930)'로: 탭 입구에서 한 번 바꿔 아래 모든 카드(사무실·토론룸·표)가 같이 씀. 이름 모르면 코드만
    const NM = { ...(K.names || {}) }; (K.positions || []).forEach(p => { if (p.name) NM[p.symbol] = p.name; });
    const lab = s => NM[s] ? `${NM[s]}(${s})` : s, re = x => ({ ...x, symbol: lab(x.symbol) });
    K = { ...K, positions: (K.positions || []).map(p => ({ ...re(p), name: null })), closed: (K.closed || []).map(re), skipped: (K.skipped || []).map(re),
      recaps: (K.recaps || []).map(d => ({ ...d, list: (d.list || []).map(re) })), watch: K.watch && { ...K.watch, items: (K.watch.items || []).map(re) }, journal: Array.isArray(K.journal) ? K.journal.map(re) : K.journal };
    const pos = K.positions || [], sk = K.skipped || [], rc = K.recaps || [], J = Array.isArray(K.journal) ? K.journal : null;
    const rr = x => num(x) === null ? '' : `<span class="mono ${sign(x)}">${num(x) > 0 ? '+' : ''}${num(x).toFixed(2)}R</span>`;
    const why = r => krWhy(r) ? `${esc(krWhy(r))} <small class="muted">(${esc(r)})</small>` : esc(r || '사유 없음');
    const nm = esc;
    const pb = (ev, p) => '근거 ' + [ev && ev.bar ? `서울 ${esc(ev.bar)}에 장 초반 고점을 넘고${num(ev.pctOver) === null ? '' : ` +${num(ev.pctOver).toFixed(2)}%`}` : '',
      p.stop_rule ? `손절 ${esc(p.stop_rule)}` : '', num(p.target_r) === null ? '' : `목표 ${num(p.target_r)}R`, p.flat_by ? `${esc(p.flat_by)} 정리` : '',
      p.odds ? `과거 비슷한 날: ${esc(String(p.odds).split(/[:(]/)[0].trim())}` : ''].filter(Boolean).join(' · ');
    // 최근 거래: journal 거래 줄 (예전 공개본이면 날짜별 복기 목록)
    const T = J ? J.filter(r => r.kind === 'trade').slice().reverse().slice(0, 30).map(r => ({ date: r.date, symbol: r.symbol, entry: r.entry_time, exit: r.exit_time, r: r.pnl_r, why: KR_EXIT[r.exit_reason] || r.exit_reason }))
      : rc.flatMap(d => (d.list || []).map(t => ({ date: d.date, symbol: t.symbol, entry: t.entry, exit: '', r: t.r, why: t.exit })));
    const basisRow = t => { const j = (J || []).find(r => r.kind === 'trade' && r.date === t.date && r.symbol === t.symbol && r.entry_time === t.entry);
      return j ? `<tr class="basis"><td></td><td colspan="4" class="muted" style="font-size:0.78rem;padding-top:0">${pb(j.entry_evidence, { stop_rule: j.stop_rule, target_r: j.target_r })}</td></tr>` : ''; };
    // 잠금 해제(v = secret.krtrade): 미장 탭과 같은 장부·현재가·손절·목표. 금액은 secret 에서만
    const won = x => money(x, 'KRW'), rel = (x, base) => num(x) !== null && num(base) ? num(x) / num(base) - 1 : null;
    const hold = v ? v.positions.map(p => {
      const now = p.last || null, q = (K.positions || []).find(x => x.symbol === lab(p.symbol));
      return `<dl class="kv" style="margin-bottom:6px">
        <div><dt>종목</dt><dd class="mono">${esc(lab(p.symbol))} <strong style="font-size:1.15em;color:var(--accent)">${qty(p.qty)}주</strong></dd></div>
        <div><dt>진입</dt><dd class="mono">${won(p.entry)} <small class="muted">${p.entry_time ? `${esc(p.entry_time)} 매수` : ''}</small></dd></div>
        <div><dt>현재가</dt><dd class="mono">${now ? `${won(now)} <small class="${sign(rel(now, p.entry))}">진입 대비 ${pct(rel(now, p.entry))}</small> <small class="muted">${esc(String(p.last_at || '').slice(11, 19))}</small>` : '<span class="muted">아직 못 받음</span>'}</dd></div>
        ${now ? `<div><dt>평가금액</dt><dd class="mono"><strong>${won(p.qty * now)}</strong></dd></div>` : ''}
        <div><dt>손절</dt><dd class="mono down">${p.stop > 0 ? won(p.stop) : '없음'} <small>${q && q.stop_rule ? `${esc(q.stop_rule)} · 환산 ` : ''}${p.stop > 0 ? `${now ? `현재가에서 ${pct(rel(p.stop, now))} · 진입 대비` : '진입가에서'} ${pct(rel(p.stop, p.entry))}` : ''}</small></dd></div>
        ${now ? `<div><dt>평가손익 <small class="muted">수수료·세금 전</small></dt><dd class="mono ${sign(now - p.entry)}">${sgnMoney((now - p.entry) * p.qty, 'KRW')} <small>${pct(rel(now, p.entry))}</small></dd></div>` : ''}
        ${p.target > 0 ? `<div><dt>목표</dt><dd class="mono up">${won(p.target)} <small>${now ? '현재가에서' : '진입가에서'} ${pct(rel(p.target, now || p.entry))}</small></dd></div>`
          : `<div><dt>정리 시각</dt><dd class="mono">${esc(p.flat_by || '?')} <small class="muted">목표가 없이 이 시각에 시장가로 팔아요</small></dd></div>`}</dl>
        ${now && p.target > p.stop ? (f => `<div class="gauge" role="img" aria-label="손절과 목표 사이 ${f}% 위치"><span style="width:${f}%"></span></div><div class="gl"><span class="down">손절</span><span class="up">목표</span></div>`)(Math.round(Math.max(0, Math.min(1, (now - p.stop) / (p.target - p.stop))) * 100)) : ''}
        <div class="muted" style="font-size:0.85rem;margin:0 0 10px">${q ? pb(q.evidence, q) : '근거 기록 없음'}</div>`; }).join('')
      : pos.map(p => `<div style="margin-bottom:6px"><div><strong>${nm(p.symbol)}</strong> <span class="muted mono">${esc(p.entry_time || '?')} 진입</span></div>
        <div class="muted" style="font-size:0.85rem">${pb(p.evidence, p)}</div></div>`).join('');
    const nHold = v ? v.positions.length : pos.length, ret = v && num(v.budget) ? v.equity / v.budget - 1 : null;
    const money4 = !v ? '' : `<dl class="kv" style="margin-top:8px">
        <div><dt>장부 <small class="muted">보유는 현재가로</small></dt><dd class="mono">${won(v.equity)} <small class="${sign(ret)}">${pct(ret)}</small></dd></div>
        <div><dt>예산</dt><dd class="mono">${won(v.budget)}</dd></div>
        <div><dt>현금</dt><dd class="mono">${won(v.cash)}</dd></div>
        <div><dt>${v.date ? md(v.date) : '오늘'} 실현 손익</dt><dd class="mono ${sign(v.todayPnl)}">${sgnMoney(v.todayPnl, 'KRW')} <small class="muted">청산 ${v.closedToday}건</small></dd></div></dl>`;
    const vt = v && v.trades.length ? `<div class="table-wrap" style="margin-top:8px"><table>
        <thead><tr><th>날짜</th><th>종목</th><th class="num">수량</th><th class="num">산 가격 → 판 가격</th><th class="num">손익</th><th>사유</th></tr></thead><tbody>
        ${v.trades.map(t => `<tr><td class="mono">${md(t.date)}</td><td>${esc(lab(t.symbol))}</td><td class="num mono">${qty(t.qty)}</td>
          <td class="num mono">${won(t.entry)} → ${won(t.exit)}</td><td class="num mono ${sign(t.pnl)}">${sgnMoney(t.pnl, 'KRW')}</td><td>${esc(KR_EXIT[t.reason] || t.reason || '')}</td></tr>`).join('')}
        </tbody></table></div>` : '';
    const jr = J ? journalCard({ paper: true, rows: J }, true) : `<section class="card"><h2>거래 기록 분석 <small class="muted">(journal)</small></h2>${KR_NONE('봇이 다음 업데이트부터 올려요')}</section>`;
    const recentBody = `${T.length ? `<div class="table-wrap"><table>
          <thead><tr><th>날짜</th><th>종목</th><th>산 시각 → 판 시각</th><th class="num">결과</th><th>사유</th></tr></thead><tbody>
          ${T.map(t => `<tr><td class="mono">${md(t.date)}</td><td>${esc(t.symbol)}</td><td class="mono">${esc(t.entry || '?')}${t.exit ? ` → ${esc(t.exit)}` : ''}</td><td class="num">${rr(t.r)}</td><td>${esc(t.why || '')}</td></tr>${basisRow(t)}`).join('')}
          </tbody></table></div>` : '<p class="muted" style="margin:0">아직 거래가 없어요</p>'}${vt}`;
    const recapBody = `${rc.length ? rc.map(d => `
        <div style="padding:8px 0;border-top:1px solid var(--line)"><div><strong>${md(d.date)}</strong> <span class="muted">거래 ${d.trades}건 · ${d.wins}승 ${d.losses}패${d.totalR === null ? '' : ` · 합계 ${rr(d.totalR)}`}</span></div>
          ${(d.list || []).length ? `<div class="mono" style="font-size:0.85rem">${d.list.map(t => `${esc(t.symbol)} ${esc(t.entry || '?')} ${esc(t.exit || '')} ${rr(t.r)}`).join(' · ')}</div>` : ''}
          ${(d.notes || []).length ? `<ul style="margin:4px 0 0;padding-left:18px;font-size:0.85rem">${d.notes.map(n => `<li class="down">${esc(n)}</li>`).join('')}</ul>` : (d.trades ? '<div class="muted" style="font-size:0.85rem">이상 거래 없음</div>' : '')}
          ${stopCtxHtml(J, d.date, t => t, '공시')}
          <div class="muted" style="font-size:0.85rem">${skipLine(d, J || [], r => krWhy(r) || r, true)}</div></div>`).join('')
        : '<p class="muted" style="margin:0">아직 기록이 없어요</p>'}`;
    if (dtMode === 'review') return reviewCard(recentBody, recapBody, jr, true);
    if (dtMode === 'ref') return `${refBanner(true)}${krEasyCard()}<section class="card"><h2>거래량 기준 <small class="muted">국장</small></h2>
      <h3 style="margin:4px 0;font-size:0.9rem"><span class="pill ok">지금 규칙</span></h3>
      <p class="muted" style="margin:0 0 6px;font-size:0.85rem">지금 실전 규칙(코스닥150 갭 따라가기)은 거래량 기준을 쓰지 않아요. 아래 고정 백테스트는 예전 '장 초반 고점 돌파' 규칙을 거래량 기준별로 본 참고용이에요.</p>${backtestVolume(true)}</section>${weeklyCard(K, true)}`;
    return `${krOfficeHtml(K)}
      <section class="card">
        <div style="display:flex;align-items:center;gap:8px;margin-bottom:8px"><h2 style="margin:0">${v ? '국장 단타 장부' : '국장 단타 기록'}</h2><span class="pill ${K.paper === false ? 'ok' : 'idle'}">${K.paper === false ? '실전' : '모의'}</span></div>
        <p class="muted" style="margin:0">${K.date ? md(K.date) : '오늘'} 진입 ${K.entries}건 · ${v ? '' : '금액은 무한매수 탭에서 비밀번호를 넣으면 보여요 · '}시각은 서울${dtLiveAt ? ` · 실시간 ${seoulHms(dtLiveAt)}` : ''}</p>${money4}
      </section>
      <section class="card"><h2>보유 <small class="muted">${nHold ? `${nHold}종목` : ''}${v && dtLiveAt ? ` · 실시간 ${seoulHms(dtLiveAt)}` : ''}</small></h2>${nHold ? hold + (v ? '' : '<p class="muted" style="margin:6px 0 0;font-size:0.85rem">🔒 현재가·수익률·손절가·목표가·수량은 미장처럼 무한매수 탭에서 비밀번호를 넣으면 보여요</p>') : '<p class="muted" style="margin:0">보유 없음</p>'}</section>
      <section class="card"><h2>감시 현황 <small class="muted">시각은 서울</small></h2>
        <div id="kr-pulse" style="margin:0 0 8px;font-size:0.85rem">${krPulseHtml()}</div>${krWatchHtml(K.watch, J, K.date)}</section>
      <section class="card"><h2>${K.date ? md(K.date) : '오늘'} 건너뛴 후보 <small class="muted">${skipN(sk, k => k.time || '')}건</small></h2>
        <div class="db-strip"><b>규칙 판단 기록</b><small>봇이 규칙대로 남긴 판단 사유 · AI 의견 아님</small></div>${sk.length
        ? skipTable(sk.slice().reverse(), k => k.time || '', k => why(k.reason) + (k.risk ? `<ul style="margin:2px 0;padding-left:16px">${krRiskWhy(k.risk).map(t => `<li>${esc(t)}</li>`).join('')}</ul>` : ''))
        : '<p class="muted" style="margin:0">없음</p>'}</section>${debateHtml(null, null, K)}${infraHtml()}
      `;
  }
