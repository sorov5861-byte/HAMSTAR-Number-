
import os
import re
import io
import sqlite3
import random
import string
from datetime import datetime, timedelta, timezone

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# ============================================================
# SAFE PREMIUM DEMO NUMBER BOT
# ------------------------------------------------------------
# This project is for demo/test inventory and fake traffic only.
# It does NOT receive, intercept, forward, or verify real OTPs.
# ============================================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
CHANNEL_ID = os.getenv("CHANNEL_ID", "")  # e.g. @yourchannel
SUPPORT_USERNAME = os.getenv("SUPPORT_USERNAME", "@youradmin")
DB_PATH = os.getenv("DB_PATH", "bot.db")

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN is missing")
if not ADMIN_ID:
    raise RuntimeError("ADMIN_ID is missing")

# ---------- Database ----------

db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.row_factory = sqlite3.Row

def q(sql, params=(), fetch=False, many=False):
    cur = db.cursor()
    if many:
        cur.executemany(sql, params)
    else:
        cur.execute(sql, params)
    db.commit()
    return cur.fetchall() if fetch else cur.lastrowid

def init_db():
    q("""CREATE TABLE IF NOT EXISTS users(
        user_id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        username TEXT,
        joined_at TEXT NOT NULL,
        package TEXT,
        price REAL DEFAULT 0,
        sub_started TEXT,
        sub_expires TEXT
    )""")

    q("""CREATE TABLE IF NOT EXISTS countries(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        emoji TEXT NOT NULL,
        service TEXT NOT NULL DEFAULT 'WhatsApp',
        hidden INTEGER NOT NULL DEFAULT 0
    )""")

    q("""CREATE TABLE IF NOT EXISTS stock(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        country_id INTEGER NOT NULL,
        number TEXT NOT NULL,
        used INTEGER NOT NULL DEFAULT 0
    )""")

    q("""CREATE TABLE IF NOT EXISTS packages(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        days INTEGER NOT NULL,
        price REAL NOT NULL,
        active INTEGER NOT NULL DEFAULT 1
    )""")

    q("""CREATE TABLE IF NOT EXISTS payments(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        package_id INTEGER NOT NULL,
        trx TEXT NOT NULL,
        created_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending'
    )""")

    q("""CREATE TABLE IF NOT EXISTS settings(
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )""")

    q("""CREATE TABLE IF NOT EXISTS traffic(
        id INTEGER PRIMARY KEY CHECK(id=1),
        body TEXT NOT NULL
    )""")

    defaults = {
        "wallet_binance": "SET_BINANCE_WALLET",
        "wallet_bitget": "SET_BITGET_WALLET",
        "support": SUPPORT_USERNAME,
        "welcome": "✨ Welcome to Premium Demo Number Bot",
        "otp_group": "@your_demo_group",
        "traffic_body": (
            "🔥 30 Minute DEMO Traffic\n\n"
            "📱 FACEBOOK 1\n"
            "🇲🇬 MADAGASCAR : HIGH 🟢\n"
            "🇺🇦 UKRAINE : HIGH 🟢\n"
            "🇬🇭 GHANA : MEDIUM 🟡\n\n"
            "📱 WHATSAPP 1\n"
            "🇲🇬 MADAGASCAR : HIGH 🟢\n"
            "🇺🇦 UKRAINE : MEDIUM 🟡\n\n"
            "⚠️ DEMO / TEST DATA ONLY"
        ),
    }
    for k, v in defaults.items():
        q("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))

    if not q("SELECT id FROM packages LIMIT 1", fetch=True):
        q("INSERT INTO packages(title,days,price) VALUES(?,?,?)", ("1 Month", 30, 2))
        q("INSERT INTO packages(title,days,price) VALUES(?,?,?)", ("3 Months", 90, 5))
        q("INSERT INTO packages(title,days,price) VALUES(?,?,?)", ("6 Months", 180, 10))

    if not q("SELECT id FROM countries LIMIT 1", fetch=True):
        defaults_countries = [
            ("Afghanistan","🇦🇫","WhatsApp"),("Algeria","🇩🇿","WhatsApp"),
            ("Armenia","🇦🇲","WhatsApp"),("Belarus","🇧🇾","WhatsApp"),
            ("Cameroon","🇨🇲","WhatsApp"),("DR Congo","🇨🇩","WhatsApp"),
            ("Ecuador","🇪🇨","WhatsApp"),("Ethiopia","🇪🇹","WhatsApp"),
            ("Ghana","🇬🇭","WhatsApp"),("Guinea","🇬🇳","WhatsApp"),
            ("Haiti","🇭🇹","WhatsApp"),("Israel","🇮🇱","WhatsApp"),
            ("Ivory Coast","🇨🇮","WhatsApp"),("Kosovo","🇽🇰","WhatsApp"),
            ("Kyrgyzstan","🇰🇬","WhatsApp"),("Laos","🇱🇦","WhatsApp"),
            ("Lebanon","🇱🇧","WhatsApp"),("Lesotho","🇱🇸","WhatsApp"),
            ("Libya","🇱🇾","WhatsApp"),("Malaysia","🇲🇾","WhatsApp"),
            ("Mali","🇲🇱","WhatsApp"),("Morocco","🇲🇦","WhatsApp"),
            ("Nigeria","🇳🇬","WhatsApp"),("Peru","🇵🇪","WhatsApp"),
            ("Russia","🇷🇺","WhatsApp"),("Saudi Arabia","🇸🇦","WhatsApp"),
            ("Sierra Leone","🇸🇱","WhatsApp"),("Sri Lanka","🇱🇰","WhatsApp"),
            ("Sudan","🇸🇩","WhatsApp"),("Togo","🇹🇬","WhatsApp"),
        ]
        q("INSERT INTO countries(name,emoji,service) VALUES(?,?,?)",
          defaults_countries, many=True)

    q("""INSERT OR IGNORE INTO traffic(id,body) VALUES(1,?)""",
      ("🔥 30 Minute DEMO Traffic\n\n"
       "📱 FACEBOOK 1\n"
       "🇲🇬 MADAGASCAR : HIGH 🟢\n"
       "🇺🇦 UKRAINE : HIGH 🟢\n"
       "🇬🇭 GHANA : MEDIUM 🟡\n\n"
       "📱 WHATSAPP 1\n"
       "🇲🇬 MADAGASCAR : HIGH 🟢\n"
       "🇺🇦 UKRAINE : MEDIUM 🟡\n\n"
       "⚠️ DEMO / TEST DATA ONLY",))

init_db()

def setting(key):
    row = q("SELECT value FROM settings WHERE key=?", (key,), True)
    return row[0]["value"] if row else ""

def is_admin(uid):
    return uid == ADMIN_ID

def now():
    return datetime.now(timezone.utc)

def user_row(uid):
    rows = q("SELECT * FROM users WHERE user_id=?", (uid,), True)
    return rows[0] if rows else None

def ensure_user(tg_user):
    if not user_row(tg_user.id):
        q("""INSERT INTO users(user_id,name,username,joined_at)
             VALUES(?,?,?,?)""",
          (tg_user.id, tg_user.full_name, tg_user.username or "", now().isoformat()))
    else:
        q("UPDATE users SET name=?,username=? WHERE user_id=?",
          (tg_user.full_name, tg_user.username or "", tg_user.id))

def subscription_active(uid):
    u = user_row(uid)
    if not u or not u["sub_expires"]:
        return False
    try:
        return datetime.fromisoformat(u["sub_expires"]) > now()
    except Exception:
        return False

async def channel_ok(context, uid):
    if not CHANNEL_ID:
        return True
    try:
        m = await context.bot.get_chat_member(CHANNEL_ID, uid)
        return m.status in ("member", "administrator", "creator")
    except Exception:
        return False

# ---------- UI ----------

def premium_main():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📱 Get Number", callback_data="countries")],
        [InlineKeyboardButton("🔥 Live Traffic", callback_data="traffic")],
        [InlineKeyboardButton("🆘 Support", callback_data="support"),
         InlineKeyboardButton("📊 My Stats", callback_data="stats")],
    ])

def join_keyboard():
    buttons = []
    if CHANNEL_ID:
        buttons.append([InlineKeyboardButton("📢 Join Channel", url=f"https://t.me/{CHANNEL_ID.lstrip('@')}")])
    buttons.append([InlineKeyboardButton("✅ Verify", callback_data="verify")])
    return InlineKeyboardMarkup(buttons)

def admin_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🌍 Countries", callback_data="a_countries"),
         InlineKeyboardButton("💳 Packages", callback_data="a_packages")],
        [InlineKeyboardButton("📦 Stock", callback_data="a_stock"),
         InlineKeyboardButton("💰 Payments", callback_data="a_payments")],
        [InlineKeyboardButton("🔥 Traffic Editor", callback_data="a_traffic"),
         InlineKeyboardButton("⚙️ Settings", callback_data="a_settings")],
        [InlineKeyboardButton("👥 Users", callback_data="a_users")],
    ])

def country_keyboard():
    rows = q("SELECT * FROM countries WHERE hidden=0 ORDER BY name", fetch=True)
    buttons, row = [], []
    for c in rows:
        row.append(InlineKeyboardButton(
            f"{c['emoji']} {c['name']} • {c['service']}",
            callback_data=f"country:{c['id']}"
        ))
        if len(row) == 2:
            buttons.append(row); row=[]
    if row: buttons.append(row)
    return InlineKeyboardMarkup(buttons)

# ---------- Start / verification ----------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    ensure_user(u)

    if not await channel_ok(context, u.id):
        await update.message.reply_text(
            "🔐 <b>Channel Verification Required</b>\n\n"
            "প্রথমে আমাদের channel join করে Verify চাপুন।",
            parse_mode=ParseMode.HTML,
            reply_markup=join_keyboard()
        )
        return

    await update.message.reply_text(
        setting("welcome") + "\n\n"
        "💎 <b>Premium Demo Panel</b>\n"
        "⚠️ Demo/Test inventory only.",
        parse_mode=ParseMode.HTML,
        reply_markup=premium_main()
    )

# ---------- User callbacks ----------

async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    uid = query.from_user.id
    ensure_user(query.from_user)
    data = query.data

    if data == "verify":
        if await channel_ok(context, uid):
            await query.message.edit_text(
                "✅ <b>Verified Successfully</b>\n\n"
                "💎 Premium menu unlocked.",
                parse_mode=ParseMode.HTML,
                reply_markup=premium_main()
            )
        else:
            await query.answer("❌ Please join the channel first.", show_alert=True)
        return

    if data == "countries":
        if not subscription_active(uid):
            await query.message.reply_text(
                "❌ <b>No Active Subscription.</b>\n\n"
                "💳 Get a package to unlock demo inventory.",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("💳 Get Subscription", callback_data="packages")]
                ])
            )
            return
        await query.message.reply_text(
            "🌍 <b>Available Countries</b>",
            parse_mode=ParseMode.HTML,
            reply_markup=country_keyboard()
        )
        return

    if data == "packages":
        rows = q("SELECT * FROM packages WHERE active=1 ORDER BY days", fetch=True)
        buttons = [
            [InlineKeyboardButton(
                f"💎 {p['title']} — ${p['price']:.2f}",
                callback_data=f"buy:{p['id']}"
            )] for p in rows
        ]
        await query.message.reply_text(
            "💳 <b>Subscription Packages</b>\n\n"
            "Select your package:",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(buttons)
        )
        return

    if data.startswith("buy:"):
        pid = int(data.split(":")[1])
        p = q("SELECT * FROM packages WHERE id=?", (pid,), True)[0]
        await query.message.reply_text(
            f"💎 <b>{p['title']}</b>\n"
            f"💵 Price: ${p['price']:.2f}\n\n"
            f"🟡 Binance:\n<code>{setting('wallet_binance')}</code>\n\n"
            f"🟣 Bitget:\n<code>{setting('wallet_bitget')}</code>\n\n"
            "Payment করার পরে <b>TRX/Order ID</b> পাঠাও।\n"
            "এটি admin manual review করবে।",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📨 Send Payment ID", callback_data=f"pay:{pid}")]
            ])
        )
        return

    if data.startswith("pay:"):
        pid = int(data.split(":")[1])
        context.user_data["await_payment"] = pid
        await query.message.reply_text(
            "🧾 এখন তোমার <b>Transaction / Order ID</b> পাঠাও।",
            parse_mode=ParseMode.HTML
        )
        return

    if data.startswith("country:"):
        cid = int(data.split(":")[1])
        crows = q("SELECT * FROM countries WHERE id=? AND hidden=0", (cid,), True)
        if not crows:
            await query.answer("Country unavailable.", show_alert=True)
            return
        c = crows[0]
        if not subscription_active(uid):
            await query.message.reply_text(
                "❌ <b>No Active Subscription.</b>",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("💳 Get Subscription", callback_data="packages")]
                ])
            )
            return

        stocks = q("""SELECT * FROM stock
                      WHERE country_id=? AND used=0
                      ORDER BY id LIMIT 4""", (cid,), True)
        if not stocks:
            await query.message.reply_text(
                f"{c['emoji']} <b>{c['name']}</b>\n\n"
                "⚠️ No demo stock available.",
                parse_mode=ParseMode.HTML
            )
            return

        text = f"{c['emoji']} <b>{c['name']}</b> • {c['service']}\n\n"
        for s in stocks:
            text += f"📱 <code>{s['number']}</code>\n"
        text += "\n⚠️ DEMO / TEST NUMBERS ONLY"

        buttons = [
            [InlineKeyboardButton("🔄 Refresh", callback_data=f"refresh:{cid}")],
            [InlineKeyboardButton("📋 Demo Code Generator", callback_data=f"demo:{cid}")],
        ]
        await query.message.reply_text(
            text, parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(buttons)
        )
        return

    if data.startswith("refresh:"):
        cid = int(data.split(":")[1])
        stocks = q("""SELECT * FROM stock
                      WHERE country_id=? AND used=0
                      ORDER BY RANDOM() LIMIT 4""", (cid,), True)
        c = q("SELECT * FROM countries WHERE id=?", (cid,), True)[0]
        if not stocks:
            await query.message.reply_text("⚠️ No demo stock.")
            return
        text = f"{c['emoji']} <b>{c['name']}</b> • {c['service']}\n\n"
        for s in stocks:
            text += f"📱 <code>{s['number']}</code>\n"
        text += "\n⚠️ DEMO / TEST NUMBERS ONLY"
        await query.message.reply_text(
            text, parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔄 Refresh", callback_data=f"refresh:{cid}")],
                [InlineKeyboardButton("📋 Demo Code Generator", callback_data=f"demo:{cid}")],
            ])
        )
        return

    if data.startswith("demo:"):
        cid = int(data.split(":")[1])
        c = q("SELECT * FROM countries WHERE id=?", (cid,), True)[0]
        context.user_data["demo_country"] = cid
        await query.message.reply_text(
            f"{c['emoji']} <b>{c['service']} Demo Generator</b>\n\n"
            "Format:\n<code>249738383</code>\n\n"
            "প্রথম ৫ digit একই রেখে random demo number ও 6-digit demo code তৈরি হবে।",
            parse_mode=ParseMode.HTML
        )
        context.user_data["await_demo"] = True
        return

    if data == "traffic":
        await query.message.reply_text(
            "🔥 <b>DEMO LIVE TRAFFIC</b>\n\n" + setting("traffic_body"),
            parse_mode=ParseMode.HTML
        )
        return

    if data == "support":
        await query.message.reply_text(
            f"🆘 <b>Support</b>\n\nAdmin: {setting('support')}",
            parse_mode=ParseMode.HTML
        )
        return

    if data == "stats":
        u = user_row(uid)
        await query.message.reply_text(
            "📊 <b>My Stats</b>\n\n"
            f"🆔 User ID: <code>{u['user_id']}</code>\n"
            f"👤 Name: {u['name']}\n"
            f"🔗 Username: @{u['username'] if u['username'] else 'N/A'}\n"
            f"📅 Joined: {u['joined_at'][:10]}\n"
            f"💎 Package: {u['package'] or 'None'}\n"
            f"💵 Price: ${u['price'] or 0:.2f}\n"
            f"⏳ Expires: {(u['sub_expires'] or 'N/A')[:10]}",
            parse_mode=ParseMode.HTML
        )
        return

    # ---------- Admin callbacks ----------
    if is_admin(uid):
        await admin_callback(query, context)

# ---------- Admin ----------

async def admin_callback(query, context):
    data = query.data

    if data == "admin_menu":
        await query.message.reply_text("👑 <b>MAIN ADMIN PANEL</b>",
            parse_mode=ParseMode.HTML, reply_markup=admin_menu())
        return

    if data == "a_countries":
        rows = q("SELECT * FROM countries ORDER BY id", fetch=True)
        text = "🌍 <b>Countries</b>\n\n"
        for c in rows:
            status = "🔴 HIDDEN" if c["hidden"] else "🟢 VISIBLE"
            text += f"{c['id']}. {c['emoji']} {c['name']} • {c['service']} • {status}\n"
        await query.message.reply_text(
            text + "\n\n"
            "Use:\n"
            "/country_add Emoji|Name|Service\n"
            "/country_hide ID\n"
            "/country_show ID\n"
            "/country_edit ID|Emoji|Name|Service",
            parse_mode=ParseMode.HTML
        )
        return

    if data == "a_packages":
        rows = q("SELECT * FROM packages ORDER BY id", fetch=True)
        text = "💳 <b>Packages</b>\n\n"
        for p in rows:
            text += f"{p['id']}. {p['title']} — {p['days']} days — ${p['price']}\n"
        text += "\n/package_add Title|Days|Price\n/package_edit ID|Title|Days|Price"
        await query.message.reply_text(text, parse_mode=ParseMode.HTML)
        return

    if data == "a_stock":
        await query.message.reply_text(
            "📦 <b>Demo Stock</b>\n\n"
            "/stock_add CountryID|number\n"
            "/stock_delete ID\n"
            "/stock_list CountryID\n\n"
            "Bulk file upload: send a .txt file after /stock_file CountryID",
            parse_mode=ParseMode.HTML
        )
        return

    if data == "a_payments":
        rows = q("""SELECT payments.*, users.name, packages.title
                    FROM payments
                    JOIN users ON users.user_id=payments.user_id
                    JOIN packages ON packages.id=payments.package_id
                    WHERE payments.status='pending'
                    ORDER BY payments.id DESC""", fetch=True)
        if not rows:
            await query.message.reply_text("💰 No pending payments.")
            return
        text = "💰 <b>Pending Payments</b>\n\n"
        buttons=[]
        for p in rows:
            text += f"#{p['id']} • {p['name']} • {p['title']} • {p['trx']}\n"
            buttons.append([
                InlineKeyboardButton(f"✅ Approve #{p['id']}", callback_data=f"approve:{p['id']}"),
                InlineKeyboardButton(f"❌ Reject #{p['id']}", callback_data=f"reject:{p['id']}")
            ])
        await query.message.reply_text(text, parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(buttons))
        return

    if data == "a_traffic":
        await query.message.reply_text(
            "🔥 <b>Traffic Editor</b>\n\n"
            "Send:\n/traffic_set your full demo traffic text",
            parse_mode=ParseMode.HTML
        )
        return

    if data == "a_settings":
        await query.message.reply_text(
            "⚙️ <b>Settings</b>\n\n"
            "/set_binance WALLET\n"
            "/set_bitget WALLET\n"
            "/set_support @username\n"
            "/set_otpgroup @demo_group\n"
            "/set_welcome text",
            parse_mode=ParseMode.HTML
        )
        return

    if data == "a_users":
        rows = q("SELECT COUNT(*) c FROM users", fetch=True)
        active = q("SELECT COUNT(*) c FROM users WHERE sub_expires IS NOT NULL", fetch=True)
        await query.message.reply_text(
            f"👥 Users: {rows[0]['c']}\n"
            f"💎 Subscribers: {active[0]['c']}",
            parse_mode=ParseMode.HTML
        )
        return

    if data.startswith("approve:") or data.startswith("reject:"):
        pid = int(data.split(":")[1])
        payment = q("SELECT * FROM payments WHERE id=?", (pid,), True)
        if not payment:
            await query.answer("Payment not found.", show_alert=True)
            return
        p = payment[0]
        if data.startswith("approve:"):
            pkg = q("SELECT * FROM packages WHERE id=?", (p["package_id"],), True)[0]
            expires = now() + timedelta(days=pkg["days"])
            q("""UPDATE users SET package=?,price=?,sub_started=?,sub_expires=?
                 WHERE user_id=?""",
              (pkg["title"], pkg["price"], now().isoformat(), expires.isoformat(), p["user_id"]))
            q("UPDATE payments SET status='approved' WHERE id=?", (pid,))
            await query.message.reply_text(f"✅ Payment #{pid} approved.")
            try:
                await context.bot.send_message(
                    p["user_id"],
                    f"🎉 <b>Subscription Activated</b>\n\n"
                    f"💎 {pkg['title']}\n"
                    f"⏳ Until: {expires.date()}",
                    parse_mode=ParseMode.HTML
                )
            except Exception:
                pass
        else:
            q("UPDATE payments SET status='rejected' WHERE id=?", (pid,))
            await query.message.reply_text(f"❌ Payment #{pid} rejected.")
        return

# ---------- User text ----------

async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    ensure_user(update.effective_user)
    text = update.message.text.strip()

    # Payment ID
    if context.user_data.get("await_payment"):
        pid = int(context.user_data.pop("await_payment"))
        if len(text) > 120:
            await update.message.reply_text("❌ Invalid payment ID.")
            return
        q("""INSERT INTO payments(user_id,package_id,trx,created_at)
             VALUES(?,?,?,?)""", (uid,pid,text,now().isoformat()))
        await update.message.reply_text(
            "✅ <b>Payment Request Sent</b>\n\n"
            "Admin manual review করবে।",
            parse_mode=ParseMode.HTML
        )
        try:
            await context.bot.send_message(
                ADMIN_ID,
                f"💰 <b>NEW PAYMENT</b>\n\n"
                f"User: <code>{uid}</code>\n"
                f"TRX/Order ID: <code>{text}</code>\n\n"
                f"Approve করতে /admin → Payments",
                parse_mode=ParseMode.HTML
            )
        except Exception:
            pass
        return

    # Demo generator
    if context.user_data.get("await_demo"):
        cid = context.user_data.get("demo_country")
        digits = re.sub(r"\D", "", text)
        if len(digits) < 5:
            await update.message.reply_text("❌ Minimum 5 digits.")
            return

        country = q("SELECT * FROM countries WHERE id=?", (cid,), True)[0]
        fixed = digits[:5]
        rand_tail = "".join(random.choice(string.digits) for _ in range(random.choice([5,6,7])))
        demo_number = fixed + rand_tail
        demo_code = "".join(random.choice(string.digits) for _ in range(6))

        await update.message.reply_text(
            f"{country['emoji']} <b>{country['service']}</b>\n\n"
            f"📱 <code>{demo_number}</code>\n"
            f"🔢 <code>{demo_code}</code>\n\n"
            "⚠️ DEMO / TEST DATA ONLY",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📋 Copy Demo Code", callback_data="noop")]
            ])
        )
        context.user_data.clear()
        return

# ---------- Admin commands ----------

async def admin_cmd(update, context):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ Admin only.")
        return
    await update.message.reply_text("👑 <b>MAIN ADMIN PANEL</b>",
        parse_mode=ParseMode.HTML, reply_markup=admin_menu())

async def country_add(update, context):
    if not is_admin(update.effective_user.id): return
    raw = update.message.text.partition(" ")[2]
    try:
        emoji,name,service = [x.strip() for x in raw.split("|",2)]
        q("INSERT INTO countries(name,emoji,service) VALUES(?,?,?)",(name,emoji,service))
        await update.message.reply_text("✅ Country added.")
    except Exception:
        await update.message.reply_text("Format: /country_add 🇧🇩|Bangladesh|WhatsApp")

async def country_hide(update, context):
    if not is_admin(update.effective_user.id): return
    cid = int(context.args[0])
    q("UPDATE countries SET hidden=1 WHERE id=?", (cid,))
    await update.message.reply_text("🔴 Country hidden.")

async def country_show(update, context):
    if not is_admin(update.effective_user.id): return
    cid = int(context.args[0])
    q("UPDATE countries SET hidden=0 WHERE id=?", (cid,))
    await update.message.reply_text("🟢 Country visible.")

async def country_edit(update, context):
    if not is_admin(update.effective_user.id): return
    raw = update.message.text.partition(" ")[2]
    cid,emoji,name,service = [x.strip() for x in raw.split("|",3)]
    q("UPDATE countries SET emoji=?,name=?,service=? WHERE id=?",
      (emoji,name,service,int(cid)))
    await update.message.reply_text("✅ Country updated.")

async def package_add(update, context):
    if not is_admin(update.effective_user.id): return
    raw = update.message.text.partition(" ")[2]
    title,days,price = [x.strip() for x in raw.split("|",2)]
    q("INSERT INTO packages(title,days,price) VALUES(?,?,?)",
      (title,int(days),float(price)))
    await update.message.reply_text("✅ Package added.")

async def package_edit(update, context):
    if not is_admin(update.effective_user.id): return
    raw = update.message.text.partition(" ")[2]
    pid,title,days,price = [x.strip() for x in raw.split("|",3)]
    q("UPDATE packages SET title=?,days=?,price=? WHERE id=?",
      (title,int(days),float(price),int(pid)))
    await update.message.reply_text("✅ Package updated.")

async def stock_add(update, context):
    if not is_admin(update.effective_user.id): return
    raw = update.message.text.partition(" ")[2]
    cid,number = [x.strip() for x in raw.split("|",1)]
    q("INSERT INTO stock(country_id,number) VALUES(?,?)",(int(cid),number))
    await update.message.reply_text("✅ Demo stock added.")

async def stock_delete(update, context):
    if not is_admin(update.effective_user.id): return
    sid = int(context.args[0])
    q("DELETE FROM stock WHERE id=?", (sid,))
    await update.message.reply_text("🗑️ Stock deleted.")

async def stock_list(update, context):
    if not is_admin(update.effective_user.id): return
    cid = int(context.args[0])
    rows = q("SELECT * FROM stock WHERE country_id=? AND used=0 ORDER BY id", (cid,), True)
    if not rows:
        await update.message.reply_text("📭 Empty.")
        return
    text = "📦 <b>Demo Stock</b>\n\n"
    for r in rows[:100]:
        text += f"ID {r['id']} — <code>{r['number']}</code>\n"
    await update.message.reply_text(text, parse_mode=ParseMode.HTML)

async def traffic_set(update, context):
    if not is_admin(update.effective_user.id): return
    body = update.message.text.partition(" ")[2]
    if not body:
        await update.message.reply_text("Send traffic text after /traffic_set")
        return
    q("UPDATE traffic SET body=? WHERE id=1", (body,))
    q("INSERT OR IGNORE INTO settings(key,value) VALUES('traffic_body',?)", (body,))
    q("UPDATE settings SET value=? WHERE key='traffic_body'", (body,))
    await update.message.reply_text("🔥 Traffic updated.")

async def set_setting_cmd(update, context, key):
    if not is_admin(update.effective_user.id): return
    value = update.message.text.partition(" ")[2].strip()
    if not value:
        await update.message.reply_text("Missing value.")
        return
    q("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
      (key,value))
    await update.message.reply_text("✅ Setting updated.")

async def on_document(update, context):
    if not is_admin(update.effective_user.id):
        return
    if not context.user_data.get("stock_file_country"):
        await update.message.reply_text(
            "Use /stock_file CountryID first, then upload a .txt file."
        )
        return

    cid = context.user_data.pop("stock_file_country")
    doc = update.message.document
    tgfile = await context.bot.get_file(doc.file_id)
    data = await tgfile.download_as_bytearray()

    lines = [x.strip() for x in bytes(data).decode("utf-8","ignore").splitlines()]
    count = 0
    for line in lines:
        if line:
            q("INSERT INTO stock(country_id,number) VALUES(?,?)",(cid,line))
            count += 1
    await update.message.reply_text(f"✅ Added {count} DEMO stock items.")

async def stock_file(update, context):
    if not is_admin(update.effective_user.id): return
    cid = int(context.args[0])
    context.user_data["stock_file_country"] = cid
    await update.message.reply_text(
        f"📦 Country ID {cid} selected.\nNow send a .txt demo stock file."
    )

# ---------- Main ----------

def main():
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("admin", admin_cmd))

    app.add_handler(CommandHandler("country_add", country_add))
    app.add_handler(CommandHandler("country_hide", country_hide))
    app.add_handler(CommandHandler("country_show", country_show))
    app.add_handler(CommandHandler("country_edit", country_edit))

    app.add_handler(CommandHandler("package_add", package_add))
    app.add_handler(CommandHandler("package_edit", package_edit))

    app.add_handler(CommandHandler("stock_add", stock_add))
    app.add_handler(CommandHandler("stock_delete", stock_delete))
    app.add_handler(CommandHandler("stock_list", stock_list))
    app.add_handler(CommandHandler("stock_file", stock_file))

    app.add_handler(CommandHandler("traffic_set", traffic_set))

    app.add_handler(CommandHandler("set_binance",
        lambda u,c: set_setting_cmd(u,c,"wallet_binance")))
    app.add_handler(CommandHandler("set_bitget",
        lambda u,c: set_setting_cmd(u,c,"wallet_bitget")))
    app.add_handler(CommandHandler("set_support",
        lambda u,c: set_setting_cmd(u,c,"support")))
    app.add_handler(CommandHandler("set_otpgroup",
        lambda u,c: set_setting_cmd(u,c,"otp_group")))
    app.add_handler(CommandHandler("set_welcome",
        lambda u,c: set_setting_cmd(u,c,"welcome")))

    app.add_handler(CallbackQueryHandler(callback))
    app.add_handler(MessageHandler(filters.Document.ALL, on_document))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler))

    print("🔥 Premium Demo Bot started...")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
