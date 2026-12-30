  async function load() {
    loadLeague();   // 봇 데이터를 못 받아도 모의 리그 탭은 따로 (경고 표시까지)
    loadMaxfee();
    loadKrlab();
    loadKrAlive();
    if (DEMO) {
      if (!data) { const d = demoData(); data = d.public; secret = d.secret; alt = demoAlt(); pollPerp(); dtJournal = demoJournal(); morning = demoMorning(); weekly = { daily: { at: new Date().toISOString(), items: [{ text: '(데모) 예시 제안 한 줄' }] }, weekly: { at: new Date().toISOString(), items: [] } };
        swing = { at: new Date().toISOString(), start: '2026-12-22', signalDay: '2027-01-15', on: true, trend: 0.041, trade: true, have: { SOXX: 0.41, SOXL: 0 }, want: { SOXX: 0.55, SOXL: 0 },
          rows: [{ name: 'B', pct: 0.0123, mdd: 0.021, orders: 2 }, { name: 'SOXX', pct: 0.0342, mdd: 0.067, orders: 1 }, { name: 'HALF', pct: 0.0169, mdd: 0.034, orders: 1 }] }; }
      render();
      el('lock').hidden = true;
      el('notice').innerHTML = '<div class="notice warn">데모 데이터 (모의 매매) · 실제 화면은 주소에서 <span class="mono">?demo=1</span> 삭제</div>';
      return;
    }
    try {
      const res = await fetch(`${source()}${source().includes('?') ? '&' : '?'}t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      data = await res.json();
      if (krLive && data.krtradeLog && Date.now() - dtLiveAt < 60000) data.krtradeLog = krLive;
      if (dtLive && data.daytradeLog && Date.now() - dtLiveAt < 60000) data.daytradeLog = dtLive;   // 방금 받은 실시간 단타 기록이 올려둔 것보다 새것
      krFix();
      if (data.daytrade) try {   // 공개 단타 journal: 없어도 나머지 화면은 그대로
        const jr = await fetch(`${source(BRANCH, 'daytrade-journal.json')}?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
        if (jr.ok) dtJournal = await jr.json();
      } catch (e) {}
      try {   // 아침 요약: 없어도 나머지 화면은 그대로 (카드에 '아직 없음')
        const mr = await fetch(`${source('morning-data', 'morning.json')}?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
        if (mr.ok) { morning = await mr.json(); morningFail = false; } else if (!morning) morningFail = true;
      } catch (e) { if (!morning) morningFail = true; }
      try {   // Claude 사용량: 없어도 나머지 화면은 그대로 (카드는 숨김)
        const ur = await liveJson('usage-data', 'usage.json');
        if (ur.ok) usage = await ur.json();
      } catch (e) {}
      try {   // 주간 점검(제안만): 없어도 나머지 화면은 그대로 (카드는 숨김)
        const wr = await fetch(`${source('weekly-data', 'weekly.json')}?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
        if (wr.ok) weekly = await wr.json();
      } catch (e) {}
      try {   // 스윙 모의(주문 없음): 없어도 나머지 화면은 그대로 (카드는 숨김)
        const sr = await fetch(`${source('swing-data', 'swing.json')}?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
        if (sr.ok) swing = await sr.json();
      } catch (e) {}
      try {   // 비교 종가는 없어도 나머지 화면은 그대로
        const ar = await fetch(`${source('alt-data', 'alt.json')}?t=${Date.now()}`, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
        if (ar.ok) { alt = await ar.json(); pollPerp(); }
      } catch (e) {}
      if (password && data.secret) await unlock(password, true);
      else if (!password) {
        let saved = null;
        try { saved = localStorage.getItem(PW_KEY); } catch (e) {}
        if (saved && data.secret) await unlock(saved, true);
      }
      render();
      if (!dtTimer) pollDaytrade();
    } catch (e) {
      el('status').innerHTML = '<span class="pill bad">불러오기 실패</span>';
      if (!morning) { morningFail = true; renderPaper(); }
      el('notice').innerHTML = `<div class="notice bad">데이터를 아직 못 불러왔어요 (${esc(e.message)}). 봇에서 <span class="mono">python -m laoer dashboard</span> 를 한 번 실행해 보세요.</div>`;
    }
  }

  load();
  setInterval(load, 60000);
  setInterval(loadKrAlive, 10000);
  setInterval(loadKw, 30000);
  let startTab = TABS.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'league';
  showTab(startTab, false);
  pollPerp();
})();
</script>
</body>
</html>
