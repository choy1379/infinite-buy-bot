  // ---- SOXL vs TECL 차이: 각 기초지수 비중 누적 80%까지 종목의 비중 × 등락 = 기여(%p). 봇이 장 마감 뒤 attrib 로 저장
  let gapDay = 0, gapAll = false;
  const pp = v => `${v > 0 ? '+' : ''}${v.toFixed(2)}`;
  const pc = (v, d = 1) => `${v > 0 ? '+' : ''}${v.toFixed(d)}%`;
  const md2 = d => d.slice(5).replace('-', '/');
  const dvBar = (v, max) => {
    const w = max ? Math.min(50, Math.abs(v) / max * 50) : 0;
    return `<div class="dv"><span class="${v >= 0 ? 'up' : 'down'}" style="${v >= 0 ? 'left:50%' : `left:${50 - w}%`};width:${w}%"></span></div>`;
  };
  function renderGap() {
    const list = (data && data.attrib && data.attrib.length) ? data.attrib : (DEMO ? demoAttrib() : []);
    const box = el('gap');
    box.hidden = !list.length;
    if (!list.length) return;
    gapDay = Math.min(gapDay, list.length - 1);
    const a = list[gapDay], S = a.SOXL, T = a.TECL;
    const cOf = (side, t) => (side.rows.find(r => r.t === t) || {}).c || 0;
    const gmax = Math.max(...a.gap.map(g => Math.abs(g.c)), 0.01);
    // 몫(%) = 그 종목 기여 ÷ 전체 움직임. 전체가 0 근처면 비율이 튀므로 ETF 기준 %p만 보여 줌
    const share = (c, total) => Math.abs(total) < 0.1 ? null : c / total * 100;
    const shareTxt = v => v === null ? '' : v >= 0 ? `${Math.round(v)}%` : `막음 ${Math.round(-v)}%`;
    const gapTotal = T.index - S.index;   // 기초지수 기준 차이 (ETF 차이 ÷ 3)
    const why = a.gap.map(g => `<div class="n">${esc(g.name)}<small class="mono ${sign(g.m)}">${pc(g.m)}</small></div>
      ${dvBar(g.c, gmax)}<div class="v mono"><b>${share(g.c, gapTotal) === null ? `${pp(g.c * 3)}%p` : shareTxt(share(g.c, gapTotal))}</b></div>
      <div class="muted mono" style="grid-column:1/-1;font-size:0.76rem;margin:-2px 0 4px">TECL ${pp(cOf(T, g.t) * 3)}%p · SOXL ${pp(cOf(S, g.t) * 3)}%p</div>`).join('');
    // 한 줄 정리: 가장 큰 묶음(어디에만/어디에 더 많이 있는 + 오름/내림)을 문장으로, 나머지는 몫만
    const groups = [];
    for (const g of a.gap) {
      const cs = cOf(S, g.t), ct = cOf(T, g.t);
      const where = !cs ? 'TECL에만 있는' : !ct ? 'SOXL에만 있는' : Math.abs(cs) > Math.abs(ct) ? 'SOXL 비중이 더 큰' : 'TECL 비중이 더 큰';
      const verb = g.m >= 0 ? '올라서' : '빠져서';
      const x = groups.find(x => x.where === where && x.verb === verb);
      if (x) { x.names.push(g.name); x.c += g.c; } else groups.push({ where, verb, names: [g.name], c: g.c });
    }
    groups.sort((p, q) => Math.abs(q.c) - Math.abs(p.c));
    const ga = w => { const c = w.charCodeAt(w.length - 1) - 0xac00; return c >= 0 && c < 11172 && c % 28 ? '이' : '가'; };
    const main = groups[0], mainShare = share(main.c, gapTotal), names = main.names.join('·');
    const rest = groups.slice(1).map(x => `${x.names.join('·')} ${Math.round(share(x.c, gapTotal) || 0)}%`);
    const others = share(gapTotal - a.gap.reduce((t, g) => t + g.c, 0), gapTotal);
    const summary = mainShare === null ? `${main.where} ${names}${ga(names)} ${main.verb} 차이가 났어요.`
      : `${main.where} ${names}${ga(names)} ${main.verb} 차이의 ${Math.round(mainShare)}%${mainShare >= 50 ? '(절반 이상)' : ''}가 생겼어요.`
        + (rest.length ? ` ${rest.join(', ')} 몫이고,` : '')
        + (others >= 0 ? ` 나머지 ${Math.round(others)}%는 다른 종목 몫이에요.` : ` 다른 종목이 반대로 움직여 ${Math.round(-others)}% 줄여 줬어요.`);
    // 차이 쪼개기: 두 ETF 차이를 100%로 놓고 상위 3종목 + 다른 종목 몫을 한 줄 막대로
    const gapAbs = Math.abs(gapTotal * 3), restC = gapTotal - a.gap.reduce((t, g) => t + g.c, 0);
    // 한 문장: 왜 이 종목이 차이를 만들었나 (어디에 더 많이 있고, 그래서 어느 쪽이 더 오르고/빠졌나)
    const whereOf = g => {
      const cs = cOf(S, g.t), ct = cOf(T, g.t), mv = g.m >= 0 ? '오름' : '빠짐';
      if (!cs) return `TECL에만 있어서 TECL만 ${mv}`;
      if (!ct) return `SOXL에만 있어서 SOXL만 ${mv}`;
      const e = Math.abs(cs) > Math.abs(ct) ? 'SOXL' : 'TECL';
      return `${e} 비중이 더 커서 ${e}이 더 ${g.m >= 0 ? '오름' : '빠짐'}`;
    };
    const numsOf = g => `<span class="nums mono">TECL <b class="${sign(cOf(T, g.t))}">${pp(cOf(T, g.t) * 3)}</b> · SOXL <b class="${sign(cOf(S, g.t))}">${pp(cOf(S, g.t) * 3)}</b> %p</span>`;
    const segs = [...a.gap.map((g, i) => ({ s: share(g.c, gapTotal), cls: `s${i}` })), { s: share(restC, gapTotal), cls: 's3' }].filter(x => x.s > 0);
    const segSum = segs.reduce((t, x) => t + x.s, 0);
    const amt = c => c / gapTotal * gapAbs;   // 차이에 보탠 %p (− = 반대로 움직여 줄여 줌)
    const vTxt = c => amt(c) >= 0 ? `${amt(c).toFixed(2)}%p` : `막음 ${(-amt(c)).toFixed(2)}%p`;
    const lg = (cls, name, m, d, c) => `<div class="lg"><i class="${cls}"></i><div class="n">${esc(name)}${m === null ? '' : `<small class="mono ${sign(m)}">${pc(m)}</small>`}${d}</div>
      <div class="v mono"><b>${vTxt(c)}</b><small>몫 ${Math.round(share(c, gapTotal))}%</small></div></div>`;
    const lowE = gapTotal > 0 ? 'SOXL' : 'TECL', highE = lowE === 'SOXL' ? 'TECL' : 'SOXL';
    const lowV = (lowE === 'SOXL' ? S : T).etf, highV = (lowE === 'SOXL' ? T : S).etf;
    const verb = lowV < 0 && highV <= 0 ? '더 빠짐' : lowV >= 0 && highV > 0 ? '덜 오름' : '뒤처짐';
    const parts = [...a.gap.map((g, i) => ({ name: g.name, c: g.c, cls: `s${i}` })), { name: '다른 종목', c: restC, cls: 's3' }];
    const eq = parts.map((x, i) => `${i ? (amt(x.c) >= 0 ? ' + ' : ' − ') : ''}<span style="white-space:nowrap"><i class="${x.cls}"></i>${esc(x.name)} <b class="mono">${Math.abs(amt(x.c)).toFixed(2)}</b></span>`).join('');
    const split = share(gapTotal, gapTotal) === null ? '' : `<div class="hl"><p class="t">${lowE}이 ${highE}보다</p>
      <p class="hb mono">${gapAbs.toFixed(1)}%p ${verb}</p>
      <p class="eq">= ${eq}</p>
      <div class="stack" role="img" aria-label="차이 몫">${segs.map(x => { const w = x.s / segSum; const nm = parts.find(p => p.cls === x.cls).name;
        return `<span class="${x.cls}" style="width:${w * 100}%">${w >= 0.24 ? `${esc(nm)} ${Math.round(x.s)}%` : w >= 0.1 ? `${Math.round(x.s)}%` : ''}</span>`; }).join('')}</div>
      <div style="margin-top:8px">${a.gap.map((g, i) => lg(`s${i}`, g.name, g.m, `<span class="d">${whereOf(g)}</span>${numsOf(g)}`, g.c)).join('')}
      ${lg('s3', '다른 종목', null, '<span class="nums">위 3종목 말고 전부</span>', restC)}</div></div>`;
    // 종목별 나란히: 두 ETF 80% 종목을 합쳐 기여가 큰(많이 오르거나 빠진) 순
    const bySide = side => Object.fromEntries(side.rows.map(r => [r.t, r]));
    const sm = bySide(S), tm = bySide(T);
    const both = [...new Set([...S.rows, ...T.rows].map(r => r.t))].map(t => {
      const r = sm[t] || tm[t];
      return { t, name: r.name, m: r.m, s: sm[t], u: tm[t], k: Math.max(Math.abs(sm[t]?.c || 0), Math.abs(tm[t]?.c || 0)) };
    }).sort((p, q) => q.k - p.k);
    const sumOf = side => ({ c: side.rows.reduce((t, r) => t + r.c, 0), w: side.rows.reduce((t, r) => t + r.w, 0) });
    const sSum = sumOf(S), tSum = sumOf(T);
    const cmax = Math.max(both[0]?.k || 0, 0.01);
    // 순위 목록: 번호 · 로고 · 이름 · SOXL/TECL 막대 두 줄 (길이 = 기여 크기, 색 = 오름/빠짐)
    const hbar = (c, max) => `<span class="hb10 ${c >= 0 ? 'up' : 'down'}" style="width:${Math.min(100, Math.abs(c) / max * 100)}%"></span>`;
    const line = (k, r, max) => r ? `<span class="k">${k}</span><span title="${r.w !== undefined ? `비중 ${r.w.toFixed(1)}%` : ''}">${hbar(r.c, max)}</span><span class="v mono ${sign(r.c)}">${pp(r.c * 3)}</span>`
      : `<span class="k">${k}</span><span class="muted">없음</span><span class="v muted">–</span>`;
    const pair = (s, u, max = cmax) => `<div class="pair">${line('SOXL', s, max)}${line('TECL', u, max)}</div>`;
    const SHOW = 10, shown = gapAll ? both : both.slice(0, SHOW);
    const cmp = `<div class="rank">${shown.map((r, i) => `<div class="rk" data-t="${esc(r.t)}" role="button" tabindex="0" aria-label="${esc(r.name)} 설명 보기"><span class="no mono">${i + 1}</span>${logo({ symbol: r.t })}
      <div class="n">${esc(r.name)}<small class="mono ${sign(r.m)}">${pc(r.m)}</small></div>${pair(r.s, r.u)}</div>`).join('')}</div>
      ${both.length > SHOW ? `<button type="button" class="more" data-gapall>${gapAll ? '접기' : `전체 ${both.length}종목`}</button>` : ''}`;
    box.innerHTML = `<div class="qhead"><h2>SOXL vs TECL</h2><span class="muted mono" style="font-size:0.82rem">${md2(a.date)} 종가</span></div>
      <div class="big">
        ${[['SOXL', '반도체', S, sSum], ['TECL', '기술주', T, tSum]].map(([e, k, v, t]) => `<div><span class="label">${e} · ${k}</span><b class="mono ${sign(v.etf)}">${pc(v.etf)}</b><span class="sub mono"><span>80% 종목</span><span class="${sign(t.c)}">${pp(t.c * 3)}%p</span></span><span class="sub mono"><span>나머지</span><span class="${sign(v.rest)}">${pp(v.rest * 3)}%p</span></span></div>`).join('')}
      </div>
      <h3>종목별 기여 %p · 비중 80%까지, 크게 움직인 순</h3>
      ${cmp}
      ${split || `<p class="sum">${esc(summary)}</p>
      <h3>차이 원인 · 두 ETF 차이 ${gapAbs.toFixed(1)}%p</h3>
      <div class="why">${why}</div>
      <div class="axis"><span>SOXL 쪽에 유리</span><span>TECL 쪽에 유리</span></div>`}
      <div class="days" role="group" aria-label="날짜">${list.slice(0, 5).map((d, i) => `<button type="button" data-gapday="${i}" aria-pressed="${i === gapDay}">
        <span class="mono">${md2(d.date)}</span><br><span class="mono ${sign(d.SOXL.etf)}">S ${pc(d.SOXL.etf)}</span> <span class="mono ${sign(d.TECL.etf)}">T ${pc(d.TECL.etf)}</span></button>`).join('')}</div>
      <p class="src">기여 = 비중 × 등락 × 3 (ETF 기준 %p) · 몫 = 그 종목 때문에 움직인 양 ÷ 전체 · 막음 = 반대로 움직여 줄여 줌 · 비중: ${esc(a.source || '')}</p>`;
  }
  // 종목 설명 사전: [정식 이름, 한 줄]. 없는 종목은 이름·숫자만
  const STOCK_INFO = {
    NVDA: ['NVIDIA', 'AI·게임용 GPU 1위. 데이터센터 AI 칩 매출이 대부분.'],
    AVGO: ['Broadcom', '네트워크·통신 칩과 맞춤형 AI 칩(구글 TPU 등), VMware 소프트웨어.'],
    AMD: ['Advanced Micro Devices', 'PC·서버 CPU와 AI용 GPU. 엔비디아·인텔의 경쟁사.'],
    MU: ['Micron Technology', '메모리 반도체(D램·낸드). AI용 HBM도 생산.'],
    TSM: ['Taiwan Semiconductor', '세계 1위 파운드리(위탁 생산). 엔비디아·애플 칩을 만듦.'],
    INTC: ['Intel', 'PC·서버 CPU 강자. 파운드리 사업도 키우는 중.'],
    QCOM: ['Qualcomm', '스마트폰 AP(스냅드래곤)와 통신 모뎀 칩.'],
    TXN: ['Texas Instruments', '아날로그 칩 1위. 전원·센서용, 산업·자동차에 많이 씀.'],
    AMAT: ['Applied Materials', '반도체 장비 1위. 증착·식각 장비.'],
    LRCX: ['Lam Research', '반도체 장비. 식각·증착, 메모리 업체 비중이 큼.'],
    KLAC: ['KLA', '반도체 장비. 공정 검사·계측 1위.'],
    ADI: ['Analog Devices', '아날로그·신호처리 칩. 산업·자동차·통신용.'],
    MRVL: ['Marvell Technology', '데이터센터 네트워크 칩과 맞춤형 AI 칩.'],
    NXPI: ['NXP Semiconductors', '자동차용 칩 강자. 차량 MCU·레이더, 결제(NFC) 칩.'],
    MPWR: ['Monolithic Power Systems', '전원 관리 칩. AI 서버 GPU 전원부에 많이 들어감.'],
    SKHY: ['SK hynix', '한국 메모리 반도체(D램·낸드). AI용 HBM 1위.'],
    ASML: ['ASML Holding', '네덜란드 노광 장비 독점(EUV). 첨단 칩 생산 필수 장비.'],
    ON: ['ON Semiconductor', '전력 반도체(SiC)·이미지 센서. 전기차·산업용.'],
    MCHP: ['Microchip Technology', 'MCU(소형 제어 칩)·아날로그 칩. 산업·자동차용.'],
    ARM: ['Arm Holdings', '칩 설계 기술(설계도) 라이선스. 거의 모든 스마트폰 칩의 기반.'],
    TER: ['Teradyne', '반도체 테스트 장비와 산업용 로봇.'],
    ENTG: ['Entegris', '반도체 공정 소재·필터·용기.'],
    COHR: ['Coherent', '광통신 부품·레이저. AI 데이터센터 광모듈.'],
    MKSI: ['MKS Instruments', '반도체 장비 부품(전원·가스 제어).'],
    GFS: ['GlobalFoundries', '미국 파운드리. 성숙 공정 위주.'],
    SWKS: ['Skyworks Solutions', '스마트폰 무선 통신(RF) 칩. 애플 비중 큼.'],
    QRVO: ['Qorvo', '무선 통신(RF) 칩. 스마트폰·통신 장비용.'],
    LSCC: ['Lattice Semiconductor', '저전력 FPGA(용도 바꿀 수 있는 칩).'],
    CRDO: ['Credo Technology', '데이터센터 고속 연결 칩·케이블.'],
    ALAB: ['Astera Labs', 'AI 서버 내부 연결 칩.'],
    AAPL: ['Apple', '아이폰·맥·아이패드와 앱스토어·구독 서비스.'],
    MSFT: ['Microsoft', '윈도우·오피스와 클라우드(애저). 오픈AI 투자.'],
    ORCL: ['Oracle', '데이터베이스 소프트웨어와 AI 클라우드 인프라.'],
    PLTR: ['Palantir Technologies', '데이터 분석·AI 플랫폼. 정부·국방 고객이 큼.'],
    CSCO: ['Cisco Systems', '네트워크 장비(스위치·라우터)와 보안.'],
    IBM: ['IBM', '기업용 소프트웨어·컨설팅, 하이브리드 클라우드, 메인프레임.'],
    CRM: ['Salesforce', '고객 관리(CRM) 클라우드 소프트웨어 1위.'],
    ADBE: ['Adobe', '포토샵·PDF 등 디자인·문서 소프트웨어.'],
    NOW: ['ServiceNow', '기업 업무 자동화 클라우드 소프트웨어.'],
    INTU: ['Intuit', '세금·회계 소프트웨어(터보택스·퀵북스).'],
    ANET: ['Arista Networks', '데이터센터 고속 네트워크 스위치. AI 클러스터용.'],
    APH: ['Amphenol', '커넥터·케이블. AI 서버·자동차·통신용.'],
    CRWD: ['CrowdStrike', '클라우드 기반 보안(PC·서버 해킹 방어).'],
    PANW: ['Palo Alto Networks', '사이버 보안 1위. 방화벽·클라우드 보안.'],
    ACN: ['Accenture', 'IT 컨설팅·아웃소싱 세계 최대.'],
    APP: ['AppLovin', '모바일 앱 광고 플랫폼.'],
    SNPS: ['Synopsys', '칩 설계 소프트웨어(EDA). 케이던스와 양강.'],
    CDNS: ['Cadence Design Systems', '칩 설계 소프트웨어(EDA).'],
    ADSK: ['Autodesk', '설계 소프트웨어(오토캐드).'],
    FTNT: ['Fortinet', '방화벽 등 네트워크 보안 장비.'],
    ROP: ['Roper Technologies', '업종별 소프트웨어 회사 묶음.'],
    TEL: ['TE Connectivity', '커넥터·센서. 자동차·산업용.'],
    GLW: ['Corning', '특수 유리(고릴라 글라스)·광섬유.'],
    DELL: ['Dell Technologies', 'PC와 AI 서버.'],
    HPE: ['Hewlett Packard Enterprise', '서버·네트워크 장비.'],
    WDAY: ['Workday', '인사·재무 클라우드 소프트웨어.'],
    STX: ['Seagate Technology', '하드디스크(HDD). 데이터센터 저장장치.'],
    WDC: ['Western Digital', '하드디스크(HDD).'],
    MSI: ['Motorola Solutions', '경찰·소방 무전기와 보안 장비.'],
    IT: ['Gartner', 'IT 리서치·자문.'],
    SMCI: ['Super Micro Computer', 'AI 서버 조립·판매.'],
  };
  function openStock(t) {
    const a = (data && data.attrib && data.attrib.length ? data.attrib : DEMO ? demoAttrib() : [])[gapDay];
    if (!a) return;
    const s = a.SOXL.rows.find(r => r.t === t), u = a.TECL.rows.find(r => r.t === t), r = s || u;
    if (!r) return;
    const [full, desc] = STOCK_INFO[t] || [];
    const row = (e, x) => `<span>${e}</span><span class="r mono">${x ? (x.w == null ? '–' : `${x.w.toFixed(1)}%`) : '없음'}</span><span class="r mono ${x ? sign(x.c) : 'muted'}">${x ? `${pp(x.c * 3)}%p` : '–'}</span>`;
    const d = el('stk');
    d.innerHTML = `<div class="hd">${logo({ symbol: t })}<div style="min-width:0"><h3 id="stk-t">${esc(r.name)}${r.name === t ? '' : `<small class="mono">${esc(t)}</small>`}</h3>
      ${full ? `<p class="full">${esc(full)}</p>` : ''}</div></div>
      <p class="desc">${desc ? esc(desc) : '설명 준비 중'}</p>
      <div class="tb"><span class="h">${md2(a.date)} 등락</span><span class="r mono ${sign(r.m)}" style="grid-column:2/-1;font-weight:700">${pc(r.m)}</span>
        <span class="h">ETF</span><span class="h r">비중</span><span class="h r">기여</span>${row('SOXL', s)}${row('TECL', u)}</div>
      <button type="button" class="x" data-close>닫기</button>`;
    d.showModal();
  }
  el('stk').addEventListener('click', ev => { const b = ev.currentTarget.getBoundingClientRect();   // 시트 밖(뒤 배경)을 누르면 닫힘
    if (ev.target.closest('[data-close]') || ev.clientY < b.top || ev.clientY > b.bottom || ev.clientX < b.left || ev.clientX > b.right) ev.currentTarget.close(); });
  el('gap').addEventListener('keydown', ev => { const r = ev.target.closest('.rk[data-t]'); if (r && (ev.key === 'Enter' || ev.key === ' ')) { ev.preventDefault(); openStock(r.dataset.t); } });
  el('gap').addEventListener('click', ev => {
    const m = ev.target.closest('button[data-gapall]'), d = ev.target.closest('button[data-gapday]'), k = ev.target.closest('.rk[data-t]');
    if (k) return openStock(k.dataset.t);
    if (m) gapAll = !gapAll;
    else if (d) gapDay = +d.dataset.gapday;
    else return;
    renderGap();
  });
  function demoAttrib() {
    const row = (t, name, w, m) => ({ t, name, w, m, c: +(w * m / 100).toFixed(2) });
    const day = (date, s, tt, sRows, tRows) => {
      const side = (etf, rows) => ({ etf, index: +(etf / 3).toFixed(2), rows, rest: +(etf / 3 - rows.reduce((a, r) => a + r.c, 0)).toFixed(2) });
      const S = side(s, sRows), T = side(tt, tRows);
      const ids = [...new Set([...sRows, ...tRows].map(r => r.t))];
      const all = [...sRows, ...tRows];
      const gap = ids.map(t => { const r = all.find(x => x.t === t); return { t, name: r.name, m: r.m, c: +(((tRows.find(x => x.t === t) || {}).c || 0) - ((sRows.find(x => x.t === t) || {}).c || 0)).toFixed(2) }; })
        .sort((a, b) => Math.abs(b.c) - Math.abs(a.c)).slice(0, 3);
      return { date, source: 'iShares SOXX 당일 파일 · SSGA XLK 당일 파일', gap, SOXL: S, TECL: T };
    };
    const semi = k => [row('NVDA', '엔비디아', 8.6, -3.2 * k), row('AVGO', '브로드컴', 8.4, -2.0 * k), row('MU', '마이크론', 8.1, -7.0 * k), row('AMD', 'AMD', 7.9, 0.6 * k),
      row('TSM', 'TSMC', 7.2, -2.4 * k), row('AMAT', '어플라이드', 4.3, -3.1 * k), row('LRCX', '램리서치', 4.2, -3.4 * k), row('KLAC', 'KLA', 4.1, -2.9 * k), row('INTC', '인텔', 4.0, -4.0 * k), row('QCOM', '퀄컴', 3.9, -1.5 * k)];
    const tech = (k, ap, ms) => [row('NVDA', '엔비디아', 15.1, -3.2 * k), row('AAPL', '애플', 13.2, ap), row('MSFT', 'MS', 12.1, ms), row('AVGO', '브로드컴', 5.2, -2.0 * k),
      row('ORCL', '오라클', 3.1, -1.2), row('PLTR', '팔란티어', 2.9, -0.8), row('AMD', 'AMD', 2.8, 0.6 * k), row('MU', '마이크론', 2.6, -7.0 * k), row('CSCO', '시스코', 2.1, 1.1), row('IBM', 'IBM', 1.9, 0.9)];
    return [day('2026-11-04', -5.0, 0.1, semi(1), tech(1, 5.3, 6.1)), day('2026-11-03', -2.2, -1.4, semi(0.4), tech(0.4, -0.3, -0.6)),
      day('2026-11-02', 3.1, 2.4, semi(-0.4), tech(-0.4, 0.8, 0.5))];
  }

