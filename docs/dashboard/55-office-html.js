  // 담당 카드 (미장·국장 공통): 이름+부제 / 상태칩 / 설명. 설명 속 숫자는 굵게 (&#39; 같은 esc 결과는 건드리지 않음)
  const ofCard = (i, w, work, word, line, sub = DESKS[i][0]) => {
    const t = word || (w.at === 'meet' ? '회의 테이블' : '자리에서 일함'), tone = /확인 필요|경고|한도/.test(t) ? 'bad' : /출근|준비|회의|서성|대기/.test(t) ? 'wait' : work(w) ? 'ok' : 'off';
    return `<li class="${work(w) ? w.at : 'rest'}"><i style="background:${DESKS[i][2]};box-shadow:inset 0 3px 0 ${DESKS[i][3]}"></i><div><div class="of-nm"><b>${OF_TAG[i]}</b> <small>${sub}</small></div><span class="of-st ${tone}">${t}</span><p>${esc(line).replace(/(?<![&#\w.])(?:T )?[-+−]?[$₩]?\d[\d,.]*(?:[:/]\d[\d,.]*)?(?:%|배|R)?/g, '<b>$&</b>')}</p></div></li>`;
  };
  // 상태 줄: [글, 자리에서 일하나?] 9개. 금액은 잠금 해제(v)일 때만
  function officeHtml(L, v, W, wout, roles) {   // roles = 모의 리그 화면의 새 역할 말풍선 {담당 번호: [부제, 글]}
    const s = v || L, items = (W && W.items) || [], pos = plist(v || L), on = !!(W && !wout);
    const live = items.filter(it => !it.error && !it.spent && num(it.pctOver) !== null).sort((a, b) => num(b.pctOver) - num(a.pctOver));
    const NEWS = { earnings: '실적 소식', halt: '거래정지 소식', fail: '확인 실패' };
    const newsHit = items.filter(it => NEWS[it.news]), newsSkip = ((L && L.skipped) || []).filter(k => /^뉴스/.test(k.reason || '')).slice(-1)[0];
    const last = pos[pos.length - 1] || (v && v.trades && v.trades[0]);
    const oddsKo = koOdds(last && last.basis && last.basis.odds);
    const p = data.position || {}, ns = data.nextSession, t = num(p.t);
    const lines = [   // 두 번째 값: 봇이 지금 그 일을 하는 중일 때만 true (재현·수량·뉴스·주문은 진입 판단 때만 → 회의로 보임)
      [!W ? '장 시작 전 · 대기' : wout ? `오늘 종목 찾기 끝 · ${items.length}종목` : `${items.length}종목 5분마다 가격 훑는 중`, on],
      [wout ? '오늘 진입 시간 끝' : s.status === 'paused' ? '신규 진입 멈춤' : live[0] ? (num(live[0].pctOver) > 0 ? `${live[0].symbol} 사는 가격 넘음` : `${live[0].symbol} 사는 가격까지 ${(-num(live[0].pctOver)).toFixed(2)}%`) : '노릴 종목 없음', on && !!live[0]],
      [pos.length ? `${pos.map(q => q.symbol).join('·')} 손절·목표 지킴` : '보유 없음 · 대기', pos.length > 0],
      [oddsKo && last ? `${last.symbol} 과거 재현 ${oddsKo}` : '후보마다 60일 재현', false],
      [v ? (pos.length && last && last.qty ? `${last.symbol} ${qty(last.qty)}주로 맞춤` : `장부 ${usd(v.equity)}`) : `진입 ${s.entries}/${s.maxTrades}회`, false],
      [v ? `손익 ${usd(v.todayPnl)} / ${v.gapOnly && !v.gapRiskLimits ? '한도 없음' : `한도 -${usd(v.maxDailyLoss)}`}` : { active: '한도 안 · 정상', half: s.gapOnly && !s.gapRiskLimits ? '재개 (장부 전액)' : '절반 한도로 재개', paused: '쉬는 중' }[s.status] || String(s.status || ''), on || s.status === 'paused'],
      [`오늘 ${s.paper ? '모의 ' : ''}진입 ${s.entries}건`, false],
      [newsHit[0] ? `${newsHit[0].symbol} ${NEWS[newsHit[0].news]} → 안 삼` : newsSkip ? `${newsSkip.symbol || ''} ${newsSkip.reason}` : on ? '진입 직전 야후 24시간 확인' : '쉬는 중', on && !!newsHit[0]],
      [t === null ? '보유 없음 · 다음 장 대기' : `T ${t.toFixed(2)}/${data.splits}${ns ? ` · 주문 ${kst(ns.orderAt).split(' ').pop()}` : ''}`, true],
    ];
    Object.entries(roles).forEach(([i, r]) => { lines[i][0] = r[1]; });
    const M = L.hidden ? null : ofMeeting(L, v), POSE = ['read', 'type', 'type', 'read', 'type', 'type', 'type', 'read', 'sit'];   // 스캐너는 모니터 보기, TECL 은 자리에서 조용히
    const [day, nm, wd] = ofNy(), today = L.hidden ? 0 : dbDecisions(L, v).filter(d => d.date === day).length;
    // 시간대(뉴욕): 쉬는 날 > 밤 > 장 전 > 점심 > 장중 > 장 마감 뒤. shortcut: 휴장일은 봇이 올린 다음 정규장 날짜로 짐작 (조기 폐장일 오후도 쉬는 날로 보임)
    const ph = /Sat|Sun/.test(wd) || (nm < 960 && ns && ns.date > day) ? 'off' : nm < 420 || nm >= 1200 ? 'night' : nm < 570 ? 'pre' : nm >= 720 && nm < 780 ? 'lunch' : nm < 960 ? 'open' : 'post';
    const fresh = M && M.d.kind !== 'skip' && M.age <= 3;   // 체결 3분 안: 진입·주문 담당이 일어나 하이파이브
    let idle = 0;
    const want = lines.map(([, busy], i) => {   // 일이 없을 때는 역할·시간대별 생활 동작 (모니터 꺼진 채)
      const seat = M ? M.who.indexOf(i) : -1;
      if (seat >= 0) return fresh && (i === 1 || i === 6) ? { at: 'meet', seat, pose: 'hi5', word: '체결 하이파이브' } : { at: 'meet', seat };
      const alert = (i === 5 && s.status === 'paused') || (i === 7 && !!newsHit.find(it => it.news === 'fail'));
      if (busy && i === 2 && !OF_TD) return { at: 'life', list: ['pace'], dur: 'short', lit: true, word: '책상 앞 서성임' };   // 보유 중
      if (busy) return { at: 'desk', pose: POSE[i], alert };
      return ofRest(idle++, ph, today) || { at: 'life', list: i === 7 && on ? ['paper', 'phone'] : OF_IDLE[i], word: '쉬는 중' };
    });
    ofSet(want, ph);
    const work = w => w.at !== 'life' || w.lit, n = want.filter(work).length, m = want.filter(w => w.at === 'meet').length, max = num(s.maxTrades) || 0;
    const led = on ? [...items.map(it => `${it.symbol} ${it.error ? '확인 실패' : it.spent ? '이미 돌파' : num(it.pctOver) > 0 ? '돌파' : '대기'}`), ...pos.map(q => `${q.symbol} 보유`)] : [];   // 전광판: 공개 데이터에 있는 종목·상태만
    const hp = v && num(v.maxDailyLoss) && !(v.gapOnly && !v.gapRiskLimits) ? Math.max(0, Math.min(1, (num(v.maxDailyLoss) + Math.min(0, num(v.todayPnl) || 0)) / num(v.maxDailyLoss))) : null;
    const mt = M && M.d, meetLine = mt ? `<p class="of-meet"><b>회의 중</b> ${esc(mt.symbol)} ${mt.kind === 'skip' ? '건너뛰기' : '매수'} 판단 · 한국 ${esc(kt(mt.date, mt.time))} <button type="button" class="ghost" id="ofMeet" data-day="${esc(mt.date)}" data-key="${esc(mt.key)}">토론룸에서 보기</button></p>` : '';
    return `<section class="office" aria-label="트레이딩룸 상태">
      <h2 class="sign">미장 트레이딩룸 · 뉴욕 · ${n - m}명 근무 중${m ? ` · ${m}명 회의 중` : ''}</h2>
      <div class="hud">${hp === null ? '' : `<span>남은 손실 한도</span><div class="hp${hp <= 0.3 ? ' low' : ''}" role="img" aria-label="오늘 손실 한도 ${(hp * 100).toFixed(0)}% 남음"><span style="width:${(hp * 100).toFixed(0)}%"></span><b>${(hp * 100).toFixed(0)}%</b></div>`}
        <div class="coins"><span>진입</span><span role="img" aria-label="오늘 진입 ${s.entries}회 사용, 최대 ${max}회" style="display:flex;gap:5px">${Array.from({ length: Math.min(max, 10) }, (_, i) => `<i class="${i < s.entries ? 'on' : ''}"></i>`).join('')}</span><span class="mono">${s.entries}/${max}</span></div></div>
      ${OF_CUT || OF_TD ? '' : `<canvas class="of-sky" id="skyc" width="${OF_W * OF_X}" height="${OF_SKY_H * OF_X}" aria-hidden="true"${OF.fail ? ' hidden' : ''}></canvas>`}<div class="of-scene${OF_CUT ? ' cut' : OF_TD ? ' td' : ''}"${OF.fail ? ' hidden' : ''}><canvas id="ofc" ${ofWH()} role="img" aria-label="픽셀 사무실: 일하는 중 ${want.filter(w => work(w) && w.at !== 'meet').length}명, 회의 ${want.filter(w => w.at === 'meet').length}명, 쉬는 중 ${want.filter(w => !work(w)).length}명. 각자 상태는 아래 목록"></canvas><div class="of-led${led.length ? '' : ' off'}" aria-hidden="true">${led.length ? `<span style="--dur:${Math.max(12, led.length * 4)}s">${esc(led.join(' · '))} · ${esc(led.join(' · '))} · </span>` : ''}</div><div class="of-tags" style="--m:#3d7bd9" aria-hidden="true">${DESKS.map((k, i) => ofTagHtml(i, k[2])).join('')}</div>${cutHtml()}</div><p class="of-clock"${OF.fail ? ' hidden' : ''}>${ofClock()}</p>${cutKey()}${meetLine}
      <ul class="of-list">${DESKS.map((_, i) => ofCard(i, want[i], work, want[i].alert ? '확인 필요' : want[i].word, lines[i][0], roles[i]?.[0])).join('')}</ul></section>`;
  }

  // trader-timemachine 판정 첫 줄(영문) → 한글
  const koOdds = o => { o = String(o || ''); return /toward\s+(the\s+)?target/i.test(o) ? '목표 쪽' : /toward\s+(the\s+)?stop/i.test(o) ? '손절 쪽' : /^Close to/i.test(o) ? '반반' : /^No replay/i.test(o) ? '재현 없음' : ''; };

