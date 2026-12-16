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
  - 파일은 가져오지 않았습니다. 창밖 건물은 `index.html` 의 `ofSky` 가 캔버스에 직접 그리는 자체 그림입니다.
  - 단면(옆모습) 사무실 샘플(`?cutaway=1`)도 pixtuoid 의 옆에서 본 사무실 구성을 참고했고, 파일은 가져오지 않았습니다. 벽·창·책상·소파 등은 `index.html` 의 `cutDraw` 가 사각형으로 직접 그립니다.
- **타임머신 카구라 앉기 프레임**: `muse/kagura-sitting` 브랜치(커밋 `43e539a`)의 시트를 그대로 가져와 `index.html` 의 `OF_KAGURA_SIT` 에 넣음. 단면 샘플에서만 씀 (기본 화면·토론룸은 기존 `OF_KAGURA_ART`)

## 파일

| 파일 | 내용 |
|---|---|
| `office.png` | 사무실 배경 336×224 (16px 타일 21×14). 벽·바닥·가구를 한 장으로 합침 |
| `pc_front_off.png`, `pc_front_on_1~3.png`, `pc_side.png` | 모니터 (원본 그대로). 일하는 담당의 앞 모니터만 켜짐 |
| `characters/char_0~8.png` | 담당 9명 시트 128×96 (순서는 `index.html` 의 `DESKS`: 스캐너, 진입, 청산, 타임머신, 예산, 리스크, 주문, 뉴스, 무한매수) |

캐릭터 시트 모양 (pixel-agents 와 같음): 16×32 칸, 3행 = 아래·위·오른쪽(왼쪽은 화면에서 뒤집음), 8열 = 걷기1·2·3, 타이핑1·2, 읽기1·2, 앉기.

## 단면 사무실 샘플 (`?cutaway=1`)

대시보드 주소 뒤에 `?cutaway=1` 을 붙이면 픽셀 오피스(미장·국장)가 옆에서 본 단면 사무실로 그려집니다. 없으면 지금 화면(탑다운) 그대로입니다.

- 위층 = 업무 공간 (담당 9명 책상 줄), 아래층 = 회의 공간 + 휴게 공간. 층 사이는 왼쪽 엘리베이터로 다님
- 화면 폭 520px 미만(휴대폰)이면 같은 장면을 4줄(업무 0~4 · 업무 5~8 · 회의 · 휴게)로 접어서 크게 보여 줌 (`CUT_FOLD`)
- 상태·동작 계산(`ofSet`·`ofLife`·회의 판단)은 탑다운과 같은 것을 그대로 쓰고, 목표 칸만 단면 자리로 바꿔 그림 (`CUT_AT`)
- 모니터 빛: 하늘색 작업 중 · 남색 대기 · 빨강 확인 필요(깜빡임) · 노랑 회의 중
- 캐릭터는 같은 시트의 옆모습 줄(타이핑·읽기·앉기)을 2배로 그림. 시트의 옆모습 앉기 프레임(무릎 굽힘)을 그대로 낮은 사무용 의자(등받이·팔걸이·가스 실린더·바퀴) 위에 앉힘. 정면 앉기 프레임은 소파에선 무릎이 방석에, 회의 테이블 뒤에선 어깨가 보이게 높이만 맞춤 (`sitDy`). 카구라는 `muse/kagura-sitting` 시트 그대로
- 휴대폰 4줄 접기: 접는 자리 근처는 캐릭터·고양이·말풍선·모니터 빛을 자기 줄 쪽만 그려 두 줄에 겹쳐 보이지 않음 (`cutSeam`). 5~8번 책상은 휴대폰에서만 12px 띄워 4번 책상 조각이 둘째 줄에 안 보이게 함
- 손 소품(컵·계산기·물뿌리개 등)은 단면에서 보는 방향 기준 손에 그림
- 가구: 책상(서랍 2칸·손잡이·다리·머그), 회의 테이블(앞판 칸·다리·서류·노트북), 소파(등쿠션 3개·단추·방석 칸·팔걸이·다리), 책장(몰딩·걸레받이·위 화분), 바닥 그림자를 사각형 몇 개로 그림
- 기본 화면으로 바꾸려면 `index.html` 의 `OF_CUT` 을 `true` 로 두면 됨 (탑다운 코드는 그대로 남아 있어 되돌리기도 한 줄)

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
