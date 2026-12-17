# 작업 원칙

- 그 시장 스킬이 최우선 (봇 코드·`docs/` 와 다르면 스킬). 다른 시장 규칙을 섞지 않는다.
  - 미국장 (TECL 봇·미장 단타 `laoer/daytrade`): `vendor/day-trader-skill`
  - 국장 (`laoer/krtrade`): `vendor/day-trader-skill-kr`
- `vendor/` 원본은 고치지 않는다. 어댑터(`laoer/{daytrade,krtrade}/skill.py`)와 봇 쪽에서 바꾼다.
- 작업 하나 끝나면 새 세션, 세션이 길어지면 `/compact`.

# 대시보드 파일 지도

`index.html` 은 생성물(35만 자). 읽지도 고치지도 말고 `docs/dashboard/` 조각만 고친 뒤 `py docs/dashboard/build.py` (CI 가 일치 검사).

- 공통: `00-head.html` `20-body.html`(마크업) `10-common.css` `11-skin.css` `31-common-live-tabs.js` `90-common-load.js` `33-demo.js`(?demo=1)
- 무한매수(TECL) 탭: `30-bot-tecl.js` `34-soxl-gap.js` / 시장 탭: `32-market-tab.js` / 아침 신문: `35-paper.js` `14-paper.css`
- 미장 탭: `70-us-daytrade-tab.js` / 국장 탭: `50-kr-tab.js`
- 사무실: `40-office-topdown.js`(기본) `41-office-cutaway.js` `42-office-move.js` `55-office-html.js` `12-office.css`
- 토론룸: `60-debate.js` `13-debate.css`
