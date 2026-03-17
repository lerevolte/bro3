import asyncio
import logging
from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

from database.db import get_pending_payments, cleanup_old_pending_payments, update_payment_status, add_balance, get_draft, confirm_promo_usage, get_user
from services.yookassa_service import check_payment_async
from services.yandex_api import metrica
from config import AUTO_GENERATE_AFTER_PAYMENT

logger = logging.getLogger(__name__)


def plural_songs(n: int) -> str:
    """Склонение слова 'песня'"""
    if n % 10 == 1 and n % 100 != 11:
        return "песня"
    elif 2 <= n % 10 <= 4 and (n % 100 < 10 or n % 100 >= 20):
        return "песни"
    else:
        return "песен"

async def process_single_payment(bot: Bot, payment: dict):
    """Обрабатывает один платёж"""
    payment_id = payment["payment_id"]
    user_id = payment["user_id"]
    songs_count = payment["songs_count"]
    context = payment.get("context", "menu")
    
    try:
        result = await check_payment_async(payment_id)
    except Exception as e:
        logger.error(f"Payment check error {payment_id}: {e}")
        return
    
    status = result.get("status")
    
    # ✅ Обработка ошибок API
    if status == "error":
        error = result.get("error", "")
        
        if error == "invalid_credentials":
            # Критическая ошибка конфигурации — логируем один раз, не спамим
            logger.critical("YooKassa credentials invalid! Fix configuration.")
            return
        
        if error == "timeout":
            # Таймаут — попробуем в следующий раз
            logger.warning(f"Payment {payment_id} check timeout, will retry")
            return
        
        # Другие ошибки — пропускаем
        logger.error(f"Payment {payment_id} error: {error}")
        return
    
    if status == "succeeded":
        amount_val = result.get('amount', '0')

        # Начисляем песни
        new_balance = await add_balance(
            user_id,
            songs_count,
            f"Оплата картой {amount_val}₽"
        )

        # ✅ Метрика с таймаутом (не блокирует основной процесс)
        try:
            await asyncio.wait_for(
                metrica.upload_conversion(
                    client_id=str(user_id),
                    goal_name="payment",
                    user_id=user_id 
                ),
                timeout=10.0
            )

            logger.info(f"Metrica conversion sent for user {user_id}")
        except asyncio.TimeoutError:
            logger.warning(f"Metrica timeout for user {user_id}")
        except Exception as e:
            logger.error(f"Metrica error: {e}")
        
        # Обновляем статус
        await update_payment_status(payment_id, "succeeded")
        
        # ✅ Уведомление админов с таймаутом
        try:
            from services.notifications import notify_payment
            await asyncio.wait_for(
                notify_payment(
                    bot,
                    user_id=user_id,
                    amount=f"{amount_val}₽",
                    songs_count=songs_count,
                    payment_type="Карта (ЮKassa)"
                ),
                timeout=10.0
            )
        except asyncio.TimeoutError:
            logger.warning("Admin notification timeout")
        except Exception as e:
            logger.error(f"Admin notification error: {e}")
        
        # === ЛОГИКА ВЫБОРА КНОПКИ ===
        button = None
        action_text = ""
        real_context = context

        if context.startswith("promo_"):
            promo_code_name = context.split("_", 1)[1]
            await confirm_promo_usage(promo_code_name, user_id)
            
            if promo_code_name.startswith("DRAFT"):
                real_context = "menu"
            else:
                real_context = "promo"

        is_test_song = False

        # === ДЕМО ===
        if context.startswith("demo_"):
            demo_id = int(context.split("_")[1])
            
            from database.db import get_demo_by_id, claim_demo_song, save_song, deduct_balance
            from aiogram.types import URLInputFile
            
            demo = await get_demo_by_id(demo_id)
            
            if demo and demo['is_claimed'] == 0:
                await deduct_balance(user_id, 1, "Разблокировка демо-песни")
                await claim_demo_song(demo_id, user_id)
                
                await save_song(
                    user_id=user_id,
                    title=demo['title'],
                    occasion=demo['occasion'],
                    genre=demo['genre'],
                    description=demo['description'],
                    lyrics=demo['lyrics'],
                    file_path=demo['full_audio_url_1'],
                    file_path_2=demo['full_audio_url_2'],
                    suno_task_id=demo['suno_task_id'],
                    audio_id_1=demo['audio_id_1'],
                    audio_id_2=demo['audio_id_2']
                )
                
                # ✅ Отправка с таймаутом
                try:
                    await asyncio.wait_for(
                        _send_demo_files(bot, user_id, demo),
                        timeout=30.0
                    )
                    action_text = f"Полная версия «{demo['title']}» отправлена!"
                except asyncio.TimeoutError:
                    logger.error(f"Demo send timeout for user {user_id}")
                    action_text = "Песня разблокирована! Напиши /songs чтобы увидеть."
                except Exception as e:
                    logger.error(f"Error sending demo: {e}")
                
                button = None

        elif is_test_song:
            draft = await get_draft(user_id)
            
            if draft and draft.get("lyrics"):
                button = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🚀 Продолжить", callback_data="continue_promo_draft")]
                ])
                action_text = "✅ Оплата прошла! Твой черновик готов к генерации."
            else:
                button = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🎵 Создать промо-песню", callback_data="start_promo_creation")]
                ])
                action_text = "✅ Оплата прошла! Создай свою первую песню."

        elif context == "draft":
            if AUTO_GENERATE_AFTER_PAYMENT:
                # Проверяем, есть ли готовый черновик для автогенерации
                draft = await get_draft(user_id)
                if draft and draft.get("lyrics"):
                    button = None
                    action_text = "🚀 Оплата прошла! Запускаю генерацию твоей песни..."
                    # Запускаем автогенерацию в фоне
                    asyncio.create_task(
                        auto_generate_song(bot, user_id, draft)
                    )
                else:
                    button = InlineKeyboardMarkup(inline_keyboard=[
                        [InlineKeyboardButton(text="🎵 Сгенерировать песню", callback_data="generate_song")]
                    ])
                    action_text = "Теперь можешь сгенерировать песню!"
            else:
                button = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🎵 Сгенерировать песню", callback_data="generate_song")]
                ])
                action_text = "Теперь можешь сгенерировать песню!"
        
        else:
            button = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🚀 Продолжить создание", callback_data="menu:draft")],
                [InlineKeyboardButton(text="🎵 Новая песня", callback_data="new_song")]
            ])
            action_text = (
                "<b>Что дальше?</b>\n"
                "1. Нажмите «Продолжить создание», чтобы завершить текущую песню.\n"
                "2. Или «Новая песня», чтобы начать с нуля.\n\n"
                "⚠️ <b>Обратите внимание:</b> Баланс списывается только в момент получения готовых аудиофайлов. "
                "Сейчас вы просто пополнили баланс."
            )
        
        # ✅ Уведомление пользователя с таймаутом
        try:
            await asyncio.wait_for(
                bot.send_message(
                    user_id,
                    f"✅ <b>Оплата подтверждена!</b>\n\n"
                    f"🎵 Начислено: {songs_count} {plural_songs(songs_count)}\n"
                    f"💰 Твой баланс: {new_balance} {plural_songs(new_balance)}\n\n"
                    f"{action_text}",
                    parse_mode="HTML",
                    reply_markup=button
                ),
                timeout=10.0
            )
        except Exception as e:
            logger.error(f"Failed to notify user {user_id}: {e}")
        
        logger.info(f"Payment {payment_id} succeeded, {songs_count} songs added to user {user_id}")
        pass
    
    elif status == "canceled":
        # ✅ Сначала обновляем статус, потом уведомляем
        await update_payment_status(payment_id, "canceled")
        
        try:
            await bot.send_message(
                user_id,
                "❌ <b>Платёж отменён</b>\n\n"
                "Попробуй ещё раз или выбери другой способ оплаты.",
                parse_mode="HTML"
            )
        except Exception as e:
            logger.error(f"Failed to notify user {user_id}: {e}")
        
        logger.info(f"Payment {payment_id} canceled")

async def _send_demo_files(bot: Bot, user_id: int, demo: dict):
    """Отправка демо-файлов (вынесено для таймаута)"""
    from aiogram.types import URLInputFile
    
    await bot.send_message(
        user_id,
        f"🎉 <b>Полная версия разблокирована!</b>\n\n"
        f"🎵 {demo['title']}",
        parse_mode="HTML"
    )
    
    for i, url in enumerate([demo['full_audio_url_1'], demo['full_audio_url_2']], 1):
        if url:
            audio_file = URLInputFile(url, filename=f"{demo['title']}_{i}.mp3")
            await bot.send_audio(
                chat_id=user_id,
                audio=audio_file,
                title=f"{demo['title']} (вариант {i})",
                performer="На Репите"
            )
            
async def process_single_payment_safe(bot, payment):
    """Обёртка с жёстким таймаутом на обработку одного платежа"""
    payment_id = payment.get("payment_id", "unknown")
    try:
        await asyncio.wait_for(
            process_single_payment(bot, payment),
            timeout=60.0  # Максимум 60 сек на один платёж
        )
    except asyncio.TimeoutError:
        logger.error(f"⏰ TIMEOUT processing payment {payment_id} — skipping")
    except Exception as e:
        logger.error(f"💥 CRASH processing payment {payment_id}: {e}", exc_info=True)

async def check_pending_payments(bot):
    """
    Фоновая задача проверки платежей — с защитой от зависания.
    """
    logger.info("✅ check_pending_payments started")
    
    cycle_count = 0
    
    while True:
        cycle_count += 1
        
        try:
            logger.info(f"🔄 Payment check cycle #{cycle_count} starting...")
            
            payments = await asyncio.wait_for(
                get_pending_payments(),
                timeout=30.0
            )
            
            logger.info(f"📋 Found {len(payments)} pending payments")
            
            for payment in payments:
                await process_single_payment_safe(bot, payment)
                await asyncio.sleep(1)
            
            logger.info(f"✅ Payment check cycle #{cycle_count} done")
                
        except asyncio.TimeoutError:
            logger.error(f"⏰ get_pending_payments TIMEOUT in cycle #{cycle_count}")
        except Exception as e:
            logger.error(f"💥 Error in check_pending_payments cycle #{cycle_count}: {e}", exc_info=True)
        
        await asyncio.sleep(30)

async def auto_generate_song(bot: Bot, user_id: int, draft: dict):
    """
    Автоматическая генерация песни после оплаты.
    Берёт данные из черновика и запускает полный цикл генерации.
    """
    from database.db import deduct_balance, save_song, delete_draft, get_balance, add_balance
    from services.suno_service import generate_music, wait_for_music_with_progress
    from services.openai_service import prepare_lyrics_for_suno, prepare_lyrics_for_user
    from services.task_manager import save_generation_task, complete_task, fail_task
    from services.file_storage import save_file_to_web
    from aiogram.types import URLInputFile, BufferedInputFile
    import os
    
    try:
        lyrics = draft.get("lyrics", "")
        title = draft.get("song_title", "Моя песня")
        genre = draft.get("genre_text", "Поп")
        occasion = draft.get("occasion_text", "")
        description = draft.get("description", "")
        
        if not lyrics:
            await bot.send_message(user_id, "❌ Черновик пуст. Создай песню через /song")
            return
        
        # Списываем баланс
        success = await deduct_balance(user_id, 1, "Генерация песни (авто)")
        if not success:
            await bot.send_message(user_id, "❌ Не удалось списать баланс. Попробуй через /song")
            return
        
        # Отправляем сообщение о начале генерации
        wait_msg = await bot.send_message(
            user_id,
            "🎶 <b>ГЕНЕРАЦИЯ ПЕСНИ НАЧАЛАСЬ!</b> ⚡️\n\n"
            "┌ 🎼 Создание мелодии...\n"
            "├ 🎤 Синтез вокала...\n"
            "└ 🎧 Сведение трека...\n\n"
            "⏱ Обычно занимает 2-5 минут"
            "\n\nЕсли песня не сгенерировалась, то свяжитесь с нами используя команду /help",
            parse_mode="HTML"
        )
        
        # Подготавливаем текст для Suno
        # vocal_gender берём из черновика (его нет в drafts, ставим None)
        suno_lyrics = prepare_lyrics_for_suno(lyrics)
        
        # Генерация
        gen_result = await generate_music(
            lyrics=suno_lyrics,
            title=title,
            genre=genre,
            instrumental=False,
            vocal_gender=None,
            is_promo=False
        )
        
        if not gen_result["success"]:
            await add_balance(user_id, 1, "Возврат: ошибка автогенерации")
            await wait_msg.edit_text(
                f"❌ Ошибка генерации. Песня возвращена на баланс.\n"
                f"Попробуй через /song",
                parse_mode="HTML"
            )
            return
        
        task_id = gen_result["task_id"]
        provider_name = gen_result.get("provider")
        
        await save_generation_task(
            task_id=task_id,
            user_id=user_id,
            song_title=title,
            lyrics=lyrics,
            genre=genre,
            occasion=occasion,
            description=description,
            provider_name=provider_name
        )
        
        # Ожидание результата
        music_result = await wait_for_music_with_progress(
            task_id=task_id,
            message=wait_msg,
            timeout=900,
            interval=20,
            provider_name=provider_name
        )
        
        if music_result["status"] != "completed":
            # Повторная проверка
            from services.suno_service import check_music_status
            import asyncio as _asyncio
            await _asyncio.sleep(5)
            final_check = await check_music_status(task_id, provider_name=provider_name)
            
            if final_check["status"] == "completed":
                music_result = final_check
            else:
                await add_balance(user_id, 1, "Возврат: таймаут автогенерации")
                await wait_msg.edit_text("❌ Превышено время ожидания. Песня возвращена на баланс.")
                await fail_task(task_id, "Timeout")
                return
        
        try:
            await wait_msg.delete()
        except:
            pass
        
        await complete_task(task_id)
        
        # Обработка результата
        songs = music_result.get("songs", [])
        file_path_1 = songs[0].get("audio_url") if len(songs) > 0 else None
        file_path_2 = songs[1].get("audio_url") if len(songs) > 1 else None
        audio_id_1 = songs[0].get("id") if len(songs) > 0 else None
        audio_id_2 = songs[1].get("id") if len(songs) > 1 else None
        
        if file_path_1:
            file_path_1 = await save_file_to_web(file_path_1, user_id, f"gen_{task_id}_1")
        if file_path_2:
            file_path_2 = await save_file_to_web(file_path_2, user_id, f"gen_{task_id}_2")
        
        song_id = await save_song(
            user_id=user_id,
            title=title,
            occasion=occasion,
            genre=genre,
            description=description,
            lyrics=prepare_lyrics_for_user(lyrics),
            file_path=file_path_1,
            file_path_2=file_path_2,
            suno_task_id=task_id,
            audio_id_1=audio_id_1,
            audio_id_2=audio_id_2,
            provider_name=provider_name
        )
        
        await delete_draft(user_id)
        
        new_balance = await get_balance(user_id)
        
        await bot.send_message(
            user_id,
            f"✅ <b>Песня готова!</b>\n"
            f"Второй вариант в подарок! 🎁\n\n"
            f"⚠️ <i>Файлы могут отправляться с небольшой задержкой (до 2-3 минут).</i>",
            parse_mode="HTML"
        )
        
        # Отправляем аудио
        from keyboards.inline import get_song_actions_keyboard
        
        script_dir = os.path.dirname(os.path.abspath(__file__))
        project_root = os.path.dirname(script_dir)
        cover_path = os.path.join(project_root, "assets", "cover.jpg")
        
        for i, song_data in enumerate(songs[:2], 1):
            audio_url = song_data.get("audio_url")
            if audio_url:
                try:
                    from aiogram.types import FSInputFile
                    audio_file = URLInputFile(audio_url, filename=f"{title}_{i}.mp3")
                    thumbnail = FSInputFile(cover_path) if os.path.exists(cover_path) else None
                    
                    await bot.send_audio(
                        chat_id=user_id,
                        audio=audio_file,
                        title=f"{title} (вариант {i})",
                        performer="На Репите",
                        thumbnail=thumbnail,
                        reply_markup=get_song_actions_keyboard(song_id, variant_number=i)
                    )
                except Exception as e:
                    try:
                        from services.suno_service import download_audio
                        file_bytes = await download_audio(audio_url)
                        if file_bytes:
                            audio_file = BufferedInputFile(file_bytes, filename=f"{title}_{i}.mp3")
                            await bot.send_audio(
                                chat_id=user_id,
                                audio=audio_file,
                                title=f"{title} (вариант {i})",
                                performer="На Репите",
                                reply_markup=get_song_actions_keyboard(song_id, variant_number=i)
                            )
                        else:
                            await bot.send_message(user_id, f"🎵 Вариант {i}: {audio_url}")
                    except Exception as e2:
                        await bot.send_message(user_id, f"🎵 Вариант {i}: {audio_url}")
        
        await bot.send_message(user_id, f"💰 Твой баланс: {new_balance} песен")
        
        logger.info(f"✅ Auto-generation completed for user {user_id}, song_id={song_id}")
        
    except Exception as e:
        logger.error(f"❌ Auto-generation error for user {user_id}: {e}", exc_info=True)
        try:
            await bot.send_message(
                user_id,
                "❌ Произошла ошибка при автогенерации.\n"
                "Попробуй создать песню вручную: /song",
                parse_mode="HTML"
            )
        except:
            pass


async def start_background_tasks(bot: Bot):
    """Запуск всех фоновых задач"""
    asyncio.create_task(check_pending_payments(bot))
    asyncio.create_task(cleanup_expired_payments_task())
    asyncio.create_task(mysql_keepalive_task())  # <-- НОВОЕ
    
    from services.reminders import start_reminder_scheduler
    asyncio.create_task(start_reminder_scheduler(bot, interval_hours=6))
    
    logger.info("Background tasks started")

async def cleanup_expired_payments_task():
    """Очистка старых платежей раз в час"""
    while True:
        try:
            from database.db import cleanup_old_pending_payments
            count = await cleanup_old_pending_payments()
            if count > 0:
                logger.info(f"Cleaned up {count} expired payments")
        except Exception as e:
            logger.error(f"Cleanup error: {e}")
        
        await asyncio.sleep(3600)

async def mysql_keepalive_task():
    """Пингует MySQL каждые 2 минуты чтобы соединения не протухали"""
    while True:
        try:
            from database.db import pool, ensure_pool
            
            await ensure_pool()
            
            # Пинг — простой запрос чтобы соединение не умерло
            async with pool.acquire() as conn:
                async with conn.cursor() as cursor:
                    await asyncio.wait_for(
                        cursor.execute("SELECT 1"),
                        timeout=10.0
                    )
            
            logger.debug("💓 MySQL keepalive OK")
            
        except asyncio.TimeoutError:
            logger.error("⏰ MySQL keepalive TIMEOUT — pool may be stuck")
            # Пробуем пересоздать пул
            try:
                await ensure_pool()
            except Exception as e:
                logger.error(f"Failed to recreate pool: {e}")
                
        except Exception as e:
            logger.error(f"MySQL keepalive error: {e}")
            try:
                from database.db import ensure_pool
                await ensure_pool()
            except:
                pass
        
        await asyncio.sleep(120)  # Каждые 2 минуты