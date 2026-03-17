import logging
from aiogram import Bot
from config import ADMIN_IDS
from database.db import get_user
import pytz


logger = logging.getLogger(__name__)


async def notify_admins(bot: Bot, message: str, parse_mode: str = "HTML"):
    """
    Отправляет уведомление всем админам.
    
    Args:
        bot: Объект бота
        message: Текст сообщения
        parse_mode: Режим парсинга (HTML/Markdown)
    """
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, message, parse_mode=parse_mode)
        except Exception as e:
            logger.error(f"Failed to notify admin {admin_id}: {e}")


async def notify_new_user(bot: Bot, user_id: int, username: str, first_name: str, referrer_id: int = None, utms: dict = None):
    """Уведомление о новом пользователе"""
    ref_text = f"\n🔗 Реферер: {referrer_id}" if referrer_id else ""
    
    utm_text = ""
    if utms:
        utm_text += "\n📊 <b>Метки рекламы:</b>"
        if utms.get("utm_source"): utm_text += f"\n• Source: {utms['utm_source']}"
        if utms.get("utm_medium"): utm_text += f"\n• Medium: {utms['utm_medium']}"
        if utms.get("utm_campaign"): utm_text += f"\n• Campaign: {utms['utm_campaign']}"
        if utms.get("utm_content"): utm_text += f"\n• Content: {utms['utm_content']}"
        if utms.get("utm_term"): utm_text += f"\n• Term: {utms['utm_term']}"
    
    await notify_admins(
        bot,
        f"👤 <b>Новый пользователь!</b>\n\n"
        f"🆔 ID: <code>{user_id}</code>\n"
        f"👤 Имя: {first_name}\n"
        f"📛 Username: @{username or 'нет'}"
        f"{ref_text}"
        f"{utm_text}"
    )


async def notify_payment(bot: Bot, user_id: int, amount: str, songs_count: int, payment_type: str):
    """Уведомление об оплате с датой регистрации по МСК"""
    
    # 1. Получаем данные пользователя для даты регистрации
    user = await get_user(user_id)
    reg_date_str = "Неизвестно"
    
    if user and user.get("created_at"):
        try:
            from datetime import datetime, timedelta
            raw_date = str(user["created_at"])
            dt = datetime.strptime(raw_date.split('.')[0], "%Y-%m-%d %H:%M:%S")
            
            # Время в БД в UTC — добавляем 3 часа для МСК
            dt_msk = dt + timedelta(hours=3)
            
            reg_date_str = dt_msk.strftime("%d.%m.%Y %H:%M")
            
        except Exception as e:
            # Если ошибка (например, неверный формат), логируем и оставляем как есть
            logging.error(f"Error parsing date for user {user_id}: {e}")
            reg_date_str = str(user["created_at"])

    # 2. Отправляем уведомление
    await notify_admins(
        bot,
        f"💰 <b>Новая оплата!</b>\n\n"
        f"📅 Подписка (МСК): {reg_date_str}\n"
        f"🆔 Пользователь: <code>{user_id}</code>\n"
        f"💵 Сумма: {amount}\n"
        f"🎵 Песен: {songs_count}\n"
        f"💳 Способ: {payment_type}"
    )


async def notify_song_generated(bot: Bot, user_id: int, title: str):
    """Уведомление о сгенерированной песне"""
    await notify_admins(
        bot,
        f"🎵 <b>Песня создана!</b>\n\n"
        f"🆔 Пользователь: <code>{user_id}</code>\n"
        f"🎶 Название: {title}"
    )


async def notify_error(bot: Bot, error_type: str, error_message: str, user_id: int = None):
    """Уведомление об ошибке"""
    user_text = f"\n🆔 Пользователь: <code>{user_id}</code>" if user_id else ""
    
    await notify_admins(
        bot,
        f"❌ <b>Ошибка: {error_type}</b>\n"
        f"{user_text}\n"
        f"📝 {error_message}"
    )


async def notify_promo_used(bot: Bot, user_id: int, code: str, songs: int):
    """Уведомление об использовании промокода"""
    await notify_admins(
        bot,
        f"🎁 <b>Промокод использован!</b>\n\n"
        f"🆔 Пользователь: <code>{user_id}</code>\n"
        f"🏷 Код: {code}\n"
        f"🎵 Начислено: {songs} песен"
    )
