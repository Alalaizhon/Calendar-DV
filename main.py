import logging
import json
import os
from dotenv import load_dotenv
from datetime import datetime, timedelta
from typing import Dict, List
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes
import calendar
import uuid
import asyncio

load_dotenv()
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
if not TOKEN:
    raise ValueError("Не задан TELEGRAM_BOT_TOKEN")

# Настройка логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Имена файлов JSON
SHIFTS_FILE = os.environ.get('SHIFTS_FILE', 'shifts.json')
EVENTS_FILE = os.environ.get('EVENTS_FILE', 'events.json')
REMINDERS_FILE = os.environ.get('REMINDERS_FILE', 'reminders.json')

# Глобальные переменные
user_states = {}
event_states = {}


class SimpleShiftManager:
    @staticmethod
    def load_shifts():
        if not os.path.exists(SHIFTS_FILE):
            return {}
        try:
            with open(SHIFTS_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"Error loading shifts: {e}")
            return {}

    @staticmethod
    def save_shifts(shifts):
        try:
            with open(SHIFTS_FILE, 'w', encoding='utf-8') as f:
                json.dump(shifts, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"Error saving shifts: {e}")

    @staticmethod
    def add_shift(user_id: int, full_name: str, date: str, start: str, end: str):
        shifts = SimpleShiftManager.load_shifts()

        if date not in shifts:
            shifts[date] = []

        shifts[date] = [shift for shift in shifts[date] if shift.get('user_id') != user_id]

        shifts[date].append({
            'user_id': user_id,
            'full_name': full_name,
            'start': start,
            'end': end,
            'start_time': start,
            'end_time': end,
            'added_at': datetime.now().isoformat()
        })

        SimpleShiftManager.save_shifts(shifts)
        return True

    @staticmethod
    def get_shifts(date: str):
        shifts = SimpleShiftManager.load_shifts()
        return shifts.get(date, [])

    @staticmethod
    def get_user_shifts(user_id: int, limit: int = 10):
        shifts = SimpleShiftManager.load_shifts()
        user_shifts = []

        for date_str, date_shifts in shifts.items():
            for shift in date_shifts:
                if shift.get('user_id') == user_id:
                    shift_copy = shift.copy()
                    shift_copy['date'] = date_str
                    user_shifts.append(shift_copy)

        user_shifts.sort(key=lambda x: x['date'], reverse=True)
        return user_shifts[:limit]

    @staticmethod
    def delete_shift(user_id: int, date: str):
        shifts = SimpleShiftManager.load_shifts()

        if date in shifts:
            original_length = len(shifts[date])
            shifts[date] = [shift for shift in shifts[date] if shift.get('user_id') != user_id]

            if len(shifts[date]) < original_length:
                SimpleShiftManager.save_shifts(shifts)
                return True

        return False


class EventManager:
    @staticmethod
    def load_events():
        if not os.path.exists(EVENTS_FILE):
            return {}
        try:
            with open(EVENTS_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"Error loading events: {e}")
            return {}

    @staticmethod
    def save_events(events):
        try:
            with open(EVENTS_FILE, 'w', encoding='utf-8') as f:
                json.dump(events, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"Error saving events: {e}")

    @staticmethod
    def add_event(event_id: str, date: str, title: str, description: str = "", time: str = "", creator_id: int = None,
                  creator_name: str = ""):
        events = EventManager.load_events()

        if date not in events:
            events[date] = []

        events[date].append({
            'id': event_id,
            'title': title,
            'description': description,
            'time': time,
            'creator_id': creator_id,
            'creator_name': creator_name,
            'created_at': datetime.now().isoformat()
        })

        EventManager.save_events(events)
        return True

    @staticmethod
    def get_events(date: str):
        events = EventManager.load_events()
        return events.get(date, [])

    @staticmethod
    def get_event_by_id(event_id: str):
        events = EventManager.load_events()
        for date_str, date_events in events.items():
            for event in date_events:
                if event.get('id') == event_id:
                    event['date'] = date_str
                    return event
        return None

    @staticmethod
    def delete_event(event_id: str):
        events = EventManager.load_events()
        for date_str, date_events in events.items():
            for i, event in enumerate(date_events):
                if event.get('id') == event_id:
                    del events[date_str][i]

                    if not events[date_str]:
                        del events[date_str]

                    EventManager.save_events(events)
                    return True
        return False

    @staticmethod
    def get_upcoming_events(days: int = 7):
        events = EventManager.load_events()
        upcoming = []
        today = datetime.now()

        for i in range(days):
            date = (today + timedelta(days=i)).strftime("%Y-%m-%d")
            if date in events:
                for event in events[date]:
                    event_copy = event.copy()
                    event_copy['date'] = date
                    upcoming.append(event_copy)

        return sorted(upcoming, key=lambda x: x['date'])


class ReminderManager:
    @staticmethod
    def load_reminders():
        if not os.path.exists(REMINDERS_FILE):
            return {"sunday_reminder_users": [], "sent_event_reminders": {}}
        try:
            with open(REMINDERS_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"Error loading reminders: {e}")
            return {"sunday_reminder_users": [], "sent_event_reminders": {}}

    @staticmethod
    def save_reminders(reminders):
        try:
            with open(REMINDERS_FILE, 'w', encoding='utf-8') as f:
                json.dump(reminders, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"Error saving reminders: {e}")

    @staticmethod
    def add_user_to_sunday_reminder(user_id: int, chat_id: int):
        reminders = ReminderManager.load_reminders()

        for user in reminders.get("sunday_reminder_users", []):
            if user.get("user_id") == user_id:
                return False

        reminders.setdefault("sunday_reminder_users", []).append({
            "user_id": user_id,
            "chat_id": chat_id,
            "added_at": datetime.now().isoformat()
        })

        ReminderManager.save_reminders(reminders)
        return True

    @staticmethod
    def remove_user_from_sunday_reminder(user_id: int):
        reminders = ReminderManager.load_reminders()

        original_length = len(reminders.get("sunday_reminder_users", []))
        reminders["sunday_reminder_users"] = [
            user for user in reminders.get("sunday_reminder_users", [])
            if user.get("user_id") != user_id
        ]

        if len(reminders["sunday_reminder_users"]) < original_length:
            ReminderManager.save_reminders(reminders)
            return True

        return False

    @staticmethod
    def get_users_for_sunday_reminder():
        reminders = ReminderManager.load_reminders()
        return reminders.get("sunday_reminder_users", [])

    @staticmethod
    def mark_event_reminder_sent(event_id: str, date: str = None):
        reminders = ReminderManager.load_reminders()

        if date is None:
            date = datetime.now().strftime("%Y-%m-%d")

        reminders.setdefault("sent_event_reminders", {})[event_id] = date
        ReminderManager.save_reminders(reminders)
        return True

    @staticmethod
    def is_event_reminder_sent(event_id: str, date: str = None):
        reminders = ReminderManager.load_reminders()

        if date is None:
            date = datetime.now().strftime("%Y-%m-%d")

        sent_date = reminders.get("sent_event_reminders", {}).get(event_id)
        return sent_date == date


async def check_and_send_reminders(context: ContextTypes.DEFAULT_TYPE):
    now = datetime.now()

    # 🔔 Напоминания о событиях за 2 дня
    target_date = (now + timedelta(days=2)).strftime("%Y-%m-%d")
    events = EventManager.get_events(target_date)

    for event in events:
        event_id = event.get("id")

        if ReminderManager.is_event_reminder_sent(event_id):
            continue

        date_display = datetime.strptime(target_date, "%Y-%m-%d").strftime("%d.%m.%Y")
        time_display = f" в {event.get('time')}" if event.get("time") else ""

        text = (
            "🔔 **Напоминание о событии (через 2 дня)**\n\n"
            f"📅 **{date_display}{time_display}**\n"
            f"📝 **{event.get('title')}**\n"
            f"{f'📋 {event.get('description')}' if event.get('description') else ''}\n\n"
            f"👤 Организатор: {event.get('creator_name', 'Неизвестно')}"
        )

        for user in ReminderManager.get_users_for_sunday_reminder():
            try:
                await context.bot.send_message(
                    chat_id=user["chat_id"],
                    text=text,
                    parse_mode="Markdown"
                )
            except Exception as e:
                logger.error(e)

        ReminderManager.mark_event_reminder_sent(event_id)

    # 📅 Воскресное напоминание (10:00)
    if now.weekday() == 6 and now.hour == 10:
        for user in ReminderManager.get_users_for_sunday_reminder():
            try:
                await context.bot.send_message(
                    chat_id=user["chat_id"],
                    text=(
                        "📅 **Воскресное напоминание!**\n\n"
                        "Не забудьте заполнить календарь на следующую неделю 💙"
                    ),
                    parse_mode="Markdown"
                )
            except Exception as e:
                logger.error(e)

def generate_calendar(year=None, month=None):
    now = datetime.now()
    if year is None:
        year = now.year
    if month is None:
        month = now.month

    keyboard = []

    month_name = calendar.month_name[month]
    header = f"{month_name} {year}"
    keyboard.append([InlineKeyboardButton(header, callback_data="ignore")])

    days_of_week = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
    keyboard.append([
        InlineKeyboardButton(day, callback_data="ignore") for day in days_of_week
    ])

    cal = calendar.monthcalendar(year, month)
    for week in cal:
        week_buttons = []
        for day in week:
            if day == 0:
                week_buttons.append(InlineKeyboardButton(" ", callback_data="ignore"))
            else:
                date_str = f"{year}-{month:02d}-{day:02d}"
                week_buttons.append(
                    InlineKeyboardButton(str(day), callback_data=f"day_{date_str}")
                )
        keyboard.append(week_buttons)

    prev_year, prev_month = (year, month - 1) if month > 1 else (year - 1, 12)
    next_year, next_month = (year, month + 1) if month < 12 else (year + 1, 1)

    nav_buttons = [
        InlineKeyboardButton("◀️", callback_data=f"nav_{prev_year}_{prev_month}"),
        InlineKeyboardButton("Сегодня", callback_data=f"day_{now.strftime('%Y-%m-%d')}"),
        InlineKeyboardButton("▶️", callback_data=f"nav_{next_year}_{next_month}")
    ]
    keyboard.append(nav_buttons)

    keyboard.append([
        InlineKeyboardButton("📋 Мои смены", callback_data="my_shifts"),
        InlineKeyboardButton("👥 Сегодня", callback_data="today"),
        InlineKeyboardButton("📅 События", callback_data="show_events")
    ])

    keyboard.append([
        InlineKeyboardButton("➕ Событие", callback_data="add_event_menu"),
        InlineKeyboardButton("⚙️ Напоминания", callback_data="reminders_menu")
    ])

    return InlineKeyboardMarkup(keyboard)


def get_shift_times(shift):
    start = shift.get('start')
    end = shift.get('end')

    if not start:
        start = shift.get('start_time', '00:00')
    if not end:
        end = shift.get('end_time', '00:00')

    return start, end


def calculate_duration(start_time: str, end_time: str) -> str:
    try:
        start = datetime.strptime(start_time, "%H:%M")
        end = datetime.strptime(end_time, "%H:%M")

        if end < start:
            end = end + timedelta(days=1)

        duration = end - start
        hours = duration.seconds // 3600
        minutes = (duration.seconds % 3600) // 60

        if hours == 0:
            return f"{minutes} мин"
        elif minutes == 0:
            return f"{hours} ч"
        else:
            return f"{hours} ч {minutes} мин"
    except:
        return "—"


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    chat_id = update.effective_chat.id

    # Добавляем пользователя в список для воскресных напоминаний
    ReminderManager.add_user_to_sunday_reminder(user.id, chat_id)

    welcome_text = (
        "📅 **Рабочий календарь с событиями**\n\n"
        "👋 Привет! Я помогу вам управлять рабочим расписанием и событиями.\n\n"
        "🔸 **Новые возможности:**\n"
        "• Добавляйте события (планерки, встречи)\n"
        "• Получайте напоминания за 2 дня до события\n"
        "• Воскресные напоминания заполнить календарь\n\n"
        "🔸 **Как пользоваться:**\n"
        "1. Откройте календарь командой /calendar\n"
        "2. Нажмите на день\n"
        "3. Увидите смены и события на этот день\n"
        "4. Добавляйте смены и события через кнопки\n\n"
        "🔸 **Основные команды:**\n"
        "/calendar - 📅 Открыть календарь\n"
        "/myshifts - 📋 Показать мой график\n"
        "/events - 📅 Показать события\n"
        "/today - 👥 Кто работает сегодня\n"
        "/help - 📖 Показать справку"
    )

    await update.message.reply_text(welcome_text, parse_mode='Markdown')


async def show_calendar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    now = datetime.now()
    reply_markup = generate_calendar(now.year, now.month)

    text = "📅 **Календарь рабочих вайбов и событий**\n\nВыберите день:"

    if update.message:
        await update.message.reply_text(text, reply_markup=reply_markup, parse_mode='Markdown')
    else:
        query = update.callback_query
        try:
            await query.answer()
        except:
            pass
        await query.edit_message_text(text, reply_markup=reply_markup, parse_mode='Markdown')


async def calendar_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data

    try:
        await query.answer()
    except:
        pass

    if data.startswith("nav_"):
        _, year_str, month_str = data.split("_")
        year = int(year_str)
        month = int(month_str)
        reply_markup = generate_calendar(year, month)
        await query.edit_message_reply_markup(reply_markup=reply_markup)

    elif data.startswith("day_"):
        date_str = data.split("_")[1]
        await show_day_schedule(update, context, date_str)

    elif data == "my_shifts":
        await show_my_shifts_callback(update, context)

    elif data == "today":
        await show_today_callback(update, context)

    elif data == "back_to_calendar":
        await show_calendar(update, context)

    elif data == "show_events":
        await show_all_events_callback(update, context)

    elif data == "add_event_menu":
        await add_event_menu(update, context)

    elif data == "reminders_menu":
        await reminders_menu(update, context)

    elif data == "toggle_sunday_reminder":
        await toggle_sunday_reminder(update, context)


async def show_day_schedule(update: Update, context: ContextTypes.DEFAULT_TYPE, date_str: str):
    query = update.callback_query

    shifts = SimpleShiftManager.get_shifts(date_str)
    events = EventManager.get_events(date_str)

    try:
        date_obj = datetime.strptime(date_str, "%Y-%m-%d")
        date_display = date_obj.strftime("%d.%m.%Y (%A)")
    except:
        date_display = date_str

    text = f"📋 **{date_display}**\n\n"

    if events:
        text += "📅 **События:**\n"
        for i, event in enumerate(events, 1):
            event_time = f" в {event.get('time')}" if event.get('time') else ""
            text += f"{i}. {event.get('title')}{event_time}\n"
            if event.get('description'):
                text += f"   {event.get('description')}\n"
            text += f"   👤 Добавил: {event.get('creator_name', 'Неизвестно')}\n\n"
    else:
        text += "📭 Событий нет\n\n"

    if shifts:
        def get_start_time(shift):
            start, _ = get_shift_times(shift)
            return start

        sorted_shifts = sorted(shifts, key=lambda x: get_start_time(x))

        text += "👥 **В офисе:**\n"
        for i, shift in enumerate(sorted_shifts, 1):
            start_time, end_time = get_shift_times(shift)
            duration = calculate_duration(start_time, end_time)
            text += f"{i}. 👤 {shift.get('full_name', 'Неизвестно')}\n"
            text += f"   🕐 {start_time} - {end_time}\n"
            text += f"   ⏱ {duration}\n\n"
    else:
        text += "👥 В офисе никого\n\n"

    keyboard = [
        [
            InlineKeyboardButton("📅 Календарь", callback_data="back_to_calendar"),
            InlineKeyboardButton("➕ Тусуюсь в офисе", callback_data=f"add_{date_str}")
        ],
        [
            InlineKeyboardButton("➕ Добавить событие", callback_data=f"addevent_{date_str}")
        ]
    ]

    user_id = update.effective_user.id
    user_has_shift = any(shift.get('user_id') == user_id for shift in shifts)
    if user_has_shift:
        keyboard.append([InlineKeyboardButton("❌ Удалить мою смену", callback_data=f"delete_{date_str}")])

    user_events = [e for e in events if e.get('creator_id') == user_id]
    for event in user_events:
        keyboard.append([InlineKeyboardButton(f"❌ Удалить '{event.get('title')[:20]}...'",
                                              callback_data=f"delevent_{event.get('id')}")])

    reply_markup = InlineKeyboardMarkup(keyboard)

    await query.edit_message_text(text, reply_markup=reply_markup, parse_mode='Markdown')


async def add_event_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass

    keyboard = [
        [InlineKeyboardButton("📅 Выбрать дату из календаря", callback_data="back_to_calendar")],
        [InlineKeyboardButton("➕ Добавить на сегодня",
                              callback_data=f"addevent_{datetime.now().strftime('%Y-%m-%d')}")],
        [InlineKeyboardButton("➕ Добавить на завтра",
                              callback_data=f"addevent_{(datetime.now() + timedelta(days=1)).strftime('%Y-%m-%d')}")],
        [InlineKeyboardButton("◀️ Назад", callback_data="back_to_calendar")]
    ]

    reply_markup = InlineKeyboardMarkup(keyboard)

    await query.edit_message_text(
        "📅 **Добавление события**\n\n"
        "Выберите дату для события:",
        reply_markup=reply_markup,
        parse_mode='Markdown'
    )


async def start_add_event(update: Update, context: ContextTypes.DEFAULT_TYPE, date_str: str):
    user_id = update.effective_user.id
    query = update.callback_query

    event_states[user_id] = {
        'state': 'awaiting_event_title',
        'date': date_str
    }

    try:
        await query.answer()
    except:
        pass

    date_obj = datetime.strptime(date_str, "%Y-%m-%d")
    date_display = date_obj.strftime("%d.%m.%Y")

    await query.edit_message_text(
        f"📅 **Добавление события на {date_display}**\n\n"
        f"Введите название события:\n"
        f"Пример: 'Планерка', 'Встреча с клиентом', 'Обучение'\n\n"
        f"Чтобы отменить, введите /cancel",
        parse_mode='Markdown'
    )


async def handle_event_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text = update.message.text.strip()

    if text == '/cancel':
        if user_id in event_states:
            del event_states[user_id]
        await update.message.reply_text(
            "❌ Добавление события отменено.",
            parse_mode='Markdown'
        )
        return

    if user_id not in event_states:
        await handle_text(update, context)
        return

    state = event_states[user_id]

    if state['state'] == 'awaiting_event_title':
        state['title'] = text
        state['state'] = 'awaiting_event_description'

        await update.message.reply_text(
            f"✅ Название: {text}\n\n"
            f"Введите описание события (необязательно):\n"
            f"Пример: 'Обсуждение проекта X', 'Презентация нового функционала'\n\n"
            f"Или отправьте 'пропустить' чтобы оставить без описания.",
            parse_mode='Markdown'
        )

    elif state['state'] == 'awaiting_event_description':
        if text.lower() != 'пропустить':
            state['description'] = text
        else:
            state['description'] = ""

        state['state'] = 'awaiting_event_time'

        await update.message.reply_text(
            f"Введите время события (необязательно, формат ЧЧ:ММ):\n"
            f"Пример: 14:00, 10:30\n\n"
            f"Или отправьте 'пропустить' чтобы не указывать время.",
            parse_mode='Markdown'
        )

    elif state['state'] == 'awaiting_event_time':
        if text.lower() != 'пропустить':
            if not (len(text) == 5 and text[2] == ':' and text[:2].isdigit() and text[3:].isdigit()):
                await update.message.reply_text(
                    "❌ Неверный формат времени!\n\n"
                    "Введите время в формате ЧЧ:ММ:\n"
                    "Пример: 14:00 или 10:30\n"
                    "Или отправьте 'пропустить' чтобы не указывать время.",
                    parse_mode='Markdown'
                )
                return

            try:
                hours, minutes = map(int, text.split(':'))
                if not (0 <= hours < 24 and 0 <= minutes < 60):
                    raise ValueError

                state['time'] = f"{hours:02d}:{minutes:02d}"
            except:
                await update.message.reply_text(
                    "❌ Неверное время!\n\n"
                    "Часы: 0-23, минуты: 0-59\n"
                    "Пример: 14:00 или 10:30",
                    parse_mode='Markdown'
                )
                return
        else:
            state['time'] = ""

        event_id = str(uuid.uuid4())[:8]
        date_str = state['date']
        title = state['title']
        description = state.get('description', "")
        time = state.get('time', "")

        user = update.effective_user
        creator_id = user.id
        creator_name = user.full_name

        success = EventManager.add_event(event_id, date_str, title, description, time, creator_id, creator_name)

        if success:
            date_obj = datetime.strptime(date_str, "%Y-%m-%d")
            date_display = date_obj.strftime("%d.%m.%Y")

            time_display = f" в {time}" if time else ""

            await update.message.reply_text(
                f"✅ **Событие добавлено!**\n\n"
                f"📅 {date_display}{time_display}\n"
                f"📝 **{title}**\n"
                f"{f'📋 {description}' if description else ''}\n\n"
                f"Напоминание будет отправлено за 2 дня до события.",
                parse_mode='Markdown'
            )
        else:
            await update.message.reply_text(
                "❌ Ошибка при добавлении события!",
                parse_mode='Markdown'
            )

        del event_states[user_id]


async def show_all_events(update: Update, context: ContextTypes.DEFAULT_TYPE):
    events = EventManager.get_upcoming_events(30)

    if not events:
        await update.message.reply_text(
            "📭 **На ближайшие 30 дней событий не запланировано.**\n\n"
            "Добавьте первое событие через календарь (/calendar).",
            parse_mode='Markdown'
        )
        return

    text = "📅 **Ближайшие события:**\n\n"

    events_by_date = {}
    for event in events:
        date = event['date']
        if date not in events_by_date:
            events_by_date[date] = []
        events_by_date[date].append(event)

    sorted_dates = sorted(events_by_date.keys())

    for date_str in sorted_dates:
        date_obj = datetime.strptime(date_str, "%Y-%m-%d")
        date_display = date_obj.strftime("%d.%m.%Y (%A)")

        text += f"**{date_display}**\n"

        for event in events_by_date[date_str]:
            time_display = f"🕐 {event.get('time')} - " if event.get('time') else ""
            text += f"• {time_display}**{event.get('title')}**\n"
            if event.get('description'):
                text += f"  {event.get('description')}\n"
            text += f"  👤 {event.get('creator_name', 'Неизвестно')}\n\n"

    keyboard = [
        [InlineKeyboardButton("📅 Календарь", callback_data="back_to_calendar"),
         InlineKeyboardButton("➕ Добавить событие", callback_data="add_event_menu")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.message.reply_text(text, reply_markup=reply_markup, parse_mode='Markdown')


async def show_all_events_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass

    events = EventManager.get_upcoming_events(30)

    if not events:
        await query.edit_message_text(
            "📭 **На ближайшие 30 дней событий не запланировано.**",
            parse_mode='Markdown'
        )
    else:
        text = "📅 **Ближайшие события:**\n\n"

        events_by_date = {}
        for event in events:
            date = event['date']
            if date not in events_by_date:
                events_by_date[date] = []
            events_by_date[date].append(event)

        sorted_dates = sorted(events_by_date.keys())

        for date_str in sorted_dates:
            date_obj = datetime.strptime(date_str, "%Y-%m-%d")
            date_display = date_obj.strftime("%d.%m.%Y (%A)")

            text += f"**{date_display}**\n"

            for event in events_by_date[date_str]:
                time_display = f"🕐 {event.get('time')} - " if event.get('time') else ""
                text += f"• {time_display}**{event.get('title')}**\n"
                if event.get('description'):
                    text += f"  {event.get('description')}\n"
                text += f"  👤 {event.get('creator_name', 'Неизвестно')}\n\n"

    keyboard = [
        [InlineKeyboardButton("📅 Календарь", callback_data="back_to_calendar"),
         InlineKeyboardButton("➕ Добавить событие", callback_data="add_event_menu")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await query.edit_message_text(text, reply_markup=reply_markup, parse_mode='Markdown')


async def delete_event_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query

    event_id = query.data.split("_")[1]
    event = EventManager.get_event_by_id(event_id)

    try:
        await query.answer()
    except:
        pass

    if not event:
        await query.edit_message_text(
            "❌ Событие не найдено!",
            parse_mode='Markdown'
        )
        return

    user_id = update.effective_user.id
    if event.get('creator_id') != user_id:
        await query.edit_message_text(
            "❌ Вы можете удалять только свои события!",
            parse_mode='Markdown'
        )
        return

    success = EventManager.delete_event(event_id)

    if success:
        date_str = event.get('date')
        date_obj = datetime.strptime(date_str, "%Y-%m-%d")
        date_display = date_obj.strftime("%d.%m.%Y")

        await query.edit_message_text(
            f"✅ **Событие '{event.get('title')}' на {date_display} удалено!**",
            parse_mode='Markdown'
        )
    else:
        await query.edit_message_text(
            "❌ Ошибка при удалении события!",
            parse_mode='Markdown'
        )


async def reminders_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id

    try:
        await query.answer()
    except:
        pass

    users = ReminderManager.get_users_for_sunday_reminder()
    has_reminder = any(user.get("user_id") == user_id for user in users)

    status = "✅ Включены" if has_reminder else "❌ Выключены"

    text = (
        "⚙️ **Управление напоминаниями**\n\n"
        f"**Воскресные напоминания:** {status}\n"
        "Каждое воскресенье в 10:00 бот напомнит заполнить календарь.\n\n"
        "**Напоминания о событиях:** ✅ Автоматически\n"
        "Отправляются за 2 дня до каждого события."
    )

    keyboard = [
        [InlineKeyboardButton("🔔 Вкл/Выкл воскресные", callback_data="toggle_sunday_reminder")],
        [InlineKeyboardButton("📅 Календарь", callback_data="back_to_calendar")]
    ]

    reply_markup = InlineKeyboardMarkup(keyboard)

    await query.edit_message_text(text, reply_markup=reply_markup, parse_mode='Markdown')


async def toggle_sunday_reminder(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    chat_id = update.effective_chat.id

    try:
        await query.answer()
    except:
        pass

    users = ReminderManager.get_users_for_sunday_reminder()
    has_reminder = any(user.get("user_id") == user_id for user in users)

    if has_reminder:
        success = ReminderManager.remove_user_from_sunday_reminder(user_id)
        status = "❌ Воскресные напоминания выключены"
    else:
        success = ReminderManager.add_user_to_sunday_reminder(user_id, chat_id)
        status = "✅ Воскресные напоминания включены"

    if success:
        await reminders_menu(update, context)
    else:
        await query.edit_message_text(
            "❌ Ошибка при изменении настроек напоминаний!",
            parse_mode='Markdown'
        )


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text = update.message.text.strip().lower()

    if text == '/cancel':
        if user_id in user_states:
            del user_states[user_id]
        if user_id in event_states:
            del event_states[user_id]
        await update.message.reply_text(
            "❌ Добавление отменено.\n"
            "Используйте /calendar чтобы открыть календарь.",
            parse_mode='Markdown'
        )
        return

    if user_id in event_states:
        await handle_event_text(update, context)
        return

    if user_id in user_states:
        state = user_states[user_id]

        if state['state'] == 'awaiting_date':
            if text == 'сегодня':
                date_obj = datetime.now()
            else:
                date_formats = ["%d.%m.%Y", "%d-%m-%Y", "%Y-%m-%d", "%d.%m.%y"]
                date_obj = None

                for fmt in date_formats:
                    try:
                        date_obj = datetime.strptime(text, fmt)
                        break
                    except ValueError:
                        continue

            if not date_obj:
                await update.message.reply_text(
                    "❌ Неверный формат даты!\n\n"
                    "Введите дату в формате ДД.ММ.ГГГГ:\n"
                    "Пример: 15.12.2023",
                    parse_mode='Markdown'
                )
                return

            state['state'] = 'awaiting_start'
            state['date'] = date_obj.strftime("%Y-%m-%d")

            await update.message.reply_text(
                f"✅ Дата: {date_obj.strftime('%d.%m.%Y')}\n\n"
                f"Теперь введите время начала работы (ЧЧ:ММ):\n"
                f"Пример: 09:00",
                parse_mode='Markdown'
            )

        elif state['state'] == 'awaiting_start':
            if not (len(text) == 5 and text[2] == ':' and text[:2].isdigit() and text[3:].isdigit()):
                await update.message.reply_text(
                    "❌ Неверный формат времени!\n\n"
                    "Введите время в формате ЧЧ:ММ:\n"
                    "Пример: 09:00 или 13:30",
                    parse_mode='Markdown'
                )
                return

            try:
                hours, minutes = map(int, text.split(':'))
                if not (0 <= hours < 24 and 0 <= minutes < 60):
                    raise ValueError

                state['state'] = 'awaiting_end'
                state['start_time'] = f"{hours:02d}:{minutes:02d}"

                await update.message.reply_text(
                    f"✅ Начало: {state['start_time']}\n\n"
                    f"Теперь введите время окончания работы (ЧЧ:ММ):\n"
                    f"Пример: 18:00",
                    parse_mode='Markdown'
                )
            except:
                await update.message.reply_text(
                    "❌ Неверное время!\n\n"
                    "Часы: 0-23, минуты: 0-59\n"
                    "Пример: 09:00 или 13:30",
                    parse_mode='Markdown'
                )

        elif state['state'] == 'awaiting_end':
            if not (len(text) == 5 and text[2] == ':' and text[:2].isdigit() and text[3:].isdigit()):
                await update.message.reply_text(
                    "❌ Неверный формат времени!\n"
                    "Введите время в формате ЧЧ:ММ",
                    parse_mode='Markdown'
                )
                return

            try:
                hours, minutes = map(int, text.split(':'))
                if not (0 <= hours < 24 and 0 <= minutes < 60):
                    raise ValueError

                end_time = f"{hours:02d}:{minutes:02d}"
                start_time = state['start_time']
                date_str = state['date']

                start_dt = datetime.strptime(start_time, "%H:%M")
                end_dt = datetime.strptime(end_time, "%H:%M")

                if end_dt <= start_dt:
                    end_dt += timedelta(days=1)
                    end_time = end_dt.strftime("%H:%M")

                user = update.effective_user
                success = SimpleShiftManager.add_shift(user.id, user.full_name, date_str, start_time, end_time)

                if success:
                    duration = calculate_duration(start_time, end_time)

                    date_obj = datetime.strptime(date_str, "%Y-%m-%d")
                    date_display = date_obj.strftime("%d.%m.%Y")

                    await update.message.reply_text(
                        f"✅ **Услышал тебя родной/ая!**\n\n"
                        f"📅 Дата: {date_display}\n"
                        f"🕐 Время: {start_time} - {end_time}\n"
                        f"⏱ Продолжительность: {duration}\n\n"
                        f"Используйте /calendar чтобы посмотреть расписание.",
                        parse_mode='Markdown'
                    )
                else:
                    await update.message.reply_text(
                        "❌ Ошибка при добавлении смены!\n"
                        "Пожалуйста, попробуйте снова.",
                        parse_mode='Markdown'
                    )

                del user_states[user_id]

            except:
                await update.message.reply_text(
                    "❌ Неверное время!\n"
                    "Пожалуйста, введите корректное время.",
                    parse_mode='Markdown'
                )
    else:
        await update.message.reply_text(
            "Я не понимаю эту команду.\n"
            "Используйте /help чтобы увидеть список доступных команд."
        )


async def add_shift_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    user_states[user_id] = {
        'state': 'awaiting_date'
    }

    await update.message.reply_text(
        "📅 **Добавление меня в график**\n\n"
        "Введите дату смены в формате ДД.ММ.ГГГГ:\n"
        "Пример: 15.12.2023\n\n"
        "Или отправьте 'сегодня' для сегодняшней даты.\n"
        "Чтобы отменить, введите /cancel",
        parse_mode='Markdown'
    )


async def show_my_shifts(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    shifts = SimpleShiftManager.get_user_shifts(user_id, limit=15)

    if not shifts:
        await update.message.reply_text(
            "📭 **У вас пока нет запланированных приколов.**\n\n"
            "Добавьте свою первую приколюшку через календарь (/calendar).",
            parse_mode='Markdown'
        )
        return

    text = "📋 **Ваши смены:**\n\n"

    for i, shift in enumerate(shifts, 1):
        try:
            date_obj = datetime.strptime(shift['date'], "%Y-%m-%d")
            date_display = date_obj.strftime("%d.%m.%Y")
        except:
            date_display = shift.get('date', 'Неизвестно')

        start_time, end_time = get_shift_times(shift)
        duration = calculate_duration(start_time, end_time)

        text += f"**{i}. {date_display}**\n"
        text += f"   🕐 {start_time} - {end_time}\n"
        text += f"   ⏱ {duration}\n\n"

    keyboard = [
        [InlineKeyboardButton("📅 Вернуться в календарь", callback_data="back_to_calendar")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.message.reply_text(text, reply_markup=reply_markup, parse_mode='Markdown')


async def show_my_shifts_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass

    user_id = update.effective_user.id
    shifts = SimpleShiftManager.get_user_shifts(user_id, limit=15)

    if not shifts:
        await query.edit_message_text(
            "📭 **У вас пока нет запланированных вайбиков.**\n\n"
            "Добавьте свою первую приколюшку через календарь.",
            parse_mode='Markdown'
        )
    else:
        text = "📋 **Ваши смены:**\n\n"

        for i, shift in enumerate(shifts, 1):
            try:
                date_obj = datetime.strptime(shift['date'], "%Y-%m-%d")
                date_display = date_obj.strftime("%d.%m.%Y")
            except:
                date_display = shift.get('date', 'Неизвестно')

            start_time, end_time = get_shift_times(shift)
            duration = calculate_duration(start_time, end_time)

            text += f"**{i}. {date_display}**\n"
            text += f"   🕐 {start_time} - {end_time}\n"
            text += f"   ⏱ {duration}\n\n"

    keyboard = [
        [InlineKeyboardButton("📅 Вернуться в календарь", callback_data="back_to_calendar")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await query.edit_message_text(text, reply_markup=reply_markup, parse_mode='Markdown')


async def show_today(update: Update, context: ContextTypes.DEFAULT_TYPE):
    today = datetime.now().strftime("%Y-%m-%d")
    shifts = SimpleShiftManager.get_shifts(today)
    events = EventManager.get_events(today)

    date_display = datetime.now().strftime("%d.%m.%Y (%A)")

    text = f"📋 **{date_display}**\n\n"

    if events:
        text += "📅 **События сегодня:**\n"
        for i, event in enumerate(events, 1):
            event_time = f" в {event.get('time')}" if event.get('time') else ""
            text += f"{i}. {event.get('title')}{event_time}\n"
            if event.get('description'):
                text += f"   {event.get('description')}\n"
            text += f"   👤 {event.get('creator_name', 'Неизвестно')}\n\n"
    else:
        text += "📭 Событий нет\n\n"

    if shifts:
        def get_start_time(shift):
            start, _ = get_shift_times(shift)
            return start

        sorted_shifts = sorted(shifts, key=lambda x: get_start_time(x))

        text += "👥 **Работают сегодня:**\n"
        for i, shift in enumerate(sorted_shifts, 1):
            start_time, end_time = get_shift_times(shift)
            duration = calculate_duration(start_time, end_time)
            text += f"{i}. 👤 {shift.get('full_name', 'Неизвестно')}\n"
            text += f"   🕐 {start_time} - {end_time}\n"
            text += f"   ⏱ {duration}\n\n"
    else:
        text += "👥 Сегодня никто не работает.\n\n"

    keyboard = [
        [
            InlineKeyboardButton("📅 Календарь", callback_data="back_to_calendar"),
            InlineKeyboardButton("➕ Тусуюсь в офисе", callback_data=f"add_{today}")
        ],
        [
            InlineKeyboardButton("➕ Добавить событие", callback_data=f"addevent_{today}")
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.message.reply_text(text, reply_markup=reply_markup, parse_mode='Markdown')


async def show_today_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass

    today = datetime.now().strftime("%Y-%m-%d")
    shifts = SimpleShiftManager.get_shifts(today)
    events = EventManager.get_events(today)

    date_display = datetime.now().strftime("%d.%m.%Y (%A)")

    text = f"📋 **{date_display}**\n\n"

    if events:
        text += "📅 **События сегодня:**\n"
        for i, event in enumerate(events, 1):
            event_time = f" в {event.get('time')}" if event.get('time') else ""
            text += f"{i}. {event.get('title')}{event_time}\n"
            if event.get('description'):
                text += f"   {event.get('description')}\n"
            text += f"   👤 {event.get('creator_name', 'Неизвестно')}\n\n"
    else:
        text += "📭 Событий нет\n\n"

    if shifts:
        def get_start_time(shift):
            start, _ = get_shift_times(shift)
            return start

        sorted_shifts = sorted(shifts, key=lambda x: get_start_time(x))

        text += "👥 **Работают сегодня:**\n"
        for i, shift in enumerate(sorted_shifts, 1):
            start_time, end_time = get_shift_times(shift)
            duration = calculate_duration(start_time, end_time)
            text += f"{i}. 👤 {shift.get('full_name', 'Неизвестно')}\n"
            text += f"   🕐 {start_time} - {end_time}\n"
            text += f"   ⏱ {duration}\n\n"
    else:
        text += "👥 Сегодня никто не работает.\n\n"

    keyboard = [
        [
            InlineKeyboardButton("📅 Календарь", callback_data="back_to_calendar"),
            InlineKeyboardButton("➕ Тусуюсь в офисе", callback_data=f"add_{today}")
        ],
        [
            InlineKeyboardButton("➕ Добавить событие", callback_data=f"addevent_{today}")
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await query.edit_message_text(text, reply_markup=reply_markup, parse_mode='Markdown')


async def delete_shift_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query

    date_str = query.data.split("_")[1]
    user_id = update.effective_user.id

    try:
        await query.answer()
    except:
        pass

    success = SimpleShiftManager.delete_shift(user_id, date_str)

    if success:
        date_obj = datetime.strptime(date_str, "%Y-%m-%d")
        date_display = date_obj.strftime("%d.%m.%Y")

        await query.edit_message_text(
            f"✅ **Смена на {date_display} успешно удалена!**\n\n"
            f"Используйте /calendar чтобы вернуться в календарь.",
            parse_mode='Markdown'
        )
    else:
        await query.edit_message_text(
            "❌ **Ошибка при удаления приколюшки!**\n"
            "Возможно, у вас нет вайбика на эту дату.",
            parse_mode='Markdown'
        )


async def add_shift_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    date_str = query.data.split("_")[1]

    user_id = update.effective_user.id
    user_states[user_id] = {
        'state': 'awaiting_start',
        'date': date_str
    }

    try:
        await query.answer()
    except:
        pass

    date_obj = datetime.strptime(date_str, "%Y-%m-%d")
    date_display = date_obj.strftime("%d.%m.%Y")

    await query.edit_message_text(
        f"📅 **Добавление точки присутствия на {date_display}**\n\n"
        f"Введите время начала работы (формат ЧЧ:ММ):\n"
        f"Пример: 09:00 или 13:30\n\n"
        f"Чтобы отменить, введите /cancel",
        parse_mode='Markdown'
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📋 **Доступные команды:**\n\n"
        "/start - Начало работы\n"
        "/calendar - 📅 Открыть календарь\n"
        "/myshifts - 📋 Показать мои смены\n"
        "/events - 📅 Показать все события\n"
        "/today - 👥 Кто работает сегодня\n"
        "/addshift - ➕ Тусуюсь в офисе (через команду)\n"
        "/help - 📖 Показать справку\n\n"
        "📊 **Как пользоваться событиями:**\n"
        "1. В календаре нажмите '➕ Событие'\n"
        "2. Выберите дату или нажмите на день в календаре\n"
        "3. Введите название, описание и время события\n"
        "4. Получайте автоматические напоминания\n\n"
        "🔔 **Напоминания:**\n"
        "• За 2 дня до каждого события\n"
        "• Каждое воскресенье в 10:00 - напоминание заполнить календарь\n"
        "• Управление в меню '⚙️ Напоминания'\n\n"
        "🔄 **Во время добавления:**\n"
        "• Используйте /cancel для отмены",
        parse_mode='Markdown'
    )


def main():
    application = Application.builder().token(TOKEN).build()

    # ─── Команды ─────────────────────────────
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("calendar", show_calendar))
    application.add_handler(CommandHandler("myshifts", show_my_shifts))
    application.add_handler(CommandHandler("events", show_all_events))
    application.add_handler(CommandHandler("today", show_today))
    application.add_handler(CommandHandler("addshift", add_shift_command))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("cancel", handle_text))

    # ─── Callback ─────────────────────────────
    application.add_handler(CallbackQueryHandler(calendar_handler,
                                                 pattern="^(nav_|day_|my_shifts|today|back_to_calendar|show_events|add_event_menu|reminders_menu|toggle_sunday_reminder)"
                                                 ))
    application.add_handler(CallbackQueryHandler(add_shift_callback, pattern="^add_"))
    application.add_handler(CallbackQueryHandler(delete_shift_callback, pattern="^delete_"))
    application.add_handler(CallbackQueryHandler(start_add_event, pattern="^addevent_"))
    application.add_handler(CallbackQueryHandler(delete_event_callback, pattern="^delevent_"))

    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    # ─── 🔔 JobQueue (ВАЖНО) ───────────────────
    application.job_queue.run_repeating(
        check_and_send_reminders,
        interval=60,  # раз в минуту
        first=10  # старт через 10 сек
    )

    application.run_polling()

if __name__ == '__main__':
    main()