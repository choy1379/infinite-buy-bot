# 작업 원칙

- 시장마다 그 시장 스킬을 최우선으로 한다. 봇 코드나 설계 문서(`docs/`)가 스킬과 다르면 스킬을 따른다.
  - 미국장 (TECL 봇·미장 단타 `laoer/daytrade`): `vendor/day-trader-skill` 최우선.
  - 국장 (국장 단타 `laoer/krtrade`): `vendor/day-trader-skill-kr` 최우선.
- 두 스킬이 충돌하면 그 시장의 스킬을 따르고, 다른 시장 규칙을 섞지 않는다.
- `vendor/` 아래 원본은 고치지 않는다. 바꿀 것은 어댑터(`laoer/daytrade/skill.py`, `laoer/krtrade/skill.py`)와 봇 쪽에서 바꾼다.
