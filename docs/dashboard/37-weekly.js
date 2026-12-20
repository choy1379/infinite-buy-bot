  // ---- 주간 점검 카드: 서버 PC 의 tools/weekly_check.py 가 매일 07:30 일일 점검·토요일 10:00 주간 총정리를 weekly-data 브랜치에 올림. 제안 한 줄씩 (질문 제목·금액·토큰·비밀값 없음, 제안만 · 자동 반영 안 함)
  let weekly = null;
  function renderWeekly() {
    const box = el('weekly');
    if (!box) return;
    const part = (t, x) => x ? `<h3 style="margin:10px 0 2px;font-size:14px">${t} <small class="muted">${esc(kst(x.at))}</small></h3>
      ${(x.items || []).length ? `<ol style="margin:4px 0 0;padding-left:20px">${x.items.slice(0, 3).map(i => `<li style="padding:2px 0">${esc(i.text)}</li>`).join('')}</ol>` : '<p class="muted" style="margin:4px 0 0">특이사항 없음</p>'}` : '';
    const d = weekly && weekly.daily, w = weekly && weekly.weekly;
    box.hidden = !d && !w;
    if (box.hidden) return;
    box.innerHTML = `<h2 style="margin-bottom:0">점검</h2>${part('오늘 일일 점검', d)}${part('지난 주간 총정리', w)}
      <p class="src">AI 가 기록을 보고 낸 제안이에요 · 제안만 하고 자동으로 고치지 않아요</p>`;
  }
