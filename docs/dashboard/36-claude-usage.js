  // ---- Claude 사용량: 서버 PC 의 tools/claude_usage.py 가 1분마다 usage-data 브랜치에 올림 (ccusage 가 로컬 로그만 읽음). 토큰 수·비용·남은 시간만
  let usage = null;
  function renderUsage() {
    const box = el('usage');
    if (!box) return;
    const u = usage;
    box.hidden = !u;
    if (!u) return;
    const n = v => Number(v) || 0;
    const tok = v => v >= 1e6 ? `${(v / 1e6).toFixed(1)}M` : v >= 1e3 ? `${Math.round(v / 1e3)}K` : `${Math.round(v)}`;
    const usd = v => `$${n(v).toFixed(2)}`;
    const stale = Date.now() - Date.parse(u.at) > 10 * 60000;
    const left = u.active ? Math.max(0, Math.round((Date.parse(u.end) - Date.now()) / 60000)) : 0;
    const row = (k, v) => `<div style="display:flex;justify-content:space-between;gap:12px;padding:3px 0"><span class="muted">${k}</span><b class="mono">${v}</b></div>`;
    const pct = u.limitPct === null || u.limitPct === undefined ? '' : ` <small class="muted">(한도 약 ${n(u.limitPct)}%)</small>`;
    const lim = (u.limits || []).map(x => `<div style="padding:6px 0"><div style="display:flex;justify-content:space-between"><b>${esc(x.name)}</b><span class="mono">${n(x.pct)}% 사용</span></div>
      <div class="bar"><span style="width:${Math.min(100, n(x.pct))}%${n(x.pct) >= 90 ? ';background:#f85149' : ''}"></span></div>
      ${x.resetsAt ? `<small class="muted">${new Date(x.resetsAt).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false })} 초기화</small>` : ''}</div>`).join('');
    box.innerHTML = `<h2>Claude 사용량 ${stale ? '<span class="pill bad">멈춤</span>' : ''}</h2>
      ${lim}
      ${u.active ? row('5시간 블록', `${tok(n(u.tokens))} · ${usd(u.costUSD)}${pct}`)
        + row('블록 남은 시간', `${Math.floor(left / 60)}시간 ${String(left % 60).padStart(2, '0')}분`)
        + row('소모 속도', `${tok(n(u.burn && u.burn.tokensPerMin))}/분 · ${usd(u.burn && u.burn.costPerHour)}/시간`)
        : '<p class="muted" style="margin:0">진행 중인 5시간 블록 없음</p>'}
      ${row('오늘 합계', `${tok(n(u.today && u.today.tokens))} · ${usd(u.today && u.today.costUSD)}`)}
      <p class="src">위 막대는 Claude 실제 사용률, 아래 블록 한도 %는 추정치 · 서버 PC 기준 · 갱신 ${esc(ago(u.at))}</p>`;
  }

