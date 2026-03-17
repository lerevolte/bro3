import csv
import io
import asyncio
from datetime import datetime, timedelta
import aiomysql
from aiogram import Router, F, Bot
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter

from config import ADMIN_IDS, TEST_USER_ID
from services.file_storage import save_file_to_web
from database.db import update_song_paths, pool
from services import broadcast_service as bc_module
import database.db as db_system
from database.db import (
    create_promo_code, add_balance, get_balance,
    get_user, get_user_songs,
    get_revenue_by_source, get_daily_stats_full,
    get_marketing_analytics, get_daily_detailed_stats,
    get_all_user_ids, update_block_status,
    reset_user_promo, get_time_to_purchase_stats,
    create_broadcast, get_broadcast, 
    get_pending_broadcasts, update_broadcast_status
)
import logging



router = Router()


# ============ ПРОВЕРКА АДМИНА ============

def is_admin(user_id: int) -> bool:
    """Проверка, является ли пользователь админом"""
    return user_id in ADMIN_IDS


# ============ СОСТОЯНИЯ ============

class AdminStates(StatesGroup):
    waiting_for_promo_data = State()      # Ожидание данных промокода
    waiting_for_balance_user = State()    # Ожидание ID пользователя
    waiting_for_balance_amount = State()  # Ожидание суммы пополнения
    waiting_for_broadcast = State()       # Ожидание текста рассылки
    waiting_for_broadcast_confirm = State()
    waiting_for_draft_broadcast = State()
    waiting_for_video_broadcast_confirm = State()

# === РУЧНАЯ ОТПРАВКА ФАЙЛОВ ===

class AdminManualSend(StatesGroup):
    waiting_for_file = State()

@router.message(Command("send_file"), F.from_user.id.in_(ADMIN_IDS))
async def cmd_manual_send_start(message: Message, command: CommandObject, state: FSMContext):
    """
    Шаг 1: Админ пишет /send_file 123456789
    Бот запоминает ID и ждет файл.
    """
    if not command.args:
        await message.answer("⚠️ Укажите ID пользователя.\nПример: <code>/send_file 123456789</code>", parse_mode="HTML")
        return

    try:
        user_id = int(command.args.strip())
    except ValueError:
        await message.answer("⚠️ ID должен быть числом.")
        return

    # Запоминаем ID получателя
    await state.update_data(target_user_id=user_id)
    await state.set_state(AdminManualSend.waiting_for_file)
    
    await message.answer(
        f"📂 Режим отправки для пользователя <code>{user_id}</code>.\n\n"
        f"<b>Отправь мне аудиофайл (MP3) или любой документ</b>, и я перешлю его этому пользователю.\n"
        f"Для отмены нажми /cancel", 
        parse_mode="HTML"
    )

@router.message(AdminManualSend.waiting_for_file, F.content_type.in_({'audio', 'document', 'voice'}))
async def process_manual_file_sending(message: Message, state: FSMContext, bot: Bot):
    """
    Шаг 2: Админ присылает файл, бот пересылает его пользователю.
    """
    data = await state.get_data()
    target_user_id = data.get('target_user_id')
    
    try:
        # Метод copy_message копирует сообщение (файл) от админа пользователю
        # Это идеально, так как не нужно ничего скачивать
        await message.copy_to(chat_id=target_user_id)
        
        await message.answer(f"✅ Файл успешно отправлен пользователю {target_user_id}!")
        
        # Сбрасываем состояние, чтобы можно было пользоваться ботом дальше
        # Если хотите отправлять несколько файлов подряд, закомментируйте следующую строку:
        await state.clear() 
        
    except Exception as e:
        await message.answer(f"❌ Ошибка отправки: {e}")
        await state.clear()
        
# ============ КОМАНДА /admin ============

@router.message(Command("admin"))
async def cmd_admin(message: Message):
    """Админ-панель"""
    if not is_admin(message.from_user.id):
        await message.answer("❌ У тебя нет доступа к админ-панели.")
        return
    
    text = """🔐 <b>Админ-панель</b>

<b>Статистика:</b>
/stats — Общая статистика

<b>Промокоды:</b>
/addpromo — Создать промокод
/listpromo — Список промокодов

<b>Пользователи:</b>
/addbalance_admin — Пополнить баланс
/userinfo — Информация о пользователе

<b>Рассылка:</b>
/broadcast — Отправить всем

<b>AI модели:</b>
/ai_status — Статус моделей
/ai_reset — Сбросить на gpt-5.1
/ai_set MODEL — Установить модель
/ai_test — Тестовый запрос

<b>Система:</b>
/dbinfo — Информация о БД"""
    
    await message.answer(text, parse_mode="HTML")


# ============ СТАТИСТИКА ============


@router.message(Command("stats"))
async def cmd_stats(message: Message):
    """Расширенная статистика бота с UTM метками"""
    if not is_admin(message.from_user.id):
        return
    
    status_msg = await message.answer("🔄 Собираю статистику...")
    
    async with db_system.pool.acquire() as conn:
        async with conn.cursor() as cursor:
            # ============ ОБЩИЕ ЦИФРЫ ============
            await cursor.execute("SELECT COUNT(*) FROM users")
            total_users = (await cursor.fetchone())[0]
            
            # MySQL: Используем CONVERT_TZ для корректного сравнения дат с учетом часового пояса (+3 часа)
            await cursor.execute("""
                SELECT COUNT(*) FROM users 
                WHERE DATE(CONVERT_TZ(created_at, '+00:00', '+08:00')) = DATE(CONVERT_TZ(NOW(), '+00:00', '+08:00'))
            """)
            users_today = (await cursor.fetchone())[0]
            
            await cursor.execute("SELECT COUNT(*) FROM songs")
            total_songs = (await cursor.fetchone())[0]
            
            await cursor.execute("""
                SELECT COUNT(*) FROM songs 
                WHERE DATE(CONVERT_TZ(created_at, '+00:00', '+08:00')) = DATE(CONVERT_TZ(NOW(), '+00:00', '+08:00'))
            """)
            songs_today = (await cursor.fetchone())[0]

            # ============ АНАЛИТИКА ПО UTM ============
            # Мы объединяем таблицы users, drafts и songs, чтобы понять глубину просмотра
            
            utm_query = """
                SELECT 
                    COALESCE(u.utm_source, 'organic') as source,
                    COUNT(DISTINCT u.user_id) as total,
                    
                    -- Дошли до текста: (Есть черновик с текстом) ИЛИ (Уже есть песня)
                    COUNT(DISTINCT CASE 
                        WHEN (d.lyrics IS NOT NULL AND d.lyrics != '') OR s.id IS NOT NULL 
                        THEN u.user_id 
                    END) as reached_lyrics,
                    
                    -- Дошли до песни: Есть запись в таблице songs
                    COUNT(DISTINCT s.user_id) as reached_song
                    
                FROM users u
                LEFT JOIN drafts d ON u.user_id = d.user_id
                LEFT JOIN songs s ON u.user_id = s.user_id
                GROUP BY source
                ORDER BY total DESC
                LIMIT 15
            """
            
            await cursor.execute(utm_query)
            utm_stats = await cursor.fetchall()

    # ============ ФОРМИРОВАНИЕ ОТЧЕТА ============
    
    text = f"""📊 <b>Статистика бота</b>

👥 <b>Пользователи:</b>
├ Всего: {total_users}
└ Сегодня: {users_today}

🎵 <b>Песни:</b>
├ Всего: {total_songs}
└ Сегодня: {songs_today}

📉 <b>Воронка по источникам:</b>
<i>Источник | Вход -> Текст -> Песня</i>
"""

    if not utm_stats:
        text += "\nДанных по меткам пока нет."
    else:
        for row in utm_stats:
            source = row[0]
            total = row[1]
            has_lyrics = row[2]
            has_song = row[3]
            
            # Считаем конверсии
            conv_lyrics = round((has_lyrics / total) * 100, 1) if total > 0 else 0
            conv_song = round((has_song / total) * 100, 1) if total > 0 else 0
            
            # Формируем красивую строку
            if total > 20:
                text += f"\n<b>{source}</b>: {total} чел."
                text += f"\n└ Текст: {has_lyrics} ({conv_lyrics}%) | Песня: {has_song} ({conv_song}%)"
                text += "\n"

    # Получаем данные по выручке
    revenue_stats = await get_revenue_by_source()

    # Добавляем в текстовый отчет
    text += "\n💰 <b>Выручка по источникам (Все время):</b>\n"
    text += "<i>Источник | Оплат | Сумма</i>\n"

    total_rev = 0
    if not revenue_stats:
        text += "Нет данных о продажах.\n"
    else:
        for item in revenue_stats:
            text += f"<b>{item['source']}</b>: {item['count']} шт. — {item['revenue']}₽\n"
            total_rev += item['revenue']
        text += f"––––––––––––\n∑ ИТОГО: <b>{total_rev}₽</b>\n"

    await status_msg.edit_text(text, parse_mode="HTML")

@router.message(Command("daily"))
async def cmd_daily_report(message: Message):
    """Отчет за сегодня с деталями"""
    if not is_admin(message.from_user.id):
        return
        
    stats = await get_daily_detailed_stats()
    
    text = f"📅 <b>Сводка за сегодня ({datetime.now().strftime('%d.%m')})</b>\n\n"
    
    total_new = 0
    total_rev = 0
    
    if not stats:
        text += "Тишина... Пока нет регистраций и оплат."
    
    for row in stats:
        source = row['source']
        medium = row['medium']
        new_users = row['new_users']
        revenue = row['revenue_today']
        payers = row['payers_today']
        
        # Метка
        label = f"{source}"
        if medium != '-': label += f"/{medium}"
        
        text += f"🔸 <b>{label}</b>\n"
        text += f"   ├ Новых: {new_users}\n"
        if revenue > 0:
            text += f"   └ 💰 <b>{revenue}₽</b> ({payers} оплат)\n"
        else:
            text += f"   └ Без покупок\n"
            
        total_new += new_users
        total_rev += revenue
        
    text += f"\n▬▬▬▬▬▬▬▬▬▬\n"
    text += f"∑ Всего новых: <b>{total_new}</b>\n"
    text += f"∑ Выручка сегодня: <b>{total_rev}₽</b>"
    
    await message.answer(text, parse_mode="HTML")

# ============ ПРОМОКОДЫ ============

@router.message(Command("addpromo"))
async def cmd_addpromo(message: Message, state: FSMContext):
    """Создать промокод"""
    if not is_admin(message.from_user.id):
        return
    
    await message.answer(
        "🎁 <b>Создание промокода</b>\n\n"
        "Введи данные в формате:\n"
        "<code>КОД КОЛИЧЕСТВО_ПЕСЕН МАКС_ИСПОЛЬЗОВАНИЙ</code>\n\n"
        "Пример: <code>NEWYEAR 5 100</code>\n"
        "(промокод NEWYEAR на 5 песен, можно использовать 100 раз)\n\n"
        "Для отмены напиши /cancel",
        parse_mode="HTML"
    )
    await state.set_state(AdminStates.waiting_for_promo_data)


@router.message(AdminStates.waiting_for_promo_data)
async def process_promo_data(message: Message, state: FSMContext):
    """Обработка создания промокода"""
    if message.text == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено")
        return
    
    try:
        parts = message.text.strip().split()
        
        # Вариант 1: Старый формат (бесплатные песни) -> CODE SONGS USES
        # Пример: FREE5 5 100
        if len(parts) == 3:
            code = parts[0].upper()
            songs = int(parts[1])
            uses = int(parts[2])
            
            result = await create_promo_code(code, value=songs, max_uses=uses, type="song", songs_count=songs)
            desc = f"🎁 Дает песен: {songs}"

        # Вариант 2: Новый формат (скидка) -> CODE PRICE SONGS USES
        # Пример: SALE249 249 2 100 (Код SALE249, цена 249р, за 2 песни, 100 активаций)
        elif len(parts) == 4:
            code = parts[0].upper()
            price = int(parts[1])
            songs = int(parts[2])
            uses = int(parts[3])
            
            result = await create_promo_code(code, value=price, max_uses=uses, type="discount", songs_count=songs)
            desc = f"🏷 Скидка: {songs} песни за {price}₽"
            
        else:
            raise ValueError("Неверное количество аргументов")
        
        if result:
            await message.answer(
                f"✅ Промокод создан!\n\n"
                f"🔑 Код: <code>{code}</code>\n"
                f"{desc}\n"
                f"👥 Макс. использований: {uses}",
                parse_mode="HTML"
            )
        else:
            await message.answer("❌ Ошибка: такой код уже есть")
        
    except ValueError as e:
        await message.answer(
            f"❌ Ошибка формата!\n\n"
            "<b>1. Бесплатные песни:</b>\n"
            "<code>КОД КОЛ-ВО_ПЕСЕН ЛИМИТ</code>\n"
            "Пример: <code>FREE10 10 50</code>\n\n"
            "<b>2. Скидка (спеццена):</b>\n"
            "<code>КОД ЦЕНА КОЛ-ВО_ПЕСЕН ЛИМИТ</code>\n"
            "Пример: <code>SALE249 249 2 100</code>\n"
            "(Код SALE249 дает купить 2 песни за 249р)",
            parse_mode="HTML"
        )
        return
    
    await state.clear()


@router.message(Command("listpromo"))
async def cmd_listpromo(message: Message):
    """Список промокодов"""
    if not is_admin(message.from_user.id):
        return
    
    async with db_system.pool.acquire() as conn:
        # Используем DictCursor, чтобы обращаться по именам полей
        async with conn.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(
                "SELECT * FROM promo_codes ORDER BY created_at DESC LIMIT 20"
            )
            promos = await cursor.fetchall()
    
    if not promos:
        await message.answer("📭 Промокодов пока нет")
        return
    
    text = "🎁 <b>Промокоды:</b>\n\n"
    for p in promos:
        status = "✅" if p["is_active"] else "❌"
        text += (
            f"{status} <code>{p['code']}</code>\n"
            f"   └ {p['songs_amount']} песен, "
            f"использован {p['current_uses']}/{p['max_uses']}\n"
        )
    
    await message.answer(text, parse_mode="HTML")


# ============ ПОПОЛНЕНИЕ БАЛАНСА ============

@router.message(Command("addbalance_admin"))
async def cmd_addbalance_admin(message: Message, state: FSMContext):
    """Пополнить баланс пользователю"""
    if not is_admin(message.from_user.id):
        return
    
    await message.answer(
        "💰 <b>Пополнение баланса</b>\n\n"
        "Введи ID пользователя:",
        parse_mode="HTML"
    )
    await state.set_state(AdminStates.waiting_for_balance_user)


@router.message(AdminStates.waiting_for_balance_user)
async def process_balance_user(message: Message, state: FSMContext):
    """Получаем ID пользователя"""
    if message.text == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено")
        return
    
    try:
        user_id = int(message.text.strip())
        user = await get_user(user_id)
        
        if not user:
            await message.answer("❌ Пользователь не найден. Введи другой ID:")
            return
        
        await state.update_data(target_user_id=user_id)
        
        balance = await get_balance(user_id)
        await message.answer(
            f"👤 Пользователь: {user.get('first_name', 'Без имени')} (ID: {user_id})\n"
            f"💰 Текущий баланс: {balance} песен\n\n"
            f"Сколько песен добавить?",
            parse_mode="HTML"
        )
        await state.set_state(AdminStates.waiting_for_balance_amount)
        
    except ValueError:
        await message.answer("❌ Введи числовой ID пользователя:")


@router.message(AdminStates.waiting_for_balance_amount)
async def process_balance_amount(message: Message, state: FSMContext):
    """Получаем количество песен"""
    if message.text == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено")
        return
    
    try:
        amount = int(message.text.strip())
        if amount == 0:
            raise ValueError("Количество не может быть 0")
        
        data = await state.get_data()
        user_id = data["target_user_id"]
        
        new_balance = await add_balance(user_id, amount, "Пополнение от админа")
        
        action = "добавлено" if amount > 0 else "списано"
        await message.answer(
            f"✅ Готово!\n\n"
            f"👤 Пользователь: {user_id}\n"
            f"💰 {action.capitalize()}: {abs(amount)} песен\n"
            f"📊 Новый баланс: {new_balance} песен"
        )
        
    except ValueError as e:
        await message.answer(f"❌ Ошибка: введи число (можно отрицательное для списания)")
        return
    
    await state.clear()


# ============ ИНФОРМАЦИЯ О ПОЛЬЗОВАТЕЛЕ ============

@router.message(Command("userinfo"))
async def cmd_userinfo(message: Message):
    """Информация о пользователе"""
    if not is_admin(message.from_user.id):
        return
    
    # Проверяем, есть ли ID в команде
    args = message.text.split()
    if len(args) < 2:
        await message.answer(
            "Использование: <code>/userinfo ID</code>\n\n"
            "Пример: <code>/userinfo 123456789</code>",
            parse_mode="HTML"
        )
        return
    
    try:
        user_id = int(args[1])
    except ValueError:
        await message.answer("❌ ID должен быть числом")
        return
    
    user = await get_user(user_id)
    if not user:
        await message.answer("❌ Пользователь не найден")
        return
    
    balance = await get_balance(user_id)
    songs = await get_user_songs(user_id, limit=100)
    
    # Считаем рефералов
    async with db_system.pool.acquire() as conn:
        async with conn.cursor() as cursor:
            # MySQL плейсхолдер %s
            await cursor.execute(
                "SELECT COUNT(*) FROM users WHERE referrer_id = %s", (user_id,)
            )
            referrals = (await cursor.fetchone())[0]

    created_at = user.get('created_at')
    if isinstance(created_at, datetime):
        reg_date = created_at.strftime('%Y-%m-%d')
    else:
        reg_date = str(created_at)[:10] if created_at else '-'
    
    text = f"""👤 <b>Информация о пользователе</b>

🆔 ID: <code>{user_id}</code>
👤 Имя: {user.get('first_name', '-')} {user.get('last_name', '')}
📛 Username: @{user.get('username', '-')}

💰 Баланс: {balance} песен
🎵 Создано песен: {len(songs)}
👥 Приглашено: {referrals}
🔗 Реферер: {user.get('referrer_id') or 'Нет'}

📅 Регистрация: {reg_date}"""
    
    await message.answer(text, parse_mode="HTML")


# ============ РАССЫЛКА ТЕКСТА (ОБНОВЛЕННАЯ) ============

@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message, state: FSMContext):
    """Начало рассылки: запрашиваем любой контент"""
    if not is_admin(message.from_user.id):
        return
    
    await message.answer(
        "📢 <b>Универсальная рассылка</b>\n\n"
        "Отправь мне сообщение, которое нужно разослать.\n"
        "Это может быть:\n"
        "• 🎵 Аудио с подписью\n"
        "• 🖼 Картинка с текстом\n"
        "• 📹 Видео или кружочек\n"
        "• 📝 Просто текст\n\n"
        "Я сделаю копию этого сообщения для всех пользователей.",
        parse_mode="HTML"
    )
    await state.set_state(AdminStates.waiting_for_broadcast)


@router.message(AdminStates.waiting_for_broadcast)
async def process_broadcast_content(message: Message, state: FSMContext):
    """Сохраняем ID сообщения и показываем меню действий"""
    await state.update_data(
        broadcast_message_id=message.message_id,
        broadcast_chat_id=message.chat.id,
        selected_segment="all"  # По умолчанию всем
    )
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎯 Аудитория: ВСЕ ПОЛЬЗОВАТЕЛИ", callback_data="broadcast_segment_menu")],
        [InlineKeyboardButton(text="📊 Посчитать получателей", callback_data="broadcast_calc_count")],
        [InlineKeyboardButton(text="👁 Протестировать", callback_data="broadcast_test")],
        [InlineKeyboardButton(text="🚀 ОТПРАВИТЬ", callback_data="broadcast_send")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="broadcast_cancel")]
    ])

    await message.answer(
        "✅ <b>Сообщение принято!</b>\n\n"
        "По умолчанию рассылка пойдет <b>всем активным</b> пользователям.\n"
        "Нажми «Аудитория», чтобы выбрать сегмент.",
        reply_markup=kb,
        parse_mode="HTML"
    )

# 2. Меню выбора сегмента
@router.callback_query(AdminStates.waiting_for_broadcast, F.data == "broadcast_segment_menu")
async def broadcast_segment_menu(callback: CallbackQuery, state: FSMContext):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🌍 Все пользователи", callback_data="set_segment_all")],
        [InlineKeyboardButton(text="💤 Спящие / Черновики / Без оплат", callback_data="set_segment_inactive_mix")],
        [InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_broadcast_main")]
    ])
    await callback.message.edit_text("🎯 <b>Выбери аудиторию:</b>", reply_markup=kb, parse_mode="HTML")

# 3. Обработка выбора сегмента
@router.callback_query(AdminStates.waiting_for_broadcast, F.data.startswith("set_segment_"))
async def set_segment(callback: CallbackQuery, state: FSMContext):
    segment = callback.data.replace("set_segment_", "")
    
    # Красивые названия
    names = {
        "all": "ВСЕ ПОЛЬЗОВАТЕЛИ",
        "inactive_mix": "Спящие (7д) + Черновики (7д) + Без оплат (10д)"
    }
    
    await state.update_data(selected_segment=segment)
    
    # Возвращаем главное меню с обновленным названием
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"🎯 Аудитория: {names.get(segment, segment)}", callback_data="broadcast_segment_menu")],
        [InlineKeyboardButton(text="📊 Посчитать получателей", callback_data="broadcast_calc_count")],
        [InlineKeyboardButton(text="👁 Протестировать", callback_data="broadcast_test")],
        [InlineKeyboardButton(text="🚀 ОТПРАВИТЬ", callback_data="broadcast_send")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="broadcast_cancel")]
    ])
    
    await callback.message.edit_text(
        f"✅ Сегмент выбран: <b>{names.get(segment, segment)}</b>\n\n"
        "Готов к отправке?", 
        reply_markup=kb, 
        parse_mode="HTML"
    )

@router.callback_query(AdminStates.waiting_for_broadcast, F.data == "back_to_broadcast_main")
async def back_to_broadcast_main(callback: CallbackQuery, state: FSMContext):
    """
    Возвращает пользователя в главное меню рассылки, сохраняя выбранный сегмент.
    """
    data = await state.get_data()
    # Получаем текущий выбранный сегмент (по умолчанию 'all')
    segment = data.get("selected_segment", "all")
    
    # Словарь для красивого отображения названий на кнопке
    names = {
        "all": "ВСЕ ПОЛЬЗОВАТЕЛИ",
        "inactive_mix": "Спящие + Черновики + Без оплат"
    }
    # Получаем красивое имя или оставляем техническое, если нет в словаре
    segment_label = names.get(segment, segment)

    # Формируем клавиатуру главного меню
    kb = InlineKeyboardMarkup(inline_keyboard=[
        # Кнопка выбора аудитории отображает текущий статус
        [InlineKeyboardButton(text=f"🎯 Аудитория: {segment_label}", callback_data="broadcast_segment_menu")],
        
        # --- НОВАЯ КНОПКА ПОДСЧЕТА ---
        [InlineKeyboardButton(text="📊 Посчитать получателей", callback_data="broadcast_calc_count")],
        
        [InlineKeyboardButton(text="👁 Протестировать (мне)", callback_data="broadcast_test")],
        [InlineKeyboardButton(text="🚀 ОТПРАВИТЬ", callback_data="broadcast_send")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="broadcast_cancel")]
    ])

    await callback.message.edit_text(
        f"📢 <b>Меню рассылки</b>\n\n"
        f"Сообщение сохранено.\n"
        f"Текущая аудитория: <b>{segment_label}</b>\n\n"
        f"Выбери действие:",
        reply_markup=kb,
        parse_mode="HTML"
    )


# ============ 2. ФУНКЦИЯ ПОДСЧЕТА (БЕЗ ОТПРАВКИ) ============

@router.callback_query(AdminStates.waiting_for_broadcast, F.data == "broadcast_calc_count")
async def broadcast_calc_count(callback: CallbackQuery, state: FSMContext):
    """
    Считает количество людей в текущем сегменте.
    """
    # ❌ УБИРАЕМ ЭТУ СТРОКУ: await callback.answer("⏳ Считаю пользователей...")
    # Телеграм сам покажет анимацию загрузки на кнопке, пока мы не ответим.

    data = await state.get_data()
    segment = data.get("selected_segment", "all")
    
    from database.db import count_users_by_segment
    import logging
    
    try:
        # Делаем запрос в БД
        count = await count_users_by_segment(segment)
        
        names = {
            "all": "ВСЕ ПОЛЬЗОВАТЕЛИ",
            "inactive_mix": "Спящие + Черновики"
        }
        segment_label = names.get(segment, segment)
        
        # Теперь отвечаем один раз с результатом
        await callback.answer(
            f"📊 Результат подсчета:\n\n"
            f"Сегмент: {segment_label}\n"
            f"👥 Получателей: {count} чел.",
            show_alert=True
        )
        
    except Exception as e:
        # Логируем ошибку, чтобы видеть её в консоли
        logging.error(f"Error calculating users: {e}")
        await callback.answer(f"❌ Ошибка подсчета: {e}", show_alert=True)



# --- ОБРАБОТЧИКИ КНОПОК ---

@router.callback_query(AdminStates.waiting_for_broadcast, F.data == "broadcast_test")
async def broadcast_test_run(callback: CallbackQuery, state: FSMContext, bot: Bot):
    """Тестовая отправка админу"""
    data = await state.get_data()
    msg_id = data.get("broadcast_message_id")
    chat_id = data.get("broadcast_chat_id")
    
    try:
        # Копируем сообщение самому себе
        await bot.copy_message(
            chat_id=callback.from_user.id,
            from_chat_id=chat_id,
            message_id=msg_id
        )
        await callback.answer("✅ Тестовое сообщение отправлено!")
    except Exception as e:
        await callback.answer(f"❌ Ошибка теста: {e}", show_alert=True)


@router.callback_query(AdminStates.waiting_for_broadcast, F.data == "broadcast_cancel")
async def broadcast_cancel(callback: CallbackQuery, state: FSMContext):
    """Отмена рассылки"""
    await state.clear()
    await callback.message.edit_text("❌ Рассылка отменена.")


@router.callback_query(AdminStates.waiting_for_broadcast, F.data == "broadcast_send")
async def broadcast_start_real(callback: CallbackQuery, state: FSMContext, bot: Bot):
    data = await state.get_data()
    msg_id = data.get("broadcast_message_id")
    chat_id = data.get("broadcast_chat_id")
    segment = data.get("selected_segment", "all")
    
    await state.clear()
    await callback.message.edit_text("⏳ Считаю аудиторию...")
    
    # Считаем пользователей для конкретного сегмента
    from database.db import count_users_by_segment # Не забудьте импортировать
    total_users = await count_users_by_segment(segment)
    
    if total_users == 0:
        await callback.message.edit_text("❌ В этом сегменте 0 пользователей. Рассылка отменена.")
        return

    # Создаём запись в БД с указанием сегмента
    broadcast_id = await create_broadcast(
        admin_id=callback.from_user.id,
        broadcast_type='universal',
        total_users=total_users,
        message_id=msg_id,
        from_chat_id=chat_id,
        segment=segment  # <--- Передаем сегмент
    )
    
    await callback.message.edit_text(
        f"✅ <b>Рассылка #{broadcast_id} создана!</b>\n\n"
        f"🎯 Сегмент: {segment}\n"
        f"👥 Получателей: {total_users}\n"
        f"📊 Статус: запускается...\n\n"
        f"Управление: /broadcast_status {broadcast_id}",
        parse_mode="HTML"
    )
    
    await bc_module.broadcast_service.start_broadcast(broadcast_id)


# ============ ИНФОРМАЦИЯ О БД ============

@router.message(Command("dbinfo"))
async def cmd_dbinfo(message: Message):
    """Информация о базе данных"""
    if not is_admin(message.from_user.id):
        return
    
    # Размер БД в MySQL получаем через запрос, а не через файл
    async with db_system.pool.acquire() as conn:
        async with conn.cursor() as cursor:
            # Получаем размер базы данных в МБ
            await cursor.execute("""
                SELECT ROUND(SUM(data_length + index_length) / 1024 / 1024, 2) 
                FROM information_schema.tables 
                WHERE table_schema = DATABASE()
            """)
            db_size = (await cursor.fetchone())[0] or 0

            # Список таблиц
            await cursor.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = DATABASE()"
            )
            tables = await cursor.fetchall()
    
    tables_list = ", ".join([t[0] for t in tables])
    
    from config import MYSQL_DB
    text = f"""🗄 <b>База данных (MySQL)</b>

📁 БД: <code>{MYSQL_DB}</code>
📊 Размер: {db_size} МБ
📋 Таблицы: {tables_list}"""
    
    await message.answer(text, parse_mode="HTML")


# ============ СКРЫТАЯ КОМАНДА: ГЕНЕРАЦИЯ ВИДЕО ============

@router.message(Command("genvideo"))
async def cmd_generate_video(message: Message):
    """
    Скрытая команда для генерации MP4 видео из песни.
    Использование: /genvideo SONG_ID [1|2]
    """
    if not is_admin(message.from_user.id):
        return
    
    args = message.text.split()
    
    if len(args) < 2:
        await message.answer(
            "🎬 <b>Генерация видео</b>\n\n"
            "Использование:\n"
            "<code>/genvideo SONG_ID [1|2]</code>\n\n"
            "Пример:\n"
            "<code>/genvideo 5</code> — видео для песни #5 (вариант 1)\n"
            "<code>/genvideo 5 2</code> — видео для песни #5 (вариант 2)",
            parse_mode="HTML"
        )
        return
    
    try:
        song_id = int(args[1])
        variant = int(args[2]) if len(args) > 2 else 1
        
        if variant not in [1, 2]:
            variant = 1
            
    except ValueError:
        await message.answer("❌ Неверные параметры. ID должен быть числом.")
        return
    
    # Получаем песню из БД
    from database.db import get_song, update_song_video
    
    song = await get_song(song_id)
    
    if not song:
        await message.answer(f"❌ Песня #{song_id} не найдена")
        return
    
    # Проверяем наличие suno_task_id и audio_id
    suno_task_id = song.get("suno_task_id")
    audio_id = song.get(f"audio_id_{variant}")
    
    if not suno_task_id:
        await message.answer(
            f"❌ У песни #{song_id} нет suno_task_id.\n"
            "Возможно, она была создана до обновления."
        )
        return
    
    if not audio_id:
        await message.answer(
            f"❌ У песни #{song_id} нет audio_id для варианта {variant}.\n"
            "Попробуй другой вариант."
        )
        return
    
    # Проверяем, есть ли уже видео
    if song.get("video_url"):
        await message.answer(
            f"ℹ️ У песни уже есть видео:\n{song['video_url']}\n\n"
            "Генерирую новое..."
        )
    
    await message.answer(
        f"🎬 <b>Генерация видео началась!</b>\n\n"
        f"🎵 Песня: {song.get('title', 'Без названия')}\n"
        f"🆔 Song ID: {song_id}\n"
        f"📍 Вариант: {variant}\n"
        f"🔑 Task ID: <code>{suno_task_id}</code>\n"
        f"🔑 Audio ID: <code>{audio_id}</code>\n\n"
        f"⏳ Ожидание 2-5 минут...",
        parse_mode="HTML"
    )
    
    # Запускаем генерацию MP4
    from services.suno_service import generate_mp4, wait_for_mp4
    
    gen_result = await generate_mp4(
        task_id=suno_task_id,
        audio_id=audio_id,
        author="На Репите"
    )
    
    if not gen_result["success"]:
        await message.answer(
            f"❌ <b>Ошибка запуска генерации:</b>\n"
            f"<code>{gen_result.get('error', 'Unknown')}</code>",
            parse_mode="HTML"
        )
        return
    
    mp4_task_id = gen_result["task_id"]
    
    await message.answer(
        f"⏳ Генерация запущена!\n"
        f"MP4 Task ID: <code>{mp4_task_id}</code>\n\n"
        f"Ожидаю результат...",
        parse_mode="HTML"
    )
    
    # Ждём результат
    mp4_result = await wait_for_mp4(mp4_task_id, timeout=300, interval=15)
    
    if mp4_result["status"] != "completed":
        await message.answer(
            f"❌ <b>Ошибка генерации видео:</b>\n"
            f"<code>{mp4_result.get('error', 'Timeout')}</code>",
            parse_mode="HTML"
        )
        return
    
    video_url = mp4_result.get("video_url", "")
    
    # Сохраняем URL в БД
    await update_song_video(song_id, video_url)
    
    # Отправляем результат
    await message.answer(
        f"✅ <b>Видео готово!</b>\n\n"
        f"🎵 Песня: {song.get('title', 'Без названия')}\n"
        f"📹 URL: {video_url}",
        parse_mode="HTML"
    )
    
    # Пробуем отправить видео
    try:
        from aiogram.types import URLInputFile
        video_file = URLInputFile(video_url, filename=f"{song.get('title', 'video')}.mp4")
        await message.answer_video(
            video=video_file,
            caption=f"🎵 {song.get('title', 'Без названия')}"
        )
    except Exception as e:
        await message.answer(f"⚠️ Не удалось отправить видео: {e}\n\nСкачай по ссылке выше.")


# ============ СКРЫТАЯ КОМАНДА: ГЕНЕРАЦИЯ ВИДЕОКЛИПА (KLING) ============

@router.message(Command("genclip"))
async def cmd_generate_clip(message: Message):
    """
    Скрытая команда для генерации видеоклипа через Kling AI.
    Использование: /genclip SONG_ID STYLE
    """
    if not is_admin(message.from_user.id):
        return
    
    args = message.text.split()
    
    # Показываем доступные стили
    from services.kling_service import get_available_styles
    styles = get_available_styles()
    styles_list = "\n".join([f"• <code>{k}</code> — {v[:50]}..." for k, v in styles.items()])
    
    if len(args) < 2:
        await message.answer(
            f"🎬 <b>Генерация видеоклипа (Kling AI)</b>\n\n"
            f"Использование:\n"
            f"<code>/genclip SONG_ID STYLE</code>\n\n"
            f"Пример:\n"
            f"<code>/genclip 5 cinematic</code>\n\n"
            f"<b>Доступные стили:</b>\n{styles_list}",
            parse_mode="HTML"
        )
        return
    
    try:
        song_id = int(args[1])
        style = args[2] if len(args) > 2 else "cinematic"
        
        if style not in styles:
            style = "cinematic"
            
    except ValueError:
        await message.answer("❌ Неверные параметры. ID должен быть числом.")
        return
    
    # Получаем песню из БД
    from database.db import get_song
    
    song = await get_song(song_id)
    
    if not song:
        await message.answer(f"❌ Песня #{song_id} не найдена")
        return
    
    # Формируем промпт из данных песни
    title = song.get("title", "Музыкальный клип")
    occasion = song.get("occasion", "")
    genre = song.get("genre", "")
    lyrics = song.get("lyrics", "")[:500]  # Первые 500 символов
    
    # Создаём промпт для видео (убираем эмодзи и спецсимволы)
    import re
    
    def clean_text(text):
        """Убирает эмодзи и специальные символы"""
        # Убираем эмодзи
        emoji_pattern = re.compile("["
            u"\U0001F600-\U0001F64F"  # emoticons
            u"\U0001F300-\U0001F5FF"  # symbols & pictographs
            u"\U0001F680-\U0001F6FF"  # transport & map symbols
            u"\U0001F1E0-\U0001F1FF"  # flags
            u"\U00002702-\U000027B0"
            u"\U000024C2-\U0001F251"
            "]+", flags=re.UNICODE)
        text = emoji_pattern.sub('', text)
        # Убираем кавычки и лишние пробелы
        text = text.replace('"', '').replace("'", "").strip()
        return text
    
    clean_title = clean_text(title)
    clean_occasion = clean_text(occasion)
    clean_genre = clean_text(genre)
    
    video_prompt = f"Music video for song {clean_title}"
    if clean_occasion:
        video_prompt += f", theme: {clean_occasion}"
    if clean_genre:
        video_prompt += f", genre: {clean_genre}"
    video_prompt += f". Dynamic visuals matching the music mood. Smooth camera movements, engaging scenes."
    
    await message.answer(
        f"🎬 <b>Генерация видеоклипа началась!</b>\n\n"
        f"🎵 Песня: {title}\n"
        f"🎨 Стиль: {style}\n"
        f"📝 Промпт: {video_prompt[:100]}...\n\n"
        f"⏳ Ожидание 3-10 минут...",
        parse_mode="HTML"
    )
    
    # Запускаем генерацию
    from services.kling_service import generate_video, wait_for_video
    
    gen_result = await generate_video(
        prompt=video_prompt,
        style=style,
        duration=10,  # 10 секунд
        aspect_ratio="16:9"
    )
    
    if not gen_result["success"]:
        await message.answer(
            f"❌ <b>Ошибка запуска генерации:</b>\n"
            f"<code>{gen_result.get('error', 'Unknown')}</code>",
            parse_mode="HTML"
        )
        return
    
    task_id = gen_result["task_id"]
    
    await message.answer(
        f"⏳ Генерация запущена!\n"
        f"Task ID: <code>{task_id}</code>\n\n"
        f"Ожидаю результат...",
        parse_mode="HTML"
    )
    
    # Ждём результат
    video_result = await wait_for_video(task_id, timeout=600, interval=20)
    
    if video_result["status"] != "completed":
        await message.answer(
            f"❌ <b>Ошибка генерации видео:</b>\n"
            f"<code>{video_result.get('error', 'Timeout')}</code>",
            parse_mode="HTML"
        )
        return
    
    video_url = video_result.get("video_url", "")
    
    # Отправляем результат
    await message.answer(
        f"✅ <b>Видеоклип готов!</b>\n\n"
        f"🎵 Песня: {title}\n"
        f"🎨 Стиль: {style}\n"
        f"📹 URL: {video_url}",
        parse_mode="HTML"
    )
    
    # Пробуем отправить видео
    try:
        from aiogram.types import URLInputFile
        video_file = URLInputFile(video_url, filename=f"{title}_clip.mp4")
        await message.answer_video(
            video=video_file,
            caption=f"🎬 Клип: {title}\n🎨 Стиль: {style}"
        )
    except Exception as e:
        await message.answer(f"⚠️ Не удалось отправить видео: {e}\n\nСкачай по ссылке выше.")


@router.message(Command("clipstyles"))
async def cmd_clip_styles(message: Message):
    """Показать доступные стили для видеоклипов"""
    if not is_admin(message.from_user.id):
        return
    
    from services.kling_service import get_available_styles
    styles = get_available_styles()
    
    text = "🎨 <b>Доступные стили видеоклипов:</b>\n\n"
    for name, description in styles.items():
        text += f"• <code>{name}</code>\n  {description}\n\n"
    
    await message.answer(text, parse_mode="HTML")


@router.message(Command("testkling"))
async def cmd_test_kling(message: Message):
    """Простой тест Kling API"""
    if not is_admin(message.from_user.id):
        return
    
    await message.answer("🧪 Тестирую Kling API...")
    
    from services.kling_service import generate_video, wait_for_video
    
    # Простой тестовый промпт на английском
    test_prompt = "A beautiful sunset over the ocean, waves gently rolling, cinematic style"
    
    gen_result = await generate_video(
        prompt=test_prompt,
        style="cinematic",
        duration=5,  # 5 секунд для теста
        aspect_ratio="16:9"
    )
    
    if not gen_result["success"]:
        await message.answer(
            f"❌ <b>Ошибка:</b>\n<code>{gen_result.get('error', 'Unknown')}</code>",
            parse_mode="HTML"
        )
        return
    
    task_id = gen_result["task_id"]
    await message.answer(f"✅ Задача создана!\nTask ID: <code>{task_id}</code>\n\nОжидаю...", parse_mode="HTML")
    
    video_result = await wait_for_video(task_id, timeout=300, interval=15)
    
    if video_result["status"] == "completed":
        await message.answer(f"✅ Видео готово!\nURL: {video_result.get('video_url', 'N/A')}")
    else:
        await message.answer(f"❌ Ошибка: {video_result.get('error', 'Unknown')}")


# ============ НАПОМИНАНИЯ ============

@router.message(Command("sendreminders"))
async def cmd_send_reminders(message: Message, bot: Bot):
    """Ручная отправка напоминаний"""
    if not is_admin(message.from_user.id):
        return
    
    await message.answer("📤 Запускаю отправку напоминаний...")
    
    from services.reminders import send_reminders
    sent_count = await send_reminders(bot)
    
    await message.answer(
        f"✅ <b>Напоминания отправлены!</b>\n\n"
        f"📨 Отправлено: {sent_count} сообщений",
        parse_mode="HTML"
    )


@router.message(Command("remindersstats"))
async def cmd_reminders_stats(message: Message):
    """Статистика напоминаний"""
    if not is_admin(message.from_user.id):
        return
    
    from datetime import datetime, timedelta
    
    async with db_system.pool.acquire() as conn:
        async with conn.cursor() as cursor:
            # Всего напоминаний
            await cursor.execute("SELECT COUNT(*) FROM reminders")
            total = (await cursor.fetchone())[0]
            
            # За последние 24 часа
            yesterday = (datetime.now() - timedelta(days=1)).isoformat()
            await cursor.execute(
                "SELECT COUNT(*) FROM reminders WHERE sent_at > %s", (yesterday,)
            )
            last_24h = (await cursor.fetchone())[0]
            
            # За последние 7 дней
            week_ago = (datetime.now() - timedelta(days=7)).isoformat()
            await cursor.execute(
                "SELECT COUNT(*) FROM reminders WHERE sent_at > %s", (week_ago,)
            )
            last_7d = (await cursor.fetchone())[0]
            
            # Заблокировавшие бота
            await cursor.execute(
                "SELECT COUNT(*) FROM users WHERE is_blocked = 1"
            )
            blocked = (await cursor.fetchone())[0]
            
            # По типам
            await cursor.execute(
                """SELECT reminder_type, COUNT(*) as cnt 
                   FROM reminders 
                   WHERE sent_at > %s
                   GROUP BY reminder_type""",
                (week_ago,)
            )
            types = await cursor.fetchall()
    
    types_text = "\n".join([f"  • {t[0]}: {t[1]}" for t in types]) or "  Нет данных"
    
    await message.answer(
        f"📊 <b>Статистика напоминаний</b>\n\n"
        f"📨 Всего отправлено: {total}\n"
        f"📅 За 24 часа: {last_24h}\n"
        f"📆 За 7 дней: {last_7d}\n"
        f"🚫 Заблокировали бота: {blocked}\n\n"
        f"<b>По типам (7 дней):</b>\n{types_text}",
        parse_mode="HTML"
    )

@router.message(Command("marketing"))
async def cmd_marketing_report(message: Message):
    """Полный маркетинговый отчет с ARPU и конверсиями"""
    if not is_admin(message.from_user.id):
        return

    wait_msg = await message.answer("📊 Собираю данные по всем каналам...")
    
    data = await get_marketing_analytics()
    
    if not data:
        await wait_msg.edit_text("Данных пока нет.")
        return

    # Формируем текст
    text = "📈 <b>Маркетинговый отчет (Все время)</b>\n\n"
    
    # Шапка таблицы (условно)
    # S - Source, U - Users, CV - Conversion, Rev - Revenue, ARPU
    
    total_rev_sum = 0
    total_users_sum = 0
    
    for row in data:
        source = row['source']
        medium = row['medium']
        campaign = row['campaign']
        
        users = row['total_users']
        payers = row['paying_users']
        revenue = row['total_revenue']
        
        # 1. Расчет Конверсии (CR)
        # Сколько % пользователей совершили покупку
        conversion = (payers / users * 100) if users > 0 else 0
        
        # 2. Расчет ARPU (Average Revenue Per User)
        # Сколько денег приносит один РЕГИСТРАЦИЯ (даже бесплатная)
        # Это показывает, сколько можно платить за привлечение 1 юзера
        arpu = (revenue / users) if users > 0 else 0
        
        # 3. Расчет ARPPU (Average Revenue Per Paying User) - средний чек
        arppu = (revenue / payers) if payers > 0 else 0

        # Собираем красивые метки
        tags = f"🏷 <b>{source}</b>"
        if medium != '-': tags += f" / {medium}"
        if campaign != '-': tags += f" / {campaign}"

        if users > 10:
            text += f"{tags}\n"
            text += f"👥 Юзеров: {users} | 💳 Плат.: {payers}\n"
            text += f"📊 <b>CR: {conversion:.1f}%</b> | 💰 <b>Rev: {revenue}₽</b>\n"
            text += f"📉 ARPU: {arpu:.0f}₽ | 📈 ARPPU: {arppu:.0f}₽\n"
            text += "➖" * 10 + "\n"
        
        total_rev_sum += revenue
        total_users_sum += users

    # Общие итоги
    total_arpu = (total_rev_sum / total_users_sum) if total_users_sum > 0 else 0
    text += f"\n<b>ИТОГО:</b>\n"
    text += f"Людей: {total_users_sum} | Выручка: {total_rev_sum}₽\n"
    text += f"Средний ARPU по боту: <b>{total_arpu:.1f}₽</b>"

    # Telegram имеет лимит на длину сообщения (4096 символов).
    # Если каналов очень много, нужно разбить на части.
    if len(text) > 4000:
        # Обрезаем или отправляем файлом (для простоты обрежем конец)
        text = text[:4000] + "\n... (список обрезан)"

    await wait_msg.edit_text(text, parse_mode="HTML")



@router.message(Command("checksubs"))
async def cmd_check_subscribers(message: Message, bot: Bot):
    """Проверить, сколько людей реально подписаны (не заблокировали)"""
    if not is_admin(message.from_user.id):
        return
    import asyncio
    status_msg = await message.answer("🔄 Начинаю проверку активных подписчиков...\nЭто может занять время.")
    
    all_ids = await get_all_user_ids()
    total = len(all_ids)
    active = 0
    blocked = 0
    
    # Чтобы не видеть визуально процесс, используем send_chat_action (показывает "печатает...")
    # Это легальный способ проверить доступность лс без отправки сообщений
    
    for i, user_id in enumerate(all_ids):
        try:
            # Пытаемся отправить действие "печатает"
            await bot.send_chat_action(chat_id=user_id, action="typing")
            active += 1
            # Если в базе он был помечен как заблокировавший, разблокируем
            await update_block_status(user_id, 0)
            
        except TelegramForbiddenError:
            blocked += 1
            # Помечаем в базе как заблокировавшего
            await update_block_status(user_id, 1)
        except Exception:
            # Другие ошибки (аккаунт удален и т.д.) тоже считаем как "недоступен"
            blocked += 1
        
        # Обновляем статус каждые 100 пользователей
        if i % 100 == 0:
            await status_msg.edit_text(
                f"🔄 Проверено: {i}/{total}\n"
                f"✅ Живых: {active}\n"
                f"🚫 Блок: {blocked}"
            )
        
        # Очень важно: задержка, чтобы не схватить FloodWait от Телеграма
        # 30-40 проверок в секунду - безопасный предел для рассылок, но для chat_action можно быстрее
        await asyncio.sleep(0.035) 

    await status_msg.edit_text(
        f"📊 <b>Результат проверки:</b>\n\n"
        f"👥 Всего в базе: {total}\n"
        f"✅ <b>Активны: {active}</b> ({(active/total*100):.1f}%)\n"
        f"🚫 Заблокировали: {blocked} ({(blocked/total*100):.1f}%)",
        parse_mode="HTML"
    )

@router.message(Command("leads"))
async def cmd_leads_analysis(message: Message):
    """Анализ лидов: Source + Medium + Content"""
    if not is_admin(message.from_user.id):
        return
    
    wait_msg = await message.answer("📊 Собираю статистику...")
    
    async with db_system.pool.acquire() as conn:
        async with conn.cursor() as cursor:
            # 1. ОБЩАЯ СВОДКА
            await cursor.execute("""
                SELECT 
                    COUNT(*) as total,
                    SUM(CASE WHEN is_blocked = 0 THEN 1 ELSE 0 END) as active,
                    SUM(CASE WHEN is_blocked = 1 THEN 1 ELSE 0 END) as blocked
                FROM users
            """)
            total_users, total_active, total_blocked = await cursor.fetchone()

            # 2. ДЕТАЛЬНАЯ СТАТИСТИКА (Source + Medium + Content)
            utm_sql = """
                SELECT 
                    COALESCE(u.utm_source, 'organic') as source,
                    COALESCE(u.utm_medium, '-') as medium,
                    COALESCE(u.utm_content, '-') as content,
                    COUNT(DISTINCT u.user_id) as total,
                    COUNT(DISTINCT CASE WHEN u.is_blocked = 0 THEN u.user_id END) as active,
                    COUNT(DISTINCT CASE WHEN u.is_blocked = 1 THEN u.user_id END) as blocked,
                    COUNT(DISTINCT CASE WHEN s.id IS NOT NULL THEN u.user_id END) as creators,
                    COUNT(DISTINCT CASE WHEN p.status = 'succeeded' THEN u.user_id END) as payers
                FROM users u
                LEFT JOIN songs s ON u.user_id = s.user_id
                LEFT JOIN payments p ON u.user_id = p.user_id
                GROUP BY source, medium, content
                ORDER BY payers DESC, creators DESC, total DESC
                LIMIT 30
            """
            await cursor.execute(utm_sql)
            rows = await cursor.fetchall()

    # Формируем отчет
    active_percent = round((total_active / total_users * 100), 1) if total_users > 0 else 0
    
    text = f"📊 <b>Детальный анализ трафика</b>\n"
    text += f"Всего в базе: {total_users} (Живых: {active_percent}%)\n"
    text += "────────────────────\n"
    text += "Формат: <b>Source / Medium / Content</b>\n\n"

    if not rows:
        text += "Данных по меткам пока нет."
    
    for row in rows:
        source = row[0]
        medium = row[1]
        content = row[2]
        total = row[3]
        active = row[4]
        blocked = row[5] # Может пригодиться, если захочешь видеть кол-во блоков
        creators = row[6]
        payers = row[7]
        
        # Процент "живых" для конкретной связки
        quality_percent = int((active / total) * 100) if total > 0 else 0
        
        # Если меток нет (organic), пишем просто organic
        if source == 'organic':
            label = "🌿 Organic (без меток)"
        else:
            # Выводим метки компактно
            label = f"🏷 <b>{source}</b> / {medium} / {content}"

        text += f"{label}\n"
        text += f"   ├ Лиды: {total} (Живых: {quality_percent}%)\n"
        #text += f"   ├ 🎵 Тесты: {creators}\n"
        text += f"   └ 💰 Покупки: <b>{payers}</b>\n\n"

    if len(text) > 4000:
        text = text[:4000] + "...(обрезано)"

    await wait_msg.edit_text(text, parse_mode="HTML")

@router.message(Command("resetpromo"))
async def cmd_reset_promo(message: Message):
    """
    Сбросить промокод пользователю.
    Использование: /resetpromo ID КОД [deduct]
    Пример: /resetpromo 123456789 SALE249
    Пример со списанием песен: /resetpromo 123456789 FREE5 deduct
    """
    if not is_admin(message.from_user.id):
        return
    
    parts = message.text.split()
    
    if len(parts) < 3:
        await message.answer(
            "❌ <b>Использование:</b>\n"
            "<code>/resetpromo USER_ID PROMO_CODE [deduct]</code>\n\n"
            "Добавьте <code>deduct</code> в конце, если нужно списать песни с баланса.",
            parse_mode="HTML"
        )
        return
    
    try:
        user_id = int(parts[1])
        code = parts[2]
        # Если 4-м параметром написано "deduct" — спишем песни
        should_deduct = len(parts) > 3 and parts[3].lower() == "deduct"
        
        result = await reset_user_promo(user_id, code, deduct_songs=should_deduct)
        
        await message.answer(result["message"])
        
    except ValueError:
        await message.answer("❌ ID пользователя должен быть числом.")

@router.message(Command("ttp"))
async def cmd_time_to_purchase(message: Message):
    """Аналитика: Время от подписки до первой покупки"""
    if not is_admin(message.from_user.id):
        return

    wait_msg = await message.answer("⏳ Считаю среднее время конверсии...")
    
    data = await get_time_to_purchase_stats()
    
    if not data:
        await wait_msg.edit_text("🤷‍♂️ Пока нет ни одной продажи для анализа.")
        return

    # === РАСЧЕТЫ ===
    total_minutes = sum(item['diff_minutes'] for item in data)
    count = len(data)
    avg_minutes = total_minutes / count
    
    # Хелпер для красивого вывода времени
    def format_duration(minutes):
        if minutes < 1:
            return "меньше минуты ⚡️"
        
        delta = timedelta(minutes=minutes)
        days = delta.days
        hours = delta.seconds // 3600
        mins = (delta.seconds % 3600) // 60
        
        parts = []
        if days > 0: parts.append(f"{days} дн.")
        if hours > 0: parts.append(f"{hours} ч.")
        if mins > 0: parts.append(f"{mins} мин.")
        
        return " ".join(parts) if parts else f"{int(minutes)} мин."

    # === ФОРМИРОВАНИЕ ОТЧЕТА ===
    text = "📊 <b>Время до первой покупки (Time to Purchase)</b>\n\n"
    text += f"💰 Всего платящих: <b>{count}</b>\n"
    text += f"⏱ <b>Среднее время прогрева: {format_duration(avg_minutes)}</b>\n"
    text += "────────────────────\n\n"

    # Топ-5 самых быстрых (Импульсивные)
    text += "🚀 <b>Самые быстрые покупки:</b>\n"
    for item in data[:5]:
        user_link = f"<a href='tg://user?id={item['user_id']}'>{item['first_name'] or 'User'}</a>"
        time_str = format_duration(item['diff_minutes'])
        text += f"• {user_link}: {time_str}\n"

    text += "\n"

    # Топ-5 самых долгих (Долго думали)
    text += "🐢 <b>Самые долгие прогревы:</b>\n"
    for item in data[-5:]:
        user_link = f"<a href='tg://user?id={item['user_id']}'>{item['first_name'] or 'User'}</a>"
        time_str = format_duration(item['diff_minutes'])
        text += f"• {user_link}: {time_str}\n"

    await wait_msg.edit_text(text, parse_mode="HTML")

# ============ ОТПРАВИТЬ ЛИЧНОЕ СООБЩЕНИЕ ============

@router.message(Command("send"))
async def cmd_send_message(message: Message, bot: Bot):
    """
    Отправить сообщение конкретному пользователю.
    Использование: /send ID ТЕКСТ
    """
    if not is_admin(message.from_user.id):
        return

    # Разбиваем сообщение: /send ID Текст...
    args = message.text.split(maxsplit=2)
    
    if len(args) < 3:
        await message.answer(
            "❌ <b>Использование:</b>\n"
            "<code>/send ID ТЕКСТ СООБЩЕНИЯ</code>\n\n"
            "Пример:\n"
            "<code>/send 123456789 Привет, как дела?</code>",
            parse_mode="HTML"
        )
        return
    
    try:
        user_id = int(args[1])
        text_to_send = args[2]
        
        # Отправляем
        await bot.send_message(user_id, text_to_send, parse_mode="HTML")
        
        await message.answer(
            f"✅ <b>Сообщение отправлено!</b>\n"
            f"👤 Получатель: <code>{user_id}</code>\n"
            f"📨 Текст:\n{text_to_send}",
            parse_mode="HTML"
        )
        
    except ValueError:
        await message.answer("❌ ID должен быть числом.")
    except Exception as e:
        await message.answer(f"❌ Не удалось отправить (возможно, бот заблокирован):\n{e}")

@router.message(Command("export_users"))
async def cmd_export_users(message: Message, bot: Bot):
    """Выгрузка детальной статистики пользователей в CSV"""
    if not is_admin(message.from_user.id):
        return
    
    wait_msg = await message.answer("📊 Собираю данные для экспорта...")
    
    from database.db import get_detailed_user_stats
    
    try:
        users = await get_detailed_user_stats()
        
        if not users:
            await wait_msg.edit_text("❌ Нет данных для экспорта")
            return
        
        # Создаем CSV в памяти
        output = io.StringIO()
        
        # Заголовки (понятные названия)
        fieldnames = [
            'user_id', 'username', 'first_name', 
            'subscribed_at_msk', 'first_payment_at_msk', 'minutes_to_first_payment',
            'payments_count', 'total_spent_rub', 'songs_count', 'balance',
            'utm_source', 'utm_medium', 'utm_campaign',
            'has_draft', 'is_blocked'
        ]
        
        writer = csv.DictWriter(output, fieldnames=fieldnames, extrasaction='ignore')
        writer.writeheader()
        
        for user in users:
            # Переименовываем ключи для CSV
            row = {
                'user_id': user['user_id'],
                'username': user['username'] or '',
                'first_name': user['first_name'] or '',
                'subscribed_at_msk': user['subscribed_at'] or '',
                'first_payment_at_msk': user['first_payment_at'] or '',
                'minutes_to_first_payment': user['minutes_to_first_payment'] or '',
                'payments_count': user['payments_count'],
                'total_spent_rub': user['total_spent'],
                'songs_count': user['songs_count'],
                'balance': user['balance'],
                'utm_source': user['utm_source'] or '',
                'utm_medium': user['utm_medium'] or '',
                'utm_campaign': user['utm_campaign'] or '',
                'has_draft': user['has_draft'] or 0,
                'is_blocked': user['is_blocked'] or 0
            }
            writer.writerow(row)
        
        # Получаем содержимое
        csv_content = output.getvalue()
        output.close()
        
        # Создаем файл
        from aiogram.types import BufferedInputFile
        
        filename = f"users_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        file = BufferedInputFile(
            csv_content.encode('utf-8-sig'),  # utf-8-sig для корректного отображения в Excel
            filename=filename
        )
        
        await wait_msg.delete()
        
        # Краткая статистика
        total_users = len(users)
        paying_users = sum(1 for u in users if u['payments_count'] > 0)
        total_revenue = sum(u['total_spent'] for u in users)
        avg_time = [u['minutes_to_first_payment'] for u in users if u['minutes_to_first_payment']]
        avg_time_str = f"{round(sum(avg_time)/len(avg_time), 1)} мин" if avg_time else "—"
        
        await bot.send_document(
            chat_id=message.from_user.id,
            document=file,
            caption=(
                f"📊 <b>Экспорт пользователей (МСК)</b>\n\n"
                f"👥 Всего: {total_users}\n"
                f"💳 Платящих: {paying_users}\n"
                f"💰 Выручка: {total_revenue}₽\n"
                f"⏱ Среднее время до покупки: {avg_time_str}\n\n"
                f"📅 Дата: {datetime.now().strftime('%d.%m.%Y %H:%M')} МСК"
            ),
            parse_mode="HTML"
        )
        
    except Exception as e:
        import traceback
        await wait_msg.edit_text(f"❌ Ошибка экспорта: {e}\n\n{traceback.format_exc()[:500]}")

@router.message(Command("send_draft_promos"))
async def cmd_send_draft_promos(message: Message, bot: Bot):
    """Ручная отправка промокодов для старых черновиков"""
    if not is_admin(message.from_user.id):
        return
    
    wait_msg = await message.answer("📤 Ищу пользователей с черновиками старше 24ч...")
    
    from services.reminders import send_draft_promo_reminders
    
    sent_count = await send_draft_promo_reminders(bot)
    
    await wait_msg.edit_text(
        f"✅ <b>Готово!</b>\n\n"
        f"📨 Отправлено промокодов: {sent_count}",
        parse_mode="HTML"
    )

@router.message(Command("test_draft_promo"))
async def cmd_test_draft_promo(message: Message, bot: Bot):
    """Тестовая отправка промокода (игнорирует все условия)"""
    if not is_admin(message.from_user.id):
        return
    
    from database.db import get_draft, create_personal_promo
    from services.reminders import send_reminder, check_reminder_sent
    
    user_id = message.from_user.id
    
    # Просто берём черновик напрямую
    draft = await get_draft(user_id)
    
    if not draft or not draft.get("lyrics"):
        await message.answer(
            "❌ У тебя нет черновика с текстом.\n\n"
            "Создай песню через /song, дойди до генерации текста, но не генерируй."
        )
        return
    
    title = draft.get("song_title") or "Без названия"
    
    # Проверяем, отправляли ли уже
    already_sent = await check_reminder_sent(user_id, "draft_promo_24h", days=365)
    
    if already_sent:
        await message.answer(
            "⚠️ Тебе уже отправляли промо-напоминание.\n\n"
            "Чтобы сбросить, выполни в консоли:\n"
            f"<code>DELETE FROM reminders WHERE user_id = {user_id} AND reminder_type = 'draft_promo_24h';</code>",
            parse_mode="HTML"
        )
        return
    
    # Создаём промокод
    promo_code = await create_personal_promo(user_id, songs=2, discount_percent=50)
    
    if not promo_code:
        await message.answer("❌ Ошибка создания промокода")
        return
    
    # Отправляем сообщение
    promo_message = (
        "🎁 <b>Специальное предложение для тебя!</b>\n\n"
        f"Мы заметили, что ты начал создавать песню <b>«{title}»</b>, "
        "но так и не завершил.\n\n"
        "Держи персональный промокод на <b>скидку 50%</b>:\n"
        f"🎟 <code>{promo_code}</code>\n\n"
        "С ним ты получишь <b>2 песни</b> по цене одной!\n\n"
        "Введи код при оплате или нажми /promo_code"
    )
    
    success = await send_reminder(bot, user_id, promo_message, "draft_promo_24h")
    
    if success:
        # Уведомляем админов (кроме себя, чтобы не дублировать)
        from services.notifications import notify_admins
        from config import ADMIN_IDS
        
        for admin_id in ADMIN_IDS:
            if admin_id != user_id:  # Не отправляем себе дубль
                try:
                    await bot.send_message(
                        admin_id,
                        f"🎟 <b>Тестовый промокод отправлен</b>\n\n"
                        f"👤 Кому: <code>{user_id}</code> (сам админ)\n"
                        f"📝 Черновик: «{title[:30]}»\n"
                        f"🎁 Код: <code>{promo_code}</code>",
                        parse_mode="HTML"
                    )
                except:
                    pass
        
        await message.answer(
            f"✅ <b>Тест успешен!</b>\n\n"
            f"📝 Черновик: {title}\n"
            f"🎟 Промокод: <code>{promo_code}</code>",
            parse_mode="HTML"
        )
    else:
        await message.answer("❌ Ошибка отправки")

@router.message(Command("draft_promo_stats"))
async def cmd_draft_promo_stats(message: Message):
    """Полная статистика по черновикам"""
    if not is_admin(message.from_user.id):
        return
    
    from database.db import get_users_with_old_drafts, get_all_users_with_old_drafts
    from services.reminders import check_reminder_sent
    
    wait_msg = await message.answer("📊 Считаю...")
    
    # 1. Черновики 24+ часов БЕЗ песен (новички)
    users_no_songs = await get_users_with_old_drafts(hours=24)
    
    # 2. ВСЕ черновики 24+ часов (включая тех, у кого есть песни)
    users_all = await get_all_users_with_old_drafts(hours=24)
    
    # 3. Только те, у кого ЕСТЬ песни
    users_with_songs = [u for u in users_all if u.get("songs_count", 0) > 0]
    
    # Считаем кому уже отправляли
    async def count_not_sent(users_list):
        count = 0
        for u in users_list:
            if not await check_reminder_sent(u["user_id"], "draft_promo_24h", days=365):
                count += 1
        return count
    
    no_songs_will_receive = await count_not_sent(users_no_songs)
    with_songs_will_receive = await count_not_sent(users_with_songs)
    all_will_receive = await count_not_sent(users_all)
    
    text = f"📊 <b>Статистика черновиков 24+ часов</b>\n\n"
    
    text += f"<b>🆕 Новички (без песен):</b>\n"
    text += f"├ Всего: {len(users_no_songs)}\n"
    text += f"└ Получат промокод: <b>{no_songs_will_receive}</b>\n\n"
    
    text += f"<b>🎵 С песнями (возврат):</b>\n"
    text += f"├ Всего: {len(users_with_songs)}\n"
    text += f"└ Получат промокод: <b>{with_songs_will_receive}</b>\n\n"
    
    text += f"<b>📦 Все вместе:</b>\n"
    text += f"├ Всего: {len(users_all)}\n"
    text += f"└ Получат промокод: <b>{all_will_receive}</b>\n\n"
    
    text += "<b>Команды рассылки:</b>\n"
    text += "/broadcast_draft_new — только новичкам\n"
    text += "/broadcast_draft_old — только с песнями\n"
    text += "/broadcast_draft_all — всем"
    
    await wait_msg.edit_text(text, parse_mode="HTML")


@router.message(AdminStates.waiting_for_draft_broadcast)
async def process_broadcast_draft_promo(message: Message, state: FSMContext, bot: Bot):
    """Обработка подтверждения рассылки"""
    data = await state.get_data()
    expected_count = data.get("broadcast_count", 0)
    users = data.get("broadcast_users", [])
    audience_name = data.get("broadcast_audience", "Не указана")
    
    # Проверяем подтверждение
    expected_text = f"ПОДТВЕРЖДАЮ РАССЫЛКУ {expected_count}"
    
    if message.text.strip().upper() != expected_text.upper():
        if message.text == "/cancel":
            await state.clear()
            await message.answer("❌ Рассылка отменена")
            return
        
        await message.answer(
            f"❌ Неверное подтверждение.\n\n"
            f"Отправь: <code>{expected_text}</code>\n"
            f"Или /cancel для отмены",
            parse_mode="HTML"
        )
        return
    
    await state.clear()
    
    # Запускаем рассылку
    from database.db import create_personal_promo
    from services.reminders import send_reminder, DRAFT_PROMO_REMINDER
    
    progress_msg = await message.answer(f"📤 Отправка... 0/{len(users)}")
    
    sent_count = 0
    failed_count = 0
    
    for i, user in enumerate(users):
        user_id = user["user_id"]
        title = user.get("song_title") or "Без названия"
        
        # Создаём промокод
        promo_code = await create_personal_promo(user_id, songs=2, discount_percent=50)
        
        if not promo_code:
            failed_count += 1
            continue
        
        # Формируем сообщение
        promo_message = DRAFT_PROMO_REMINDER["message"].format(
            title=title,
            promo_code=promo_code
        )
        
        # Отправляем
        success = await send_reminder(bot, user_id, promo_message, "draft_promo_24h")
        
        if success:
            sent_count += 1
        else:
            failed_count += 1
        
        # Обновляем прогресс каждые 10 сообщений
        if (i + 1) % 10 == 0:
            try:
                await progress_msg.edit_text(f"📤 Отправка... {i + 1}/{len(users)}")
            except:
                pass
        
        await asyncio.sleep(0.5)
    
    # Итоговый отчёт
    await progress_msg.delete()
    
    await message.answer(
        f"✅ <b>Рассылка завершена!</b>\n\n"
        f"🎯 Аудитория: {audience_name}\n"
        f"📨 Отправлено: {sent_count}\n"
        f"❌ Ошибок: {failed_count}\n"
        f"📊 Всего: {len(users)}",
        parse_mode="HTML"
    )

@router.message(Command("broadcast_draft_new"))
async def cmd_broadcast_draft_new(message: Message, state: FSMContext):
    """Рассылка новичкам (без песен)"""
    if not is_admin(message.from_user.id):
        return
    await _prepare_broadcast(message, state, audience="new")


@router.message(Command("broadcast_draft_old"))
async def cmd_broadcast_draft_old(message: Message, state: FSMContext):
    """Рассылка пользователям с песнями"""
    if not is_admin(message.from_user.id):
        return
    await _prepare_broadcast(message, state, audience="old")


@router.message(Command("broadcast_draft_all"))
async def cmd_broadcast_draft_all(message: Message, state: FSMContext):
    """Рассылка всем с черновиками"""
    if not is_admin(message.from_user.id):
        return
    await _prepare_broadcast(message, state, audience="all")


async def _prepare_broadcast(message: Message, state: FSMContext, audience: str):
    """Подготовка рассылки с выбором аудитории"""
    from database.db import get_users_with_old_drafts, get_all_users_with_old_drafts
    from services.reminders import check_reminder_sent
    
    wait_msg = await message.answer("📊 Собираю данные...")
    
    # Получаем нужную аудиторию
    if audience == "new":
        users_raw = await get_users_with_old_drafts(hours=24)
        audience_name = "🆕 Новички (без песен)"
    elif audience == "old":
        all_users = await get_all_users_with_old_drafts(hours=24)
        users_raw = [u for u in all_users if u.get("songs_count", 0) > 0]
        audience_name = "🎵 С песнями (возврат)"
    else:  # all
        users_raw = await get_all_users_with_old_drafts(hours=24)
        audience_name = "📦 Все с черновиками"
    
    # Фильтруем тех, кому уже отправляли
    will_receive = []
    already_sent = 0
    
    for user in users_raw:
        user_id = user["user_id"]
        if await check_reminder_sent(user_id, "draft_promo_24h", days=365):
            already_sent += 1
        else:
            will_receive.append(user)
    
    if not will_receive:
        await wait_msg.edit_text(
            f"📭 <b>Некому отправлять</b>\n\n"
            f"Аудитория: {audience_name}\n"
            f"Всего в выборке: {len(users_raw)}\n"
            f"Уже получали: {already_sent}\n"
            f"Осталось: 0",
            parse_mode="HTML"
        )
        return
    
    # Показываем превью
    text = f"📤 <b>Рассылка промокодов</b>\n\n"
    text += f"🎯 Аудитория: {audience_name}\n"
    text += f"📝 Всего в выборке: {len(users_raw)}\n"
    text += f"⏭ Уже получали: {already_sent}\n"
    text += f"✅ <b>Получат промокод: {len(will_receive)}</b>\n\n"
    
    # Показываем первых 10
    text += "<b>Примеры получателей:</b>\n"
    for u in will_receive[:10]:
        name = u.get("first_name") or u.get("username") or f"ID:{u['user_id']}"
        title = (u.get("song_title") or "Без названия")[:20]
        songs = u.get("songs_count", 0)
        songs_badge = f" 🎵{songs}" if songs > 0 else ""
        text += f"• {name}{songs_badge} — «{title}»\n"
    
    if len(will_receive) > 10:
        text += f"... и ещё {len(will_receive) - 10} чел.\n"
    
    text += f"\n⚠️ <b>Для подтверждения отправь:</b>\n"
    text += f"<code>ПОДТВЕРЖДАЮ РАССЫЛКУ {len(will_receive)}</code>\n\n"
    text += f"Или /cancel для отмены"
    
    # Сохраняем данные для подтверждения
    await state.update_data(
        broadcast_users=will_receive,
        broadcast_count=len(will_receive),
        broadcast_audience=audience_name
    )
    await state.set_state(AdminStates.waiting_for_draft_broadcast)
    
    await wait_msg.edit_text(text, parse_mode="HTML")

# ============ AI МОДЕЛИ: СТАТУС И УПРАВЛЕНИЕ ============

@router.message(Command("ai_status"))
async def cmd_ai_status(message: Message):
    """Показать статус AI моделей"""
    if not is_admin(message.from_user.id):
        return
    
    from services.ai_manager import (
        get_current_model_info, 
        OPENAI_FALLBACK_MODELS,
        openai_client
    )
    from config import AI_PROVIDER, GEMINI_MODEL
    
    current_model, uses_completion = get_current_model_info()
    
    # Формируем список моделей с отметкой текущей
    models_list = ""
    for i, (model_name, uses_new_param) in enumerate(OPENAI_FALLBACK_MODELS, 1):
        if model_name == current_model:
            models_list += f"  <b>→ {i}. {model_name}</b> ✅ (активна)\n"
        else:
            models_list += f"     {i}. {model_name}\n"
    
    param_type = "max_completion_tokens" if uses_completion else "max_tokens"
    
    text = f"""🤖 <b>Статус AI моделей</b>

<b>Текущий провайдер:</b> {AI_PROVIDER}

<b>OpenAI:</b>
├ Активная модель: <code>{current_model}</code>
├ Параметр токенов: <code>{param_type}</code>
└ Цепочка fallback:
{models_list}
<b>Gemini (резерв):</b>
└ Модель: <code>{GEMINI_MODEL}</code>

<b>Команды управления:</b>
/ai_reset — сбросить на gpt-5.1
/ai_set MODEL — установить модель вручную

<i>При ошибке лимита бот автоматически переключается на следующую модель в списке.</i>"""
    
    await message.answer(text, parse_mode="HTML")


@router.message(Command("ai_reset"))
async def cmd_ai_reset(message: Message):
    """Сбросить модель на лучшую (gpt-5.1)"""
    if not is_admin(message.from_user.id):
        return
    
    from services.ai_manager import set_current_model, OPENAI_FALLBACK_MODELS
    
    # Берём первую модель из списка (лучшую)
    best_model, uses_completion = OPENAI_FALLBACK_MODELS[0]
    set_current_model(best_model, uses_completion)
    
    await message.answer(
        f"✅ <b>Модель сброшена!</b>\n\n"
        f"Активная модель: <code>{best_model}</code>",
        parse_mode="HTML"
    )


@router.message(Command("ai_set"))
async def cmd_ai_set(message: Message):
    """Установить модель вручную"""
    if not is_admin(message.from_user.id):
        return
    
    from services.ai_manager import set_current_model, OPENAI_FALLBACK_MODELS
    
    args = message.text.split()
    
    if len(args) < 2:
        models_list = "\n".join([f"• <code>{m[0]}</code>" for m in OPENAI_FALLBACK_MODELS])
        await message.answer(
            f"❌ <b>Укажи модель!</b>\n\n"
            f"Использование: <code>/ai_set MODEL</code>\n\n"
            f"Доступные модели:\n{models_list}",
            parse_mode="HTML"
        )
        return
    
    requested_model = args[1].strip()
    
    # Ищем модель в списке
    found = None
    for model_name, uses_completion in OPENAI_FALLBACK_MODELS:
        if model_name.lower() == requested_model.lower():
            found = (model_name, uses_completion)
            break
    
    if not found:
        models_list = "\n".join([f"• <code>{m[0]}</code>" for m in OPENAI_FALLBACK_MODELS])
        await message.answer(
            f"❌ <b>Модель не найдена!</b>\n\n"
            f"Доступные модели:\n{models_list}",
            parse_mode="HTML"
        )
        return
    
    model_name, uses_completion = found
    set_current_model(model_name, uses_completion)
    
    await message.answer(
        f"✅ <b>Модель установлена!</b>\n\n"
        f"Активная модель: <code>{model_name}</code>",
        parse_mode="HTML"
    )


@router.message(Command("ai_test"))
async def cmd_ai_test(message: Message):
    """Тестовый запрос к текущей AI модели"""
    if not is_admin(message.from_user.id):
        return
    
    from services.ai_manager import get_current_model_info, generate_with_openai
    from services.openai_service import _notify_admins_callback
    
    current_model, _ = get_current_model_info()
    
    wait_msg = await message.answer(
        f"🧪 Тестирую модель <code>{current_model}</code>...",
        parse_mode="HTML"
    )
    
    try:
        result, error = await generate_with_openai(
            system_prompt="Ты — помощник. Отвечай кратко.",
            user_prompt="Скажи 'Привет! Я работаю.' и назови свою модель.",
            notify_callback=_notify_admins_callback
        )
        
        # Проверяем, была ли ошибка и fallback
        new_model, _ = get_current_model_info()
        
        if error:
            await wait_msg.edit_text(
                f"⚠️ <b>Тест с ошибкой (fallback сработал)</b>\n\n"
                f"Исходная модель: <code>{current_model}</code>\n"
                f"Текущая модель: <code>{new_model}</code>\n"
                f"Ошибка: {error.error_type}\n\n"
                f"<b>Ответ:</b>\n{result[:500]}",
                parse_mode="HTML"
            )
        else:
            await wait_msg.edit_text(
                f"✅ <b>Тест успешен!</b>\n\n"
                f"Модель: <code>{new_model}</code>\n\n"
                f"<b>Ответ:</b>\n{result[:500]}",
                parse_mode="HTML"
            )
            
    except Exception as e:
        await wait_msg.edit_text(
            f"❌ <b>Тест провален!</b>\n\n"
            f"Все модели недоступны.\n"
            f"Ошибка: {str(e)[:200]}",
            parse_mode="HTML"
        )

@router.message(Command("test_metrica"))
async def cmd_test_metrica(message: Message):
    """Тестовая отправка конверсии в Метрику"""
    if not is_admin(message.from_user.id):
        return
    
    from services.yandex_api import metrica
    from config import YANDEX_OAUTH_TOKEN, YANDEX_METRICA_ID
    
    await message.answer(
        f"🧪 <b>Тест Яндекс.Метрики</b>\n\n"
        f"Token exists: {bool(YANDEX_OAUTH_TOKEN)}\n"
        f"Counter ID: {YANDEX_METRICA_ID}\n\n"
        f"Отправляю тестовую конверсию...",
        parse_mode="HTML"
    )
    
    try:
        await metrica.upload_conversion(
            client_id=str(message.from_user.id),
            goal_name="payment",
            price=1.0  # Тестовая сумма 1 рубль
        )
        
        await message.answer(
            "✅ Запрос отправлен!\n\n"
            "Проверь:\n"
            "1. Логи бота\n"
            "2. Файл debug_conversion_*.csv в папке бота\n"
            "3. Метрику через 2-3 часа"
        )
        
    except Exception as e:
        await message.answer(f"❌ Ошибка: {e}")

# ============ УПРАВЛЕНИЕ ПЕСНЯМИ ПОЛЬЗОВАТЕЛЕЙ ============

@router.message(Command("user_songs"))
async def cmd_user_songs(message: Message):
    """Посмотреть песни пользователя"""
    if not is_admin(message.from_user.id):
        return
    
    args = message.text.split()
    
    if len(args) < 2:
        await message.answer(
            "❌ <b>Укажи ID пользователя!</b>\n\n"
            "Использование: <code>/user_songs USER_ID</code>\n"
            "Пример: <code>/user_songs 288559694</code>",
            parse_mode="HTML"
        )
        return
    
    try:
        user_id = int(args[1])
    except ValueError:
        await message.answer("❌ ID должен быть числом")
        return
    
    from database.db import get_user_songs, get_user
    
    user = await get_user(user_id)
    songs = await get_user_songs(user_id, limit=20)
    
    if not user:
        await message.answer(f"❌ Пользователь {user_id} не найден")
        return
    
    if not songs:
        await message.answer(
            f"👤 <b>{user.get('first_name', 'Пользователь')}</b> (ID: {user_id})\n\n"
            f"🎵 Песен: 0",
            parse_mode="HTML"
        )
        return
    
    text = f"👤 <b>{user.get('first_name', 'Пользователь')}</b> (ID: {user_id})\n"
    text += f"🎵 Песен: {len(songs)}\n\n"
    
    for song in songs:
        song_id = song.get('id')
        title = song.get('title', 'Без названия')[:30]
        created = song.get('created_at', '')
        if isinstance(created, datetime):
            created = created.strftime('%Y-%m-%d')
        else:
            created = str(created)[:10]
            
        has_file = "✅" if song.get('file_path') else "❌"
        
        text += f"{has_file} <b>#{song_id}</b> {title}\n"
        text += f"   📅 {created}\n"
    
    text += f"\n<b>Команды:</b>\n"
    text += f"<code>/send_song SONG_ID USER_ID</code> — отправить песню"
    
    await message.answer(text, parse_mode="HTML")


@router.message(Command("send_song"))
async def cmd_send_song(message: Message, bot: Bot):
    """Отправить песню пользователю (с обновлением ссылок)"""
    if not is_admin(message.from_user.id):
        return
    
    args = message.text.split()
    
    if len(args) < 3:
        await message.answer(
            "❌ <b>Укажи ID песни и ID пользователя!</b>\n\n"
            "Использование: <code>/send_song SONG_ID USER_ID</code>\n"
            "Пример: <code>/send_song 15 288559694</code>",
            parse_mode="HTML"
        )
        return
    
    try:
        song_id = int(args[1])
        user_id = int(args[2])
    except ValueError:
        await message.answer("❌ ID должны быть числами")
        return
    
    # Импортируем нужные функции
    from database.db import get_song
    from services.suno_service import check_music_status
    from aiogram.types import URLInputFile, BufferedInputFile
    
    # 1. Получаем песню из базы
    song = await get_song(song_id)
    
    if not song:
        await message.answer(f"❌ Песня #{song_id} не найдена")
        return
    
    status_msg = await message.answer("🔄 Проверяю актуальность ссылок в Suno...")

    # 2. Пытаемся обновить ссылки через Suno API
    file_path_1 = song.get('file_path')
    file_path_2 = song.get('file_path_2')
    suno_task_id = song.get('suno_task_id')

    is_local_1 = file_path_1 and "narepite.site" in file_path_1
    is_local_2 = file_path_2 and "narepite.site" in file_path_2

    if suno_task_id and (not is_local_1 or not is_local_2):
        try:
            # Запрашиваем свежие данные у Suno
            fresh_data = await check_music_status(suno_task_id)
            
            if fresh_data.get("status") == "completed" and fresh_data.get("songs"):
                songs_data = fresh_data["songs"]
                
                # Извлекаем новые ссылки
                new_url_1 = songs_data[0].get("audio_url") if len(songs_data) > 0 else None
                new_url_2 = songs_data[1].get("audio_url") if len(songs_data) > 1 else None
                
                # Если ссылки изменились или их не было — обновляем в БД
                if new_url_1 and (new_url_1 != file_path_1 or new_url_2 != file_path_2):
                    await update_song_paths(song_id, new_url_1, new_url_2)
                    file_path_1 = new_url_1
                    file_path_2 = new_url_2
                    await status_msg.edit_text("✅ Ссылки обновлены! Отправляю файлы...")
                else:
                    await status_msg.edit_text("✅ Ссылки актуальны. Отправляю...")
            else:
                await status_msg.edit_text("⚠️ Не удалось обновить ссылки (Suno вернул ошибку или статус не completed). Пробую старые...")
        except Exception as e:
            await status_msg.edit_text(f"⚠️ Ошибка API Suno: {e}. Пробую старые ссылки...")
    else:
        await status_msg.edit_text("ℹ️ Нет Task ID, использую ссылки из базы...")

    # 3. Отправка (используем актуальные file_path_1 и file_path_2)
    title = song.get('title', 'Без названия')
    
    if not file_path_1 and not file_path_2:
        await message.answer(f"❌ У песни #{song_id} нет аудио файлов даже после проверки.")
        return
    
    try:
        await bot.send_message(
            user_id,
            f"🎵 <b>Ваша песня готова!</b>\n\n"
            f"Название: {title}\n\n"
            f"<i>Приносим извинения за задержку!</i>",
            parse_mode="HTML"
        )
        
        # Отправляем аудио
        for i, file_path in enumerate([file_path_1, file_path_2], 1):
            if file_path:
                try:
                    # Попытка 1: Отправка по прямой ссылке
                    audio_file = URLInputFile(file_path, filename=f"{title}_{i}.mp3")
                    await bot.send_audio(
                        chat_id=user_id,
                        audio=audio_file,
                        title=f"{title} (вариант {i})",
                        performer="На Репите"
                    )
                except Exception as e:
                    # Попытка 2: Скачивание и загрузка
                    try:
                        from services.suno_service import download_audio
                        file_bytes = await download_audio(file_path)
                        
                        if file_bytes:
                            audio_file = BufferedInputFile(file_bytes, filename=f"{title}_{i}.mp3")
                            await bot.send_audio(
                                chat_id=user_id,
                                audio=audio_file,
                                title=f"{title} (вариант {i})",
                                performer="На Репите"
                            )
                        else:
                            raise Exception("Не удалось скачать файл")     
                    except Exception as e2:
                        await bot.send_message(user_id, f"🎵 Вариант {i} (ссылка): {file_path}")
        
        await message.answer(
            f"✅ <b>Песня отправлена!</b>\n\n"
            f"🎵 #{song_id} «{title}»\n"
            f"👤 Получатель: {user_id}",
            parse_mode="HTML"
        )
        
    except Exception as e:
        await message.answer(f"❌ Ошибка отправки: {e}")


@router.message(Command("song_info"))
async def cmd_song_info(message: Message):
    """Детальная информация о песне"""
    if not is_admin(message.from_user.id):
        return
    
    args = message.text.split()
    
    if len(args) < 2:
        await message.answer(
            "❌ <b>Укажи ID песни!</b>\n\n"
            "Использование: <code>/song_info SONG_ID</code>",
            parse_mode="HTML"
        )
        return
    
    try:
        song_id = int(args[1])
    except ValueError:
        await message.answer("❌ ID должен быть числом")
        return
    
    from database.db import get_song
    
    song = await get_song(song_id)
    
    if not song:
        await message.answer(f"❌ Песня #{song_id} не найдена")
        return
    
    text = f"🎵 <b>Песня #{song_id}</b>\n\n"
    text += f"📝 Название: {song.get('title', 'Без названия')}\n"
    text += f"👤 User ID: <code>{song.get('user_id')}</code>\n"
    text += f"🎭 Повод: {song.get('occasion', '-')}\n"
    text += f"🎸 Жанр: {song.get('genre', '-')}\n"
    text += f"📅 Создана: {song.get('created_at', '-')}\n\n"
    
    text += f"<b>Файлы:</b>\n"
    text += f"🔗 Вариант 1: {(song.get('file_path') or '❌ Нет')[:50]}\n"
    text += f"🔗 Вариант 2: {(song.get('file_path_2') or '❌ Нет')[:50]}\n"
    text += f"🔗 Минусовка: {(song.get('instrumental_path') or '❌ Нет')[:50]}\n\n"
    
    text += f"<b>Suno:</b>\n"
    text += f"Task ID: <code>{song.get('suno_task_id', '-')}</code>\n"
    text += f"Audio ID 1: <code>{song.get('audio_id_1', '-')}</code>\n"
    text += f"Audio ID 2: <code>{song.get('audio_id_2', '-')}</code>\n"
    
    await message.answer(text, parse_mode="HTML")

@router.message(Command("dynamics"))
async def cmd_dynamics(message: Message):
    """Динамика: пользователи, оплаты, выручка по дням"""
    if not is_admin(message.from_user.id):
        return
    
    wait_msg = await message.answer("📊 Собираю статистику...")
    
    async with db_system.pool.acquire() as conn:
        async with conn.cursor() as cursor:
            # === ПОЛЬЗОВАТЕЛИ ЗА 7 ДНЕЙ ===
            # В MySQL используем CONVERT_TZ для смещения на +3 часа (МСК)
            # Если база в UTC: CONVERT_TZ(created_at, '+00:00', '+08:00')
            users_sql = """
                SELECT 
                    DATE(CONVERT_TZ(created_at, '+00:00', '+08:00')) as day,
                    COUNT(*) as count
                FROM users
                WHERE created_at >= DATE_SUB(NOW(), INTERVAL 30 DAY)
                GROUP BY day
                ORDER BY day DESC
            """
            await cursor.execute(users_sql)
            users_by_day = await cursor.fetchall()
            
            # Всего за неделю
            await cursor.execute("""
                SELECT COUNT(*) FROM users 
                WHERE created_at >= DATE_SUB(NOW(), INTERVAL 30 DAY)
            """)
            users_week_total = (await cursor.fetchone())[0]
            
            # === ОПЛАТЫ ЗА 30 ДНЕЙ ===
            payments_sql = """
                SELECT 
                    DATE(CONVERT_TZ(created_at, '+00:00', '+08:00')) as day,
                    COUNT(*) as count,
                    SUM(CAST(amount AS SIGNED)) as revenue
                FROM payments
                WHERE status = 'succeeded'
                AND created_at >= DATE_SUB(NOW(), INTERVAL 30 DAY)
                GROUP BY day
                ORDER BY day DESC
            """
            await cursor.execute(payments_sql)
            payments_by_day = await cursor.fetchall()
            
            # Итоги за 30 дней
            await cursor.execute("""
                SELECT 
                    COUNT(*) as count,
                    SUM(CAST(amount AS SIGNED)) as revenue
                FROM payments
                WHERE status = 'succeeded'
                AND created_at >= DATE_SUB(NOW(), INTERVAL 30 DAY)
            """)
            row = await cursor.fetchone()
            payments_30d_count = row[0] or 0
            payments_30d_revenue = row[1] or 0
            
            # Итоги за 7 дней
            await cursor.execute("""
                SELECT 
                    COUNT(*) as count,
                    SUM(CAST(amount AS SIGNED)) as revenue
                FROM payments
                WHERE status = 'succeeded'
                AND created_at >= DATE_SUB(NOW(), INTERVAL 7 DAY)
            """)
            row = await cursor.fetchone()
            payments_7d_count = row[0] or 0
            payments_7d_revenue = row[1] or 0

    # === ФОРМИРУЕМ ОТЧЁТ ===
    
    text = "📊 <b>Динамика (МСК)</b>\n\n"
    
    # --- Пользователи за неделю ---
    text += "👥 <b>Новые пользователи (30 дней):</b>\n"
    text += f"   Всего: <b>{users_week_total}</b>\n\n"
    
    if users_by_day:
        for day, count in users_by_day:
            text += f"   {day}: <b>{count}</b>\n"
    else:
        text += "   Нет данных\n"
    
    text += "\n"
    
    # --- Оплаты за 30 дней ---
    text += "💰 <b>Оплаты (30 дней):</b>\n"
    text += f"   Всего: <b>{payments_30d_count}</b> шт. на <b>{payments_30d_revenue:,}₽</b>\n"
    text += f"   За 7 дней: <b>{payments_7d_count}</b> шт. на <b>{payments_7d_revenue:,}₽</b>\n\n"
    
    if payments_by_day:
        text += "   <b>По дням:</b>\n"
        for day, count, revenue in payments_by_day[:14]:  # Последние 14 дней
            revenue = revenue or 0
            text += f"   {day}: {count} шт. — {revenue:,}₽\n"
    else:
        text += "   Нет оплат\n"
    
    # --- Средние показатели ---
    text += "\n📈 <b>Средние показатели:</b>\n"
    
    if users_week_total > 0:
        avg_users_day = users_week_total / 30
        text += f"   👥 Юзеров в день: ~{avg_users_day:.1f}\n"
    
    if payments_30d_count > 0:
        avg_check = payments_30d_revenue / payments_30d_count
        text += f"   💵 Средний чек: {avg_check:.0f}₽\n"
        
        avg_payments_day = payments_30d_count / 30
        text += f"   💳 Оплат в день: ~{avg_payments_day:.1f}\n"
        
        avg_revenue_day = payments_30d_revenue / 30
        text += f"   📊 Выручка в день: ~{avg_revenue_day:.0f}₽\n"
    
    await wait_msg.edit_text(text, parse_mode="HTML")


@router.message(Command("weekly"))
async def cmd_weekly_report(message: Message):
    """Краткий недельный отчёт"""
    if not is_admin(message.from_user.id):
        return
    
    async with db_system.pool.acquire() as conn:
        async with conn.cursor() as cursor:
            # Эта неделя (последние 7 дней)
            await cursor.execute("""
                SELECT COUNT(*) FROM users 
                WHERE created_at >= DATE_SUB(NOW(), INTERVAL 7 DAY)
            """)
            users_this_week = (await cursor.fetchone())[0]
            
            # Прошлая неделя (с 14 до 7 дней назад)
            await cursor.execute("""
                SELECT COUNT(*) FROM users 
                WHERE created_at >= DATE_SUB(NOW(), INTERVAL 14 DAY)
                AND created_at < DATE_SUB(NOW(), INTERVAL 7 DAY)
            """)
            users_last_week = (await cursor.fetchone())[0]
            
            # Оплаты эта неделя
            await cursor.execute("""
                SELECT COUNT(*), SUM(CAST(amount AS SIGNED)) FROM payments
                WHERE status = 'succeeded'
                AND created_at >= DATE_SUB(NOW(), INTERVAL 7 DAY)
            """)
            row = await cursor.fetchone()
            payments_this_week = row[0] or 0
            revenue_this_week = row[1] or 0
            
            # Оплаты прошлая неделя
            await cursor.execute("""
                SELECT COUNT(*), SUM(CAST(amount AS SIGNED)) FROM payments
                WHERE status = 'succeeded'
                AND created_at >= DATE_SUB(NOW(), INTERVAL 14 DAY)
                AND created_at < DATE_SUB(NOW(), INTERVAL 7 DAY)
            """)
            row = await cursor.fetchone()
            payments_last_week = row[0] or 0
            revenue_last_week = row[1] or 0
            
            # Песни эта неделя
            await cursor.execute("""
                SELECT COUNT(*) FROM songs 
                WHERE created_at >= DATE_SUB(NOW(), INTERVAL 7 DAY)
            """)
            songs_this_week = (await cursor.fetchone())[0]
            
            # Песни прошлая неделя
            await cursor.execute("""
                SELECT COUNT(*) FROM songs 
                WHERE created_at >= DATE_SUB(NOW(), INTERVAL 14 DAY)
                AND created_at < DATE_SUB(NOW(), INTERVAL 7 DAY)
            """)
            songs_last_week = (await cursor.fetchone())[0]
    
    # Вычисляем изменения
    def diff_str(current, previous):
        if previous == 0:
            return "🆕" if current > 0 else "—"
        change = ((current - previous) / previous) * 100
        if change > 0:
            return f"📈 +{change:.0f}%"
        elif change < 0:
            return f"📉 {change:.0f}%"
        else:
            return "➡️ 0%"
    
    users_diff = diff_str(users_this_week, users_last_week)
    payments_diff = diff_str(payments_this_week, payments_last_week)
    revenue_diff = diff_str(revenue_this_week, revenue_last_week)
    songs_diff = diff_str(songs_this_week, songs_last_week)
    
    text = f"""📊 <b>Недельный отчёт (МСК)</b>

👥 <b>Пользователи:</b>
   Эта неделя: <b>{users_this_week}</b>
   Прошлая: {users_last_week}
   {users_diff}

💰 <b>Оплаты:</b>
   Эта неделя: <b>{payments_this_week}</b> шт.
   Прошлая: {payments_last_week} шт.
   {payments_diff}

💵 <b>Выручка:</b>
   Эта неделя: <b>{revenue_this_week:,}₽</b>
   Прошлая: {revenue_last_week:,}₽
   {revenue_diff}

🎵 <b>Песни:</b>
   Эта неделя: <b>{songs_this_week}</b>
   Прошлая: {songs_last_week}
   {songs_diff}"""
    
    await message.answer(text, parse_mode="HTML")

@router.message(Command("demo_stats"))
async def demo_stats(message: Message):
    """Статистика демо-песен"""
    if message.from_user.id not in ADMIN_IDS:
        return
    
    async with db_system.pool.acquire() as conn:
        async with conn.cursor() as cursor:
            # Общая статистика
            await cursor.execute("""
                SELECT 
                    COUNT(*) as total,
                    SUM(is_claimed) as claimed
                FROM demo_songs
            """)
            row = await cursor.fetchone()
            total_demos = row[0] or 0
            claimed_demos = row[1] or 0
            
            # Уникальные пользователи
            await cursor.execute("SELECT COUNT(DISTINCT user_id) FROM demo_songs")
            unique_users = (await cursor.fetchone())[0]
            
            # Пользователи, которые оплатили после демо
            await cursor.execute("""
                SELECT COUNT(DISTINCT d.user_id)
                FROM demo_songs d
                JOIN payments p ON d.user_id = p.user_id AND p.status = 'succeeded'
                WHERE p.created_at > d.created_at
            """)
            paid_after_demo = (await cursor.fetchone())[0]
            
            # Пользователи, которые сгенерировали полную песню после демо
            await cursor.execute("""
                SELECT COUNT(DISTINCT d.user_id)
                FROM demo_songs d
                JOIN songs s ON d.user_id = s.user_id
                WHERE s.created_at > d.created_at
            """)
            generated_full = (await cursor.fetchone())[0]
            
            # По дням (последние 7 дней)
            await cursor.execute("""
                SELECT 
                    DATE(CONVERT_TZ(created_at, '+00:00', '+08:00')) as date,
                    COUNT(*) as demos,
                    SUM(is_claimed) as claimed
                FROM demo_songs
                WHERE created_at >= DATE_SUB(NOW(), INTERVAL 7 DAY)
                GROUP BY date
                ORDER BY date DESC
            """)
            daily = await cursor.fetchall()
    
    conversion = round(100 * claimed_demos / total_demos, 1) if total_demos > 0 else 0
    paid_conversion = round(100 * paid_after_demo / unique_users, 1) if unique_users > 0 else 0
    
    text = (
        "📊 <b>Статистика демо-песен</b>\n\n"
        f"Всего демо: {total_demos}\n"
        f"Разблокировано: {claimed_demos}\n"
        f"Конверсия разблокировки: {conversion}%\n\n"
        f"👥 Уникальных пользователей: {unique_users}\n"
        f"💳 Оплатили после демо: {paid_after_demo} ({paid_conversion}%)\n"
        f"🎵 Сгенерировали полную: {generated_full}\n\n"
        "<b>По дням:</b>\n"
    )
    
    for row in daily:
        # aiomysql возвращает кортежи (date, demos, claimed)
        date, demos, claimed = row
        claimed = claimed or 0
        pct = round(100 * claimed / demos, 0) if demos > 0 else 0
        text += f"{date}: {demos} демо, {claimed} разблок. ({pct}%)\n"
    
    await message.answer(text, parse_mode="HTML")


# ============ КОМАНДЫ РАССЫЛКИ ============

@router.message(Command("test_video"))
async def cmd_test_video_broadcast(message: Message):
    """Тест видео (только себе)"""
    if not is_admin(message.from_user.id): return
    if not message.reply_to_message or not message.reply_to_message.video:
        await message.answer("❌ Ответь на видео!")
        return

    video_id = message.reply_to_message.video.file_id
    caption = message.reply_to_message.caption or ""

    await message.answer("📤 Тестовая отправка...")
    try:
        await message.bot.send_video(message.from_user.id, video=video_id, caption=caption, parse_mode="HTML")
    except Exception as e:
        await message.answer(f"❌ Ошибка: {e}")


@router.message(Command("broadcast_video"))
async def cmd_real_video_broadcast(message: Message, state: FSMContext):
    """Запрос на рассылку видео"""
    if not is_admin(message.from_user.id): return
    if not message.reply_to_message or not message.reply_to_message.video:
        await message.answer("❌ Ответь на видео!")
        return

    # Сохраняем данные
    await state.update_data(
        broadcast_video_id=message.reply_to_message.video.file_id,
        broadcast_caption=message.reply_to_message.caption
    )
    
    await message.answer(
        "⚠️ <b>ПОДТВЕРЖДЕНИЕ РАССЫЛКИ ВИДЕО</b>\n\n"
        "Отправь: <code>ПОДТВЕРЖДАЮ ВИДЕО</code>\n"
        "Или /cancel для отмены.",
        parse_mode="HTML"
    )
    # Ставим СПЕЦИАЛЬНОЕ состояние, чтобы не путать с текстом
    await state.set_state(AdminStates.waiting_for_video_broadcast_confirm)


@router.message(AdminStates.waiting_for_video_broadcast_confirm)
async def process_video_confirm(message: Message, state: FSMContext, bot: Bot):
    """Обработка подтверждения видео-рассылки"""
    
    if message.text != "ПОДТВЕРЖДАЮ ВИДЕО":
        if message.text == "/cancel":
            await state.clear()
            await message.answer("❌ Отменено")
            return
        await message.answer("❌ Напиши <code>ПОДТВЕРЖДАЮ ВИДЕО</code> или /cancel", parse_mode="HTML")
        return

    data = await state.get_data()
    video_id = data.get("broadcast_video_id")
    caption = data.get("broadcast_caption")
    
    await state.clear()
    
    if not video_id:
        await message.answer("❌ Ошибка данных. Повтори /broadcast_video")
        return

    # Считаем активных пользователей
    async with db_system.pool.acquire() as conn:
        async with conn.cursor() as cursor:
            await cursor.execute("SELECT COUNT(*) FROM users WHERE is_blocked = 0")
            total_users = (await cursor.fetchone())[0]
    
    # Создаём запись в БД
    broadcast_id = await create_broadcast(
        admin_id=message.from_user.id,
        broadcast_type='video',
        total_users=total_users,
        video_file_id=video_id,
        caption=caption
    )
    
    await message.answer(
        f"✅ <b>Видео-рассылка #{broadcast_id} создана!</b>\n\n"
        f"👥 Получателей: {total_users}\n"
        f"📊 Статус: запускается...\n\n"
        f"Управление: /broadcast_status {broadcast_id}",
        parse_mode="HTML"
    )
    
    # Запускаем через сервис
    await bc_module.broadcast_service.start_broadcast(broadcast_id)

# ============ УПРАВЛЕНИЕ РАССЫЛКАМИ ============

@router.message(Command("broadcast_status"))
async def cmd_broadcast_status(message: Message):
    """Статус рассылки по ID"""
    if not is_admin(message.from_user.id):
        return
    
    args = message.text.split()
    
    if len(args) < 2:
        # Показываем все активные/незавершённые
        pending = await get_pending_broadcasts()
        
        if not pending:
            await message.answer("📭 Нет активных рассылок")
            return
        
        text = "📊 <b>Незавершённые рассылки:</b>\n\n"
        for b in pending:
            progress = int((b['sent_count'] / b['total_users']) * 100) if b['total_users'] > 0 else 0
            text += (
                f"<b>#{b['id']}</b> ({b['type']})\n"
                f"   Статус: {b['status']}\n"
                f"   Прогресс: {b['sent_count']}/{b['total_users']} ({progress}%)\n"
                f"   ✅ {b['sent_count']} | 🚫 {b['blocked_count']} | ❌ {b['failed_count']}\n\n"
            )
        
        text += "Подробнее: <code>/broadcast_status ID</code>"
        await message.answer(text, parse_mode="HTML")
        return
    
    try:
        broadcast_id = int(args[1])
    except ValueError:
        await message.answer("❌ ID должен быть числом")
        return
    
    broadcast = await get_broadcast(broadcast_id)
    
    if not broadcast:
        await message.answer(f"❌ Рассылка #{broadcast_id} не найдена")
        return
    
    progress = int((broadcast['sent_count'] / broadcast['total_users']) * 100) if broadcast['total_users'] > 0 else 0
    
    # Определяем, активна ли сейчас
    is_active = broadcast_id in bc_module.broadcast_service.active_broadcasts and bc_module.broadcast_service.active_broadcasts[broadcast_id]
    active_badge = "🟢 АКТИВНА" if is_active else "⚪️ Не запущена"
    
    text = (
        f"📊 <b>Рассылка #{broadcast_id}</b>\n\n"
        f"📌 Тип: {broadcast['type']}\n"
        f"📍 Статус: {broadcast['status']} {active_badge}\n"
        f"📈 Прогресс: {progress}%\n\n"
        f"👥 Всего: {broadcast['total_users']}\n"
        f"✅ Отправлено: {broadcast['sent_count']}\n"
        f"🚫 Заблокировали: {broadcast['blocked_count']}\n"
        f"❌ Ошибок: {broadcast['failed_count']}\n\n"
        f"📅 Создана: {broadcast['created_at']}\n"
        f"🚀 Запущена: {broadcast['started_at'] or '—'}\n"
        f"🏁 Завершена: {broadcast['completed_at'] or '—'}\n\n"
    )
    
    # Кнопки управления
    if broadcast['status'] in ('pending', 'paused'):
        text += "▶️ Запустить: <code>/broadcast_resume {}</code>\n".format(broadcast_id)
    if broadcast['status'] == 'running' or is_active:
        text += "⏸ Пауза: <code>/broadcast_pause {}</code>\n".format(broadcast_id)
    
    await message.answer(text, parse_mode="HTML")


@router.message(Command("broadcast_pause"))
async def cmd_broadcast_pause(message: Message):
    """Поставить рассылку на паузу"""
    if not is_admin(message.from_user.id):
        return
    
    args = message.text.split()
    
    if len(args) < 2:
        await message.answer("❌ Укажи ID: <code>/broadcast_pause 123</code>", parse_mode="HTML")
        return
    
    try:
        broadcast_id = int(args[1])
    except ValueError:
        await message.answer("❌ ID должен быть числом")
        return
    
    await bc_module.broadcast_service.stop_broadcast(broadcast_id)
    await message.answer(f"⏸ Рассылка #{broadcast_id} поставлена на паузу")


@router.message(Command("broadcast_resume"))
async def cmd_broadcast_resume(message: Message):
    """Возобновить рассылку"""
    if not is_admin(message.from_user.id):
        return
    
    args = message.text.split()
    
    if len(args) < 2:
        await message.answer("❌ Укажи ID: <code>/broadcast_resume 123</code>", parse_mode="HTML")
        return
    
    try:
        broadcast_id = int(args[1])
    except ValueError:
        await message.answer("❌ ID должен быть числом")
        return
    
    broadcast = await get_broadcast(broadcast_id)
    
    if not broadcast:
        await message.answer(f"❌ Рассылка #{broadcast_id} не найдена")
        return
    
    if broadcast['status'] == 'completed':
        await message.answer(f"✅ Рассылка #{broadcast_id} уже завершена")
        return
    
    success = await bc_module.broadcast_service.start_broadcast(broadcast_id)
    
    if success:
        await message.answer(f"▶️ Рассылка #{broadcast_id} возобновлена!")
    else:
        await message.answer(f"⚠️ Не удалось запустить (возможно, уже запущена)")


@router.message(Command("broadcasts"))
async def cmd_broadcasts_list(message: Message):
    """Список последних рассылок"""
    if not is_admin(message.from_user.id):
        return
    
    async with db_system.pool.acquire() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute("""
                SELECT * FROM broadcasts 
                ORDER BY created_at DESC 
                LIMIT 10
            """)
            broadcasts = await cursor.fetchall()
    
    if not broadcasts:
        await message.answer("📭 Рассылок ещё не было")
        return
    
    text = "📋 <b>Последние рассылки:</b>\n\n"
    
    for b in broadcasts:
        status_emoji = {
            'pending': '⏳',
            'running': '🟢',
            'paused': '⏸',
            'completed': '✅',
            'failed': '❌'
        }.get(b['status'], '❓')
        
        progress = int((b['sent_count'] / b['total_users']) * 100) if b['total_users'] > 0 else 0
        date_str = b['created_at'].strftime('%d.%m %H:%M') if b['created_at'] else '—'
        
        text += (
            f"{status_emoji} <b>#{b['id']}</b> ({b['type']}) — {date_str}\n"
            f"   {b['sent_count']}/{b['total_users']} ({progress}%)\n"
        )
    
    text += "\nПодробнее: <code>/broadcast_status ID</code>"
    
    await message.answer(text, parse_mode="HTML")

@router.message(Command("migrate_user"))
async def cmd_migrate_user(message: Message):
    """
    Команда: /migrate_user 288559694
    Перекачивает все песни пользователя на локальный сервер.
    """
    # Проверка на админа
    if message.from_user.id not in ADMIN_IDS:
        return

    try:
        target_user_id = int(message.text.split()[1])
    except IndexError:
        await message.answer("Укажите ID: /migrate_user 123456")
        return

    await message.answer(f"⏳ Начинаю миграцию для пользователя {target_user_id}...")
    
    # 1. Получаем все песни пользователя
    songs = await get_user_songs(target_user_id, limit=1000) # Берем много
    
    count = 0
    errors = 0
    
    for song in songs:
        song_id = song['id']
        url_1 = song['file_path']
        url_2 = song['file_path_2']
        
        changed = False
        new_url_1 = url_1
        new_url_2 = url_2
        
        # Обрабатываем 1-й файл
        if url_1 and "narepite.site" not in url_1:
            try:
                # Временно подменяем ID на тестовый, чтобы функция отработала (или передаем явно)
                # Так как мы в file_storage проверяем TEST_USER_ID, а тут мы форсируем миграцию,
                # нам нужно либо убрать проверку в file_storage, либо здесь схитрить.
                # Но лучше просто передать ID, так как мы добавили тестового юзера в config.
                
                # Примечание: Функция save_file_to_web в шаге 3 имеет проверку `if user_id != TEST_USER_ID`.
                # Чтобы миграция сработала для этого юзера, он должен совпадать с TEST_USER_ID,
                # ЛИБО временно закомментируйте проверку в file_storage.py для массовой миграции.
                
                saved_url = await save_file_to_web(url_1, TEST_USER_ID, f"migrated_{song_id}_v1")
                if saved_url != url_1:
                    new_url_1 = saved_url
                    changed = True
            except Exception as e:
                logging.error(f"Migration error song {song_id} v1: {e}")
                errors += 1

        # Обрабатываем 2-й файл
        if url_2 and "narepite.site" not in url_2:
            try:
                saved_url = await save_file_to_web(url_2, TEST_USER_ID, f"migrated_{song_id}_v2")
                if saved_url != url_2:
                    new_url_2 = saved_url
                    changed = True
            except Exception as e:
                logging.error(f"Migration error song {song_id} v2: {e}")
                errors += 1
        
        # Если ссылки изменились, обновляем БД
        if changed:
            await update_song_paths(song_id, new_url_1, new_url_2)
            count += 1
            if count % 5 == 0:
                await message.answer(f"🔄 Обработано {count} песен...")
    
    await message.answer(f"✅ Миграция завершена!\nОбновлено песен: {count}\nОшибок: {errors}")

@router.message(Command("split"))
async def cmd_admin_split(message: Message):
    """Админ: разделить песню по ID. Использование: /split 123 1"""
    if message.from_user.id not in ADMIN_IDS:
        return
    
    parts = message.text.split()
    if len(parts) < 2:
        await message.answer("Использование: /split <song_id> [variant]\nПример: /split 123 1")
        return
    
    song_id = int(parts[1])
    variant = int(parts[2]) if len(parts) > 2 else 1
    
    from database.db import get_song, update_song_stems
    from services.suno_service import separate_vocals, wait_for_vocal_separation
    
    song = await get_song(song_id)
    if not song:
        await message.answer(f"❌ Песня {song_id} не найдена")
        return
    
    provider_name = song.get("provider_name")
    original_task_id = song.get("suno_task_id")
    target_audio_id = song.get(f"audio_id_{variant}")
    
    await message.answer(
        f"🔍 <b>Песня #{song_id}</b>\n"
        f"Название: {song.get('title')}\n"
        f"Provider: {provider_name or 'default'}\n"
        f"Task ID: {original_task_id}\n"
        f"Audio ID {variant}: {target_audio_id}\n"
        f"Cached inst_{variant}: {song.get(f'instrumental_url_{variant}') or 'нет'}\n"
        f"Cached vocal_{variant}: {song.get(f'vocal_url_{variant}') or 'нет'}",
        parse_mode="HTML"
    )
    
    if not target_audio_id or not original_task_id:
        await message.answer("❌ Нет audio_id или task_id для этого варианта")
        return
    
    await message.answer(f"✂️ Запускаю разделение через [{provider_name or 'default'}]...")
    
    req = await separate_vocals(original_task_id, target_audio_id, provider_name=provider_name)
    
    if not req["success"]:
        await message.answer(f"❌ Ошибка API: {req.get('error')}")
        return
    
    await message.answer(f"⏳ Task ID: {req['task_id']}\nЖду результат...")
    
    result = await wait_for_vocal_separation(req["task_id"], provider_name=provider_name)
    
    if result["status"] == "completed":
        inst_url = result.get("instrumental_url", "")
        vocal_url = result.get("vocal_url", "")
        
        await update_song_stems(song_id, inst_url, vocal_url, variant)
        
        await message.answer(
            f"✅ <b>Готово!</b>\n\n"
            f"🎹 Минус: {inst_url}\n\n"
            f"🎤 Вокал: {vocal_url}",
            parse_mode="HTML"
        )
        
        # Отправляем файлы
        from aiogram.types import URLInputFile
        title = song.get('title', 'Track')
        
        if inst_url:
            try:
                await message.answer_audio(
                    audio=URLInputFile(inst_url, filename=f"{title}_instrumental.mp3"),
                    title=f"{title} (Instrumental)",
                    performer="На Репите"
                )
            except Exception as e:
                await message.answer(f"⚠️ Не удалось отправить минус: {e}")
        
        if vocal_url:
            try:
                await message.answer_audio(
                    audio=URLInputFile(vocal_url, filename=f"{title}_vocals.mp3"),
                    title=f"{title} (Vocals)",
                    performer="На Репите"
                )
            except Exception as e:
                await message.answer(f"⚠️ Не удалось отправить вокал: {e}")
    else:
        await message.answer(f"❌ Ошибка: {result.get('error', 'Unknown')}")

