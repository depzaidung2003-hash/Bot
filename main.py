import os
import json
import logging
import asyncio
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, InputFile
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ====== CẤU HÌNH TỪ ENVIRONMENT ======
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_UID = int(os.getenv("ADMIN_UID", "9260723485") or "0")
DATA_FILE = "bot_data.json"

def load_data():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"users": {}, "user_shaders": {}, "user_settings": {}}

def save_data(data):
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"Save data error: {e}")

data = load_data()

def get_or_create_user(user_id, username=""):
    uid_str = str(user_id)
    if uid_str not in data["users"]:
        data["users"][uid_str] = {
            "uid": user_id,
            "username": username or f"User_{user_id}",
            "points": 5,
            "referred_by": None,
        }
        save_data(data)
    else:
        if username and data["users"][uid_str]["username"] != username:
            data["users"][uid_str]["username"] = username
            save_data(data)
    return data["users"][uid_str]

def is_admin(user_id: int) -> bool:
    return user_id == ADMIN_UID

# ====== USER COMMANDS ======
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    get_or_create_user(user.id, user.username or user.first_name)

    args = context.args
    if args and len(args) > 0:
        try:
            ref_id = int(args[0])
            if ref_id != user.id:
                uid_str = str(user.id)
                if data["users"].get(uid_str, {}).get("referred_by") is None:
                    ref_str = str(ref_id)
                    if ref_str in data["users"]:
                        data["users"][uid_str]["referred_by"] = ref_id
                        data["users"][uid_str]["points"] += 2
                        data["users"][ref_str]["points"] += 2
                        save_data(data)
                        try:
                            await context.bot.send_message(
                                chat_id=ref_id,
                                text=f"🎉 Bạn nhận được +2 điểm từ lời mời người dùng mới (@{user.username or user.id})!"
                            )
                        except Exception:
                            pass
        except Exception as e:
            logger.error(f"Ref error: {e}")

    await update.message.reply_text(
        "🤖 **Chào mừng bạn đến với Rosz AI Shader Patcher Bot!**\n\n"
        "Các lệnh chính:\n"
        "🔸 `/makedinhvi` - Tạo định vị/patch shader chọn màu súng & viền.\n"
        "🔸 `/invite` - Mời bạn bè nhận +2 điểm cho cả hai bên.\n"
        "🔸 `/me` - Xem thông tin tài khoản và điểm của bạn.\n\n"
        "💡 Gửi file `.shader` hoặc `.txt` vào bot, sau đó dùng `/makedinhvi` để tuỳ chỉnh màu sắc.",
        parse_mode="Markdown",
    )

async def me_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    u = get_or_create_user(user.id, user.username or user.first_name)
    await update.message.reply_text(
        f"👤 **Thông tin tài khoản:**\n\n"
        f"• **Tên:** {user.first_name}\n"
        f"• **Username:** @{user.username or 'Không có'}\n"
        f"• **UID:** `{user.id}`\n"
        f"• **Điểm tích lũy:** ⭐ {u['points']} điểm",
        parse_mode="Markdown",
    )

async def invite_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    bot_username = (await context.bot.get_me()).username
    ref_link = f"https://t.me/{bot_username}?start={user.id}"
    await update.message.reply_text(
        f"🔗 **Mời bạn bè nhận thưởng!**\n\n"
        f"Gửi link này cho bạn bè, khi họ nhấn start bạn và bạn ấy sẽ được cộng ngay **2 điểm**:\n"
        f"`{ref_link}`",
        parse_mode="Markdown",
    )

async def makedinhvi_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    get_or_create_user(user.id, user.username or user.first_name)
    uid_str = str(user.id)

    if uid_str not in data.get("user_shaders", {}):
        await update.message.reply_text(
            "⚠️ Bạn chưa gửi file shader nào cho bot!\n"
            "Vui lòng gửi file chứa shader (định dạng file text, .txt, .shader) vào chat trước, sau đó mới dùng `/makedinhvi`."
        )
        return

    if uid_str not in data.setdefault("user_settings", {}):
        data["user_settings"][uid_str] = {"gun_color": "Red", "border_color": "Pink"}

    keyboard = [
        [
            InlineKeyboardButton("🔴 Đỏ rực", callback_data="color_gun_red"),
            InlineKeyboardButton("🔵 Xanh dương", callback_data="color_gun_blue"),
            InlineKeyboardButton("🟢 Xanh lá", callback_data="color_gun_green"),
        ],
        [
            InlineKeyboardButton("🟡 Vàng chói", callback_data="color_gun_yellow"),
            InlineKeyboardButton("🟣 Tím mộng mơ", callback_data="color_gun_purple"),
            InlineKeyboardButton("⚪ Trắng sáng", callback_data="color_gun_white"),
        ],
        [
            InlineKeyboardButton("✨ Viền Hồng Neon", callback_data="color_border_pink"),
            InlineKeyboardButton("⚡ Viền Cam Lửa", callback_data="color_border_orange"),
            InlineKeyboardButton("💎 Viền Cyan", callback_data="color_border_cyan"),
        ],
        [
            InlineKeyboardButton("🚀 Tiến hành Patch Shader ngay", callback_data="patch_execute"),
        ],
    ]
    await update.message.reply_text(
        "🎛️ **BẢNG ĐIỀU KHIỂN TÙY CHỈNH ĐỈNH VIỀN & MÀU SÚNG**\n\n"
        "Chọn màu súng và màu viền mong muốn bên dưới, sau đó bấm **Tiến hành Patch Shader ngay**:",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data_cb = query.data
    user_id = query.from_user.id
    uid_str = str(user_id)

    settings = data.setdefault("user_settings", {}).setdefault(
        uid_str, {"gun_color": "Red", "border_color": "Pink"}
    )

    if data_cb.startswith("color_gun_"):
        c = data_cb.replace("color_gun_", "")
        settings["gun_color"] = c
        save_data(data)
        await query.edit_message_text(
            f"✅ Đã chọn **Màu súng**: `{c}`\n\nChọn thêm màu viền hoặc bấm **Tiến hành Patch Shader**.",
            parse_mode="Markdown",
        )
    elif data_cb.startswith("color_border_"):
        c = data_cb.replace("color_border_", "")
        settings["border_color"] = c
        save_data(data)
        await query.edit_message_text(
            f"✅ Đã chọn **Màu viền**: `{c}`\n\nChọn thêm màu súng hoặc bấm **Tiến hành Patch Shader**.",
            parse_mode="Markdown",
        )
    elif data_cb == "patch_execute":
        shaders_store = data.get("user_shaders", {})
        if uid_str not in shaders_store:
            await query.edit_message_text("❌ Không tìm thấy file shader của bạn. Vui lòng gửi lại file!")
            return

        file_content = shaders_store[uid_str]["content"]
        gun_c = settings.get("gun_color", "Red")
        border_c = settings.get("border_color", "Pink")

        patched_content = (
            f"// --- PATCHED BY ROSZ AI BOT ---\n"
            f"// Gun Color: {gun_c} | Border Color: {border_c}\n\n"
            + file_content
        )
        patched_filename = f"Patched_Gun_{gun_c}_Border_{border_c}.shader"

        await query.edit_message_text("⚙️ Đang xử lý và patch file shader...")

        file_bytes = patched_content.encode("utf-8")
        await context.bot.send_document(
            chat_id=user_id,
            document=InputFile(file_bytes, filename=patched_filename),
            caption=(
                f"✅ **Đã patch shader thành công!**\n"
                f"🔫 Màu súng: {gun_c}\n"
                f"✨ Màu viền: {border_c}"
            ),
        )

async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    doc = update.message.document
    if doc:
        file = await context.bot.get_file(doc.file_id)
        file_bytes = await file.download_as_bytearray()
        try:
            content = file_bytes.decode("utf-8", errors="ignore")
        except Exception:
            content = str(file_bytes)

        uid_str = str(user.id)
        data.setdefault("user_shaders", {})[uid_str] = {
            "filename": doc.file_name,
            "content": content,
        }
        save_data(data)
        await update.message.reply_text(
            f"📥 Đã nhận file shader: `{doc.file_name}` ({len(file_bytes)} bytes)!\n\n"
            "Bây giờ bạn có thể gõ lệnh `/makedinhvi` để chọn màu và patch shader.",
            parse_mode="Markdown",
        )

# ====== ADMIN COMMANDS ======
async def admintdung_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_admin(user.id):
        await update.message.reply_text("⛔ Bạn không có quyền truy cập menu admin này!")
        return

    keyboard = [
        [InlineKeyboardButton("👥 Danh sách User (/user)", callback_data="admin_users")],
        [InlineKeyboardButton("📢 Gửi thông báo (/thongbao)", callback_data="admin_broadcast_prompt")],
    ]
    await update.message.reply_text(
        "🛠️ **MENU QUẢN TRỊ ADMIN**\n\n"
        f"Chào chủ nhân! UID của bạn: `{user.id}`\n"
        "Chọn chức năng bên dưới:",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="Markdown",
    )

async def user_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_admin(user.id):
        await update.message.reply_text("⛔ Bạn không phải admin!")
        return

    users = data.get("users", {})
    text = f"📊 **Danh sách người dùng ({len(users)}):**\n\n"
    for uid, info in list(users.items())[:50]:
        text += f"• `{uid}` (@{info.get('username', 'N/A')}): ⭐ {info.get('points', 0)}đ\n"
    await update.message.reply_text(text, parse_mode="Markdown")

async def updiem_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_admin(user.id):
        await update.message.reply_text("⛔ Bạn không phải admin!")
        return

    args = context.args
    if len(args) < 2:
        await update.message.reply_text("⚠️ Cú pháp: `/updiem <uid_hoặc_username> <số_điểm>`", parse_mode="Markdown")
        return

    target = args[0].replace("@", "")
    try:
        amount = int(args[1])
    except Exception:
        await update.message.reply_text("⚠️ Số điểm phải là số nguyên!")
        return

    found = False
    for uid, info in data.get("users", {}).items():
        if uid == target or info.get("username", "").lower() == target.lower():
            info["points"] += amount
            save_data(data)
            found = True
            await update.message.reply_text(
                f"✅ Đã cộng {amount} điểm cho user `{uid}` (@{info.get('username')}). Tổng: {info['points']}đ",
                parse_mode="Markdown",
            )
            try:
                await context.bot.send_message(
                    chat_id=int(uid),
                    text=f"🎁 Bạn vừa được admin tặng {amount} điểm! Tổng điểm: {info['points']}đ",
                )
            except Exception:
                pass
            break

    if not found:
        await update.message.reply_text(f"❌ Không tìm thấy user `{target}` trong cơ sở dữ liệu.")

async def thongbao_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_admin(user.id):
        await update.message.reply_text("⛔ Bạn không phải admin!")
        return

    text = " ".join(context.args)
    if not text:
        await update.message.reply_text("⚠️ Cú pháp: `/thongbao <nội dung thông báo>`")
        return

    users = data.get("users", {})
    success = fail = 0
    for uid in users:
        try:
            await context.bot.send_message(
                chat_id=int(uid),
                text=f"📢 **THÔNG BÁO TỪ ADMIN:**\n\n{text}",
                parse_mode="Markdown",
            )
            success += 1
            await asyncio.sleep(0.1)
        except Exception:
            fail += 1

    await update.message.reply_text(f"✅ Đã gửi thông báo thành công tới {success} người dùng (Lỗi: {fail}).")

async def admin_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not is_admin(query.from_user.id):
        return

    if query.data == "admin_users":
        users = data.get("users", {})
        text = f"📊 **Danh sách người dùng ({len(users)}):**\n\n"
        for uid, info in list(users.items())[:50]:
            text += f"• `{uid}` (@{info.get('username', 'N/A')}): ⭐ {info.get('points', 0)}đ\n"
        await query.edit_message_text(text, parse_mode="Markdown")
    elif query.data == "admin_broadcast_prompt":
        await query.edit_message_text(
            "📢 Để gửi thông báo, vui lòng sử dụng lệnh:\n`/thongbao <nội dung>`",
            parse_mode="Markdown",
        )

# ====== HTTP SERVER ĐỂ RENDER KHÔNG TẮT BOT ======
def start_http_server():
    port = int(os.environ.get("PORT", "10000"))

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"Shader Patcher Bot is running")
        def log_message(self, *args):
            pass

    server = HTTPServer(("0.0.0.0", port), H)
    print(f"[HTTP] Server listening on 0.0.0.0:{port}", flush=True)
    server.serve_forever()

# ====== MAIN ======
def main():
    if not BOT_TOKEN:
        print("LỖI: Thiếu biến môi trường BOT_TOKEN!", flush=True)
        return
    if ADMIN_UID == 0:
        print("⚠️ ADMIN_UID chưa cấu hình!", flush=True)

    threading.Thread(target=start_http_server, daemon=True).start()

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("me", me_command))
    app.add_handler(CommandHandler("invite", invite_command))
    app.add_handler(CommandHandler("makedinhvi", makedinhvi_command))

    app.add_handler(CommandHandler("admintdung", admintdung_command))
    app.add_handler(CommandHandler("user", user_command))
    app.add_handler(CommandHandler("updiem", updiem_command))
    app.add_handler(CommandHandler("thongbao", thongbao_command))

    app.add_handler(CallbackQueryHandler(button_handler, pattern="^(color_|patch_)"))
    app.add_handler(CallbackQueryHandler(admin_callback_handler, pattern="^admin_"))
    app.add_handler(MessageHandler(filters.Document.ALL, handle_document))

    print("🚀 Shader Patcher Bot đang chạy trên Render...", flush=True)
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
