# -*- coding: utf-8 -*-
"""
Premium Post Bot  (single file)
--------------------------------
User   : MAKE POST  -> text -> media -> buttons (text/link/colour) -> post ready
Admin  : /admin     -> Total User | Pick Emoji | Change Make Post Button

Install :  pip install aiohttp
Run     :  python main.py
"""
import asyncio
import html
import json
import logging
import os
import re
import sqlite3
import time
from collections import defaultdict

import aiohttp

# ============================ CONFIG ============================
BOT_TOKEN = os.getenv("BOT_TOKEN", "9089147293:AAF9cSA-Uhzv7P9Vq0_DwgZL4edZC7nuuxM")
ADMIN_IDS = [5747820322]          # <-- your Telegram numeric id(s)
DB_FILE = "bot.db"
FREE_BUTTONS = 3                 # 1-3 free, 4-5 VIP only
MAX_BUTTONS = 5
# ================================================================

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("bot")

# ----------------------------- DB -------------------------------
db = sqlite3.connect(DB_FILE, check_same_thread=False)
db.executescript(
    """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT, joined INTEGER, vip INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS emojis(normal TEXT PRIMARY KEY, custom_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
"""
)
db.commit()


def get_setting(key, default=""):
    r = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r[0] if r else default


def set_setting(key, value):
    db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (key, value))
    db.commit()


def add_user(u):
    db.execute(
        "INSERT OR IGNORE INTO users(id,name,joined) VALUES(?,?,?)",
        (u["id"], u.get("first_name", ""), int(time.time())),
    )
    db.commit()


def is_admin(uid):
    return uid in ADMIN_IDS


def is_vip(uid):
    if is_admin(uid):
        return True
    r = db.execute("SELECT vip FROM users WHERE id=?", (uid,)).fetchone()
    return bool(r and r[0])


# ------------------------ PREMIUM EMOJI MAP ----------------------
EMOJI = {}   # normal emoji (without FE0F) -> custom_emoji_id
FIRST = {}   # first char -> [keys longest first]


def norm(e):
    return e.replace("\ufe0f", "")


def reload_emoji():
    global EMOJI, FIRST
    EMOJI = {r[0]: r[1] for r in db.execute("SELECT normal, custom_id FROM emojis")}
    FIRST = {}
    for k in EMOJI:
        FIRST.setdefault(k[0], []).append(k)
    for v in FIRST.values():
        v.sort(key=len, reverse=True)


def u16len(s):
    return len(s.encode("utf-16-le")) // 2


def cut_u16(text, n):
    return text.encode("utf-16-le")[n * 2:].decode("utf-16-le", "ignore")


def slice_u16(text, off, ln):
    return text.encode("utf-16-le")[off * 2:(off + ln) * 2].decode("utf-16-le", "ignore")


def find_emojis(text):
    """-> [(start, end, key)] python indexes of mapped emojis"""
    res, i, n = [], 0, len(text)
    while i < n:
        hit = None
        for k in FIRST.get(text[i], ()):
            if text.startswith(k, i):
                hit = k
                break
        if hit:
            j = i + len(hit)
            if j < n and text[j] == "\ufe0f":
                j += 1
            res.append((i, j, hit))
            i = j
        else:
            i += 1
    return res


def apply_premium(text, entities):
    """Add custom_emoji entities for every mapped normal emoji (keeps all formatting)."""
    entities = [dict(e) for e in (entities or [])]
    if not EMOJI:
        return entities
    taken = [
        (e["offset"], e["offset"] + e["length"])
        for e in entities
        if e["type"] in ("custom_emoji", "code", "pre")
    ]
    out, last_i, last_pos = [], 0, 0
    for s, e, k in find_emojis(text):
        pos = last_pos + u16len(text[last_i:s])
        ln = u16len(text[s:e])
        last_i, last_pos = s, pos
        if not any(a <= pos < b for a, b in taken):
            out.append({"type": "custom_emoji", "offset": pos, "length": ln, "custom_emoji_id": EMOJI[k]})
    entities += out
    entities.sort(key=lambda x: x["offset"])
    return entities


def ph(h):
    """Bot's own HTML messages: normal emoji -> <tg-emoji> premium."""
    if not EMOJI:
        return h
    parts = re.split(r"(<[^>]*>)", h)
    for idx in range(0, len(parts), 2):
        s, out, last = parts[idx], [], 0
        for a, b, k in find_emojis(s):
            out.append(s[last:a])
            out.append(f'<tg-emoji emoji-id="{EMOJI[k]}">{s[a:b]}</tg-emoji>')
            last = b
        out.append(s[last:])
        parts[idx] = "".join(out)
    return "".join(parts)


def auto_icon(text, entities=None):
    """Leading emoji of a button text -> (icon_custom_emoji_id, remaining text)."""
    ents = [e for e in (entities or []) if e["type"] == "custom_emoji" and e["offset"] == 0]
    if ents:
        return ents[0]["custom_emoji_id"], cut_u16(text, ents[0]["length"]).strip()
    f = find_emojis(text)
    if f and f[0][0] == 0:
        return EMOJI[f[0][2]], text[f[0][1]:].strip()
    return None, text.strip()


SC = dict(zip("abcdefghijklmnopqrstuvwxyz", "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢ"))


def sc(s):
    return "".join(SC.get(c, c) for c in s)


# --------------------------- BOT API -----------------------------
class ApiError(Exception):
    def __init__(self, desc):
        super().__init__(desc)
        self.desc = desc


def strip_markup(markup):
    m = json.loads(json.dumps(markup))
    for key in ("inline_keyboard", "keyboard"):
        for row in m.get(key, []):
            for b in row:
                b.pop("style", None)
                b.pop("icon_custom_emoji_id", None)
    return m


class Api:
    def __init__(self, token):
        self.url = f"https://api.telegram.org/bot{token}/"
        self.s = None

    async def call(self, method, **p):
        p = {k: v for k, v in p.items() if v is not None}
        async with self.s.post(self.url + method, json=p) as r:
            j = await r.json()
        if not j.get("ok"):
            raise ApiError(j.get("description", "unknown error"))
        return j["result"]

    async def safe(self, method, **p):
        """Call; if Telegram rejects button styles / custom emoji, retry in plain form."""
        try:
            return await self.call(method, **p)
        except ApiError as e:
            if "not modified" in e.desc:
                return None
            if any(x in e.desc.lower() for x in ("blocked", "chat not found", "deactivated")):
                raise
            p2 = dict(p)
            if p2.get("reply_markup"):
                p2["reply_markup"] = strip_markup(p2["reply_markup"])
            for key in ("text", "caption"):
                if isinstance(p2.get(key), str) and p2.get("parse_mode") == "HTML":
                    p2[key] = re.sub(r"<tg-emoji[^>]*>(.*?)</tg-emoji>", r"\1", p2[key])
            for key in ("entities", "caption_entities"):
                if p2.get(key):
                    p2[key] = [x for x in p2[key] if x["type"] != "custom_emoji"]
            log.warning("retry plain (%s): %s", method, e.desc)
            return await self.call(method, **p2)


api = Api(BOT_TOKEN)


def btn(text, cb=None, url=None, style=None, icon=None):
    b = {"text": text}
    if cb:
        b["callback_data"] = cb
    if url:
        b["url"] = url
    if style:
        b["style"] = style
    if icon:
        b["icon_custom_emoji_id"] = icon
    return b


def ib(text, cb=None, url=None, style=None):
    """UI button: leading emoji becomes premium icon when mapped."""
    icon, rest = auto_icon(text)
    if icon:
        return btn(rest, cb, url, style, icon)
    return btn(text, cb, url, style)


def kb(*rows):
    return {"inline_keyboard": [list(r) for r in rows]}


async def send(chat, h, markup=None, raw=False):
    return await api.safe(
        "sendMessage", chat_id=chat, text=h if raw else ph(h), parse_mode="HTML",
        reply_markup=markup, link_preview_options={"is_disabled": True},
    )


async def edit(chat, mid, h, markup=None, raw=False):
    return await api.safe(
        "editMessageText", chat_id=chat, message_id=mid, text=h if raw else ph(h),
        parse_mode="HTML", reply_markup=markup, link_preview_options={"is_disabled": True},
    )


async def clear_kb(chat, mid):
    try:
        await api.call("editMessageReplyMarkup", chat_id=chat, message_id=mid,
                       reply_markup={"inline_keyboard": []})
    except Exception:
        pass


async def answer(q, text=None, alert=False):
    try:
        await api.call("answerCallbackQuery", callback_query_id=q["id"], text=text, show_alert=alert)
    except Exception:
        pass


# --------------------------- KEYBOARD ----------------------------
def mp_labels():
    labels = {"MAKE POST", get_setting("mp_label", "MAKE POST")}
    try:
        labels |= set(json.loads(get_setting("mp_hist", "[]")))
    except Exception:
        pass
    return labels


def main_kb():
    label = get_setting("mp_label", "MAKE POST")
    icon = get_setting("mp_icon", "")
    b = {"text": label, "style": "primary"}
    if icon:
        b["icon_custom_emoji_id"] = icon
    return {"keyboard": [[b]], "resize_keyboard": True, "is_persistent": True}


# ----------------------------- TEXTS -----------------------------
def t_intro():
    return (
        "⚠️ <b>MAKE PREMIUM POST</b> ⚠️\n\n"
        f"➡️ {sc('Send Me Your Post Text Now')} ✅\n"
        f"➡️ {sc('Normal Emojis')} → {sc('Premium Animated')} ✅\n"
        f"➡️ {sc('All Formatting Preserved')} ✅\n"
        f"🌀 /cancel {sc('to cancel')}"
    )


def t_btn_text(i, n):
    return (
        f"🔥 <b>BUTTON {i}/{n} — Send Button Text With An Emoji</b> ✅\n\n"
        f"➡️ <b>EXAMPLE :</b> 🇮🇳 {sc('Click Here')}\n"
        f"✅ {sc('Emoji')} → {sc('Premium Auto')} 💯"
    )


def t_btn_link(i, n):
    return f"🔗 <b>Now Send The Button Link ({i}/{n})</b> ✅\n\n🔥 (start with https)"


def t_colour():
    return (
        "👀 <b>CHOOSE BUTTON COLOUR</b> 🧑‍💻\n\n"
        "🟢 SUCCESS ➡️ Green ✅\n"
        "🔵 PRIMARY ➡️ Blue ✅\n"
        "🔴 DANGER ➡️ Red ✅\n"
        "⚪ NONE ➡️ No Colour ✅"
    )


# ----------------------------- STATE -----------------------------
STATE = {}                       # uid -> {"step": str, "d": dict}
LOCKS = defaultdict(asyncio.Lock)
TASKS = set()


def new_post(uid):
    STATE[uid] = {"step": "post_text", "d": {"buttons": [], "media": None}}


# --------------------------- POST FLOW ---------------------------
async def ask_media(chat, uid):
    STATE[uid]["step"] = "media_choice"
    await send(
        chat,
        "➡️ <b>TEXT SAVED!</b> ✅\n\n📲 <b>ADD MEDIA?</b> 💥",
        kb(
            [ib("📸 Add Photo", "media:photo", style="primary"),
             ib("🎬 Add Video", "media:video", style="success")],
            [ib("📁 Add File", "media:file", style="primary")],
            [ib("🚫 No Media", "media:none", style="danger")],
        ),
    )


async def ask_button(chat, uid):
    STATE[uid]["step"] = "btn_choice"
    await send(
        chat,
        "💀 <b>BUTTON ADD KARNA CHAHTE HO?</b> ✅",
        kb([ib("🟢 Add Button", "btn:add", style="success"),
            ib("🚫 No Button", "btn:none", style="danger")]),
    )


async def ask_count(chat, uid):
    STATE[uid]["step"] = "count"
    await send(
        chat,
        "🅼 <b>HOW MANY BUTTONS?</b> ✅\n\n"
        "✅ 1 - 3 ➡️ Free\n🤩 4 - 5 ➡️ VIP Access Only",
        kb(
            [ib(f"✅ {i}", f"cnt:{i}", style="success") for i in (1, 2, 3)],
            [ib(f"🔒 {i}", f"cnt:{i}", style="danger") for i in (4, 5)],
        ),
    )


async def ask_btn_text(chat, uid):
    d = STATE[uid]["d"]
    STATE[uid]["step"] = "btn_text"
    await send(chat, t_btn_text(len(d["buttons"]) + 1, d["total"]))


def post_markup(buttons):
    rows = [[btn(b["text"], url=b["url"], style=b["style"], icon=b["icon"])] for b in buttons]
    return {"inline_keyboard": rows} if rows else None


async def send_post(chat, d):
    text, ents = d["text"], d["entities"]
    markup = post_markup(d["buttons"])
    media = d.get("media")
    if media:
        kind, fid = media
        method = {"photo": "sendPhoto", "video": "sendVideo", "file": "sendDocument"}[kind]
        field = {"photo": "photo", "video": "video", "file": "document"}[kind]
        if len(text) <= 1024:
            await api.safe(method, chat_id=chat, **{field: fid}, caption=text,
                           caption_entities=ents or None, reply_markup=markup)
        else:
            await api.safe(method, chat_id=chat, **{field: fid})
            await api.safe("sendMessage", chat_id=chat, text=text, entities=ents or None,
                           reply_markup=markup, link_preview_options={"is_disabled": True})
    else:
        await api.safe("sendMessage", chat_id=chat, text=text, entities=ents or None,
                       reply_markup=markup, link_preview_options={"is_disabled": True})


async def finalize(chat, uid):
    d = STATE[uid]["d"]
    STATE[uid]["step"] = "working"
    stages = [
        (14, "BOOTING PREMIUM ENGINE..."), (28, "SCANNING EMOJIS"),
        (46, "CONVERTING TO PREMIUM"), (63, "APPLYING FORMATTING"),
        (81, "BUILDING BUTTONS"), (94, "FINALIZING POST"),
    ]

    def frame(p, s):
        full = int(p / 100 * 16)
        bar = "█" * full + "░" * (16 - full)
        return (f"🧿 · <b>{sc('Premium Engine Running')}....</b> · 🧿\n\n"
                f"[{bar}] <b>{p}%</b>\n⚡ {sc(s)}")

    m = await send(chat, frame(*stages[0]))
    mid = m["message_id"]
    for p, s in stages[1:]:
        await asyncio.sleep(0.6)
        try:
            await edit(chat, mid, frame(p, s))
        except Exception:
            pass
    await asyncio.sleep(0.6)
    try:
        await edit(chat, mid,
                   f"✅ · <b>DONE</b> · ✅\n\n[{'█' * 16}] <b>100%</b>\n"
                   f"🔻 <i>post ready! sending now</i> 🚀")
    except Exception:
        pass
    await send_post(chat, d)
    await send(chat,
               f"✅ · <b>{sc('post created!')}</b>\n\n"
               f"📢 {sc('forward wherever you want')} 🔻\n"
               f"🎁 {sc('share on channels & groups')}")
    STATE.pop(uid, None)


# ------------------------ MESSAGE HANDLER ------------------------
async def on_message(m):
    if m["chat"]["type"] != "private":
        return
    u = m["from"]
    uid, chat = u["id"], m["chat"]["id"]
    add_user(u)
    text = m.get("text")
    ents = m.get("entities", [])
    st = STATE.get(uid)
    step = st["step"] if st else ""

    # ---- commands
    if text and text.startswith("/"):
        parts = text.split()
        cmd = parts[0].split("@")[0].lower()
        if cmd == "/start":
            STATE.pop(uid, None)
            await send(chat, f"👋 <b>Welcome {html.escape(u.get('first_name', ''))}!</b>\n\n"
                             f"✨ {sc('Press')} <b>MAKE POST</b> {sc('to create a premium post')}",
                       main_kb())
            return
        if cmd == "/cancel":
            STATE.pop(uid, None)
            await send(chat, f"❌ <b>{sc('Cancelled')}</b>", main_kb())
            return
        if cmd == "/admin" and is_admin(uid):
            STATE.pop(uid, None)
            await send(chat, admin_text(), admin_kb())
            return
        if cmd in ("/vip", "/unvip") and is_admin(uid) and len(parts) > 1 and parts[1].isdigit():
            db.execute("UPDATE users SET vip=? WHERE id=?", (1 if cmd == "/vip" else 0, int(parts[1])))
            db.commit()
            await send(chat, "✅ Done")
            return
        if cmd == "/delemoji" and is_admin(uid):
            n = 0
            for _, _, k in find_emojis(text[len(parts[0]):]):
                db.execute("DELETE FROM emojis WHERE normal=?", (k,))
                n += 1
            db.commit()
            reload_emoji()
            await send(chat, f"🗑 Removed {n}")
            return
        return

    # ---- admin states
    if step.startswith("adm_") and is_admin(uid):
        await admin_message(m, uid, chat, step)
        return

    # ---- MAKE POST pressed
    if text and text.strip() in mp_labels():
        new_post(uid)
        await send(chat, t_intro())
        return

    if not st:
        await send(chat, f"✨ {sc('Press')} <b>MAKE POST</b>", main_kb())
        return

    d = st["d"]

    if step == "post_text":
        if not text:
            await send(chat, f"⚠️ {sc('Send Me Your Post Text Now')}")
            return
        d["text"] = text
        d["entities"] = apply_premium(text, ents)
        await ask_media(chat, uid)

    elif step in ("wait_photo", "wait_video", "wait_file"):
        kind = step.split("_")[1]
        fid = None
        if kind == "photo" and m.get("photo"):
            fid = m["photo"][-1]["file_id"]
        elif kind == "video" and m.get("video"):
            fid = m["video"]["file_id"]
        elif kind == "file" and m.get("document"):
            fid = m["document"]["file_id"]
        if not fid:
            await send(chat, f"⚠️ {sc('Please send a valid ' + kind)}")
            return
        d["media"] = (kind, fid)
        await ask_button(chat, uid)

    elif step == "btn_text":
        if not text:
            await send(chat, f"⚠️ {sc('Send button text')}")
            return
        icon, rest = auto_icon(text, ents)
        d["cur"] = {"text": rest or "Open", "icon": icon}
        st["step"] = "btn_link"
        await send(chat, t_btn_link(len(d["buttons"]) + 1, d["total"]))

    elif step == "btn_link":
        link = (text or "").strip()
        if not re.match(r"^(https?://|tg://)\S+$", link):
            await send(chat, "❌ <b>Link must start with https</b>")
            return
        d["cur"]["url"] = link
        st["step"] = "btn_color"
        await send(
            chat, t_colour(),
            kb([ib("🟢 SUCCESS (green)", "col:success", style="success")],
               [ib("🔵 PRIMARY (blue)", "col:primary", style="primary")],
               [ib("🔴 DANGER (red)", "col:danger", style="danger")],
               [btn("⚪ NO COLOUR (plain)", "col:none")]),
        )


# ------------------------ CALLBACK HANDLER -----------------------
async def on_cb(q):
    uid = q["from"]["id"]
    data = q.get("data", "")
    msg = q.get("message")
    if not msg:
        return
    chat, mid = msg["chat"]["id"], msg["message_id"]

    if data.startswith("adm:"):
        if is_admin(uid):
            await admin_cb(q, uid, chat, mid, data)
        else:
            await answer(q)
        return

    st = STATE.get(uid)
    if not st:
        await answer(q, "Session expired. Press MAKE POST again.", True)
        return
    d, step = st["d"], st["step"]

    if data.startswith("media:") and step == "media_choice":
        kind = data.split(":")[1]
        await answer(q)
        await clear_kb(chat, mid)
        if kind == "none":
            await ask_button(chat, uid)
        else:
            st["step"] = f"wait_{kind}"
            names = {"photo": "📸 SEND YOUR PHOTO NOW", "video": "🎬 SEND YOUR VIDEO NOW",
                     "file": "📁 SEND YOUR FILE NOW"}
            await send(chat, f"<b>{names[kind]}</b> ✅")

    elif data.startswith("btn:") and step == "btn_choice":
        await answer(q)
        await clear_kb(chat, mid)
        if data == "btn:add":
            await ask_count(chat, uid)
        else:
            await finalize(chat, uid)

    elif data.startswith("cnt:") and step == "count":
        n = int(data.split(":")[1])
        if n > FREE_BUTTONS and not is_vip(uid):
            await answer(q, "🔒 VIP Access Only", True)
            return
        await answer(q)
        await clear_kb(chat, mid)
        d["total"] = min(n, MAX_BUTTONS)
        await ask_btn_text(chat, uid)

    elif data.startswith("col:") and step == "btn_color":
        await answer(q)
        await clear_kb(chat, mid)
        colour = data.split(":")[1]
        cur = d.pop("cur")
        d["buttons"].append({
            "text": cur["text"], "icon": cur["icon"], "url": cur["url"],
            "style": None if colour == "none" else colour,
        })
        if len(d["buttons"]) < d["total"]:
            await ask_btn_text(chat, uid)
        else:
            await finalize(chat, uid)
    else:
        await answer(q)


# --------------------------- ADMIN PANEL --------------------------
def admin_text():
    return "⚙️ <b>ADMIN PANEL</b> ⚙️\n\n👇 Choose an option"


def admin_kb():
    return kb(
        [ib("👥 Total User", "adm:users", style="primary")],
        [ib("✨ Pick Emoji", "adm:emoji", style="success")],
        [ib("🔘 Change Make Post Button", "adm:mp", style="danger")],
    )


def back_kb():
    return kb([ib("⬅️ Back", "adm:home")])


def emoji_panel_text():
    n = db.execute("SELECT COUNT(*) FROM emojis").fetchone()[0]
    return (
        "✨ <b>PICK EMOJI</b> ✨\n\n"
        "➡️ Send me any <b>Premium emoji</b> (one or many in a single message)\n"
        "➡️ It will be saved, and that normal emoji turns into this premium emoji "
        "in every bot message &amp; post\n"
        "➡️ Same normal emoji sent again = replaced with the new one\n\n"
        f"💾 <b>Saved:</b> {n}\n"
        "🌀 /delemoji 👍 — remove one"
    )


def emoji_kb():
    return kb(
        [ib("📋 List", "adm:list", style="primary"), ib("🗑 Clear All", "adm:clear", style="danger")],
        [ib("⬅️ Back", "adm:home")],
    )


async def admin_cb(q, uid, chat, mid, data):
    act = data.split(":")[1]
    await answer(q)
    if act == "home":
        STATE.pop(uid, None)
        await edit(chat, mid, admin_text(), admin_kb())
    elif act == "users":
        total = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        vip = db.execute("SELECT COUNT(*) FROM users WHERE vip=1").fetchone()[0]
        today = db.execute("SELECT COUNT(*) FROM users WHERE joined>=?",
                           (int(time.time()) - 86400,)).fetchone()[0]
        await edit(chat, mid,
                   f"👥 <b>TOTAL USER:</b> <code>{total}</code>\n\n"
                   f"🆕 Last 24h: <code>{today}</code>\n👑 VIP: <code>{vip}</code>",
                   back_kb())
    elif act == "emoji":
        STATE[uid] = {"step": "adm_emoji", "d": {}}
        await edit(chat, mid, emoji_panel_text(), emoji_kb())
    elif act == "list":
        rows = db.execute("SELECT normal, custom_id FROM emojis").fetchall()
        if not rows:
            await send(chat, "📭 Nothing saved yet")
            return
        for i in range(0, len(rows), 40):
            lines = [f'{n} ➡️ <tg-emoji emoji-id="{c}">{n}</tg-emoji>' for n, c in rows[i:i + 40]]
            await send(chat, "\n".join(lines), raw=True)
    elif act == "clear":
        await edit(chat, mid, "⚠️ <b>Delete ALL saved premium emojis?</b>",
                   kb([ib("✅ Yes, clear", "adm:clear2", style="danger"),
                       ib("❌ Cancel", "adm:emoji", style="primary")]))
    elif act == "clear2":
        db.execute("DELETE FROM emojis")
        db.commit()
        reload_emoji()
        await edit(chat, mid, "🗑 <b>All emojis cleared</b>", back_kb())
    elif act == "mp":
        STATE[uid] = {"step": "adm_mp", "d": {}}
        cur = html.escape(get_setting("mp_label", "MAKE POST"))
        await edit(
            chat, mid,
            "🔘 <b>CHANGE MAKE POST BUTTON</b>\n\n"
            f"Current: <b>{cur}</b>\n\n"
            "➡️ Send the new button text\n"
            "➡️ Put a <b>Premium emoji</b> in it and it becomes the button icon\n"
            "   Example: ⚡ GET POST",
            kb([ib("♻️ Reset Default", "adm:mpreset", style="danger")], [ib("⬅️ Back", "adm:home")]),
        )
    elif act == "mpreset":
        set_mp("MAKE POST", "")
        STATE.pop(uid, None)
        await send(chat, "✅ <b>Button reset</b>", main_kb())


def set_mp(label, icon):
    old = get_setting("mp_label", "MAKE POST")
    try:
        hist = json.loads(get_setting("mp_hist", "[]"))
    except Exception:
        hist = []
    if old not in hist:
        hist.append(old)
    set_setting("mp_hist", json.dumps(hist[-20:]))
    set_setting("mp_label", label)
    set_setting("mp_icon", icon)


async def admin_message(m, uid, chat, step):
    text = m.get("text") or ""
    ents = m.get("entities", [])

    if step == "adm_emoji":
        found = []
        for e in ents:
            if e["type"] == "custom_emoji":
                fb = norm(slice_u16(text, e["offset"], e["length"]))
                if fb:
                    found.append((fb, e["custom_emoji_id"]))
        st = m.get("sticker")
        if st and st.get("custom_emoji_id") and st.get("emoji"):
            found.append((norm(st["emoji"]), st["custom_emoji_id"]))
        if not found:
            await send(chat, "⚠️ Send a <b>Premium emoji</b> (animated one)")
            return
        for fb, cid in found:
            db.execute("INSERT OR REPLACE INTO emojis(normal,custom_id) VALUES(?,?)", (fb, cid))
        db.commit()
        reload_emoji()
        prev = " ".join(f'<tg-emoji emoji-id="{c}">{f}</tg-emoji>' for f, c in found[:30])
        await send(chat, f"✅ <b>Saved {len(found)} premium emoji</b>\n\n{prev}\n\n"
                         "Send more, or press Back.", emoji_kb(), raw=True)

    elif step == "adm_mp":
        if not text:
            await send(chat, "⚠️ Send text")
            return
        icon, label = "", text
        cust = [e for e in ents if e["type"] == "custom_emoji"]
        if cust:
            e = cust[0]
            icon = e["custom_emoji_id"]
            b = text.encode("utf-16-le")
            label = (b[:e["offset"] * 2] + b[(e["offset"] + e["length"]) * 2:]).decode("utf-16-le", "ignore")
        else:
            i2, rest = auto_icon(text)
            if i2:
                icon, label = i2, rest
        label = label.strip() or "MAKE POST"
        set_mp(label, icon)
        STATE.pop(uid, None)
        await send(chat, f"✅ <b>Make Post button updated</b>\n\n"
                         f"{html.escape(label)}\n\n"
                         "Users get the new button when they press /start.", main_kb())


# ----------------------------- RUNNER ----------------------------
async def handle(u):
    uid = None
    try:
        if "message" in u:
            uid = u["message"]["from"]["id"]
        elif "callback_query" in u:
            uid = u["callback_query"]["from"]["id"]
        else:
            return
        async with LOCKS[uid]:
            if "message" in u:
                await on_message(u["message"])
            else:
                await on_cb(u["callback_query"])
    except Exception:
        log.exception("update error")


async def main():
    api.s = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=75))
    reload_emoji()
    await api.call("deleteWebhook")
    me = await api.call("getMe")
    log.info("Bot started: @%s", me.get("username"))
    offset = 0
    while True:
        try:
            ups = await api.call("getUpdates", offset=offset, timeout=30,
                                 allowed_updates=["message", "callback_query"])
        except Exception as e:
            log.warning("poll error: %s", e)
            await asyncio.sleep(3)
            continue
        for u in ups:
            offset = u["update_id"] + 1
            t = asyncio.create_task(handle(u))
            TASKS.add(t)
            t.add_done_callback(TASKS.discard)


if __name__ == "__main__":
    asyncio.run(main())
