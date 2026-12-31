  // ---- MAX 구독료 벌기 (SOXL·SOXS 당일매매 + SOXL 급락 5일, 실제 돈, 자동 주문): docs/dashboard/maxfee.py 가 maxfee-data 브랜치에 올림.
  //      공개분은 횟수·승패·SOXX 등락률·급락 5일 켜짐/꺼짐만. 금액·보유는 암호문(secret)이라 무한매수 탭에서 잠금 해제했을 때만
  let maxfee = null, maxFull = null, maxMac = null, maxFail = '';
  // 당일매매를 사기까지 SOXX 가 얼마 남았나 (-8%~+8% 막대). 사는 구간: -7% 초과 -4% 이하 SOXL, +4% 이상 SOXS
  // SOXX 움직임 막대 (-8%~+8%). zones: [시작, 끝, 색, 글자]. 두 규칙이 같은 눈금을 써서 위아래로 견줄 수 있다
  function maxfeeBar(v, label, zones) {
    const x = n => Math.round((Math.min(8, Math.max(-8, n)) + 8) * 6.25);
    const none = v == null;   // 아직 확인 값이 없으면 사는 칸만
    return `<div aria-hidden="true" class="mf-tag">${none ? '' : `<b class="mf-slide" style="left:${x(v)}%;transform:translateX(-${x(v)}%)">▼ ${label}</b>`}</div>
      <div aria-hidden="true" class="mf-bar">${zones.map(([a, b, c, t]) => `<span class="mf-zone${v > a && v <= b ? ' mf-hit' : ''}" style="left:${x(a)}%;width:${x(b) - x(a)}%;background:color-mix(in srgb, var(${c}) 35%, transparent)">${t}</span>`).join('')}${none ? '' : `<i class="mf-mark mf-slide" style="left:calc(${x(v)}% - 2px)"></i>`}</div>
      <div class="src mf-tick" aria-hidden="true">${[-4, 0, 4].map(n => `<span style="left:${x(n)}%">${n > 0 ? '+' : ''}${n}%</span>`).join('')}</div>`;
  }
  // '더 내려야' 는 첫 확인 뒤 ~ 두 번째 확인 전(SOXL 을 아직 살 수 있을 때)에만. 그 밖에는 지난 값이라고만 적는다
  function maxfeeGauge(d) {
    const drop = Number(d.drop), live = d.slot === 'open' && !d.late && !d.past && !d.fail;
    const pct = `${drop > 0 ? '+' : ''}${drop.toFixed(2)}%`;
    const zone = drop >= 4 ? 'SOXS' : drop > -7 && drop <= -4 ? 'SOXL' : '';
    const now = drop <= -7 ? '-7%보다 더 내려서 안 사요' : zone ? `${zone} 사는 칸 안${live ? '' : '이었어요'}` : live ? `사는 칸 밖 · SOXL 칸까지 ${(drop + 4).toFixed(2)}% 더 내려야` : '사는 칸 밖이었어요';
    const when = live ? `${esc(d.again)}에 다시 확인` : '지난 확인 값';
    return `${maxfeeBar(drop, `확인 때 ${pct}`, [[-7, -4, '--buy', 'SOXL 삼'], [4, 8, '--accent', 'SOXS 삼']])}
      <p class="mf-say"><b>${now}</b> <small class="muted">${when}</small></p>`;
  }
  function maxfeeHtml(m, s, fail, now) {
    const head = '<h2>MAX 구독료 벌기 <span class="pill warn">실전</span> <small class="muted">규칙 2개: 당일매매 · 급락 5일</small></h2>';
    if (!m) return `<section class="card">${head}<p class="muted" style="margin:0">${fail ? `기록을 못 받았어요 (${esc(fail)})` : '불러오는 중…'}</p></section>`;
    const x = m.soxs, d = m.today, p = s && s.today, deal = p && p.deal, bad = num(m.bad || 0) + num(x && x.bad || 0);
    const warn = [m.error, bad ? `못 읽은 줄 ${bad}개 (아래 숫자에서 빠졌어요)` : '', deal && deal.old ? '지난 매매를 판 기록이 없어요. 토스 앱에서 보유를 확인하세요' : '',
      deal && (deal.error || deal.state === 'left' || deal.state === 'unknown') ? '주문이 깔끔히 안 끝났어요. 토스 앱에서 보유와 주문을 확인하세요' : '',
      now - Date.parse(m.at) > 36e5 ? `${kst(m.at)} 뒤로 새로 확인되지 않았어요` : '', fail ? `새로 받기 실패 (${fail})` : ''].filter(Boolean);
    const usd = mfUsd, locked = m.n == null ? '–' : mfLocked();
    const cell = (k, v) => `<div><dt>${k}</dt><dd class="mono">${v}</dd></div>`;
    const score = (r, pnl) => !r || r.n == null ? '확인 못 함' : `${num(r.n)}/30번 · ${num(r.win)}승 ${num(r.loss)}패${r.n - r.win - r.loss ? ` ${num(r.n - r.win - r.loss)}무` : ''}${s ? ` · ${usd(pnl)}` : ''}`;
    const move = d && d.drop != null ? `SOXX <b class="${sign(d.drop)}">${d.drop > 0 ? '+' : ''}${num(d.drop).toFixed(2)}%</b> · ` : '';
    const soxl = d && d.drop > -7 && d.drop <= -4;
    const plan = !d ? '확인 못 함' : d.skip ? '쉬는 날' : d.fail && d.slot !== 'buy' ? `${move}시세를 못 받아 판단 못 함` : d.drop == null ? d.late ? '확인한 기록이 없어요' : `아직 확인 전 (한국 ${esc(d.check)}에 확인)`
      : move + (d.slot === 'open' ? (d.drop >= 4 ? `SOXS 사는 날 (${esc(d.soxs)})` : `${soxl ? 'SOXL 후보' : '조건 아님'}${d.late ? '' : ` (${esc(d.again)}에 다시 확인)`}`) : soxl ? `SOXL 사는 날${d.past ? '이었어요' : ''} (${esc(d.soxl)})` : d.past ? '사는 날이 아니었어요' : '조건 아님, 안 사요');
    const now1 = !s ? locked : !p ? '확인 못 함' : !deal || !deal.state ? d && d.past ? '안 샀어요' : '산 것 없음'
      : `${esc(deal.sym)} ${{ held: `보유 중 · ${num(deal.qty)}주, 산 값 ${esc(deal.buy)}`, stop: '손절 중', left: '덜 팔림', unknown: '매수 확인 중', none: '안 샀음', sold: `다 팔았음 · ${usd(deal.gain)}` }[deal.state] || ''} <small class="muted">${esc(deal.at)}</small>`;
    const q = m.dip, h = s && s.dip;
    const lots = !s ? locked : !h ? '지금은 확인 못 함' : !h.held.length ? '산 것 없음'
      : h.held.map(l => `SOXL ${num(l.qty)}주 <small class="muted">${esc(l.day.slice(5).replace('-', '/'))} 매수 · ${l.left ? '덜 팔림, 토스 앱 확인' : l.due ? `${esc(l.due.slice(5).replace('-', '/'))}에 팜` : '파는 날 확인 못 함'}</small>`).join('<br>');
    const k = m.dipSoxx;
    const onoff = m.dipLive == null ? '확인 못 함' : m.dipLive ? '<span class="pill warn">켜짐</span>' : '꺼짐 <small class="muted">새로 안 사요</small>';
    const day = d && `${d.past ? '지난 장' : '오늘'} <small class="muted">${esc(d.day.slice(5).replace('-', '/'))}</small>`;
    const gauge = d && !d.skip && d.drop != null;
    const dipBar = !k || k.fail ? `<p class="mf-say"><b>${k ? 'SOXX 확인 못 함' : 'SOXX 확인 기록 없음'}</b></p>`
      : `${maxfeeBar(num(k.pct), `${esc(k.at.slice(5).replace('-', '/'))} 확인 ${k.pct > 0 ? '+' : ''}${num(k.pct).toFixed(2)}%`, [[-8, -4, '--buy', 'SOXL 삼']])}
        <p class="mf-say"><b>${k.pct <= -4 ? '사는 칸 안이었어요' : '사는 칸 밖이었어요'}</b>${m.dipLive === false ? ' <small class="muted">지금은 꺼져 있어 새로 안 사요</small>' : ''}</p>`;
    const rule = (title, sub, body) => `<div class="mf-rule"><h3>${title} <small class="muted">${sub}</small></h3>${body}</div>`;
    const list = cells => `<dl class="kv" style="grid-template-columns:minmax(0,1fr)">${cells}</dl>`;
    return `<section class="card">${head}${warn.map(t => `<div class="notice bad" role="alert">⚠ ${esc(t)}</div>`).join('')}
      ${rule('① 당일매매', '<br>개장 전 SOXX가 4% 이상 오르면 SOXS, 4~7% 내리면 SOXL 사고 그날 팔아요', `${!gauge || d.fail ? `<p class="mf-say"><b>${plan}</b></p>` : ''}${gauge ? maxfeeGauge(d) : ''}
        ${list(`${cell(d ? `${day} 매매` : '매매', now1)}${cell('SOXL 성적', score(m, s && s.pnl))}${cell('SOXS 성적', score(x, s && s.soxsPnl))}
          ${cell('굴리는 돈', s ? (s.pot == null ? '확인 못 함' : `$${s.pot.toLocaleString('en-US', { minimumFractionDigits: 2 })}`) : locked)}${cell('SOXL 보유 중 최대 손실', s ? (s.worst == null ? '기록 없음' : usd(s.worst)) + (s.noWorst && s.worst != null ? ` <small class="muted">${num(s.noWorst)}번 기록 없음</small>` : '') : locked)}`)}`)}
      ${rule(`② 급락 5일 ${onoff}`, '<br>마감 5분 전 SOXX가 전날 종가보다 4% 이상 낮으면 SOXL 사고 5거래일 뒤 팔아요', `${dipBar}
        ${list(`${cell('보유 (뉴욕 날짜)', lots)}${cell('성적', !q ? '지금은 확인 못 함' : `${num(q.n)}번 끝남 · ${num(q.win)}승 ${num(q.loss)}패${h ? ` · ${usd(h.pnl)}` : ''}`)}`)}`)}
      <details class="fold-tables" data-fold="maxrule"${openAttr('maxrule')}><summary>규칙 자세히</summary>
      <p class="src">① 당일매매: 개장 전 SOXX가 4% 이상 오르면 SOXS${d && !d.skip ? ` (${esc(d.soxs)})` : ''}, 4~7% 내리면 SOXL${d && !d.skip ? ` (${esc(d.soxl)})` : ''} 매수, 그날 팔아요. 목표가는 없고 시간이 되면 팔아요.<br>② 급락 5일: 마감 5분 전(한국 05:55, 여름 04:55) SOXX가 전날 종가보다 4% 이상 낮으면 SOXL 매수, 5거래일 뒤 같은 시각에 팔아요. 손절 없음, 동시에 최대 3건.</p></details>
      <p class="src">주문은 자동 · ${kst(m.at)} 기준, 10분쯤 늦을 수 있어요</p></section>`;
  }
  const mfUsd = v => v == null ? '–' : `<span class="${sign(v)}">${v < 0 ? '-' : v > 0 ? '+' : ''}$${Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>`;
  const mfLocked = () => `<small class="muted">${password ? '금액을 아직 못 풀었어요' : '잠금 해제하면 보여요'}</small>`;
  // 시간외 규칙 하나의 산 것·성적. q = 공개(횟수·승패), h = 잠금 해제분(손익·보유)
  function extDeals(q, h, today) {
    const d = v => esc(v.slice(5).replace('-', '/'));
    const held = !h ? mfLocked() : h.held.length ? h.held.map(l => `${esc(l.sym)} ${l.qty == null ? '매수 확인 중' : `${num(l.qty)}주`} <small class="muted">${d(l.day)} 매수 · ${l.state === 'left' ? '덜 팔림, 토스 앱 확인' : l.day < today ? '판 기록 없음, 토스 앱 확인' : '보유 중'}</small>`).join('<br>')
      : h.last ? `산 것 없음 <small class="muted">마지막: ${d(h.last.day)} ${esc(h.last.sym)}</small> ${mfUsd(h.last.gain)}` : '산 것 없음';
    const score = !q ? '확인 못 함' : `${num(q.n)}번 끝남 · ${num(q.win)}승 ${num(q.loss)}패${h ? ` · ${mfUsd(h.pnl)}` : ''}`;
    return `<dl class="kv" style="grid-template-columns:minmax(0,1fr)"><div><dt>산 종목 <small>(뉴욕 날짜)</small></dt><dd class="mono">${held}</dd></div><div><dt>성적</dt><dd class="mono">${score}</dd></div></dl>`;
  }
  // 4개 규칙 비교: 지금 규칙을 과거에 적용한 가정 값. 금액은 잠금 해제분(v)에만
  function cmpHtml(c, v) {
    if (!c) return '';
    const usd = x => x == null ? '-' : `<span class="${sign(x)}">${x < 0 ? '-' : '+'}$${Math.abs(num(x)).toLocaleString('en-US')}</span>`;
    return `<section class="card"><h2>4개 규칙 비교 <span class="pill idle">가정 값</span> <small class="muted">${esc(c.since)}~${esc(c.until)}</small></h2>
      <p class="muted" style="margin:0 0 6px">지금 규칙을 과거에 적용한 가정 값이에요. 실제 거래가 아니에요.</p>
      <div class="table-wrap"><table><thead><tr><th>규칙</th><th class="num">승/거래</th>${v ? '<th class="num">손익</th><th class="num">1번당</th><th class="num">불리한 체결</th>' : ''}</tr></thead><tbody>${c.rows.map((r, i) => `<tr><td>${esc(r.name)}</td><td class="num mono">${num(r.win)}/${num(r.n)}</td>${v && v[i] ? v[i].map(x => `<td class="num mono">${usd(x)}</td>`).join('') : ''}</tr>`).join('')}</tbody></table></div>
      <p class="src">불리한 체결: 시간외 두 규칙은 1분 최악가로, 나머지는 비용 0.8%로 다시 계산한 손익 · 급락 5일은 아직 안 판 1건의 평가액 포함${v ? '' : ' · 금액은 무한매수 탭에서 잠금 해제하면 보여요'}</p></section>`;
  }
  // 국장 갭 실전이 켜져 있을 때의 한 장
  function krLiveHtml(m, s, now) {
    if (!m || !m.krLive) return '';
    const soon = m.krFirst && new Date(now + 324e5).toISOString().slice(0, 10) <= m.krFirst, w = s && s.krw;
    return `<section class="card"><h2>국장 갭 따라가기 <span class="pill warn">실전 켜짐</span></h2>
      <p style="margin:0">코스닥150 시가가 전날보다 1.5% 넘게 벌어지면 09:01 에 사고 15:18 에 팔아요 · 하루 1번${soon ? ` · <b>첫 거래 예정 ${esc(md(m.krFirst))}</b>` : ''}</p>
      ${soon ? `<p class="muted" style="margin:6px 0 0">${w ? `${esc(w.at)} 확인 원화 ${num(w.v).toLocaleString('en-US')}원 (원화가 없으면 안 삼)` : s ? '' : '원화 잔고는 무한매수 탭에서 잠금 해제하면 보여요'}</p>` : ''}</section>`;
  }
  // 시간외 단타 카드의 막대. 사는 칸: 프리장 ±2% 이상, 애프터장 ±0.5% 이상 (오르면 SOXL, 내리면 SOXS)
  function extHtml(e, s, today) {
    return [['① 프리장', 'pre', 2, '18:30 확인: SOXX 가 전날 종가보다 2% 이상 오르면 SOXL, 내리면 SOXS → 23:25 팜'],
      ['② 애프터장', 'aft', 0.5, '06:05 확인: SOXX 가 정규장 종가보다 0.5% 이상 오르면 SOXL, 내리면 SOXS → 09:55 팜']].map(([title, key, th, sub]) => {
      const c = e && e[key], v = c && !c.fail ? num(c.pct) : null;
      const now = !e ? '확인 기록을 못 받았어요' : !c ? '아직 확인한 적 없음' : c.fail ? `${esc(c.at.slice(5).replace('-', '/'))} SOXX 확인 못 함 (안 삼)`
        : Math.abs(v) === th ? '경계에 딱 걸렸어요 (반올림 전 값이 모자라면 안 삼)' : v >= th ? 'SOXL 사는 칸 안이었어요' : v <= -th ? 'SOXS 사는 칸 안이었어요' : '사는 칸 밖이었어요';
      const bar = maxfeeBar(v, v == null ? '' : `${esc(c.at.slice(5).replace('-', '/'))} 확인 ${v > 0 ? '+' : ''}${v.toFixed(2)}%`, [[-8, -th, '--accent', 'SOXS 삼'], [th, 8, '--buy', 'SOXL 삼']]);
      return `<div class="mf-rule"><h3>${title} <small class="muted"><br>${sub}</small></h3>${bar}<p class="mf-say"><b>${now}</b>${e && e.live === false ? ' <small class="muted">지금은 꺼져 있어 새로 안 사요</small>' : ''}</p>${extDeals(e && e.score && e.score[key], s && s.ext && s.ext[key], today)}</div>`;
    }).join('');
  }
  // 올라온 국장 기록의 모의 표시는 TECL 봇이 켜질 때 읽은 설정이라 늦을 수 있다: 갭 봇이 지금 도는 모드로 고쳐 보여 줌
  function krFix() {
    const K = data && data.krtradeLog;
    if (DEMO || !K || !maxfee || typeof maxfee.krLive !== 'boolean' || K.paper === !maxfee.krLive) return false;
    K.paper = !maxfee.krLive;
    return true;
  }
  // 화면에 그릴 국장 기록. 실전인데 잠겨 있으면(v = secret.krtrade 없음) 보유·진입·거래를 뺀 복사본
  function krView(v) {
    const K = data && data.krtradeLog;
    if (v) return K && v.log ? { ...K, ...v.log, journal: [...(K.journal || []), ...(v.log.journal || [])].sort((a, b) => String(a.date).localeCompare(String(b.date))) } : K;   // 공개 기록에서 뺀 실전 종목은 암호문 쪽에
    if (!K || K.paper !== false) return K;
    return { ...K, hidden: true, entries: 0, positions: [], closed: [], skipped: [], recaps: [], ai: [], aiScore: null, weekly: null, watch: null,
      journal: (K.journal || []).filter(r => r.paper !== false), gap: K.gap && { ...K.gap, side: null, symbol: null } };
  }
  function renderMaxfee() {
    const box = el('dt-max');
    if (!password || (maxfee && !maxfee.secret)) maxFull = maxMac = null;   // 못 읽음으로 올라오면 예전 금액도 지움
    else if (maxfee && maxMac !== maxfee.secret.mac) {
      const mac = maxMac = maxfee.secret.mac;
      maxFull = null;   // 새 횟수 옆에 예전 금액이 보이지 않게
      decrypt(password, maxfee.secret).then(v => { if (password && maxMac === mac) { maxFull = v; renderMaxfee(); } }, () => {});
    }
    const s = DEMO ? demoMaxfee().money : password ? maxFull : null;
    let h;
    try { h = maxfeeHtml(maxfee, s, maxFail, Date.now()); } catch (e) { h = maxfeeHtml(null, null, '형식이 달라요', 0); }
    const put = (id, html) => { const n = el(id); if (n._h !== html) n.innerHTML = n._h = html; }, m = maxfee;
    const on = m && m.ext ? m.ext.live : null, pill = el('dt-ext-on');
    pill.textContent = on == null ? '실전 확인 못 함' : on ? '실전 켜짐' : '꺼짐'; pill.className = `pill ${on ? 'warn' : 'idle'}`;
    put('dt-ext', extHtml(m && m.ext, s, new Date().toLocaleDateString('en-CA', { timeZone: 'America/New_York' })));
    put('dt-cmp', cmpHtml(m && m.cmp, s && s.cmp));
    put('dt-krlive', krLiveHtml(m, s, Date.now()));
    if (box._h !== h) box.innerHTML = box._h = h;   // 그대로면 안 바꿈: 1분마다 막대가 다시 움직이지 않게
  }
  async function loadMaxfee() {
    if (DEMO) maxfee = demoMaxfee().open;
    else try {
      const r = await fetch(`${source('maxfee-data', 'maxfee.json')}?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
      if (!r.ok) throw new Error(r.status === 404 ? '파일 없음' : `HTTP ${r.status}`);
      maxfee = await r.json(); maxFail = '';
    } catch (e) { maxFail = e.message; }
    renderMaxfee();
    renderKw();
    if (krFix()) renderDaytrade();
    if (krlab) renderKrlab();
  }
  function demoMaxfee() {   // 지어낸 숫자 (실제 계좌와 무관)
    return { open: { at: new Date().toISOString(), error: null, n: 4, win: 3, loss: 1, bad: 0, soxs: { n: 1, win: 0, loss: 1, bad: 0 },
        today: { day: '2027-03-01', skip: false, slot: 'buy', drop: -4.56, fail: false, check: '23:29', soxs: '23:31', again: '00:50', soxl: '01:00', past: false, late: true }, dip: { n: 2, win: 1, loss: 1 }, dipLive: true, dipSoxx: { at: '2027-03-02 05:55', pct: -2.22, fail: false },
        surgeLive: false, krLive: true, krFirst: '2099-01-05', cmp: { since: '1/1', until: '2/1', rows: [{ name: '예시 규칙', n: 10, win: 6 }] },
        ext: { live: true, pre: { at: '2027-03-01 18:30', pct: -2.41, fail: false }, aft: { at: '2027-03-02 06:05', pct: 0.21, fail: false }, score: { pre: { n: 2, win: 1, loss: 1 }, aft: { n: 0, win: 0, loss: 0 } } } },
      money: { pnl: 12.34, worst: -45.67, noWorst: 1, soxsPnl: -7.89, pot: 504.45, today: { deal: { sym: 'SOXL', state: 'held', qty: 12, buy: '$34.56', at: '01:00' } }, dip: { pnl: 23.45, held: [{ day: '2027-02-26', qty: 7, due: '2027-03-05', left: false }] }, ext: { pre: { pnl: 3.21, held: [], last: { day: '2027-03-01', sym: 'SOXS', gain: -1.23 } }, aft: { pnl: 0, last: null, held: [{ day: '2099-03-01', sym: 'SOXL', qty: 5, state: 'held' }] } }, cmp: [[111, 11, -22]], krw: { v: 12345, at: '1/1' } } };
  }
