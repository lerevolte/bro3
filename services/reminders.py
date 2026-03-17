"""
Сервис напоминаний пользователям.

Отправляет периодические напоминания неактивным пользователям.
"""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional

import aiomysql
from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramBadRequest

import database.db as db_system

logger = logging.getLogger(__name__)


DRAFT_REMINDER = {
    "message": (
        "📝 У тебя есть незавершённая песня <b>«{title}»</b>!\n\n"
        "Не бросай начатое — допиши свой хит!\n\n"
        "Продолжить → /song"
    ),
    "type": "has_draft"
}
DRAFT_PROMO_REMINDER = {
    "message": (
        "🎁 <b>Специальное предложение для тебя!</b>\n\n"
        "Мы заметили, что ты начал создавать песню <b>«{title}»</b>, "
        "но так и не завершил.\n\n"
        "Держи персональный промокод на <b>скидку 50%</b>:\n"
        "🎟 <code>{promo_code}</code>\n\n"
        "С ним ты получишь <b>2 песни</b> по цене одной!\n\n"
        "Введи код при оплате или нажми /promo_code\n"
    ),
    "type": "draft_promo_24h"
}

# Шаблоны напоминаний
REMINDER_TEMPLATES = [
    {
        "days_inactive": 3,
        "message": (
            "👋 Привет! Давно тебя не было в <b>На Репите</b>!\n\n"
            "🎵 Может, пора создать новую песню?\n"
            "У нас есть крутые жанры: рэп, диско, рок и другие!\n\n"
            "Жми /song и твори! 🎶"
        ),
        "type": "inactive_3d"
    },
    {
        "days_inactive": 7,
        "message": (
            "🎸 Эй, музыкант! Неделя без новых хитов — это слишком долго!\n\n"
            "🎁 Напоминаем: пригласи друга и получи <b>бесплатную песню</b>!\n\n"
            "Создай свой трек → /song"
        ),
        "type": "inactive_7d"
    },
    {
        "days_inactive": 14,
        "message": (
            "🌟 Мы скучаем по тебе в <b>На Репите</b>!\n\n"
            "За это время появились новые возможности:\n"
            "• 🎤 Улучшенное качество генерации\n"
            "• 🎹 Возможность получить минусовку\n\n"
            "Возвращайся и создай хит! → /song"
        ),
        "type": "inactive_14d"
    },
    {
        "days_inactive": 30,
        "message": (
            "🎵 <b>На Репите</b> ждёт тебя!\n\n"
            "Месяц — это целая вечность без музыки.\n"
            "Один клик — и твоя песня готова!\n\n"
            "Начни прямо сейчас → /song"
        ),
        "type": "inactive_30d"
    }
]

# Напоминание о балансе
BALANCE_REMINDER = {
    "message": (
        "💰 У тебя на балансе <b>{balance} {word}</b>!\n\n"
        "Не забудь использовать — создай свою песню!\n\n"
        "Начать → /song"
    ),
    "type": "has_balance"
}


async def get_inactive_users(days: int) -> list:
    """Получить пользователей, неактивных указанное количество дней"""
    cutoff_date = datetime.now() - timedelta(days=days)
    # Не берём тех, кто неактивен слишком давно (чтобы не спамить)
    max_inactive_date = datetime.now() - timedelta(days=days + 3)
    
    async with db_system.pool.acquire() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(
                """SELECT user_id, username, first_name, last_activity, balance 
                   FROM users 
                   WHERE last_activity < %s 
                   AND last_activity > %s
                   AND is_blocked = 0""",
                (cutoff_date, max_inactive_date)
            )
            return await cursor.fetchall()


async def get_users_with_balance() -> list:
    """Получить пользователей с балансом, неактивных 2+ дня"""
    cutoff_date = datetime.now() - timedelta(days=2)
    
    async with db_system.pool.acquire() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(
                """SELECT user_id, username, first_name, balance 
                   FROM users 
                   WHERE balance > 0 
                   AND last_activity < %s
                   AND is_blocked = 0""",
                (cutoff_date,)
            )
            return await cursor.fetchall()


async def get_users_with_drafts() -> list:
    """Получить пользователей с незавершёнными черновиками"""
    cutoff_date = datetime.now() - timedelta(days=1)
    
    async with db_system.pool.acquire() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(
                """SELECT d.user_id, d.song_title, u.username, u.first_name
                   FROM drafts d
                   JOIN users u ON d.user_id = u.user_id
                   WHERE d.updated_at < %s
                   AND u.is_blocked = 0
                   AND d.lyrics IS NOT NULL""",
                (cutoff_date,)
            )
            return await cursor.fetchall()


async def check_reminder_sent(user_id: int, reminder_type: str, days: int = 7) -> bool:
    """Проверить, отправлялось ли напоминание этого типа за последние N дней"""
    cutoff_date = datetime.now() - timedelta(days=days)
    
    async with db_system.pool.acquire() as conn:
        async with conn.cursor() as cursor:
            await cursor.execute(
                """SELECT COUNT(*) FROM reminders 
                   WHERE user_id = %s AND reminder_type = %s AND sent_at > %s""",
                (user_id, reminder_type, cutoff_date)
            )
            count = (await cursor.fetchone())[0]
            return count > 0


async def save_reminder(user_id: int, reminder_type: str):
    """Сохранить информацию об отправленном напоминании"""
    async with db_system.pool.acquire() as conn:
        async with conn.cursor() as cursor:
            await cursor.execute(
                """INSERT INTO reminders (user_id, reminder_type, sent_at)
                   VALUES (%s, %s, %s)""",
                (user_id, reminder_type, datetime.now())
            )


async def mark_user_blocked(user_id: int):
    """Пометить пользователя как заблокировавшего бота"""
    async with db_system.pool.acquire() as conn:
        async with conn.cursor() as cursor:
            await cursor.execute(
                "UPDATE users SET is_blocked = 1 WHERE user_id = %s",
                (user_id,)
            )


async def send_reminder(bot: Bot, user_id: int, message: str, reminder_type: str) -> bool:
    """Отправить напоминание пользователю"""
    try:
        await bot.send_message(
            chat_id=user_id,
            text=message,
            parse_mode="HTML"
        )
        await save_reminder(user_id, reminder_type)
        logger.info(f"Reminder sent to {user_id}: {reminder_type}")
        return True
        
    except TelegramForbiddenError:
        # Пользователь заблокировал бота
        await mark_user_blocked(user_id)
        logger.info(f"User {user_id} blocked the bot")
        return False
        
    except TelegramBadRequest as e:
        logger.warning(f"Failed to send reminder to {user_id}: {e}")
        return False
        
    except Exception as e:
        logger.error(f"Error sending reminder to {user_id}: {e}")
        return False


def plural_songs(n: int) -> str:
    """Склонение слова 'песня'"""
    if n % 10 == 1 and n % 100 != 11:
        return "песня"
    elif 2 <= n % 10 <= 4 and (n % 100 < 10 or n % 100 >= 20):
        return "песни"
    else:
        return "песен"


async def send_reminders(bot: Bot):
    """
    Основная функция отправки напоминаний.
    Вызывается периодически из background_tasks.
    """
    logger.info("Starting reminder check...")
    sent_count = 0
    
    # 1. Напоминания неактивным пользователям
    for template in REMINDER_TEMPLATES:
        days = template["days_inactive"]
        users = await get_inactive_users(days)
        
        for user in users:
            user_id = user["user_id"]
            
            # Проверяем, не отправляли ли уже
            if await check_reminder_sent(user_id, template["type"]):
                continue
            
            success = await send_reminder(
                bot, user_id, template["message"], template["type"]
            )
            if success:
                sent_count += 1
            
            # Пауза между отправками
            await asyncio.sleep(0.5)
    
    # 2. Напоминания о балансе (раз в 5 дней)
    users_with_balance = await get_users_with_balance()
    for user in users_with_balance:
        user_id = user["user_id"]
        balance = user["balance"]
        
        if await check_reminder_sent(user_id, "has_balance", days=5):
            continue
        
        message = BALANCE_REMINDER["message"].format(
            balance=balance,
            word=plural_songs(balance)
        )
        success = await send_reminder(
            bot, user_id, message, "has_balance"
        )
        if success:
            sent_count += 1
        
        await asyncio.sleep(0.5)
    
    # 3. Напоминания о черновиках (раз в 3 дня)
    users_with_drafts = await get_users_with_drafts()
    for user in users_with_drafts:
        user_id = user["user_id"]
        title = user.get("song_title") or "Без названия"
        
        if await check_reminder_sent(user_id, "has_draft", days=3):
            continue
        
        message = DRAFT_REMINDER["message"].format(title=title)
        success = await send_reminder(
            bot, user_id, message, "has_draft"
        )
        if success:
            sent_count += 1
        
        await asyncio.sleep(0.5)

    # 4. НОВОЕ: Промокоды для старых черновиков (24+ часов)
    draft_promo_count = await send_draft_promo_reminders(bot)
    sent_count += draft_promo_count
    
    logger.info(f"Reminder check completed. Sent: {sent_count}")
    return sent_count


async def start_reminder_scheduler(bot: Bot, interval_hours: int = 6):
    """
    Запускает планировщик напоминаний.
    По умолчанию проверяет каждые 6 часов.
    """
    logger.info(f"Reminder scheduler started (interval: {interval_hours}h)")
    
    while True:
        try:
            # Ждём до следующей проверки
            await asyncio.sleep(interval_hours * 3600)
            
            # Отправляем напоминания
            await send_reminders(bot)
            
        except asyncio.CancelledError:
            logger.info("Reminder scheduler stopped")
            break
        except Exception as e:
            logger.error(f"Reminder scheduler error: {e}")
            await asyncio.sleep(60)  # Ждём минуту при ошибке

async def send_draft_promo_reminders(bot: Bot) -> int:
    """
    Отправляет промокод пользователям с черновиками старше 24 часов.
    Отправляется только ОДИН раз.
    """
    from database.db import get_users_with_old_drafts, create_personal_promo
    from services.notifications import notify_admins
    
    sent_count = 0
    
    # Получаем пользователей с черновиками старше 24 часов
    users = await get_users_with_old_drafts(hours=24)
    
    for user in users:
        user_id = user["user_id"]
        title = user.get("song_title") or "Без названия"
        first_name = user.get("first_name") or ""
        username = user.get("username") or ""
        
        # Проверяем, не отправляли ли уже промо-напоминание
        if await check_reminder_sent(user_id, "draft_promo_24h", days=365):
            continue
        
        # Создаём персональный промокод
        promo_code = await create_personal_promo(user_id, songs=2, discount_percent=50)
        
        if not promo_code:
            logger.error(f"Failed to create promo for user {user_id}")
            continue
        
        # Формируем сообщение
        message = DRAFT_PROMO_REMINDER["message"].format(
            title=title,
            promo_code=promo_code
        )
        
        # Отправляем
        success = await send_reminder(
            bot, user_id, message, "draft_promo_24h"
        )
        
        if success:
            sent_count += 1
            logger.info(f"Sent draft promo to user {user_id}, code: {promo_code}")
            
            # === УВЕДОМЛЕНИЕ АДМИНУ ===
            # user_link = f"@{username}" if username else first_name or f"ID:{user_id}"
            # await notify_admins(
            #     bot,
            #     f"🎟 <b>Отправлен промокод</b>\n\n"
            #     f"👤 Кому: {user_link} (<code>{user_id}</code>)\n"
            #     f"📝 Черновик: «{title[:30]}»\n"
            #     f"🎁 Код: <code>{promo_code}</code>"
            # )
            # ==========================
        
        await asyncio.sleep(0.5)
    
    return sent_count