import os
import re
import sqlite3
import time
import urllib.parse
import requests
import asyncio
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, List, Dict, Any

from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

# =========================================================
# CONFIG / CONSTANTS
# =========================================================
DB_FILE = "tele_shop.sqlite3"
DEFAULT_VIETQR_TEMPLATE = "compact2"

VIETQR_BANKS = [
    ("Vietcombank", "vietcombank"),
    ("Techcombank", "techcombank"),
    ("MB Bank", "mbbank"),
    ("ACB", "acb"),
    ("VietinBank", "vietinbank"),
    ("BIDV", "bidv"),
    ("Sacombank", "sacombank"),
    ("TPBank", "tpbank"),
]

CODERENT_V2_CODES = {
    "Vietcombank": "VCB",
    "MB Bank": "MB",
    "BIDV": "BIDV",
    "Techcombank": "TCB",
    "ACB": "ACB",
    "TPBank": "TPB",
    "VPBank": "VPB",
    "OCB": "OCB",
    "MSB": "MSB",
    "ViettelMoney": "VTM",
    "SeABank": "SEA",
    "TheSieuRe": "TSR",
}

ADMIN_MODE = set()

# =========================================================
# HELPERS
# =========================================================
def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def safe_int(x, default=0) -> int:
    try:
        return int(str(x).replace(",", "").strip())
    except Exception:
        return default

def vietqr_image_url(bank_id, account_no, template, amount, add_info, account_name) -> str:
    base = f"https://img.vietqr.io/image/{bank_id}-{account_no}-{template}.png"
    qs = {"amount": str(max(0, int(amount))), "addInfo": add_info, "accountName": account_name or ""}
    return base + "?" + urllib.parse.urlencode(qs, safe="")

def build_coderent_v2_url(bank_name, token) -> str:
    code = CODERENT_V2_CODES.get(bank_name)
    if not code:
        raise ValueError(f"Bank V2 không hỗ trợ: {bank_name}")
    return f"https://api.coderent.one/api/{code}/historyv2/{token}"

# =========================================================
# DB
# =========================================================
def db_connect():
    con = sqlite3.connect(DB_FILE, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    con = db_connect()
    cur = con.cursor()
    cur.execute("CREATE TABLE IF NOT EXISTS users(user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, balance INTEGER DEFAULT 0, ref_by INTEGER, created_at TEXT)")
    cur.execute("CREATE TABLE IF NOT EXISTS categories(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, is_active INTEGER DEFAULT 1)")
    cur.execute("CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY AUTOINCREMENT, category_id INTEGER, name TEXT NOT NULL, price INTEGER NOT NULL, stock INTEGER DEFAULT 0, deliver_text TEXT DEFAULT '', is_active INTEGER DEFAULT 1)")
    cur.execute("CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, product_id INTEGER, price INTEGER, discount INTEGER DEFAULT 0, final_price INTEGER, coupon_code TEXT, status TEXT, created_at TEXT)")
    cur.execute("CREATE TABLE IF NOT EXISTS deposits(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, amount INTEGER, description TEXT, trans_id TEXT, status TEXT, created_at TEXT)")
    cur.execute("CREATE TABLE IF NOT EXISTS coupons(code TEXT PRIMARY KEY, discount_amount INTEGER DEFAULT 0, discount_percent INTEGER DEFAULT 0, apply_product_id INTEGER DEFAULT NULL, min_order INTEGER DEFAULT 0, is_active INTEGER DEFAULT 1, max_uses INTEGER DEFAULT 0, used_count INTEGER DEFAULT 0)")
    cur.execute("CREATE TABLE IF NOT EXISTS affiliate(user_id INTEGER PRIMARY KEY, percent INTEGER DEFAULT 5)")
    cur.execute("CREATE TABLE IF NOT EXISTS affiliate_earnings(id INTEGER PRIMARY KEY AUTOINCREMENT, referrer_id INTEGER, referred_user_id INTEGER, order_id INTEGER, amount INTEGER, created_at TEXT)")
    cur.execute("CREATE TABLE IF NOT EXISTS bank_seen(transaction_id TEXT PRIMARY KEY, seen_at TEXT)")
    con.commit()
    con.close()

def upsert_user(tg_user):
    con = db_connect()
    cur = con.cursor()
    cur.execute("SELECT user_id FROM users WHERE user_id=?", (tg_user.id,))
    if cur.fetchone() is None:
        cur.execute("INSERT INTO users(user_id, username, first_name, balance, ref_by, created_at) VALUES(?,?,?,?,?,?)", (tg_user.id, tg_user.username or "", tg_user.first_name or "", 0, None, now_str()))
    else:
        cur.execute("UPDATE users SET username=?, first_name=? WHERE user_id=?", (tg_user.username or "", tg_user.first_name or "", tg_user.id))
    con.commit()
    con.close()

def set_ref_if_empty(user_id, ref_by):
    if user_id == ref_by:
        return
    con = db_connect()
    cur = con.cursor()
    cur.execute("SELECT ref_by FROM users WHERE user_id=?", (user_id,))
    r = cur.fetchone()
    if r and r["ref_by"] is None:
        cur.execute("UPDATE users SET ref_by=? WHERE user_id=?", (ref_by, user_id))
    con.commit()
    con.close()

def get_user(user_id):
    con = db_connect()
    cur = con.cursor()
    cur.execute("SELECT * FROM users WHERE user_id=?", (user_id,))
    r = cur.fetchone()
    con.close()
    return r

def get_balance(user_id) -> int:
    con = db_connect()
    cur = con.cursor()
    cur.execute("SELECT balance FROM users WHERE user_id=?", (user_id,))
    r = cur.fetchone()
    con.close()
    return int(r["balance"] or 0) if r else 0

def add_balance(user_id, amount):
    con = db_connect()
    cur = con.cursor()
    cur.execute("INSERT OR IGNORE INTO users(user_id, username, first_name, balance, ref_by, created_at) VALUES(?, '', '', 0, NULL, ?)", (int(user_id), now_str()))
    cur.execute("UPDATE users SET balance = COALESCE(balance,0) + ? WHERE user_id=?", (int(amount), int(user_id)))
    con.commit()
    con.close()

def subtract_balance(user_id, amount) -> bool:
    con = db_connect()
    cur = con.cursor()
    cur.execute("SELECT balance FROM users WHERE user_id=?", (user_id,))
    r = cur.fetchone()
    if not r or int(r["balance"] or 0) < amount:
        con.close()
        return False
    cur.execute("UPDATE users SET balance = balance - ? WHERE user_id=?", (int(amount), user_id))
    con.commit()
    con.close()
    return True

def add_category(name) -> int:
    con = db_connect()
    cur = con.cursor()
    cur.execute("INSERT INTO categories(name, is_active) VALUES(?,1)", (name,))
    con.commit()
    cid = cur.lastrowid
    con.close()
    return cid

def edit_category(cid, name):
    con = db_connect()
    cur = con.cursor()
    cur.execute("UPDATE categories SET name=? WHERE id=?", (name, cid))
    con.commit()
    con.close()

def delete_category(cid):
    con = db_connect()
    cur = con.cursor()
    cur.execute("UPDATE categories SET is_active=0 WHERE id=?", (cid,))
    con.commit()
    con.close()

def list_categories():
    con = db_connect()
    cur = con.cursor()
    cur.execute("SELECT id, name FROM categories WHERE is_active=1 ORDER BY id DESC")
    rows = cur.fetchall()
    con.close()
    return rows

def add_product(category_id, name, price, stock, deliver_text) -> int:
    con = db_connect()
    cur = con.cursor()
    cur.execute("INSERT INTO products(category_id, name, price, stock, deliver_text, is_active) VALUES(?,?,?,?,?,1)", (category_id, name, int(price), int(stock), deliver_text or ""))
    con.commit()
    pid = cur.lastrowid
    con.close()
    return pid

def edit_product(pid, name, price, stock, deliver_text):
    con = db_connect()
    cur = con.cursor()
    cur.execute("UPDATE products SET name=?, price=?, stock=?, deliver_text=? WHERE id=?", (name, int(price), int(stock), deliver_text or "", pid))
    con.commit()
    con.close()

def delete_product(pid):
    con = db_connect()
    cur = con.cursor()
    cur.execute("UPDATE products SET is_active=0 WHERE id=?", (pid,))
    con.commit()
    con.close()

def list_products_by_category(cid):
    con = db_connect()
    cur = con.cursor()
    cur.execute("SELECT id, name, price, stock FROM products WHERE is_active=1 AND category_id=? ORDER BY id DESC", (cid,))
    rows = cur.fetchall()
    con.close()
    return rows

def get_product(pid):
    con = db_connect()
    cur = con.cursor()
    cur.execute("SELECT * FROM products WHERE id=? AND is_active=1", (pid,))
    r = cur.fetchone()
    con.close()
    return r

def decrement_stock(pid) -> bool:
    con = db_connect()
    cur = con.cursor()
    cur.execute("SELECT stock FROM products WHERE id=?", (pid,))
    r = cur.fetchone()
    if not r or int(r["stock"] or 0) <= 0:
        con.close()
        return False
    cur.execute("UPDATE products SET stock = stock - 1 WHERE id=?", (pid,))
    con.commit()
    con.close()
    return True

def upsert_coupon(code, discount_amount, discount_percent, apply_product_id, min_order, max_uses):
    con = db_connect()
    cur = con.cursor()
    cur.execute("""
        INSERT INTO coupons(code, discount_amount, discount_percent, apply_product_id, min_order, is_active, max_uses, used_count)
        VALUES(?,?,?,?,?,1,?,0)
        ON CONFLICT(code) DO UPDATE SET
            discount_amount=excluded.discount_amount,
            discount_percent=excluded.discount_percent,
            apply_product_id=excluded.apply_product_id,
            min_order=excluded.min_order,
            max_uses=excluded.max_uses,
            is_active=1
    """, (code.upper(), int(discount_amount), int(discount_percent), apply_product_id, int(min_order), int(max_uses)))
    con.commit()
    con.close()

def disable_coupon(code):
    con = db_connect()
    cur = con.cursor()
    cur.execute("UPDATE coupons SET is_active=0 WHERE code=?", (code.upper(),))
    con.commit()
    con.close()

def get_coupon(code):
    con = db_connect()
    cur = con.cursor()
    cur.execute("SELECT * FROM coupons WHERE code=? AND is_active=1", (code.upper(),))
    r = cur.fetchone()
    con.close()
    return r

def mark_coupon_used(code):
    con = db_connect()
    cur = con.cursor()
    cur.execute("UPDATE coupons SET used_count = used_count + 1 WHERE code=?", (code.upper(),))
    con.commit()
    con.close()

def get_aff_percent(user_id) -> int:
    con = db_connect()
    cur = con.cursor()
    cur.execute("SELECT percent FROM affiliate WHERE user_id=?", (user_id,))
    r = cur.fetchone()
    if not r:
        cur.execute("INSERT OR IGNORE INTO affiliate(user_id, percent) VALUES(?,5)", (user_id,))
        con.commit()
        con.close()
        return 5
    con.close()
    return int(r["percent"] or 5)

def set_aff_percent(user_id, percent):
    con = db_connect()
    cur = con.cursor()
    cur.execute("INSERT INTO affiliate(user_id, percent) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET percent=excluded.percent", (user_id, int(percent)))
    con.commit()
    con.close()

def add_aff_earning(referrer_id, referred_user_id, order_id, amount):
    con = db_connect()
    cur = con.cursor()
    cur.execute("INSERT INTO affiliate_earnings(referrer_id, referred_user_id, order_id, amount, created_at) VALUES(?,?,?,?,?)", (referrer_id, referred_user_id, order_id, int(amount), now_str()))
    con.commit()
    con.close()

def create_order(user_id, product_id, price, discount, final_price, coupon_code, status) -> int:
    con = db_connect()
    cur = con.cursor()
    cur.execute("INSERT INTO orders(user_id, product_id, price, discount, final_price, coupon_code, status, created_at) VALUES(?,?,?,?,?,?,?,?)", (user_id, product_id, int(price), int(discount), int(final_price), coupon_code, status, now_str()))
    con.commit()
    oid = cur.lastrowid
    con.close()
    return oid

def list_orders(user_id, limit=20):
    con = db_connect()
    cur = con.cursor()
    cur.execute("SELECT o.id, o.final_price, o.status, o.created_at, p.name AS product_name FROM orders o LEFT JOIN products p ON p.id=o.product_id WHERE o.user_id=? ORDER BY o.id DESC LIMIT ?", (user_id, int(limit)))
    rows = cur.fetchall()
    con.close()
    return rows

def create_deposit(user_id, amount, description, trans_id, status):
    con = db_connect()
    cur = con.cursor()
    cur.execute("INSERT INTO deposits(user_id, amount, description, trans_id, status, created_at) VALUES(?,?,?,?,?,?)", (user_id, int(amount), description or "", trans_id or "", status, now_str()))
    con.commit()
    con.close()

def bank_tx_seen(transaction_id) -> bool:
    con = db_connect()
    cur = con.cursor()
    cur.execute("SELECT transaction_id FROM bank_seen WHERE transaction_id=?", (transaction_id,))
    r = cur.fetchone()
    con.close()
    return r is not None

def mark_bank_tx_seen(transaction_id):
    con = db_connect()
    cur = con.cursor()
    cur.execute("INSERT OR IGNORE INTO bank_seen(transaction_id, seen_at) VALUES(?,?)", (transaction_id, now_str()))
    con.commit()
    con.close()

# =========================================================
# CONFIG (READ FROM ENVIRONMENT ON RENDER)
# =========================================================
@dataclass
class BotConfig:
    admin_id: int = 0
    bot_token: str = ""
    log_group_id: int = 0
    start_video_path: str = ""
    vietqr_bank_name: str = "Vietcombank"
    vietqr_bank_id: str = "vietcombank"
    vietqr_stk: str = ""
    vietqr_ctk: str = ""
    vietqr_template: str = DEFAULT_VIETQR_TEMPLATE
    bank_v3_name: str = "Vietcombank"
    bank_v3_token: str = ""
    poll_interval: int = 15

def load_config_from_env() -> BotConfig:
    cfg = BotConfig()
    cfg.bot_token = os.environ.get("BOT_TOKEN", "").strip()
    cfg.admin_id = safe_int(os.environ.get("ADMIN_ID", "0"), 0)
    cfg.log_group_id = safe_int(os.environ.get("LOG_GROUP_ID", "0"), 0)
    cfg.start_video_path = os.environ.get("START_VIDEO_PATH", "").strip()
    cfg.vietqr_bank_name = os.environ.get("VIETQR_BANK_NAME", "Vietcombank").strip()
    cfg.vietqr_bank_id = dict(VIETQR_BANKS).get(cfg.vietqr_bank_name, "vietcombank")
    cfg.vietqr_stk = os.environ.get("VIETQR_STK", "").strip()
    cfg.vietqr_ctk = os.environ.get("VIETQR_CTK", "").strip()
    cfg.vietqr_template = os.environ.get("VIETQR_TEMPLATE", DEFAULT_VIETQR_TEMPLATE).strip() or DEFAULT_VIETQR_TEMPLATE
    cfg.bank_v3_name = os.environ.get("BANK_V3_NAME", "Vietcombank").strip()
    cfg.bank_v3_token = os.environ.get("BANK_V3_TOKEN", "").strip()
    cfg.poll_interval = max(5, safe_int(os.environ.get("POLL_INTERVAL", "15"), 15))
    return cfg

# =========================================================
# BOT RUNNER (HEADLESS)
# =========================================================
class BotRunner:
    def __init__(self):
        self.cfg = load_config_from_env()
        self._buy_cache: Dict[int, Dict[str, Any]] = {}
        self._bot_username: Optional[str] = None

    def user_main_keyboard(self, user_id):
        rows = [
            [InlineKeyboardButton("📦 Chuyên mục", callback_data="u:cats")],
            [InlineKeyboardButton("💳 Nạp tiền", callback_data="u:deposit"), InlineKeyboardButton("🧾 Lịch sử mua", callback_data="u:history")],
            [InlineKeyboardButton("🤝 Tiếp thị liên kết", callback_data="u:aff")],
        ]
        if user_id in ADMIN_MODE:
            rows.append([InlineKeyboardButton("🛠 Admin Panel", callback_data="a:panel")])
        return InlineKeyboardMarkup(rows)

    def admin_keyboard(self):
        rows = [
            [InlineKeyboardButton("➕ Thêm chuyên mục", callback_data="a:addcat"), InlineKeyboardButton("✏️ Sửa chuyên mục", callback_data="a:editcat")],
            [InlineKeyboardButton("🗑 Xóa chuyên mục", callback_data="a:delcat")],
            [InlineKeyboardButton("➕ Thêm sản phẩm", callback_data="a:addprod"), InlineKeyboardButton("✏️ Sửa sản phẩm", callback_data="a:editprod")],
            [InlineKeyboardButton("🗑 Xóa sản phẩm", callback_data="a:delprod")],
            [InlineKeyboardButton("🏷 Coupon: Thêm/Update", callback_data="a:addcoupon"), InlineKeyboardButton("🚫 Coupon: Tắt", callback_data="a:delcoupon")],
            [InlineKeyboardButton("💸 % Hoa hồng (Affiliate)", callback_data="a:setcomm")],
            [InlineKeyboardButton("📣 Broadcast", callback_data="a:broadcast")],
            [InlineKeyboardButton("⬅️ Quay lại", callback_data="u:home")],
        ]
        return InlineKeyboardMarkup(rows)

    async def _send_log_group(self, bot, text):
        gid = int(self.cfg.log_group_id or 0)
        if gid == 0: return
        try:
            await bot.send_message(chat_id=gid, text=text, parse_mode=ParseMode.HTML, disable_web_page_preview=True)
        except Exception: pass

    async def _notify_purchase_log(self, bot, user_id, order_id, prod_name, price, discount, final_price, coupon_code):
        u = get_user(user_id)
        uname = u["username"] if u else ""
        fname = u["first_name"] if u else ""
        user_line = f"<code>{user_id}</code>" + (f" • @{uname}" if uname else f" • {fname}")
        text = (f"🛒 <b>ĐƠN HÀNG MỚI</b>\n🧾 Mã đơn: <b>#{order_id}</b>\n👤 User: {user_line}\n📦 Sản phẩm: <b>{prod_name}</b>\n💵 Giá gốc: <b>{price:,}đ</b>\n🏷 Giảm giá: <b>{discount:,}đ</b>\n✅ Thanh toán: <b>{final_price:,}đ</b>\n🎟 Coupon: <code>{coupon_code or 'none'}</code>\n⏰ Thời gian: <code>{now_str()}</code>")
        await self._send_log_group(bot, text)

    async def _notify_deposit_log(self, bot, user_id, amount, tid, desc):
        u = get_user(user_id)
        uname = u["username"] if u else ""
        fname = u["first_name"] if u else ""
        user_line = f"<code>{user_id}</code>" + (f" • @{uname}" if uname else f" • {fname}")
        text = (f"💳 <b>NẠP TIỀN THÀNH CÔNG</b>\n👤 User: {user_line}\n💰 Số tiền: <b>{amount:,}đ</b>\n🧾 Mã GD: <code>{tid}</code>\n📝 Nội dung: <code>{(desc or '')[:300]}</code>\n⏰ Thời gian: <code>{now_str()}</code>")
        await self._send_log_group(bot, text)

    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        upsert_user(user)
        if context.args:
            arg0 = context.args[0].strip()
            if arg0.lower().startswith("ref_"):
                ref_id = safe_int(arg0.split("_", 1)[1], 0)
                if ref_id > 0: set_ref_if_empty(user.id, ref_id)
        bal = get_balance(user.id)
        txt = f"👋 Xin chào <b>{user.first_name}</b>\n💰 Số dư: <b>{bal:,}đ</b>\n\nChọn chức năng bên dưới:"
        await update.message.reply_text(txt, reply_markup=self.user_main_keyboard(user.id), parse_mode=ParseMode.HTML)

    async def cmd_checkadmin(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        upsert_user(user)
        if user.id == int(self.cfg.admin_id or 0):
            ADMIN_MODE.add(user.id)
            await update.message.reply_text("✅ Đã bật chế độ Admin ẩn.", reply_markup=self.user_main_keyboard(user.id))
        else:
            await update.message.reply_text("❌ Bạn không phải admin.")

    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text("📌 Lệnh:\n/start\n/checkadmin\n/help\n/getchatid")

    async def cmd_getchatid(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat = update.effective_chat
        await update.message.reply_text(f"🆔 Chat ID: <code>{chat.id}</code>\n📝 Type: <b>{chat.type}</b>", parse_mode=ParseMode.HTML)

    async def on_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        await q.answer()
        user = q.from_user
        upsert_user(user)
        data = q.data or ""

        if data == "u:home":
            bal = get_balance(user.id)
            await q.edit_message_text(f"🏠 Menu chính\n💰 Số dư: <b>{bal:,}đ</b>", reply_markup=self.user_main_keyboard(user.id), parse_mode=ParseMode.HTML)
            return
        if data == "u:cats":
            cats = list_categories()
            if not cats:
                await q.edit_message_text("❌ Chưa có chuyên mục.", reply_markup=self.user_main_keyboard(user.id))
                return
            rows = [[InlineKeyboardButton(f"📁 {c['name']}", callback_data=f"u:cat:{c['id']}")] for c in cats]
            rows.append([InlineKeyboardButton("⬅️ Quay lại", callback_data="u:home")])
            await q.edit_message_text("📦 Chọn chuyên mục:", reply_markup=InlineKeyboardMarkup(rows))
            return
        if data.startswith("u:cat:"):
            cid = safe_int(data.split(":")[2], 0)
            prods = list_products_by_category(cid)
            if not prods:
                await q.edit_message_text("❌ Chưa có sản phẩm.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Quay lại", callback_data="u:cats")]]))
                return
            rows = [[InlineKeyboardButton(f"🛒 {p['name']} — {p['price']:,}đ (Kho: {p['stock']})", callback_data=f"u:prod:{p['id']}")] for p in prods]
            rows.append([InlineKeyboardButton("⬅️ Quay lại", callback_data="u:cats")])
            await q.edit_message_text("🛍 Chọn sản phẩm:", reply_markup=InlineKeyboardMarkup(rows))
            return
        if data.startswith("u:prod:"):
            pid = safe_int(data.split(":")[2], 0)
            prod = get_product(pid)
            if not prod:
                await q.edit_message_text("❌ Sản phẩm không tồn tại.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Quay lại", callback_data="u:cats")]]))
                return
            txt = f"🛒 <b>{prod['name']}</b>\n💵 Giá: <b>{int(prod['price']):,}đ</b>\n📦 Kho: <b>{int(prod['stock']):,}</b>\n\nBạn muốn mua?"
            rows = [[InlineKeyboardButton("✅ Mua ngay", callback_data=f"u:buy:{pid}")], [InlineKeyboardButton("⬅️ Quay lại", callback_data="u:cats")]]
            await q.edit_message_text(txt, reply_markup=InlineKeyboardMarkup(rows), parse_mode=ParseMode.HTML)
            return
        if data.startswith("u:buy:"):
            pid = safe_int(data.split(":")[2], 0)
            prod = get_product(pid)
            if not prod or int(prod["stock"] or 0) <= 0:
                await q.edit_message_text("❌ Sản phẩm không tồn tại hoặc hết hàng.", reply_markup=self.user_main_keyboard(user.id))
                return
            self._buy_cache[user.id] = {"product_id": pid}
            rows = [[InlineKeyboardButton("✅ Có", callback_data="u:coupon_yes"), InlineKeyboardButton("❌ Không", callback_data="u:coupon_no")], [InlineKeyboardButton("⬅️ Huỷ", callback_data="u:home")]]
            await q.edit_message_text("🏷 Bạn có muốn nhập mã giảm giá không?", reply_markup=InlineKeyboardMarkup(rows))
            return
        if data == "u:coupon_no":
            await self._finalize_purchase(user.id, None, q.message, context)
            return
        if data == "u:coupon_yes":
            await q.edit_message_text("📩 Hãy gửi <b>mã giảm giá</b>:", parse_mode=ParseMode.HTML)
            context.user_data["waiting_coupon"] = True
            return
        if data == "u:deposit":
            await q.edit_message_text("💳 Nhập số tiền bạn muốn nạp:")
            context.user_data["waiting_deposit_amount"] = True
            return
        if data == "u:history":
            orders = list_orders(user.id, 15)
            if not orders:
                await q.edit_message_text("🧾 Chưa có đơn hàng.", reply_markup=self.user_main_keyboard(user.id))
                return
            lines = ["🧾 <b>Lịch sử mua</b>:\n"] + [f"#{o['id']} • {o['product_name'] or 'SP'} • {int(o['final_price']):,}đ • {o['status']} • {o['created_at']}" for o in orders]
            await q.edit_message_text("\n".join(lines), reply_markup=self.user_main_keyboard(user.id), parse_mode=ParseMode.HTML)
            return
        if data == "u:aff":
            if not self._bot_username:
                try: me = await context.bot.get_me(); self._bot_username = me.username
                except Exception: self._bot_username = "YourBot"
            link = f"https://t.me/{self._bot_username}?start=ref_{user.id}"
            percent = get_aff_percent(user.id)
            con = db_connect(); cur = con.cursor()
            cur.execute("SELECT COALESCE(SUM(amount),0) AS s FROM affiliate_earnings WHERE referrer_id=?", (user.id,))
            total = int(cur.fetchone()["s"] or 0); con.close()
            txt = f"🤝 <b>Tiếp thị liên kết</b>\n🔗 Link ref: <code>{link}</code>\n💸 % hoa hồng: <b>{percent}%</b>\n🏦 Tổng hoa hồng: <b>{total:,}đ</b>"
            await q.edit_message_text(txt, reply_markup=self.user_main_keyboard(user.id), parse_mode=ParseMode.HTML)
            return
        if data == "a:panel":
            if user.id not in ADMIN_MODE:
                await q.edit_message_text("❌ Chưa bật admin.", reply_markup=self.user_main_keyboard(user.id)); return
            await q.edit_message_text("🛠 <b>Admin Panel</b>", reply_markup=self.admin_keyboard(), parse_mode=ParseMode.HTML)
            return
        if data.startswith("a:"):
            if user.id not in ADMIN_MODE:
                await q.edit_message_text("❌ Bạn không có quyền.", reply_markup=self.user_main_keyboard(user.id)); return
            action = data.split(":")[1]
            hints = {
                "addcat": "➕ Gửi: <code>/addcat Tên chuyên mục</code>",
                "editcat": "✏️ Gửi: <code>/editcat ID Tên mới</code>",
                "delcat": "🗑 Gửi: <code>/delcat ID</code>",
                "addprod": "➕ Gửi:\n<code>/addprod CAT_ID | Tên SP | Giá | Kho | Nội dung giao</code>",
                "editprod": "✏️ Gửi:\n<code>/editprod PROD_ID | Tên SP | Giá | Kho | Nội dung giao</code>",
                "delprod": "🗑 Gửi: <code>/delprod PROD_ID</code>",
                "addcoupon": "🏷 Gửi:\n<code>/coupon CODE | giam_tien | giam_% | all/PROD_ID | min_order | max_uses</code>",
                "delcoupon": "🚫 Gửi: <code>/couponoff CODE</code>",
                "setcomm": "💸 Gửi: <code>/setcomm USER_ID PERCENT</code>",
                "broadcast": "📣 Gửi: <code>/broadcast Nội dung</code>",
            }
            await q.edit_message_text(hints.get(action, "⚠️ Không hỗ trợ."), parse_mode=ParseMode.HTML, reply_markup=self.admin_keyboard())

    async def on_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        upsert_user(user)
        text = (update.message.text or "").strip()

        if context.user_data.get("waiting_deposit_amount"):
            context.user_data["waiting_deposit_amount"] = False
            amt = safe_int(text, 0)
            if amt <= 0:
                await update.message.reply_text("❌ Số tiền không hợp lệ.", reply_markup=self.user_main_keyboard(user.id)); return
            if not self.cfg.vietqr_stk or not self.cfg.vietqr_ctk or not self.cfg.vietqr_bank_id:
                await update.message.reply_text("❌ Admin chưa cấu hình VietQR.", reply_markup=self.user_main_keyboard(user.id)); return
            add_info = f"Napid {user.id}"
            qr_url = vietqr_image_url(self.cfg.vietqr_bank_id, self.cfg.vietqr_stk, self.cfg.vietqr_template, amt, add_info, self.cfg.vietqr_ctk)
            msg = f"💳 <b>Nạp tiền</b>\n✅ Nội dung: <code>{add_info}</code>\n💰 Số tiền: <b>{amt:,}đ</b>\n\n🔗 QR: {qr_url}"
            await update.message.reply_text(msg, parse_mode=ParseMode.HTML, reply_markup=self.user_main_keyboard(user.id))
            return
        if context.user_data.get("waiting_coupon"):
            context.user_data["waiting_coupon"] = False
            await self._finalize_purchase(user.id, text.upper(), update.message, context)
            return
        await update.message.reply_text("Chọn chức năng trong menu nhé.", reply_markup=self.user_main_keyboard(user.id))

    async def _finalize_purchase(self, user_id, coupon_code, message, context):
        cache = self._buy_cache.get(user_id)
        if not cache:
            await message.reply_text("❌ Không có giao dịch mua đang chờ.", reply_markup=self.user_main_keyboard(user_id)); return
        pid = cache.get("product_id")
        prod = get_product(pid)
        if not prod or int(prod["stock"] or 0) <= 0:
            await message.reply_text("❌ Sản phẩm không tồn tại hoặc hết hàng.", reply_markup=self.user_main_keyboard(user_id)); return
        price = int(prod["price"]); discount = 0; applied_code = None
        if coupon_code:
            cp = get_coupon(coupon_code)
            if cp:
                max_uses = int(cp["max_uses"] or 0); used = int(cp["used_count"] or 0)
                if not (max_uses > 0 and used >= max_uses):
                    min_order = int(cp["min_order"] or 0)
                    if price >= min_order:
                        apply_pid = cp["apply_product_id"]
                        if apply_pid is None or int(apply_pid) == int(pid):
                            dpct = int(cp["discount_percent"] or 0)
                            damt = int(cp["discount_amount"] or 0)
                            discount = (price * dpct) // 100 if dpct > 0 else damt
                            discount = max(0, min(discount, price))
                            applied_code = coupon_code
        final_price = max(0, price - discount)
        if get_balance(user_id) < final_price:
            await message.reply_text("❌ Số dư không đủ.", reply_markup=self.user_main_keyboard(user_id)); return
        if not subtract_balance(user_id, final_price):
            await message.reply_text("❌ Trừ tiền thất bại.", reply_markup=self.user_main_keyboard(user_id)); return
        if not decrement_stock(pid):
            add_balance(user_id, final_price)
            await message.reply_text("❌ Hết hàng, đã hoàn tiền.", reply_markup=self.user_main_keyboard(user_id)); return
        order_id = create_order(user_id, pid, price, discount, final_price, applied_code, "PAID")
        if applied_code: mark_coupon_used(applied_code)
        u = get_user(user_id); ref_by = u["ref_by"] if u else None
        if ref_by:
            percent = get_aff_percent(int(ref_by))
            earn = (final_price * percent) // 100
            if earn > 0:
                add_balance(int(ref_by), earn)
                add_aff_earning(int(ref_by), user_id, order_id, earn)
                try: await context.bot.send_message(chat_id=int(ref_by), text=f"🎉 Bạn nhận hoa hồng {earn:,}đ từ đơn #{order_id}")
                except Exception: pass
        deliver_text = (prod["deliver_text"] or "").strip() or "✅ Đơn hàng đã thanh toán."
        await message.reply_text(f"✅ <b>Mua thành công</b>\n🧾 Đơn: <b>#{order_id}</b>\n🛒 Sản phẩm: <b>{prod['name']}</b>\n✅ Thanh toán: <b>{final_price:,}đ</b>\n\n📦 <b>Nội dung giao:</b>\n{deliver_text}", parse_mode=ParseMode.HTML, reply_markup=self.user_main_keyboard(user_id))
        if int(self.cfg.admin_id or 0) > 0:
            try: await context.bot.send_message(chat_id=int(self.cfg.admin_id), text=f"🛎 Đơn mới #{order_id}\nUser: {user_id}\nSP: {prod['name']}\nThanh toán: {final_price:,}đ")
            except Exception: pass
        try: await self._notify_purchase_log(context.bot, user_id, order_id, prod["name"], price, discount, final_price, applied_code)
        except Exception: pass
        self._buy_cache.pop(user_id, None)

    def _is_admin(self, user_id): return user_id == int(self.cfg.admin_id or 0)

    async def admin_guard(self, update):
        uid = update.effective_user.id
        if not self._is_admin(uid):
            await update.message.reply_text("❌ Không có quyền admin."); return False
        if uid not in ADMIN_MODE:
            await update.message.reply_text("⚠️ Bật admin trước bằng /checkadmin"); return False
        return True

    async def cmd_addcat(self, update, context):
        if not await self.admin_guard(update): return
        name = " ".join(context.args).strip()
        if not name: await update.message.reply_text("Dùng: /addcat Tên"); return
        cid = add_category(name)
        await update.message.reply_text(f"✅ Đã thêm chuyên mục #{cid}: {name}")

    async def cmd_editcat(self, update, context):
        if not await self.admin_guard(update): return
        if len(context.args) < 2: await update.message.reply_text("Dùng: /editcat ID Tên mới"); return
        cid = safe_int(context.args[0], 0); name = " ".join(context.args[1:]).strip()
        if cid <= 0 or not name: await update.message.reply_text("❌ Sai dữ liệu."); return
        edit_category(cid, name)
        await update.message.reply_text(f"✅ Đã sửa chuyên mục #{cid}")

    async def cmd_delcat(self, update, context):
        if not await self.admin_guard(update): return
        if len(context.args) < 1: await update.message.reply_text("Dùng: /delcat ID"); return
        cid = safe_int(context.args[0], 0)
        if cid <= 0: await update.message.reply_text("❌ ID không hợp lệ."); return
        delete_category(cid)
        await update.message.reply_text(f"✅ Đã xóa chuyên mục #{cid}")

    def _parse_pipe(self, raw): return [x.strip() for x in raw.split("|")]

    async def cmd_addprod(self, update, context):
        if not await self.admin_guard(update): return
        parts = self._parse_pipe(update.message.text.replace("/addprod", "", 1).strip())
        if len(parts) < 5: await update.message.reply_text("Dùng: /addprod CAT_ID | Tên | Giá | Kho | Nội dung"); return
        cid = safe_int(parts[0], 0); name = parts[1]; price = safe_int(parts[2], 0); stock = safe_int(parts[3], 0); deliver = parts[4]
        if cid <= 0 or not name or price <= 0: await update.message.reply_text("❌ Sai dữ liệu."); return
        pid = add_product(cid, name, price, stock, deliver)
        await update.message.reply_text(f"✅ Đã thêm sản phẩm #{pid}")

    async def cmd_editprod(self, update, context):
        if not await self.admin_guard(update): return
        parts = self._parse_pipe(update.message.text.replace("/editprod", "", 1).strip())
        if len(parts) < 5: await update.message.reply_text("Dùng: /editprod PROD_ID | Tên | Giá | Kho | Nội dung"); return
        pid = safe_int(parts[0], 0); name = parts[1]; price = safe_int(parts[2], 0); stock = safe_int(parts[3], 0); deliver = parts[4]
        if pid <= 0 or not name or price <= 0: await update.message.reply_text("❌ Sai dữ liệu."); return
        edit_product(pid, name, price, stock, deliver)
        await update.message.reply_text(f"✅ Đã sửa sản phẩm #{pid}")

    async def cmd_delprod(self, update, context):
        if not await self.admin_guard(update): return
        if len(context.args) < 1: await update.message.reply_text("Dùng: /delprod ID"); return
        pid = safe_int(context.args[0], 0)
        if pid <= 0: await update.message.reply_text("❌ ID không hợp lệ."); return
        delete_product(pid)
        await update.message.reply_text(f"✅ Đã xóa sản phẩm #{pid}")

    async def cmd_coupon(self, update, context):
        if not await self.admin_guard(update): return
        parts = self._parse_pipe(update.message.text.replace("/coupon", "", 1).strip())
        if len(parts) < 6: await update.message.reply_text("Dùng: /coupon CODE | giam_tien | giam_% | all/PROD_ID | min | max"); return
        code = parts[0].upper(); damt = safe_int(parts[1], 0); dpct = safe_int(parts[2], 0)
        ap = parts[3].lower(); min_order = safe_int(parts[4], 0); max_uses = safe_int(parts[5], 0)
        apply_pid = None if ap == "all" else safe_int(ap, 0)
        if not code or dpct < 0 or dpct > 100: await update.message.reply_text("❌ Dữ liệu sai."); return
        upsert_coupon(code, damt, dpct, apply_pid, min_order, max_uses)
        await update.message.reply_text(f"✅ Đã tạo/cập nhật coupon {code}")

    async def cmd_couponoff(self, update, context):
        if not await self.admin_guard(update): return
        if len(context.args) < 1: await update.message.reply_text("Dùng: /couponoff CODE"); return
        disable_coupon(context.args[0].upper())
        await update.message.reply_text("✅ Đã tắt coupon.")

    async def cmd_setcomm(self, update, context):
        if not await self.admin_guard(update): return
        if len(context.args) < 2: await update.message.reply_text("Dùng: /setcomm USER_ID PERCENT"); return
        uid = safe_int(context.args[0], 0); pct = safe_int(context.args[1], 0)
        if uid <= 0 or pct < 0 or pct > 100: await update.message.reply_text("❌ Sai dữ liệu."); return
        set_aff_percent(uid, pct)
        await update.message.reply_text(f"✅ Đã set {uid} = {pct}%")

    async def cmd_broadcast(self, update, context):
        if not await self.admin_guard(update): return
        msg = update.message.text.replace("/broadcast", "", 1).strip()
        if not msg: await update.message.reply_text("Dùng: /broadcast Nội dung"); return
        con = db_connect(); cur = con.cursor()
        cur.execute("SELECT user_id FROM users"); users = [int(r["user_id"]) for r in cur.fetchall()]; con.close()
        sent = fail = 0
        for uid in users:
            try: await context.bot.send_message(chat_id=uid, text=msg); sent += 1
            except Exception: fail += 1
        await update.message.reply_text(f"✅ Broadcast xong. Sent={sent}, Fail={fail}")

    # =========================================================
    # BACKGROUND BANK POLLING (asyncio task)
    # =========================================================
    async def bank_poll_loop(self, app: Application):
        while True:
            try:
                if self.cfg.bank_v3_token:
                    url = build_coderent_v2_url(self.cfg.bank_v3_name, self.cfg.bank_v3_token)
                    r = await asyncio.to_thread(requests.get, url, timeout=25)
                    data = r.json()
                    for tx in (data.get("transactions") or []):
                        if str(tx.get("type", "")).upper().strip() != "IN": continue
                        tid = str(tx.get("transactionID", "")).strip()
                        amount = safe_int(tx.get("amount", 0), 0)
                        desc = str(tx.get("description", "") or "")
                        if not tid or amount <= 0 or bank_tx_seen(tid): continue
                        mark_bank_tx_seen(tid)
                        m = re.search(r"napid\s*(\d+)", desc, re.IGNORECASE)
                        if not m: continue
                        user_id = safe_int(m.group(1), 0)
                        if user_id <= 0: continue
                        add_balance(user_id, amount)
                        create_deposit(user_id, amount, desc, tid, "SUCCESS")
                        try: await app.bot.send_message(chat_id=user_id, text=f"✅ Nạp thành công {amount:,}đ\n🧾 Mã GD: {tid}")
                        except Exception: pass
                        if int(self.cfg.admin_id or 0) > 0:
                            try: await app.bot.send_message(chat_id=int(self.cfg.admin_id), text=f"💳 Nạp mới\nUser: {user_id}\nTiền: {amount:,}đ\nMã GD: {tid}")
                            except Exception: pass
                        try: await self._notify_deposit_log(app.bot, user_id, amount, tid, desc)
                        except Exception: pass
            except Exception as e:
                print(f"[BANK ERROR] {e}", flush=True)
            await asyncio.sleep(max(5, int(self.cfg.poll_interval or 15)))

    def build_application(self) -> Application:
        if not self.cfg.bot_token:
            raise RuntimeError("Thiếu biến môi trường BOT_TOKEN")
        app = Application.builder().token(self.cfg.bot_token).build()
        app.add_handler(CommandHandler("start", self.cmd_start))
        app.add_handler(CommandHandler("help", self.cmd_help))
        app.add_handler(CommandHandler("checkadmin", self.cmd_checkadmin))
        app.add_handler(CommandHandler("getchatid", self.cmd_getchatid))
        app.add_handler(CommandHandler("addcat", self.cmd_addcat))
        app.add_handler(CommandHandler("editcat", self.cmd_editcat))
        app.add_handler(CommandHandler("delcat", self.cmd_delcat))
        app.add_handler(CommandHandler("addprod", self.cmd_addprod))
        app.add_handler(CommandHandler("editprod", self.cmd_editprod))
        app.add_handler(CommandHandler("delprod", self.cmd_delprod))
        app.add_handler(CommandHandler("coupon", self.cmd_coupon))
        app.add_handler(CommandHandler("couponoff", self.cmd_couponoff))
        app.add_handler(CommandHandler("setcomm", self.cmd_setcomm))
        app.add_handler(CommandHandler("broadcast", self.cmd_broadcast))
        app.add_handler(CallbackQueryHandler(self.on_callback))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.on_message))
        return app


async def main_async():
    init_db()
    runner = BotRunner()
    app = runner.build_application()

    async def post_init(application: Application):
        asyncio.create_task(runner.bank_poll_loop(application))

    app.post_init = post_init
    print("🚀 Bot đang chạy trên Render...", flush=True)
    await app.initialize()
    await app.start()
    await app.updater.start_polling(drop_pending_updates=True)
    # Giữ tiến trình sống mãi
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main_async())
