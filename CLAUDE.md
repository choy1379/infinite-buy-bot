# 작업 원칙

- 그 시장 스킬이 최우선 (봇 코드·`docs/` 와 다르면 스킬). 다른 시장 규칙을 섞지 않는다.
  - 미국장 (TECL 봇·미장 단타 `laoer/daytrade`): `vendor/day-trader-skill`
  - 국장 (`laoer/krtrade`): `vendor/day-trader-skill-kr`
  - 예외 (2026-12-20 사용자 결정): 미장 단타는 `entry_mode = "lasthour"` 규칙(15:00 에 시가 대비 +2%·그날 범위 위 25%·QQQ 시가 위인 종목 중 가장 오른 하나 매수, 손절 그날 저점 15:55 까지, 다음 거래일 시가 매도 = 밤샘 보유)이 스킬의 진입·익절·마감 정리보다 우선. 위험 한도(1R·주문 상한·하루 한도·정지)는 스킬 그대로. 근거: market-data `analysis-lasthour-extend-2026-12-20.txt`. 예전 예외 `retest`(2026-12-19)는 config 로 되돌릴 때만.
  - 예외 (2026-12-20 사용자 결정): 미장 단타 `gap_follow = true` 규칙(09:30 SOXX 시가가 전날 종가 대비 ±2% 이상이고 전날 일봉 MACD 방향과 같으면 09:31 에 상승 SOXL·하락 SOXS 매수, 손절 SOXX 가 갭 절반 되돌리면, 15:55 정리, 하루 1번)이 스킬의 진입 시각(09:45)·종목·손절·익절보다 우선. 위험 한도는 `gap_risk_limits` 스위치: true 면 스킬 그대로, false(기본) 면 그때 단타 장부 현금 전부. 근거: market-data `analysis-soxl-daytrade-1m-2026-12-20.txt`, `analysis-lasthour-gap-mix-2026-12-20.txt`.
- `vendor/` 원본은 고치지 않는다. 어댑터(`laoer/{daytrade,krtrade}/skill.py`)와 봇 쪽에서 바꾼다.
- 작업 하나 끝나면 새 세션, 세션이 길어지면 `/compact`.

# 대시보드 파일 지도

`index.html` 은 생성물(35만 자). 읽지도 고치지도 말고 `docs/dashboard/` 조각만 고친 뒤 `py docs/dashboard/build.py` (CI 가 일치 검사).

- 공통: `00-head.html` `20-body.html`(마크업) `10-common.css` `11-skin.css` `31-common-live-tabs.js` `90-common-load.js` `33-demo.js`(?demo=1)
- 무한매수(TECL) 탭: `30-bot-tecl.js` `34-soxl-gap.js` / 시장 탭: `32-market-tab.js` / 아침 신문: `35-paper.js` `14-paper.css`
- 미장 탭: `70-us-daytrade-tab.js` / 국장 탭: `50-kr-tab.js`
- 사무실: `40-office-topdown.js`(기본) `41-office-cutaway.js` `42-office-move.js` `55-office-html.js` `12-office.css`
- 토론룸: `60-debate.js` `13-debate.css`
