  // ---- 월말 결산 카드 (보기 전용): docs/dashboard/monthly.py 가 매달 1일 month-data 브랜치에 올림.
  //      공개분은 모의의 %·건수만. 모의 금액과 실제 반반 비교는 암호문(secret)이라 무한매수 탭에서 잠금 해제했을 때만
  let mon = null, monFull = null, monMac = null, monFail = '', monAt = 0, monPick = '', monView = 'month';
  const MON_PILL = { '끌 것': 'bad', '실전 후보': 'ok' }, MON_FIRST = '2026-12', monName = m => `${m.slice(0, 4)}년 ${Number(m.slice(5))}월`;
  function monthAlert(m, fail, now) {   // 결산을 못 믿을 때 띄울 글. 정상이면 ''
    if (!m) return fail ? `월말 결산을 못 읽었어요 (${fail}).` : '';
    const k = new Date(now - 1.5 * 36e5);   // 한국 1일 10:30 부터 새 달로 봄 (08:20 시작, 안 되면 2시간 동안 다시 해 봄)
    const want = new Date(Date.UTC(k.getUTCFullYear(), k.getUTCMonth() - 1)).toISOString().slice(0, 7), have = m.months.length ? m.months[m.months.length - 1].month : '';
    if (m.fail) return `${monName(m.fail.month)} 결산에 실패했어요 (${kst(m.fail.at)}).${have ? ' 아래는 지난 결산이에요.' : ''}`;
    if (want >= MON_FIRST && have < want) return `${monName(want)} 결산이 아직 안 나왔어요. 서버 PC가 꺼져 있었거나 실패했어요.`;
    return fail ? `방금 새로 받기에 실패했어요 (${fail}). 아래는 마지막으로 받은 결산이에요.` : '';
  }
  function monthHtml(m, warn, pick, view) {
    const list = !m ? [] : m.trial ? [m.trial] : m.months, at = list.findIndex(x => x.month === pick), i = at < 0 ? list.length - 1 : at, r = list[i], old = list[i - 1];
    const head = `<h2>${m && m.trial ? '[시험] ' : ''}월말 결산 <span class="pill idle">모의</span>${r ? ` <small class="muted">${esc(r.end)}까지</small>` : ''}</h2>${warn ? `<div class="notice bad" role="alert">⚠ ${esc(warn)}</div>` : ''}`;
    if (!r) return `<section class="card">${head}<p class="muted" style="margin:0">${warn ? '' : m ? '첫 결산은 2027년 1월 1일 아침에 나와요' : '불러오는 중…'}</p></section>`;
    const p1 = v => v == null ? '–' : `${(v * 100).toFixed(1)}%`, p2 = v => v == null ? '–' : `${(v * 100).toFixed(2)}%`, was = '전달', small = (t, c = '') => t ? `<small${c}>${t}</small>` : '';
    const row = x => {
      const v = x[view], b = old && (old.rows.find(q => q.id === x.id) || {})[view], cur = x.group === '국장' ? '₩' : '$';
      const cash = (n, plus) => n == null || v.pct == null ? '' : small(`${n < 0 ? '-' : plus}${cur}${Math.round(Math.abs(n)).toLocaleString('en-US')}`, ' style="white-space:nowrap"');
      const cell = (main, prev) => `<td class="num mono">${main}${b ? small(`${was} ${prev}`) : ''}</td>`;
      return `<tr><th scope="row">${esc(x.name)}${small([v.miss ? `기록 없음 ${num(v.miss)}일` : '', x.hold ? `안 판 것 ${num(x.hold)}건` : ''].filter(Boolean).join(' · '))}</th>
        ${cell(`${num(v.n)}번`, b && `${num(b.n)}번`)}${cell(`<span class="${sign(v.pct)}">${pct(v.pct)}</span>${cash(v.pnl, '+')}`, b && pct(b.pct))}${cell(p1(v.mdd), b && p1(b.mdd))}${cell(`${p2(v.cost)}${cash(v.fee, '')}`, b && p2(b.cost))}
        <td><span class="pill ${MON_PILL[x.verdict] || 'idle'}">${esc(x.verdict)}</span></td></tr>`;
    };
    const table = g => {
      const z = r.rows.filter(x => x.group === g && x[view]);
      return z.length ? `<h3>${g}</h3><div class="table-wrap"><table class="lg-r"><thead><tr><th>이름</th><th class="num">거래<small>횟수</small></th><th class="num">번 돈</th><th class="num">최대<small>하락</small></th><th class="num">비용</th><th>판정<small>누적 기준</small></th></tr></thead><tbody>${z.map(row).join('')}</tbody></table></div>` : '';
    };
    const c = r.combo && !r.combo.error && r.combo[view];   // 공개분에는 combo 칸 자체가 없음
    const real = !('combo' in r) ? '' : `<h3>추세·자산배분 반반: 실제와 모의 차이 <span class="pill warn">실전</span></h3><p style="margin:0">${c ? `실제 <b class="mono">${pct(c.real)}</b> · 모의 <b class="mono">${pct(c.mock)}</b> · 차이 <b class="mono ${sign(c.real - c.mock)}">${((c.real - c.mock) * 100).toFixed(2)}%p (${c.usd < 0 ? '-' : '+'}$${Math.round(Math.abs(c.usd)).toLocaleString('en-US')})</b> <small class="muted">${esc(c.start)} ~ ${esc(c.end)}</small>` : r.combo ? '⚠ 실전 장부를 못 읽어 비교하지 못했어요' : '실제 체결 기록이 아직 없어 비교하지 않았어요'}</p>`;
    return `<section class="card">${head}
      <div class="lg-mc"><select id="lg-mon" aria-label="결산할 달">${list.map((x, j) => `<option value="${esc(x.month)}"${j === i ? ' selected' : ''}>${m.trial ? '[시험] ' : ''}${monName(x.month)}</option>`).reverse().join('')}</select>
        ${[['month', '그달만'], ['total', '누적']].map(([k, t]) => `<button type="button" class="ghost" data-mv="${k}" aria-pressed="${k === view}">${t}</button>`).join('')}</div>
      ${['미장', '국장', '모의 리그'].map(table).join('')}${real}
      <p class="src">${esc(m.rule)}</p>
      <p class="src">사서 판 것까지를 거래 1번으로 세고, 아직 안 판 것은 번 돈에 안 넣었어요. 모의 리그만 매일 종가로 계산해요. %는 시작 금액 기준${r.rows.some(x => x[view] && x[view].pnl != null) ? '' : ' · 금액은 무한매수 탭에서 잠금 해제하면 보여요'}${old || m.trial ? '' : ' · 비교할 지난달은 다음 결산부터 있어요'}</p></section>`;
  }
  function renderMonth() {
    const box = el('lg-month');
    if (!box) return;
    if (!password) monFull = monMac = null;
    else if (mon && mon.secret && monMac !== mon.secret.mac) {
      const mac = monMac = mon.secret.mac;
      decrypt(password, mon.secret).then(v => { if (password && monMac === mac) { monFull = v; renderMonth(); } }, () => {});   // 못 풀면 공개분만
    }
    const m = monFull && mon && monFull.at === mon.at ? monFull : mon;
    try { box.innerHTML = monthHtml(m, monthAlert(m, monFail, Date.now()), monPick, monView); } catch (e) { box.innerHTML = monthHtml(null, '결산 형식이 달라 그리지 못했어요.', '', 'month'); }
    const s = el('lg-mon');
    if (s) s.onchange = () => { monPick = s.value; renderMonth(); el('lg-mon').focus(); };
    box.querySelectorAll('[data-mv]').forEach(b => { b.onclick = () => { monView = b.dataset.mv; renderMonth(); box.querySelector(`[data-mv="${monView}"]`).focus(); }; });
  }
  async function loadMonth() {
    if (DEMO) mon = mon || demoMonth();
    else if (mon && !monFail && Date.now() - monAt < 6e5) return;   // 한 달에 한 번 바뀌니 10분마다만 확인
    else try {
      const r = await fetch(`${source('month-data', 'month.json')}?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
      if (!r.ok) throw new Error(r.status === 404 ? '파일 없음' : `HTTP ${r.status}`);
      mon = await r.json(); monFail = ''; monAt = Date.now();
    } catch (e) { monFail = e.message; }
    renderMonth();
  }
  function demoMonth() {   // 지어낸 숫자
    const S = (base, n, pnl, mdd, fee, miss = 0) => ({ n, miss, pct: n ? pnl / base : null, mdd: n ? mdd : null, cost: n ? fee / base : null, pnl, fee });
    const R = (id, group, name, base, month, total, verdict, hold = 0) => ({ id, group, name, hold, verdict, month: month && S(base, ...month), total: S(base, ...total) });
    const rows = k => [R('us', '미장', '갭 따라가기', 7200, [6 + k, 111 * k, .031, 44], [24 + 6 * k, 222 * k, .058, 210], k > 1 ? '실전 후보' : '계속 보기'), R('retest', '미장', '되돌림', 7200, [9, -88, .042, 61, k], [33, -333, .071, 240, 3], '끌 것'),
      R('regime', '미장', '장 상태 따라', 7200, [0, 0, 0, 0], [2, 55, .012, 9], '계속 보기', 1), R('kr-before', '국장', '갭 따라가기 (12/22 16:32 전)', 5e6, null, [0, 0, 0, 0, 2], '계속 보기'),
      R('kr', '국장', '갭 따라가기 (12/22 16:32부터)', 5e6, [7, 22222 * k, .012, 5555], [11, 33333, .021, 8888], '계속 보기'),
      R('player1_trend_vol', '모의 리그', '추세·변동성', 7200, [2, 99, .021, 12], [5, 199, .034, 31], '계속 보기'), R('bm2_qqq', '모의 리그', '비교용: 나스닥100 전부', 7200, [1, -44, .048, 0], [1, 77, .061, 11], '계속 보기')];
    const c = (real, mock, usd) => ({ start: '2027-01-29', end: '2027-02-26', real, mock, usd }), last = new Date(Date.UTC(new Date().getUTCFullYear(), new Date().getUTCMonth(), 0)), ago1 = new Date(Date.UTC(last.getUTCFullYear(), last.getUTCMonth(), 0));
    const M = (d, k, combo) => ({ month: d.toISOString().slice(0, 7), end: d.toISOString().slice(0, 10), rows: rows(k), combo });
    return { at: new Date().toISOString(), rule: '(데모) 판정은 누적 기준이에요. 거래 30번 미만은 무조건 계속 보기, 30번부터는 비용을 빼고 손해면 끌 것, 번 돈이 최대 하락보다 크면 실전 후보, 나머지는 계속 보기.', fail: null, trial: null,
      months: [M(ago1, 1, null), M(last, 2, { month: c(.011, .013, -14), total: c(.021, .026, -36) })] };
  }
