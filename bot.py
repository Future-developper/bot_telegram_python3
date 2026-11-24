import os
import aiohttp
import asyncio
import sqlite3

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandObject
from aiogram.types import (
	Message,
	CallbackQuery,
	InlineKeyboardMarkup,
	InlineKeyboardButton,
)
from aiogram.exceptions import TelegramBadRequest

TOKEN = os.getenv("BOT_TOKEN")
if not TOKEN:
    raise SystemExit("Не задан BOT_TOKEN. Добавьте переменную окружения.")
NOTES_FILE = "/data/notes.txt"
AI_API_KEY = os.getenv("AI_API_KEY")
print("AI_API_KEY exists:", bool(AI_API_KEY))
print("AI_API_KEY prefix:", (AI_API_KEY or "")[:10])
DB_FILE = "/data/bot.db"
AI_URL = "https://tokenharbor.ai/v1/chat/completions"

bot = Bot(token=TOKEN)
dp = Dispatcher()

def read_notes():
	"""Читает заметки из файла в список. Если файла нет - пустой список."""
	if not os.path.exists(NOTES_FILE):
		print("Пока пусто. Напиши что-нибудь.")
		return []
	with open(NOTES_FILE, "r", encoding="utf-8") as f:
		notes = [line.strip() for line in f if line.strip()]
		return notes

def write_notes(notes):
	"""Перезаписывает файл целиком"""
	with open(NOTES_FILE, "w", encoding="utf-8") as f:
		for note in notes:
			f.write(note + "\n")

def search_notes(query: str, limit: int = 5):
    """Ищет заметки, где встречается хотя бы одно слово из запроса."""
    notes = read_notes()
    if not notes:
        return []

    # Приводим к нижнему регистру, убираем знаки препинания, режем на слова
    words = [w.strip(".,!?;:()\"'").lower() for w in query.split()]
    words = [w for w in words if len(w) > 2]  # отбрасываем «что», «как», «я»

    if not words:
        return []

    found = []
    for note in notes:
        note_lower = note.lower()
        if any(word in note_lower for word in words):
            found.append(note)

    return found[:limit]
	
def format_notes(notes):
	"""Один и тот же текст списка - и для /list, и для кнопки "Обновить"."""
	if not notes:
		return "Пока пусто. Напиши что-нибудь."
	return "\n".join(f"{i}. {note}" for i, note in enumerate(notes, start=1))

def init_db():
    """Создаёт таблицу, если её ещё нет."""
    with sqlite3.connect(DB_FILE) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

def save_message(user_id: int, role: str, content: str):
    """Записывает одно сообщение в историю."""
    with sqlite3.connect(DB_FILE) as conn:
        conn.execute(
            "INSERT INTO history (user_id, role, content) VALUES (?, ?, ?)",
            (user_id, role, content)
        )

def get_history(user_id: int, limit: int = 10):
    """Возвращает последние N сообщений в формате, который ждёт AI."""
    with sqlite3.connect(DB_FILE) as conn:
        cur = conn.execute(
            "SELECT role, content FROM history WHERE user_id = ? "
            "ORDER BY id DESC LIMIT ?",
            (user_id, limit)
        )
        rows = cur.fetchall()
    # rows пришли в обратном порядке (DESC) — разворачиваем
    return [{"role": role, "content": content} for role, content in reversed(rows)]

def clear_history(user_id: int):
    """Удаляет всю историю конкретного пользователя."""
    with sqlite3.connect(DB_FILE) as conn:
        conn.execute("DELETE FROM history WHERE user_id = ?", (user_id,))

# --------------Клавиатуры-----------------

def notes_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🔄 Обновить", callback_data="refresh"),
                InlineKeyboardButton(text="🗑 Очистить всё", callback_data="clear_ask"),
            ]
        ]
    )

def confirm_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Да, удалить", callback_data="clear_yes"),
                InlineKeyboardButton(text="Отмена", callback_data="refresh"),
            ]
        ]
    )

# ----------------Команды--------------------

@dp.message(Command("start"))
async def cmd_start(message: Message):
	await message.answer(
		"Привет! Я живой. Напиши заметку - сохраню.\n"
		"Посмотреть все - /list"
	)

@dp.message(Command("list"))
async def list_notes(message: Message):
	notes = read_notes()
	await message.answer(format_notes(notes), reply_markup=notes_keyboard())

@dp.message(Command("del"))
async def del_note(message: Message, command: CommandObject):
	notes = read_notes()
	if not notes:
		await message.answer("Удалять нечего - список пуст.")
		return
	# command.args - это все, что написано после /del
	arg = (command.args or "").strip()
	if not arg:
		await message.answer("Напиши номер, например: /del 3")
		return 
	if not arg.isdigit():
		await message.answer("Нужен номер цифрой, например: /del 2")
		return
	
	number = int(arg)
	if number < 1 or number > len(notes):
		await message.answer(f"Нет заметки с номером {number}. Сейчас их {len(notes)}.")
		return
	removed = notes.pop(number - 1)
	write_notes(notes)
	await message.answer(f"Удалил {removed}\nОсталось: {len(notes)}")

@dp.message(Command("ai"))
async def ai_answer(message: Message, command: CommandObject):
    question = (command.args or "").strip()
    if not question:
        await message.answer("Напиши вопрос, например: /ai что такое Python?")
        return

    user_id = message.from_user.id
    await message.answer("Думаю...")

    # Берём историю и добавляем текущий вопрос
    messages = get_history(user_id, limit=10)
    messages.append({"role": "user", "content": question})

    headers = {
        "Authorization": f"Bearer {AI_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": "deepseek-v4.1-flash:free",
        "messages": messages,
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                AI_URL, json=payload, headers=headers,
                timeout=aiohttp.ClientTimeout(total=60)
            ) as resp:
                if resp.status != 200:
                    err = await resp.text()
                    await message.answer(f"API ошибка {resp.status}: {err[:400]}")
                    return
                data = await resp.json()
                answer = data["choices"][0]["message"]["content"]
    except asyncio.TimeoutError:
        await message.answer("Тайм-аут. Попробуй ещё раз.")
        return
    except Exception as e:
        await message.answer(f"Ошибка: {type(e).__name__}: {str(e)[:300]}")
        return

    # Сохраняем и вопрос, и ответ — только после успешного вызова
    save_message(user_id, "user", question)
    save_message(user_id, "assistant", answer)

    await message.answer(answer)
	
# ---------- Обработка кнопок (НОВОЕ) ----------

@dp.callback_query(F.data == "refresh")
async def cb_refresh(callback: CallbackQuery):
    notes = read_notes()
    try:
        await callback.message.edit_text(
            format_notes(notes), reply_markup=notes_keyboard()
        )
    except TelegramBadRequest:
        # Telegram не даёт «отредактировать» сообщение в точно такой же текст
        pass
    await callback.answer("Обновлено")


@dp.callback_query(F.data == "clear_ask")
async def cb_clear_ask(callback: CallbackQuery):
    await callback.message.edit_text(
        "Точно удалить все заметки?", reply_markup=confirm_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data == "clear_yes")
async def cb_clear_yes(callback: CallbackQuery):
    write_notes([])
    await callback.message.edit_text("Список очищен. Напиши что-нибудь, чтобы добавить.")
    await callback.answer("Очищено")
	
@dp.message(Command("reset"))
async def reset_history(message: Message):
    clear_history(message.from_user.id)
    await message.answer("Историю диалога очистил. Начинаем с чистого листа.")

@dp.message(Command("ask"))
async def ask_notes(message: Message, command: CommandObject):
    query = (command.args or "").strip()
    if not query:
        await message.answer("Спроси что-нибудь про свои заметки, например:\n/ask что я писал про Python?")
        return

    found = search_notes(query)

    if not found:
        await message.answer("В заметках ничего не нашлось по этому запросу.")
        return

    # Собираем найденные заметки в один текст
    context = "\n".join(f"- {note}" for note in found)

    prompt = (
        "Ниже — заметки пользователя. Ответь на вопрос, опираясь ТОЛЬКО на них. "
        "Если в заметках нет ответа, так и скажи.\n\n"
        f"Заметки:\n{context}\n\n"
        f"Вопрос: {query}"
    )

    await message.answer("Ищу в заметках...")

    headers = {
        "Authorization": f"Bearer {AI_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": "deepseek-v4.1-flash:free",
        "messages": [{"role": "user", "content": prompt}],
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                AI_URL, json=payload, headers=headers,
                timeout=aiohttp.ClientTimeout(total=60)
            ) as resp:
                if resp.status != 200:
                    err = await resp.text()
                    await message.answer(f"API ошибка {resp.status}: {err[:400]}")
                    return
                data = await resp.json()
                answer = data["choices"][0]["message"]["content"]
    except asyncio.TimeoutError:
        await message.answer("Тайм-аут. Попробуй ещё раз.")
        return
    except Exception as e:
        await message.answer(f"Ошибка: {type(e).__name__}: {str(e)[:300]}")
        return

    # Показываем, на чём основан ответ — это важно для доверия
    await message.answer(f"{answer}\n\n📎 Нашёл в заметках:\n{context}")

# хендлер на любой текст (срабатывает, если не совпало с командой выше)
@dp.message()
async def save_note(message: Message):
        # игнорируем команды начанающиеся с "/"
        if message.text.startswith("/"):
                return
        # открываем файл в режиме "а" - append
        with open(NOTES_FILE, "a", encoding="utf-8") as f:
                f.write(message.text + "\n")
        await message.answer("Записал. Посмотреть все - /list")

async def main():
	init_db()
	print("Бот запущен. Идите в Telegram и напишите ему.")
	await dp.start_polling(bot)

if __name__ == "__main__":
	asyncio.run(main())

