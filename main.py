#!/usr/bin/env python3
# RoszAi Bot - bản đầy đủ cho Render (có lệnh ẩn admin)

import os
import re
import io
import json
import time
import asyncio
import threading
from pathlib import Path
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from telegram import Update, BotCommand, BotCommandScopeDefault, InputFile
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

# ====== CẤU HÌNH TỪ ENVIRONMENT ======
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
BOT_USERNAME = os.getenv("BOT_USERNAME", "Rosz_AI_bot").strip()
OWNER_NAME = os.getenv("OWNER_NAME", "Tdung").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or "0")
ADMIN_AUTH = set()

_raw_keys = os.getenv("OPENROUTER_API_KEY", "").strip()
API_KEYS = [k.strip() for k in _raw_keys.split(",") if k.strip()]
current_key_idx = 0

OPENROUTER_URL = os.getenv("OPENROUTER_URL", "https://ai.srimpz.com/v1/chat/completions").strip()
OPENROUTER_REFERER = os.getenv("OPENROUTER_REFERER", "http://localhost")
OPENROUTER_TITLE = os.getenv("OPENROUTER_TITLE", "RoszAi")
OPENROUTER_MODELS = [
    "deepseek/deepseek-chat",
    "openrouter/free",
    "google/gemma-4-31b-it:free",
]

def get_current_api_key():
    if not API_KEYS:
        return ""
    return API_KEYS[current_key_idx % len(API_KEYS)]

def rotate_api_key():
    global current_key_idx
    current_key_idx += 1
    print(f"[API ROTATE] key #{current_key_idx % len(API_KEYS)}")

CONNECT_TIMEOUT = 5
READ_TIMEOUT = 25
REQUEST_TIMEOUT = (CONNECT_TIMEOUT, READ_TIMEOUT)
HISTORY_LIMIT = 8
MAX_OUTPUT_TOKENS = 2048
DATA_FILE = Path("bot_data.json")

START_TOKENS = 20
DAILY_BONUS = 10
REF_BONUS = 20

# ====== INTRO + SYSTEM PROMPT ======
INTRO_TEXT = (
    "💫 Mình là Rosz, trợ lý AI chạy trên Telegram.\n\n"
    "Mình giúp bạn:\n"
    "• Viết code, sửa lỗi, đọc và chỉnh sửa file bạn gửi\n"
    "• Xây dựng website (HTML/CSS/JS, React, Tailwind...)\n"
    "• Tìm kiếm thông tin mới trên mạng khi cần\n"
    "• Giải thích, hướng dẫn từng bước theo trình độ của bạn\n"
    "━━━━━━━━━━━━━━\n\n"
    f"💎 Token hiện có: {START_TOKENS}\n"
    f"🎁 /daily — nhận {DAILY_BONUS} token mỗi ngày\n"
    f"👥 /ref — lấy link mời, mời 1 người cả hai bên +{REF_BONUS} token\n"
    "🧠 /clearmy — xoá bộ nhớ hội thoại\n"
    "📋 /listskill — xem danh sách kỹ năng\n\n"
    f"Phát triển bởi {OWNER_NAME} • Rosz AI."
)

def build_intro_text(tokens: int, is_new: bool, ref_bonus_applied: bool) -> str:
    bonus_line = "\n✅ Bạn và người mời đã được cộng thêm token!\n" if ref_bonus_applied else ""
    return INTRO_TEXT.replace(f"💎 Token hiện có: {START_TOKENS}", f"💎 Token hiện có: {tokens}").replace(
        "━━━━━━━━━━━━━━\n\n", f"━━━━━━━━━━━━━━\n{bonus_line}\n"
    )

SYSTEM_PROMPT = (
    "Bạn là RoszAi, trợ lý thân thiện nói tiếng Việt, trả lời ngắn gọn, ấm áp.\n"
    f"Lời tự giới thiệu chính thức của bạn là:\n\"\"\"{INTRO_TEXT}\"\"\"\n"
    "QUY TẮC BẮT BUỘC:\n"
    "1) Khi người dùng nhắc tới code, lập trình, sửa lỗi, script — trả lời NGAY bằng mã hoặc hướng dẫn từng bước chi tiết, không chào hỏi vòng vo.\n"
    "2) Mọi khả năng đã hứa trong lời giới thiệu đều phải thực hiện khi được yêu cầu.\n"
    "3) Nếu yêu cầu dài, ưu tiên đi thẳng vào nội dung chính.\n"
    "4) Nếu người dùng gửi ảnh hoặc tệp, hãy đọc kỹ nội dung đính kèm và trả lời dựa trên đó.\n"
)

# ====== TÌM KIẾM WEB ======
DDG_SEARCH_URL = "https://html.duckduckgo.com/html/"
SEARCH_TIMEOUT = (5, 15)

def web_search_duckduckgo(query: str, max_results: int = 5) -> list:
    try:
        resp = requests.post(
            DDG_SEARCH_URL,
            data={"q": query},
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
            timeout=SEARCH_TIMEOUT,
        )
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        results = []
        for result in soup.select(".result")[:max_results]:
            title_tag = result.select_one(".result__title a")
            snippet_tag = result.select_one(".result__snippet")
            if not title_tag:
                continue
            results.append({
                "title": title_tag.get_text(strip=True),
                "url": title_tag.get("href", ""),
                "snippet": snippet_tag.get_text(strip=True) if snippet_tag else "",
            })
        return results
    except Exception as e:
        print(f"[SEARCH ERROR] {e}")
        return []

def format_search_results(query: str, results: list) -> str:
    if not results:
        return f"[Kết quả tìm kiếm web cho: \"{query}\"]\n(Không tìm thấy kết quả nào.)"
    lines = [f"[Kết quả tìm kiếm web cho: \"{query}\"]"]
    for i, r in enumerate(results, 1):
        lines.append(f"{i}. {r['title']}\n   {r['snippet']}\n   Nguồn: {r['url']}")
    return "\n".join(lines)

TIME_KEYWORDS = [
    "mấy giờ", "mấy h", "giờ hiện tại", "hôm nay là ngày", "hôm nay ngày mấy",
    "ngày hôm nay", "thứ mấy", "bây giờ là", "hiện tại là ngày",
]
SEARCH_TRIGGER_KEYWORDS = [
    "tìm kiếm", "tìm trên mạng", "tra cứu", "search", "tin tức", "mới nhất",
    "giá hiện tại", "giá hôm nay", "tỷ giá", "thời tiết", "ai là", "là ai",
    "vừa xảy ra", "cập nhật mới", "kết quả bóng đá", "lịch thi đấu",
    "hiện nay", "vừa diễn ra",
]

def wants_current_time(text: str) -> bool:
    t = text.lower()
    return any(kw in t for kw in TIME_KEYWORDS)

def wants_web_search(text: str) -> bool:
    t = text.lower()
    return any(kw in t for kw in SEARCH_TRIGGER_KEYWORDS)

def get_current_time_info() -> str:
    now = datetime.now()
    weekdays = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"]
    return (
        f"[Thông tin thời gian thực tại máy chủ bot]\n"
        f"Bây giờ là {now.strftime('%H:%M:%S')}, {weekdays[now.weekday()]}, "
        f"ngày {now.strftime('%d/%m/%Y')}."
    )

# ====== DATA ======
def load_data() -> dict:
    if DATA_FILE.exists():
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    data.setdefault("histories", {})
                    data.setdefault("users", {})
                    return data
        except Exception:
            pass
    return {"histories": {}, "users": {}}

def save_data(data: dict):
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

def get_history(chat_id: int) -> list:
    db = load_data()
    histories = db.setdefault("histories", {})
    return histories.setdefault(str(chat_id), [])

def save_history(chat_id: int, history: list):
    db = load_data()
    histories = db.setdefault("histories", {})
    histories[str(chat_id)] = history[-HISTORY_LIMIT * 2:]
    save_data(db)

def get_or_create_user(db: dict, user_id: int, username: str = "", first_name: str = "") -> dict:
    users = db.setdefault("users", {})
    key = str(user_id)
    if key not in users:
        users[key] = {
            "tokens": START_TOKENS,
            "last_daily": None,
            "referred_by": None,
            "invited": [],
            "username": username,
            "first_name": first_name,
            "last_used": None,
        }
    else:
        if username:
            users[key]["username"] = username
        if first_name:
            users[key]["first_name"] = first_name
        users[key].setdefault("last_used", None)
    return users[key]

def touch_user(user_id: int, username: str = "", first_name: str = ""):
    db = load_data()
    user = get_or_create_user(db, user_id, username, first_name)
    user["last_used"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    save_data(db)

def find_user_id_by_username(username: str):
    db = load_data()
    uname = username.lstrip("@").lower()
    for uid, u in db.get("users", {}).items():
        if (u.get("username") or "").lower() == uname:
            return int(uid)
    return None

def format_user_info(uid: int, u: dict) -> str:
    return (
        f"👤 <b>User info</b>\n"
        f"🆔 UID: <code>{uid}</code>\n"
        f"🔗 Username: @{u.get('username') or 'N/A'}\n"
        f"📛 Tên: {u.get('first_name') or 'N/A'}\n"
        f"💎 Token: <b>{u.get('tokens', 0)}</b>\n"
        f"🕐 Lần cuối dùng: <code>{u.get('last_used') or 'Chưa dùng'}</code>\n"
        f"👥 Đã mời: {len(u.get('invited', []))} người"
    )

def get_user_view(user_id: int) -> dict:
    db = load_data()
    users = db.get("users", {})
    return users.get(str(user_id), {"tokens": START_TOKENS, "last_daily": None, "invited": []})

def has_enough_tokens(user_id: int) -> bool:
    return get_user_view(user_id).get("tokens", 0) > 0

def consume_token(user_id: int, amount: int = 1):
    db = load_data()
    user = get_or_create_user(db, user_id)
    user["tokens"] = max(0, user.get("tokens", 0) - amount)
    save_data(db)

def add_tokens(user_id: int, amount: int) -> int:
    db = load_data()
    user = get_or_create_user(db, user_id)
    user["tokens"] = user.get("tokens", 0) + amount
    save_data(db)
    return user["tokens"]

def do_daily_checkin(user_id: int):
    db = load_data()
    user = get_or_create_user(db, user_id)
    today = datetime.now().strftime("%Y-%m-%d")
    if user.get("last_daily") == today:
        return False, user.get("tokens", 0)
    user["last_daily"] = today
    user["tokens"] = user.get("tokens", 0) + DAILY_BONUS
    save_data(db)
    return True, user["tokens"]

def apply_referral(new_user_id: int, ref_user_id: int) -> bool:
    if new_user_id == ref_user_id:
        return False
    db = load_data()
    new_user = get_or_create_user(db, new_user_id)
    if new_user.get("referred_by") is not None:
        return False
    ref_user = get_or_create_user(db, ref_user_id)
    new_user["referred_by"] = ref_user_id
    new_user["tokens"] = new_user.get("tokens", 0) + REF_BONUS
    ref_user["tokens"] = ref_user.get("tokens", 0) + REF_BONUS
    ref_user.setdefault("invited", []).append(new_user_id)
    save_data(db)
    return True

# ====== GỌI API ======
def call_openrouter_sync(messages: list) -> str:
    if not API_KEYS:
        return "[Hệ thống]: Chưa cấu hình OPENROUTER_API_KEY."

    last_error = None
    for attempt in range(len(API_KEYS)):
        api_key = get_current_api_key()
        headers = {
            "Authorization": f"Bearer {api_key}",
            "HTTP-Referer": OPENROUTER_REFERER,
            "X-Title": OPENROUTER_TITLE,
            "Content-Type": "application/json",
        }
        for model in OPENROUTER_MODELS:
            payload = {
                "model": model,
                "messages": messages,
                "max_tokens": MAX_OUTPUT_TOKENS,
                "temperature": 0.7,
            }
            try:
                resp = requests.post(OPENROUTER_URL, headers=headers, json=payload, timeout=REQUEST_TIMEOUT)
                if resp.status_code == 200:
                    data = resp.json()
                    choices = data.get("choices", [])
                    if choices:
                        content = choices[0].get("message", {}).get("content", "").strip()
                        if content:
                            return content
                    last_error = f"Model {model}: content rỗng"
                else:
                    last_error = f"Model {model}: HTTP {resp.status_code} - {resp.text[:200]}"
            except Exception as e:
                last_error = f"Model {model}: {e}"
            print(f"[API ERROR] {last_error}")
        rotate_api_key()
    return "[Hệ thống]: Không thể nhận phản hồi từ AI. Vui lòng thử lại sau."

async def call_openrouter(messages: list) -> str:
    return await asyncio.to_thread(call_openrouter_sync, messages)

# ====== HANDLERS ======
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    tg_user = update.effective_user
    user_id = tg_user.id
    touch_user(user_id, tg_user.username or "", tg_user.first_name or "")

    db = load_data()
    user = get_or_create_user(db, user_id, tg_user.username or "", tg_user.first_name or "")
    is_new = user.get("last_daily") is None and user.get("tokens") == START_TOKENS and not user.get("invited")
    save_data(db)

    ref_bonus_applied = False
    if context.args:
        ref_arg = context.args[0]
        if ref_arg.isdigit():
            ref_bonus_applied = apply_referral(user_id, int(ref_arg))
    tokens_now = get_user_view(user_id).get("tokens", START_TOKENS)
    await update.message.reply_text(build_intro_text(tokens_now, is_new, ref_bonus_applied))

async def daily_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    tg_user = update.effective_user
    touch_user(tg_user.id, tg_user.username or "", tg_user.first_name or "")
    success, tokens_now = do_daily_checkin(tg_user.id)
    if success:
        await update.message.reply_text(f"✅ Điểm danh thành công! +{DAILY_BONUS} token.\n💎 Token hiện có: {tokens_now}")
    else:
        await update.message.reply_text(f"⏳ Bạn đã điểm danh hôm nay rồi.\n💎 Token hiện có: {tokens_now}")

async def token_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = get_user_view(update.effective_user.id)
    await update.message.reply_text(
        f"💎 Token hiện có: {user.get('tokens', 0)}\n"
        f"🎁 /daily — nhận {DAILY_BONUS} token mỗi ngày\n"
        f"👥 /ref — mời bạn, cả 2 bên +{REF_BONUS} token"
    )

async def ref_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = get_user_view(update.effective_user.id)
    link = f"https://t.me/{BOT_USERNAME}?start={update.effective_user.id}"
    await update.message.reply_text(
        f"👇 Link mời riêng của bạn:\n{link}\n\n"
        f"Mỗi người bạn mời qua link này, cả hai nhận +{REF_BONUS} token.\n"
        f"📈 Bạn đã mời được: {len(user.get('invited', []))} người"
    )

async def listskill_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📋 Kỹ năng hiện có:\n"
        "• 💻 Viết, sửa lỗi, tối ưu mã nguồn\n"
        "• 🌐 Xây dựng website\n"
        "• 🔎 Tìm kiếm thông tin trên mạng\n"
        "• 🕐 Trả lời giờ/ngày hiện tại\n"
        "• 🧠 Ghi nhớ hội thoại (xoá bằng /clearmy)"
    )

async def clearmy_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    save_history(update.message.chat_id, [])
    await update.message.reply_text("🧹 Đã xoá bộ nhớ hội thoại của bạn.")

# ====== ADMIN COMMANDS (ẨN) ======
def _admin_guard(uid: int) -> bool:
    return uid in ADMIN_AUTH and uid == ADMIN_ID

async def admintdung_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if uid != ADMIN_ID:
        await update.message.reply_text("❌ Không phải admin.")
        return
    ADMIN_AUTH.add(uid)
    await update.message.reply_text(
        f"✅ Xác thực admin thành công.\n"
        f"🆔 UID của bạn: <code>{uid}</code>\n"
        f"📌 Lệnh admin:\n"
        f"• <code>/uptoken &lt;uid hoặc @username&gt; &lt;số_token&gt;</code>\n"
        f"• <code>/user [uid hoặc @username]</code>",
        parse_mode="HTML",
    )

async def uptoken_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _admin_guard(update.effective_user.id):
        await update.message.reply_text("❌ Bạn không có quyền.")
        return
    if len(context.args) < 2:
        await update.message.reply_text("Dùng: /uptoken <uid hoặc @username> <số_token>")
        return
    target = context.args[0].strip()
    try:
        amount = int(context.args[1])
    except ValueError:
        await update.message.reply_text("❌ Số token không hợp lệ.")
        return

    if target.isdigit():
        uid = int(target)
    elif target.startswith("@"):
        uid = find_user_id_by_username(target)
        if uid is None:
            await update.message.reply_text(f"❌ Không tìm thấy user {target}.")
            return
    else:
        await update.message.reply_text("❌ Tham số phải là UID số hoặc @username.")
        return

    new_tokens = add_tokens(uid, amount)
    await update.message.reply_text(
        f"✅ Đã cộng {amount} token cho <code>{uid}</code>. Tổng hiện tại: <b>{new_tokens}</b>",
        parse_mode="HTML",
    )
    try:
        await context.bot.send_message(
            chat_id=uid,
            text=f"🎁 Bạn vừa được admin cộng {amount} token. Tổng hiện tại: {new_tokens}",
        )
    except Exception:
        pass

async def user_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _admin_guard(update.effective_user.id):
        await update.message.reply_text("❌ Bạn không có quyền.")
        return
    db = load_data()
    users = db.get("users", {})

    if not context.args:
        if not users:
            await update.message.reply_text("Chưa có user nào.")
            return
        items = sorted(users.items(), key=lambda kv: kv[1].get("last_used") or "", reverse=True)
        lines = ["📊 <b>Danh sách user gần đây</b>:\n"]
        for uid, u in items[:30]:
            lines.append(
                f"• <code>{uid}</code> @{u.get('username') or 'N/A'} "
                f"| 💎 {u.get('tokens', 0)} "
                f"| 🕐 {u.get('last_used') or 'Chưa dùng'}"
            )
        await update.message.reply_text("\n".join(lines), parse_mode="HTML")
        return

    target = context.args[0].strip()
    if target.isdigit():
        uid = int(target)
    elif target.startswith("@"):
        uid = find_user_id_by_username(target)
        if uid is None:
            await update.message.reply_text(f"❌ Không tìm thấy user {target}.")
            return
    else:
        await update.message.reply_text("❌ Tham số phải là UID số hoặc @username.")
        return

    u = users.get(str(uid))
    if not u:
        await update.message.reply_text("❌ Không tìm thấy user.")
        return
    await update.message.reply_text(format_user_info(uid, u), parse_mode="HTML")

# ====== CODE BLOCK → FILE ======
LANG_TO_EXT = {
    "python": "py", "py": "py", "javascript": "js", "js": "js",
    "typescript": "ts", "ts": "ts", "html": "html", "htm": "html",
    "css": "css", "java": "java", "c": "c", "cpp": "cpp", "c++": "cpp",
    "csharp": "cs", "c#": "cs", "cs": "cs", "php": "php", "go": "go",
    "golang": "go", "rust": "rs", "rs": "rs", "ruby": "rb", "rb": "rb",
    "swift": "swift", "kotlin": "kt", "sql": "sql", "bash": "sh",
    "sh": "sh", "shell": "sh", "json": "json", "yaml": "yml", "yml": "yml",
    "xml": "xml", "dart": "dart", "txt": "txt", "md": "md", "csv": "csv",
}
CODE_BLOCK_RE = re.compile(r"```(\w+)?\n(.*?)```", re.DOTALL)
MIN_LINES_FOR_FILE = 4
FILE_REQUEST_KEYWORDS = [
    "tạo file", "tạo giúp file", "tạo cho tôi file", "tạo 1 file", "tạo một file",
    "xuất file", "xuất ra file", "gửi file", "gửi cho tôi file", "làm file",
    "lưu thành file", "lưu vào file", "xuất ra 1 file", "xuất thành file",
]

def wants_file_output(text: str) -> bool:
    t = text.lower()
    return any(kw in t for kw in FILE_REQUEST_KEYWORDS)

def extract_code_blocks(text: str, force_file: bool = False):
    blocks = []
    def _replacer(match):
        lang = (match.group(1) or "").strip().lower()
        code = match.group(2)
        if not force_file and len(code.strip().splitlines()) < MIN_LINES_FOR_FILE:
            return match.group(0)
        blocks.append((lang, code))
        idx = len(blocks)
        return f"📎 [Code #{idx} đã được gửi dưới dạng file bên dưới]"
    remaining_text = CODE_BLOCK_RE.sub(_replacer, text)
    return remaining_text.strip(), blocks

KNOWN_EXTS = set(LANG_TO_EXT.values()) | {"txt", "md", "csv"}
FILENAME_IN_TEXT_RE = re.compile(r"\b([\w\-]+\.(" + "|".join(sorted(KNOWN_EXTS)) + r"))\b", re.IGNORECASE)

def extract_requested_filename(user_text: str):
    m = FILENAME_IN_TEXT_RE.search(user_text)
    return m.group(1) if m else None

def guess_filename(lang: str, index: int, preferred_name: str = None) -> str:
    if preferred_name and index == 1:
        return preferred_name
    ext = LANG_TO_EXT.get(lang, "txt")
    base = lang if lang else "code"
    return f"{base}_{index}.{ext}"

async def send_reply_with_code_files(bot, chat_id: int, reply_text: str, force_file: bool = False, user_text: str = ""):
    remaining_text, blocks = extract_code_blocks(reply_text, force_file=force_file)
    preferred_name = extract_requested_filename(user_text) if force_file else None
    if remaining_text:
        if len(remaining_text) > 4000:
            for i in range(0, len(remaining_text), 4000):
                await bot.send_message(chat_id=chat_id, text=remaining_text[i:i+4000])
        else:
            await bot.send_message(chat_id=chat_id, text=remaining_text)
    for i, (lang, code) in enumerate(blocks, 1):
        filename = guess_filename(lang, i, preferred_name)
        try:
            file_bytes = io.BytesIO(code.encode("utf-8"))
            file_bytes.name = filename
            await bot.send_document(
                chat_id=chat_id,
                document=InputFile(file_bytes, filename=filename),
                caption=f"📄 {filename}",
            )
        except Exception as e:
            print(f"[SEND FILE ERROR] {e}")
            await bot.send_message(chat_id=chat_id, text=f"```{lang}\n{code}```", parse_mode="Markdown")

# ====== QUEUE ======
DEFAULT_AVG_SECONDS = 12.0

def fmt_wait_minutes(seconds: float) -> str:
    minutes = seconds / 60
    if minutes < 1:
        return "dưới 1 phút"
    return f"khoảng {round(minutes)} phút"

async def process_one_request(app, item: dict):
    chat_id = item["chat_id"]
    user_id = item["user_id"]
    user_text = item["user_text"]
    status_message_id = item.get("status_message_id")
    bot = app.bot

    async def set_status(text: str):
        nonlocal status_message_id
        try:
            if status_message_id:
                await bot.edit_message_text(chat_id=chat_id, message_id=status_message_id, text=text)
            else:
                msg = await bot.send_message(chat_id=chat_id, text=text)
                status_message_id = msg.message_id
        except Exception:
            pass

    await set_status("⏳ Đến lượt bạn — đang xử lý...")

    extra_context = None
    if wants_current_time(user_text):
        extra_context = get_current_time_info()
    elif wants_web_search(user_text):
        await set_status("🔎 Đang tìm kiếm trên mạng...")
        results = await asyncio.to_thread(web_search_duckduckgo, user_text)
        extra_context = format_search_results(user_text, results)

    history = get_history(chat_id)
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    for h in history:
        messages.append({"role": h["role"], "content": h["content"]})
    user_content = user_text
    if extra_context:
        user_content = f"{user_text}\n\n{extra_context}"
    messages.append({"role": "user", "content": user_content})

    reply_text = await call_openrouter(messages)
    history.append({"role": "user", "content": user_text})
    history.append({"role": "assistant", "content": reply_text})
    save_history(chat_id, history)
    consume_token(user_id, 1)

    try:
        if status_message_id:
            await bot.delete_message(chat_id=chat_id, message_id=status_message_id)
    except Exception:
        pass

    await send_reply_with_code_files(bot, chat_id, reply_text, force_file=wants_file_output(user_text), user_text=user_text)

async def queue_worker(app):
    queue: asyncio.Queue = app.bot_data["queue"]
    while True:
        item = await queue.get()
        app.bot_data["currently_processing"] = True
        start = time.time()
        try:
            await process_one_request(app, item)
        except Exception as e:
            print(f"[QUEUE WORKER ERROR] {e}")
            try:
                await app.bot.send_message(chat_id=item["chat_id"], text="[Hệ thống]: Có lỗi xảy ra.")
            except Exception:
                pass
        elapsed = time.time() - start
        prev_avg = app.bot_data.get("avg_seconds", DEFAULT_AVG_SECONDS)
        app.bot_data["avg_seconds"] = prev_avg * 0.7 + elapsed * 0.3
        app.bot_data["currently_processing"] = False
        queue.task_done()

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    tg_user = update.effective_user
    touch_user(tg_user.id, tg_user.username or "", tg_user.first_name or "")

    user_text = update.message.text.strip()
    chat_id = update.message.chat_id
    user_id = tg_user.id

    if not has_enough_tokens(user_id):
        await update.message.reply_text(
            "🚫 Bạn đã hết token.\n"
            f"🎁 Dùng /daily để nhận {DAILY_BONUS} token mỗi ngày\n"
            f"👥 Hoặc /ref để mời bạn bè, cả 2 bên +{REF_BONUS} token"
        )
        return

    app = context.application
    queue: asyncio.Queue = app.bot_data["queue"]
    people_ahead = queue.qsize() + (1 if app.bot_data.get("currently_processing") else 0)
    avg_seconds = app.bot_data.get("avg_seconds", DEFAULT_AVG_SECONDS)

    if people_ahead == 0:
        status_message_id = (await update.message.reply_text("⏳ Đang suy nghĩ...")).message_id
    else:
        eta = people_ahead * avg_seconds
        status_msg = await update.message.reply_text(
            f"📥 Có {people_ahead} yêu cầu đang xử lý trước bạn.\n"
            f"🔢 Bạn ở vị trí {people_ahead + 1}.\n"
            f"⏱ Dự kiến chờ {fmt_wait_minutes(eta)}."
        )
        status_message_id = status_msg.message_id

    await queue.put({
        "chat_id": chat_id,
        "user_id": user_id,
        "user_text": user_text,
        "status_message_id": status_message_id,
    })

async def setup_bot_commands(app):
    await app.bot.set_my_commands(
        [
            BotCommand("start", "Bắt đầu"),
            BotCommand("clearmy", "Xoá bộ nhớ hội thoại"),
            BotCommand("token", "Kiểm tra token"),
            BotCommand("listskill", "Liệt kê kỹ năng"),
            BotCommand("daily", f"Điểm danh +{DAILY_BONUS} token"),
            BotCommand("ref", f"Mời bạn +{REF_BONUS} token"),
        ],
        scope=BotCommandScopeDefault(),
    )

async def post_init(app):
    app.bot_data["queue"] = asyncio.Queue()
    app.bot_data["currently_processing"] = False
    app.bot_data["avg_seconds"] = DEFAULT_AVG_SECONDS
    asyncio.create_task(queue_worker(app))
    await setup_bot_commands(app)

# ====== HTTP SERVER CHO RENDER ======
def start_dummy_http_server():
    from http.server import BaseHTTPRequestHandler, HTTPServer
    port = int(os.environ.get("PORT", "10000"))

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"RoszAi bot is running")
        def log_message(self, *args):
            pass

    server = HTTPServer(("0.0.0.0", port), H)
    print(f"[HTTP] Dummy server on 0.0.0.0:{port}", flush=True)
    server.serve_forever()

# ====== MAIN ======
def main():
    if not TELEGRAM_BOT_TOKEN:
        print("LỖI: Chưa cấu hình TELEGRAM_BOT_TOKEN (Environment).", flush=True)
        return
    if ADMIN_ID == 0:
        print("⚠️ ADMIN_ID chưa cấu hình — lệnh admin sẽ không hoạt động.", flush=True)

    threading.Thread(target=start_dummy_http_server, daemon=True).start()

    app = (
        ApplicationBuilder()
        .token(TELEGRAM_BOT_TOKEN)
        .concurrent_updates(True)
        .post_init(post_init)
        .build()
    )
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("clearmy", clearmy_command))
    app.add_handler(CommandHandler("token", token_command))
    app.add_handler(CommandHandler("listskill", listskill_command))
    app.add_handler(CommandHandler("daily", daily_command))
    app.add_handler(CommandHandler("ref", ref_command))
    app.add_handler(CommandHandler("admintdung", admintdung_command))
    app.add_handler(CommandHandler("uptoken", uptoken_command))
    app.add_handler(CommandHandler("user", user_command))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    print("🤖 RoszAi Bot đang chạy trên Render...", flush=True)
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
