# -*- coding: utf-8 -*-
"""
Bot Hosting — SHIYAM Edition (Updated)

নতুন ফিচার:
  • Menu button রঙিন (নীল) + 📁 Manage Files লাল  (Bot API button style)
  • Admin Panel: Menu Button Edit / Menu Visibility (hide-unhide) / Pick Emoji (Premium emoji)
  • সুন্দর টেবিল-স্টাইল মেসেজ (HTML)
  • Manage Files: সব ফাইল একসাথে + Start/Stop/Restart/Logs/Delete
  • Database মেনু: ফাইল সিলেক্ট -> Download DB / Cancel
  • Update Channel / Support সেট করার অপশন
  • Plan wizard, Subscription add/remove, মেয়াদ শেষ হলে অটো নোটিফিকেশন + Renew বাটন

সিক্রেট (BOT_TOKEN, Binance key) .env ফাইল বা Environment Variable থেকে পড়া হয়।
"""
import atexit
import hashlib
import hmac
import html
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from datetime import datetime, timedelta
from threading import Thread

import psutil
import requests
import telebot
from flask import Flask
from telebot import types
from telebot.apihelper import ApiTelegramException

# ════════════════════════════════════════════════════════════════
#  CONFIG  (.env / environment variables)
# ════════════════════════════════════════════════════════════════
BASE_DIR = os.path.abspath(os.path.dirname(__file__))


def _load_env(path):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env(os.path.join(BASE_DIR, ".env"))


def _env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


TOKEN = os.environ.get("BOT_TOKEN", "9044762171:AAF69Rhel0fqMq6KmRW9JbWQodScedHYrvo").strip()
OWNER_ID = _env_int("OWNER_ID", 5747820322)
ADMIN_ID = _env_int("ADMIN_ID", OWNER_ID)
YOUR_USERNAME = os.environ.get("OWNER_USERNAME", "@SOUROV_SCRT")
UPDATE_CHANNEL = os.environ.get("UPDATE_CHANNEL", "https://t.me/shiyam744")

BINANCE_API_KEY = os.environ.get("BINANCE_API_KEY", "").strip()
BINANCE_SECRET_KEY = os.environ.get("BINANCE_SECRET_KEY", "").strip()
BINANCE_PAY_ID = os.environ.get("BINANCE_PAY_ID", "").strip()
try:
    USDT_BDT_RATE = float(os.environ.get("USDT_BDT_RATE", "120"))
except ValueError:
    USDT_BDT_RATE = 120.0

FREE_USER_LIMIT = 0
SUBSCRIBED_USER_LIMIT = 15  # প্ল্যানে file_limit না থাকলে এটা ব্যবহার হবে
ADMIN_LIMIT = 999
OWNER_LIMIT = float("inf")
REMINDER_DAYS = 3  # মেয়াদ শেষের কত দিন আগে রিমাইন্ডার যাবে

if not TOKEN:
    print("❌ BOT_TOKEN পাওয়া যায়নি! .env ফাইলে BOT_TOKEN=... দিন।")
    sys.exit(1)

UPLOAD_BOTS_DIR = os.path.join(BASE_DIR, "upload_bots")
IROTECH_DIR = os.path.join(BASE_DIR, "inf")
DATABASE_PATH = os.path.join(IROTECH_DIR, "bot_data.db")
os.makedirs(UPLOAD_BOTS_DIR, exist_ok=True)
os.makedirs(IROTECH_DIR, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("hostbot")

bot = telebot.TeleBot(TOKEN, parse_mode="HTML")

# ── Flask keep-alive ───────────────────────────────────────────
app = Flask("keepalive")


@app.route("/")
def home():
    return "Hosting bot is running ✅"


def keep_alive():
    port = int(os.environ.get("PORT", 8080))
    t = Thread(
        target=lambda: app.run(host="0.0.0.0", port=port), daemon=True
    )
    t.start()
    logger.info("Flask keep-alive started on port %s", port)


# ════════════════════════════════════════════════════════════════
#  GLOBAL STATE
# ════════════════════════════════════════════════════════════════
bot_scripts = {}
user_subscriptions = {}  # uid -> {plan_name, expiry, file_limit, notice}
active_users = set()
admin_ids = {ADMIN_ID, OWNER_ID}
STATE = {}  # temp admin wizard data
SETTINGS = {}
EMOJI_MAP = {}  # normalized normal-emoji -> premium custom_emoji_id
MENU = {}  # key -> {label, icon, visible}
bot_locked = False

# ════════════════════════════════════════════════════════════════
#  DATABASE
# ════════════════════════════════════════════════════════════════
DB_LOCK = threading.Lock()


def db_exec(sql, params=(), fetch=None):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, timeout=20)
        try:
            cur = conn.execute(sql, params)
            if fetch == "all":
                res = cur.fetchall()
            elif fetch == "one":
                res = cur.fetchone()
            else:
                res = cur.lastrowid
            conn.commit()
            return res
        finally:
            conn.close()


def init_db():
    stmts = [
        "CREATE TABLE IF NOT EXISTS subscriptions (user_id INTEGER PRIMARY KEY, plan_name TEXT, expiry TEXT)",
        "CREATE TABLE IF NOT EXISTS user_files (user_id INTEGER, file_name TEXT, file_type TEXT, PRIMARY KEY (user_id, file_name))",
        "CREATE TABLE IF NOT EXISTS active_users (user_id INTEGER PRIMARY KEY)",
        "CREATE TABLE IF NOT EXISTS admins (user_id INTEGER PRIMARY KEY)",
        "CREATE TABLE IF NOT EXISTS plans (plan_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, file_limit INTEGER, price TEXT, duration INTEGER, buy_link TEXT)",
        "CREATE TABLE IF NOT EXISTS pending_payments (user_id INTEGER, plan_id INTEGER, paid_amount REAL, PRIMARY KEY (user_id, plan_id))",
        "CREATE TABLE IF NOT EXISTS used_txids (tx_id TEXT PRIMARY KEY)",
        "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)",
        "CREATE TABLE IF NOT EXISTS menu_buttons (key TEXT PRIMARY KEY, label TEXT, icon_id TEXT, visible INTEGER DEFAULT 1)",
        "CREATE TABLE IF NOT EXISTS premium_emojis (emoji TEXT PRIMARY KEY, custom_id TEXT)",
    ]
    for s in stmts:
        db_exec(s)
    # পুরনো ডাটাবেসের জন্য মাইগ্রেশন
    for s in (
        "ALTER TABLE subscriptions ADD COLUMN file_limit INTEGER",
        "ALTER TABLE subscriptions ADD COLUMN notice INTEGER DEFAULT 0",
    ):
        try:
            db_exec(s)
        except sqlite3.OperationalError:
            pass
    db_exec("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (OWNER_ID,))
    db_exec("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (ADMIN_ID,))


# ── settings ───────────────────────────────────────────────────
def get_setting(key, default=""):
    return SETTINGS.get(key, default)


def set_setting(key, value):
    db_exec(
        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value)
    )
    SETTINGS[key] = value


# ── subscriptions ──────────────────────────────────────────────
def save_subscription(user_id, plan_name, expiry, file_limit=None):
    db_exec(
        "INSERT OR REPLACE INTO subscriptions (user_id, plan_name, expiry, file_limit, notice) VALUES (?,?,?,?,0)",
        (user_id, plan_name, expiry.isoformat(), file_limit),
    )
    user_subscriptions[user_id] = {
        "plan_name": plan_name,
        "expiry": expiry,
        "file_limit": file_limit,
        "notice": 0,
    }


def remove_subscription_db(user_id):
    db_exec("DELETE FROM subscriptions WHERE user_id=?", (user_id,))
    user_subscriptions.pop(user_id, None)


def set_notice(user_id, n):
    db_exec("UPDATE subscriptions SET notice=? WHERE user_id=?", (n, user_id))
    if user_id in user_subscriptions:
        user_subscriptions[user_id]["notice"] = n


def active_sub(user_id):
    sub = user_subscriptions.get(user_id)
    if sub and sub["expiry"] > datetime.now():
        return sub
    return None


# ── plans ──────────────────────────────────────────────────────
def add_plan_db(name, file_limit, price, duration, buy_link):
    db_exec(
        "INSERT INTO plans (name, file_limit, price, duration, buy_link) VALUES (?,?,?,?,?)",
        (name, file_limit, price, duration, buy_link),
    )


def get_all_plans():
    return db_exec(
        "SELECT plan_id, name, file_limit, price, duration, buy_link FROM plans ORDER BY plan_id",
        fetch="all",
    )


def get_plan_by_id(plan_id):
    return db_exec(
        "SELECT plan_id, name, file_limit, price, duration, buy_link FROM plans WHERE plan_id=?",
        (plan_id,),
        fetch="one",
    )


def delete_plan_db(plan_id):
    db_exec("DELETE FROM plans WHERE plan_id=?", (plan_id,))


# ── payments ───────────────────────────────────────────────────
def get_pending_payment(user_id, plan_id):
    row = db_exec(
        "SELECT paid_amount FROM pending_payments WHERE user_id=? AND plan_id=?",
        (user_id, plan_id),
        fetch="one",
    )
    return row[0] if row else 0.0


def update_pending_payment(user_id, plan_id, amount):
    db_exec(
        "INSERT OR REPLACE INTO pending_payments (user_id, plan_id, paid_amount) VALUES (?,?,?)",
        (user_id, plan_id, amount),
    )


def clear_pending_payment(user_id, plan_id):
    db_exec(
        "DELETE FROM pending_payments WHERE user_id=? AND plan_id=?",
        (user_id, plan_id),
    )


def is_txid_used(tx_id):
    row = db_exec(
        "SELECT tx_id FROM used_txids WHERE tx_id=?",
        (str(tx_id).strip(),),
        fetch="one",
    )
    return row is not None


def add_used_txid(tx_id):
    db_exec(
        "INSERT OR IGNORE INTO used_txids (tx_id) VALUES (?)", (str(tx_id).strip(),)
    )


# ── user files ─────────────────────────────────────────────────
def save_user_file(user_id, file_name, file_type):
    db_exec(
        "INSERT OR REPLACE INTO user_files (user_id, file_name, file_type) VALUES (?,?,?)",
        (user_id, file_name, file_type),
    )


def remove_user_file_db(user_id, file_name):
    db_exec(
        "DELETE FROM user_files WHERE user_id=? AND file_name=?", (user_id, file_name)
    )


def get_user_files(user_id):
    return db_exec(
        "SELECT rowid, file_name, file_type FROM user_files WHERE user_id=? ORDER BY file_name COLLATE NOCASE",
        (user_id,),
        fetch="all",
    )


def get_all_files():
    return db_exec(
        "SELECT rowid, user_id, file_name, file_type FROM user_files", fetch="all"
    )


def get_file_rec(fid):
    """-> (fid, owner_id, file_name, file_type) or None"""
    try:
        fid = int(fid)
    except (TypeError, ValueError):
        return None
    return db_exec(
        "SELECT rowid, user_id, file_name, file_type FROM user_files WHERE rowid=?",
        (fid,),
        fetch="one",
    )


def add_active_user(user_id):
    active_users.add(user_id)
    db_exec("INSERT OR IGNORE INTO active_users (user_id) VALUES (?)", (user_id,))


# ── menu buttons & emoji ───────────────────────────────────────
MENU_DEFS = [
    # key, default label, keyboard row
    ("updates", "✨ 𝗨𝗽𝗱𝗮𝘁𝗲𝘀 𝗖𝗵𝗮𝗻𝗻𝗲𝗹 ✨", 0),
    ("upload", "🚀 𝗨𝗽𝗹𝗼𝗮𝗱 𝗙𝗶𝗹𝗲", 1),
    ("manage", "📁 𝗠𝗮𝗻𝗮𝗴𝗲 𝗙𝗶𝗹𝗲𝘀", 1),
    ("database", "🗄️ 𝗗𝗮𝘁𝗮𝗯𝗮𝘀𝗲", 2),
    ("plans", "💳 𝗩𝗶𝗲𝘄 𝗣𝗹𝗮𝗻𝘀", 2),
    ("speed", "⚡ 𝗦𝗽𝗲𝗲𝗱 & 𝗣𝗶𝗻𝗴", 3),
    ("stats", "📊 𝗕𝗼𝘁 𝗦𝘁𝗮𝘁𝘀", 3),
    ("terminal", "💻 𝗧𝗲𝗿𝗺𝗶𝗻𝗮𝗹 𝗖𝗺𝗱", 4),
    ("owner", "👑 𝗖𝗼𝗻𝘁𝗮𝗰𝘁 𝗢𝘄𝗻𝗲𝗿", 4),
    ("admin", "🛡️ 𝗔𝗱𝗺𝗶𝗻 𝗣𝗮𝗻𝗲𝗹", 5),
]
DEFAULT_LABEL = {k: d for k, d, _ in MENU_DEFS}


def load_menu():
    rows = {
        r[0]: r
        for r in db_exec(
            "SELECT key, label, icon_id, visible FROM menu_buttons", fetch="all"
        )
    }
    for key, default, _ in MENU_DEFS:
        r = rows.get(key)
        MENU[key] = {
            "label": r[1] if r and r[1] else default,
            "icon": r[2] if r else None,
            "visible": bool(r[3]) if r else True,
        }


def save_menu(key):
    m = MENU[key]
    db_exec(
        "INSERT OR REPLACE INTO menu_buttons (key, label, icon_id, visible) VALUES (?,?,?,?)",
        (key, m["label"], m["icon"], 1 if m["visible"] else 0),
    )


FE0F = "\ufe0f"


def norm_emoji(e):
    return e.replace(FE0F, "")


_EMOJI_RE = None


def rebuild_emoji_re():
    global _EMOJI_RE
    if not EMOJI_MAP:
        _EMOJI_RE = None
        return
    keys = sorted(EMOJI_MAP, key=len, reverse=True)
    _EMOJI_RE = re.compile("(" + "|".join(re.escape(k) for k in keys) + ")" + FE0F + "?")


def set_premium(emoji, custom_id):
    k = norm_emoji(emoji)
    db_exec(
        "INSERT OR REPLACE INTO premium_emojis (emoji, custom_id) VALUES (?,?)",
        (k, custom_id),
    )
    EMOJI_MAP[k] = custom_id
    rebuild_emoji_re()


def remove_premium(emoji):
    k = norm_emoji(emoji)
    db_exec("DELETE FROM premium_emojis WHERE emoji=?", (k,))
    EMOJI_MAP.pop(k, None)
    rebuild_emoji_re()


def clear_premium():
    db_exec("DELETE FROM premium_emojis")
    EMOJI_MAP.clear()
    rebuild_emoji_re()


def load_data():
    global bot_locked
    for uid, plan, expiry, flim, notice in db_exec(
        "SELECT user_id, plan_name, expiry, file_limit, notice FROM subscriptions",
        fetch="all",
    ):
        try:
            user_subscriptions[uid] = {
                "plan_name": plan or "Premium",
                "expiry": datetime.fromisoformat(expiry),
                "file_limit": flim,
                "notice": notice or 0,
            }
        except (ValueError, TypeError):
            logger.warning("Invalid expiry for user %s: %s", uid, expiry)
    active_users.update(
        u for (u,) in db_exec("SELECT user_id FROM active_users", fetch="all")
    )
    admin_ids.update(
        u for (u,) in db_exec("SELECT user_id FROM admins", fetch="all")
    )
    for k, v in db_exec("SELECT key, value FROM settings", fetch="all"):
        SETTINGS[k] = v
    SETTINGS.setdefault("update_channel", UPDATE_CHANNEL)
    SETTINGS.setdefault("support", YOUR_USERNAME)
    bot_locked = SETTINGS.get("locked") == "1"
    for e, cid in db_exec("SELECT emoji, custom_id FROM premium_emojis", fetch="all"):
        EMOJI_MAP[e] = cid
    rebuild_emoji_re()
    load_menu()


init_db()
load_data()

# ════════════════════════════════════════════════════════════════
#  TEXT / PREMIUM-EMOJI / TABLE HELPERS
# ════════════════════════════════════════════════════════════════
def esc(x):
    return html.escape(str(x), quote=False)


def code(x):
    return f"<code>{esc(x)}</code>"


_SKIP_RE = re.compile(r"(<code>.*?</code>|<pre>.*?</pre>|<a [^>]*>.*?</a>)", re.S)


def premiumize(text):
    """সাধারণ ইমোজিকে Premium emoji (<tg-emoji>) এ রূপান্তর করে"""
    if not _EMOJI_RE or not text:
        return text
    parts = _SKIP_RE.split(text)
    for i in range(0, len(parts), 2):
        parts[i] = _EMOJI_RE.sub(
            lambda m: f'<tg-emoji emoji-id="{EMOJI_MAP[m.group(1)]}">{m.group(0)}</tg-emoji>',
            parts[i],
        )
    return "".join(parts)


def strip_tgemoji(text):
    return re.sub(r"<tg-emoji[^>]*>(.*?)</tg-emoji>", r"\1", text, flags=re.S)


def split_leading_emoji(text):
    """বাটনের শুরুর ইমোজি Premium হলে (icon_id, বাকি লেখা) ফেরত দেয়"""
    if not EMOJI_MAP or not text:
        return None, text
    t = text.lstrip()
    for k in sorted(EMOJI_MAP, key=len, reverse=True):
        if t.startswith(k):
            rest = t[len(k):]
            if rest.startswith(FE0F):
                rest = rest[1:]
            rest = rest.strip()
            if rest:
                return EMOJI_MAP[k], rest
    return None, text


def core(s):
    """শুরু-শেষের ইমোজি/চিহ্ন বাদ দিয়ে তুলনার জন্য"""
    return re.sub(r"^[^\w]+|[^\w]+$", "", s or "").strip()


LINE = "━━━━━━━━━━━━━━━━━━━━"


def header(icon, title):
    return f"╭{LINE}╮\n   {icon} <b>{title}</b>\n╰{LINE}╯"


def table(icon, title, rows, note=None):
    """rows = [(emoji, label, value_html), ...]"""
    out = [header(icon, title), ""]
    n = len(rows)
    for i, (ic, label, val) in enumerate(rows):
        if n == 1:
            pre = "•"
        elif i == 0:
            pre = "┌"
        elif i == n - 1:
            pre = "└"
        else:
            pre = "├"
        out.append(f"{pre} {ic} <b>{label}</b> ➜ {val}")
    if note:
        out += ["", note]
    return "\n".join(out)


def fmt_dt(dt):
    return dt.strftime("%d %b %Y, %I:%M %p")


def fmt_limit(v):
    return "∞" if v == float("inf") else str(v)


# ── styled buttons (Bot API: style + icon_custom_emoji_id) ─────
class KB(types.KeyboardButton):
    def __init__(self, text, style=None, icon=None, **kw):
        super().__init__(text, **kw)
        self._style = style
        self._icon = icon
        self._orig_text = None

    def to_dict(self):
        d = super().to_dict()
        if self._style:
            d["style"] = self._style
        if self._icon:
            d["icon_custom_emoji_id"] = self._icon
        return d


class IB(types.InlineKeyboardButton):
    def __init__(self, text, style=None, icon=None, **kw):
        super().__init__(text, **kw)
        self._style = style
        self._icon = icon
        self._orig_text = None

    def to_dict(self):
        d = super().to_dict()
        if self._style:
            d["style"] = self._style
        if self._icon:
            d["icon_custom_emoji_id"] = self._icon
        return d


def ibtn(text, cb=None, url=None, style=None):
    icon, rest = split_leading_emoji(text)
    kw = {}
    if cb is not None:
        kw["callback_data"] = cb
    if url is not None:
        kw["url"] = url
    b = IB(rest if icon else text, style=style, icon=icon, **kw)
    b._orig_text = text if icon else None
    return b


def strip_icons(markup):
    """Premium icon সাপোর্ট না করলে fallback"""
    rows = getattr(markup, "keyboard", None) or []
    for row in rows:
        for b in row:
            if getattr(b, "_icon", None):
                b._icon = None
                if getattr(b, "_orig_text", None):
                    b.text = b._orig_text


_NO_RETRY = ("not modified", "blocked", "chat not found", "deactivated", "kicked")


def send(chat_id, text, markup=None, **kw):
    try:
        return bot.send_message(
            chat_id, premiumize(text), parse_mode="HTML", reply_markup=markup, **kw
        )
    except ApiTelegramException as e:
        if any(s in str(e).lower() for s in _NO_RETRY):
            raise
        logger.warning("send degraded: %s", e)
        strip_icons(markup)
        return bot.send_message(
            chat_id, strip_tgemoji(text), parse_mode="HTML", reply_markup=markup, **kw
        )


def edit(call, text, markup=None):
    cid, mid = call.message.chat.id, call.message.message_id
    try:
        bot.edit_message_text(
            premiumize(text), cid, mid, parse_mode="HTML", reply_markup=markup
        )
    except ApiTelegramException as e:
        if "not modified" in str(e).lower():
            return
        try:
            strip_icons(markup)
            bot.edit_message_text(
                strip_tgemoji(text), cid, mid, parse_mode="HTML", reply_markup=markup
            )
        except ApiTelegramException as e2:
            if "not modified" in str(e2).lower():
                return
            send(cid, text, markup)


def ack(call, text=None, alert=False):
    try:
        bot.answer_callback_query(call.id, text, show_alert=alert)
    except Exception:
        pass
    call.acked = True


def utf16_cut(text, units):
    """Telegram entity offset UTF-16 হিসেবে থাকে"""
    return text.encode("utf-16-le")[units * 2:].decode("utf-16-le")


def custom_emoji_ids(m):
    return [e.custom_emoji_id for e in (m.entities or []) if e.type == "custom_emoji"]


def parse_label(m):
    """নতুন নাম থেকে (name, premium_icon_id) বের করে"""
    text = m.text or ""
    ents = sorted(
        [e for e in (m.entities or []) if e.type == "custom_emoji"],
        key=lambda e: e.offset,
    )
    icon = None
    if ents and ents[0].offset == 0:
        icon = ents[0].custom_emoji_id
        text = utf16_cut(text, ents[0].length)
    return text.strip(), icon


# ── interactive step helper ────────────────────────────────────
def cancel_markup():
    mk = types.InlineKeyboardMarkup()
    mk.add(ibtn("❌ Cancel", cb="cancel", style="danger"))
    return mk


def ask(chat_id, prompt, handler, markup="default"):
    mk = cancel_markup() if markup == "default" else markup
    msg = send(chat_id, prompt, mk)

    def _wrapped(m):
        if m.content_type == "text" and (m.text or "").startswith("/"):
            if m.text.split()[0].split("@")[0] == "/start":
                logic_welcome(m)
            else:
                send(m.chat.id, "❌ <b>বাতিল করা হয়েছে।</b>")
            return
        try:
            handler(m)
        except Exception as e:
            logger.exception("step handler error")
            send(m.chat.id, f"❌ <b>Error:</b> {code(e)}")

    bot.register_next_step_handler(msg, _wrapped)


# ════════════════════════════════════════════════════════════════
#  PRICE / BINANCE
# ════════════════════════════════════════════════════════════════
def parse_price_to_usdt(price_str):
    price_clean = str(price_str).upper().strip()
    numbers = re.findall(r"[-+]?\d*\.\d+|\d+", price_clean)
    if not numbers:
        return 0.0, str(price_str)
    val = float(numbers[0])
    if "BDT" in price_clean or "TAKA" in price_clean or "TK" in price_clean or "৳" in price_clean:
        usdt = round(val / USDT_BDT_RATE, 2)
        return usdt, f"{price_str} (~{usdt} USDT)"
    return round(val, 2), f"{round(val, 2)} USDT"


def check_binance_payment(pay_order_id):
    if not BINANCE_API_KEY or not BINANCE_SECRET_KEY:
        return False, 0.0, "Binance API Key configured নেই।"
    endpoint = "https://api.binance.com/sapi/v1/pay/transactions"
    qs = f"timestamp={int(time.time() * 1000)}"
    sig = hmac.new(
        BINANCE_SECRET_KEY.encode(), qs.encode(), hashlib.sha256
    ).hexdigest()
    try:
        res = requests.get(
            f"{endpoint}?{qs}&signature={sig}",
            headers={"X-MBX-APIKEY": BINANCE_API_KEY},
            timeout=10,
        )
        if res.status_code == 200:
            data = res.json()
            txs = data.get("data", []) if isinstance(data, dict) else data
            for item in txs:
                oid = str(item.get("orderId", "") or item.get("transactionId", ""))
                if oid.strip() == str(pay_order_id).strip():
                    amount = float(item.get("amount", 0.0))
                    return True, amount, f"{amount} {item.get('currency', 'USDT')}"
            return False, 0.0, "এই Order/Transaction ID টি Binance Pay হিস্টোরিতে পাওয়া যায়নি।"
        logger.error("Binance Pay API Error: %s", res.text)
        return False, 0.0, "Binance Server Error বা API পারমিশন ইস্যু।"
    except Exception as e:
        logger.error("Binance Verification Error: %s", e)
        return False, 0.0, f"Error: {e}"


# ════════════════════════════════════════════════════════════════
#  MALWARE CHECK (আগের মতোই)
# ════════════════════════════════════════════════════════════════
MALWARE_SIGNATURES = [b"MZ", b"\x7fELF", b"\xfe\xed\xfa", b"\xce\xfa\xed\xfe", b"PK", b"Rar!"]
ENCRYPTED_FILE_INDICATORS = [b"openssl", b"encrypted", b"cipher", b"AES", b"DES", b"RSA", b"GPG", b"PGP"]
SUSPICIOUS_KEYWORDS = [
    b"ransomware", b"trojan", b"virus", b"malware", b"backdoor",
    b"exploit", b"payload", b"botnet", b"keylogger", b"rootkit",
]
SUSPICIOUS_EXT = (
    ".exe .dll .bat .cmd .scr .com .pif .application .gadget .msi .msp .hta "
    ".cpl .msc .jar .bin .deb .rpm .apk .app .dmg .iso .img"
).split()


def is_suspicious_file(content, name):
    if name.lower().endswith(tuple(SUSPICIOUS_EXT)):
        return True, f"Suspicious file extension: {name}"
    for sig in MALWARE_SIGNATURES:
        if content.startswith(sig):
            return True, f"Malware signature detected: {sig!r}"
    sample = content[:4096]
    for ind in ENCRYPTED_FILE_INDICATORS:
        if ind in sample:
            return True, f"Encrypted file indicator: {ind.decode('utf-8', 'ignore')}"
    text = sample.decode("utf-8", errors="ignore").lower()
    for kw in SUSPICIOUS_KEYWORDS:
        if kw.decode() in text:
            return True, f"Suspicious keyword found: {kw.decode()}"
    return False, "File appears safe"


def scan_file_for_malware(content, name, user_id):
    if user_id == OWNER_ID:
        return True, "Owner bypassed"
    bad, reason = is_suspicious_file(content, name)
    if bad:
        logger.warning("Malware in %s from %s: %s", name, user_id, reason)
        return False, f"Security violation: {reason}"
    return True, "OK"


# ════════════════════════════════════════════════════════════════
#  USER / SCRIPT HELPERS
# ════════════════════════════════════════════════════════════════
def get_user_folder(user_id):
    p = os.path.join(UPLOAD_BOTS_DIR, str(user_id))
    os.makedirs(p, exist_ok=True)
    return p


def get_user_file_limit(user_id):
    if user_id == OWNER_ID:
        return OWNER_LIMIT
    if user_id in admin_ids:
        return ADMIN_LIMIT
    sub = active_sub(user_id)
    if sub:
        return sub.get("file_limit") or SUBSCRIBED_USER_LIMIT
    return FREE_USER_LIMIT


def has_active_plan(user_id):
    return user_id in admin_ids or active_sub(user_id) is not None


def is_bot_running(owner_id, file_name):
    key = f"{owner_id}_{file_name}"
    info = bot_scripts.get(key)
    if info and info.get("process"):
        try:
            proc = psutil.Process(info["process"].pid)
            running = proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
            if not running:
                _close_log(info)
                bot_scripts.pop(key, None)
            return running
        except psutil.NoSuchProcess:
            bot_scripts.pop(key, None)
            return False
        except Exception:
            return False
    return False


def _close_log(info):
    lf = info.get("log_file")
    if lf and hasattr(lf, "close") and not lf.closed:
        try:
            lf.close()
        except Exception:
            pass


def kill_process_tree(info):
    try:
        _close_log(info)
        proc = info.get("process")
        if proc and getattr(proc, "pid", None):
            parent = psutil.Process(proc.pid)
            for child in parent.children(recursive=True):
                try:
                    child.terminate()
                except Exception:
                    pass
            try:
                parent.terminate()
            except Exception:
                pass
    except Exception as e:
        logger.error("kill error: %s", e)


def safe_filename(name):
    name = os.path.basename((name or "").replace("\\", "/"))
    name = re.sub(r"[^A-Za-z0-9._\-]", "_", name)
    return name.lstrip(".") or "file"


TELEGRAM_MODULES = {
    "telebot": "pyTelegramBotAPI", "telegram": "python-telegram-bot",
    "python_telegram_bot": "python-telegram-bot", "aiogram": "aiogram",
    "pyrogram": "pyrogram", "telethon": "telethon", "bs4": "beautifulsoup4",
    "requests": "requests", "pillow": "Pillow", "pil": "Pillow",
    "cv2": "opencv-python", "flask": "Flask", "psutil": "psutil",
    "dotenv": "python-dotenv", "yaml": "PyYAML", "sklearn": "scikit-learn",
    "dateutil": "python-dateutil",
}


def valid_pkg(name, is_js):
    if is_js:
        return bool(re.fullmatch(r"(@[A-Za-z0-9_.\-]+/)?[A-Za-z0-9][A-Za-z0-9_.\-]*", name))
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.\-]*", name))


def stop_script(owner_id, file_name):
    key = f"{owner_id}_{file_name}"
    info = bot_scripts.pop(key, None)
    if info:
        kill_process_tree(info)
        return True
    return False


def start_script(owner_id, file_name, ftype, notify_chat=None):
    """-> (ok, pid_or_error)"""
    if is_bot_running(owner_id, file_name):
        return False, "already running"
    folder = get_user_folder(owner_id)
    path = os.path.join(folder, file_name)
    if not os.path.exists(path):
        return False, "file missing"
    log_path = os.path.join(folder, f"{os.path.splitext(file_name)[0]}.log")
    try:
        log_file = open(log_path, "w", encoding="utf-8", errors="ignore")
        cmd = ["node", path] if ftype == "js" else [sys.executable, path]
        proc = subprocess.Popen(
            cmd, cwd=folder, stdout=log_file, stderr=log_file, stdin=subprocess.DEVNULL
        )
    except Exception as e:
        return False, str(e)
    bot_scripts[f"{owner_id}_{file_name}"] = {
        "process": proc, "log_file": log_file, "file_name": file_name,
        "script_owner_id": owner_id, "start_time": datetime.now(),
        "user_folder": folder, "type": ftype,
    }
    if notify_chat:
        Thread(
            target=monitor_and_guide_error,
            args=(proc, log_path, owner_id, file_name, notify_chat),
            daemon=True,
        ).start()
    return True, proc.pid


def monitor_and_guide_error(proc, log_path, owner_id, file_name, chat_id):
    time.sleep(3)
    if proc.poll() is None:
        return
    try:
        with open(log_path, "r", encoding="utf-8", errors="ignore") as f:
            log = f.read()
        row = db_exec(
            "SELECT rowid FROM user_files WHERE user_id=? AND file_name=?",
            (owner_id, file_name), fetch="one",
        )
        fid = row[0] if row else 0
        m_py = re.search(r"(?:ModuleNotFoundError|ImportError): No module named '(.+?)'", log)
        m_js = re.search(r"Cannot find module '(.+?)'", log)
        missing = None
        if m_py:
            missing = m_py.group(1).split(".")[0].strip("'\"")
        elif m_js:
            parts = m_js.group(1).strip("'\"").split("/")
            missing = "/".join(parts[:2]) if parts[0].startswith("@") else parts[0]
        mk = types.InlineKeyboardMarkup(row_width=1)
        if missing and valid_pkg(TELEGRAM_MODULES.get(missing.lower(), missing), file_name.endswith(".js")):
            pkg = TELEGRAM_MODULES.get(missing.lower(), missing)
            cmd = f"npm install {pkg}" if file_name.endswith(".js") else f"pip install {pkg}"
            text = table("⚠️", "ফাইল রান হয়নি", [
                ("📄", "File", code(file_name)),
                ("❌", "সমস্যা", f"{code(missing)} মডিউল মিসিং"),
                ("💻", "কমান্ড", code(cmd)),
            ], "👇 <i>নিচের বাটনে চাপ দিলে মডিউল ইনস্টল হয়ে ফাইল আবার চালু হবে</i>")
            mk.add(ibtn(f"📦 Install {pkg}", cb=f"im:{fid}:{pkg}"[:64], style="success"))
        else:
            text = table("⚠️", "Syntax / Runtime Error", [
                ("📄", "File", code(file_name)),
                ("❌", "সমস্যা", "কোডে ভুল পাওয়া গেছে"),
            ], "👇 <i>বিস্তারিত জানতে Logs দেখুন</i>")
        mk.add(ibtn("📜 View Error Logs", cb=f"fg:{fid}", style="primary"))
        send(chat_id, text, mk)
    except Exception as e:
        logger.error("monitor error: %s", e)


# ════════════════════════════════════════════════════════════════
#  MENU KEYBOARD
# ════════════════════════════════════════════════════════════════
def menu_render(key):
    m = MENU[key]
    label, icon = m["label"], m["icon"]
    if not icon:
        i2, rest = split_leading_emoji(label)
        if i2:
            icon, label = i2, rest
    return label, icon


def kbtn(key):
    label, icon = menu_render(key)
    style = "danger" if key == "manage" else "primary"  # Manage Files = লাল, বাকি = নীল
    b = KB(label, style=style, icon=icon)
    b._orig_text = MENU[key]["label"] if icon else None
    return b


def main_menu(user_id):
    mk = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    rows = {}
    for key, _, row in MENU_DEFS:
        if key == "admin":
            if user_id not in admin_ids:
                continue
        elif not MENU[key]["visible"]:
            continue
        rows.setdefault(row, []).append(key)
    for r in sorted(rows):
        mk.row(*[kbtn(k) for k in rows[r]])
    return mk


def send_menu(chat_id, user_id, text="🔄 <b>মেনু আপডেট হয়েছে</b>"):
    try:
        send(chat_id, text, main_menu(user_id))
        return True
    except Exception as e:
        strip = [main_menu(user_id)]
        logger.warning("menu send failed: %s", e)
        return False


def resolve_menu_key(text):
    c = core(text)
    if not c:
        return None
    for key, default, _ in MENU_DEFS:
        label, _icon = menu_render(key)
        if c in {core(label), core(MENU[key]["label"]), core(default)}:
            return key
    return None


# ════════════════════════════════════════════════════════════════
#  USER SCREENS
# ════════════════════════════════════════════════════════════════
def status_text(uid):
    if uid == OWNER_ID:
        return "👑 <b>Owner</b>"
    if uid in admin_ids:
        return "🛡️ <b>Admin</b>"
    sub = active_sub(uid)
    if sub:
        days = max(0, (sub["expiry"] - datetime.now()).days)
        return f"💎 <b>{esc(sub['plan_name'])}</b> • {days} দিন বাকি"
    return "🆓 <b>No Active Plan</b>"


def logic_welcome(message):
    uid = message.from_user.id
    chat = message.chat.id
    if bot_locked and uid not in admin_ids:
        send(chat, "⚠️ <b>Bot এখন Admin দ্বারা Lock করা আছে।</b>")
        return
    if uid not in active_users:
        add_active_user(uid)
    rows = [
        ("👤", "Name", esc(message.from_user.first_name or "User")),
        ("🆔", "User ID", code(uid)),
        ("🔰", "Status", status_text(uid)),
        ("📁", "Files", code(f"{len(get_user_files(uid))} / {fmt_limit(get_user_file_limit(uid))}")),
    ]
    sub = active_sub(uid)
    if sub and uid not in admin_ids:
        rows.append(("📅", "Expiry", code(fmt_dt(sub["expiry"]))))
    text = table(
        "✨", "Welcome", rows,
        "💡 <b>Python (.py) ও JS (.js) বট ২৪/৭ হোস্ট করুন</b>\n👇 <i>নিচের মেনু থেকে অপশন বেছে নিন</i>",
    )
    send(chat, text, main_menu(uid))


def locked_for(uid, chat):
    if bot_locked and uid not in admin_ids:
        send(chat, "⚠️ <b>Bot এখন Admin দ্বারা Lock করা আছে।</b>")
        return True
    return False


def support_url():
    s = (get_setting("support") or "").strip()
    return normalize_link(s) if s else None


def normalize_link(raw):
    raw = (raw or "").strip()
    if not raw:
        return None
    if raw.startswith("@") and re.fullmatch(r"@[A-Za-z0-9_]{4,}", raw):
        return "https://t.me/" + raw[1:]
    if raw.lower().startswith(("http://", "https://")):
        return raw
    if raw.lower().startswith("t.me/"):
        return "https://" + raw
    if re.fullmatch(r"[A-Za-z0-9_]{4,}", raw):
        return "https://t.me/" + raw
    return None


def logic_updates(m):
    link = get_setting("update_channel")
    if not link:
        send(m.chat.id, table("📢", "Updates Channel", [("ℹ️", "Status", "এখনো সেট করা হয়নি")]))
        return
    mk = types.InlineKeyboardMarkup()
    mk.add(ibtn("📢 Join Channel", url=link, style="primary"))
    send(m.chat.id, table("📢", "Updates Channel", [
        ("🔗", "Link", esc(link)),
    ], "🔔 <i>নতুন আপডেট ও অফার পেতে চ্যানেলে জয়েন করুন</i>"), mk)


def logic_owner(m):
    sup = get_setting("support")
    url = support_url()
    mk = types.InlineKeyboardMarkup()
    if url:
        mk.add(ibtn("💬 Contact Now", url=url, style="primary"))
    send(m.chat.id, table("👑", "Support", [
        ("👤", "Contact", esc(sup) if sup else "সেট করা নেই"),
    ], "🤝 <i>যেকোনো সমস্যায় আমাদের সাথে যোগাযোগ করুন</i>"), mk if url else None)


def logic_speed(m):
    t0 = time.time()
    try:
        bot.get_me()
    except Exception:
        pass
    ms = int((time.time() - t0) * 1000)
    send(m.chat.id, table("⚡", "Speed & Ping", [
        ("📡", "Latency", code(f"{ms} ms")),
        ("🖥️", "CPU", code(f"{psutil.cpu_percent(interval=0.3)}%")),
        ("🧠", "RAM", code(f"{psutil.virtual_memory().percent}%")),
        ("🟢", "Server", "<b>Active</b>"),
    ]))


def running_count():
    return sum(1 for k in list(bot_scripts) if bot_scripts.get(k) and is_bot_running(
        bot_scripts[k]["script_owner_id"], bot_scripts[k]["file_name"]))


def stats_text():
    now = datetime.now()
    subs = sum(1 for s in user_subscriptions.values() if s["expiry"] > now)
    total_files = len(get_all_files())
    return table("📊", "Bot Stats", [
        ("👥", "Users", code(len(active_users))),
        ("💎", "Active Subs", code(subs)),
        ("📁", "Total Files", code(total_files)),
        ("🟢", "Running", code(running_count())),
        ("🔐", "Bot Lock", "<b>Locked</b>" if bot_locked else "<b>Unlocked</b>"),
    ])


def logic_stats(m):
    send(m.chat.id, stats_text())


def logic_terminal(m):
    send(m.chat.id, table("💻", "Terminal", [
        ("🟢", "Status", "<b>Ready</b>"),
    ], "💡 <i>আউটপুট দেখতে 📁 Manage Files থেকে Logs খুলুন</i>"))


def logic_upload(m):
    uid = m.from_user.id
    if locked_for(uid, m.chat.id):
        return
    if not has_active_plan(uid):
        mk = types.InlineKeyboardMarkup()
        mk.add(ibtn("💳 View Plans & Buy", cb="plans", style="success"))
        send(m.chat.id, table("❌", "No Active Plan", [
            ("⚠️", "Status", "কোনো এক্টিভ প্ল্যান নেই"),
        ], "ফাইল আপলোড করতে আগে একটি প্ল্যান কিনুন 👇"), mk)
        return
    count = len(get_user_files(uid))
    limit = get_user_file_limit(uid)
    sub = active_sub(uid)
    plan = "Admin / Owner" if uid in admin_ids else sub["plan_name"]
    send(m.chat.id, table("🚀", "Upload File", [
        ("🔰", "Plan", f"<b>{esc(plan)}</b>"),
        ("📁", "Used", code(f"{count} / {fmt_limit(limit)}")),
        ("📄", "Supported", code(".py  •  .js")),
    ], "📤 <b>এখনই আপনার ফাইলটি এই চ্যাটে পাঠান</b>"))


# ── Manage Files ───────────────────────────────────────────────
def files_view(uid):
    files = get_user_files(uid)
    limit = get_user_file_limit(uid)
    if not files:
        return table("📁", "Manage Files", [
            ("📂", "Files", f"০ / {fmt_limit(limit)}"),
        ], "ℹ️ <i>এখনো কোনো ফাইল আপলোড করা হয়নি। 🚀 Upload File চাপুন।</i>"), None
    rows, running = [], 0
    for i, (fid, name, ft) in enumerate(files[:60], 1):
        r = is_bot_running(uid, name)
        running += 1 if r else 0
        rows.append(("🟢" if r else "🔴", f"{i}. {esc(name)}", code(f"{ft.upper()} • {'Running' if r else 'Stopped'}")))
    note = f"📦 <b>Total:</b> {len(files)}/{fmt_limit(limit)}  •  🟢 {running} Running  •  🔴 {len(files) - running} Stopped"
    if len(files) > 60:
        note += f"\n… আরও {len(files) - 60}টি ফাইল আছে"
    mk = types.InlineKeyboardMarkup(row_width=1)
    for fid, name, ft in files[:60]:
        r = is_bot_running(uid, name)
        mk.add(ibtn(f"{'🟢' if r else '🔴'} {name}", cb=f"fo:{fid}", style="success" if r else "danger"))
    mk.row(ibtn("▶️ Start All", cb="fa:start", style="success"), ibtn("🛑 Stop All", cb="fa:stop", style="danger"))
    mk.row(ibtn("🔄 Refresh", cb="fl", style="primary"))
    return table("📁", "Manage Files", rows, note), mk


def logic_manage(m):
    if locked_for(m.from_user.id, m.chat.id):
        return
    text, mk = files_view(m.from_user.id)
    send(m.chat.id, text, mk)


def file_panel(rec):
    fid, owner, name, ft = rec
    running = is_bot_running(owner, name)
    info = bot_scripts.get(f"{owner}_{name}")
    rows = [
        ("📄", "File", code(name)),
        ("🧩", "Type", code(ft.upper())),
        ("🚦", "Status", "🟢 <b>Running</b>" if running else "🔴 <b>Stopped</b>"),
    ]
    if running and info:
        up = datetime.now() - info["start_time"]
        h, rem = divmod(int(up.total_seconds()), 3600)
        rows.append(("🆔", "PID", code(info["process"].pid)))
        rows.append(("⏱️", "Uptime", code(f"{h}h {rem // 60}m")))
    mk = types.InlineKeyboardMarkup(row_width=2)
    if running:
        mk.add(ibtn("🛑 Stop", cb=f"fx:{fid}", style="danger"), ibtn("🔄 Restart", cb=f"fr:{fid}", style="primary"))
    else:
        mk.add(ibtn("▶️ Start", cb=f"fs:{fid}", style="success"))
    mk.add(ibtn("📜 Logs", cb=f"fg:{fid}", style="primary"), ibtn("🗄️ Database", cb=f"dbf:{fid}", style="primary"))
    mk.add(ibtn("🗑️ Delete", cb=f"fdel:{fid}", style="danger"), ibtn("⬅️ Back", cb="fl"))
    return table("📄", "File Control", rows), mk


def own_rec(call, fid):
    """ফাইলের মালিক বা অ্যাডমিন হলেই রেকর্ড ফেরত দেয়"""
    rec = get_file_rec(fid)
    if not rec:
        ack(call, "ফাইলটি পাওয়া যায়নি!", True)
        return None
    if rec[1] != call.from_user.id and call.from_user.id not in admin_ids:
        ack(call, "❌ এটি আপনার ফাইল নয়!", True)
        return None
    return rec


# ── Database screen ────────────────────────────────────────────
DB_EXTS = (".db", ".sqlite", ".sqlite3", ".json")
SKIP_DIRS = {"node_modules", "__pycache__", "venv", ".venv", ".git", "site-packages"}


def find_db_files(owner_id, file_name):
    folder = get_user_folder(owner_id)
    refs = set()
    try:
        with open(os.path.join(folder, file_name), encoding="utf-8", errors="ignore") as f:
            for r in re.findall(r"[\w\-./\\]+\.(?:db|sqlite3?|json)\b", f.read(), re.I):
                refs.add(os.path.basename(r.replace("\\", "/")))
    except OSError:
        pass
    all_db, referenced = [], []
    base_depth = folder.rstrip(os.sep).count(os.sep)
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        if root.count(os.sep) - base_depth >= 3:
            dirs[:] = []
        for fn in files:
            low = fn.lower()
            if not low.endswith(DB_EXTS) or fn == file_name:
                continue
            p = os.path.join(root, fn)
            if fn in refs:
                referenced.append(p)
            elif low.endswith((".db", ".sqlite", ".sqlite3")):
                all_db.append(p)
    return referenced or all_db


def human_size(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def logic_database(m):
    uid = m.from_user.id
    if locked_for(uid, m.chat.id):
        return
    text, mk = db_list_view(uid)
    send(m.chat.id, text, mk)


def db_list_view(uid):
    files = get_user_files(uid)
    if not files:
        return table("🗄️", "Database", [("📂", "Files", "কোনো ফাইল নেই")],
                     "ℹ️ <i>আগে একটি ফাইল আপলোড করুন।</i>"), None
    rows = []
    mk = types.InlineKeyboardMarkup(row_width=1)
    for i, (fid, name, ft) in enumerate(files[:60], 1):
        n = len(find_db_files(uid, name))
        rows.append(("🗄️", f"{i}. {esc(name)}", code(f"{n} DB")))
        mk.add(ibtn(f"🗄️ {name}", cb=f"dbf:{fid}", style="primary"))
    return table("🗄️", "Database", rows, "👇 <b>যে ফাইলের Database নামাতে চান সেটি বেছে নিন</b>"), mk


def db_card(rec):
    fid, owner, name, ft = rec
    dbs = find_db_files(owner, name)
    mk = types.InlineKeyboardMarkup(row_width=2)
    if not dbs:
        mk.add(ibtn("⬅️ Back", cb="db"))
        return table("🗄️", "Database", [
            ("📄", "File", code(name)),
            ("❌", "Result", "কোনো Database পাওয়া যায়নি"),
        ], "ℹ️ <i>ফাইলটি রান হয়ে .db / .sqlite / .json তৈরি করলে এখানে দেখা যাবে।</i>"), mk
    rows = [("📄", "File", code(name))]
    for p in dbs[:10]:
        rows.append(("💾", esc(os.path.basename(p)), code(human_size(os.path.getsize(p)))))
    mk.add(ibtn("⬇️ Download DB", cb=f"dbd:{fid}", style="success"), ibtn("❌ Cancel", cb="dbc", style="danger"))
    return table("🗄️", "Database", rows, "📥 <b>Download DB চাপলে Database ফাইল পাঠানো হবে</b>"), mk


def send_db_files(chat_id, rec):
    fid, owner, name, ft = rec
    sent = 0
    for p in find_db_files(owner, name)[:10]:
        tmp_dir = tempfile.mkdtemp()
        try:
            dst = os.path.join(tmp_dir, os.path.basename(p))
            if p.lower().endswith((".db", ".sqlite", ".sqlite3")):
                try:  # নিরাপদ স্ন্যাপশট
                    src = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
                    out = sqlite3.connect(dst)
                    src.backup(out)
                    out.close()
                    src.close()
                except Exception:
                    shutil.copy2(p, dst)
            else:
                shutil.copy2(p, dst)
            if os.path.getsize(dst) > 49 * 1024 * 1024:
                send(chat_id, f"⚠️ {code(os.path.basename(p))} <b>৫০MB এর বেশি — পাঠানো যাচ্ছে না।</b>")
                continue
            with open(dst, "rb") as f:
                bot.send_document(
                    chat_id, f, visible_file_name=os.path.basename(p),
                    caption=premiumize(f"🗄️ <b>Database</b> • {code(name)}"), parse_mode="HTML",
                )
            sent += 1
        except Exception as e:
            logger.error("db send error: %s", e)
            send(chat_id, f"❌ {code(os.path.basename(p))} পাঠানো যায়নি।")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
    return sent


# ── Plans (user) ───────────────────────────────────────────────
def plan_card(plan):
    plan_id, name, limit, price, duration, link = plan
    usdt, fmt_price = parse_price_to_usdt(price)
    text = table("📦", esc(name), [
        ("📁", "File Limit", code(f"{limit} Files")),
        ("⏱️", "Duration", code(f"{duration} Days")),
        ("💰", "Price", code(fmt_price)),
        ("💛", "Binance Pay", code(f"{usdt} USDT")),
    ])
    mk = types.InlineKeyboardMarkup(row_width=1)
    mk.add(ibtn(f"🛒 Buy {name} ({usdt} USDT)", cb=f"buy:{plan_id}", style="success"))
    return text, mk


def logic_plans(chat_id):
    plans = get_all_plans()
    if not plans:
        send(chat_id, table("💳", "Hosting Plans", [("ℹ️", "Status", "বর্তমানে কোনো প্ল্যান নেই")]))
        return
    send(chat_id, header("💳", "Available Hosting Plans"))
    for p in plans:
        text, mk = plan_card(p)
        send(chat_id, text, mk)


# ════════════════════════════════════════════════════════════════
#  ADMIN: PANEL
# ════════════════════════════════════════════════════════════════
def admin_panel_view():
    text = table("🛡️", "Admin Control Panel", [
        ("👥", "Users", code(len(active_users))),
        ("💎", "Subs", code(sum(1 for s in user_subscriptions.values() if s["expiry"] > datetime.now()))),
        ("📦", "Plans", code(len(get_all_plans()))),
        ("🔐", "Lock", "<b>Locked</b>" if bot_locked else "<b>Unlocked</b>"),
    ], "👇 <i>একটি অপশন বেছে নিন</i>")
    mk = types.InlineKeyboardMarkup(row_width=2)
    mk.add(ibtn("➕ Add Plan", cb="adm:plan_add", style="success"), ibtn("🗑️ Manage Plans", cb="adm:plans", style="primary"))
    mk.add(ibtn("💎 Add Subscription", cb="adm:sub_add", style="success"), ibtn("❌ Remove Sub", cb="adm:sub_rm", style="danger"))
    mk.add(ibtn("🎛️ Menu Button Edit", cb="adm:menu_edit", style="primary"), ibtn("👁️ Menu Visibility", cb="adm:menu_vis", style="primary"))
    mk.add(ibtn("🎨 Pick Emoji", cb="pe:0", style="primary"), ibtn("📣 Broadcast", cb="adm:bc", style="primary"))
    mk.add(ibtn("📢 Set Update Channel", cb="adm:set_channel", style="primary"), ibtn("🆘 Set Support", cb="adm:set_support", style="primary"))
    mk.add(ibtn("👑 Add Admin", cb="adm:admin_add", style="success"), ibtn("➖ Remove Admin", cb="adm:admin_rm", style="danger"))
    mk.add(ibtn("🔐 Lock/Unlock", cb="adm:lock", style="primary"), ibtn("⚙️ Run All Scripts", cb="adm:runall", style="primary"))
    mk.add(ibtn("📊 Bot Stats", cb="adm:stats", style="primary"), ibtn("✖️ Close", cb="adm:close", style="danger"))
    return text, mk


def logic_admin(m):
    if m.from_user.id not in admin_ids:
        return
    text, mk = admin_panel_view()
    send(m.chat.id, text, mk)


# ════════════════════════════════════════════════════════════════
#  MAIN MENU / COMMAND / DOCUMENT HANDLERS
# ════════════════════════════════════════════════════════════════
MENU_ACTIONS = {
    "updates": logic_updates,
    "upload": logic_upload,
    "manage": logic_manage,
    "database": logic_database,
    "plans": lambda m: logic_plans(m.chat.id),
    "speed": logic_speed,
    "stats": logic_stats,
    "terminal": logic_terminal,
    "owner": logic_owner,
    "admin": logic_admin,
}


@bot.message_handler(commands=["start"])
def start_cmd(message):
    logic_welcome(message)


@bot.message_handler(content_types=["document"])
def handle_file_upload_doc(message):
    uid, chat = message.from_user.id, message.chat.id
    if locked_for(uid, chat):
        return
    if not has_active_plan(uid):
        mk = types.InlineKeyboardMarkup()
        mk.add(ibtn("💳 View Plans & Buy", cb="plans", style="success"))
        send(chat, table("❌", "No Active Plan", [("⚠️", "Status", "ফাইল আপলোড করতে প্ল্যান কিনুন")]), mk)
        return
    doc = message.document
    file_name = safe_filename(doc.file_name)
    ext = os.path.splitext(file_name)[1].lower()
    if ext not in (".py", ".js"):
        send(chat, table("⚠️", "Unsupported File", [("📄", "Supported", code(".py  •  .js"))]))
        return
    existing = {n for _, n, _ in get_user_files(uid)}
    if file_name not in existing and len(existing) >= get_user_file_limit(uid):
        send(chat, table("🚫", "Limit Reached", [
            ("📁", "Files", code(f"{len(existing)} / {fmt_limit(get_user_file_limit(uid))}")),
        ], "পুরনো ফাইল ডিলিট করুন অথবা বড় প্ল্যান নিন।"))
        return
    wait = send(chat, f"⏳ <b>Downloading</b> {code(file_name)} …")
    try:
        info = bot.get_file(doc.file_id)
        content = bot.download_file(info.file_path)
        if uid != OWNER_ID:
            ok, reason = scan_file_for_malware(content, file_name, uid)
            if not ok:
                bot.edit_message_text(
                    premiumize(table("🚨", "Security Alert", [("⚠️", "Reason", esc(reason))])),
                    chat, wait.message_id, parse_mode="HTML")
                return
        stop_script(uid, file_name)
        path = os.path.join(get_user_folder(uid), file_name)
        with open(path, "wb") as f:
            f.write(content)
        ftype = "js" if ext == ".js" else "py"
        save_user_file(uid, file_name, ftype)
        ok, res = start_script(uid, file_name, ftype, notify_chat=chat)
        mk = types.InlineKeyboardMarkup()
        mk.add(ibtn("📁 Manage Files", cb="fl", style="danger"))
        text = table("✅", "Upload Successful", [
            ("📄", "File", code(file_name)),
            ("🧩", "Type", code(ftype.upper())),
            ("🚀", "Status", f"<b>Started</b> • PID {code(res)}" if ok else f"❌ {esc(res)}"),
        ])
        bot.edit_message_text(premiumize(text), chat, wait.message_id, parse_mode="HTML",
                              reply_markup=mk)
    except Exception as e:
        logger.exception("upload error")
        send(chat, f"❌ <b>Error:</b> {code(e)}")


@bot.message_handler(func=lambda m: m.content_type == "text" and resolve_menu_key(m.text or "") is not None)
def handle_main_buttons(message):
    key = resolve_menu_key(message.text)
    uid = message.from_user.id
    if key == "admin":
        if uid not in admin_ids:
            return
    elif not MENU[key]["visible"] and uid not in admin_ids:
        send_menu(message.chat.id, uid, "ℹ️ <b>এই অপশনটি এখন বন্ধ আছে।</b> মেনু রিফ্রেশ করা হলো 👇")
        return
    if uid not in active_users:
        add_active_user(uid)
    MENU_ACTIONS[key](message)


# ════════════════════════════════════════════════════════════════
#  CALLBACK ROUTER
# ════════════════════════════════════════════════════════════════
CB = {}


def cb(prefix, admin=False, owner=False):
    def deco(fn):
        CB[prefix] = (fn, admin, owner)
        return fn
    return deco


@bot.callback_query_handler(func=lambda c: True)
def on_callback(call):
    prefix, _, arg = (call.data or "").partition(":")
    entry = CB.get(prefix)
    if not entry:
        ack(call)
        return
    fn, need_admin, need_owner = entry
    uid = call.from_user.id
    if need_owner and uid != OWNER_ID:
        ack(call, "শুধু Owner পারবে!", True)
        return
    if need_admin and uid not in admin_ids:
        ack(call, "শুধু Admin পারবে!", True)
        return
    try:
        fn(call, arg)
    except Exception:
        logger.exception("callback error: %s", call.data)
    if not getattr(call, "acked", False):
        ack(call)


@cb("noop")
def cb_noop(call, arg):
    pass


@cb("cancel")
def cb_cancel(call, arg):
    bot.clear_step_handler_by_chat_id(call.message.chat.id)
    edit(call, "❌ <b>বাতিল করা হয়েছে।</b>")


# ── user: plans / buy ──────────────────────────────────────────
@cb("plans")
def cb_plans(call, arg):
    logic_plans(call.message.chat.id)


@cb("buy")
def cb_buy(call, arg):
    uid = call.from_user.id
    plan = get_plan_by_id(arg)
    if not plan:
        ack(call, "Plan পাওয়া যায়নি!", True)
        return
    plan_id, name, limit, price, duration, _ = plan
    usdt, fmt_price = parse_price_to_usdt(price)
    paid = get_pending_payment(uid, plan_id)
    due = max(0.0, round(usdt - paid, 2))
    rows = [
        ("📌", "Plan", f"<b>{esc(name)}</b>"),
        ("💰", "Total", f"{code(f'{usdt} USDT')} ({esc(fmt_price)})"),
        ("⏱️", "Duration", code(f"{duration} Days")),
    ]
    if paid > 0:
        rows.append(("✅", "আগে জমা", code(f"{paid} USDT")))
    rows.append(("⚠️", "এখন দিন", code(f"{due} USDT")))
    rows.append(("🔸", "Binance Pay ID", code(BINANCE_PAY_ID or "N/A")))
    note = ("👇 <b>পেমেন্টের নিয়ম</b>\n"
            "1️⃣ Binance App ➜ <b>Pay</b> ➜ <b>Send</b>\n"
            f"2️⃣ ঠিক {code(f'{due} USDT')} উপরের Pay ID-তে পাঠান\n"
            "3️⃣ পেমেন্ট শেষে <b>Order ID</b> নিচের বাটনে জমা দিন")
    mk = types.InlineKeyboardMarkup(row_width=1)
    mk.add(ibtn("🔍 Order ID / TxID জমা দিন", cb=f"tx:{plan_id}", style="success"))
    send(call.message.chat.id, table("💛", "Binance Pay", rows, note), mk)


@cb("tx")
def cb_tx(call, arg):
    plan_id = int(arg)
    ask(call.message.chat.id, "📩 <b>আপনার Binance Pay এর Order ID / Transaction ID লিখে পাঠান:</b>",
        lambda m: process_binance_txid(m, plan_id))


def process_binance_txid(message, plan_id):
    uid = message.from_user.id
    chat = message.chat.id
    pay_id = (message.text or "").strip()
    plan = get_plan_by_id(plan_id)
    if not plan or not pay_id:
        send(chat, "❌ <b>প্ল্যান বা ID পাওয়া যায়নি!</b>")
        return
    plan_id, name, limit, price, duration, _ = plan
    usdt, fmt_price = parse_price_to_usdt(price)
    if is_txid_used(pay_id):
        send(chat, table("❌", "Already Used", [("📑", "Order ID", code(pay_id))],
                         "এই ID আগেই ব্যবহার হয়েছে। নতুন পেমেন্টের ID দিন।"))
        return
    wait = send(chat, "⏳ <b>Binance Pay ভেরিফাই করা হচ্ছে…</b>")
    ok, new_amt, info = check_binance_payment(pay_id)

    def show(text):
        try:
            bot.edit_message_text(premiumize(text), chat, wait.message_id, parse_mode="HTML")
        except Exception:
            send(chat, text)

    if not ok:
        show(table("❌", "Verify Failed", [("⚠️", "কারণ", esc(info))],
                   "সঠিক Order ID দিয়ে আবার চেষ্টা করুন বা Support-এ যোগাযোগ করুন।"))
        return
    add_used_txid(pay_id)
    total = round(get_pending_payment(uid, plan_id) + new_amt, 2)
    if total < usdt:
        update_pending_payment(uid, plan_id, total)
        show(table("⚠️", "Partial Payment", [
            ("📌", "Plan", f"<b>{esc(name)}</b>"),
            ("💰", "মোট দাম", code(f"{usdt} USDT")),
            ("✅", "জমা হয়েছে", code(f"{total} USDT")),
            ("❌", "বাকি", code(f"{round(usdt - total, 2)} USDT")),
        ], f"বাকি টাকা Pay ID {code(BINANCE_PAY_ID)} -তে পাঠিয়ে নতুন Order ID জমা দিন।"))
        return
    clear_pending_payment(uid, plan_id)
    expiry = datetime.now() + timedelta(days=duration)
    save_subscription(uid, name, expiry, limit)
    show(table("🎉", "Payment Verified", [
        ("💎", "Plan", f"<b>{esc(name)}</b>"),
        ("💰", "Paid", code(f"{total} USDT")),
        ("📁", "File Limit", code(limit)),
        ("📅", "Expiry", code(fmt_dt(expiry))),
    ], "🚀 <b>সাবস্ক্রিপশন চালু হয়েছে! এখন ফাইল আপলোড করুন।</b>"))
    try:
        send(OWNER_ID, table("🔔", "New Subscription", [
            ("👤", "User", code(uid)), ("💎", "Plan", esc(name)),
            ("📑", "Order ID", code(pay_id)), ("💰", "Amount", code(f"{total} USDT")),
        ]))
    except Exception:
        pass


# ── files ──────────────────────────────────────────────────────
@cb("fl")
def cb_files_list(call, arg):
    text, mk = files_view(call.from_user.id)
    edit(call, text, mk)


@cb("fo")
def cb_file_open(call, arg):
    rec = own_rec(call, arg)
    if rec:
        text, mk = file_panel(rec)
        edit(call, text, mk)


def _need_plan(call):
    if has_active_plan(call.from_user.id):
        return True
    mk = types.InlineKeyboardMarkup()
    mk.add(ibtn("🔄 Renew Plan", cb="plans", style="success"))
    send(call.message.chat.id, table("⛔", "Plan Expired", [("⚠️", "Status", "প্ল্যান এক্টিভ নেই")],
                                     "ফাইল চালাতে প্ল্যান Active করুন 👇"), mk)
    return False


@cb("fs")
def cb_file_start(call, arg):
    rec = own_rec(call, arg)
    if not rec or not _need_plan(call):
        return
    ok, res = start_script(rec[1], rec[2], rec[3], notify_chat=call.message.chat.id)
    ack(call, "▶️ Started!" if ok else f"❌ {res}", not ok)
    text, mk = file_panel(rec)
    edit(call, text, mk)


@cb("fx")
def cb_file_stop(call, arg):
    rec = own_rec(call, arg)
    if not rec:
        return
    stop_script(rec[1], rec[2])
    ack(call, "🛑 Stopped!")
    text, mk = file_panel(rec)
    edit(call, text, mk)


@cb("fr")
def cb_file_restart(call, arg):
    rec = own_rec(call, arg)
    if not rec or not _need_plan(call):
        return
    stop_script(rec[1], rec[2])
    time.sleep(1)
    ok, res = start_script(rec[1], rec[2], rec[3], notify_chat=call.message.chat.id)
    ack(call, "🔄 Restarted!" if ok else f"❌ {res}", not ok)
    text, mk = file_panel(rec)
    edit(call, text, mk)


@cb("fg")
def cb_file_logs(call, arg):
    rec = own_rec(call, arg)
    if not rec:
        return
    log_path = os.path.join(get_user_folder(rec[1]), f"{os.path.splitext(rec[2])[0]}.log")
    if not os.path.exists(log_path):
        ack(call, "Log ফাইল নেই!", True)
        return
    with open(log_path, "r", encoding="utf-8", errors="ignore") as f:
        logs = f.read()[-2500:]
    send(call.message.chat.id,
         f"📜 <b>Logs</b> • {code(rec[2])}\n<pre>{esc(logs) if logs.strip() else 'No logs recorded.'}</pre>")


@cb("fdel")
def cb_file_delete_ask(call, arg):
    rec = own_rec(call, arg)
    if not rec:
        return
    mk = types.InlineKeyboardMarkup(row_width=2)
    mk.add(ibtn("✅ হ্যাঁ, ডিলিট", cb=f"fdelok:{rec[0]}", style="danger"), ibtn("↩️ না", cb=f"fo:{rec[0]}", style="primary"))
    edit(call, table("🗑️", "Delete File", [("📄", "File", code(rec[2]))],
                     "⚠️ <b>ফাইলটি স্থায়ীভাবে মুছে যাবে। নিশ্চিত?</b>"), mk)


@cb("fdelok")
def cb_file_delete(call, arg):
    rec = own_rec(call, arg)
    if not rec:
        return
    stop_script(rec[1], rec[2])
    remove_user_file_db(rec[1], rec[2])
    folder = get_user_folder(rec[1])
    for p in (os.path.join(folder, rec[2]),
              os.path.join(folder, f"{os.path.splitext(rec[2])[0]}.log")):
        if os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass
    ack(call, "🗑️ Deleted!")
    text, mk = files_view(call.from_user.id)
    edit(call, text, mk)


@cb("fa")
def cb_files_all(call, arg):
    uid = call.from_user.id
    if arg == "start":
        if not _need_plan(call):
            return
        n = 0
        for fid, name, ft in get_user_files(uid):
            ok, _ = start_script(uid, name, ft, notify_chat=call.message.chat.id)
            n += 1 if ok else 0
        ack(call, f"▶️ {n} ফাইল চালু হলো")
    else:
        n = sum(1 for _, name, _ in get_user_files(uid) if stop_script(uid, name))
        ack(call, f"🛑 {n} ফাইল বন্ধ হলো")
    time.sleep(0.5)
    text, mk = files_view(uid)
    edit(call, text, mk)


@cb("im")
def cb_install_module(call, arg):
    fid, _, pkg = arg.partition(":")
    rec = own_rec(call, fid)
    if not rec:
        return
    is_js = rec[3] == "js"
    if not valid_pkg(pkg, is_js):
        ack(call, "❌ অবৈধ প্যাকেজ নাম!", True)
        return
    ack(call)
    chat = call.message.chat.id
    status = send(chat, f"⏳ <b>{code(pkg)} ইনস্টল করা হচ্ছে…</b>")

    def work():
        cmd = ["npm", "install", pkg] if is_js else [sys.executable, "-m", "pip", "install", pkg]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=300,
                                 cwd=get_user_folder(rec[1]) if is_js else None)
        except Exception as e:
            bot.edit_message_text(premiumize(f"❌ <b>ইনস্টল ব্যর্থ:</b> {code(e)}"), chat,
                                  status.message_id, parse_mode="HTML")
            return
        if res.returncode == 0:
            bot.edit_message_text(premiumize(f"✅ <b>{code(pkg)} ইনস্টল হয়েছে!</b>\n🚀 ফাইল আবার চালু হচ্ছে…"),
                                  chat, status.message_id, parse_mode="HTML")
            time.sleep(1)
            ok, r = start_script(rec[1], rec[2], rec[3], notify_chat=chat)
            send(chat, f"🚀 <b>Started</b> • PID {code(r)}" if ok else f"❌ {esc(r)}")
        else:
            bot.edit_message_text(premiumize(f"❌ <b>ইনস্টল ব্যর্থ</b>\n<pre>{esc(res.stderr[-400:])}</pre>"),
                                  chat, status.message_id, parse_mode="HTML")

    Thread(target=work, daemon=True).start()


# ── database ───────────────────────────────────────────────────
@cb("db")
def cb_db_list(call, arg):
    text, mk = db_list_view(call.from_user.id)
    edit(call, text, mk)


@cb("dbf")
def cb_db_file(call, arg):
    rec = own_rec(call, arg)
    if rec:
        text, mk = db_card(rec)
        edit(call, text, mk)


@cb("dbd")
def cb_db_download(call, arg):
    rec = own_rec(call, arg)
    if not rec:
        return
    ack(call, "⏳ Database পাঠানো হচ্ছে…")
    n = send_db_files(call.message.chat.id, rec)
    if n:
        edit(call, table("✅", "Database Sent", [("📄", "File", code(rec[2])), ("💾", "Sent", code(f"{n} file"))]))


@cb("dbc")
def cb_db_cancel(call, arg):
    edit(call, "❌ <b>Download বাতিল করা হয়েছে।</b>")


# ════════════════════════════════════════════════════════════════
#  ADMIN CALLBACKS
# ════════════════════════════════════════════════════════════════
@cb("adm", admin=True)
def cb_admin(call, arg):
    handler = ADMIN_ACTIONS.get(arg)
    if handler:
        handler(call)


def adm_home(call):
    text, mk = admin_panel_view()
    edit(call, text, mk)


def adm_close(call):
    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except Exception:
        pass


def adm_stats(call):
    mk = types.InlineKeyboardMarkup()
    mk.add(ibtn("⬅️ Back", cb="adm:home"))
    edit(call, stats_text(), mk)


def adm_lock(call):
    global bot_locked
    bot_locked = not bot_locked
    set_setting("locked", "1" if bot_locked else "0")
    ack(call, f"Bot {'Locked 🔒' if bot_locked else 'Unlocked 🔓'}")
    adm_home(call)


def adm_runall(call):
    ack(call, "⚙️ চালু করা হচ্ছে…")
    chat = call.message.chat.id

    def work():
        started = failed = 0
        for fid, uid, name, ft in get_all_files():
            if not has_active_plan(uid) or is_bot_running(uid, name):
                continue
            ok, _ = start_script(uid, name, ft)
            started += 1 if ok else 0
            failed += 0 if ok else 1
        send(chat, table("⚙️", "Run All Scripts", [
            ("🟢", "Started", code(started)), ("🔴", "Failed", code(failed))]))

    Thread(target=work, daemon=True).start()


# ── plans (admin) ──────────────────────────────────────────────
def adm_plan_add(call):
    chat = call.message.chat.id
    data = {}

    def step_name(m):
        name = (m.text or "").strip()
        if not name or len(name) > 30:
            ask(chat, "⚠️ <b>১–৩০ অক্ষরের নাম দিন।</b>\n\n📝 <b>Step 1/5 — Plan Name:</b>", step_name)
            return
        data["name"] = name
        ask(chat, "📁 <b>Step 2/5 — File Limit</b>\nকয়টি ফাইল রাখতে পারবে? (সংখ্যা)", step_limit)

    def step_limit(m):
        if not (m.text or "").strip().isdigit() or int(m.text) < 1:
            ask(chat, "⚠️ <b>সঠিক সংখ্যা দিন।</b>\n\n📁 <b>Step 2/5 — File Limit:</b>", step_limit)
            return
        data["limit"] = int(m.text)
        ask(chat, "💰 <b>Step 3/5 — Price</b>\nউদাহরণ: <code>500 BDT</code> অথবা <code>5 USDT</code>", step_price)

    def step_price(m):
        if not re.search(r"\d", m.text or ""):
            ask(chat, "⚠️ <b>দাম সংখ্যাসহ লিখুন।</b>\n\n💰 <b>Step 3/5 — Price:</b>", step_price)
            return
        data["price"] = m.text.strip()
        ask(chat, "⏱️ <b>Step 4/5 — Duration</b>\nকত দিনের প্ল্যান? (সংখ্যা)", step_days)

    def step_days(m):
        if not (m.text or "").strip().isdigit() or int(m.text) < 1:
            ask(chat, "⚠️ <b>সঠিক সংখ্যা দিন।</b>\n\n⏱️ <b>Step 4/5 — Duration:</b>", step_days)
            return
        data["days"] = int(m.text)
        mk = types.InlineKeyboardMarkup()
        mk.add(ibtn("⏭️ Skip", cb="plan_skip", style="primary"))
        ask(chat, "🔗 <b>Step 5/5 — Contact Link</b> (ঐচ্ছিক)\nলিংক/ইউজারনেম দিন অথবা Skip চাপুন।", step_link, mk)

    def step_link(m):
        link = normalize_link(m.text) or ""
        finish(m.chat.id, link)

    def finish(chat_id, link):
        add_plan_db(data["name"], data["limit"], data["price"], data["days"], link)
        usdt, fp = parse_price_to_usdt(data["price"])
        send(chat_id, table("✅", "Plan Added", [
            ("📦", "Name", f"<b>{esc(data['name'])}</b>"),
            ("📁", "Files", code(data["limit"])),
            ("💰", "Price", code(fp)),
            ("⏱️", "Duration", code(f"{data['days']} Days")),
        ]), _back_admin_mk())

    STATE[call.from_user.id] = {"plan_finish": finish}
    ask(chat, "➕ <b>নতুন Plan তৈরি</b>\n\n📝 <b>Step 1/5 — Plan Name</b>\nউদাহরণ: <code>Basic</code>", step_name)


@cb("plan_skip", admin=True)
def cb_plan_skip(call, arg):
    bot.clear_step_handler_by_chat_id(call.message.chat.id)
    fin = STATE.get(call.from_user.id, {}).get("plan_finish")
    edit(call, "⏭️ <b>Skip করা হয়েছে</b>")
    if fin:
        fin(call.message.chat.id, "")


def _back_admin_mk():
    mk = types.InlineKeyboardMarkup()
    mk.add(ibtn("⬅️ Admin Panel", cb="adm:home", style="primary"))
    return mk


def plans_manage_view():
    plans = get_all_plans()
    if not plans:
        return table("📦", "Manage Plans", [("ℹ️", "Plans", "কোনো প্ল্যান নেই")]), _back_admin_mk()
    rows = []
    mk = types.InlineKeyboardMarkup(row_width=1)
    for pid, name, limit, price, days, _ in plans:
        rows.append(("📦", esc(name), code(f"{limit} files • {days}d • {price}")))
        mk.add(ibtn(f"🗑️ Delete {name}", cb=f"pdel:{pid}", style="danger"))
    mk.row(ibtn("➕ Add Plan", cb="adm:plan_add", style="success"), ibtn("⬅️ Back", cb="adm:home"))
    return table("📦", "Manage Plans", rows), mk


def adm_plans(call):
    text, mk = plans_manage_view()
    edit(call, text, mk)


@cb("pdel", admin=True)
def cb_plan_del(call, arg):
    p = get_plan_by_id(arg)
    if not p:
        ack(call, "Plan নেই!", True)
        return
    mk = types.InlineKeyboardMarkup(row_width=2)
    mk.add(ibtn("✅ হ্যাঁ, ডিলিট", cb=f"pdelok:{p[0]}", style="danger"), ibtn("↩️ না", cb="adm:plans", style="primary"))
    edit(call, table("🗑️", "Delete Plan", [("📦", "Plan", esc(p[1]))], "⚠️ <b>নিশ্চিত?</b>"), mk)


@cb("pdelok", admin=True)
def cb_plan_del_ok(call, arg):
    delete_plan_db(int(arg))
    ack(call, "🗑️ Deleted!")
    adm_plans(call)


# ── subscriptions (admin) ──────────────────────────────────────
def notify_sub_added(uid, plan, days_exp, limit):
    try:
        send(uid, table("🎉", "Subscription Activated", [
            ("💎", "Plan", f"<b>{esc(plan)}</b>"),
            ("📁", "File Limit", code(limit or SUBSCRIBED_USER_LIMIT)),
            ("📅", "Expiry", code(fmt_dt(days_exp))),
        ], "🚀 <b>এখন ফাইল আপলোড করে বট চালু করুন!</b>"))
    except Exception:
        pass


def adm_sub_add(call):
    chat = call.message.chat.id
    admin_uid = call.from_user.id

    def got_uid(m):
        t = (m.text or "").strip()
        if not t.isdigit():
            ask(chat, "⚠️ <b>শুধু সংখ্যার User ID দিন।</b>\n\n🆔 <b>User ID:</b>", got_uid)
            return
        STATE[admin_uid] = {"sub_uid": int(t)}
        plans = get_all_plans()
        mk = types.InlineKeyboardMarkup(row_width=1)
        for pid, name, limit, price, days, _ in plans:
            mk.add(ibtn(f"📦 {name} • {days} দিন • {limit} files", cb=f"sa:{pid}", style="primary"))
        mk.add(ibtn("✍️ Custom (নাম + দিন)", cb="sac", style="success"))
        mk.add(ibtn("❌ Cancel", cb="cancel", style="danger"))
        send(chat, table("💎", "Add Subscription", [("🆔", "User", code(t))], "👇 <b>একটি Plan বেছে নিন</b>"), mk)

    ask(chat, "💎 <b>Add Subscription</b>\n\n🆔 <b>User ID পাঠান:</b>", got_uid)


@cb("sa", admin=True)
def cb_sub_plan(call, arg):
    st = STATE.get(call.from_user.id, {})
    target = st.get("sub_uid")
    plan = get_plan_by_id(arg)
    if not target or not plan:
        ack(call, "আবার চেষ্টা করুন!", True)
        return
    _, name, limit, _, days, _ = plan
    exp = datetime.now() + timedelta(days=days)
    save_subscription(target, name, exp, limit)
    edit(call, table("✅", "Subscription Added", [
        ("🆔", "User", code(target)), ("💎", "Plan", esc(name)),
        ("⏱️", "Days", code(days)), ("📅", "Expiry", code(fmt_dt(exp))),
    ]), _back_admin_mk())
    notify_sub_added(target, name, exp, limit)


@cb("sac", admin=True)
def cb_sub_custom(call, arg):
    st = STATE.get(call.from_user.id, {})
    target = st.get("sub_uid")
    chat = call.message.chat.id
    if not target:
        ack(call, "আবার চেষ্টা করুন!", True)
        return

    def got(m):
        parts = (m.text or "").split()
        if len(parts) < 2 or not parts[-1].isdigit():
            ask(chat, "⚠️ <b>ফরম্যাট:</b> <code>PlanName Days</code>\nযেমন <code>VIP 30</code>", got)
            return
        days = int(parts[-1])
        name = " ".join(parts[:-1])
        exp = datetime.now() + timedelta(days=days)
        save_subscription(target, name, exp, None)
        send(chat, table("✅", "Subscription Added", [
            ("🆔", "User", code(target)), ("💎", "Plan", esc(name)),
            ("⏱️", "Days", code(days)), ("📅", "Expiry", code(fmt_dt(exp))),
        ]), _back_admin_mk())
        notify_sub_added(target, name, exp, None)

    edit(call, "✍️ <b>Custom Subscription</b>")
    ask(chat, "✍️ <b>Plan নাম ও দিন লিখুন</b>\nউদাহরণ: <code>VIP 30</code>", got)


def adm_sub_rm(call):
    subs = sorted(user_subscriptions.items(), key=lambda kv: kv[1]["expiry"])[:30]
    if not subs:
        edit(call, table("❌", "Remove Subscription", [("ℹ️", "Subs", "কোনো সাবস্ক্রিপশন নেই")]), _back_admin_mk())
        return
    mk = types.InlineKeyboardMarkup(row_width=1)
    rows = []
    for uid, s in subs:
        left = (s["expiry"] - datetime.now()).days
        tag = f"{left}d" if left >= 0 else "expired"
        rows.append(("👤", str(uid), code(f"{s['plan_name']} • {tag}")))
        mk.add(ibtn(f"🗑️ {uid} • {s['plan_name']} • {tag}", cb=f"srm:{uid}", style="danger"))
    mk.add(ibtn("⬅️ Back", cb="adm:home"))
    edit(call, table("❌", "Remove Subscription", rows, "👇 <b>যাকে সরাতে চান বেছে নিন</b>"), mk)


@cb("srm", admin=True)
def cb_sub_rm(call, arg):
    mk = types.InlineKeyboardMarkup(row_width=2)
    mk.add(ibtn("✅ হ্যাঁ, সরাও", cb=f"srmok:{arg}", style="danger"), ibtn("↩️ না", cb="adm:sub_rm", style="primary"))
    edit(call, table("❌", "Remove Subscription", [("🆔", "User", code(arg))], "⚠️ <b>নিশ্চিত?</b>"), mk)


@cb("srmok", admin=True)
def cb_sub_rm_ok(call, arg):
    uid = int(arg)
    remove_subscription_db(uid)
    for _, name, _ in get_user_files(uid):
        if uid not in admin_ids:
            stop_script(uid, name)
    ack(call, "✅ Removed")
    adm_sub_rm(call)


# ── admins (owner only) ────────────────────────────────────────
def adm_admin_add(call):
    if call.from_user.id != OWNER_ID:
        ack(call, "শুধু Owner পারবে!", True)
        return
    chat = call.message.chat.id

    def got(m):
        t = (m.text or "").strip()
        if not t.isdigit():
            ask(chat, "⚠️ <b>শুধু সংখ্যার User ID দিন।</b>", got)
            return
        db_exec("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (int(t),))
        admin_ids.add(int(t))
        send(chat, table("👑", "Admin Added", [("🆔", "User", code(t))]), _back_admin_mk())

    ask(chat, "👑 <b>নতুন Admin এর User ID পাঠান:</b>", got)


def adm_admin_rm(call):
    if call.from_user.id != OWNER_ID:
        ack(call, "শুধু Owner পারবে!", True)
        return
    others = [a for a in sorted(admin_ids) if a not in (OWNER_ID, ADMIN_ID)]
    if not others:
        edit(call, table("➖", "Remove Admin", [("ℹ️", "Admins", "সরানোর মতো কেউ নেই")]), _back_admin_mk())
        return
    mk = types.InlineKeyboardMarkup(row_width=1)
    for a in others:
        mk.add(ibtn(f"➖ {a}", cb=f"arm:{a}", style="danger"))
    mk.add(ibtn("⬅️ Back", cb="adm:home"))
    edit(call, table("➖", "Remove Admin", [("👑", "Admins", code(len(others)))], "👇 <b>বেছে নিন</b>"), mk)


@cb("arm", owner=True)
def cb_admin_rm(call, arg):
    a = int(arg)
    if a not in (OWNER_ID, ADMIN_ID):
        db_exec("DELETE FROM admins WHERE user_id=?", (a,))
        admin_ids.discard(a)
    ack(call, "✅ Removed")
    adm_admin_rm(call)


# ── broadcast ──────────────────────────────────────────────────
def adm_broadcast(call):
    chat = call.message.chat.id
    src_uid = call.from_user.id

    def got(m):
        send(chat, f"📣 <b>Broadcast শুরু হচ্ছে…</b> ({len(active_users)} জন)")

        def work():
            ok = bad = 0
            for uid in list(active_users):
                try:
                    bot.copy_message(uid, m.chat.id, m.message_id)
                    ok += 1
                except Exception:
                    bad += 1
                time.sleep(0.05)
            send(chat, table("📣", "Broadcast Done", [
                ("✅", "Sent", code(ok)), ("❌", "Failed", code(bad))]), _back_admin_mk())

        Thread(target=work, daemon=True).start()

    ask(chat, "📣 <b>Broadcast</b>\nযে মেসেজটি সবাইকে পাঠাতে চান সেটি এখন পাঠান (টেক্সট/ছবি/যেকোনো):", got)


# ── update channel / support ───────────────────────────────────
def adm_set_channel(call):
    chat = call.message.chat.id
    cur = get_setting("update_channel")

    def got(m):
        raw = (m.text or "").strip()
        if raw.lower() in ("remove", "off", "none"):
            set_setting("update_channel", "")
            send(chat, table("📢", "Update Channel", [("🗑️", "Status", "মুছে ফেলা হয়েছে")]), _back_admin_mk())
            return
        link = normalize_link(raw)
        if not link:
            ask(chat, "⚠️ <b>সঠিক লিংক বা @username দিন।</b>", got)
            return
        set_setting("update_channel", link)
        mk = types.InlineKeyboardMarkup()
        mk.add(ibtn("🔗 Test Link", url=link, style="primary"))
        mk.add(ibtn("⬅️ Admin Panel", cb="adm:home"))
        send(chat, table("✅", "Update Channel Saved", [("🔗", "Link", esc(link))]), mk)

    ask(chat, table("📢", "Set Update Channel", [("🔗", "Current", esc(cur) if cur else "সেট করা নেই")],
                    "✍️ নতুন <b>@username</b> বা <b>https://t.me/…</b> লিংক পাঠান\n🗑️ মুছতে <code>remove</code> লিখুন"), got)


def adm_set_support(call):
    chat = call.message.chat.id
    cur = get_setting("support")

    def got(m):
        raw = (m.text or "").strip()
        if raw.lower() in ("remove", "off", "none"):
            set_setting("support", "")
            send(chat, table("🆘", "Support", [("🗑️", "Status", "মুছে ফেলা হয়েছে")]), _back_admin_mk())
            return
        link = normalize_link(raw)
        if not link:
            ask(chat, "⚠️ <b>সঠিক @username বা লিংক দিন।</b>", got)
            return
        set_setting("support", raw if raw.startswith("@") else link)
        mk = types.InlineKeyboardMarkup()
        mk.add(ibtn("💬 Test Link", url=link, style="primary"))
        mk.add(ibtn("⬅️ Admin Panel", cb="adm:home"))
        send(chat, table("✅", "Support Saved", [("👤", "Contact", esc(get_setting("support")))]), mk)

    ask(chat, table("🆘", "Set Support", [("👤", "Current", esc(cur) if cur else "সেট করা নেই")],
                    "✍️ নতুন <b>@username</b> বা লিংক পাঠান\n🗑️ মুছতে <code>remove</code> লিখুন"), got)


# ── menu visibility / edit ─────────────────────────────────────
EDITABLE = [(k, d) for k, d, _ in MENU_DEFS if k != "admin"]


def menu_vis_view():
    mk = types.InlineKeyboardMarkup(row_width=2)
    rows = []
    for key, _ in EDITABLE:
        m = MENU[key]
        label, _icon = menu_render(key)
        rows.append(("👁️" if m["visible"] else "🚫", esc(core(label) or label), "<b>Visible</b>" if m["visible"] else "<b>Hidden</b>"))
        mk.add(ibtn(f"{'👁️' if m['visible'] else '🚫'} {label}", cb=f"mv:{key}",
                    style="success" if m["visible"] else "danger"))
    mk.row(ibtn("📲 Push Menu to All Users", cb="mpush", style="primary"))
    mk.row(ibtn("🔄 Refresh My Menu", cb="mref"), ibtn("⬅️ Back", cb="adm:home"))
    return table("👁️", "Menu Visibility", rows,
                 "👇 <i>বাটনে চাপ দিয়ে Hide/Unhide করুন। শেষে Push চাপলে সবার মেনু আপডেট হবে।</i>"), mk


def adm_menu_vis(call):
    text, mk = menu_vis_view()
    edit(call, text, mk)


@cb("mv", admin=True)
def cb_menu_toggle(call, arg):
    if arg in MENU:
        MENU[arg]["visible"] = not MENU[arg]["visible"]
        save_menu(arg)
    text, mk = menu_vis_view()
    edit(call, text, mk)


@cb("mref", admin=True)
def cb_menu_refresh(call, arg):
    send_menu(call.message.chat.id, call.from_user.id)


@cb("mpush", admin=True)
def cb_menu_push(call, arg):
    ack(call, "📲 পাঠানো হচ্ছে…")
    chat = call.message.chat.id

    def work():
        ok = 0
        for uid in list(active_users):
            try:
                send(uid, "🔄 <b>মেনু আপডেট হয়েছে</b>", main_menu(uid))
                ok += 1
            except Exception:
                pass
            time.sleep(0.05)
        send(chat, table("📲", "Menu Pushed", [("✅", "Users", code(ok))]))

    Thread(target=work, daemon=True).start()


def menu_edit_view():
    mk = types.InlineKeyboardMarkup(row_width=2)
    rows = []
    for key, _ in EDITABLE:
        m = MENU[key]
        label, _icon = menu_render(key)
        rows.append(("👁️" if m["visible"] else "🚫", esc(key), esc(m["label"])))
        mk.add(ibtn(f"✏️ {label}", cb=f"me:{key}", style="primary"))
    mk.row(ibtn("⬅️ Back", cb="adm:home"))
    return table("🎛️", "Menu Button Edit", rows, "👇 <i>যে বাটনের নাম বদলাতে চান সেটি চাপুন</i>"), mk


def adm_menu_edit(call):
    text, mk = menu_edit_view()
    edit(call, text, mk)


@cb("me", admin=True)
def cb_menu_item(call, arg):
    if arg not in MENU:
        return
    m = MENU[arg]
    label, icon = menu_render(arg)
    mk = types.InlineKeyboardMarkup(row_width=2)
    mk.add(ibtn("✏️ Edit Name", cb=f"men:{arg}", style="success"),
           ibtn("🙈 Hide" if m["visible"] else "👁️ Unhide", cb=f"meh:{arg}", style="primary"))
    mk.add(ibtn("♻️ Reset Default", cb=f"mer:{arg}", style="danger"), ibtn("⬅️ Back", cb="adm:menu_edit"))
    edit(call, table("🎛️", "Edit Button", [
        ("🔑", "Key", code(arg)),
        ("🏷️", "Name", esc(m["label"])),
        ("💎", "Premium Icon", "✅ <b>Yes</b>" if icon else "—"),
        ("👁️", "Status", "<b>Visible</b>" if m["visible"] else "<b>Hidden</b>"),
    ]), mk)


@cb("meh", admin=True)
def cb_menu_item_hide(call, arg):
    if arg in MENU:
        MENU[arg]["visible"] = not MENU[arg]["visible"]
        save_menu(arg)
    cb_menu_item(call, arg)


@cb("mer", admin=True)
def cb_menu_item_reset(call, arg):
    if arg in MENU:
        MENU[arg].update(label=DEFAULT_LABEL[arg], icon=None)
        save_menu(arg)
    ack(call, "♻️ Reset হয়েছে")
    cb_menu_item(call, arg)


@cb("men", admin=True)
def cb_menu_item_name(call, arg):
    if arg not in MENU:
        return
    chat = call.message.chat.id

    def got(m):
        name, icon = parse_label(m)
        if not name or len(name) > 40:
            ask(chat, "⚠️ <b>১–৪০ অক্ষরের নাম দিন।</b>", got)
            return
        for k in MENU:
            if k != arg and core(name) and core(name) == core(MENU[k]["label"]):
                ask(chat, "⚠️ <b>এই নামে আরেকটি বাটন আছে। অন্য নাম দিন।</b>", got)
                return
        MENU[arg]["label"] = name
        MENU[arg]["icon"] = icon
        save_menu(arg)
        mk = types.InlineKeyboardMarkup(row_width=2)
        mk.add(ibtn("🔄 Refresh My Menu", cb="mref", style="success"), ibtn("📲 Push to All", cb="mpush", style="primary"))
        mk.add(ibtn("⬅️ Menu Button Edit", cb="adm:menu_edit"))
        send(chat, table("✅", "Button Saved", [
            ("🔑", "Key", code(arg)), ("🏷️", "New Name", esc(name)),
            ("💎", "Premium Icon", "✅ <b>Yes</b>" if icon else "—"),
        ], "👇 <i>আপনার মেনুতে দেখতে Refresh চাপুন</i>"), mk)

    ask(chat, table("✏️", "Edit Button Name", [("🏷️", "Current", esc(MENU[arg]["label"]))],
                    "✍️ <b>নতুন নাম পাঠান</b>\n💎 শুরুতে <b>Premium emoji</b> দিলে সেটি বাটনের আইকন হবে।"), got)


# ── Pick Emoji ─────────────────────────────────────────────────
_CATALOG_SRC = (
    "✨🚀📁🗄️💳⚡📊💻👑🛡️✅❌⏳⚠️📦💰⏱️🛒💎🔐🔍📩📄📜🔄🛑▶️🗑️🟢🔴🆔🔰👤📅🎉🔔📣⚙️"
    "➕➖👁️🙈🎛️🎨📢🆘✏️♻️⬇️⬅️🏷️🧩🚦🖥️🧠👥🔒🔓📋ℹ️💡📌🔸💛👇🔗🤝🚨🚫⛔📡💾📥📤📲🔑✖️⏭️↩️🔥⭐❤️🎁"
)
EMOJI_CATALOG = []
_seen = set()
for _e in re.findall(r".\ufe0f?", _CATALOG_SRC):
    if norm_emoji(_e) not in _seen:
        _seen.add(norm_emoji(_e))
        EMOJI_CATALOG.append(_e)


def _emoji_name(e):
    try:
        return unicodedata.name(norm_emoji(e)[0])
    except (ValueError, IndexError):
        return "~"


EMOJI_CATALOG.sort(key=_emoji_name)  # A → Z
PER_PAGE = 20


def emoji_page_view(page):
    total = len(EMOJI_CATALOG)
    pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
    page = max(0, min(page, pages - 1))
    mk = types.InlineKeyboardMarkup(row_width=5)
    btns = []
    for idx in range(page * PER_PAGE, min(total, (page + 1) * PER_PAGE)):
        e = EMOJI_CATALOG[idx]
        btns.append(ibtn(e, cb=f"pk:{idx}", style="success" if norm_emoji(e) in EMOJI_MAP else None))
    mk.add(*btns)
    mk.row(
        ibtn("◀️ Prev", cb=f"pe:{page - 1}") if page > 0 else ibtn("•", cb="noop"),
        ibtn(f"{page + 1}/{pages}", cb="noop"),
        ibtn("Next ▶️", cb=f"pe:{page + 1}") if page < pages - 1 else ibtn("•", cb="noop"),
    )
    mk.row(ibtn("🧹 Clear All", cb="pkclr", style="danger"), ibtn("⬅️ Back", cb="adm:home"))
    done = sum(1 for e in EMOJI_CATALOG if norm_emoji(e) in EMOJI_MAP)
    text = table("🎨", "Pick Emoji", [
        ("📚", "Total", code(total)),
        ("💎", "Premium Set", code(f"{done} / {total}")),
        ("📄", "Page", code(f"{page + 1} / {pages}")),
    ], "👇 <b>যে ইমোজি বদলাতে চান তাতে চাপুন, তারপর Premium emoji পাঠান।</b>\n🟩 সবুজ = Premium সেট করা আছে")
    return text, mk


@cb("pe", admin=True)
def cb_emoji_page(call, arg):
    text, mk = emoji_page_view(int(arg))
    edit(call, text, mk)


@cb("pk", admin=True)
def cb_emoji_pick(call, arg):
    idx = int(arg)
    if not 0 <= idx < len(EMOJI_CATALOG):
        return
    e = EMOJI_CATALOG[idx]
    chat = call.message.chat.id
    page = idx // PER_PAGE
    mk = types.InlineKeyboardMarkup(row_width=2)
    if norm_emoji(e) in EMOJI_MAP:
        mk.add(ibtn("🗑️ Remove Premium", cb=f"pkr:{idx}", style="danger"))
    mk.add(ibtn("❌ Cancel", cb=f"pe:{page}", style="danger"))

    def got(m):
        ids = custom_emoji_ids(m)
        if not ids:
            ask(chat, f"⚠️ <b>Premium emoji পাওয়া যায়নি!</b>\n{e} এর জন্য একটি <b>Premium emoji</b> পাঠান।", got, mk)
            return
        set_premium(e, ids[0])
        nxt = types.InlineKeyboardMarkup(row_width=2)
        nxt.add(ibtn("🎨 Continue", cb=f"pe:{page}", style="success"), ibtn("⬅️ Admin Panel", cb="adm:home"))
        send(chat, table("✅", "Premium Emoji Saved", [
            ("🔹", "Normal", e), ("💎", "Premium", e),
        ], "✨ <i>এখন থেকে বটের সব জায়গায় এই ইমোজি Premium হয়ে দেখাবে।</i>"), nxt)

    ack(call)
    ask(chat, table("🎨", "Send Premium Emoji", [("🔹", "Selected", e)],
                    "✍️ এখন এই ইমোজির জন্য একটি <b>Premium emoji</b> পাঠান।"), got, mk)


@cb("pkr", admin=True)
def cb_emoji_remove(call, arg):
    idx = int(arg)
    if 0 <= idx < len(EMOJI_CATALOG):
        remove_premium(EMOJI_CATALOG[idx])
    bot.clear_step_handler_by_chat_id(call.message.chat.id)
    ack(call, "🗑️ Removed")
    text, mk = emoji_page_view(idx // PER_PAGE)
    edit(call, text, mk)


@cb("pkclr", admin=True)
def cb_emoji_clear_ask(call, arg):
    mk = types.InlineKeyboardMarkup(row_width=2)
    mk.add(ibtn("✅ হ্যাঁ, সব মুছো", cb="pkclrok", style="danger"), ibtn("↩️ না", cb="pe:0", style="primary"))
    edit(call, table("🧹", "Clear All Premium", [("⚠️", "Warning", "সব Premium mapping মুছে যাবে")], "নিশ্চিত?"), mk)


@cb("pkclrok", admin=True)
def cb_emoji_clear(call, arg):
    clear_premium()
    ack(call, "🧹 Cleared")
    text, mk = emoji_page_view(0)
    edit(call, text, mk)


ADMIN_ACTIONS = {
    "home": adm_home,
    "close": adm_close,
    "stats": adm_stats,
    "lock": adm_lock,
    "runall": adm_runall,
    "plan_add": adm_plan_add,
    "plans": adm_plans,
    "sub_add": adm_sub_add,
    "sub_rm": adm_sub_rm,
    "admin_add": adm_admin_add,
    "admin_rm": adm_admin_rm,
    "bc": adm_broadcast,
    "set_channel": adm_set_channel,
    "set_support": adm_set_support,
    "menu_vis": adm_menu_vis,
    "menu_edit": adm_menu_edit,
}


# ════════════════════════════════════════════════════════════════
#  SUBSCRIPTION WATCHER  (মেয়াদ শেষ হলে নোটিফিকেশন)
# ════════════════════════════════════════════════════════════════
def _renew_markup():
    mk = types.InlineKeyboardMarkup(row_width=1)
    mk.add(ibtn("🔄 Renew / Active Plan", cb="plans", style="success"))
    url = support_url()
    if url:
        mk.add(ibtn("🆘 Support", url=url, style="primary"))
    return mk


def notify_reminder(uid, sub):
    left = sub["expiry"] - datetime.now()
    days = max(1, left.days + (1 if left.seconds else 0))
    send(uid, table("⏰", "Plan Expiring Soon", [
        ("💎", "Plan", f"<b>{esc(sub['plan_name'])}</b>"),
        ("📅", "Expiry", code(fmt_dt(sub["expiry"]))),
        ("⌛", "বাকি", code(f"~{days} দিন")),
    ], "🔔 <b>মেয়াদ শেষ হওয়ার আগেই রিনিউ করুন, নাহলে আপনার বট বন্ধ হয়ে যাবে।</b>"), _renew_markup())


def notify_expired(uid, sub):
    send(uid, table("⛔", "Plan Expired", [
        ("💎", "Plan", f"<b>{esc(sub['plan_name'])}</b>"),
        ("📅", "Expired On", code(fmt_dt(sub["expiry"]))),
        ("📁", "Files", "সংরক্ষিত আছে"),
    ], "⚠️ <b>আপনার প্ল্যানের মেয়াদ শেষ হয়েছে এবং বটগুলো বন্ধ করা হয়েছে।</b>\n"
       "🔄 আবার <b>Active</b> করতে নিচের বাটনে চাপ দিন — রিনিউ করলেই ফাইলগুলো আবার চালু করতে পারবেন।"),
        _renew_markup())


def subscription_watcher():
    while True:
        try:
            now = datetime.now()
            for uid, sub in list(user_subscriptions.items()):
                if uid in admin_ids:
                    continue
                left = sub["expiry"] - now
                notice = sub.get("notice", 0) or 0
                try:
                    if left.total_seconds() <= 0:
                        if notice < 2:
                            set_notice(uid, 2)
                            for _, name, _ in get_user_files(uid):
                                stop_script(uid, name)
                            notify_expired(uid, sub)
                    elif left <= timedelta(days=REMINDER_DAYS) and notice < 1:
                        set_notice(uid, 1)
                        notify_reminder(uid, sub)
                except Exception as e:
                    logger.warning("notify %s failed: %s", uid, e)
        except Exception:
            logger.exception("watcher error")
        time.sleep(300)


# ════════════════════════════════════════════════════════════════
#  CLEANUP & START
# ════════════════════════════════════════════════════════════════
def cleanup():
    for key in list(bot_scripts.keys()):
        kill_process_tree(bot_scripts[key])


atexit.register(cleanup)

if __name__ == "__main__":
    logger.info("🤖 Starting Hosting Bot …")
    keep_alive()
    Thread(target=subscription_watcher, daemon=True).start()
    try:
        bot.set_my_commands([types.BotCommand("start", "Start / Main menu")])
    except Exception:
        pass
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)
