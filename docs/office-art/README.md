# 픽셀 오피스 그림

대시보드 단타 탭의 픽셀 오피스(`index.html` 의 `officeHtml`)가 쓰는 그림입니다. 코드는 `index.html`, 그림은 이 폴더에만 있습니다.

## 출처와 라이선스

- **가구·바닥·벽·모니터·캐릭터 부품**: [pixel-agents](https://github.com/pixel-agents-hq/pixel-agents) (커밋 `746663c`)
  - `webview-ui/public/assets/` (가구·바닥·벽), `core/src/characters/art/` (캐릭터 부품)
  - MIT 라이선스, Copyright (c) 2026 Pablo De Lucca. 전문: [LICENSE-pixel-agents.txt](LICENSE-pixel-agents.txt)
- **캐릭터 원본 그림**: pixel-agents 의 캐릭터는 [JIK-A-4, Metro City](https://jik-a-4.itch.io/metrocity-free-topdown-character-pack) 를 바탕으로 함
  - itch.io 페이지 표기: Creative Commons Zero v1.0 Universal (CC0). 출처 표기는 필수 아님(부탁)
- 이 폴더의 그림은 위 그림을 그대로 쓰거나, 색을 입혀 합친 것(아래 굽기)입니다.
- **창밖 도시 풍경·이름표·하단 상태줄 스타일**: [pixtuoid](https://github.com/pixtuoid/pixtuoid) 의 사무실 화면을 참고 (2026-12-16 확인: 코드·스프라이트 MIT, Copyright (c) 2026 Ivan Wang / 폰트 Fusion Pixel 은 OFL-1.1)
  - 파일은 가져오지 않았습니다. 단면·옛 탑다운의 창밖 건물은 `index.html` 의 `ofSky` 가 캔버스에 직접 그리는 자체 그림입니다 (탑다운 v2 는 아래 `skyline-*.png`).
  - 단면(옆모습) 사무실(기본 화면)도 pixtuoid 의 옆에서 본 사무실 구성·분위기를 참고했고, pixtuoid 파일은 가져오지 않았습니다. 단면 그림은 아래 PixelLab 으로 새로 만든 것입니다.
- **타임머신 카구라 앉기 프레임**: `muse/kagura-sitting` 브랜치(커밋 `43e539a`)의 시트를 그대로 가져와 `index.html` 의 `OF_KAGURA_SIT` 에 넣음. 단면 샘플에서만 씀 (기본 화면·토론룸은 탑다운 v2 캐릭터 시트)
- **단면 사무실 그림 (`cutaway/`)**: [PixelLab](https://pixellab.ai) MCP 로 2026-12-17 생성 (trial 계정, 유료 결제 없음). 모델: Pro Flash
  - 사용 조건: PixelLab [이용약관](https://pixellab.ai/termsofservice) (2026-10-30 판) 3. Intellectual Property 3.3 — 만든 사람이 소유권을 가짐, 상업·비상업 용도로 쓰고 고치고 배포 가능. 금지: 그림으로 다른 AI 모델 학습. 1. Use of Service 1.3 도 같은 내용. [FAQ](https://www.pixellab.ai/docs/faq) "Can I use the generated images commercially?": 사용 가능, 모델 학습에만 쓰지 말 것. 출처 표기 의무 없음 (그래도 여기 적어 둠). trial·유료의 권리 차이는 두 문서에 없음 (2026-12-17 확인)
  - 스타일 기준으로 `muse/kagura-sitting` 시트의 카구라 타이핑 프레임 1장을 PixelLab 에 올려 "선·비율·음영만 맞추고 머리·얼굴·옷은 따라 하지 말 것" 으로 썼습니다. 카구라 그림 자체는 새로 만들지 않았고, 다른 캐릭터도 실제 작품 캐릭터를 닮지 않게 각자 다른 머리·옷으로 묘사했습니다.
  - 생성 뒤 손본 것 (코드로, AI 아님): 벽 조각의 창유리(자홍색)를 투명하게, 리스크 담당 앉은 그림 피부색을 걷는 그림과 같게

## 파일

| 파일 | 내용 |
|---|---|
| `office.png` | 사무실 배경 336×224 (16px 타일 21×14). 벽·바닥·가구를 한 장으로 합침 |
| `pc_front_off.png`, `pc_front_on_1~3.png`, `pc_side.png` | 모니터 (원본 그대로). 일하는 담당의 앞 모니터만 켜짐 |
| `characters/char_0~8.png` | 담당 9명 시트 128×96 (순서는 `index.html` 의 `DESKS`: 스캐너, 진입, 청산, 타임머신, 예산, 리스크, 주문, 뉴스, 무한매수) |
| `cutaway/wall.png` | 단면 벽·창·징두리·바닥 조각 128×132. 가로로 이어 붙임. 창유리(21,22~107,60)는 투명이라 뒤의 창밖 도시(`ofSky`)가 비침. 바닥 띠는 115행부터 |
| `cutaway/desk.png` | 옆모습 작은 책상 48×48 (모니터 화면이 왼쪽 = 앉은 사람 쪽, 키보드·머그). 모니터 옆면 한 줄(22열, 11~20행)을 상태 색으로 칠함 |
| `cutaway/furniture.png` | 가구 모음 256×128: 소파 · 회의 테이블 · 사무용 의자 · 커피머신 · 정수기 · 큰 화분 · 작은 화분 · 책장 · 엘리베이터 · 벽시계(바늘 없음, 코드가 그림) · 펜던트 등 · 전광판 틀. 자리는 `index.html` 의 `CUT_F` |
| `cutaway/cast.png` | 담당 8명(카구라 제외) 256×128. 32px 칸 8개, 위 줄(0~55행) = 앉아 타이핑, 아래 줄(56~119행) = 걷기, 모두 오른쪽 봄(왼쪽은 뒤집음). 순서: 스캐너 · 진입 · 청산 · 예산 · 리스크(보라 헤드폰) · 주문 · 뉴스(은색 오버이어 헤드폰) · 무한매수 |

캐릭터 시트 모양 (pixel-agents 와 같음): 16×32 칸, 3행 = 아래·위·오른쪽(왼쪽은 화면에서 뒤집음), 8열 = 걷기1·2·3, 타이핑1·2, 읽기1·2, 앉기.

## 단면 사무실 (기본 화면)

픽셀 오피스(미장·국장)는 옆에서 본 단면 사무실로 그려집니다. 주소 뒤에 `?cutaway=0` 을 붙이면 예전 탑다운 화면입니다.

- 위층 = 업무 공간 (담당 9명 책상 줄), 아래층 = 회의 공간 + 휴게 공간. 층 사이는 왼쪽 엘리베이터로 다님
- 화면 폭 520px 미만(휴대폰)이면 같은 장면을 4줄(업무 0~4 · 업무 5~8 · 회의 · 휴게)로 접어서 크게 보여 줌 (`CUT_FOLD`)
- 상태·동작 계산(`ofSet`·`ofLife`·회의 판단)은 탑다운과 같은 것을 그대로 쓰고, 목표 칸만 단면 자리로 바꿔 그림 (`CUT_AT`)
- 모니터 빛: 하늘색 작업 중 · 남색 대기 · 빨강 확인 필요(깜빡임) · 노랑 회의 중
- 그림: 배경(벽·창·바닥)·책상·모니터·의자·소파·회의 테이블·커피머신·정수기·화분·책장·엘리베이터·벽시계·펜던트 등·전광판·캐릭터 8명 모두 `cutaway/` 의 PixelLab 그림. 코드로 그리는 것은 시곗바늘, 모니터 옆면 상태 색 한 줄, 밤 어둠·불빛 번짐, 손 소품, 고양이, 말풍선뿐
- 캐릭터: `cast.png` 의 옆모습 앉아 타이핑(손만 1px 들썩) · 걷기(1px 출렁) 그림. 의자·소파에 앉으면 발이 바닥선 5px 위(`cutTop`), 서거나 걸으면 바닥 띠 가운데. 테이블 뒤·소파는 옆모습이라 둘씩 마주 보게 번갈아 앉힘. 뉴스 감시 은색 헤드폰·리스크 보라 헤드폰은 그림에 들어 있음. 카구라는 `muse/kagura-sitting` 시트 그대로 (다른 사람보다 조금 큼)
- 휴대폰 4줄 접기: 접는 자리 근처는 캐릭터·고양이·말풍선·모니터 빛을 자기 줄 쪽만 그려 두 줄에 겹쳐 보이지 않음 (`cutSeam`). 5~8번 책상은 휴대폰에서만 12px 띄움. 줄 앞뒤 빈칸은 사람·가구 없는 벽 그림(`bare`)에서 이어 붙여 벽·창이 끊기지 않음
- 손 소품(컵·계산기·물뿌리개 등)은 단면에서 보는 방향 기준 손에 그림
- 그림 바꾸기: 같은 크기·같은 칸 배치로 `cutaway/*.png` 를 덮어쓰면 됨. 가구 위치가 바뀌면 `CUT_F` 의 [x, y, 폭, 높이] 만 고침
- 기본 화면은 `index.html` 의 `OF_CUT` (탑다운 코드는 그대로 남아 있어 되돌리기도 한 줄)

## 캐릭터만 바꾸기

`characters/char_N.png` 를 같은 모양(128×96, 위 칸 배치)의 다른 그림으로 덮어쓰면 끝입니다. 코드는 안 바꿔도 됩니다. 칸 배치가 다른 그림이면 `index.html` 의 `ofChar` 에서 행·열 계산만 고치면 됩니다.

## 다시 굽기 (`tools/`)

pixel-agents 를 받아 두고 (예: `git clone --depth 1 https://github.com/pixel-agents-hq/pixel-agents pa`), 이 폴더에서:

```
node --no-warnings --import ./tools/reg.mjs tools/bake.mjs <pa 폴더> characters   # 캐릭터 9명 (tools/cast.json 의 옷·머리·색)
node tools/office.mjs <pa 폴더> .                                                     # 배경 + 모니터 (tools/layout.json 의 배치)
```

- `bake.mjs` 는 pixel-agents 의 캐릭터 렌더러(`core/src/characters/renderer.ts`)를 그대로 불러 시트를 만듭니다. Node 22.6 이상(타입스크립트 그대로 실행).
- 배치(`layout.json`)를 바꾸면 `index.html` 의 `OF_MAP`·`OF_SEAT`·`OF_PC`·`OF_MEET`·`OF_REST` 도 같이 맞춰야 합니다.
- 이 폴더는 자동 배포에서 "화면·문서만" 으로 보므로 바꿔도 봇이 재시작되지 않습니다. 봇 PC 주소(8765)는 `index.html` 만 내보내므로 그림은 GitHub Pages 주소에서 받습니다.

## 탑다운 1차 테스트 (`topdown/test/`, `?topdown=1` 에서만)

2026-12-17 PixelLab MCP 로 새로 생성 ([PixelLab 이용약관](https://pixellab.ai/termsofservice)). 다른 에셋 팩은 쓰지 않았다.

| 파일 | 만든 도구 | PixelLab id |
|---|---|---|
| `room.png`, `f01.png`~`f07.png` | `create_room` + 가구 분리 (방 1개, 가구 7조각) | room `7a57d7a2-550c-4f19-ad3c-ba7d64ea20b5` |
| `trader.png` 0~3행 (걷기 정면·뒤·오른쪽·왼쪽, 6프레임) | `create_character` v3 + `walking-6-frames` | character `757fc181-e2e6-4822-b003-ca6321232bc7` |
| `trader.png` 4~5행 (앉기 4방향, 왼쪽 타이핑) | `create_character_state` + v3 애니메이션 | character `0ad5a5d6-f2db-4625-9ca7-fe5a4a3a3fc8` |

점검: `topdown/test/index.html?check` 를 열어 탭 제목이 `OK` 이면 모든 경유지에 가구를 안 밟고 닿는다.

## 탑다운 샘플 화풍 미리보기 (`topdown/live/`, `?topdown=1` 에서만)

2026-12-17 PixelLab MCP 로 생성 ([PixelLab 이용약관](https://pixellab.ai/termsofservice)). 사용자가 준 샘플 이미지의 일부를 참조 이미지로 넣었다.

| 파일 | 만든 도구 | PixelLab id |
|---|---|---|
| `desk.png` | `create_image_pro` | image `0a10257e-ad73-43aa-a9d1-2f8ca0561609` |
| `trader.png` 0~3행 (걷기 정면·뒤·오른쪽·왼쪽, 6프레임, 칸 192px) | `create_image_pro` 정면 → `create_character` v3 → `walking-6-frames` | image `9e7a291a-7489-450d-a90f-4c6c3809cf1b`, character `62a61267-a27b-4773-aab9-1583ca9ab876` |
| `trader.png` 4행 (의자에 앉아 타이핑, 5프레임) | `create_image_pro` → `animate_image` | image `0522d1d2-0c53-4a3d-8fc8-6cd7bccc6317`, `bb5acea8-ae97-442b-8fc9-f923a0688285` |
| `chair.png` (빈 의자) | `edit_image_pro_flash` + 남은 신발 픽셀 지움 | image `0ce36caa-497c-4044-b3b1-2ad3c03144e2` |

## 탑다운 사무실 v2 (`topdown/v2/`, 기본 화면. 백업: `?cutaway=1` 단면, `?cutaway=0` 옛 탑다운)

2026-12-17 PixelLab MCP 로 생성 ([PixelLab 이용약관](https://pixellab.ai/termsofservice)). 사용자가 준 샘플 이미지의 일부를 참조 이미지로 넣었다. 위의 블록 슬롯(`topdown-slots.md`)과 `topdown/test/`·`topdown/live/` 는 이 v2 로 대체됐다.

캐릭터 시트 9장: 192px 칸 6×6, 발 위치 (96, 178). 행 0~3 걷기 6프레임(아래·위·오른쪽·왼쪽), 4행 책상 타이핑 5프레임, 5행 = 의자에 앉기 아래·위·오른쪽·왼쪽(`rotate_image`), 소파(`edit_image_pro_flash` 로 의자 지움), 서 있기. 트레이더·리서처의 오른쪽 앉기는 왼쪽을 뒤집은 것.

| 파일 | character (`create_character` v3 + `walking-6-frames`) | 타이핑 `animate_image` | 회전 `rotate_image` | 소파 `edit_image_pro_flash` |
|---|---|---|---|---|
| `analyst.png` | `da2fe42e` | `887f36c2` | `28919000` | `414e09e6` |
| `trader.png` | `62a61267` | `d45ae6a6` | `d393a4b4` | `26698b45` |
| `strategist.png` | `d6b3da88` | `5497879b` | `25908a0c` | `0184370a` |
| `fund.png` | `3ccb9757` | `3bec023a` | `dfa9bae7` | `9a065af8` |
| `risk.png` | `9c6fc946` | `61174b5f` | `a88518eb` | `929f3f6d` |
| `dealer.png` | `a2e829e9` | `7becf3a5` | `76ba182d` | `89bae62f` |
| `researcher.png` | `a2e51ad4` | `b0e56a2a` | `91fc08b6` | `e608d67e` |
| `pm.png` | `38af63f2` | `ee8d2ca4` | `babc9796` | `a315aefb` |
| `quant.png` | `0ea1f6ed` | `ece7661c` | `cfb68635` | `cceab80c` |

가구 (`create_image_pro`, 투명 여백 자름): `table` `a7fd2f98`, `sofa` `4287eefe`, `lowtable` `3c3e74a7`, `armchair` `00176d31` #0, `chart` `ae515827`, `board` `2a31a717` #1, `shelf` `7ce33f78`, `counter` `60bcc1d5`, `cooler` `291c8c95`, `plant` `ad636f80` #2, `desk` `0a10257e`. 빈 의자 `chair` `c3e0d2d5`, `chair-s/e/w` 는 그 회전 `922558fd`. 바닥·벽·러그·창틀·날씨는 `index.html` 코드로 그린다.

토론룸(`index.html` 의 `dbDraw`)도 이 v2 그림을 쓴다: 사무실 그림의 회의실(x 768~1232, y 0~352)을 잘라 같은 캐릭터·탁자·의자·화분·차트 액자로 그리고, 대화 목록 얼굴은 캐릭터 시트의 서 있기 칸이다.

### 창밖 스카이라인 (`topdown/v2/skyline-day.png`, `skyline-night.png`)

2026-12-17 PixelLab MCP `create_image_pro` 로 생성 ([PixelLab 이용약관](https://pixellab.ai/termsofservice)), 720×128, 각 25 generations (합 50). 생성 뒤 손본 것 없음. 앞서 쓰던 OpenGameArt CC0 실루엣은 이 두 장으로 대체해 뺐음.

| 파일 | PixelLab image id |
|---|---|
| `skyline-day.png` | `d6134240-b733-48eb-998e-1110db77581c` |
| `skyline-night.png` (낮 그림을 구도 참조로 씀) | `500a169b-950f-438b-a8c5-43aceb8885bb` |

새벽·노을 색과 흐림·비·눈은 `index.html` 의 `tdSky`·`tdWindow` 가 위에 얹음. 그림을 못 받으면 `ofSky` 자체 그림으로 나옴.

### 리스크매니저 새 캐릭터 (`topdown/v2/risk-rm.png`, 기본 화면)

2026-12-17 PixelLab MCP 로 생성, 55 generations. 사용자 원본 디자인(글로 된 설명), 기존 `risk.png` 를 화풍·자세 참조로 씀. 시트 규격은 위 v2 와 같음. 이전 시트로 돌아가기: `index.html` 의 `TD_CAST` 에서 `'risk-rm'` 을 `'risk'` 로 바꾸면 됨.

| 부분 | 만든 도구 | PixelLab id |
|---|---|---|
| 정면 그림 (후보 #3) | `create_image_pro` | image `39546c82` |
| 0~3행 걷기, 서 있기 | `create_character` v3 + `walking-6-frames` (0.82배로 줄여 다른 담당 키에 맞춤) | character `96486949` |
| 4행 타이핑 | `create_image_pro` #1 → `animate_image` (손이 사라진 2·3번 프레임은 0·1번으로 대체) | image `f6c849a6`, `0f41d815` |
| 5행 앉기 4방향 | `rotate_image` (오른쪽은 왼쪽을 뒤집음) | image `a0ad8cb3` |
| 5행 정면 앉기·소파 | 회전 정면을 `edit_image_pro_flash`(정면 그림 참조)로 얼굴·옷 맞춤 → 소파는 거기서 의자 지움 | image `a3c49b4b`, `981e8db5` |

### 트레이더 새 캐릭터 · 정면 소파 앉기 · 정면 휴게 가구 (`topdown/v2/`, 기본 화면)

2026-12-17 PixelLab MCP 로 생성, 130 generations (트레이더 52, 소파 앉기 48, 가구 30).

트레이더 `trader-owner.png`: 사용자가 준 사진을 생김새 참고로 PixelLab 에 업로드만 해서 만듦 (사진은 레포에 없음). 미장·국장 사무실과 토론룸이 같은 시트를 씀.
**이전 트레이더로 돌아가기:** `docs/dashboard/40-office-topdown.js` 의 `TD_CAST` 에서 `'trader-owner'` 를 `'trader'` 로 바꾸고 `py docs/dashboard/build.py` (`trader.png` 는 그대로 두었음. 그 시트의 소파 칸은 옛 그림).

| 부분 | 만든 도구 | PixelLab id |
|---|---|---|
| 정면 그림 (후보 #0) | `create_image_pro` (사진 + 기존 트레이더 서 있기 참조) | job `00170b56` |
| 0~3행 걷기, 서 있기 | `create_character` v3 + `walking-6-frames` (0.882배로 줄여 다른 담당 키에 맞춤) | character `162ea106` |
| 4행 타이핑 | `create_image_pro` #0 → `animate_image` (프레임 0·1·0·1·2) | job `a11f5dcc`, `ebf91ee0` |
| 5행 앉기 4방향 | 기존 의자 앉기 칸을 `edit_image_pro_flash`(정면 그림 참조) → `rotate_image` | job `5180c8ad`, `00e56c3e` |
| 5행 소파 | 위 정면 앉기에서 의자 지움 (`edit_image_pro_flash`) | job `27acc7ac` |

나머지 7명(애널리스트·전략가·퀀트·리스크·딜러·리서처·PM)의 5행 4열(소파): 각자 5행 0열(의자 정면 앉기)에서 `edit_image_pro_flash` seed 11 로 의자를 지움. 펀드매니저는 소파에 앉지 않아 그대로.

위 소파 칸은 2026-12-17 에 8명 모두 다시 만듦 (생성 0). 의자 앉기 칸은 `rotate_image` 가 얼굴·머리·옷을 지어내 다른 사람이 되므로, **머리·상체는 같은 시트의 서 있기 칸(5행 5열) 픽셀 그대로** 쓰고 다리만 소파 칸(딜러·리서처·PM 은 애널리스트 것)을 서 있기 바지·신발 색으로 칠해 붙임 (리스크는 자기 다리 색 그대로). 캐릭터를 바꾸면 소파 칸도 이 방식으로 만들 것.

`sofa.png`·`armchair.png`·`lowtable.png`: `create_image_pro` 정면 시점 (job `18734d76`, `e4a3b8a0` 후보 #3, `a7ab3d78` 후보 #0), 기존 캔버스 크기에 맞춰 넣음. 앉는 위치는 `tdOff`.

### 담당별 책상 소품 · 트레이더 모니터 3개 (`topdown/v2/desk-<담당>.png`, 기본 화면)

2026-12-17 PixelLab MCP 로 생성, 21 generations (소품 지우기 6, 소품 10, 모니터 5).
**되돌리기:** `docs/dashboard/40-office-topdown.js` 의 `TD_DESKS` 에서 그 책상 이름을 `'desk'` 로 바꾸고 `py docs/dashboard/build.py` (`desk.png` 는 그대로 두었음).

| 부분 | 만든 도구 | PixelLab id |
|---|---|---|
| 빈 책상 (기존 `desk.png` 에서 머그·서류·화분만 지움, 152×128 → 150 으로 자름) | `inpaint_image_pro_flash` | job `015659e0` |
| 소품 27종 (32px 후보 64개 중. 스타일 참조 `desk.png` 화분 부분, 묻어온 테두리 픽셀은 지우고 합성) | `create_1_direction_object` | object `cc476f16` |
| 트레이더 가운데 위 3번째 모니터 (책상 그림을 위로 26px 늘림) | `create_image_pro_flash` | job `54dc45b9` |

### 리서처 새 캐릭터 (`topdown/v2/agent-girl.png`, 기본 화면)

2026-12-18 PixelLab MCP 로 생성 ([PixelLab 이용약관](https://pixellab.ai/termsofservice)), 약 55 generations (눈 감은 후보 10 은 버림). 사용자 원본 디자인(글로 된 설명), 기존 `risk-rm.png` 의 서 있기 칸을 화풍 참조로 씀. 시트 규격은 위 v2 와 같고 0.92배로 줄여 다른 담당 키에 맞춤.
**이전 리서처로 돌아가기:** `docs/dashboard/40-office-topdown.js` 의 `TD_CAST` 에서 `'agent-girl'` 을 `'researcher'` 로 바꾸고 `py docs/dashboard/build.py` (`researcher.png` 는 그대로 둠).

| 부분 | 만든 도구 | PixelLab id |
|---|---|---|
| 정면 그림 (후보 #0, 눈 뜬 버전) | `create_image_pro` | job `c1cbcd05` |
| 팔 내린 정면 | `edit_image_pro_flash` | job `e79134df` |
| 0~3행 걷기 | `create_character` v3 + `walking-6-frames` | character `f5a93d6f` |
| 4행 타이핑 (뒷모습) | `create_image_pro` #0 → `animate_image` (5프레임) | job `8a21a08f`, `dba29c35` |
| 5행 의자 앞·옆, 소파 | `edit_image_pro_flash` → `rotate_image` (위는 타이핑 마지막 프레임), 소파는 의자 지움 | job `bd6a0a45`, `777e7cb9`, `1843cad8` |
| 5행 서 있기 | 브이 포즈 정면 그림 (후보 #0 그대로) | job `c1cbcd05` |

## 애널리스트 새 시트 (`topdown/v2/analyst-new.png`, 2026-12-20 기본값)

2026-12-20 나노바나나(제미나이) 시안 → 픽셀랩 v3 (키 97px 로 맞춤). 같은 192px 칸 6×6 시트. 기본 화면에서 쓴다. 예전 `analyst.png` 로 보려면 주소 뒤에 `?analyst=old`. 책상은 지운 앉기 그림, 타이핑은 `animate_image_pixminimax`. 오른쪽 앉기 손이 캔버스 끝에서 잘림(왼쪽은 오른쪽을 뒤집음).
