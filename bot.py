"""
Contr_ATT - Telegram-бот для самоконтролю АТТ (середня тривалість розмови).

Експерт обирає дату, вписує тривалість кожної розмови (у секундах або хв:сек),
бот одразу рахує середнє за цю дату.

Хостинг: Render (Web Service). Потрібна змінна середовища BOT_TOKEN.
"""

import asyncio
import json
import logging
import os
import random
import re
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

# --------------------------------------------------------------------------- #
#  Налаштування
# --------------------------------------------------------------------------- #

TZ = ZoneInfo("Europe/Kyiv")
DATA_FILE = Path(os.environ.get("DATA_FILE", "data.json"))

BTN_DATE = "📅 Обрати дату"
BTN_TODAY = "📆 Сьогодні"
BTN_RESULT = "📋 Переглянути результати"
BTN_HISTORY = "📈 Історія за 7 днів"
BTN_UNDO = "↩️ Видалити останнє"
BTN_CLEAR = "🗑 Очистити дату"
BTN_GOAL = "🎯 Моя ціль"
BTN_REMIND = "⏰ Нагадування"

ALL_BUTTONS = {BTN_DATE, BTN_TODAY, BTN_RESULT, BTN_HISTORY, BTN_UNDO, BTN_CLEAR, BTN_GOAL, BTN_REMIND}

# Старі назви кнопок - щоб у тих, у кого ще стара клавіатура, теж усе працювало
OLD_BTN_ADD = "📊 Додати числа за дату"

MONTHS_GEN = [
    "січень", "лютий", "березень", "квітень", "травень", "червень",
    "липень", "серпень", "вересень", "жовтень", "листопад", "грудень",
]
MONTHS = [
    "Січень", "Лютий", "Березень", "Квітень", "Травень", "Червень",
    "Липень", "Серпень", "Вересень", "Жовтень", "Листопад", "Грудень",
]
WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"]

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("att_bot")

dp = Dispatcher()


@dp.message.outer_middleware()
async def cancel_goal_on_button(handler, event, data):
    # Якщо людина натиснула кнопку замість введення цілі - скасовуємо очікування цілі
    if event.text and (event.text.startswith("/") or event.text in ALL_BUTTONS):
        u = DATA.get(str(event.chat.id))
        if u and u.pop("awaiting_goal", None):
            save_data()
    return await handler(event, data)

# --------------------------------------------------------------------------- #
#  Фрази (АТТ: менше = краще)
# --------------------------------------------------------------------------- #

PHRASES_DOWN = [
    "Отак тримати! 💪", "Середнє пішло вниз - красота 🔥", "Чудова розмова, коротко і по суті 👏",
    "Йдеш у правильному напрямку 🚀", "Ще трошки - і ціль твоя 🎯", "Оце рівень! 😎",
    "АТТ тане на очах ❄️", "Майстерно! 🏆", "Так і треба, впевнено вниз 📉",
    "Клієнт задоволений, АТТ теж 😉", "Супер темп ⚡", "Гарний дзвінок, рахую 👍",
    "Видно досвід 💼", "Це вже стиль 🌟", "Ще один крок до цілі ✅",
    "Скоро це стане приємною звичкою 🌱", "Ефективність росте 📊", "Браво! 👌",
    "Чітко і швидко 🎯", "Продовжуй у тому ж дусі 🙌",
]
PHRASES_UP = [
    "Ех, знову не туди пішло... 🙈", "Довгенька розмова вийшла 😅", "Нічого, наступна буде коротша 💪",
    "Середнє підросло - пора пришвидшитись ⏱", "Ой, АТТ поповз угору 📈", "Буває, головне - не здаватись 🙂",
    "Цей клієнт любить поговорити 😄", "Видихни і вперед, ще відіграємо 🔄", "Трошки зайшли в овертайм ⌛",
    "Не страшно, наступний дзвінок все виправить 🛠", "Час підтиснути розмову 🤏", "Ну що ж, бій ще не закінчено ⚔️",
    "Тримай фокус на суті розмови 🎯", "АТТ трохи загуляв 🚶", "Беремо реванш на наступному 🔥",
    "Хм, довго... але ти впораєшся 💡", "Ще є час усе вирівняти 📉", "Не ідеально, але це поправимо 🔧",
    "Сміливо на наступний, він буде кращим 🍀", "Тиск на газ, швидше до цілі 🏎",
]
PHRASES_SAME = [
    "Стабільність - ознака майстерності ⚖️", "Рівно як по лінійці 📏", "Тримаєш курс 🧭",
    "Без змін - теж результат 🙂", "Ідеальний баланс 🧘", "Середнє на місці 👌",
    "Стабільно, як швейцарський годинник ⌚", "Ні кроку назад 🛡", "Рівний темп 🎵", "Тримаєш планку 📌",
]
PHRASES_FIRST = [
    "Перший дзвінок за дату записано ✍️", "Старт є! 🏁", "Почали 💪", "Поїхали! 🚀",
]

# --------------------------------------------------------------------------- #
#  Зберігання даних (файл data.json)
# --------------------------------------------------------------------------- #

def load_data() -> dict:
    if DATA_FILE.exists():
        try:
            return json.loads(DATA_FILE.read_text(encoding="utf-8"))
        except Exception:
            log.exception("Не вдалось прочитати %s, починаю з порожніх даних", DATA_FILE)
    return {}


DATA: dict = load_data()


def save_data() -> None:
    tmp = DATA_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(DATA, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(DATA_FILE)


def today() -> date:
    return datetime.now(TZ).date()


def get_user(chat_id: int) -> dict:
    user = DATA.setdefault(str(chat_id), {})
    user.setdefault("days", {})
    return user


def active_date(user: dict) -> date:
    """
    Активна дата. Якщо дату обирали вручну в інший день (напр. ще у вересні),
    то з нового дня бот сам переходить на сьогодні - щоб дата не "застрягала".
    """
    t = today()
    raw = user.get("active_date")
    set_on = user.get("active_set_on")
    if raw and set_on == t.isoformat():
        return date.fromisoformat(raw)
    user["active_date"] = t.isoformat()
    user["active_set_on"] = t.isoformat()
    return t


def set_active_date(user: dict, d: date) -> None:
    user["active_date"] = d.isoformat()
    user["active_set_on"] = today().isoformat()


def fmt_date(d: date) -> str:
    return d.strftime("%d.%m.%Y")


def fmt_num(x: float) -> str:
    return f"{x:.0f}" if float(x).is_integer() else f"{x:.1f}"


def avg(values: list) -> float | None:
    return sum(values) / len(values) if values else None


def fmt_mmss(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s // 60}:{s % 60:02d}"


# --------------------------------------------------------------------------- #
#  Розбір чисел
# --------------------------------------------------------------------------- #

NUM_RE = re.compile(r"^\d+([.,]\d+)?$")
MMSS_RE = re.compile(r"^(\d{1,3}):([0-5]\d)$")


def parse_values(text: str) -> list[float] | None:
    """
    Приймає одне або кілька значень через пробіл / новий рядок / ';'.
    Формати: 215, 215,5, 215.5 або хв:сек (3:35 -> 215 сек).
    Повертає None, якщо хоч одне значення не схоже на число.
    """
    parts = [p for p in re.split(r"[\s;]+", text.strip()) if p]
    if not parts:
        return None
    result = []
    for p in parts:
        m = MMSS_RE.match(p)
        if m:
            result.append(int(m.group(1)) * 60 + int(m.group(2)))
            continue
        if NUM_RE.match(p):
            result.append(float(p.replace(",", ".")))
            continue
        return None
    if any(v <= 0 or v > 36000 for v in result):
        return None
    return result


# --------------------------------------------------------------------------- #
#  Клавіатури
# --------------------------------------------------------------------------- #

def main_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_DATE), KeyboardButton(text=BTN_TODAY)],
            [KeyboardButton(text=BTN_RESULT), KeyboardButton(text=BTN_HISTORY)],
            [KeyboardButton(text=BTN_UNDO), KeyboardButton(text=BTN_CLEAR)],
            [KeyboardButton(text=BTN_GOAL), KeyboardButton(text=BTN_REMIND)],
        ],
        resize_keyboard=True,
        input_field_placeholder="Впиши тривалість розмови, напр. 215 або 3:35",
    )


def build_calendar(year: int, month: int, user: dict) -> InlineKeyboardMarkup:
    t = today()
    rows = [[InlineKeyboardButton(text=f"{MONTHS[month - 1]} {year}", callback_data="cal_ignore")]]
    rows.append([InlineKeyboardButton(text=w, callback_data="cal_ignore") for w in WEEKDAYS])

    first = date(year, month, 1)
    start_offset = first.weekday()
    next_month = date(year + (month == 12), month % 12 + 1, 1)
    days_in_month = (next_month - first).days

    week = [InlineKeyboardButton(text=" ", callback_data="cal_ignore")] * start_offset
    for day in range(1, days_in_month + 1):
        d = date(year, month, day)
        if d > t:
            btn = InlineKeyboardButton(text="·", callback_data="cal_ignore")
        else:
            label = str(day)
            if user["days"].get(d.isoformat()):
                label = f"{day}✓"
            if d == t:
                label = f"[{label}]"
            btn = InlineKeyboardButton(text=label, callback_data=f"cal_day:{d.isoformat()}")
        week.append(btn)
        if len(week) == 7:
            rows.append(week)
            week = []
    if week:
        week += [InlineKeyboardButton(text=" ", callback_data="cal_ignore")] * (7 - len(week))
        rows.append(week)

    prev_y, prev_m = (year - 1, 12) if month == 1 else (year, month - 1)
    next_y, next_m = (year + 1, 1) if month == 12 else (year, month + 1)
    nav = [InlineKeyboardButton(text="«", callback_data=f"cal_nav:{prev_y}:{prev_m}")]
    nav.append(InlineKeyboardButton(text="Сьогодні", callback_data=f"cal_day:{t.isoformat()}"))
    if (next_y, next_m) <= (t.year, t.month):
        nav.append(InlineKeyboardButton(text="»", callback_data=f"cal_nav:{next_y}:{next_m}"))
    else:
        nav.append(InlineKeyboardButton(text=" ", callback_data="cal_ignore"))
    rows.append(nav)
    return InlineKeyboardMarkup(inline_keyboard=rows)


# --------------------------------------------------------------------------- #
#  Тексти
# --------------------------------------------------------------------------- #

def month_key(d: date) -> str:
    return f"{d.year}-{d.month:02d}"


def get_goal(user: dict, d: date) -> float | None:
    return user.get("goals", {}).get(month_key(d))


def goal_line(a: float, goal: float) -> str:
    diff = round(a - goal, 1)
    if diff <= 0:
        return f"✅ Ти в цілі ({fmt_num(goal)} сек): на {fmt_num(abs(diff))} сек краще"
    return f"🎯 Ціль {fmt_num(goal)} сек: до цілі ще -{fmt_num(diff)} сек"


def month_line(user: dict, d: date) -> str:
    mk = month_key(d)
    vals = [v for k, lst in user["days"].items() if k.startswith(mk) for v in lst]
    if not vals:
        return ""
    a = avg(vals)
    line = f"\n🗓 За {MONTHS_GEN[d.month - 1]}: середнє <b>{fmt_num(round(a, 1))} сек</b> ({len(vals)} дзв.)"
    goal = get_goal(user, d)
    if goal:
        line += "\n" + goal_line(a, goal)
    else:
        line += f"\n(Ціль на місяць не задана - кнопка «{BTN_GOAL}»)"
    return line


def day_summary(d: date, values: list, user: dict | None = None) -> str:
    extra = month_line(user, d) if user else ""
    if not values:
        return f"📅 Дата: <b>{fmt_date(d)}</b>\nЩе немає жодного запису." + extra
    a = avg(values)
    shown = values[-30:]
    prefix = "… " if len(values) > 30 else ""
    return (
        f"📅 Дата: <b>{fmt_date(d)}</b>\n"
        f"🔢 Дзвінків: <b>{len(values)}</b>\n"
        f"📊 Середнє (АТТ): <b>{fmt_num(round(a, 1))} сек</b> ({fmt_mmss(a)})\n"
        f"⬇️ Найкоротший: {fmt_num(min(values))} | ⬆️ Найдовший: {fmt_num(max(values))}\n"
        f"📝 Значення: {prefix}{', '.join(fmt_num(v) for v in shown)}"
        + extra
    )


HELP_TEXT = (
    "Привіт! Я допомагаю контролювати АТТ 📞\n\n"
    "Як користуватись:\n"
    "1️⃣ За замовчуванням я записую на <b>сьогодні</b>. Щоб записати на іншу дату - "
    f"натисни «{BTN_DATE}».\n"
    "2️⃣ Після кожної розмови просто впиши її тривалість:\n"
    "    • у секундах: <code>215</code>\n"
    "    • або хв:сек: <code>3:35</code>\n"
    "    • можна кілька одразу через пробіл: <code>180 240 3:10</code>\n"
    "3️⃣ Я одразу покажу твоє середнє за дату.\n\n"
    f"«{BTN_UNDO}» - якщо помилився з останнім числом.\n"
    f"«{BTN_RESULT}» - підсумок за обрану дату.\n"
    f"«{BTN_HISTORY}» - середнє по днях.\n"
    f"«{BTN_GOAL}» - задати свою ціль АТТ на місяць.\n"
    f"«{BTN_REMIND}» - нагадування, якщо за день ще нічого не внесено."
)

# --------------------------------------------------------------------------- #
#  Обробники
# --------------------------------------------------------------------------- #

@dp.message(CommandStart())
@dp.message(Command("help"))
async def cmd_start(message: Message) -> None:
    user = get_user(message.chat.id)
    d = active_date(user)
    save_data()
    await message.answer(HELP_TEXT, reply_markup=main_keyboard())
    await message.answer(f"Зараз записую на: <b>{fmt_date(d)}</b>")


@dp.message(Command("date"))
@dp.message(F.text.in_({BTN_DATE, OLD_BTN_ADD}))
async def btn_date(message: Message) -> None:
    user = get_user(message.chat.id)
    d = active_date(user)
    save_data()
    await message.answer(
        f"Зараз обрано: <b>{fmt_date(d)}</b>\nОбери дату в календарі 👇 (✓ - дні, де вже є записи)",
        reply_markup=build_calendar(d.year, d.month, user),
    )


@dp.message(F.text == BTN_TODAY)
async def btn_today(message: Message) -> None:
    user = get_user(message.chat.id)
    set_active_date(user, today())
    save_data()
    values = user["days"].get(today().isoformat(), [])
    await message.answer(
        "✅ Записую на сьогодні.\n\n" + day_summary(today(), values, user),
        reply_markup=main_keyboard(),
    )


@dp.message(Command("result"))
@dp.message(F.text.in_({BTN_RESULT, "📋 Переглянути результат"}))
async def btn_result(message: Message) -> None:
    user = get_user(message.chat.id)
    d = active_date(user)
    save_data()
    await message.answer(day_summary(d, user["days"].get(d.isoformat(), []), user), reply_markup=main_keyboard())


@dp.message(Command("history"))
@dp.message(F.text == BTN_HISTORY)
async def btn_history(message: Message) -> None:
    user = get_user(message.chat.id)
    days = sorted((k for k, v in user["days"].items() if v), reverse=True)[:7]
    if not days:
        await message.answer("Поки що немає жодного запису.", reply_markup=main_keyboard())
        return
    lines = ["📈 <b>Середнє по днях</b> (останні 7 днів із записами):", ""]
    for k in days:
        vals = user["days"][k]
        lines.append(f"{fmt_date(date.fromisoformat(k))} - <b>{fmt_num(round(avg(vals), 1))}</b> сек ({len(vals)} дзв.)")
    await message.answer("\n".join(lines), reply_markup=main_keyboard())


@dp.message(Command("undo"))
@dp.message(F.text == BTN_UNDO)
async def btn_undo(message: Message) -> None:
    user = get_user(message.chat.id)
    d = active_date(user)
    values = user["days"].get(d.isoformat(), [])
    if not values:
        await message.answer(f"За {fmt_date(d)} ще немає записів - нічого видаляти.", reply_markup=main_keyboard())
        return
    removed = values.pop()
    save_data()
    await message.answer(
        f"↩️ Видалив останнє значення: {fmt_num(removed)}\n\n" + day_summary(d, values, user),
        reply_markup=main_keyboard(),
    )


@dp.message(Command("clear"))
@dp.message(F.text == BTN_CLEAR)
async def btn_clear(message: Message) -> None:
    user = get_user(message.chat.id)
    d = active_date(user)
    save_data()
    if not user["days"].get(d.isoformat()):
        await message.answer(f"За {fmt_date(d)} і так немає записів.", reply_markup=main_keyboard())
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Так, очистити", callback_data=f"clear_yes:{d.isoformat()}"),
        InlineKeyboardButton(text="Ні", callback_data="clear_no"),
    ]])
    await message.answer(f"Точно видалити всі записи за <b>{fmt_date(d)}</b>?", reply_markup=kb)


@dp.callback_query(F.data.startswith("clear_yes:"))
async def cb_clear_yes(cb: CallbackQuery) -> None:
    user = get_user(cb.message.chat.id)
    key = cb.data.split(":", 1)[1]
    user["days"].pop(key, None)
    save_data()
    await cb.message.edit_text(f"🗑 Записи за {fmt_date(date.fromisoformat(key))} очищено.")
    await cb.answer()


@dp.callback_query(F.data == "clear_no")
async def cb_clear_no(cb: CallbackQuery) -> None:
    await cb.message.edit_text("Ок, нічого не видаляю 👍")
    await cb.answer()


@dp.callback_query(F.data == "cal_ignore")
async def cb_ignore(cb: CallbackQuery) -> None:
    await cb.answer()


@dp.callback_query(F.data.startswith("cal_nav:"))
async def cb_nav(cb: CallbackQuery) -> None:
    _, y, m = cb.data.split(":")
    user = get_user(cb.message.chat.id)
    try:
        await cb.message.edit_reply_markup(reply_markup=build_calendar(int(y), int(m), user))
    except Exception:
        pass
    await cb.answer()


@dp.callback_query(F.data.startswith("cal_day:"))
async def cb_day(cb: CallbackQuery) -> None:
    d = date.fromisoformat(cb.data.split(":", 1)[1])
    if d > today():
        await cb.answer("Майбутню дату обрати не можна 🙂", show_alert=True)
        return
    user = get_user(cb.message.chat.id)
    set_active_date(user, d)
    save_data()
    values = user["days"].get(d.isoformat(), [])
    note = "" if d == today() else "\n\nℹ️ Завтра я автоматично повернусь на поточну дату."
    try:
        await cb.message.edit_text(
            f"✅ Обрано дату: <b>{fmt_date(d)}</b>\nТепер просто вписуй тривалість розмов.\n\n"
            + day_summary(d, values, user) + note
        )
    except Exception:
        pass
    await cb.answer("Дату обрано ✅")


@dp.message(Command("goal"))
@dp.message(F.text == BTN_GOAL)
async def btn_goal(message: Message) -> None:
    user = get_user(message.chat.id)
    t = today()
    goal = get_goal(user, t)
    user["awaiting_goal"] = True
    save_data()
    now = f"Зараз ціль на {MONTHS_GEN[t.month - 1]}: <b>{fmt_num(goal)} сек</b>.\n" if goal else ""
    await message.answer(
        f"{now}🎯 Впиши свою ціль АТТ на {MONTHS_GEN[t.month - 1]} у секундах (напр. <code>219</code>) "
        "або хв:сек (<code>3:39</code>).\nЩоб скасувати - натисни будь-яку кнопку внизу.",
        reply_markup=main_keyboard(),
    )


def reminder_keyboard(current: int | None) -> InlineKeyboardMarkup:
    rows, row = [], []
    for h in range(8, 23):
        label = f"{h}:00" + (" ✓" if current == h else "")
        row.append(InlineKeyboardButton(text=label, callback_data=f"rem:{h}"))
        if len(row) == 5:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton(text="🔕 Вимкнути" + (" ✓" if current is None else ""), callback_data="rem:off")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@dp.message(Command("remind"))
@dp.message(F.text == BTN_REMIND)
async def btn_remind(message: Message) -> None:
    user = get_user(message.chat.id)
    cur = user.get("remind_hour")
    state = f"Зараз нагадування о <b>{cur}:00</b>." if cur is not None else "Зараз нагадування вимкнене."
    await message.answer(
        f"⏰ {state}\nОбери годину. Якщо до цього часу за сьогодні не буде жодного запису - я нагадаю.",
        reply_markup=reminder_keyboard(cur),
    )


@dp.callback_query(F.data.startswith("rem:"))
async def cb_remind(cb: CallbackQuery) -> None:
    user = get_user(cb.message.chat.id)
    val = cb.data.split(":", 1)[1]
    if val == "off":
        user.pop("remind_hour", None)
        text = "🔕 Нагадування вимкнене."
    else:
        user["remind_hour"] = int(val)
        if datetime.now(TZ).hour >= int(val):
            user["last_reminded"] = today().isoformat()  # сьогодні вже пізно, почнемо з завтра
        text = f"✅ Нагадаю о <b>{val}:00</b>, якщо за день ще не буде жодного запису."
    save_data()
    try:
        await cb.message.edit_text(text)
    except Exception:
        pass
    await cb.answer()


@dp.message(F.text)
async def handle_text(message: Message) -> None:
    text = message.text.strip()
    if text.startswith("/"):
        await message.answer("Не знаю такої команди 🤔 Натисни /start", reply_markup=main_keyboard())
        return

    user = get_user(message.chat.id)
    if user.pop("awaiting_goal", False):
        vals = parse_values(text)
        if not vals or len(vals) != 1 or not (30 <= vals[0] <= 1800):
            save_data()
            await message.answer(
                f"⚠️ Не схоже на ціль. Натисни «{BTN_GOAL}» ще раз і впиши одне число, напр. <code>219</code>.",
                reply_markup=main_keyboard(),
            )
            return
        t = today()
        user.setdefault("goals", {})[month_key(t)] = vals[0]
        save_data()
        await message.answer(
            f"🎯 Ціль на {MONTHS_GEN[t.month - 1]}: <b>{fmt_num(vals[0])} сек</b> ({fmt_mmss(vals[0])}).\n"
            + month_line(user, t),
            reply_markup=main_keyboard(),
        )
        return

    values = parse_values(text)
    if values is None:
        await message.answer(
            "⚠️ Це не схоже на тривалість розмови.\n"
            "Впиши число в секундах (<code>215</code>) або хв:сек (<code>3:35</code>).\n"
            "Для інших дій - кнопки внизу 👇",
            reply_markup=main_keyboard(),
        )
        return

    d = active_date(user)
    lst = user["days"].setdefault(d.isoformat(), [])
    old = avg(lst)
    lst.extend(values)
    save_data()
    new = avg(lst)

    if old is None:
        phrase = random.choice(PHRASES_FIRST)
    elif round(new, 2) < round(old, 2):
        phrase = random.choice(PHRASES_DOWN)
    elif round(new, 2) > round(old, 2):
        phrase = random.choice(PHRASES_UP)
    else:
        phrase = random.choice(PHRASES_SAME)

    await message.answer(f"{phrase}\n\n{day_summary(d, lst, user)}", reply_markup=main_keyboard())


@dp.message()
async def handle_other(message: Message) -> None:
    await message.answer("Я розумію лише числа і кнопки внизу 🙂", reply_markup=main_keyboard())


# --------------------------------------------------------------------------- #
#  Запуск (Render: health-сервер + polling з автоперезапуском)
# --------------------------------------------------------------------------- #

async def health(_request: web.Request) -> web.Response:
    return web.Response(text="ok")


async def start_web() -> None:
    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", "10000"))
    await web.TCPSite(runner, "0.0.0.0", port).start()
    log.info("Health-сервер на порту %s", port)


async def reminder_loop(bot: Bot) -> None:
    while True:
        try:
            now = datetime.now(TZ)
            t = now.date().isoformat()
            for chat_id, user in list(DATA.items()):
                h = user.get("remind_hour")
                if h is None or now.hour < h or user.get("last_reminded") == t:
                    continue
                user["last_reminded"] = t
                save_data()
                if user.get("days", {}).get(t):
                    continue
                try:
                    await bot.send_message(
                        int(chat_id),
                        "⏰ Ти сьогодні ще не вносив розмови.\nВпиши тривалість дзвінків - і я порахую твій АТТ 📞",
                        reply_markup=main_keyboard(),
                    )
                except Exception:
                    log.exception("Не вдалось надіслати нагадування %s", chat_id)
        except Exception:
            log.exception("Помилка в циклі нагадувань")
        await asyncio.sleep(30)


async def main() -> None:
    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise RuntimeError("Не задано BOT_TOKEN у змінних середовища")
    await start_web()
    bot = Bot(token=token, default=DefaultBotProperties(parse_mode="HTML"))
    asyncio.create_task(reminder_loop(bot))
    while True:
        try:
            await bot.delete_webhook(drop_pending_updates=False)
            await dp.start_polling(bot, handle_signals=False)
        except Exception:
            log.exception("Polling впав, перезапуск через 5 сек")
            await asyncio.sleep(5)


if __name__ == "__main__":
    asyncio.run(main())
