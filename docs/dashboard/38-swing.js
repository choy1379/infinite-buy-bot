  // ---- 스윙 모의 카드: 서버 PC 의 스윙 모의 기록기가 화~토 07:20 에 swing-data 브랜치에 올림 (비중·% 만, 금액·주식 수 없음). 주문 없음, 실전 봇과 무관
  let swing = null;
  const SWING_NAMES = { B: '스윙 모의 (후보 B)', SOXX: 'SOXX 사서 그냥 보유', HALF: 'SOXX 절반 + 현금 절반' };
  function swingCard() {
    try { return swing ? swingHtml(swing) : ''; } catch (e) { return ''; }   // 이 카드가 잘못돼도 단타 탭은 그대로
  }
  function swingHtml(s) {
    const hold = w => ['SOXX', 'SOXL'].filter(k => num(w && w[k]) > 0).map(k => `${k} ${Math.round(num(w[k]) * 100)}%`).join(' · ') || '전부 현금';
    const stale = Date.now() - Date.parse(s.at) > 4 * 864e5;   // 주말(토→화 3일)은 정상
    const rows = (s.rows || []).filter(r => SWING_NAMES[r.name]);
    return `<section class="card"><h2>스윙 모의 <small class="muted">며칠~몇 주 들고 가는 규칙 · 주문 없음</small> <span class="pill idle">모의</span>${stale ? ' <span class="pill bad">멈춤</span>' : ''}</h2>
      <dl class="kv">
        <div><dt>보유 <small class="muted">${esc(md(s.signalDay))} 종가</small></dt><dd>${hold(s.have)}</dd></div>
        <div><dt>그다음 장 시가에</dt><dd>${s.trade ? `${hold(s.have)} → ${hold(s.want)}` : '그대로 (매매 없음)'}</dd></div>
        <div><dt>규칙 상태</dt><dd>${s.on ? '보유 구간' : '현금 구간'} <small class="muted">SOXX 200일 평균 대비 <span class="mono">${pct(s.trend)}</span></small></dd></div>
      </dl>
      ${rows.length ? `<div class="table-wrap"><table><thead><tr><th>${esc(md(s.start))}부터</th><th class="num">누적</th><th class="num">가장 크게 빠진 폭</th><th class="num">매매한 날</th></tr></thead><tbody>
        ${rows.map(r => `<tr><td>${SWING_NAMES[r.name]}</td><td class="num mono ${sign(r.pct)}">${pct(r.pct)}</td><td class="num mono">${(num(r.mdd) * 100).toFixed(1)}%</td><td class="num mono">${num(r.orders)}일</td></tr>`).join('')}
        </tbody></table></div>` : `<p class="muted" style="margin:8px 0 0">성적은 ${esc(md(s.start))} 미국장부터 세요 · 첫 장이 끝난 다음 날 아침에 나와요</p>`}
      <p class="src">규칙: SOXX가 200일 평균보다 2% 넘게 위면 보유(많이 출렁일수록 적게), 2% 넘게 아래면 전부 현금, 그 사이면 하던 대로. 과거 검증에서 한때 36% 빠져 정해 둔 기준 30%를 넘었기 때문에 실전에는 쓰지 않고 지켜보기만 해요 · 갱신 ${esc(ago(s.at))}</p></section>`;
  }
