import logging
import json
import os
from dotenv import load_dotenv
from datetime import datetime, timedelta
from typing import Dict, List
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes
import calendar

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

# Глобальная переменная для хранения состояния добавления смены
user_states = {}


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

        # Удаляем старую смену пользователя на эту дату (если есть)
        shifts[date] = [shift for shift in shifts[date] if shift.get('user_id') != user_id]

        # Добавляем новую смену (сохраняем в двух форматах для совместимости)
        shifts[date].append({
            'user_id': user_id,
            'full_name': full_name,
            'start': start,
            'end': end,
            'start_time': start,  # для совместимости со старым кодом
            'end_time': end,  # для совместимости со старым кодом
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

        # Сортируем по дате (новые первыми)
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


def generate_calendar(year=None, month=None):
    """Генерирует календарь для указанного месяца"""
    now = datetime.now()
    if year is None:
        year = now.year
    if month is None:
        month = now.month

    keyboard = []

    # Заголовок с месяцем и годом
    month_name = calendar.month_name[month]
    header = f"{month_name} {year}"
    keyboard.append([InlineKeyboardButton(header, callback_data="ignore")])

    # Дни недели
    days_of_week = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
    keyboard.append([
        InlineKeyboardButton(day, callback_data="ignore") for day in days_of_week
    ])

    # Генерация дней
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

    # Кнопки навигации
    prev_year, prev_month = (year, month - 1) if month > 1 else (year - 1, 12)
    next_year, next_month = (year, month + 1) if month < 12 else (year + 1, 1)

    nav_buttons = [
        InlineKeyboardButton("◀️", callback_data=f"nav_{prev_year}_{prev_month}"),
        InlineKeyboardButton("Сегодня", callback_data=f"day_{now.strftime('%Y-%m-%d')}"),
        InlineKeyboardButton("▶️", callback_data=f"nav_{next_year}_{next_month}")
    ]
    keyboard.append(nav_buttons)

    # Дополнительные кнопки
    keyboard.append([
        InlineKeyboardButton("📋 Мои смены", callback_data="my_shifts"),
        InlineKeyboardButton("👥 Сегодня", callback_data="today")
    ])

    return InlineKeyboardMarkup(keyboard)


def get_shift_times(shift):
    """Получает время начала и окончания смены из разных форматов"""
    # Пробуем получить в новом формате
    start = shift.get('start')
    end = shift.get('end')

    # Если нет, пробуем старый формат
    if not start:
        start = shift.get('start_time', '00:00')
    if not end:
        end = shift.get('end_time', '00:00')

    return start, end


def calculate_duration(start_time: str, end_time: str) -> str:
    """Рассчитывает продолжительность смены"""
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
    """Обработчик команды /start"""
    user = update.effective_user

    welcome_text = (
        "📅 **Рабочий календарь**\n\n"
        "👋 Привет! Я помогу вам управлять рабочим расписанием.\n\n"
        "🔸 **Как пользоваться:**\n"
        "1. Откройте календарь командой /calendar\n"
        "2. Нажмите на день\n"
        "3. Увидите, кто работает в этот день\n"
        "4. Нажмите '➕ Тусуюсь в офисе' и введите время\n\n"
        "🔸 **Основные команды:**\n"
        "/calendar - 📅 Открыть календарь\n"
        "/myshifts - 📋 Показать мой график\n"
        "/today - 👥 Кто работает сегодня\n"
        "/help - 📖 Показать справку"
    )

    await update.message.reply_text(welcome_text, parse_mode='Markdown')


async def show_calendar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Показывает календарь"""
    now = datetime.now()
    reply_markup = generate_calendar(now.year, now.month)

    text = "📅 **Календарь рабочих вайбов**\n\nВыберите день:"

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
    """Обработчик нажатий на календарь"""
    query = update.callback_query
    data = query.data

    try:
        await query.answer()
    except:
        pass

    if data.startswith("nav_"):
        # Навигация по месяцам
        _, year_str, month_str = data.split("_")
        year = int(year_str)
        month = int(month_str)
        reply_markup = generate_calendar(year, month)
        await query.edit_message_reply_markup(reply_markup=reply_markup)

    elif data.startswith("day_"):
        # Выбор дня
        date_str = data.split("_")[1]
        await show_day_schedule(update, context, date_str)

    elif data == "my_shifts":
        await show_my_shifts_callback(update, context)

    elif data == "today":
        await show_today_callback(update, context)

    elif data == "back_to_calendar":
        await show_calendar(update, context)


async def show_day_schedule(update: Update, context: ContextTypes.DEFAULT_TYPE, date_str: str):
    """Показывает расписание на выбранный день"""
    query = update.callback_query

    shifts = SimpleShiftManager.get_shifts(date_str)

    # Форматируем дату
    try:
        date_obj = datetime.strptime(date_str, "%Y-%m-%d")
        date_display = date_obj.strftime("%d.%m.%Y (%A)")
    except:
        date_display = date_str

    # Форматируем текст с расписанием
    if shifts:
        # Сортируем смены по времени начала
        def get_start_time(shift):
            start, _ = get_shift_times(shift)
            return start

        sorted_shifts = sorted(shifts, key=lambda x: get_start_time(x))

        text = f"📋 **Расписание на {date_display}**\n\n"
        for i, shift in enumerate(sorted_shifts, 1):
            start_time, end_time = get_shift_times(shift)
            duration = calculate_duration(start_time, end_time)
            text += f"{i}. 👤 {shift.get('full_name', 'Неизвестно')}\n"
            text += f"   🕐 {start_time} - {end_time}\n"
            text += f"   ⏱ {duration}\n\n"
    else:
        text = f"📋 **{date_display}**\n\nНа этот день точки присутствия не запланированы."

    # Кнопки действий
    keyboard = [
        [
            InlineKeyboardButton("📅 Календарь", callback_data="back_to_calendar"),
            InlineKeyboardButton("➕ Тусуюсь в офисе", callback_data=f"add_{date_str}")
        ]
    ]

    # Кнопка удаления смены, если у пользователя есть смена на этот день
    user_id = update.effective_user.id
    user_has_shift = any(shift.get('user_id') == user_id for shift in shifts)
    if user_has_shift:
        keyboard.append([InlineKeyboardButton("❌ Удалить мою смену", callback_data=f"delete_{date_str}")])

    reply_markup = InlineKeyboardMarkup(keyboard)

    await query.edit_message_text(text, reply_markup=reply_markup, parse_mode='Markdown')


async def start_add_shift(update: Update, context: ContextTypes.DEFAULT_TYPE, date_str: str):
    """Начинает процесс добавления смены"""
    user_id = update.effective_user.id
    query = update.callback_query

    # Устанавливаем состояние пользователя
    user_states[user_id] = {
        'state': 'awaiting_start',
        'date': date_str
    }

    try:
        await query.answer()
    except:
        pass

    await query.edit_message_text(
        f"📅 **Добавление точки присутствия на {date_str}**\n\n"
        f"Введите время начала работы (формат ЧЧ:ММ):\n"
        f"Пример: 09:00 или 13:30\n\n"
        f"Чтобы отменить, введите /cancel",
        parse_mode='Markdown'
    )


async def add_shift_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /addshift"""
    user_id = update.effective_user.id

    # Устанавливаем состояние пользователя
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


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик текстовых сообщений"""
    user_id = update.effective_user.id
    text = update.message.text.strip().lower()

    # Проверяем команду /cancel
    if text == '/cancel':
        if user_id in user_states:
            del user_states[user_id]
        await update.message.reply_text(
            "❌ Добавление вайбика отменено.\n"
            "Используйте /calendar чтобы открыть календарь.",
            parse_mode='Markdown'
        )
        return

    # Проверяем состояние пользователя
    if user_id not in user_states:
        await update.message.reply_text(
            "Я не понимаю эту команду.\n"
            "Используйте /help чтобы увидеть список доступных команд."
        )
        return

    state = user_states[user_id]

    if state['state'] == 'awaiting_date':
        # Обработка ввода даты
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
        # Обработка ввода времени начала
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
        # Обработка ввода времени окончания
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

            # Проверяем, что конец позже начала
            start_dt = datetime.strptime(start_time, "%H:%M")
            end_dt = datetime.strptime(end_time, "%H:%M")

            if end_dt <= start_dt:
                end_dt += timedelta(days=1)
                end_time = end_dt.strftime("%H:%M")

            # Сохраняем смену
            user = update.effective_user
            success = SimpleShiftManager.add_shift(user.id, user.full_name, date_str, start_time, end_time)

            if success:
                duration = calculate_duration(start_time, end_time)

                # Форматируем дату для отображения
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

            # Очищаем состояние
            del user_states[user_id]

        except:
            await update.message.reply_text(
                "❌ Неверное время!\n"
                "Пожалуйста, введите корректное время.",
                parse_mode='Markdown'
            )


async def show_my_shifts(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /myshifts"""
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
    """Показывает смены пользователя через callback"""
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
    """Обработчик команды /today"""
    today = datetime.now().strftime("%Y-%m-%d")
    shifts = SimpleShiftManager.get_shifts(today)

    # Форматируем дату
    date_display = datetime.now().strftime("%d.%m.%Y (%A)")

    if shifts:
        # Сортируем смены по времени начала
        def get_start_time(shift):
            start, _ = get_shift_times(shift)
            return start

        sorted_shifts = sorted(shifts, key=lambda x: get_start_time(x))

        text = f"👥 **Кто работает сегодня ({date_display}):**\n\n"
        for i, shift in enumerate(sorted_shifts, 1):
            start_time, end_time = get_shift_times(shift)
            duration = calculate_duration(start_time, end_time)
            text += f"{i}. 👤 {shift.get('full_name', 'Неизвестно')}\n"
            text += f"   🕐 {start_time} - {end_time}\n"
            text += f"   ⏱ {duration}\n\n"
    else:
        text = f"📭 **Сегодня ({date_display}) никто не работает.**"

    keyboard = [
        [
            InlineKeyboardButton("📅 Календарь", callback_data="back_to_calendar"),
            InlineKeyboardButton("➕ Тусуюсь в офисе", callback_data=f"add_{today}")
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.message.reply_text(text, reply_markup=reply_markup, parse_mode='Markdown')


async def show_today_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Показывает сегодняшние смены через callback"""
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass

    today = datetime.now().strftime("%Y-%m-%d")
    shifts = SimpleShiftManager.get_shifts(today)

    # Форматируем дату
    date_display = datetime.now().strftime("%d.%m.%Y (%A)")

    if shifts:
        # Сортируем смены по времени начала
        def get_start_time(shift):
            start, _ = get_shift_times(shift)
            return start

        sorted_shifts = sorted(shifts, key=lambda x: get_start_time(x))

        text = f"👥 **Кто работает сегодня ({date_display}):**\n\n"
        for i, shift in enumerate(sorted_shifts, 1):
            start_time, end_time = get_shift_times(shift)
            duration = calculate_duration(start_time, end_time)
            text += f"{i}. 👤 {shift.get('full_name', 'Неизвестно')}\n"
            text += f"   🕐 {start_time} - {end_time}\n"
            text += f"   ⏱ {duration}\n\n"
    else:
        text = f"📭 **Сегодня ({date_display}) никто не работает.**"

    keyboard = [
        [
            InlineKeyboardButton("📅 Календарь", callback_data="back_to_calendar"),
            InlineKeyboardButton("➕ Тусуюсь в офисе", callback_data=f"add_{today}")
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await query.edit_message_text(text, reply_markup=reply_markup, parse_mode='Markdown')


async def delete_shift_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Удаляет смену через callback"""
    query = update.callback_query

    date_str = query.data.split("_")[1]
    user_id = update.effective_user.id

    try:
        await query.answer()
    except:
        pass

    # Удаляем смену
    success = SimpleShiftManager.delete_shift(user_id, date_str)

    if success:
        # Форматируем дату для отображения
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
    """Обработчик кнопки добавления смены"""
    query = update.callback_query
    date_str = query.data.split("_")[1]
    await start_add_shift(update, context, date_str)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /help"""
    await update.message.reply_text(
        "📋 **Доступные команды:**\n\n"
        "/start - Начало работы\n"
        "/calendar - 📅 Открыть календарь\n"
        "/myshifts - 📋 Показать мои смены\n"
        "/today - 👥 Кто работает сегодня\n"
        "/addshift - ➕ Тусуюсь в офисе (через команду)\n"
        "/help - 📖 Показать справку\n\n"
        "📊 **Как пользоваться:**\n"
        "1. Откройте календарь (/calendar)\n"
        "2. Нажмите на любой день\n"
        "3. Увидите, кто работает в этот день\n"
        "4. Нажмите '➕ Тусуюсь в офисе' и введите время\n\n"
        "🔄 **Во время добавления смены:**\n"
        "• Вводите время в формате ЧЧ:ММ (например: 09:00)\n"
        "• Используйте /cancel для отмены",
        parse_mode='Markdown'
    )


def main():
    """Главная функция запуска бота"""
    # Используем корректный токен
    token = TOKEN

    # Создание приложения с увеличенными таймаутами
    from telegram.request import HTTPXRequest

    request = HTTPXRequest(
        connect_timeout=30.0,
        read_timeout=30.0,
        write_timeout=30.0
    )

    application = Application.builder().token(token).request(request).build()

    # Обработчики команд
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("calendar", show_calendar))
    application.add_handler(CommandHandler("myshifts", show_my_shifts))
    application.add_handler(CommandHandler("today", show_today))
    application.add_handler(CommandHandler("addshift", add_shift_command))
    application.add_handler(CommandHandler("help", help_command))

    # Команда /cancel обрабатывается в handle_text
    application.add_handler(CommandHandler("cancel", handle_text))

    # Обработчики callback-запросов
    application.add_handler(
        CallbackQueryHandler(calendar_handler, pattern="^(nav_|day_|my_shifts|today|back_to_calendar)"))
    application.add_handler(CallbackQueryHandler(add_shift_callback, pattern="^add_"))
    application.add_handler(CallbackQueryHandler(delete_shift_callback, pattern="^delete_"))

    # Обработчик текстовых сообщений (должен быть последним!)
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    # Запуск бота
    application.run_polling()


if __name__ == '__main__':
    main()