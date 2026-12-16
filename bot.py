import os
import sqlite3
import logging
from contextlib import contextmanager
from datetime import datetime
from aiohttp import web
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    ReplyKeyboardMarkup, KeyboardButton
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ContextTypes, filters
)

# ============================================================
# DIGITAL STORE SHOP BOT
# Configure BOT_TOKEN and ADMIN_ID in your hosting Environment.
# ============================================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "PUT_BOT_TOKEN_HERE")
ADMIN_ID = int(os.getenv("ADMIN_ID", "123456789"))
DB_PATH = os.getenv("DB_PATH", "shop.db")
PORT = int(os.getenv("PORT", "10000"))

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
log = logging.getLogger(__name__)

MAIN_MENU = ReplyKeyboardMarkup(
    [
        [KeyboardButton("🛍 BUY PRODUCTS"), KeyboardButton("👤 MY PROFILE")],
        [KeyboardButton("🔐 TOKEN CODE"), KeyboardButton("💳 DEPOSIT")],
        [KeyboardButton("💰 BALANCE"), KeyboardButton("📦 ORDERS")],
        [KeyboardButton("🎁 REFERRAL"), KeyboardButton("☎️ SUPPORT")]
    ],
    resize_keyboard=True
)

@contextmanager
def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

def init_db():
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
            balance REAL DEFAULT 0, referred_by INTEGER, joined_at TEXT,
            banned INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS products(
            id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT, name TEXT,
            description TEXT, price REAL, stock INTEGER DEFAULT 0,
            active INTEGER DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS orders(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER,
            product_id INTEGER, product_name TEXT, amount REAL,
            status TEXT DEFAULT 'Pending', details TEXT, created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS deposits(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER,
            amount REAL, method TEXT, trxid TEXT, screenshot_id TEXT,
            status TEXT DEFAULT 'Pending', created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
        """)
        defaults = {
            "bkash_number": "আপনার bKash নম্বর সেট করুন",
            "nagad_number": "আপনার Nagad নম্বর সেট করুন",
            "support": "@YourSupport",
            "referral_percent": "5",
            "min_deposit": "20",
            "maintenance": "0"
        }
        for k, v in defaults.items():
            con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))

def setting(key):
    with db() as con:
        row = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else ""

def set_setting(key, value):
    with db() as con:
        con.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value))
        )

def is_admin(user_id):
    return user_id == ADMIN_ID

def money(value):
    return f"{float(value):.2f}".rstrip("0").rstrip(".")

def admin_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 Statistics", callback_data="adm:stats"),
         InlineKeyboardButton("🛍 Products", callback_data="adm:products")],
        [InlineKeyboardButton("👥 Users", callback_data="adm:users"),
         InlineKeyboardButton("💳 Deposits", callback_data="adm:deposits")],
        [InlineKeyboardButton("📦 Orders", callback_data="adm:orders"),
         InlineKeyboardButton("⚙️ Deposit Settings", callback_data="adm:depositset")],
        [InlineKeyboardButton("🎁 Referral Bonus", callback_data="adm:referral"),
         InlineKeyboardButton("☎️ Support", callback_data="adm:support")],
        [InlineKeyboardButton("📢 Broadcast", callback_data="adm:broadcast"),
         InlineKeyboardButton("🚦 Maintenance", callback_data="adm:maintenance")]
    ])

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    args = context.args
    referrer = None
    if args and args[0].isdigit():
        candidate = int(args[0])
        if candidate != user.id:
            with db() as con:
                exists = con.execute("SELECT user_id FROM users WHERE user_id=?", (candidate,)).fetchone()
                if exists:
                    referrer = candidate
    with db() as con:
        con.execute(
            "INSERT OR IGNORE INTO users(user_id,username,first_name,referred_by,joined_at) "
            "VALUES(?,?,?,?,?)",
            (user.id, user.username or "", user.first_name or "", referrer, datetime.utcnow().isoformat())
        )
        con.execute(
            "UPDATE users SET username=?,first_name=? WHERE user_id=?",
            (user.username or "", user.first_name or "", user.id)
        )
    if setting("maintenance") == "1" and not is_admin(user.id):
        await update.message.reply_text("🛠 বটটি সাময়িক রক্ষণাবেক্ষণে আছে। পরে আবার চেষ্টা করুন।")
        return
    await update.message.reply_text(
        f"✨ স্বাগতম, {user.first_name}!\n\nDigital Store Shop-এ আপনাকে স্বাগতম।",
        reply_markup=MAIN_MENU
    )

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("flow", None)
    context.user_data.pop("admin_action", None)
    await update.message.reply_text("প্রক্রিয়াটি বাতিল হয়েছে।", reply_markup=MAIN_MENU)

async def admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    await update.message.reply_text("🛠 Admin Dashboard", reply_markup=admin_keyboard())

async def admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.edit_message_text("⛔ অনুমতি নেই।")
        return
    data = q.data

    if data.startswith("dep:"):
        _, action, dep_id = data.split(":")
        dep_id = int(dep_id)
        with db() as con:
            dep = con.execute("SELECT * FROM deposits WHERE id=?", (dep_id,)).fetchone()
            if not dep or dep["status"] != "Pending":
                await q.edit_message_text("এই ডিপোজিটটি ইতোমধ্যে প্রসেস করা হয়েছে।")
                return
            if action == "approve":
                con.execute("UPDATE deposits SET status='Approved' WHERE id=?", (dep_id,))
                con.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (dep["amount"], dep["user_id"]))
                user_row = con.execute("SELECT referred_by FROM users WHERE user_id=?", (dep["user_id"],)).fetchone()
                if user_row and user_row["referred_by"]:
                    bonus = dep["amount"] * float(setting("referral_percent") or 0) / 100
                    con.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (bonus, user_row["referred_by"]))
            else:
                con.execute("UPDATE deposits SET status='Rejected' WHERE id=?", (dep_id,))
        try:
            msg = "✅ আপনার ডিপোজিট অনুমোদিত হয়েছে। ব্যালেন্স যোগ হয়েছে।" if action == "approve" else "❌ আপনার ডিপোজিট বাতিল করা হয়েছে।"
            await context.bot.send_message(dep["user_id"], msg)
        except Exception:
            pass
        await q.edit_message_text(f"Deposit #{dep_id}: {action.title()} করা হয়েছে।")
        return

    if data.startswith("adm:"):
        section = data.split(":", 1)[1]
        if section == "stats":
            with db() as con:
                users = con.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
                products = con.execute("SELECT COUNT(*) n FROM products WHERE active=1").fetchone()["n"]
                orders = con.execute("SELECT COUNT(*) n FROM orders").fetchone()["n"]
                deposits = con.execute("SELECT COUNT(*) n FROM deposits WHERE status='Pending'").fetchone()["n"]
                bal = con.execute("SELECT COALESCE(SUM(balance),0) n FROM users").fetchone()["n"]
            await q.edit_message_text(
                f"📊 Statistics\nUsers: {users}\nActive products: {products}\nOrders: {orders}\nPending deposits: {deposits}\nUser balance total: ৳{money(bal)}",
                reply_markup=admin_keyboard()
            )
        elif section == "products":
            context.user_data["admin_action"] = "product_menu"
            with db() as con:
                rows = con.execute("SELECT * FROM products ORDER BY id DESC LIMIT 20").fetchall()
            lines = [f"#{r['id']} {r['name']} | ৳{money(r['price'])} | Stock: {r['stock']} | {'Active' if r['active'] else 'Off'}" for r in rows]
            await q.edit_message_text(
                "🛍 Product Management\n\n" + ("\n".join(lines) if lines else "কোনো প্রোডাক্ট নেই।") +
                "\n\nনতুন: /addproduct Category|Name|Description|Price|Stock\n"
                "এডিট: /editproduct ID|Category|Name|Description|Price|Stock|Active(1/0)\n"
                "ডিলিট: /deleteproduct ID",
                reply_markup=admin_keyboard()
            )
        elif section == "users":
            context.user_data["admin_action"] = None
            with db() as con:
                rows = con.execute("SELECT user_id,username,balance,banned FROM users ORDER BY joined_at DESC LIMIT 15").fetchall()
            lines = [f"{r['user_id']} @{r['username']} | ৳{money(r['balance'])} | {'BANNED' if r['banned'] else 'Active'}" for r in rows]
            await q.edit_message_text(
                "👥 সর্বশেষ ইউজার:\n" + ("\n".join(lines) if lines else "কোনো ইউজার নেই।") +
                "\n\nকমান্ড:\n/user ID\n/ban ID\n/unban ID\n/balanceadd ID|Amount\n/balanceremove ID|Amount",
                reply_markup=admin_keyboard()
            )
        elif section == "deposits":
            with db() as con:
                rows = con.execute("SELECT * FROM deposits WHERE status='Pending' ORDER BY id DESC LIMIT 10").fetchall()
            if not rows:
                await q.edit_message_text("Pending deposit নেই।", reply_markup=admin_keyboard())
            else:
                await q.edit_message_text("Pending deposits:\n" + "\n".join(
                    f"#{r['id']} User:{r['user_id']} ৳{money(r['amount'])} {r['method']} TrxID:{r['trxid']}" for r in rows
                ), reply_markup=admin_keyboard())
        elif section == "orders":
            with db() as con:
                rows = con.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 15").fetchall()
            lines = [f"#{r['id']} User:{r['user_id']} {r['product_name']} ৳{money(r['amount'])} [{r['status']}]" for r in rows]
            await q.edit_message_text(
                "📦 Recent Orders:\n" + ("\n".join(lines) if lines else "কোনো অর্ডার নেই।") +
                "\n\n/deliver ORDER_ID|Delivery details\n/orderstatus ORDER_ID|Status",
                reply_markup=admin_keyboard()
            )
        elif section == "depositset":
            await q.edit_message_text(
                f"💳 Deposit Settings\nbKash: {setting('bkash_number')}\nNagad: {setting('nagad_number')}\nMinimum: ৳{setting('min_deposit')}\n\n"
                "/setbkash নম্বর\n/setnagad নম্বর\n/setmindeposit Amount",
                reply_markup=admin_keyboard()
            )
        elif section == "referral":
            await q.edit_message_text(
                f"🎁 বর্তমান Referral Bonus: {setting('referral_percent')}%\nপরিবর্তন: /setreferral Percent",
                reply_markup=admin_keyboard()
            )
        elif section == "support":
            await q.edit_message_text(
                f"☎️ বর্তমান Support: {setting('support')}\nপরিবর্তন: /setsupport @username",
                reply_markup=admin_keyboard()
            )
        elif section == "broadcast":
            context.user_data["admin_action"] = "broadcast"
            await q.edit_message_text("📢 এখন যে মেসেজটি সব ইউজারকে পাঠাতে চান, সেটি লিখুন। বাতিল করতে /cancel দিন।")
        elif section == "maintenance":
            new_value = "0" if setting("maintenance") == "1" else "1"
            set_setting("maintenance", new_value)
            await q.edit_message_text(
                f"Maintenance Mode: {'ON 🛠' if new_value == '1' else 'OFF ✅'}",
                reply_markup=admin_keyboard()
            )

async def addproduct(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    raw = update.message.text.partition(" ")[2]
    try:
        category, name, desc, price, stock = [x.strip() for x in raw.split("|", 4)]
        price, stock = float(price), int(stock)
        if price < 0 or stock < 0:
            raise ValueError()
        with db() as con:
            con.execute("INSERT INTO products(category,name,description,price,stock) VALUES(?,?,?,?,?)",
                        (category, name, desc, price, stock))
        await update.message.reply_text("✅ Product যোগ হয়েছে।")
    except Exception:
        await update.message.reply_text("ফরম্যাট: /addproduct Category|Name|Description|Price|Stock")

async def editproduct(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    try:
        pid, category, name, desc, price, stock, active = [x.strip() for x in update.message.text.partition(" ")[2].split("|", 6)]
        with db() as con:
            cur = con.execute(
                "UPDATE products SET category=?,name=?,description=?,price=?,stock=?,active=? WHERE id=?",
                (category, name, desc, float(price), int(stock), int(active), int(pid))
            )
        await update.message.reply_text("✅ Product আপডেট হয়েছে।" if cur.rowcount else "Product ID পাওয়া যায়নি।")
    except Exception:
        await update.message.reply_text("ফরম্যাট: /editproduct ID|Category|Name|Description|Price|Stock|Active(1/0)")

async def deleteproduct(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    try:
        pid = int(context.args[0])
        with db() as con:
            cur = con.execute("UPDATE products SET active=0 WHERE id=?", (pid,))
        await update.message.reply_text("✅ Product বন্ধ করা হয়েছে।" if cur.rowcount else "Product পাওয়া যায়নি।")
    except Exception:
        await update.message.reply_text("ব্যবহার: /deleteproduct ID")

async def user_info(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    try:
        uid = int(context.args[0])
        with db() as con:
            r = con.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone()
        if not r:
            await update.message.reply_text("ইউজার পাওয়া যায়নি।")
        else:
            await update.message.reply_text(
                f"User: {uid}\nUsername: @{r['username']}\nBalance: ৳{money(r['balance'])}\nBanned: {r['banned']}"
            )
    except Exception:
        await update.message.reply_text("ব্যবহার: /user ID")

async def ban_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    await set_ban(update, context, 1)

async def unban_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    await set_ban(update, context, 0)

async def set_ban(update, context, value):
    try:
        uid = int(context.args[0])
        with db() as con:
            cur = con.execute("UPDATE users SET banned=? WHERE user_id=?", (value, uid))
        await update.message.reply_text(("🚫 Ban করা হয়েছে।" if value else "✅ Unban করা হয়েছে।") if cur.rowcount else "ইউজার পাওয়া যায়নি।")
    except Exception:
        await update.message.reply_text("ব্যবহার: /ban ID অথবা /unban ID")

async def adjust_balance(update: Update, context: ContextTypes.DEFAULT_TYPE, sign):
    if not is_admin(update.effective_user.id):
        return
    try:
        uid_s, amount_s = update.message.text.partition(" ")[2].split("|", 1)
        uid, amount = int(uid_s.strip()), float(amount_s.strip())
        if amount <= 0:
            raise ValueError()
        with db() as con:
            row = con.execute("SELECT balance FROM users WHERE user_id=?", (uid,)).fetchone()
            if not row:
                await update.message.reply_text("ইউজার পাওয়া যায়নি।")
                return
            if sign < 0 and row["balance"] < amount:
                await update.message.reply_text("ইউজারের ব্যালেন্স যথেষ্ট নয়।")
                return
            con.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (sign * amount, uid))
        await update.message.reply_text("✅ ব্যালেন্স আপডেট হয়েছে।")
        try:
            await context.bot.send_message(uid, f"আপনার ব্যালেন্স {'যোগ' if sign > 0 else 'কমানো'} হয়েছে: ৳{money(amount)}")
        except Exception:
            pass
    except Exception:
        await update.message.reply_text("ফরম্যাট: /balanceadd ID|Amount অথবা /balanceremove ID|Amount")

async def balance_add(update, context):
    await adjust_balance(update, context, 1)

async def balance_remove(update, context):
    await adjust_balance(update, context, -1)

async def simple_setting(update: Update, context: ContextTypes.DEFAULT_TYPE, key, label):
    if not is_admin(update.effective_user.id):
        return
    value = update.message.text.partition(" ")[2].strip()
    if not value:
        await update.message.reply_text(f"ব্যবহার: /{context.bot_data.get('last_command','')} VALUE")
        return
    set_setting(key, value)
    await update.message.reply_text(f"✅ {label} আপডেট হয়েছে: {value}")

async def setbkash(update, context):
    if not is_admin(update.effective_user.id): return
    await simple_setting(update, context, "bkash_number", "bKash নম্বর")

async def setnagad(update, context):
    if not is_admin(update.effective_user.id): return
    await simple_setting(update, context, "nagad_number", "Nagad নম্বর")

async def setmindeposit(update, context):
    if not is_admin(update.effective_user.id): return
    try:
        v = float(context.args[0])
        if v <= 0: raise ValueError()
        set_setting("min_deposit", v)
        await update.message.reply_text(f"✅ Minimum deposit ৳{money(v)}")
    except Exception:
        await update.message.reply_text("ব্যবহার: /setmindeposit 50")

async def setreferral(update, context):
    if not is_admin(update.effective_user.id): return
    try:
        v = float(context.args[0])
        if not 0 <= v <= 100: raise ValueError()
        set_setting("referral_percent", v)
        await update.message.reply_text(f"✅ Referral bonus {money(v)}%")
    except Exception:
        await update.message.reply_text("ব্যবহার: /setreferral 5")

async def setsupport(update, context):
    if not is_admin(update.effective_user.id): return
    v = update.message.text.partition(" ")[2].strip()
    if not v:
        await update.message.reply_text("ব্যবহার: /setsupport @username")
        return
    set_setting("support", v)
    await update.message.reply_text("✅ Support username আপডেট হয়েছে।")

async def deliver(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    try:
        oid_s, details = update.message.text.partition(" ")[2].split("|", 1)
        oid = int(oid_s.strip())
        with db() as con:
            order = con.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
            if not order:
                await update.message.reply_text("Order পাওয়া যায়নি।")
                return
            con.execute("UPDATE orders SET status='Delivered',details=? WHERE id=?", (details.strip(), oid))
        await context.bot.send_message(order["user_id"], f"✅ আপনার Order #{oid} ডেলিভারি হয়েছে:\n\n{details.strip()}")
        await update.message.reply_text("✅ Order delivered.")
    except Exception:
        await update.message.reply_text("ফরম্যাট: /deliver ORDER_ID|Delivery details")

async def orderstatus(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    try:
        oid_s, status = update.message.text.partition(" ")[2].split("|", 1)
        with db() as con:
            cur = con.execute("UPDATE orders SET status=? WHERE id=?", (status.strip(), int(oid_s)))
        await update.message.reply_text("✅ Order status আপডেট হয়েছে।" if cur.rowcount else "Order পাওয়া যায়নি।")
    except Exception:
        await update.message.reply_text("ফরম্যাট: /orderstatus ORDER_ID|Status")

async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text_in = (update.message.text or "").strip()

    if is_admin(user_id) and context.user_data.get("admin_action") == "broadcast":
        context.user_data.pop("admin_action", None)
        with db() as con:
            ids = [r["user_id"] for r in con.execute("SELECT user_id FROM users WHERE banned=0").fetchall()]
        sent = failed = 0
        for uid in ids:
            try:
                await context.bot.send_message(uid, text_in)
                sent += 1
            except Exception:
                failed += 1
        await update.message.reply_text(f"📢 Broadcast শেষ। Sent: {sent}, Failed: {failed}", reply_markup=admin_keyboard())
        return

    with db() as con:
        u = con.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
    if u and u["banned"] and not is_admin(user_id):
        await update.message.reply_text("⛔ আপনার অ্যাকাউন্ট সীমাবদ্ধ করা হয়েছে।")
        return
    if setting("maintenance") == "1" and not is_admin(user_id):
        await update.message.reply_text("🛠 বটটি সাময়িক রক্ষণাবেক্ষণে আছে।")
        return

    flow = context.user_data.get("flow")
    if flow == "deposit_amount":
        try:
            amount = float(text_in)
            if amount < float(setting("min_deposit") or 0) or amount <= 0:
                raise ValueError()
            context.user_data["deposit_amount"] = amount
            context.user_data["flow"] = "deposit_method"
            await update.message.reply_text(
                "পেমেন্ট মেথড নির্বাচন করুন:",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("bKash", callback_data="method:bkash"),
                     InlineKeyboardButton("Nagad", callback_data="method:nagad")]
                ])
            )
        except Exception:
            await update.message.reply_text(f"সঠিক পরিমাণ লিখুন। Minimum ৳{setting('min_deposit')}")
        return
    if flow == "deposit_trx":
        if len(text_in) < 4:
            await update.message.reply_text("সঠিক TrxID দিন।")
            return
        context.user_data["deposit_trxid"] = text_in
        context.user_data["flow"] = "deposit_photo"
        await update.message.reply_text("এখন পেমেন্টের Screenshot পাঠান।")
        return
    if flow == "token_code":
        # Do not collect passwords, cookies, session tokens, or account credentials.
        if len(text_in) > 100 or not text_in.replace("-", "").replace("_", "").isalnum():
            await update.message.reply_text("শুধু আপনার Order/Reference Code দিন। পাসওয়ার্ড বা লগইন টোকেন পাঠাবেন না।")
            return
        await update.message.reply_text(f"✅ Reference Code গ্রহণ করা হয়েছে: {text_in}\nএটি সংরক্ষণের জন্য Admin-এর সাথে যোগাযোগ করুন।", reply_markup=MAIN_MENU)
        context.user_data.pop("flow", None)
        return

    if text_in == "🛍 BUY PRODUCTS":
        with db() as con:
            products = con.execute("SELECT * FROM products WHERE active=1 AND stock>0 ORDER BY id DESC").fetchall()
        if not products:
            await update.message.reply_text("দুঃখিত, এখন কোনো Product Stock-এ নেই।", reply_markup=MAIN_MENU)
            return
        buttons = [[InlineKeyboardButton(
            f"{p['name']} — ৳{money(p['price'])} (Stock {p['stock']})",
            callback_data=f"buy:{p['id']}"
        )] for p in products]
        await update.message.reply_text("পছন্দের Product নির্বাচন করুন:", reply_markup=InlineKeyboardMarkup(buttons))
    elif text_in == "👤 MY PROFILE":
        with db() as con:
            r = con.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
        await update.message.reply_text(
            f"👤 MY PROFILE\nName: {update.effective_user.first_name}\nID: {user_id}\nBalance: ৳{money(r['balance'] if r else 0)}",
            reply_markup=MAIN_MENU
        )
    elif text_in == "🔐 TOKEN CODE":
        context.user_data["flow"] = "token_code"
        await update.message.reply_text("আপনার Order/Reference Code দিন। পাসওয়ার্ড, Cookie, Session Token বা লগইন তথ্য পাঠাবেন না।\nবাতিল: /cancel")
    elif text_in == "💳 DEPOSIT":
        context.user_data["flow"] = "deposit_amount"
        await update.message.reply_text(f"কত টাকা Deposit করবেন? Minimum ৳{setting('min_deposit')}\nবাতিল: /cancel")
    elif text_in == "💰 BALANCE":
        with db() as con:
            r = con.execute("SELECT balance FROM users WHERE user_id=?", (user_id,)).fetchone()
        await update.message.reply_text(f"💰 আপনার Balance: ৳{money(r['balance'] if r else 0)}", reply_markup=MAIN_MENU)
    elif text_in == "📦 ORDERS":
        with db() as con:
            rows = con.execute("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 10", (user_id,)).fetchall()
        lines = [f"#{r['id']} {r['product_name']} — ৳{money(r['amount'])} [{r['status']}]" for r in rows]
        await update.message.reply_text("📦 আপনার Order History:\n" + ("\n".join(lines) if lines else "এখনো কোনো Order নেই।"), reply_markup=MAIN_MENU)
    elif text_in == "🎁 REFERRAL":
        bonus = setting("referral_percent")
        await update.message.reply_text(
            f"🎁 Referral System\nআপনার Link:\nhttps://t.me/{(await context.bot.get_me()).username}?start={user_id}\n"
            f"বন্ধুর Deposit-এ বর্তমান Bonus: {bonus}%",
            reply_markup=MAIN_MENU
        )
    elif text_in == "☎️ SUPPORT":
        await update.message.reply_text(f"☎️ Support: {setting('support')}", reply_markup=MAIN_MENU)
    else:
        await update.message.reply_text("মেনু থেকে একটি অপশন নির্বাচন করুন।", reply_markup=MAIN_MENU)

async def photo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data.get("flow") != "deposit_photo":
        return
    photo_id = update.message.photo[-1].file_id
    amount = float(context.user_data.get("deposit_amount", 0))
    method = context.user_data.get("deposit_method", "")
    trxid = context.user_data.get("deposit_trxid", "")
    with db() as con:
        cur = con.execute(
            "INSERT INTO deposits(user_id,amount,method,trxid,screenshot_id,created_at) VALUES(?,?,?,?,?,?)",
            (update.effective_user.id, amount, method, trxid, photo_id, datetime.utcnow().isoformat())
        )
        dep_id = cur.lastrowid
    context.user_data.clear()
    await update.message.reply_text("✅ Deposit request Admin-এর কাছে পাঠানো হয়েছে। Approval হলে Balance যোগ হবে।", reply_markup=MAIN_MENU)
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Approve", callback_data=f"dep:approve:{dep_id}"),
        InlineKeyboardButton("❌ Reject", callback_data=f"dep:reject:{dep_id}")
    ]])
    caption = f"💳 New Deposit #{dep_id}\nUser: {update.effective_user.id}\nAmount: ৳{money(amount)}\nMethod: {method}\nTrxID: {trxid}"
    try:
        await context.bot.send_photo(ADMIN_ID, photo=photo_id, caption=caption, reply_markup=keyboard)
    except Exception as e:
        log.exception("Could not notify admin about deposit: %s", e)

async def general_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = q.data
    if data.startswith("adm:") or data.startswith("dep:"):
        await admin_callback(update, context)
        return
    if data.startswith("method:"):
        if context.user_data.get("flow") != "deposit_method":
            return
        method = data.split(":", 1)[1]
        context.user_data["deposit_method"] = method
        number = setting("bkash_number" if method == "bkash" else "nagad_number")
        context.user_data["flow"] = "deposit_trx"
        await q.edit_message_text(
            f"আপনি {method.title()} নির্বাচন করেছেন।\nSend Money করুন: {number}\n"
            "তারপর TrxID লিখুন।"
        )
        return
    if data.startswith("buy:"):
        uid = q.from_user.id
        with db() as con:
            user = con.execute("SELECT balance,banned FROM users WHERE user_id=?", (uid,)).fetchone()
            product = con.execute("SELECT * FROM products WHERE id=? AND active=1", (int(data.split(":")[1]),)).fetchone()
            if not user or user["banned"]:
                await q.edit_message_text("⛔ আপনার অ্যাকাউন্টে কেনাকাটা করা যাচ্ছে না।")
                return
            if not product or product["stock"] <= 0:
                await q.edit_message_text("দুঃখিত, Product Stock শেষ।")
                return
            if user["balance"] < product["price"]:
                await q.edit_message_text(f"❌ পর্যাপ্ত Balance নেই। প্রয়োজন ৳{money(product['price'])}")
                return
            con.execute("UPDATE users SET balance=balance-? WHERE user_id=?", (product["price"], uid))
            con.execute("UPDATE products SET stock=stock-1 WHERE id=? AND stock>0", (product["id"],))
            cur = con.execute(
                "INSERT INTO orders(user_id,product_id,product_name,amount,status,created_at) VALUES(?,?,?,?,?,?)",
                (uid, product["id"], product["name"], product["price"], "Pending Delivery", datetime.utcnow().isoformat())
            )
            oid = cur.lastrowid
        await q.edit_message_text(f"✅ Order #{oid} তৈরি হয়েছে।\nProduct: {product['name']}\nAmount: ৳{money(product['price'])}\nAdmin ডেলিভারি দিলে পাবেন।")
        try:
            await context.bot.send_message(ADMIN_ID, f"📦 New Order #{oid}\nUser: {uid}\nProduct: {product['name']}\nAmount: ৳{money(product['price'])}\nডেলিভারি: /deliver {oid}|Delivery details")
        except Exception:
            pass

async def error_handler(update, context):
    log.exception("Unhandled bot error", exc_info=context.error)

async def health(request):
    return web.json_response({"status": "ok", "service": "Digital Store Shop Bot"})

async def post_init(app: Application):
    init_db()
    app.bot_data["web_runner"] = web.AppRunner(web.Application())
    app.bot_data["web_runner"].app.router.add_get("/", health)
    app.bot_data["web_runner"].app.router.add_get("/health", health)
    await app.bot_data["web_runner"].setup()
    site = web.TCPSite(app.bot_data["web_runner"], "0.0.0.0", PORT)
    await site.start()
    log.info("HTTP health server listening on port %s", PORT)

async def post_shutdown(app: Application):
    runner = app.bot_data.get("web_runner")
    if runner:
        await runner.cleanup()

def main():
    if BOT_TOKEN == "PUT_BOT_TOKEN_HERE":
        raise RuntimeError("Render Environment-এ BOT_TOKEN সেট করুন।")
    if ADMIN_ID == 123456789:
        log.warning("ADMIN_ID default আছে; Render Environment-এ নিজের Admin ID সেট করুন।")
    app = Application.builder().token(BOT_TOKEN).post_init(post_init).post_shutdown(post_shutdown).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("cancel", cancel))
    app.add_handler(CommandHandler("admin", admin))
    app.add_handler(CommandHandler("addproduct", addproduct))
    app.add_handler(CommandHandler("editproduct", editproduct))
    app.add_handler(CommandHandler("deleteproduct", deleteproduct))
    app.add_handler(CommandHandler("user", user_info))
    app.add_handler(CommandHandler("ban", ban_user))
    app.add_handler(CommandHandler("unban", unban_user))
    app.add_handler(CommandHandler("balanceadd", balance_add))
    app.add_handler(CommandHandler("balanceremove", balance_remove))
    app.add_handler(CommandHandler("setbkash", setbkash))
    app.add_handler(CommandHandler("setnagad", setnagad))
    app.add_handler(CommandHandler("setmindeposit", setmindeposit))
    app.add_handler(CommandHandler("setreferral", setreferral))
    app.add_handler(CommandHandler("setsupport", setsupport))
    app.add_handler(CommandHandler("deliver", deliver))
    app.add_handler(CommandHandler("orderstatus", orderstatus))
    app.add_handler(CallbackQueryHandler(general_callback))
    app.add_handler(MessageHandler(filters.PHOTO, photo_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler))
    app.add_error_handler(error_handler)

    log.info("Starting Telegram polling...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
