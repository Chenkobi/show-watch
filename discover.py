"""Show Watch — כלי גילוי חד-פעמי: פותח את מפת המושבים של קומי ושומר מה האתר טוען."""
import json, os, re, sys
from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "https://tickets.comy.co.il/booking/features/826?prsntId=56945"
OUT = "/out"
os.makedirs(OUT, exist_ok=True)
log = []

with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(locale="he-IL", viewport={"width": 1400, "height": 1000})
    n = [0]
    def on_resp(r):
        ct = r.headers.get("content-type", "")
        entry = {"url": r.url, "status": r.status, "type": ct, "method": r.request.method,
                 "post": (r.request.post_data or "")[:2000]}
        if "json" in ct or "xml" in ct or re.search(r"seat|map|hall|avail|prsnt|chair|area", r.url, re.I):
            try:
                body = r.body()
                n[0] += 1
                fn = f"resp_{n[0]:03d}.txt"
                open(os.path.join(OUT, fn), "wb").write(body[:3_000_000])
                entry["file"] = fn
            except Exception as e:
                entry["err"] = str(e)
        log.append(entry)
    pg.on("response", on_resp)
    pg.goto(URL, wait_until="networkidle", timeout=90000)
    pg.wait_for_timeout(8000)
    # נסה ללחוץ על כפתור המשך/בחירת מקומות אם יש
    for txt in ["בחירת מקומות", "המשך", "לבחירת מקומות", "הזמן כרטיסים", "רכישה"]:
        try:
            pg.get_by_text(txt, exact=False).first.click(timeout=2000)
            pg.wait_for_timeout(6000)
        except Exception:
            pass
    pg.screenshot(path=os.path.join(OUT, "screen.png"), full_page=True)
    open(os.path.join(OUT, "page.html"), "w", encoding="utf-8").write(pg.content())
    for i, f in enumerate(pg.frames):
        try:
            open(os.path.join(OUT, f"frame_{i}.html"), "w", encoding="utf-8").write(f"<!-- {f.url} -->\n" + f.content())
        except Exception:
            pass
    b.close()

json.dump(log, open(os.path.join(OUT, "network.json"), "w"), ensure_ascii=False, indent=1)
print(f"נשמרו {len(log)} בקשות, {n[0]} תגובות. התוצאה בתיקייה discover-out")
