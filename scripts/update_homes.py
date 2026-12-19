#!/usr/bin/env python3
"""每 3 天從樂屋網店舖抓最新物件，更新名片上的「精選物件」。

規則：
- 只放房子（透天厝、別墅、華廈、電梯大廈、公寓、套房），不放土地、店面等。
- 先放「店長推薦」裡的房子，不夠 6 間再從「全部物件」依更新時間補。
- 抓取失敗或抓到的房子少於 3 間時，不改任何東西，保留原本的內容。

用法：
  python3 scripts/update_homes.py                 # 從樂屋網抓
  python3 scripts/update_homes.py --local a.html b.html   # 用存好的網頁測試
"""
import datetime as dt
import html
import re
import sys
import subprocess
import time
from pathlib import Path

STORE = "https://vip.rakuya.com.tw/0919864767"
INDEX = Path(__file__).resolve().parent.parent / "index.html"
WANT = 6
MIN_OK = 3
HOUSE_TYPES = ("透天厝", "別墅", "華廈", "電梯大廈", "公寓", "套房")
MAX_PAGES = 10
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
TW = dt.timezone(dt.timedelta(hours=8))


def fetch(url):
    # 使用者同意後改用 curl 抓取（Python 內建 urllib 會被回 403）
    for attempt in range(2):
        r = subprocess.run(["curl", "-sSL", "--compressed", "-A", UA, "-H", "Accept-Language: zh-TW,zh;q=0.9",
                            "-w", "\n%{http_code}", "--max-time", "30", url],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        body, _, code = r.stdout.rpartition("\n")
        if r.returncode == 0 and code == "200" and "obj-item" in body:
            return body
        print(f"  抓取失敗（第 {attempt + 1} 次）：{url} HTTP {code or '?'}", file=sys.stderr)
        time.sleep(5)
    return None


def clean(s):
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s).replace("\xa0", " ").strip()


ITEM_RE = re.compile(r'<div class="obj-item clearfix">(.*?)</ul>\s*</div>\s*</div>', re.S)


def parse(page_html):
    """回傳 [(區塊名稱, 物件dict)]，依網頁出現順序。"""
    out = []
    # 用 <h5> 標題切出區塊（店長推薦、人氣物件、全部物件…）
    parts = re.split(r"<h5[^>]*>(.*?)</h5>", page_html, flags=re.S)
    for i in range(1, len(parts), 2):
        section = clean(parts[i])
        for m in ITEM_RE.finditer(parts[i + 1]):
            b = m.group(1)
            href = re.search(r'class="obj-cover"[^>]*href="([^"]+)"', b)
            img = re.search(r"background-image:url\('([^']+)'\)", b)
            title = re.search(r"<h6>\s*<a[^>]*>(.*?)</a>", b, re.S)
            addr = re.search(r'<p class="obj-address">(.*?)</p>', b, re.S)
            price = re.search(r'<li class="obj-price">\s*<span>(.*?)</span>', b, re.S)
            rows = re.findall(r'<li class="clearfix">(.*?)</li>', b, re.S)
            if not (href and title and price):
                continue
            ehid = re.search(r"ehid=([0-9a-f]+)", href.group(1))
            cells = [[clean(x) for x in re.findall(r"<span>(.*?)</span>", r, re.S)] for r in rows]
            typ = cells[0][0] if cells and cells[0] else ""
            rooms = cells[0][1] if cells and len(cells[0]) > 1 else ""
            size = cells[1][0] if len(cells) > 1 and cells[1] else ""
            age = cells[2][0] if len(cells) > 2 and cells[2] else ""
            out.append((section, {
                "ehid": ehid.group(1) if ehid else href.group(1),
                "url": html.unescape(href.group(1)),
                "img": html.unescape(img.group(1)) if img else "",
                "title": clean(title.group(1)),
                "addr": clean(addr.group(1)) if addr else "",
                "price": clean(price.group(1)),
                "type": typ,
                "rooms": rooms,
                "size": size,
                "age": age,
            }))
    return out


def pick(entries):
    seen, rec, rest = set(), [], []
    for section, it in entries:
        if it["ehid"] in seen and section != "店長推薦":
            continue
        if it["type"] not in HOUSE_TYPES:
            continue
        if section == "店長推薦":
            if it["ehid"] not in {x["ehid"] for x in rec}:
                rec.append(it)
        elif section.startswith("全部物件"):
            rest.append(it)
        seen.add(it["ehid"])
    chosen, ids = [], set()
    for it in rec + rest:
        if it["ehid"] not in ids:
            chosen.append(it)
            ids.add(it["ehid"])
        if len(chosen) == WANT:
            break
    return chosen


def fmt_price(p):
    m = re.match(r"([\d,.]+)\s*萬", p)
    if not m:
        return None
    n = float(m.group(1).replace(",", ""))
    return f"{n:,.0f}" if n == int(n) else f"{n:,}"


def esc(s):
    return html.escape(s, quote=True)


def render(items, today):
    cards = []
    for i, it in enumerate(items):
        price = fmt_price(it["price"])
        rooms = re.search(r"(\d+)房", it["rooms"])
        meta = [x for x in (it["type"], rooms.group(0) if rooms else "", it["size"]) if x]
        age = re.sub(r"\s+", "", it["age"])
        loc = it["addr"].replace("屏東縣", "", 1) or it["addr"]
        place = "，".join(x for x in (loc, age if age.startswith("屋齡") else "") if x)
        big = it["img"]
        small = big.replace("_b.", "_c.") if "_b." in big else big
        img = ""
        if big:
            img = (f'<img src="{esc(small)}" srcset="{esc(small)} 360w, {esc(big)} 1477w" '
                   f'sizes="(max-width:440px) 46vw, 200px" width="360" height="270" '
                   f'alt="{esc(it["title"])}外觀" loading="{"eager" if i < 2 else "lazy"}" '
                   f'referrerpolicy="no-referrer" decoding="async">')
        price_html = f'<span class="p"><b>{price}</b> 萬</span>' if price else f'<span class="p"><b>{esc(it["price"])}</b></span>'
        cards.append(
            f'      <li><a class="home" href="{esc(it["url"])}" target="_blank" rel="noopener">\n'
            f'        {img}\n'
            f'        {price_html}\n'
            f'        <span class="n">{esc(it["title"])}</span>\n'
            f'        <span class="m">{"".join(f"<span>{esc(x)}</span>" for x in meta)}</span>\n'
            f'        <span class="l">{esc(place)}</span>\n'
            f'      </a></li>')
    date = f"{today.year} 年 {today.month} 月 {today.day} 日"
    return "\n".join(cards), date


def main():
    today = dt.datetime.now(TW).date()
    if len(sys.argv) > 2 and sys.argv[1] == "--local":
        pages = [Path(p).read_text(encoding="utf-8") for p in sys.argv[2:]]
    else:
        pages = []
        first = fetch(STORE)
        if not first:
            print("抓不到店舖首頁，這次不更新。")
            return 0
        pages.append(first)
        total = re.search(r"第\s*\d+\s*/\s*(\d+)\s*頁", first)
        n = min(int(total.group(1)) if total else 1, MAX_PAGES)
        p = 2
        while p <= n and len(pick([e for pg in pages for e in parse(pg)])) < WANT:
            time.sleep(2)
            pg = fetch(f"{STORE}?sort=11&page={p}")
            if not pg:
                break
            pages.append(pg)
            p += 1

    entries = []
    for pg in pages:
        entries += parse(pg)
    items = pick(entries)
    print(f"解析到 {len(entries)} 筆，挑出房子 {len(items)} 間：")
    for it in items:
        print(f"  {it['price']:>8}  {it['type']:<4} {it['title']}")
    if len(items) < MIN_OK:
        print(f"房子少於 {MIN_OK} 間，可能是樂屋網改版或抓取不完整，這次不更新。")
        return 0

    cards, date = render(items, today)
    src = INDEX.read_text(encoding="utf-8")
    new = re.sub(r"(<!-- HOMES:START -->\n).*?(\n\s*<!-- HOMES:END -->)",
                 lambda m: m.group(1) + cards + m.group(2), src, count=1, flags=re.S)
    if new == src and "<!-- HOMES:START -->" not in src:
        print("index.html 找不到 HOMES 標記，停止。")
        return 1
    if new != src:
        # 物件有變才更新日期，避免每天都產生無意義的變更
        new = re.sub(r"(<!-- HOMES:DATE -->).*?(<!-- /HOMES:DATE -->)",
                     lambda m: m.group(1) + date + m.group(2), new, count=1)
        INDEX.write_text(new, encoding="utf-8")
        print("已更新 index.html")
    else:
        print("物件沒有變動。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
