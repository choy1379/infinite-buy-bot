# 작업 원칙

- 그 시장 스킬이 최우선 (봇 코드·`docs/` 와 다르면 스킬). 다른 시장 규칙을 섞지 않는다.
  - 미국장 (TECL 봇·미장 단타 `laoer/daytrade`): `vendor/day-trader-skill`
  - 국장 (`laoer/krtrade`): `vendor/day-trader-skill-kr`
  - 지금 실전 (2026-12-20 사용자 결정 "갭 규칙만"): `entry_mode = "none"` + `gap_follow = true` — 스킬의 첫 돌파 진입은 안 하고 갭 따라가기만 돈다.
  - 예외 (2026-12-20 사용자 결정): 미장 단타 갭 따라가기 규칙(09:30 SOXX 시가가 전날 종가 대비 ±2% 이상이고 전날 일봉 MACD 방향과 같으면 09:31 에 상승 SOXL·하락 SOXS 매수, 손절 SOXX 가 갭 절반 되돌리면, 15:58 정리(마감 2분 전 시장가), 하루 1번)이 스킬의 진입 시각(09:45)·종목·손절·익절보다 우선. 위험 한도는 `gap_risk_limits` 스위치: true 면 스킬 그대로, false(기본) 면 그때 단타 장부 현금 전부. 근거: market-data `analysis-soxl-daytrade-1m-2026-12-20.txt`, `analysis-lasthour-gap-mix-2026-12-20.txt`.
  - 국장 예외 (2026-12-21 사용자 결정 "갭따라가기로 바꿔 모의 해보자", 모의만): `[krtrade] gap_follow = true` + `entry_mode = "none"` (기본값) — 스킬 시초 돌파 대신 코스닥150 갭 따라가기(09:00 KODEX 코스닥150 시가 ±1.5% → 09:01 233740 레버리지 / 251340 인버스, 손절 229200 갭 절반 되돌림, 15:18 정리, 하루 1번, 모의 현금 전부). 근거 market-data `analysis-kr-1m-gap-kosdaq-2026-12-21.txt` (미리 정한 기준엔 불합격, 모의로 쌓아 보기). 같은 날 최종 결정 "따라가기 1.5% + 절반 손절 이거로 국장 실전" → `live_orders = true`·`live_budget_krw = 1000000` (토스 원화 실제 주문, 장부 따로, 손절은 봇 감시뿐). `gap_fade = true`(반대로)는 모의만.
  - 국장 갭 손절 없음 (2026-12-30 사용자 결정 "지수 수익1등으로 실전을 바꾸자", "저거를 실전으로 적용하자"): 봇 `config.toml` `[krtrade] gap_stop_back = 0` = 손절 없이 15:18 정리 (기본값 0.5 는 절반 되돌림). 실전(`live_orders = true`)은 0.5 와 0 만 된다. 손절이 없으면 `max_loss_per_trade_krw` 한도는 안 쓰고, 시세가 끊겨도 미리 팔지 않는다. 실전 예산 200만원("실전켜줘 200만원으로할거야"). 실전 켜고 끄기는 사용자가 직접 `py -3 tools/kr_live.py on|off`. 9~12월 과거 계산은 손해였다. 근거 `C:\mode\krsurge-allcombo-2026-12-30\result.md`.
  - 국장 모의 하나 더 (2026-12-24 사용자 결정 "나한테 맡게끔 변형시키는거지"): `paper-lab/krsurge.toml` (`entry_mode = "surge"`, 모의 실험실 전용) — 거래대금 상위 20위 감시 → 국장 스킬 15분 범위 돌파, 손절 5%·목표 6%·3종목·15:18 정리. 규칙 `laoer/krtrade/surge.py`, 근거 market-data `analysis-kr-surge-2026-12-24.txt`.
  - 꺼 둔 예외 (config 로 되돌릴 때만, 포지션 없을 때): `entry_mode = "lasthour"`(15:00 매수 → 다음 거래일 시가 매도, 근거 `analysis-lasthour-extend-2026-12-20.txt`), `"retest"`(2026-12-19 되돌림 진입).
- `vendor/` 원본은 고치지 않는다. 어댑터(`laoer/{daytrade,krtrade}/skill.py`)와 봇 쪽에서 바꾼다.
- 작업 하나 끝나면 새 세션, 세션이 길어지면 `/compact`.

# 대시보드 파일 지도

`index.html` 은 생성물(35만 자). 읽지도 고치지도 말고 `docs/dashboard/` 조각만 고친 뒤 `py docs/dashboard/build.py` (CI 가 일치 검사).

- 공통: `00-head.html` `20-body.html`(마크업) `10-common.css` `11-skin.css` `31-common-live-tabs.js` `90-common-load.js` `33-demo.js`(?demo=1)
- 무한매수(TECL) 탭: `30-bot-tecl.js` `34-soxl-gap.js` / 시장 탭: `32-market-tab.js` / 아침 신문: `35-paper.js` `14-paper.css`
- 미장 탭: `70-us-daytrade-tab.js` / 국장 탭: `50-kr-tab.js`
- 사무실: `40-office-topdown.js`(기본) `41-office-cutaway.js` `42-office-move.js` `55-office-html.js` `12-office.css`
- 토론룸: `60-debate.js` `13-debate.css`
