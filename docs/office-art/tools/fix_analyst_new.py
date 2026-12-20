# 새 애널리스트 시트(analyst-new.png) 픽셀 직접 보정: 오른쪽 앉기 손끝 + 타이핑 팔 크게. 원본은 concepts/analyst-new-before.png 에 보관, 이 스크립트는 원본에서 항상 다시 만든다.
import sys; from PIL import Image
SRC, DST = 'concepts/analyst-new-before.png', 'topdown/v2/analyst-new.png'
im = Image.open(SRC).convert('RGBA'); px = im.load()
SKIN, SHADE = (247, 206, 160, 255), (232, 170, 130, 255)
# 1) 오른쪽 앉기 (열2,행5): 손이 x=119 에서 평평하게 잘림 → 오른쪽으로 3칸 늘리고 끝을 둥글게
ox, oy = 2 * 192, 5 * 192
rows = [y for y in range(120, 140) if px[ox + 119, oy + y][3] and px[ox + 119, oy + y][0] > 200]
runs, cur = [], []
for y in rows:
    if cur and y != cur[-1] + 1: runs.append(cur); cur = []
    cur.append(y)
if cur: runs.append(cur)
for r in runs:                                   # 손 하나 = 연속한 살색 줄
    for i, y in enumerate(r):
        base = px[ox + 119, oy + y]
        for k, x in enumerate((120, 121, 122)):
            if k == 2 and (i == 0 or i == len(r) - 1): continue      # 끝 모서리 깎기 = 둥글게
            px[ox + x, oy + y] = SHADE if (i == len(r) - 1 and len(r) > 2) else base
# 2) 타이핑 (행4, 열0~4): 소매 바깥쪽을 프레임마다 다르게 늘려 팔 움직임을 키움 + 앞으로 나온 쪽에 손
L, R = [0, 3, 5, 2, 0], [4, 1, 0, 3, 5]
for c in range(5):
    ox, oy = c * 192, 4 * 192
    snap = {(x, y): px[ox + x, oy + y] for x in range(56, 140) for y in range(108, 140)}
    for side in (-1, 1):
        d = (L if side < 0 else R)[c]; edge = 80 if side < 0 else 112
        if d == 0: continue
        for y in range(111, 137):
            src = snap[(edge, y)]
            if not src[3]: continue
            xs = range(40, edge) if side < 0 else range(edge + 1, 150)
            for x in xs:                                   # 바깥 조각을 d 칸 밀어냄
                p = snap.get((x, y))
                if p is None: continue
                nx = x + side * d
                if not (0 <= nx < 192): continue
                px[ox + nx, oy + y] = p
            for g in range(1, d + 1): px[ox + edge + side * g, oy + y] = src   # 빈틈은 소매색으로 메움
        if d >= 3:                                         # 손 (소매 끝 밖 2x3)
            tip = max(x for x in range(100, 160) if (px[ox + x, oy + 122][3] and px[ox + x, oy + 122][2] < 100 and False)) if False else None
            ex = edge + side * (d + 1)
            for dy in range(3):
                for k in (0, 1):
                    px[ox + ex + side * k, oy + 126 + dy] = SKIN if dy < 2 else SHADE
im.save(DST); print('saved', DST)
