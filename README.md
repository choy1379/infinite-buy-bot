# TECL 무한매수법 봇 (토스증권 Open API)

라오어 무한매수법(V3.0식 **20분할**)으로 TECL을 매일 자동 분할매수/매도하고,
주문·체결·사이클 완료를 **디스코드**와 **카카오톡(나에게 보내기)** 으로 알려주는 봇입니다.

- 파이썬 3.11+ 표준 라이브러리만 사용 (`pip install` 필요 없음)
- 토스증권 Open API (`https://openapi.tossinvest.com`) — LOC = `LIMIT` + `timeInForce: CLS`
- 기본값은 **모의 실행(dry_run)**: 실제 주문 없이 계획만 알림. 확인 후 직접 켜야 실거래

> ⚠️ 투자 판단과 결과의 책임은 본인에게 있습니다. 3배 레버리지 ETF는 손실도 큽니다.
> 처음 며칠은 모의 실행으로 계획을 보고, 실거래 전환 후에도 토스증권 앱에서 주문을 꼭 확인하세요.

---

## 하루 흐름

| 시각(한국) | 하는 일 |
|---|---|
| 정규장 시작 +15분 (서머타임 22:45 / 해제 23:45) | 보유·평단·현재가로 T값/별% 계산 → LOC·지정가 주문 → **주문 알림** |
| 정규장 마감 +20분 (서머타임 05:20 / 해제 06:20) | 주문별 체결 확인 → 평단·T 갱신 → **체결 알림** (전량 매도 시 **사이클 완료 알림**) |

장 시간·휴장일·서머타임은 토스증권 장 운영 API(`/api/v1/market-calendar/US`)로 판단합니다.
새벽 알림이 싫으면 `report_not_before_kst = "07:30"` 처럼 설정하세요.

## 매매 규칙 (기본값)

| 항목 | 규칙 |
|---|---|
| 1회 매수금 | 원금 ÷ 20 |
| T값 | (보유수량 × 평단) ÷ 1회 매수금, 소수 둘째 자리 올림 |
| 별% | `15 − 1.5 × T` (= 목표% × (1 − 2T/20)) |
| 별지점 | 평단 × (1 + 별%) |
| 첫 매수 (보유 0주) | 1회 매수금 전부, 현재가 +12% LOC (사실상 종가 매수) |
| 전반전 (T < 10) | 절반 **평단 LOC** + 절반 **별지점−0.01 LOC** |
| 후반전 (10 ≤ T < 19) | 전부 **별지점−0.01 LOC** |
| 소진 (T ≥ 19) | 매수 중단, 매도 주문만 유지 + 알림 (리버스모드는 직접 판단) |
| 매도 | 보유 ¼ **별지점 LOC** (쿼터매도) + ¾ **평단 +15% 지정가** |
| 사이클 종료 | 전량 매도되면 손익 정산 후 다음 정규장부터 새 사이클 |

- 매수가는 항상 쿼터매도가보다 0.01 낮아서 같은 날 LOC 매수·매도가 동시에 체결되지 않습니다.
- T값은 봇이 따로 세지 않고 **실제 잔고(수량×평단)에서 매일 다시 계산**합니다. 그래서 봇을 껐다 켜도,
  이미 TECL을 들고 있어도 그 상태에서 이어서 진행합니다.
- **TECL 전용 공식은 따로 없어서 TQQQ V3.0 값(목표 15%, 15−1.5T)을 기본으로 씁니다.**
  더 공격적으로(SOXL식) 하려면 `target_pct = 20` → 별% `20 − 2T`. `star_base_pct`, `star_slope`로 직접 지정도 가능합니다.
- 선택 기능: `extra_buy_levels` (하락 시 1주씩 추가 LOC 매수), `compound` (수익 재투자).
- 1회 매수금은 사이클을 시작할 때 정해집니다. `capital_usd` 를 바꾸면 **다음 사이클부터** 적용돼요.

## 준비물

1. **Python 3.11 이상** — https://www.python.org/downloads/ (Windows는 설치 시 "Add to PATH" 체크)
2. **토스증권 Open API 키** — [토스증권 Open API](https://corp.tossinvest.com/ko/open-api) 신청 후
   [개발자센터](https://developers.tossinvest.com)에서 Client ID / Client Secret 발급
   (종합매매 계좌 필요. 메뉴 이름은 바뀔 수 있어요)
   - ⚠️ **API 키에 허용 IP를 등록해야 합니다.** 봇을 돌릴 PC의 인터넷 IP(브라우저에서 "내 IP" 검색)를
     개발자센터의 키 설정에 추가하세요. 등록 안 된 PC에서는 `403`으로 막힙니다.
3. **알림 채널** (둘 중 하나 이상)
   - 디스코드: 서버 설정 → 연동 → 웹후크 → 새 웹후크 → 채널 선택 → **웹후크 URL 복사**
   - 카카오톡: 아래 [카카오톡 설정](#카카오톡-설정) 참고

## Windows 빠른 설치 (더블클릭)

1. Python 3.11+ 설치 (설치 화면에서 **Add python.exe to PATH** 체크)
2. 이 폴더를 내려받기 (아래 둘 중 하나)
   - Git: `git clone https://github.com/choy1379/infinite-buy-bot.git`
   - 또는 https://github.com/choy1379/infinite-buy-bot → Code → **Download ZIP** → 압축 풀기
3. `infinite-buy-bot` 폴더에서

| 파일 | 하는 일 |
|---|---|
| `setup.cmd` | 파이썬 확인 → `config.toml` 생성 → 자체 테스트 → 메모장으로 설정 열기 |
| `kakao-login.cmd` | (카톡 쓸 때) 카카오 토큰 발급 |
| `check.cmd` | 알림 테스트 + 상태 + 다음 장 주문 미리보기 |
| `start.cmd` / `stop.cmd` | 봇을 백그라운드로 시작 / 중지 (로그: `state\bot.log`) |
| `autostart-on.cmd` / `autostart-off.cmd` | 윈도우 로그인 시 자동 시작 켜기 / 끄기 |

## 설치 · 설정

```bash
cd infinite-buy-bot
copy config.example.toml config.toml     # Windows   (mac/linux: cp config.example.toml config.toml)
```

`config.toml` 에서 최소한 아래를 채웁니다.

```toml
[toss]
client_id = "c_..."
client_secret = "s_..."

[strategy]
capital_usd = 10000        # 이번 사이클 원금(달러) → 1회 매수금 $500

[notify.discord]
webhook_url = "https://discord.com/api/webhooks/..."
```

비밀값을 파일에 두기 싫으면 비워두고 환경변수 `TOSS_CLIENT_ID`, `TOSS_CLIENT_SECRET`,
`DISCORD_WEBHOOK_URL`, `KAKAO_REST_API_KEY` 로 넣어도 됩니다. `config.toml` 과 `state/` 는 git에 올라가지 않습니다.

## 처음 실행 순서

```bash
python -m laoer notify-test   # 1. 디스코드/카톡에 테스트 메시지가 오는지
python -m laoer status        # 2. 계좌·보유·T값·다음 장 시간이 맞는지
python -m laoer plan          # 3. 다음 정규장에 낼 주문 미리보기 (아무것도 안 바뀜)
python -m laoer run           # 4. 상시 실행 (dry_run = true 상태로 며칠 지켜보기)
```

계획이 기대대로면 `config.toml` 에서 `dry_run = false` 로 바꾸고 `run` 을 다시 시작하세요.

### 알림 전용 모드 (주문은 내가 직접)

봇이 주문하지 않고 **"오늘 넣을 주문"만 알려주게** 하려면 `config.toml` 에서

```toml
[run]
mode = "alert"
order_offset_minutes = -60   # 선택: 정규장 1시간 전에 미리 알림 받기
```

- 매일 계산된 주문(평단LOC·별LOC·쿼터LOC·목표지정가, 가격·수량)을 알림으로 받고 토스 앱에서 직접 넣습니다.
- 직접 넣은 미체결 주문이 있어도 건너뛰지 않습니다.
- 마감 후에는 장 전/후 **잔고를 비교**해서 보유 수량·평단·T 변화를 알려주고, 보유가 0주가 되면 사이클 완료를 알려줍니다.
  (직접 넣은 주문의 체결가는 봇이 모르니 실현손익은 토스 앱에서 확인)
- 매매 기능은 그대로라서 나중에 `mode = "trade"` 로 바꾸면 자동매매로 돌아갑니다.

| 명령 | 설명 |
|---|---|
| `run` | 상시 실행. 매 정규장 주문(알림 모드면 주문 안내) → 마감 후 결과 알림 |
| `plan` | 다음 정규장 주문 미리보기 (주문/상태 변경 없음) |
| `order [--force]` | 지금 바로 오늘 주문 (`--force`: 봇이 낸 주문을 취소하고 다시 냄) |
| `report [--date YYYY-MM-DD]` | 체결 결과를 지금 확인해 알림 |
| `status [--notify]` | 보유·T값·사이클 상태 (`--notify`면 알림으로도) |
| `dashboard` | 모니터링 페이지 데이터를 지금 갱신 |
| `live` | 실시간 호가 페이지만 띄움 (`run` 은 자동으로 같이 띄움) |
| `market` | '시장' 탭 선물 시세가 받아지는지 확인 (설정 없이 됨) |
| `realized [--days N] [--raw]` | 봇 밖(토스 앱 등)에서 판 종목의 실현 손익을 기록하고 보여줌 (`--raw`는 종료된 주문을 그대로 나열). 이미 다 판 종목의 평단은 최근 1년 매수 체결로 계산합니다 |
| `tax` | 올해 해외주식 양도소득세 대략치 (올해 체결을 선입선출·매수/매도일 환율로 계산, 공제 250만원, 22%). 대시보드 잠금 칸에도 나옵니다. 신고용이 아니라 감 잡는 용도 |
| `notify-test` | 알림 테스트 |
| `notify "문구" [--level warn]` | 설정된 알림 채널(디스코드·카톡)로 문구를 보냄 (예: 승인 필요). 봇 알림과 구분되게 보낸 이름이 "Claude"(프로필 사진은 `assets/claude-avatar.png`), 제목 머리말이 `[Claude]` 로 붙음. 웹훅 주소는 출력하지 않음 |
| `kakao-login` | 카카오 토큰 발급 |

## 상시 실행

봇은 미국 장 시간(한국 밤~새벽)에 주문하므로 **그 시간에 컴퓨터가 켜져 있어야** 합니다.

- **Windows**: 터미널에서 `python -m laoer run` 을 켜두거나, 작업 스케줄러에
  "로그온할 때 / 프로그램: `python`, 인수: `-m laoer run`, 시작 위치: `...\infinite-buy-bot`" 로 등록.
  절전 모드에 들어가지 않게 전원 설정을 바꿔 두세요.
- **상시 서버 (라즈베리파이·클라우드 VM)**: `nohup python3 -m laoer run &` 또는 systemd 서비스.

봇이 꺼져 있다가 켜져도 괜찮습니다. 이미 낸 날은 다시 내지 않고(상태 파일 + `clientOrderId` 멱등 키),
마감 20분 전이 지나서 켜졌다면 그날은 건너뛰었다고 알려줍니다.

### 절전·잠금·재시작

| 동작 | 봇 |
|---|---|
| 잠금(`Ctrl+Alt+Del` → 잠금) / 화면 꺼짐 | ✅ 계속 동작 |
| 절전 | ❌ 멈춤 (절전은 끄세요, 아래 참고) |
| 로그아웃 / 시스템 종료 | ❌ 멈춤 (다시 로그인하면 `autostart-on.cmd` 로 자동 시작) |

- 전원 옵션의 "컴퓨터를 절전 모드로 설정"은 **해당 없음**으로 두세요 (`powercfg /change standby-timeout-ac 0`).
- Windows 업데이트가 밤에 재시작하지 않게 **설정 → Windows 업데이트 → 고급 옵션 → 사용 시간**을 밤 시간으로 지정하세요.
- 이미 넣은 주문은 토스 서버에 있으니 PC가 꺼져도 체결은 됩니다. 꺼져 있던 동안의 체결 알림은 다음에 켜질 때 보냅니다.

## 다른 PC로 옮기기

봇의 기억은 전부 `config.toml`(설정·키)과 `state\` 폴더(사이클 기록·오늘 주문 기록·토큰)에 있습니다.
이 둘만 옮기면 그대로 이어서 돕니다.

1. 기존 PC에서 `stop.cmd` (그리고 쓰고 있었다면 `autostart-off.cmd`)
2. 새 PC에서 `git clone https://github.com/choy1379/infinite-buy-bot.git`
3. 기존 PC의 **`config.toml` 과 `state` 폴더**를 새 폴더에 복사
4. 새 PC의 IP를 토스 개발자센터 허용 IP에 추가
5. `check.cmd` 로 상태가 전과 같은지 확인 → `start.cmd` (필요하면 `autostart-on.cmd`)

⚠️ **봇은 한 대에서만 돌리세요.** 두 PC에서 동시에 `start.cmd` 를 켜면 서로의 기록을 몰라서 **같은 주문을 두 번** 넣습니다.
다른 PC에서는 `check.cmd`·`plan`·`dashboard` 처럼 조회만 하는 명령까지만 쓰세요
(토스 토큰이 재발급되지만 실행 중인 봇이 알아서 다시 받습니다).

`config.toml` 에는 키와 토큰이 들어 있으니 USB·나에게 보내기처럼 나만 보는 경로로 옮기고, 깃·채팅에는 올리지 마세요.

## 문제 해결

| 증상 | 원인 / 해결 |
|---|---|
| `토스증권 API 오류: [403 ...]` | 이 PC의 IP가 토스 API 키 허용 IP에 없음 → 개발자센터에서 IP 추가. 집 인터넷은 공유기 재부팅 등으로 **IP가 바뀔 수 있으니** 갑자기 403이 나면 먼저 확인 |
| `알림 채널이 설정되지 않았습니다` | `config.toml` 에 디스코드 웹후크/카카오 키가 비어 있음 |
| `1회 매수금이 현재가보다 작아 …` | `capital_usd ÷ splits` 가 1주 값보다 작음 → 원금을 올리거나 분할 수를 줄이기 |
| `오늘 주문 건너뜀 · 미체결 주문이 있어…` | 같은 종목에 수동 주문이 걸려 있음 → 정리 후 `python -m laoer order --force` |
| 모니터링 페이지 "소식 없음" | 8시간 넘게 갱신 없음 → 봇 PC가 꺼졌거나 절전 중 |
| 원금을 바꿨는데 1회 매수금이 그대로 | 1회 매수금은 사이클 시작 때 고정 → `stop.cmd` → `state\state.json` 삭제 → 원금 변경 → `start.cmd` (보유분은 이어받음) |

## 모니터링 페이지

폰에서도 보는 페이지: **https://choy1379.github.io/infinite-buy-bot/**

- 이 저장소는 **공개**라서 (그래야 무료로 GitHub Pages를 쓸 수 있음) 두 단계로 보여줍니다.
  - 누구나: T값, 평가손익(%), 사이클, 다음 주문 시각, 날짜별 주문의 체결 여부, 완료 사이클 수익률(%)
  - **비밀번호 입력 시**: 보유 수량·평단·현재가·평가금액·매수가능금액·원금, 주문 가격/수량/체결가, 실현손익($)
- 금액 정보는 봇이 비밀번호로 **암호화해서** 올리고, 페이지가 브라우저 안에서 풉니다. 비밀번호는 어디로도 전송되지 않아요.
  ("이 기기에서 기억"을 체크하면 그 브라우저에만 저장)
- 날짜별 주문은 **달력**(월~금)으로 보이고, 칸마다 그날의 **일간 수익률**과 체결된 매수/매도가 표시돼요. 날짜를 누르면 그날 주문 상세가 아래에 나와요.
  일간 수익률 = 그날 손익 ÷ (전일 종가 기준 평가금 + 그날 매수금). 잠금을 풀면 일간 손익($)과 월간 합계도 보여요.
- **다음 주문 계획**: 봇이 아직 주문을 안 낸 다음 정규장에 낼 주문(평단/별 LOC, 쿼터매도, 목표가)과 별%·별지점. 가격·수량은 잠금 해제 시. 첫 매수 한도가는 예상치(주문 직전 현재가로 다시 계산).
- 잠금 해제하면 **계좌 전체** 칸에 봇 종목 외 보유 종목까지 로고와 함께 수량·평가금액·손익률·오늘 등락, 통화별 합계가 나와요. 로고는 공개 로고 이미지(미국: financialmodelingprep, 한국: alphasquare)를 쓰고 없으면 글자로 보여요.
- 이 칸과 매수가능 현금은 **실시간**이에요. 비밀번호를 푼 동안 페이지가 봇 PC의 `/api/account`(터널 주소 포함)를 30초마다 불러와요. 응답은 대시보드 비밀번호로 암호화돼 있어서 터널 주소가 새도 비밀번호 없이는 못 읽고, 봇 PC는 여러 기기가 봐도 토스를 30초에 한 번만 불러요(`holdings` 1회 + 매수가능 1회). 연결이 끊기면 '연결 끊김 · 마지막 시각'으로 바뀌고 올려둔 데이터는 그대로 보여요.
- 날짜를 누르면(잠금 해제 시) **일간 수익률이 어디서 나왔는지** 보여줘요: 전일 종가→종가 변동, 보유분 가격 변동, 매수·매도 몫, 평단 대비 수익률, 환율과 원화 손익(어림). 일간 수익률은 달러 기준이고 환율은 반영하지 않아요. 환율은 야후 시세를 봇이 종가 기록 때 함께 남겨요.
- 데이터가 아직 없을 때 화면을 미리 보려면 주소 끝에 **`?demo=1`** (가짜 모의 매매 데이터).
- 봇이 주문·체결 리포트·오류 때, 계좌 전체가 바뀌면 5분마다(`account_minutes`), 그리고 3시간마다 `tecl-data` 브랜치의 `dashboard.json` 을 갱신합니다. 이 브랜치는 매번 커밋 하나로 덮어써서 기록이 쌓이지 않습니다.

설정:
1. GitHub → 오른쪽 위 프로필 → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**
   - Repository access: **Only select repositories → infinite-buy-bot**
   - Permissions → Repository permissions → **Contents: Read and write**
2. `config.toml` 의 `[dashboard]` 에 토큰과 비밀번호(8자 이상) 입력
3. `python -m laoer dashboard` 로 한 번 올려보고 페이지 확인 → `stop.cmd` / `start.cmd` 로 봇 재시작



### 실현 손익 기록 (봇 밖에서 판 종목)

토스 앱 등 **봇 밖에서 판 종목**의 손익은 잠금 해제 후 **실현 손익 기록** 칸에 남아요 (매도일, 수량, 매도가, 평단, 손익 달러·원화, 합계).

- 토스 Open API 에는 '실현 손익'이 따로 없어서, 종료된 주문 목록(`GET /orders?status=CLOSED`)의 체결 수량·평균가·수수료·세금과 보유 종목의 평균 매수가로 직접 계산해요: `(매도가 − 평단) × 수량 − 수수료 − 세금`.
- 원화는 그 손익에 **체결 시각의 토스 환율**(`GET /exchange-rate`)을 곱한 값이에요. 토스 앱이 보여주는 원화 손익은 산 때의 환율까지 반영해서 조금 다를 수 있어요.
- 대시보드를 올릴 때마다 최근 14일의 새 매도를 `state/realized.json` 에 기록해요. 한 번 기록한 건 그대로 두고, 종목을 다 팔아도 마지막 평단을 보관해요. 봇 종목(TECL)은 사이클 이력이 따로 있어 빼요.
- `python -m laoer realized` 로 지금 바로 기록·확인하고, `--raw` 로 토스가 주는 종료 주문 목록을 그대로 볼 수 있어요.

### 실시간 호가 (봇 PC에서)

GitHub 페이지는 봇이 몇 시간마다 올리는 파일만 볼 수 있어서 실시간 호가는 봇 PC가 직접 띄웁니다.

- 봇(`start.cmd`)이 돌면 이 PC에서 **http://localhost:8765/** 가 열립니다. 위 모니터링 페이지와 같은 화면에 **실시간 호가**(1초마다 갱신, 매도·매수 10단계)가 더해져요.
- 같은 와이파이의 폰에서는 **http://<봇 PC의 IP>:8765/** (PC IP는 `ipconfig` 의 IPv4 주소). 처음에 Windows 방화벽 창이 뜨면 **개인 네트워크** 허용.
- 호가는 화면을 보고 있을 때만, 여러 기기가 봐도 초당 1번만 토스에서 가져옵니다 (시세 API 한도 초당 15회).
- **봇 PC에서는 GitHub 페이지(https://choy1379.github.io/infinite-buy-bot/)에도 호가가 떠요.** 페이지가 이 PC의 `http://localhost:8765` 에 물어보기 때문이에요. 처음에 브라우저가 "이 기기의 다른 앱 및 서비스에 액세스" 같은 권한을 물으면 **허용**.
  다른 기기(폰)에서는 GitHub 페이지가 집 PC에 닿을 수 없어서(https 페이지는 공유기 안의 http 주소를 못 부름) 위의 PC IP 주소로 여세요.
  https 터널 주소가 있다면 `https://choy1379.github.io/infinite-buy-bot/?live=https://터널주소` 로 한 번 열면 그 브라우저에 기억돼요 (`?live=off` 로 해제).
- **밖(폰 LTE·회사)에서도 보려면 Cloudflare 무료 터널**: 봇 PC에 `winget install Cloudflare.cloudflared` 로 설치하고 `config.toml` 의 `[live]` 에 `tunnel = true` 후 봇 재시작. 계정·도메인·카드 없이 무료(Cloudflare quick tunnel)이고, 봇이 `https://xxxx.trycloudflare.com` 주소를 받아 대시보드 **잠금 칸**에 올려요. GitHub 페이지에서 비밀번호로 잠금 해제하면 그 주소로 호가·시세가 떠요. 주소는 봇을 켤 때마다 바뀌지만 페이지가 알아서 따라가요. 무료 임시 터널이라 가끔 끊길 수 있고(봇이 다시 켬), 주소를 아는 사람은 공개 시세만 볼 수 있어요.
- **주소를 고정하려면 Tailscale Funnel (권장)**: 봇 PC에 `winget install Tailscale.Tailscale` 설치·로그인, Tailscale 관리 화면에서 Funnel 허용 후 `tailscale funnel --bg 8765` 를 한 번 실행(설정이 Tailscale 쪽에 남아 재부팅해도 유지). `tailscale funnel status` 에 나온 `https://<PC이름>.<tailnet>.ts.net` 을 `config.toml` 의 `[live]` `public_url` 에 적고 봇 재시작. 그러면 cloudflared 는 안 켜고 이 주소를 잠금 칸에 올려요. 주소가 안 바뀌니 페이지가 새 주소를 기다릴 일이 없어요.
- 봇 없이 페이지만 띄우려면 `python -m laoer live`. 끄려면 `config.toml` 에 `[live]` `port = 0`.
- 공개 시세와 이미 공개된 `dashboard.json` 만 내보내고 계좌 정보는 다루지 않아요.

### 시장 탭

페이지 위 **시장** 탭 (`#market` 으로 바로 열기, `?demo=1#market` 은 가짜 시세).

- **선물·환율 시세**: 코스피200 선물(18시~06시는 야간선물), WTI 원유, S&P500·나스닥100 E-mini, 원/달러·원/엔(100엔) 환율. 네이버·야후 공개 시세를 봇 PC가 10초마다 대신 받아오므로(브라우저가 직접 못 부름) 호가처럼 **봇 PC에서 열었을 때만** 보여요. 코스피200 야간선물은 네이버에 없어서 18시~06시엔 prober.kr 1분봉의 마지막 종가를 쓰고(변동은 주간 종가 대비), 받지 못하면 "주간 종가"로 표시해요. prober는 곧 닫을 예정이라 그때부터는 주간 종가만 보여요. 비공식 주소라 바뀔 수 있어서, 안 뜨면 봇 PC에서 `python -m laoer market` 으로 확인하세요.
- **미국 주식 히트맵**: TradingView 위젯이라 어디서나 보여요. 위쪽 메뉴로 S&P500·나스닥100 등을 바꿀 수 있어요.

카톡 알림은 내 카카오톡 **'나와의 채팅'** 으로 옵니다.

1. [Kakao Developers](https://developers.kakao.com) → 내 애플리케이션 → 애플리케이션 추가
2. **앱 키 → REST API 키** 를 `config.toml` 의 `[notify.kakao] rest_api_key` 에 입력
3. **카카오 로그인** 활성화, **Redirect URI** 에 `https://localhost` 등록 (config 의 `redirect_uri` 와 같게)
4. **동의항목** 에서 "카카오톡 메시지 전송(talk_message)" 을 사용으로 설정
5. **플랫폼 → Web 사이트 도메인** 에 `https://tossinvest.com` 등록 (메시지 버튼 링크용)
6. `python -m laoer kakao-login` 실행 → 출력된 주소를 브라우저로 열어 동의 →
   `https://localhost/?code=...` 로 이동하면(페이지가 안 떠도 정상) **주소창 URL 전체를 붙여넣기**

토큰은 `state/kakao_token.json` 에 저장되고 자동 갱신됩니다. 오래(약 2달) 안 쓰다 만료되면 `kakao-login` 을 다시 하세요.
카톡 텍스트 메시지는 200자 제한이 있어서 긴 알림은 `(1/2)`, `(2/2)` 로 나눠서 보냅니다.

## 알림 예시

```
📝 TECL 주문 · 10/07 · 전반전 T7.50
보유 37주 · 평단 $101.23 · 현재가 $98.40 (-2.80%)
T 7.50/20 · 별% +3.75% · 별지점 $105.03 · 1회 $500.00
매수 평단LOC 2주 @ $101.23 ✅
매수 별LOC 2주 @ $105.02 ✅
매도 쿼터LOC 9주 @ $105.03 ✅
매도 목표지정가 28주 @ $116.42 ✅
매수가능 $6,250.11
```

```
📊 TECL 체결 결과 · 10/07
✅ 매수 평단LOC 2/2주 @ $99.10
✅ 매수 별LOC 2/2주 @ $99.10
▫️ 매도 쿼터LOC 미체결
▫️ 매도 목표지정가 미체결
보유 41주 · 평단 $101.02 · 현재가 $99.10
평가손익 -1.90% · T 8.29/20
사이클 #1 · 9거래일째
```

```
🎉 TECL 사이클 #1 완료
매수 $5,512.40 · 매도 $6,190.25 · 비용 $6.20
실현손익 $671.65 (원금 대비 +6.72%)
```

## 미장 단타 (선택)

TECL 봇 옆에서 **따로 도는** 미국 주식 단타 봇입니다 (`python -m laoer daytrade`). day-trader-skill 규칙(시가 범위 돌파)으로
후보를 찾고, 토스증권으로 주문하며, Claude 가 진입 판단·하루 복기·주간 자기조정을 돕습니다.
TECL 봇과 프로세스·상태 파일·주문 ID(`dt-` 접두사)가 모두 분리돼 있어 서로 영향을 주지 않습니다.

- **설정**: `config.example.toml` 의 `[daytrade]`, `[daytrade.ai]` 를 `config.toml` 에 복사해 채웁니다.
  기본값은 `enabled = false`, `dry_run = true` (꺼짐 + 주문 없는 모의) 입니다.
- **AI(선택)**: `pip install anthropic` 후 `ant auth login` 또는 환경변수 `ANTHROPIC_API_KEY` (또는 `[daytrade.ai] api_key`).
  없으면 AI 는 꺼지고 스킬 규칙만으로 돕니다.
- **명령**
  - `start.cmd`: TECL 봇을 켠 **뒤**, `[daytrade] enabled = true` 일 때만 `start-daytrade.cmd` 도 부릅니다
    (단타 쪽 실패는 무시 — TECL 시작에는 영향 없음). 그래서 자동 시작(`autostart-on.cmd`)도 단타를 같이 켭니다.
    `stop.cmd` 는 TECL 봇만 멈춥니다.
  - `start-daytrade.cmd` / `stop-daytrade.cmd`: 단타만 시작/중지 (`state\daytrade.pid`, 로그 `state\daytrade.log`).
    `stop-daytrade.cmd` 는 단타 포지션이나 확인 중인 매수 주문이 남아 있으면 **경고를 띄우고** 멈춥니다
    (멈춘 동안은 손절 감시가 없습니다 — 토스 앱으로 확인하거나 다시 켜세요).
  - `python -m laoer daytrade --once`: 시작 정리 + 한 번 확인 + 상태 출력 후 종료 (모의 리허설용, `dry_run = true` 일 때만)
  - `python -m laoer daytrade --status`: 상태만 보기
  - `python -m laoer daytrade --revert`: 규칙 설정(stop·target·min_volume_x)을 바꾸기 전 값 보기. 단타가 시작할 때 config.toml 값이
    지난번과 다르면 직전 값을 장부에 기록해 두므로, 그 값을 config.toml 에 다시 넣으면 되돌아갑니다 (파일은 자동으로 안 고침)
- **거래량 조건 `min_volume_x`** (기본 예시 `1.5`): 돌파 봉 거래량이 개장 범위 봉 평균의 1.5배 이상일 때만 진입
  (스킬 `entry.py check --min-volume-x`). `0` 은 거래량을 안 봄, `2` 는 더 엄격. 고를 수 있는 값은 0·1.5·2 뿐입니다.
  - 토요일 주간 제안이 journal 거래 + 건너뛴 후보 '샀다면' 기록으로 거래량 배수 구간(<1.5·1.5–2·≥2배)별 표본·승률·평균 R·총 R 을 내고
    후보 0·1.5·2 를 비교합니다. 거래량에 걸려 탈락한 후보도 배수(volX)와 함께 '샀다면'으로 남아 같은 기준으로 비교됩니다.
    비교에 걸린 구간 중 하나라도 표본이 30건 미만이면 **데이터 부족**으로 바꾸지 않고, 모든 구간 표본이 차고 평균 R 이
    0.02R 이상 나을 때만 수정안으로 제안합니다 (한 번에 변수 하나). **자동 적용은 하지 않습니다** — 채택은 config.toml 에서 직접.
  - 위험 한도·손절가·목표가·수량 계산은 자동 조정 대상이 아닙니다.
  - 대시보드 단타 탭 '거래량 기준' 카드에 지금 기준과 구간별 성과가 R 로만 나옵니다 (금액·수량 없음).
- `[daytrade]` 설정에 오타가 있어도 TECL 봇은 그대로 뜹니다 (`daytrade` 명령만 설정 오류로 멈춤).
- 모의/실거래를 바꿔 켤 때, 다른 쪽 상태에 포지션·확인 중인 주문이 남아 있으면 단타는 **시작을 거부**하고 알림을 보냅니다.
- 손익은 수수료를 뺀 값입니다: 실거래는 토스 체결 내역의 수수료+세금, 모의는 `paper_fee_pct`(한쪽 %, 기본 0.1).
- **실거래**: `dry_run = false` 로 바꿔야 실제 주문이 나가며, 며칠 모의로 돌려 본 뒤 **직접 판단**해서 켜세요.
  단타는 원금 손실이 날 수 있고, 위험 한도(`max_loss_per_trade` 등)는 자기조정 대상이 아닙니다.

## 국장 단타 (선택, 기본은 모의)

미장 단타와 **다른 프로세스**로 도는 한국 주식 단타 봇입니다 (`python -m laoer krtrade`). 규칙은
[day-trader-skill-kr](https://github.com/sinkytiger/day-trader-skill-kr) (`vendor/day-trader-skill-kr`, MIT, 원본 그대로)를 따릅니다:
스킬의 `today.py` 가 시가 범위 돌파 스캔 → 진입 확인 → 청산 계획(호가 단위, ±30% 가격제한, 수수료·매도세 뺀 손익비) → 수량 →
위험 점검(09:15~14:50 진입, 투자경고·VI·거래정지 차단) → 타임머신을 돌리고, 봇은 PASS 후보만 DART 공시 확인 → 위험 점검 다시 →
**봇 안에서 모의 체결**합니다. 손절·목표가·15:15 정리를 5초마다 봅니다.

- **주문**: 기본(`[krtrade] live_orders = false`)은 모의 체결입니다. `true` 로 하면 코스닥150 갭 따라가기만 토스 원화 계좌로 실제 주문을 냅니다.
- **설정**: `config.example.toml` 의 `[krtrade]`, `[krtrade.skill]` 을 `config.toml` 에 복사. DART 키가 없으면 공시를 확인할 수 없어 진입하지 않습니다.
- **따로 도는 것**: `state\krtrade.pid`, 로그 `state\krtrade.log`, 상태·journal `state\krtrade\`, 주문 번호 `KR-...`. 미장 단타가 죽어도 국장 손절 감시는 계속되고 반대도 같습니다.
- **켜기/끄기**: `start-krtrade.cmd` / `stop-krtrade.cmd`. `start.cmd` 는 `[krtrade] enabled = true` 일 때만 같이 켭니다.
  자동 배포는 재시작 뒤 미장·국장 단타를 따로 확인하고, PC 밖 감시(alive.json)도 시장별로 알립니다.
- **주간 점검**: 토요일에 최근 2주 종목으로 스킬 실험실(lab)을 돌려 `state\krtrade\proposals.jsonl` 과 알림으로 **제안만** 합니다. 설정은 바꾸지 않습니다.
- 대시보드에는 `krtradeLog` 로 따로 올라갑니다 (금액·수량·가격 없음, 화면용 공개 journal 최근 200줄 `journal` 과 마지막 후보 훑기 시각 `lastScan` 포함). 단타 탭의 국장 탭은 미장 탭과 같은 카드 순서(트레이딩룸·토론룸·기록·보유·감시 현황·최근 거래·일일 복기·거래량 기준·건너뛴 후보·거래 기록 분석)로 이 값만 그립니다. 국장에 없는 기록(종목별 감시 표·거래량 기준·'샀다면' 다시 계산)은 "국장은 아직 이 기록이 없어요" 안내만 둡니다.

## 안전장치

- `dry_run = true` 기본값 — 직접 꺼야 실거래
- 같은 종목에 **미체결 수동 주문이 있으면 그날 봇 주문을 건너뛰고** 알림 (`skip_if_open_orders`)
- 매수 총액은 **매수가능금액**과 **사이클 잔여예산** 이하로 자동 축소, 매도 수량은 **매도가능수량** 이하
- 모든 주문에 `clientOrderId`(멱등 키) — 네트워크 오류로 재시도해도 중복 주문 없음
- 주문이 전부 거부되면 10분 간격으로 최대 3번까지 다시 시도, 그래도 안 되면 오류 알림
- 토스 토큰은 `state/toss_token.json` 에 캐시해서 공유 (토스는 클라이언트당 토큰 1개만 유효)

## 구현하지 않은 것 / 알아둘 점

- **리버스모드**(V3.0 소진 이후 규칙)는 구현하지 않았습니다. T ≥ 19면 매수를 멈추고 매도 주문만 내면서 알려주니,
  그 뒤는 직접 판단하세요.
- 소수점(1주 미만) 보유분은 주문에서 무시합니다 (LOC·지정가는 정수 수량만 가능).
- 토스증권의 LOC 접수 가능 시간은 공식 문서에서 확인하지 못해 **정규장 중**(시작 15분 후)에 주문하도록 했습니다.
  거부되면 `order_offset_minutes` 를 조정하세요.
- 3/4 목표 매도는 토스 API가 지원하는 `DAY` 지정가(정규장 종료 시 자동 취소)라서 애프터마켓에서는 체결되지 않습니다.

## 개발

**여러 도구가 같이 작업할 때 규칙** (다른 AI 도구·에이전트 포함)
- main 에 바로 push 하지 말고 브랜치에서 PR 로 올립니다. main 은 테스트가 통과하면 봇 PC 가 5분 안에 자동 반영하고,
  봇 코드가 바뀌면 TECL 봇도 재시작됩니다.
- 프론트 작업은 화면 쪽(`index.html`, `docs/` 등)만 고칩니다. `laoer/` 아래 봇 코드는 건드리지 않습니다.
- `index.html` 은 대시보드·픽셀 오피스·토론방이 같이 들어 있어 여러 작업이 함께 고치는 파일입니다. 작업 전에 최신 main 을 받으세요.
- 서버 배포(main 반영·봇 재시작)는 사용자가 Claude 세션에 직접 지시합니다.

```bash
python -m unittest discover -s tests -t .
```

```
laoer/
  strategy.py   T값·별%·주문 계산 (순수 함수)
  toss.py       토스증권 Open API 클라이언트
  bot.py        스케줄·주문·체결 리포트·사이클 관리
  notify.py     디스코드 웹훅, 카카오 나에게 보내기
  dashboard.py  모니터링 페이지 데이터 (암호화 후 GitHub에 올림)
  live.py       봇 PC의 실시간 호가 페이지 서버
  market.py     시장 탭 선물 시세 (네이버·야후)
  realized.py   봇 밖에서 판 종목의 실현 손익 기록
  config.py     config.toml 로딩
  state.py      state/state.json 저장
index.html      모니터링 페이지 (GitHub Pages, 봇 PC에서는 실시간 호가 포함)
tests/          python -m unittest discover -s tests -t .
```
