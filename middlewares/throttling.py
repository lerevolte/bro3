import time
import logging
from typing import Callable, Dict, Any, Awaitable
from collections import defaultdict

from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery, TelegramObject

logger = logging.getLogger(__name__)


class ThrottlingMiddleware(BaseMiddleware):
    """
    Middleware для ограничения частоты запросов (антиспам).
    
    Ограничения:
    - Обычные сообщения: 1 в секунду
    - Callback кнопки: 2 в секунду
    - Генерация песни: 1 в 10 секунд
    """
    
    def __init__(self):
        self.users_last_message: Dict[int, float] = defaultdict(float)
        self.users_last_callback: Dict[int, float] = defaultdict(float)
        self.users_last_generate: Dict[int, float] = defaultdict(float)
        
        # Лимиты в секундах
        self.message_limit = 1.0
        self.callback_limit = 0.5
        self.generate_limit = 10.0
    
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        
        # Определяем user_id
        user_id = None
        if isinstance(event, Message):
            user_id = event.from_user.id
        elif isinstance(event, CallbackQuery):
            user_id = event.from_user.id
        
        if not user_id:
            return await handler(event, data)
        
        current_time = time.time()
        
        # Проверяем лимит для сообщений
        if isinstance(event, Message):
            last_time = self.users_last_message[user_id]
            if current_time - last_time < self.message_limit:
                logger.warning(f"Throttling user {user_id} (message)")
                return  # Игнорируем сообщение
            self.users_last_message[user_id] = current_time
        
        # Проверяем лимит для callback
        elif isinstance(event, CallbackQuery):
            # Особый лимит для генерации
            if event.data == "generate_song":
                last_time = self.users_last_generate[user_id]
                if current_time - last_time < self.generate_limit:
                    remaining = int(self.generate_limit - (current_time - last_time))
                    await event.answer(
                        f"⏳ Подожди {remaining} сек. перед следующей генерацией",
                        show_alert=True
                    )
                    return
                self.users_last_generate[user_id] = current_time
            else:
                last_time = self.users_last_callback[user_id]
                if current_time - last_time < self.callback_limit:
                    logger.warning(f"Throttling user {user_id} (callback)")
                    await event.answer()
                    return
                self.users_last_callback[user_id] = current_time
        
        return await handler(event, data)


class LoggingMiddleware(BaseMiddleware):
    """
    Middleware для логирования всех запросов.
    """
    
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        
        user_id = None
        event_type = type(event).__name__
        
        if isinstance(event, Message):
            user_id = event.from_user.id
            text = event.text[:50] if event.text else "[media/voice]"
            logger.info(f"[{event_type}] User {user_id}: {text}")
            
        elif isinstance(event, CallbackQuery):
            user_id = event.from_user.id
            logger.info(f"[{event_type}] User {user_id}: {event.data}")
        
        try:
            return await handler(event, data)
        except Exception as e:
            logger.error(f"Error handling {event_type} from user {user_id}: {e}", exc_info=True)
            raise
