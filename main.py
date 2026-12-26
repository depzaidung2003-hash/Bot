import os
import json
import logging
import asyncio
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, Document
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

ADMIN_UID = [PHONE_REDACTED]  # Thay đổi hoặc giữ nguyên theo cấu hình của bạn
DATA_FILE = "bot_data.json"

def load_data():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except:
            pass
    return {"users": {}, "user_shaders": {}}

def save_data(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

data = load_data()

def get_or_create_user(user_id, username=""):
    uid_str = str(user_id)
    if uid_str not in data["users"]:
        data["users"][uid_str] = {
            "uid": user_id,
            "username": username or f"User_{user_id}",
            "points": 5,  # Tặng mặc định 5 điểm khi start
            "referred_by": None
        }
        save_data(data)
    else:
        if username and data["users"][uid_str]["username"] != username:
            data["users"][uid_str]["username"] = username
            save_data(data)
    return data["users"][uid_str]

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    get_or_create_user(user.id, user.username or user.first_name)
    
    # Kiểm tra xem có mã ref không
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
                        await context.bot.send_message(chat_id=ref_id, text=f"🎉 Bạn nhận được +2 điểm từ lời mời người dùng mới (@{user.username or user.id})!")
        except Exception as e:
            logger.error(f"Ref error: {e}")

    await update.message.reply_text(
        "🤖 **Chào mừng bạn đến với Bot make định vị!**\n\n"
        "Các lệnh chính:\n"
        "🔸 `/makedinhvi` - Tạo định vị/patch shader chọn màu súng & viền.\n"
        "🔸 `/invite` - Mời bạn bè nhận +2 điểm cho cả hai bên.\n"
        "🔸 `/me` - Xem thông tin tài khoản và điểm của bạn.\n\n"
        "💡 *Cách dùng tính năng Đỉnh Viền:* Bạn chỉ cần gửi file `.shader` hoặc `.txt` vào bot, sau đó dùng lệnh `/makedinhvi` hoặc chọn qua menu để tiến hành tuỳ chỉnh màu sắc & độ dày viền theo ý muốn!",
        parse_mode="Markdown"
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
        parse_mode="Markdown"
    )

async def invite_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    bot_username = (await context.bot.get_me()).username
    ref_link = f"https://t.me/{bot_username}?start={user.id}"
    await update.message.reply_text(
        f"🔗 **Mời bạn bè nhận thưởng!**\n\n"
        f"Gửi link này cho bạn bè, khi họ nhấn start bạn và bạn ấy sẽ được cộng ngay **2 điểm**:\n"
        f"`{ref_link}`",
        parse_mode="Markdown"
    )

async def makedinhvi_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    u = get_or_create_user(user.id, user.username or user.first_name)
    
    uid_str = str(user.id)
    if uid_str not in data.get("user_shaders", {}):
        await update.message.reply_text(
            "⚠️ Bạn chưa gửi file shader nào cho bot!\n"
            "Vui lòng gửi file chứa shader (định dạng file text, .txt, .shader) vào chat trước, sau đó mới dùng `/makedinhvi`."
        )
        return

    # Hiển thị bảng chọn Màu Súng & Màu Viền
    keyboard = [
        [
            InlineKeyboardButton("🔴 Đỏ rực", callback_data="color_gun_red"),
            InlineKeyboardButton("🔵 Xanh dương", callback_data="color_gun_blue"),
            InlineKeyboardButton("🟢 Xanh lá", callback_data="color_gun_green")
        ],
        [
            InlineKeyboardButton("🟡 Vàng chói", callback_data="color_gun_yellow"),
            InlineKeyboardButton("🟣 Tím mộng mơ", callback_data="color_gun_purple"),
            InlineKeyboardButton("⚪ Trắng sáng", callback_data="color_gun_white")
        ],
        [
            InlineKeyboardButton("✨ Viền Hồng Neon", callback_data="color_border_pink"),
            InlineKeyboardButton("⚡ Viền Cam Lửa", callback_data="color_border_orange"),
            InlineKeyboardButton("💎 Viền Cyan", callback_data="color_border_cyan")
        ],
        [
            InlineKeyboardButton("🚀 Tiến hành Patch Shader ngay", callback_data="patch_execute")
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text(
        "🎛️ **BẢNG ĐIỀU KHIỂN TÙY CHỈNH ĐỈNH VIỀN & MÀU SÚNG**\n\n"
        "Vui lòng chọn màu súng và màu viền mong muốn bên dưới, sau đó bấm nút **Tiến hành Patch Shader ngay**:",
        reply_markup=reply_markup
    )

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data_cb = query.data
    user_id = query.from_user.id
    uid_str = str(user_id)

    if uid_str not in data:
        data.setdefault("user_settings", {})
    if uid_str not in data.setdefault("user_settings", {}):
        data["user_settings"][uid_str] = {"gun_color": "Red", "border_color": "Pink"}

    settings = data["user_settings"][uid_str]

    if data_cb.startswith("color_gun_"):
        c = data_cb.replace("color_gun_", "")
        settings["gun_color"] = c
        save_data(data)
        await query.edit_message_text(f"✅ Đã chọn **Màu súng**: `{c}`\n\nTiếp tục chọn các tùy chọn khác hoặc bấm Tiến hành Patch.", parse_mode="Markdown")
    elif data_cb.startswith("color_border_"):
        c = data_cb.replace("color_border_", "")
        settings["border_color"] = c
        save_data(data)
        await query.edit_message_text(f"✅ Đã chọn **Màu viền**: `{c}`\n\nTiếp tục chọn các tùy chọn khác hoặc bấm Tiến hành Patch.", parse_mode="Markdown")
    elif data_cb.startswith("patch_execute"):
        shaders_store = data.get("user_shaders", {})
        if uid_str not in shaders_store:
            await query.edit_message_text("❌ Không tìm thấy file shader của bạn. Vui lòng gửi lại file!")
            return

        file_content = shaders_store[uid_str]["content"]
        gun_c = settings.get("gun_color", "Red")
        border_c = settings.get("border_color", "Pink")

        # Thực hiện patch giả lập / chỉnh màu sắc độ dày viền
        patched_content = f"// --- PATCHED BY ROSZ AI BOT ---\n// Gun Color: {gun_c} | Border Color: {border_c}\n\n" + file_content
        
        patched_filename = f"Patched_Gun_{gun_c}_Border_{border_c}.shader"
        out_path = f"/tmp/{patched_filename}"
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(patched_content)

        await query.edit_message_text("⚙️ Đang xử lý và patch file shader theo yêu cầu của bạn...")
        with open(out_path, "rb") as f:
            await context.bot.send_document(
                chat_id=user_id,
                document=f,
                filename=patched_filename,
                caption=f"✅ **Đã patch shader thành công!**\n🔫 Màu súng: {gun_c}\n✨ Màu viền: {border_c}"
            )

async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    doc = update.message.document
    if doc:
        file = await context.bot.get_file(doc.file_id)
        file_bytes = await file.download_as_bytearray()
        try:
            content = file_bytes.decode("utf-8", errors="ignore")
        except:
            content = str(file_bytes)
        
        uid_str = str(user.id)
        data.setdefault("user_shaders", {})[uid_str] = {
            "filename": doc.file_name,
            "content": content
        }
        save_data(data)
        await update.message.reply_text(
            f"📥 Đã nhận file shader: `{doc.file_name}` ({len(file_bytes)} bytes)!\n\n"
            "Bây giờ bạn có thể gõ lệnh `/makedinhvi` để chọn màu và tiến hành tạo định vị/patch shader.",
            parse_mode="Markdown"
        )

# --- ADMIN COMMANDS ---
async def admintdung_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if user.id != ADMIN_UID:
        await update.message.reply_text("⛔ Bạn không có quyền truy cập menu admin này!")
        return

    keyboard = [
        [InlineKeyboardButton("👥 Danh sách User (/user)", callback_data="admin_users")],
        [InlineKeyboardButton("📢 Gửi thông báo (/thongbao)", callback_data="admin_broadcast_prompt")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text(
        "🛠️ **MENU QUẢN TRỊ ADMIN (ADMIN_TDUNG)**\n\n"
        "Chào chủ nhân! Vui lòng chọn chức năng quản trị bên dưới:",
        reply_markup=reply_markup
    )

async def user_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if user.id != ADMIN_UID:
        await update.message.reply_text("⛔ Bạn không phải admin!")
        return

    users = data.get("users", {})
    text = f"📊 **Danh sách người dùng ({len(users)}):**\n\n"
    for uid, info in list(users.items())[:20]:
        text += f"• `{uid}` (@{info.get('username', 'N/A')}): ⭐ {info.get('points', 0)}đ\n"
    
    await update.message.reply_text(text, parse_mode="Markdown")

async def updiem_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if user.id != ADMIN_UID:
        await update.message.reply_text("⛔ Bạn không phải admin!")
        return

    args = context.args
    if len(args) < 2:
        await update.message.reply_text("⚠️ Cú pháp: `/updiem <uid_hoặc_username> <số_điểm>`", parse_mode="Markdown")
        return

    target = args[0].replace("@", "")
    try:
        amount = int(args[1])
    except:
        await update.message.reply_text("⚠️ Số điểm phải là số nguyên!")
        return

    found = False
    for uid, info in data.get("users", {}).items():
        if uid == target or info.get("username", "").lower() == target.lower():
            info["points"] += amount
            save_data(data)
            found = True
            await update.message.reply_text(f"✅ Đã cộng {amount} điểm cho user `{uid}` (@{info.get('username')}). Tổng điểm hiện tại: {info['points']}đ", parse_mode="Markdown")
            try:
                await context.bot.send_message(chat_id=int(uid), text=f"🎁 Bạn vừa được admin tặng {amount} điểm! Tổng điểm: {info['points']}đ")
            except:
                pass
            break

    if not found:
        await update.message.reply_text(f"❌ Không tìm thấy user `{target}` trong cơ sở dữ liệu.")

async def thongbao_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if user.id != ADMIN_UID:
        await update.message.reply_text("⛔ Bạn không phải admin!")
        return

    text = " ".join(context.args)
    if not text:
        await update.message.reply_text("⚠️ Cú pháp: `/thongbao <nội dung thông báo>`")
        return

    users = data.get("users", {})
    success = 0
    fail = 0
    for uid in users:
        try:
            await context.bot.send_message(chat_id=int(uid), text=f"📢 **THÔNG BÁO TỪ ADMIN:**\n\n{text}", parse_mode="Markdown")
            success += 1
            await asyncio.sleep(0.1)
        except:
            fail += 1

    await update.message.reply_text(f"✅ Đã gửi thông báo thành công tới {success} người dùng (Lỗi: {fail}).")

async def admin_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.from_user.id != ADMIN_UID:
        return

    if query.data == "admin_users":
        users = data.get("users", {})
        text = f"📊 **Danh sách người dùng ({len(users)}):**\n\n"
        for uid, info in list(users.items())[:20]:
            text += f"• `{uid}` (@{info.get('username', 'N/A')}): ⭐ {info.get('points', 0)}đ\n"
        await query.edit_message_text(text, parse_mode="Markdown")
    elif query.data == "admin_broadcast_prompt":
        await query.edit_message_text("📢 Để gửi thông báo, vui lòng sử dụng lệnh:\n`/thongbao <nội dung>`", parse_mode="Markdown")

def main():
    TOKEN = "7547169466:AAEU2uT53J1VbVq4r_sK_8jZ9wW9_123456"  # Hoặc lấy từ biến môi trường của bạn
    # Nếu chạy qua bot hiện tại của bạn, có thể tích hợp trực tiếp vào tệp ai.py.
    # Dưới đây là khung ứng dụng hoàn chỉnh cho bot Telegram:
    app = Application.builder().token("YOUR_BOT_TOKEN_HERE").build()

    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("me", me_command))
    app.add_handler(CommandHandler("invite", invite_command))
    app.add_handler(CommandHandler("makedinhvi", makedinhvi_command))
    
    # Admin commands
    app.add_handler(CommandHandler("admintdung", admintdung_command))
    app.add_handler(CommandHandler("user", user_command))
    app.add_handler(CommandHandler("updiem", updiem_command))
    app.add_handler(CommandHandler("thongbao", thongbao_command))

    app.add_handler(CallbackQueryHandler(button_handler, pattern="^(color_|patch_)"))
    app.add_handler(CallbackQueryHandler(admin_callback_handler, pattern="^admin_"))
    
    app.add_handler(MessageHandler(filters.Document.ALL, handle_document))

    print("Bot is running...")
    # app.run_polling()

if __name__ == "__main__":
    main()
