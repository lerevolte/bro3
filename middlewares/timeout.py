import asyncio
import logging
from typing import Callable, Dict, Any, Awaitable
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Message, CallbackQuery

logger = logging.getLogger(__name__)

class TimeoutMiddleware(BaseMiddleware):
    """
    Middleware для отслеживания зависших обработчиков.
    Логирует, если обработчик выполняется дольше таймаута.
    """
    
    def __init__(self, timeout: float = 30.0):
        self.timeout = timeout
    
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        user_id = None
        event_info = ""
        
        if isinstance(event, Message):
            user_id = event.from_user.id
            event_info = f"Message: {event.text[:50] if event.text else '[media]'}"
        elif isinstance(event, CallbackQuery):
            user_id = event.from_user.id
            event_info = f"Callback: {event.data}"
        
        # Создаём задачу с таймаутом
        try:
            # Запускаем обработчик с мониторингом
            task = asyncio.create_task(handler(event, data))
            
            # Ждём с таймаутом, но НЕ отменяем задачу
            done, pending = await asyncio.wait(
                {task}, 
                timeout=self.timeout,
                return_when=asyncio.FIRST_COMPLETED
            )
            
            if task in pending:
                # Задача ещё выполняется — логируем предупреждение
                logger.warning(
                    f"⚠️ SLOW HANDLER: User {user_id}, {event_info} "
                    f"running > {self.timeout}s"
                )
                # Продолжаем ждать (не отменяем)
                return await task
            else:
                return task.result()
                
        except Exception as e:
            logger.error(f"Handler error for user {user_id}: {e}", exc_info=True)
            raise