"""docs/dashboard/ 조각을 파일 이름 순서로 이어 붙여 index.html 을 만든다. --check: 만들지 않고 같은지만 확인."""
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
page = here.parents[1] / "index.html"
built = b"".join(p.read_bytes() for p in sorted(here.glob("[0-9][0-9]-*")))
if "--check" in sys.argv:
    lf = lambda b: b.replace(b"\r\n", b"\n")
    if lf(page.read_bytes()) != lf(built):
        sys.exit("index.html != docs/dashboard/*: edit the parts, then run  py docs/dashboard/build.py")
    print("ok")
else:
    page.write_bytes(built)
