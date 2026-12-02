#!/usr/bin/env python3
"""Show Watch — סוכן כרטיסים לאודי כגן (קומי): תאריכים חדשים + מקומות טובים, התראה בטלגרם."""
import datetime
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

VERSION = "2.6 (עדכון 9)"

TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
FEATURE_ID = os.environ.get("FEATURE_ID", "826").strip()          # 826 = אודי כגן בקומי
START_PRSNT = os.environ.get("START_PRSNT", "56945").strip()     # הופעה כלשהי לטעינת הרשימה
CITIES = [c.strip() for c in os.environ.get(
    "CITIES", "תל אביב,פתח תקווה,פתח תקוה,כפר סבא,ראשון לציון,רמת גן,הרצליה,רעננה,"
              "הוד השרון,חולון,מודיעין,גבעתיים,בת ים,ראש העין,נתניה").split(",") if c.strip()]
SEAT_DAYS = os.environ.get("SEAT_DAYS", "חמישי,שישי")           # ימים למעקב מושבים
# אזור המקומות שמעניין: שורות 1–8, רצועה במרכז האולם
MAX_ROW = int(os.environ.get("ZONE_ROWS8", "8"))
ZONE_WIDTH = float(os.environ.get("ZONE_HALF", "0.2"))   # חצי רוחב הרצועה, כחלק מרוחב השורה (0.2 = 40% האמצעיים)
PAIR = int(os.environ.get("PAIR", "2"))
COOLDOWN = int(os.environ.get("COOLDOWN_HOURS", "24")) * 3600   # לא להתריע שוב על אותו זוג/הודעה
INTERVAL = int(os.environ.get("INTERVAL_MINUTES", "15")) * 60
STATE_FILE = os.environ.get("STATE_FILE", "/data/state.json")
UPDATE_URL = os.environ.get("UPDATE_URL",
                            "https://raw.githubusercontent.com/Chenkobi/show-watch/main/show_watch.py").strip()
LIVE_FILE = "/data/show_watch.py"   # גרסה שהורדה בעדכון עצמי

BOOK_URL = "https://tickets.comy.co.il/booking/features/{f}?prsntId={p}"
DAYS = {0: "שני", 1: "שלישי", 2: "רביעי", 3: "חמישי", 4: "שישי", 5: "שבת", 6: "ראשון"}
PY_DAYS = {k for k, v in DAYS.items() if v in [d.strip() for d in SEAT_DAYS.split(",")]}


def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


# ---------- טלגרם ----------
def tg(method, **params):
    url = f"https://api.telegram.org/bot{TOKEN}/{method}"
    data = urllib.parse.urlencode(params).encode()
    with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=30) as r:
        return json.loads(r.read().decode())


_SENT = {}   # hash -> זמן, נטען מה-state


def send(chat_id, text, dedupe=True):
    import hashlib
    h = hashlib.md5(text.encode()).hexdigest()
    now = time.time()
    if dedupe and now - _SENT.get(h, 0) < COOLDOWN:
        log("הודעה זהה כבר נשלחה — מדלג")
        return
    _SENT[h] = now
    for k in [k for k, t in _SENT.items() if now - t > COOLDOWN]:
        del _SENT[k]
    try:
        tg("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML",
           disable_web_page_preview="true")
    except Exception as e:
        log(f"שגיאה בשליחה לטלגרם: {e}")


def find_chat_id(state):
    if CHAT_ID:
        return CHAT_ID
    if state.get("chat_id"):
        return state["chat_id"]
    try:
        for upd in reversed(tg("getUpdates").get("result", [])):
            msg = upd.get("message") or upd.get("edited_message")
            if msg and msg.get("chat", {}).get("id"):
                state["chat_id"] = str(msg["chat"]["id"])
                save_state(state)
                log(f"נמצא chat_id: {state['chat_id']}")
                return state["chat_id"]
    except Exception as e:
        log(f"שגיאה בחיפוש chat_id: {e}")
    return ""


# ---------- מצב ----------
def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            s = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        s = {}
    s.setdefault("chat_id", "")
    s.setdefault("shows", {})    # prsntId -> {date, city, venue, soldout}
    s.setdefault("pairs", {})    # prsntId -> [pair keys already reported]
    s.setdefault("initialized", False)
    s.setdefault("seen_at", {})  # prsntId -> {pair key: זמן התראה אחרון}
    _SENT.update(s.get("sent_hashes", {}))
    return s


def save_state(state):
    state["sent_hashes"] = _SENT
    os.makedirs(os.path.dirname(STATE_FILE) or ".", exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_FILE)


# ---------- דפדפן ----------
class Browser:
    def __init__(self):
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        self.b = self.pw.chromium.launch(args=["--no-sandbox"])

    def load(self, prsnt, want_seats):
        """פותח את דף ההזמנה ומחזיר את ה-JSON שהאתר טוען: presentations / plan / seats."""
        got = {}
        ctx = self.b.new_context(locale="he-IL", viewport={"width": 1400, "height": 1000})
        pg = ctx.new_page()

        def on_resp(r):
            if "json" not in r.headers.get("content-type", ""):
                return
            try:
                j = r.json()
            except Exception:
                return
            if isinstance(j, dict):
                if "presentations" in j:
                    got["presentations"] = j["presentations"]
                elif "seats" in j and isinstance(j["seats"], list):
                    got["seats"] = j["seats"]
                elif "sections" in j:
                    got["plan"] = j
                elif "presentation" in j:
                    got["presentation"] = j["presentation"]

        pg.on("response", on_resp)
        try:
            pg.goto(BOOK_URL.format(f=FEATURE_ID, p=prsnt), wait_until="domcontentloaded", timeout=60000)
            for _ in range(40):
                if "presentations" in got and (not want_seats or ("seats" in got and "plan" in got)):
                    break
                pg.wait_for_timeout(1000)
            if want_seats and "seats" not in got:
                for txt in ["בחירת מקומות", "לבחירת מקומות", "המשך", "רכישה"]:
                    try:
                        pg.get_by_text(txt, exact=False).first.click(timeout=1500)
                        pg.wait_for_timeout(5000)
                        if "seats" in got:
                            break
                    except Exception:
                        pass
        finally:
            ctx.close()
        return got

    def close(self):
        try:
            self.b.close()
            self.pw.stop()
        except Exception:
            pass


# ---------- ניתוח מושבים ----------
def good_pairs(plan, seats):
    """מחזיר רשימת זוגות טובים: (שורה, כיסא_מ, כיסא_עד, ציון) — שורות 1..MAX_ROW, צמודים, מרכז קודם."""
    avail = {(t[0], t[1], t[3], t[2]) for t in seats}   # section, group, row, seat
    out = []
    for sec_id, sec in (plan.get("sections") or {}).items():
        for g_id, g in (sec.get("groups") or {}).items():
            for rk, row in (g.get("rows") or {}).items():
                label = str(row.get("r", rk))
                try:
                    rnum = int(label)
                except ValueError:
                    continue
                if rnum > MAX_ROW:
                    continue
                cells = sorted(row.get("S", {}).values(), key=lambda v: v[2])
                n = len(cells)
                if n < PAIR:
                    continue
                for i in range(n - PAIR + 1):
                    grp = cells[i:i + PAIR]
                    if any(grp[k + 1][2] - grp[k][2] != 1 for k in range(PAIR - 1)):
                        continue  # לא צמודים (מעבר)
                    if not all((int(sec_id), int(g_id), v[1], v[2]) in avail or
                               (v[0], int(g_id), v[1], v[2]) in avail for v in grp):
                        continue
                    mid = i + (PAIR - 1) / 2
                    pos = mid / max(n - 1, 1)                      # 0..1 לאורך השורה
                    half = ZONE_WIDTH
                    if abs(pos - 0.5) > half:
                        continue                                   # מחוץ לעיגול
                    center = abs(pos - 0.5) <= half / 2
                    dist = abs(pos - 0.5)
                    score = rnum * 0.5 + dist * 40   # מרכז חשוב יותר משורה          # שורה קדמית ומרכזית = ציון נמוך = טוב
                    nums = sorted([grp[0][9], grp[-1][9]], key=lambda x: int(x) if str(x).isdigit() else 0)
                    out.append({"row": label, "from": nums[0], "to": nums[1],
                                "center": center, "score": round(score, 2),
                                "key": f"{sec_id}/{label}/{grp[0][9]}-{grp[-1][9]}"})
    out.sort(key=lambda x: x["score"])
    return out


def show_info(p):
    dt = datetime.datetime.strptime(p["dateTime"][:16], "%Y-%m-%d %H:%M")
    return {"date": dt.strftime("%d.%m.%y"), "time": dt.strftime("%H:%M"), "wd": dt.weekday(),
            "day": DAYS[dt.weekday()], "city": p.get("venueCity") or "", "venue": p.get("venueName") or "",
            "soldout": bool(p.get("soldout")), "avail": p.get("availRatio")}


def in_center(info):
    return any(c in info["city"] or c in info["venue"] for c in CITIES)


def link(pid):
    return BOOK_URL.format(f=FEATURE_ID, p=pid)


def pair_txt(pr):
    tag = " (מרכז)" if pr["center"] else ""
    return f"שורה {pr['row']}, כיסאות {pr['from']}–{pr['to']}{tag}"


# ---------- סבב בדיקה ----------
def want_status(state):
    return state.pop("_status", False)


CHAT_ID_RT = []   # chat_id בזמן ריצה


def check_status_cmd(state):
    """/מצב או /status בטלגרם — שולח שוב את רשימת ההופעות עם לינקים בסבב הבא."""
    try:
        res = tg("getUpdates", offset=state.get("upd_offset", 0), timeout=0)
        for upd in res.get("result", []):
            state["upd_offset"] = upd["update_id"] + 1
            txt = ((upd.get("message") or {}).get("text") or "").strip()
            if txt in ("/status", "/מצב", "מצב", "status"):
                state["_status"] = True
            elif txt in ("השהה", "עצור", "/pause", "pause", "/stop"):
                state["paused"] = True
                if CHAT_ID_RT:
                    send(CHAT_ID_RT[0], "⏸️ הסוכן מושהה. כדי להפעיל שוב שלח: המשך", dedupe=False)
            elif txt in ("המשך", "הפעל", "/resume", "resume", "/start_watch"):
                state["paused"] = False
                if CHAT_ID_RT:
                    send(CHAT_ID_RT[0], "▶️ הסוכן פעיל שוב.", dedupe=False)
    except Exception as e:
        log(f"שגיאה בקריאת פקודות: {e}")
    return state.get("_status", False)


def cycle(br, state, chat_id):
    quiet_base = False
    if state.get("version") != VERSION:      # גרסה חדשה — בסיס חדש בשקט (בלי הודעה)
        quiet_base = state.get("initialized", False)
        state["initialized"] = False
        state["pairs"] = {}
        state["version"] = VERSION
    first = not state["initialized"]
    status_req = check_status_cmd(state)
    start = START_PRSNT
    open_ids = [k for k, v in state["shows"].items() if not v.get("soldout")]
    if open_ids:
        start = sorted(open_ids)[-1]
    got = br.load(start, want_seats=False)
    pres = got.get("presentations")
    if not pres:
        log("אזהרה: לא התקבלה רשימת הופעות מהאתר")
        return
    summary = []
    for p in pres:
        pid = str(p["id"])
        info = show_info(p)
        old = state["shows"].get(pid)
        if old is None and not first and in_center(info) and not info["soldout"]:
            star = "⭐ " if info["wd"] in PY_DAYS else ""
            send(chat_id, f"🎤 <b>{star}נפתחה הופעה חדשה!</b>\n📅 יום {info['day']} {info['date']}  🕘 {info['time']}\n"
                          f"📍 {info['venue']}, {info['city']}\n<a href=\"{link(pid)}\">לקנייה עכשיו ←</a>")
            log(f"התראה: הופעה חדשה {pid} {info['date']}")
        state["shows"][pid] = {k: info[k] for k in ("date", "time", "day", "city", "venue", "soldout")}

    # מעקב מושבים: חמישי/שישי, מרכז, לא אזל, בעתיד
    now = datetime.datetime.now()
    for p in pres:
        pid = str(p["id"])
        info = show_info(p)
        if info["soldout"] or info["wd"] not in PY_DAYS or not in_center(info):
            continue
        if datetime.datetime.strptime(p["dateTime"][:16], "%Y-%m-%d %H:%M") < now:
            continue
        g = br.load(pid, want_seats=True)
        if "seats" not in g or "plan" not in g:
            log(f"{pid}: לא התקבלה מפת מושבים")
            continue
        pairs = good_pairs(g["plan"], g["seats"])
        keys_now = {x["key"] for x in pairs}
        reported = set(state["pairs"].get(pid, []))
        seen_at = state["seen_at"].setdefault(pid, {})
        tnow = time.time()
        # חדש = לא היה פנוי בסבב הקודם, ולא התרענו עליו ב-24 השעות האחרונות (מושבים שנתפסים בעגלה וחוזרים)
        new = [x for x in pairs if x["key"] not in reported and tnow - seen_at.get(x["key"], 0) > COOLDOWN]
        for x in new:
            seen_at[x["key"]] = tnow
        for k in [k for k, t in seen_at.items() if tnow - t > COOLDOWN]:
            del seen_at[k]
        log(f"{pid} {info['date']}: {len(pairs)} זוגות בשורות 1–{MAX_ROW}, חדשים {len(new)}")
        if first or status_req:
            best = pairs[0] if pairs else None
            summary.append(f"• <a href=\"{link(pid)}\">{info['day']} {info['date']} {info['venue']}</a>: "
                           + (pair_txt(best) if best else "אין זוג באזור"))
        elif new:
            lines = "\n".join("• " + pair_txt(x) for x in new[:4])
            more = f"\n(+{len(new) - 4} נוספים)" if len(new) > 4 else ""
            send(chat_id, f"💺 <b>התפנו מקומות!</b>\n📅 יום {info['day']} {info['date']}  🕘 {info['time']}\n"
                          f"📍 {info['venue']}\n{lines}{more}\n<a href=\"{link(pid)}\">לקנייה עכשיו ←</a>")
        state["pairs"][pid] = sorted(keys_now)   # זוג שנעלם ויחזור — יתריע שוב
        time.sleep(5)

    if (first and not quiet_base) or want_status(state):
        send(chat_id, f"הסוכן פעיל ✅ גרסה {VERSION}\nבודק כל {INTERVAL // 60} דקות: הופעות חדשות במרכז, "
                      f"וזוגות צמודים במרכז האולם (שורות 1–{MAX_ROW}) בחמישי/שישי.\n\nהמצב עכשיו (הזוג הכי טוב בכל הופעה):\n"
                      + ("\n".join(summary) if summary else "אין הופעות פתוחות בחמישי/שישי במרכז"), dedupe=False)
        state["initialized"] = True
    save_state(state)


# ---------- עדכון עצמי מ-GitHub ----------
def update_num(v):
    m = re.search(r"עדכון\s*(\d+)", v or "")
    return int(m.group(1)) if m else 0


def self_update(chat_id):
    if not UPDATE_URL:
        return
    try:
        req = urllib.request.Request(UPDATE_URL + f"?t={int(time.time())}", headers={"Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=30) as r:
            code = r.read().decode("utf-8")
        m = re.search(r'^VERSION = "([^"]+)"', code, re.M)
        if not m or update_num(m.group(1)) <= update_num(VERSION):
            return
        compile(code, "show_watch.py", "exec")   # לא מתקין קוד שבור
        tmp = LIVE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(code)
        os.replace(tmp, LIVE_FILE)
        log(f"עדכון עצמי: {VERSION} → {m.group(1)}")
        send(chat_id, f"🔄 הסוכן עודכן לגרסה {m.group(1)}")
        os.execv(sys.executable, [sys.executable, LIVE_FILE])
    except Exception as e:
        log(f"בדיקת עדכון נכשלה: {e}")


def main():
    if "--version" in sys.argv:
        print(VERSION)
        return
    log(f"Show Watch גרסה {VERSION} עולה")
    if not TOKEN:
        log("חסר TELEGRAM_TOKEN בקובץ .env")
        sys.exit(1)
    state = load_state()
    chat_id = ""
    while not chat_id:
        chat_id = find_chat_id(state)
        if not chat_id:
            log("מחכה שתשלח /start לבוט בטלגרם...")
            time.sleep(30)
    CHAT_ID_RT.append(chat_id)
    if not state.get("pause_v26"):            # עדכון 9: נכנס להשהיה לפי בקשת קובי
        state["pause_v26"] = True
        state["paused"] = True
        save_state(state)
        send(chat_id, "⏸️ הסוכן מושהה (גרסה 2.6). כדי להפעיל שוב שלח: המשך", dedupe=False)
    while True:
        self_update(chat_id)
        check_status_cmd(state)
        if state.get("paused"):
            save_state(state)
            time.sleep(60)                    # בהשהיה: רק מקשיב לפקודות ולעדכונים
            continue
        br = None
        try:
            br = Browser()
            cycle(br, state, chat_id)
        except Exception as e:
            log(f"שגיאה בסבב: {e}")
        finally:
            if br:
                br.close()
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
