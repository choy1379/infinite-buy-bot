  // ---- 아침 신문: 미국장 아침 요약. 봇과 무관하게 GitHub Actions 가 평일 한국 6:40·19:05 무렵 morning.json 을 올림. 없는 값은 '확인 못함'
  let morning = null, morningFail = false;
  const NEWS_TAG = { earnings: '실적', analyst: '애널리스트', deal: '거래', halt: '거래정지', regulatory: '규제', macro: '거시', capital: '자금', legal: '소송', guidance: '가이던스', management: '경영진' };
  function renderPaper() {
    const box = el('paper');
    if (!box) return;
    const M = morning, NA = '<span class="na">확인 못함</span>', now = Date.now();
    if (!M) { box.innerHTML = `<div class="mast"><h2>픽셀 데일리</h2><small>미국장 아침 요약</small></div><p class="na" style="margin:0">${morningFail ? '불러오기 실패 (1분 뒤 다시 시도해요)' : '아직 아침 요약이 없어요 (평일 한국 6:40·19:05 무렵 올라와요)'}</p>`; return; }
    const val = q => num(q.close) === null ? NA : q.symbol === '^TNX' ? `${num(q.close).toFixed(2)}%` : num(q.close).toLocaleString('en-US', { maximumFractionDigits: 2 });
    const chg = q => { if (num(q.pct) === null) return '';
      if (q.symbol === '^TNX') { const bp = (num(q.close) - num(q.prev)) * 100; return `<span class="${sign(bp)}">${bp >= 0 ? '+' : ''}${bp.toFixed(0)}bp</span>`; }
      return `<span class="${sign(q.pct)}">${num(q.pct) >= 0 ? '+' : ''}${num(q.pct).toFixed(2)}%</span>`; };
    const tbl = list => Array.isArray(list) && list.length ? `<table><tbody>${list.map(q => `<tr><td>${esc(q.name)} <small class="na">${esc(q.symbol)}</small></td><td class="n mono">${val(q)}</td><td class="n mono">${chg(q)}</td></tr>`).join('')}</tbody></table>` : NA;
    const news = Array.isArray(M.news) && M.news.length ? `<ul>${M.news.map(n => `<li>${/^https:\/\//.test(n.link || '') ? `<a href="${esc(n.link)}" target="_blank" rel="noopener">${esc(n.title)}</a>` : esc(n.title)}${(Array.isArray(n.tags) ? n.tags : []).map(t => `<span class="tg">${esc(NEWS_TAG[t] || t)}</span>`).join('')} <small class="na">${n.time ? esc(kst(n.time)) : ''}</small></li>`).join('')}</ul>` : NA;
    const cal = !Array.isArray(M.calendar) ? NA : !M.calendar.length ? '<span class="na">3일 안 중요 일정 없음</span>' : `<ul>${M.calendar.map(e => { const t = Date.parse(e.at), soon = t > now - 3600e3 && t < now + 24 * 3600e3;
      return `<li>${soon ? '<span class="tonight">오늘 밤</span>' : ''}<span class="mono">${esc(kst(e.at))}</span> ${esc(e.title)} <span aria-label="중요도 ${e.impact === 'High' ? '높음' : '중간'}">${e.impact === 'High' ? '★★' : '★'}</span>${e.forecast || e.previous ? ` <small class="na">예상 ${esc(e.forecast || '–')} · 이전 ${esc(e.previous || '–')}</small>` : ''}</li>`; }).join('')}</ul>`;
    const old = now - Date.parse(M.at) > 72 * 3600e3;   // 주말엔 안 돌아서 월요일 아침이면 48시간 지남
    box.innerHTML = `<div class="mast"><h2>픽셀 데일리</h2><small>미국장 아침 요약 · ${M.session ? `뉴욕 ${esc(md(M.session))} 장 마감 기준` : '장 날짜 확인 못함'} · 한국 ${esc(kst(M.at))} 받음${old ? ' · <b>오래된 요약</b>' : ''}</small></div>
      <div class="cols"><div><h3>지수</h3>${tbl(M.indices)}</div><div><h3>반도체 주요 종목</h3>${tbl(M.semis)}</div>
        <div><h3>배경 뉴스 <small class="na">최근 24시간 원문 제목</small></h3>${news}${M.newsNote ? `<p class="na" style="margin:4px 0 0">${esc(M.newsNote)}</p>` : ''}</div>
        <div><h3>경제 일정 <small class="na">미국 · 한국 시각 · 3일</small></h3>${cal}</div></div>
      <p class="src">${esc(M.sources || '')} · 시각은 한국</p>`;
  }

  function render() {
    if (!data) return;
    renderStatus(); renderStats(); renderSecret(); renderAccount(); renderRealized(); renderTax(); renderNext(); renderDays(); renderHistory(); renderGap(); renderDaytrade(); try { renderPaper(); } catch (e) { el('paper').innerHTML = '<div class="mast"><h2>픽셀 데일리</h2><small>미국장 아침 요약</small></div><p class="na" style="margin:0">불러오기 실패 (그리는 중 오류)</p>'; } renderUsage(); renderWeekly(); renderLeague(); renderMaxfee(); renderKrlab();
    updateLed(); tickClock();
  }

