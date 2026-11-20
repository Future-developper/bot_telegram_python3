import os
import aiohttp
import aiogram
import asyncio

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
NOTES_FILE = "notes.txt"
AI_API_KEY = os.getenv("AI_API_KEY")
print("AI_API_KEY exists:", bool(AI_API_KEY))
print("AI_API_KEY prefix:", (AI_API_KEY or "")[:10])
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
	
def format_notes(notes):
	"""Один и тот же текст списка - и для /list, и для кнопки "Обновить"."""
	if not notes:
		return "Пока пусто. Напиши что-нибудь."
	return "\n".join(f"{i}. {note}" for i, note in enumerate(notes, start=1))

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

    await message.answer("Думаю...")

    headers = {
        "Authorization": f"Bearer {AI_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": "deepseek-v4.1-flash:free",
        "messages": [{"role": "user", "content": question}],
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                AI_URL, json=payload, headers=headers,
                timeout=aiohttp.ClientTimeout(total=60)
            ) as resp:
                if resp.status != 200:
                    err = await resp.text()
                    await message.answer(f"API错误 {resp.status}: {err[:400]}")
                    return
                data = await resp.json()
                answer = data["choices"][0]["message"]["content"]
                await message.answer(answer)
    except asyncio.TimeoutError:
        await message.answer("请求超时：可能是网络问题或免费模型繁忙，请稍后再试。")
    except Exception as e:
        await message.answer(f"请求异常：{type(e).__name__}: {str(e)[:300]}")
	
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
	print("Бот запущен. Идите в Telegram и напишите ему.")
	await dp.start_polling(bot)

if __name__ == "__main__":
	asyncio.run(main())

