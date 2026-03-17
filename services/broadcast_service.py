"""
Сервис надёжной рассылки с возобновлением после рестарта.
"""

import asyncio
import logging
from datetime import datetime
from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter, TelegramBadRequest

from database.db import (
    get_broadcast,
    update_broadcast_status,
    update_broadcast_progress,
    get_users_for_broadcast,
    update_block_status
)

logger = logging.getLogger(__name__)

# Настройки
BATCH_SIZE = 50          # Сколько отправляем за раз
BATCH_DELAY = 1.0        # Пауза между батчами (секунды)
MESSAGE_DELAY = 0.04     # Пауза между сообщениями (~25 в секунду)
PROGRESS_REPORT_EVERY = 200  # Отчёт админу каждые N сообщений


class BroadcastService:
    """Сервис для управления рассылками"""
    
    def __init__(self, bot: Bot):
        self.bot = bot
        self.active_broadcasts: dict[int, bool] = {}  # broadcast_id -> is_running
    
    async def start_broadcast(self, broadcast_id: int) -> bool:
        """Запустить или возобновить рассылку"""
        
        broadcast = await get_broadcast(broadcast_id)
        if not broadcast:
            logger.error(f"Broadcast {broadcast_id} not found")
            return False
        
        if broadcast_id in self.active_broadcasts and self.active_broadcasts[broadcast_id]:
            logger.warning(f"Broadcast {broadcast_id} already running")
            return False
        
        # Помечаем как активную
        self.active_broadcasts[broadcast_id] = True
        await update_broadcast_status(broadcast_id, 'running')
        
        # Запускаем в фоне
        asyncio.create_task(self._run_broadcast(broadcast_id))
        
        return True
    
    async def stop_broadcast(self, broadcast_id: int):
        """Остановить рассылку (пауза)"""
        self.active_broadcasts[broadcast_id] = False
        await update_broadcast_status(broadcast_id, 'paused')
    
    async def _run_broadcast(self, broadcast_id: int):
        """Основной цикл рассылки"""
        
        broadcast = await get_broadcast(broadcast_id)
        admin_id = broadcast['admin_id']
        last_user_id = broadcast['last_user_id'] or 0
        
        total_sent = broadcast['sent_count']
        total_failed = broadcast['failed_count']
        total_blocked = broadcast['blocked_count']
        last_report_count = total_sent
        segment = broadcast.get('segment')
        
        try:
            # Уведомляем админа о старте/продолжении
            if last_user_id > 0:
                await self.bot.send_message(
                    admin_id,
                    f"🔄 <b>Рассылка #{broadcast_id} возобновлена</b>\n"
                    f"Продолжаю с позиции {total_sent}/{broadcast['total_users']}",
                    parse_mode="HTML"
                )
            else:
                await self.bot.send_message(
                    admin_id,
                    f"🚀 <b>Рассылка #{broadcast_id} запущена</b>\n"
                    f"Получателей: {broadcast['total_users']}",
                    parse_mode="HTML"
                )
            
            while self.active_broadcasts.get(broadcast_id, False):
                # Получаем батч пользователей
                users = await get_users_for_broadcast(last_user_id, BATCH_SIZE, segment=segment)
                
                if not users:
                    # Все отправлено
                    break
                
                batch_sent = 0
                batch_failed = 0
                batch_blocked = 0
                
                for user_id in users:
                    # Проверяем, не остановлена ли рассылка
                    if not self.active_broadcasts.get(broadcast_id, False):
                        break
                    
                    success, error_type = await self._send_to_user(broadcast, user_id)
                    
                    if success:
                        batch_sent += 1
                    elif error_type == 'blocked':
                        batch_blocked += 1
                        await update_block_status(user_id, 1)
                    else:
                        batch_failed += 1
                    
                    last_user_id = user_id
                    await asyncio.sleep(MESSAGE_DELAY)
                
                # Обновляем прогресс в БД после каждого батча
                await update_broadcast_progress(
                    broadcast_id, 
                    last_user_id,
                    sent_delta=batch_sent,
                    failed_delta=batch_failed,
                    blocked_delta=batch_blocked
                )
                
                total_sent += batch_sent
                total_failed += batch_failed
                total_blocked += batch_blocked
                
                # Отчёт админу каждые N сообщений
                if total_sent - last_report_count >= PROGRESS_REPORT_EVERY:
                    await self._send_progress_report(
                        admin_id, broadcast_id, total_sent, 
                        total_failed, total_blocked, broadcast['total_users']
                    )
                    last_report_count = total_sent
                
                # Пауза между батчами
                await asyncio.sleep(BATCH_DELAY)
            
            # Рассылка завершена
            if self.active_broadcasts.get(broadcast_id, False):
                await update_broadcast_status(broadcast_id, 'completed')
                await self._send_final_report(
                    admin_id, broadcast_id, total_sent, 
                    total_failed, total_blocked
                )
            
        except Exception as e:
            logger.exception(f"Broadcast {broadcast_id} failed: {e}")
            await update_broadcast_status(broadcast_id, 'failed')
            try:
                await self.bot.send_message(
                    admin_id,
                    f"❌ <b>Рассылка #{broadcast_id} упала с ошибкой:</b>\n"
                    f"<code>{str(e)[:200]}</code>\n\n"
                    f"Отправлено до ошибки: {total_sent}",
                    parse_mode="HTML"
                )
            except:
                pass
        
        finally:
            self.active_broadcasts.pop(broadcast_id, None)
    
    async def _send_to_user(self, broadcast: dict, user_id: int) -> tuple[bool, str]:
        """
        Отправить сообщение одному пользователю.
        Возвращает (успех, тип_ошибки)
        """
        try:
            if broadcast['type'] == 'universal' and broadcast['message_id']:
                # Копируем сообщение
                await self.bot.copy_message(
                    chat_id=user_id,
                    from_chat_id=broadcast['from_chat_id'],
                    message_id=broadcast['message_id']
                )
            
            elif broadcast['type'] == 'video' and broadcast['video_file_id']:
                await self.bot.send_video(
                    chat_id=user_id,
                    video=broadcast['video_file_id'],
                    caption=broadcast['caption'],
                    parse_mode="HTML"
                )
            
            elif broadcast['type'] == 'text' and broadcast['text_content']:
                await self.bot.send_message(
                    chat_id=user_id,
                    text=broadcast['text_content'],
                    parse_mode="HTML"
                )
            
            else:
                return False, 'invalid_broadcast'
            
            return True, None
            
        except TelegramForbiddenError:
            return False, 'blocked'
        
        except TelegramRetryAfter as e:
            # Flood control — ждём и пробуем снова
            logger.warning(f"Rate limit hit, waiting {e.retry_after}s")
            await asyncio.sleep(e.retry_after)
            return await self._send_to_user(broadcast, user_id)
        
        except TelegramBadRequest as e:
            logger.warning(f"Bad request for user {user_id}: {e}")
            return False, 'bad_request'
        
        except Exception as e:
            logger.warning(f"Failed to send to {user_id}: {e}")
            return False, 'unknown'
    
    async def _send_progress_report(
        self, admin_id: int, broadcast_id: int,
        sent: int, failed: int, blocked: int, total: int
    ):
        """Промежуточный отчёт"""
        progress = int((sent + failed + blocked) / total * 100) if total > 0 else 0
        try:
            await self.bot.send_message(
                admin_id,
                f"📊 <b>Рассылка #{broadcast_id}</b>\n"
                f"Прогресс: {progress}%\n"
                f"✅ Отправлено: {sent}\n"
                f"🚫 Заблокировали: {blocked}\n"
                f"❌ Ошибок: {failed}",
                parse_mode="HTML"
            )
        except:
            pass
    
    async def _send_final_report(
        self, admin_id: int, broadcast_id: int,
        sent: int, failed: int, blocked: int
    ):
        """Финальный отчёт"""
        try:
            await self.bot.send_message(
                admin_id,
                f"🏁 <b>Рассылка #{broadcast_id} завершена!</b>\n\n"
                f"✅ Доставлено: {sent}\n"
                f"🚫 Заблокировали бота: {blocked}\n"
                f"❌ Других ошибок: {failed}\n\n"
                f"📈 Успешность: {int(sent/(sent+failed+blocked)*100) if (sent+failed+blocked) > 0 else 0}%",
                parse_mode="HTML"
            )
        except:
            pass


# Глобальный экземпляр (инициализируется при старте бота)
broadcast_service: BroadcastService = None


def init_broadcast_service(bot: Bot):
    """Инициализация сервиса"""
    global broadcast_service
    broadcast_service = BroadcastService(bot)
    return broadcast_service


async def resume_pending_broadcasts(bot: Bot):
    """Возобновить незавершённые рассылки после рестарта"""
    from database.db import get_pending_broadcasts
    
    pending = await get_pending_broadcasts()
    
    if not pending:
        logger.info("No pending broadcasts to resume")
        return
    
    logger.info(f"Found {len(pending)} pending broadcasts, resuming...")
    
    for broadcast in pending:
        broadcast_id = broadcast['id']
        admin_id = broadcast['admin_id']
        
        try:
            await bot.send_message(
                admin_id,
                f"🔔 <b>Найдена незавершённая рассылка #{broadcast_id}</b>\n"
                f"Статус: {broadcast['status']}\n"
                f"Прогресс: {broadcast['sent_count']}/{broadcast['total_users']}\n\n"
                f"Возобновляю автоматически...",
                parse_mode="HTML"
            )
        except:
            pass
        
        await broadcast_service.start_broadcast(broadcast_id)
        await asyncio.sleep(2)  # Пауза между запусками