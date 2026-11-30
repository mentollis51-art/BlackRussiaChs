import sqlite3
import logging
import os
import asyncio
from datetime import datetime
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, StateFilter
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

# ================== НАСТРОЙКИ ==================
# Бот берет токен из переменных окружения хостинга (вкладка "Окружение")
BOT_TOKEN = os.getenv("BOT_TOKEN")

# Главные админы (твой ID). Узнать можно командой /id в боте.
SUPER_ADMIN_IDS = [123456789]  # <-- ЗАМЕНИ НА СВОЙ ID !!!

# Фото под каждой записью ЧС, если у записи нет своего. Пусто = без фото.
BLACKLIST_PHOTO = "" 
# ===============================================

logging.basicConfig(level=logging.INFO)

# Проверка, что токен вообще есть
if not BOT_TOKEN:
    logging.error("❌ ОШИБКА: Токен не найден! Добавь переменную BOT_TOKEN во вкладке 'Окружение' на хостинге.")
    exit(1)

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# ================== БАЗА ==================
conn = sqlite3.connect("blacklist.db")
cur = conn.cursor()

cur.execute("""
CREATE TABLE IF NOT EXISTS blacklist (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nickname TEXT NOT NULL,
    reason TEXT NOT NULL,
    date TEXT NOT NULL,
    media TEXT DEFAULT ''
)
""")
# Миграция на всякий случай
cur.execute("PRAGMA table_info(blacklist)")
cols = [row[1] for row in cur.fetchall()]
if "media" not in cols:
    cur.execute("ALTER TABLE blacklist ADD COLUMN media TEXT DEFAULT ''")

cur.execute("CREATE TABLE IF NOT EXISTS admins (user_id INTEGER PRIMARY KEY)")
conn.commit()

def add_entry(nickname, reason, media=""):
    date = datetime.now().strftime("%d.%m.%Y %H:%M")
    cur.execute("INSERT INTO blacklist (nickname, reason, date, media) VALUES (?, ?, ?, ?)", (nickname, reason, date, media))
    conn.commit()

def get_all():
    cur.execute("SELECT id, nickname FROM blacklist ORDER BY id DESC")
    return cur.fetchall()

def get_entry(entry_id):
    cur.execute("SELECT nickname, reason, date, media FROM blacklist WHERE id = ?", (entry_id,))
    return cur.fetchone()

def delete_entry(entry_id):
    cur.execute("DELETE FROM blacklist WHERE id = ?", (entry_id,))
    conn.commit()

def is_admin(user_id):
    if user_id in SUPER_ADMIN_IDS: return True
    cur.execute("SELECT 1 FROM admins WHERE user_id = ?", (user_id,))
    return cur.fetchone() is not None

def is_super(user_id):
    return user_id in SUPER_ADMIN_IDS

def add_admin(user_id):
    cur.execute("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (user_id,))
    conn.commit()

def remove_admin(user_id):
    cur.execute("DELETE FROM admins WHERE user_id = ?", (user_id,))
    conn.commit()

def get_admins():
    cur.execute("SELECT user_id FROM admins")
    return [r[0] for r in cur.fetchall()]

# ================== СОСТОЯНИЯ ==================
class AddState(StatesGroup):
    waiting_nickname = State()
    waiting_reason = State()
    waiting_media = State()

class AdminState(StatesGroup):
    waiting_admin_id = State()

# ================== КЛАВИАТУРЫ ==================
def main_menu(user_id):
    kb = [[InlineKeyboardButton(text="📋 Чёрный список", callback_data="bl_list")]]
    if is_admin(user_id):
        kb.append([InlineKeyboardButton(text="⚙️ Админ-панель", callback_data="admin_panel")])
    return InlineKeyboardMarkup(inline_keyboard=kb)

def admin_menu(user_id):
    kb = [
        [InlineKeyboardButton(text="➕ Добавить в ЧС", callback_data="admin_add")],
        [InlineKeyboardButton(text="➖ Удалить из ЧС", callback_data="admin_remove_list")],
    ]
    if is_super(user_id):
        kb.append([InlineKeyboardButton(text="👥 Админы", callback_data="admins_menu")])
    kb.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="back_main")])
    return InlineKeyboardMarkup(inline_keyboard=kb)

def admins_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Выдать доступ", callback_data="admin_grant")],
        [InlineKeyboardButton(text="➖ Забрать доступ", callback_data="admin_revoke_list")],
        [InlineKeyboardButton(text="📃 Список админов", callback_data="admins_list")],
        [InlineKeyboardButton(text="⬅️ В админ-панель", callback_data="admin_panel")],
    ])

def back_admin_kb():
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ В админ-панель", callback_data="admin_panel")]])

def cancel_kb(target="admin_panel"):
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data=target)]])

def media_kb():
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⏭ Пропустить (без медиа)", callback_data="skip_media")]])

# ================== ХЕЛПЕРЫ ==================
async def safe_edit(message: Message, text: str, kb=None):
    """Безопасное редактирование (чтобы не падало на фото/видео)"""
    try:
        await message.edit_text(text, reply_markup=kb)
    except Exception:
        try: await message.delete()
        except Exception: pass
        await message.answer(text, reply_markup=kb)

# ================== ХЕНДЛЕРЫ ==================
@dp.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("👋 Привет! Выбери действие:", reply_markup=main_menu(message.from_user.id))

@dp.message(Command("id"))
async def cmd_id(message: Message):
    await message.answer(f"Твой ID: <code>{message.from_user.id}</code>")

@dp.callback_query(F.data == "back_main")
async def back_main(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit(call.message, "👋 Главное меню:", main_menu(call.from_user.id))

@dp.callback_query(F.data == "bl_list")
async def bl_list(call: CallbackQuery):
    rows = get_all()
    if not rows:
        await safe_edit(call.message, "📋 Чёрный список пока пуст.", InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="back_main")]]))
        return
    kb = [[InlineKeyboardButton(text=f"🚫 {nick}", callback_data=f"bl_view:{eid}")] for eid, nick in rows]
    kb.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="back_main")])
    await safe_edit(call.message, "📋 Чёрный список — нажми на ник:", InlineKeyboardMarkup(inline_keyboard=kb))

@dp.callback_query(F.data.startswith("bl_view:"))
async def bl_view(call: CallbackQuery):
    entry_id = int(call.data.split(":")[1])
    entry = get_entry(entry_id)
    if not entry:
        await call.answer("Запись не найдена", show_alert=True)
        return

    nickname, reason, date, media = entry
    text = f"🚫 <b>Чёрный список</b>\n\n👤 Ник: <b>{nickname}</b>\n📝 Причина: {reason}\n📅 Дата: {date}"
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ К списку", callback_data="bl_list")]])

    if media:
        try:
            mtype, file_id = media.split(":", 1)
            if mtype == "photo":
                await call.message.answer_photo(photo=file_id, caption=text, reply_markup=kb)
            elif mtype == "video":
                await call.message.answer_video(video=file_id, caption=text, reply_markup=kb)
            try: await call.message.delete()
            except Exception: pass
            return
        except Exception as e:
            logging.warning(f"media send failed: {e}")

    if BLACKLIST_PHOTO:
        try:
            await call.message.answer_photo(photo=BLACKLIST_PHOTO, caption=text, reply_markup=kb)
            try: await call.message.delete()
            except Exception: pass
            return
        except Exception as e:
            logging.warning(f"BLACKLIST_PHOTO send failed: {e}")

    await safe_edit(call.message, text, kb)

# Триггер в группах
@dp.message(StateFilter(None), F.text)
async def trigger_chs(message: Message):
    if message.chat.type not in ("group", "supergroup"): return
    if message.text.strip().lower() not in {"чс", "черный список", "чёрный список"}: return
    rows = get_all()
    if not rows:
        await message.reply("📋 Чёрный список пока пуст.")
        return
    kb = [[InlineKeyboardButton(text=f"🚫 {nick}", callback_data=f"bl_view:{eid}")] for eid, nick in rows]
    await message.reply("📋 Чёрный список — нажми на ник:", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))

@dp.callback_query(F.data == "admin_panel")
async def admin_panel(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("⛔ Нет доступа", show_alert=True)
        return
    await state.clear()
    await safe_edit(call.message, "⚙️ Админ-панель:", admin_menu(call.from_user.id))

@dp.callback_query(F.data == "admin_add")
async def admin_add(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id): return
    await state.set_state(AddState.waiting_nickname)
    await safe_edit(call.message, "➕ Введи <b>ник</b> нарушителя:", cancel_kb())

@dp.message(AddState.waiting_nickname, F.text)
async def add_nickname(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id): return
    await state.update_data(nickname=message.text.strip())
    await state.set_state(AddState.waiting_reason)
    await message.answer(f"Ник: <b>{message.text.strip()}</b>\n\nТеперь <b>причину</b>:", reply_markup=cancel_kb())

@dp.message(AddState.waiting_reason, F.text)
async def add_reason(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id): return
    await state.update_data(reason=message.text.strip())
    data = await state.get_data()
    await state.set_state(AddState.waiting_media)
    await message.answer(f"Ник: <b>{data.get('nickname')}</b>\nПричина: <b>{message.text.strip()}</b>\n\n📎 Прикрепи <b>фото</b> или <b>видео</b> (по желанию).", reply_markup=media_kb())

@dp.message(AddState.waiting_media, F.photo)
async def add_media_photo(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id): return
    await _save_with_media(message, state, f"photo:{message.photo[-1].file_id}")

@dp.message(AddState.waiting_media, F.video)
async def add_media_video(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id): return
    await _save_with_media(message, state, f"video:{message.video.file_id}")

@dp.callback_query(AddState.waiting_media, F.data == "skip_media")
async def skip_media(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id): return
    await _save_with_media(call.message, state, "")

async def _save_with_media(message: Message, state: FSMContext, media: str):
    data = await state.get_data()
    nickname, reason = data.get("nickname"), data.get("reason")
    await state.clear()
    if not nickname or not reason:
        await message.answer("⚠️ Ошибка данных. Начни заново.", reply_markup=back_admin_kb())
        return
    add_entry(nickname, reason, media)
    await message.answer(f"✅ Добавлено:\n\n👤 {nickname}\n📝 {reason}\n📎 {'Медиа есть' if media else 'Без медиа'}", reply_markup=back_admin_kb())

@dp.callback_query(F.data == "admin_remove_list")
async def admin_remove_list(call: CallbackQuery):
    if not is_admin(call.from_user.id): return
    rows = get_all()
    if not rows:
        await safe_edit(call.message, "Список пуст.", back_admin_kb())
        return
    kb = [[InlineKeyboardButton(text=f"❌ {nick}", callback_data=f"del:{eid}")] for eid, nick in rows]
    kb.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="admin_panel")])
    await safe_edit(call.message, "Выбери, кого удалить:", InlineKeyboardMarkup(inline_keyboard=kb))

@dp.callback_query(F.data.startswith("del:"))
async def do_delete(call: CallbackQuery):
    if not is_admin(call.from_user.id): return
    entry_id = int(call.data.split(":")[1])
    entry = get_entry(entry_id)
    if entry:
        delete_entry(entry_id)
        await call.answer(f"Удалён: {entry[0]}", show_alert=True)
    else:
        await call.answer("Уже удалён", show_alert=True)
    await admin_remove_list(call)

# Управление админами
@dp.callback_query(F.data == "admins_menu")
async def admins_menu_handler(call: CallbackQuery, state: FSMContext):
    if not is_super(call.from_user.id): return
    await state.clear()
    await safe_edit(call.message, "👥 Управление админами:", admins_menu())

@dp.callback_query(F.data == "admin_grant")
async def admin_grant(call: CallbackQuery, state: FSMContext):
    if not is_super(call.from_user.id): return
    await state.set_state(AdminState.waiting_admin_id)
    await safe_edit(call.message, "👤 Отправь <b>ID</b> нового админа или <b>перешли</b> его сообщение.", cancel_kb("admins_menu"))

@dp.message(AdminState.waiting_admin_id)
async def receive_admin_id(message: Message, state: FSMContext):
    if not is_super(message.from_user.id): return
    user_id = None
    if getattr(message, "forward_from", None): user_id = message.forward_from.id
    elif getattr(message, "forward_origin", None) and getattr(message.forward_origin, "sender_user", None): user_id = message.forward_origin.sender_user.id
    elif message.text and message.text.strip().isdigit(): user_id = int(message.text.strip())
    
    if not user_id:
        await message.answer("❌ Не понял. Отправь ID или перешли сообщение.")
        return
    if is_admin(user_id):
        await state.clear()
        await message.answer(f"ℹ️ {user_id} уже админ.", reply_markup=back_admin_kb())
        return
    add_admin(user_id)
    await state.clear()
    await message.answer(f"✅ Доступ выдан: {user_id}", reply_markup=back_admin_kb())

@dp.callback_query(F.data == "admin_revoke_list")
async def admin_revoke_list(call: CallbackQuery):
    if not is_super(call.from_user.id): return
    admins = get_admins()
    if not admins:
        await safe_edit(call.message, "Кроме тебя админов нет.", back_admin_kb())
        return
    kb = [[InlineKeyboardButton(text=f"❌ {uid}", callback_data=f"revoke:{uid}")] for uid in admins]
    kb.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="admins_menu")])
    await safe_edit(call.message, "Кого лишить доступа?", InlineKeyboardMarkup(inline_keyboard=kb))

@dp.callback_query(F.data.startswith("revoke:"))
async def do_revoke(call: CallbackQuery):
    if not is_super(call.from_user.id): return
    uid = int(call.data.split(":")[1])
    remove_admin(uid)
    await call.answer(f"Доступ забран: {uid}", show_alert=True)
    await admin_revoke_list(call)

@dp.callback_query(F.data == "admins_list")
async def admins_list(call: CallbackQuery):
    if not is_super(call.from_user.id): return
    lines = ["👑 <b>Главные админы:</b>"] + [f"• {uid}" for uid in SUPER_ADMIN_IDS] + ["", "👥 <b>Выданные админы:</b>"]
    extra = get_admins()
    lines += [f"• {uid}" for uid in extra] if extra else ["— пусто —"]
    await safe_edit(call.message, "\n".join(lines), admins_menu())

# ================== ЗАПУСК ==================
async def main():
    logging.info("Бот запускается...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
