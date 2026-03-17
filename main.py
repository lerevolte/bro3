import asyncio
import signal
import logging
from logging.handlers import RotatingFileHandler
import os
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, BotCommandScopeDefault

from config import BOT_TOKEN
from handlers import admin, menu, payment, start
from database.db import init_db, close_db
from services.broadcast_service import init_broadcast_service, resume_pending_broadcasts
from config import AI_PROVIDER

logging.basicConfig(stream=sys.stdout, level=logging.INFO)


# Создаём папку для логов
os.makedirs("logs", exist_ok=True)

# Настройка логирования
logger = logging.getLogger()
logger.setLevel(logging.INFO)
logger.info(f"🚀 Bot starting with AI_PROVIDER: {AI_PROVIDER}")
# Формат логов
formatter = logging.Formatter(
    "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)

# Консольный вывод
console_handler = logging.StreamHandler()
console_handler.setFormatter(formatter)
logger.addHandler(console_handler)

# Файловый вывод с ротацией (макс 5 МБ, хранить 5 файлов)
file_handler = RotatingFileHandler(
    "logs/bot.log",
    maxBytes=5*1024*1024,
    backupCount=5,
    encoding="utf-8"
)
file_handler.setFormatter(formatter)
logger.addHandler(file_handler)

# Отдельный файл для ошибок
error_handler = RotatingFileHandler(
    "logs/errors.log",
    maxBytes=5*1024*1024,
    backupCount=5,
    encoding="utf-8"
)
error_handler.setLevel(logging.ERROR)
error_handler.setFormatter(formatter)
logger.addHandler(error_handler)


async def set_bot_commands(bot: Bot):
    """Установка команд меню бота"""
    commands = [
        BotCommand(command="menu", description="📋 Главное меню"),
        BotCommand(command="webapp", description="🌐 Приложение"),
        BotCommand(command="channel", description="📢 Наш канал — промокоды и розыгрыши"),
        BotCommand(command="song", description="🎵 Создать новую песню"),
        BotCommand(command="current_song", description="📝 Текущий черновик"),
        BotCommand(command="songs", description="🎶 Мои песни"),
        BotCommand(command="balance", description="💰 Мой баланс"),
        BotCommand(command="buy", description="🛒 Купить песни (пополнить баланс)"),
        BotCommand(command="invite_friend", description="👥 Пригласить друга"),
        BotCommand(command="promo_code", description="🎁 Ввести промокод"),
        BotCommand(command="help", description="❓ Помощь"),
    ]
    
    await bot.set_my_commands(commands, scope=BotCommandScopeDefault())
    logger.info("Команды меню установлены")


# Глобальные переменные для shutdown
_bot: Bot = None
_dp: Dispatcher = None
_shutdown = False


async def shutdown():
    """Корректное завершение"""
    global _shutdown
    if _shutdown:
        return
    _shutdown = True
    
    logger.info("Shutting down...")
    
    # Отменяем все фоновые задачи
    tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    logger.info(f"Cancelling {len(tasks)} tasks...")
    
    for task in tasks:
        task.cancel()
    
    await asyncio.gather(*tasks, return_exceptions=True)
    
    # Закрываем БД
    await close_db()
    
    # Закрываем сессию бота
    if _bot:
        await _bot.session.close()
    
    logger.info("Shutdown complete")


def handle_signal(sig):
    """Обработчик сигналов"""
    logger.info(f"Received signal {sig}")
    asyncio.create_task(shutdown())



async def main():
    global _bot, _dp
    
    # Инициализация базы данных
    await init_db()
    logger.info("База данных инициализирована")
    
    # Инициализация таблицы задач
    from services.task_manager import init_tasks_table, restore_pending_tasks, cleanup_old_tasks
    await init_tasks_table()
    await cleanup_old_tasks(hours=24)
    
    # Инициализация бота
    _bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML)
    )

    from services.openai_service import set_bot_instance
    set_bot_instance(_bot)

    init_broadcast_service(_bot)
    
    # Восстанавливаем незавершённые задачи
    asyncio.create_task(restore_pending_tasks(_bot))
    
    # Устанавливаем команды меню
    await set_bot_commands(_bot)
    
    # Запускаем фоновые задачи
    from services.background_tasks import start_background_tasks
    await start_background_tasks(_bot)
    
    # Инициализация диспетчера
    _dp = Dispatcher()
    
    # Подключаем middleware
    from middlewares.throttling import ThrottlingMiddleware, LoggingMiddleware
    from middlewares.timeout import TimeoutMiddleware

    _dp.message.middleware(TimeoutMiddleware(timeout=60.0))  # НОВОЕ
    _dp.callback_query.middleware(TimeoutMiddleware(timeout=60.0))  # НОВОЕ
    _dp.message.middleware(ThrottlingMiddleware())
    _dp.callback_query.middleware(ThrottlingMiddleware())
    _dp.message.middleware(LoggingMiddleware())
    _dp.callback_query.middleware(LoggingMiddleware())
    
    # Регистрация роутеров
    _dp.include_router(admin.router)
    _dp.include_router(menu.router)
    _dp.include_router(payment.router)
    _dp.include_router(start.router)
    
    # Обработка сигналов
    loop = asyncio.get_event_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, lambda s=sig: handle_signal(s))
    
    logger.info("Бот запущен!")
    
    try:
        await resume_pending_broadcasts(_bot)
        await _dp.start_polling(_bot)
    except asyncio.CancelledError:
        logger.info("Polling cancelled")
    finally:
        await shutdown()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
