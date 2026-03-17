"""
Менеджер задач для отслеживания активных генераций.
Позволяет восстановить задачи после рестарта бота.
"""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional, Set

import aiomysql

import database.db as db_system

from services.file_storage import save_file_to_web
from services.openai_service import prepare_lyrics_for_user

logger = logging.getLogger(__name__)

# Множество активных задач (task_id)
active_tasks: Set[str] = set()


async def init_tasks_table():
    """Создаёт таблицу для хранения активных задач"""
    async with db_system.pool.acquire() as conn:
        async with conn.cursor() as cursor:
            await cursor.execute("""
                CREATE TABLE IF NOT EXISTS active_tasks (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    task_id VARCHAR(255) UNIQUE,
                    user_id BIGINT,
                    task_type VARCHAR(50),
                    song_title VARCHAR(255),
                    lyrics TEXT,
                    genre VARCHAR(255),
                    occasion VARCHAR(255),
                    description TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    status VARCHAR(50) DEFAULT 'pending',
                    provider_name VARCHAR(50) DEFAULT NULL
                )
            """)
    logger.info("Tasks table initialized")


async def save_generation_task(
    task_id: str,
    user_id: int,
    song_title: str,
    lyrics: str,
    genre: str = "",
    occasion: str = "",
    description: str = "",
    provider_name: str = None
):
    """Сохраняет задачу генерации в БД"""
    async with db_system.pool.acquire() as conn:
        async with conn.cursor() as cursor:
            await cursor.execute("""
                REPLACE INTO active_tasks 
                (task_id, user_id, task_type, song_title, lyrics, genre, occasion, description, status, provider_name)
                VALUES (%s, %s, 'generation', %s, %s, %s, %s, %s, 'pending', %s)
            """, (task_id, user_id, song_title, lyrics, genre, occasion, description, provider_name))
    
    active_tasks.add(task_id)
    logger.info(f"Task {task_id} saved for user {user_id} via [{provider_name}]")


async def complete_task(task_id: str):
    """Помечает задачу как выполненную и удаляет из БД"""
    async with db_system.pool.acquire() as conn:
        async with conn.cursor() as cursor:
            await cursor.execute("DELETE FROM active_tasks WHERE task_id = %s", (task_id,))
    
    active_tasks.discard(task_id)
    logger.info(f"Task {task_id} completed and removed")


async def fail_task(task_id: str, error: str = ""):
    """Помечает задачу как неудачную"""
    async with db_system.pool.acquire() as conn:
        async with conn.cursor() as cursor:
            await cursor.execute(
                "UPDATE active_tasks SET status = 'failed' WHERE task_id = %s",
                (task_id,)
            )
    
    active_tasks.discard(task_id)
    logger.info(f"Task {task_id} failed: {error}")


async def get_pending_tasks() -> list:
    """Получает все незавершённые задачи"""
    async with db_system.pool.acquire() as conn:
        # Используем DictCursor для удобного доступа к полям по имени
        async with conn.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(
                "SELECT * FROM active_tasks WHERE status = 'pending'"
            )
            return await cursor.fetchall()


async def cleanup_old_tasks(hours: int = 1):
    """Удаляет старые задачи (старше N часов)"""
    async with db_system.pool.acquire() as conn:
        async with conn.cursor() as cursor:
            # MySQL синтаксис для работы с датами
            await cursor.execute(
                "DELETE FROM active_tasks WHERE created_at < DATE_SUB(NOW(), INTERVAL %s HOUR)",
                (hours,)
            )
    logger.info(f"Cleaned up tasks older than {hours} hours")


async def restore_pending_tasks(bot):
    """
    Восстанавливает незавершённые задачи после рестарта.
    Проверяет их статус и завершает/возвращает деньги.
    """
    from services.suno_service import check_music_status
    from database.db import add_balance, save_song, delete_draft
    from aiogram.types import URLInputFile
    
    tasks = await get_pending_tasks()
    
    if not tasks:
        logger.info("No pending tasks to restore")
        return
    
    logger.info(f"Found {len(tasks)} pending tasks to restore")
    
    for task in tasks:
        task_id = task['task_id']
        user_id = task['user_id']
        
        try:
            # Проверяем статус в Suno
            provider_name = task.get('provider_name')
            result = await check_music_status(task_id, provider_name=provider_name)
            
            if result["status"] == "completed":
                # Песня готова — отправляем пользователю
                songs = result.get("songs", [])
                
                if songs:
                    # Сохраняем в БД
                    raw_url_1 = songs[0].get("audio_url") if len(songs) > 0 else None
                    raw_url_2 = songs[1].get("audio_url") if len(songs) > 1 else None
                    
                    # === СОХРАНЯЕМ ЛОКАЛЬНО (если пользователь тестовый) ===
                    file_path_1 = await save_file_to_web(raw_url_1, user_id, "track_v1")
                    file_path_2 = await save_file_to_web(raw_url_2, user_id, "track_v2")
                    # ========================================================
                    audio_id_1 = songs[0].get("id") if len(songs) > 0 else None
                    audio_id_2 = songs[1].get("id") if len(songs) > 1 else None
                    
                    song_id = await save_song(
                        user_id=user_id,
                        title=task['song_title'],
                        occasion=task['occasion'],
                        genre=task['genre'],
                        description=task['description'],
                        lyrics=prepare_lyrics_for_user(task['lyrics']),
                        file_path=file_path_1,
                        file_path_2=file_path_2,
                        suno_task_id=task_id,
                        audio_id_1=audio_id_1,
                        audio_id_2=audio_id_2,
                        provider_name=task.get('provider_name')
                    )
                    
                    await delete_draft(user_id)
                    
                    # Уведомляем пользователя
                    try:
                        await bot.send_message(
                            user_id,
                            f"✅ <b>Твоя песня готова!</b>\n\n"
                            f"Извини за задержку — бот перезагружался.\n"
                            f"Вот твой трек:",
                            parse_mode="HTML"
                        )
                        
                        for i, song in enumerate(songs[:2], 1):
                            audio_url = song.get("audio_url")
                            if audio_url:
                                title = task['song_title']
                                try:
                                    # Попытка 1: Ссылка
                                    audio_file = URLInputFile(audio_url, filename=f"{title}_{i}.mp3")
                                    await bot.send_audio(
                                        chat_id=user_id,
                                        audio=audio_file,
                                        title=f"{title} (вариант {i})",
                                        performer="На Репите"
                                    )
                                except Exception:
                                    # Попытка 2: Скачивание
                                    try:
                                        file_bytes = await download_audio(audio_url)
                                        if file_bytes:
                                            audio_file = BufferedInputFile(file_bytes, filename=f"{title}_{i}.mp3")
                                            await bot.send_audio(
                                                chat_id=user_id,
                                                audio=audio_file,
                                                title=f"{title} (вариант {i})",
                                                performer="На Репите"
                                            )
                                        else:
                                            await bot.send_message(user_id, f"🎵 Вариант {i}: {audio_url}")
                                    except Exception:
                                        await bot.send_message(user_id, f"🎵 Вариант {i}: {audio_url}")
                    except Exception as e:
                        logger.error(f"Failed to send restored song to {user_id}: {e}")
                
                await complete_task(task_id)
                logger.info(f"Restored completed task {task_id} for user {user_id}")
                
            elif result["status"] == "failed":
                # Генерация не удалась — возвращаем песню
                await add_balance(user_id, 1, "Возврат: ошибка генерации при рестарте")
                
                try:
                    await bot.send_message(
                        user_id,
                        "❌ <b>Произошла ошибка</b>\n\n"
                        "К сожалению, генерация не удалась из-за перезагрузки бота.\n"
                        "Мы вернули 1 песню на твой баланс.\n\n"
                        "Попробуй ещё раз: /song",
                        parse_mode="HTML"
                    )
                except:
                    pass
                
                await fail_task(task_id, "Generation failed")
                
            else:
                # Ещё в процессе — продолжаем ждать
                logger.info(f"Task {task_id} still processing, will check again later")
                # Запускаем фоновую проверку
                asyncio.create_task(continue_waiting_task(bot, task))
                
        except Exception as e:
            logger.error(f"Error restoring task {task_id}: {e}")
            # При ошибке возвращаем песню
            await add_balance(user_id, 1, "Возврат: ошибка восстановления задачи")
            await fail_task(task_id, str(e))


async def continue_waiting_task(bot, task: dict, timeout: int = 300, interval: int = 15):
    """Продолжает ожидание незавершённой задачи"""
    from services.suno_service import check_music_status
    from database.db import add_balance, save_song, delete_draft
    from aiogram.types import URLInputFile
    
    task_id = task['task_id']
    user_id = task['user_id']
    elapsed = 0
    
    while elapsed < timeout:
        await asyncio.sleep(interval)
        elapsed += interval
        
        provider_name = task.get('provider_name')
        result = await check_music_status(task_id, provider_name=provider_name)
        
        if result["status"] == "completed":
            songs = result.get("songs", [])
            
            if songs:
                # Получаем исходные ссылки
                raw_url_1 = songs[0].get("audio_url") if len(songs) > 0 else None
                raw_url_2 = songs[1].get("audio_url") if len(songs) > 1 else None
                
                # === СОХРАНЯЕМ ЛОКАЛЬНО (если пользователь тестовый) ===
                file_path_1 = await save_file_to_web(raw_url_1, user_id, "track_v1")
                file_path_2 = await save_file_to_web(raw_url_2, user_id, "track_v2")
                # ========================================================

                audio_id_1 = songs[0].get("id") if len(songs) > 0 else None
                audio_id_2 = songs[1].get("id") if len(songs) > 1 else None
                
                await save_song(
                    user_id=user_id,
                    title=task['song_title'],
                    occasion=task['occasion'],
                    genre=task['genre'],
                    description=task['description'],
                    lyrics=prepare_lyrics_for_user(task['lyrics']),
                    file_path=file_path_1,
                    file_path_2=file_path_2,
                    suno_task_id=task_id,
                    audio_id_1=audio_id_1,
                    audio_id_2=audio_id_2,
                    provider_name=task.get('provider_name')
                )
                
                await delete_draft(user_id)
                
                try:
                    await bot.send_message(user_id, "✅ <b>Песня готова!</b>", parse_mode="HTML")
                    for i, song in enumerate(songs[:2], 1):
                        audio_url = song.get("audio_url")
                        if audio_url:
                            title = task['song_title']
                            try:
                                # Попытка 1: Ссылка
                                audio_file = URLInputFile(audio_url, filename=f"{title}_{i}.mp3")
                                await bot.send_audio(
                                    chat_id=user_id,
                                    audio=audio_file,
                                    title=f"{title} (вариант {i})",
                                    performer="На Репите"
                                )
                            except Exception:
                                # Попытка 2: Скачивание
                                try:
                                    file_bytes = await download_audio(audio_url)
                                    if file_bytes:
                                        audio_file = BufferedInputFile(file_bytes, filename=f"{title}_{i}.mp3")
                                        await bot.send_audio(
                                            chat_id=user_id,
                                            audio=audio_file,
                                            title=f"{title} (вариант {i})",
                                            performer="На Репите"
                                        )
                                    else:
                                        await bot.send_message(user_id, f"🎵 Вариант {i}: {audio_url}")
                                except Exception:
                                    await bot.send_message(user_id, f"🎵 Вариант {i}: {audio_url}")
                except:
                    pass
            
            await complete_task(task_id)
            return
            
        elif result["status"] == "failed":
            await add_balance(user_id, 1, "Возврат: ошибка генерации")
            try:
                await bot.send_message(
                    user_id,
                    "❌ Генерация не удалась. Песня возвращена на баланс.",
                    parse_mode="HTML"
                )
            except:
                pass
            await fail_task(task_id, "Generation failed")
            return
    
    # Таймаут
    await add_balance(user_id, 1, "Возврат: таймаут генерации")
    await fail_task(task_id, "Timeout")