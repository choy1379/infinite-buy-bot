# 새 애널리스트 시트(analyst-new.png) 보정: 소파 칸(4,5)을 서 있는 그림에서 앉은 그림으로 만들고,
# 다른 직원처럼 1px 어두운 외곽선을 둘러 픽셀 결을 맞춤. 한 번만 돌림 (두 번 돌리면 외곽선이 두꺼워짐)
import sys
from PIL import Image

src = sys.argv[1] if len(sys.argv) > 1 else 'docs/office-art/topdown/v2/analyst-new.png'
im = Image.open(src).convert('RGBA')
C = 192
stand = im.crop((0, 0, C, C))
# 앉은 앞모습: 머리~허벅지 위(81~152행) + 정강이·신발(160~176행). 허벅지는 앞으로 나와 짧게 보이므로 뺌
sit = Image.new('RGBA', (C, C))
up, shin = stand.crop((0, 81, C, 153)), stand.crop((0, 160, C, 177))
top = 172 - (up.height + shin.height) + 1   # 다른 직원보다 작은 그림이라 발끝을 6px 올려 엉덩이가 방석에 닿게
sit.paste(up, (0, top)); sit.paste(shin, (0, top + up.height), shin)
im.paste(Image.new('RGBA', (C, C)), (4 * C, 5 * C)); im.paste(sit, (4 * C, 5 * C))

# 외곽선: 투명 칸 중 불투명 이웃이 있으면 그 이웃 색을 1/4 로 어둡게
px = im.load(); W, H = im.size; add = []
for y in range(H):
    for x in range(W):
        if px[x, y][3]: continue
        for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            u, v = x + a, y + b
            if 0 <= u < W and 0 <= v < H and px[u, v][3] and (u // C, v // C) == (x // C, y // C):
                r, g, b2, _ = px[u, v]; add.append((x, y, (r // 4, g // 4, b2 // 4, 255))); break
for x, y, c in add: px[x, y] = c
im.save(sys.argv[2] if len(sys.argv) > 2 else src)

# 트레이더 소파 칸: 다리가 왼쪽으로 기울어 미끄러지는 듯 보여, 엉덩이(139행) 아래를 아래로 갈수록 오른쪽으로 밀어 곧게 (최대 10px)
if len(sys.argv) > 3:
    t = Image.open(sys.argv[3]).convert('RGBA'); x0, y0 = 4 * C, 5 * C
    cell = t.crop((x0, y0, x0 + C, y0 + C)); out = cell.copy()
    for r in range(139, C):
        k = round(10 * min(1, (r - 139) / 39))
        row = cell.crop((0, r, C, r + 1)); out.paste(Image.new('RGBA', (C, 1)), (0, r)); out.paste(row, (k, r))
    t.paste(out, (x0, y0)); t.save(sys.argv[4] if len(sys.argv) > 4 else sys.argv[3])
