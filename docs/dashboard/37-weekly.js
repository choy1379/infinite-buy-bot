  // ---- 주간 점검: 서버 PC 의 tools/weekly_check.py 가 일요일 19:00 에 weekly-data 브랜치에 올림. 제안 3개 한 줄씩 (질문 제목·금액·토큰·비밀값 없음, 제안만 · 자동 반영 안 함)
  let weekly = null;
  function renderWeekly() {
    const box = el('weekly');
    if (!box) return;
    box.hidden = !weekly || !(weekly.items || []).length;
    if (box.hidden) return;
    box.innerHTML = `<h2>주간 점검 <small class="muted">${esc(kst(weekly.at))}</small></h2>
      <ol style="margin:6px 0 0;padding-left:20px">${weekly.items.slice(0, 3).map(x => `<li style="padding:2px 0">${esc(x.text)}</li>`).join('')}</ol>
      <p class="src">AI 가 지난 7일 기록을 보고 낸 제안이에요 · 제안만 하고 자동으로 고치지 않아요</p>`;
  }
