import os
import tempfile
import asyncio
import base64
import logging
import time
import binascii
from urllib.parse import parse_qs

from aiogram import Router, F, Bot
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters import CommandStart, CommandObject
from aiogram.fsm.context import FSMContext
from keyboards.inline import get_payment_keyboard_with_context
from services.file_storage import save_file_to_web
from keyboards.inline import (
    get_occasions_keyboard, get_genres_keyboard, 
    get_generate_button, get_payment_keyboard,
    get_gender_keyboard, get_artists_keyboard,
    get_description_choice_keyboard, get_structuring_keyboard,
    get_language_keyboard, get_translation_keyboard,
    get_voice_gender_keyboard  # <-- НОВЫЙ ИМПОРТ
)
from config import OCCASION_DESCRIPTIONS, GENRE_DESCRIPTIONS, GENRE_ARTISTS
from states.song import SongCreation
from services.openai_service import generate_song_lyrics, improve_song_lyrics, transcribe_voice, format_lyrics_structure, prepare_lyrics_for_user, generate_title_from_lyrics
from database.db import (
    get_or_create_user, get_balance, save_draft, get_draft, 
    delete_draft, deduct_balance, save_song, get_user_songs,
    check_qr_code_used, mark_qr_code_used,
    add_balance, get_user_songs_count
)
from services.analytics import send_analytics, send_yandex_goal
from services.yandex_api import metrica
import random
from config import CHANNEL_URL, CHANNEL_USERNAME, PHOTO_BOT_URL, PHOTO_BOT_USERNAME
from services.rate_limiter import (
    check_text_generation_limit, record_text_generation,
    is_generating, set_generating, clear_generating
)


router = Router()
logger = logging.getLogger(__name__)

async def safe_delete(msg):
    """Безопасное удаление сообщения"""
    if msg is None:
        return
    try:
        await asyncio.wait_for(msg.delete(), timeout=5)
    except:
        pass

def pluralize(n: int, one: str, few: str, many: str) -> str:
    """Склонение слов"""
    n = abs(n) % 100
    n1 = n % 10
    if n > 10 and n < 20:
        return many
    if n1 > 1 and n1 < 5:
        return few
    if n1 == 1:
        return one
    return many

@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, command: CommandObject):
    """Обработчик команды /start"""
    try:
        await state.clear()
    except Exception as e:
        logger.error(f"Error clearing state: {e}")

    from config import MAINTENANCE_MODE
    if MAINTENANCE_MODE:
        await message.answer(
            "🔧 <b>Технические работы</b>\n\n"
            "Сейчас бот временно недоступен — ведём обновление.\n"
            "Пожалуйста, дождитесь уведомления. Все не сгенерерированные песни - вернутся на баланс. Скоро всё заработает!\n\n",
            parse_mode="HTML"
        )
        return

    args = command.args
    
    utms = {
        "utm_source": None,
        "utm_medium": None,
        "utm_campaign": None,
        "utm_content": None,
        "utm_term": None,
        "ym_client_id": None
    }
    
    referrer_id = None
    bonus_songs = 0
    qr_code = None

    if args:
        logger.info(f"▶️ START COMMAND received. Args: {args}")
        try:
            if "_" in args and "=" not in args:
                parts = args.split("_")
                try:
                    if len(parts) >= 1: utms["utm_source"] = parts[0]
                    if len(parts) >= 2: utms["utm_medium"] = parts[1]
                    if len(parts) >= 3: utms["utm_campaign"] = parts[2]
                    if len(parts) >= 4: utms["utm_content"] = parts[3]
                    
                    if len(parts) >= 5:
                        try:
                            if(parts[0] == 'qrcode'):
                                bonus_songs = int(parts[4])
                            else:
                                utms["ym_client_id"] = parts[4]
                        except ValueError:
                            utms["ym_client_id"] = parts[4]
                    
                    if len(parts) >= 6:
                        qr_code = parts[5]
                    
                    if len(parts) >= 7:
                        utms["ym_client_id"] = parts[6]
                    
                    logger.info(f"✅ Parsed Compact UTMs: {utms}")
                except Exception as e:
                    logger.error(f"⚠️ Error parsing compact params: {e}")

            else:
                try:
                    padding = len(args) % 4
                    if padding:
                        args_padded = args + "=" * (4 - padding)
                    else:
                        args_padded = args
                    
                    decoded_bytes = base64.urlsafe_b64decode(args_padded)
                    decoded_str = decoded_bytes.decode("utf-8")
                    
                    if "=" in decoded_str:
                        from urllib.parse import parse_qs
                        parsed = parse_qs(decoded_str)
                        for key, values in parsed.items():
                            clean_key = key.strip()
                            if clean_key in utms and values:
                                utms[clean_key] = values[0]
                        logger.info(f"✅ Parsed Base64 UTMs: {utms}")
                    else:
                        utms["utm_source"] = decoded_str
                        logger.info(f"✅ Decoded Base64 string: {decoded_str}")

                except (binascii.Error, UnicodeDecodeError, ValueError):
                    logger.info(f"ℹ️ Start param is plain text: {args}")
                    utms["utm_source"] = args

        except Exception as global_arg_error:
            logger.error(f"⚠️ Error processing start args: {global_arg_error}")
            if not utms["utm_source"]:
                utms["utm_source"] = args

    try:
        ym_client_id = utms.get('ym_client_id')
        
        if not ym_client_id:
            ym_client_id = f"{int(time.time())}{random.randint(100000000, 999999999)}"
        asyncio.create_task(
            metrica.upload_conversion(
                client_id=ym_client_id, 
                goal_name="podpiska-na-bota",
                user_id=message.from_user.id
            )
        )

        analytics_param = utms.get("utm_source", "organic")
        asyncio.create_task(send_analytics(message.from_user.id, analytics_param))
    except Exception as e:
        logger.error(f"Analytics dispatch error: {e}")
    
    try:
        user = await get_or_create_user(
            user_id=message.from_user.id,
            username=message.from_user.username,
            first_name=message.from_user.first_name,
            last_name=message.from_user.last_name,
            referrer_id=referrer_id,
            utm_source=utms.get("utm_source"),
            utm_medium=utms.get("utm_medium"),
            utm_campaign=utms.get("utm_campaign"),
            utm_content=utms.get("utm_content"),
            utm_term=utms.get("utm_term"),
            ym_client_id=utms.get("ym_client_id", None)
        )
        
        if bonus_songs > 0 and qr_code and utms.get("utm_source") == "qrcode":
            success = await mark_qr_code_used(message.from_user.id, qr_code)
            
            if success:
                await add_balance(
                    message.from_user.id, 
                    bonus_songs, 
                    f"Бонус с QR-кода: {qr_code}"
                )
                
                logger.info(f"🎁 QR bonus: +{bonus_songs} songs for user {message.from_user.id}, qr: {qr_code}")
                
                bonus_text = f"Тебе начислено <b>{bonus_songs}</b> {pluralize(bonus_songs, 'песня', 'песни', 'песен')}!"
                await message.answer(bonus_text, parse_mode="HTML")
            else:
                logger.info(f"⚠️ QR {qr_code} already used, user {message.from_user.id} gets nothing")

        if user.get("is_new", False):
            from services.notifications import notify_new_user
            await notify_new_user(
                message.bot,
                user_id=message.from_user.id,
                username=message.from_user.username,
                first_name=message.from_user.first_name,
                referrer_id=referrer_id,
                utms=utms
            )
        
        await delete_draft(message.from_user.id)
        
        user_name = message.from_user.first_name or "друг"
        
        text = (
            f"Привет, {user_name}!\n"
            f"👋 На Репите на связи!\n\n"
            f"Какую песню ты хотел бы создать? Можешь выбрать из списка или написать свой вариант.\n\n"
            f"Ну что, поехали?! 🎶\n"
            f"👇👇👇"
        )
        
        await message.answer(text, reply_markup=get_language_keyboard(message.from_user.id))
        await state.set_state(SongCreation.waiting_for_language)
    except Exception as db_error:
        logger.critical(f"☠️ DATABASE ERROR in start: {db_error}")
        await message.answer("Попробуйте нажать /start еще раз.")
        return


@router.callback_query(SongCreation.waiting_for_language, F.data.startswith("lang:"))
async def process_language(callback: CallbackQuery, state: FSMContext):
    lang_code = callback.data.split(":")[1]
    
    await state.update_data(language_code=lang_code) 
    
    await callback.message.edit_text(
        "Супер! Теперь выбери повод...",
        reply_markup=get_occasions_keyboard()
    )
    await state.set_state(SongCreation.waiting_for_occasion)

# ============ ВЫБОР ПОВОДА ============

@router.callback_query(F.data.startswith("occasion:"))
async def process_occasion(callback: CallbackQuery, state: FSMContext):
    """Обработчик выбора повода"""
    occasion_key = callback.data.split(":")[1]
    user_id = callback.from_user.id
    
    await safe_delete(callback.message)
    
    if occasion_key == "custom":
        await callback.message.answer(
            "Расскажи, какую песню ты хотел бы создать? По какому поводу?"
        )
        await state.set_state(SongCreation.waiting_for_custom_occasion)
    else:
        description = OCCASION_DESCRIPTIONS.get(occasion_key, "")
        await state.update_data(occasion=occasion_key, occasion_text=description)
        
        await save_draft(user_id, occasion=occasion_key, occasion_text=description)
        
        await callback.message.answer(f"Тип песни: {description}")
        
        await callback.message.answer(
            "В каком жанре делаем песню? Можешь выбрать из списка или написать свой.",
            reply_markup=get_genres_keyboard()
        )
        await state.set_state(SongCreation.waiting_for_genre)
    
    await callback.answer()


@router.message(SongCreation.waiting_for_custom_occasion)
async def process_custom_occasion(message: Message, state: FSMContext):
    """Обработчик ввода своего повода"""
    custom_occasion = message.text
    user_id = message.from_user.id
    
    occasion_text = f"✨ {custom_occasion}"
    await state.update_data(occasion="custom", occasion_text=occasion_text)
    
    await save_draft(user_id, occasion="custom", occasion_text=occasion_text)
    
    await message.answer(f"Тип песни: {occasion_text}")
    
    await message.answer(
        "В каком жанре делаем песню? Можешь выбрать из списка или написать свой.",
        reply_markup=get_genres_keyboard()
    )
    await state.set_state(SongCreation.waiting_for_genre)


# ============ ВЫБОР ЖАНРА ============

@router.callback_query(F.data.startswith("genre:"))
async def process_genre(callback: CallbackQuery, state: FSMContext):
    """Обработчик выбора жанра"""
    genre_key = callback.data.split(":")[1]
    user_id = callback.from_user.id
    
    await safe_delete(callback.message)
    
    if genre_key == "custom":
        await callback.message.answer(
            "🎵 <b>Напиши жанр или стиль музыки</b>\n\n"
            "Примеры:\n"
            "• <i>Поп-рок с элементами электроники</i>\n"
            "• <i>Лёгкий джаз</i>\n"
            "• <i>Грустный лоу-фай</i>\n\n"
            "💡 Также можешь указать артиста для вдохновения:\n"
            "• <i>В стиле Монеточки</i>\n"
            "• <i>Как у Imagine Dragons</i>\n\n"
            "⚠️ <i>Мы не копируем голоса, но передадим похожее звучание.</i>",
            parse_mode="HTML"
        )
        await state.set_state(SongCreation.waiting_for_custom_genre)
    else:
        description = GENRE_DESCRIPTIONS.get(genre_key, "")
        await state.update_data(genre=genre_key, genre_text=description)
        
        await save_draft(user_id, genre=genre_key, genre_text=description)
        
        await callback.message.answer(f"Жанр: {description}")
        
        if genre_key in GENRE_ARTISTS and GENRE_ARTISTS[genre_key]:
            await callback.message.answer(
                "🎤 <b>Хочешь в стиле конкретного артиста?</b>\n\n"
                "Выбери из списка или укажи своего.\n"
                "Если не важно — нажми «Пропустить».",
                reply_markup=get_artists_keyboard(genre_key),
                parse_mode="HTML"
            )
            await state.set_state(SongCreation.waiting_for_artist)
        else:
            # === ИЗМЕНЕНО: Вместо описания -> выбор пола ===
            await send_voice_gender_request(callback.message)
            await state.set_state(SongCreation.waiting_for_voice_gender)
    
    await callback.answer()


@router.message(SongCreation.waiting_for_custom_genre)
async def process_custom_genre(message: Message, state: FSMContext):
    """Обработчик ввода своего жанра"""
    custom_genre = message.text
    user_id = message.from_user.id
    
    artist_keywords = ["в стиле", "как у", "типа", "похоже на", "как", "style"]
    has_artist = any(keyword in custom_genre.lower() for keyword in artist_keywords)
    
    genre_text = f"🎵 {custom_genre}"
    await state.update_data(genre="custom", genre_text=genre_text)
    
    await save_draft(user_id, genre="custom", genre_text=genre_text)
    
    if has_artist:
        await message.answer(
            f"Жанр: {genre_text}\n\n"
            f"<i>⚠️ Мы не копируем голоса артистов, но создадим трек "
            f"в похожем стиле и настроении.</i>",
            parse_mode="HTML"
        )
    else:
        await message.answer(f"Жанр: {genre_text}")
    
    # === ИЗМЕНЕНО: Вместо описания -> выбор пола ===
    await send_voice_gender_request(message)
    await state.set_state(SongCreation.waiting_for_voice_gender)


# ============ ВЫБОР АРТИСТА ============

@router.callback_query(F.data.startswith("artist:"))
async def process_artist(callback: CallbackQuery, state: FSMContext):
    """Обработчик выбора артиста"""
    artist_value = callback.data.split(":", 1)[1]
    user_id = callback.from_user.id
    
    await safe_delete(callback.message)
    
    if artist_value == "custom":
        await callback.message.answer(
            "✍️ Напиши имя артиста или группы, в стиле которых сделать песню:\n\n"
            "<i>Например: «Макс Корж», «Imagine Dragons», «Земфира»</i>",
            parse_mode="HTML"
        )
        await state.set_state(SongCreation.waiting_for_custom_artist)
        
    elif artist_value == "skip":
        await callback.message.answer("👌 Хорошо, сделаем без привязки к артисту.")
        # === ИЗМЕНЕНО: Вместо описания -> выбор пола ===
        await send_voice_gender_request(callback.message)
        await state.set_state(SongCreation.waiting_for_voice_gender)
        
    else:
        data = await state.get_data()
        current_genre = data.get("genre_text", "")
        
        new_genre_text = f"{current_genre}, в стиле {artist_value}"
        await state.update_data(genre_text=new_genre_text, artist=artist_value)
        
        await save_draft(user_id, genre_text=new_genre_text)
        
        await callback.message.answer(
            f"🎤 Отлично! Сделаем трек, вдохновлённый стилем <b>{artist_value}</b>\n\n"
            f"<i>Мы не копируем голос, но передадим характерное звучание и настроение.</i>",
            parse_mode="HTML"
        )
        # === ИЗМЕНЕНО: Вместо описания -> выбор пола ===
        await send_voice_gender_request(callback.message)
        await state.set_state(SongCreation.waiting_for_voice_gender)
    
    await callback.answer()


@router.message(SongCreation.waiting_for_custom_artist)
async def process_custom_artist(message: Message, state: FSMContext):
    """Обработчик ввода своего артиста"""
    custom_artist = message.text.strip()
    user_id = message.from_user.id
    
    data = await state.get_data()
    current_genre = data.get("genre_text", "")
    
    new_genre_text = f"{current_genre}, в стиле {custom_artist}"
    await state.update_data(genre_text=new_genre_text, artist=custom_artist)
    
    await save_draft(user_id, genre_text=new_genre_text)
    
    await message.answer(
        f"🎤 Отлично! Сделаем трек, вдохновлённый стилем <b>{custom_artist}</b>\n\n"
        f"<i>Мы не копируем голос, но передадим характерное звучание и настроение.</i>",
        parse_mode="HTML"
    )
    # === ИЗМЕНЕНО: Вместо описания -> выбор пола ===
    await send_voice_gender_request(message)
    await state.set_state(SongCreation.waiting_for_voice_gender)


# ============ НОВОЕ: ВЫБОР ПОЛА ГОЛОСА (ПЕРЕД ОПИСАНИЕМ) ============

async def send_voice_gender_request(message):
    """Спрашивает пол голоса ПЕРЕД описанием"""
    await message.answer(
        "🎤 <b>Выбери голос для песни:</b>\n\n"
        "👨 Мужской — сольный мужской вокал\n"
        "👩 Женский — сольный женский вокал\n"
        "👫 Дуэт — мужской и женский голос вместе\n"
        "🎲 Случайный — на усмотрение нейросети",
        reply_markup=get_voice_gender_keyboard(),
        parse_mode="HTML"
    )


@router.callback_query(SongCreation.waiting_for_voice_gender, F.data.startswith("voice_gender:"))
async def process_voice_gender(callback: CallbackQuery, state: FSMContext):
    """Обработчик выбора пола голоса (ДО описания)"""
    gender_key = callback.data.split(":")[1]  # m, f, duet, random
    
    await safe_delete(callback.message)
    
    # Сохраняем пол в FSM
    await state.update_data(vocal_gender=gender_key)
    
    # Показываем подтверждение
    gender_labels = {
        "m": "👨 Мужской голос",
        "f": "👩 Женский голос", 
        "duet": "👫 Дуэт (М+Ж)",
        "random": "🎲 Случайный"
    }
    label = gender_labels.get(gender_key, "🎤 Голос")

    if gender_key == "duet":
        await callback.message.answer(
            "⚠️ <b>Обратите внимание:</b>\n"
            "Модель не всегда идеально распределяет партии между мужским и женским голосом.\n"
            "Иногда партии могут смешаться.",
            parse_mode="HTML"
        )

    await callback.message.answer(f"Голос: {label}")
    
    # Переходим к описанию
    await send_description_request(callback.message)
    await state.set_state(SongCreation.waiting_for_description)
    await callback.answer()


# ============ ОПИСАНИЕ ПЕСНИ (запрос) ============

async def send_description_request(message: Message):
    """Отправляет запрос на описание песни"""
    text = (
        "Ну а теперь самое главное!\n"
        "Жанр и повод есть — сделаем песню по-настоящему личной 🎯\n\n"
        "💬 Напиши всё, что может вдохновить:\n"
        "– Как зовут героя или героиню песни?\n"
        "– Чем он/она запомнился? Какие фишки?\n"
        "– Есть ли смешные истории или любимые фразы?\n"
        "– Что хочется передать этим треком — любовь, угар, благодарность?\n\n"
        "🎤 Хочешь — расскажи голосом, я всё уловлю."
        "Или нажми кнопку ниже, чтобы вставить <b>готовые стихи</b>."
    )
    await message.answer(text, reply_markup=get_description_choice_keyboard(), parse_mode="HTML")


# ============ ОПИСАНИЕ ПЕСНИ (обработка) ============

@router.message(SongCreation.waiting_for_description, F.text)
async def process_description_text(message: Message, state: FSMContext):
    """Обработчик текстового описания песни"""
    description = message.text
    user_id = message.from_user.id
    
    # Проверка: не идёт ли уже генерация
    if is_generating(user_id):
        await message.answer("⏳ Подожди, предыдущий текст ещё генерируется...")
        return

    # Проверка лимита
    limit = await check_text_generation_limit(user_id)
    if not limit["allowed"]:
        if limit["reason"] == "rate_limit":
            await message.answer(
                f"⏳ Слишком быстро! Подожди {limit['wait_seconds']} сек и попробуй снова."
            )
        elif limit["reason"] == "daily_limit":
            await message.answer(
                "🔒 <b>Суточный лимит генераций текста исчерпан</b>\n\n"
                "Бесплатно доступно 15 генераций в день.\n"
                "Купи песни — и лимит снимется! 🚀",
                reply_markup=get_payment_keyboard(),
                parse_mode="HTML"
            )
        return
    
    record_text_generation(user_id)
    set_generating(user_id)
    
    await state.update_data(description=description)
    
    data = await state.get_data()
    language = data.get("language_code", "Russian")
    
    wait_msg = await message.answer("⏳ Генерирую текст песни...")
    
    try:    
        # === ИЗМЕНЕНО: передаём vocal_gender ===
        result = await generate_song_lyrics(
            occasion=data.get('occasion_text', 'Не указан'),
            genre=data.get('genre_text', 'Не указан'),
            description=description,
            artist=data.get('artist'),
            language=language,
            vocal_gender=data.get('vocal_gender')  # <-- НОВОЕ
        )
        
        await safe_delete(wait_msg)
        
        await state.update_data(
            current_lyrics=result["lyrics"],
            song_title=result["title"]
        )
        
        await save_draft(
            user_id,
            description=description,
            lyrics=result["lyrics"],
            song_title=result["title"]
        )
        
        display_lyrics = prepare_lyrics_for_user(result['lyrics'])
        
        response_text = f"{result['comment']}\n\n"
        if result["title"]:
            response_text += f"🎵 <b>{result['title']}</b>\n\n"
        response_text += f"{display_lyrics}\n\n"
        response_text += "Как тебе? Что поменяем?"

        clear_generating(user_id)
        
        await message.answer(response_text, reply_markup=get_generate_button(), parse_mode="HTML")
        await state.set_state(SongCreation.waiting_for_lyrics_feedback)

    finally:
        clear_generating(user_id)


@router.message(SongCreation.waiting_for_description, F.voice)
async def process_description_voice(message: Message, state: FSMContext, bot: Bot):
    """Обработчик голосового описания песни"""
    user_id = message.from_user.id

    if is_generating(user_id):
        await message.answer("⏳ Подожди, предыдущий текст ещё генерируется...")
        return
    
    # Проверка лимита
    limit = await check_text_generation_limit(user_id)
    if not limit["allowed"]:
        if limit["reason"] == "rate_limit":
            await message.answer(
                f"⏳ Слишком быстро! Подожди {limit['wait_seconds']} сек и попробуй снова."
            )
        elif limit["reason"] == "daily_limit":
            await message.answer(
                "🔒 <b>Суточный лимит генераций текста исчерпан</b>\n\n"
                "Бесплатно доступно 15 генераций в день.\n"
                "Купи песни — и лимит снимется! 🚀",
                reply_markup=get_payment_keyboard(),
                parse_mode="HTML"
            )
        return
    
    record_text_generation(user_id)
    set_generating(user_id)
    
    wait_msg = await message.answer("🎤 Расшифровываю голосовое сообщение...")
    try:
    
        voice = message.voice
        file = await bot.get_file(voice.file_id)
        
        with tempfile.NamedTemporaryFile(delete=False, suffix=".ogg") as tmp_file:
            tmp_path = tmp_file.name
            await bot.download_file(file.file_path, tmp_path)
        
        try:
            description = await transcribe_voice(tmp_path)
            
            os.unlink(tmp_path)
            
            await state.update_data(description=description)
            
            data = await state.get_data()
            language = data.get("language_code", "Russian")
            
            await wait_msg.edit_text(f"✅ Распознано: {description[:200]}{'...' if len(description) > 200 else ''}\n\n⏳ Генерирую текст песни...")
            
            # === ИЗМЕНЕНО: передаём vocal_gender ===
            result = await generate_song_lyrics(
                occasion=data.get('occasion_text', 'Не указан'),
                genre=data.get('genre_text', 'Не указан'),
                description=description,
                artist=data.get('artist', None),
                language=language,
                vocal_gender=data.get('vocal_gender')  # <-- НОВОЕ
            )
            
            await safe_delete(wait_msg)
            
            await state.update_data(
                current_lyrics=result["lyrics"],
                song_title=result["title"]
            )
            
            await save_draft(
                user_id,
                description=description,
                lyrics=result["lyrics"],
                song_title=result["title"]
            )
            
            response_text = f"{result['comment']}\n\n"
            if result["title"]:
                response_text += f"🎵 <b>{result['title']}</b>\n\n"
            response_text += f"{result['lyrics']}\n\n"
            response_text += "Как тебе? Что поменяем?"
            
            await message.answer(response_text, reply_markup=get_generate_button(), parse_mode="HTML")
            await state.set_state(SongCreation.waiting_for_lyrics_feedback)
            
        except Exception as e:
            await wait_msg.edit_text(f"❌ Ошибка при обработке голосового сообщения: {str(e)}")
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
        finally:
            clear_generating(user_id)
    finally:
        clear_generating(user_id)


# ============ РЕДАКТИРОВАНИЕ ТЕКСТА ============

@router.message(SongCreation.waiting_for_lyrics_feedback, F.text)
async def process_lyrics_feedback(message: Message, state: FSMContext):
    """Обработчик комментариев к тексту песни"""
    feedback = message.text
    user_id = message.from_user.id
    
    if is_generating(user_id):
        await message.answer("⏳ Подожди, предыдущий текст ещё генерируется...")
        return

    # Проверка лимита
    limit = await check_text_generation_limit(user_id)
    if not limit["allowed"]:
        if limit["reason"] == "rate_limit":
            await message.answer(
                f"⏳ Слишком быстро! Подожди {limit['wait_seconds']} сек и попробуй снова."
            )
        elif limit["reason"] == "daily_limit":
            await message.answer(
                "🔒 <b>Суточный лимит генераций текста исчерпан</b>\n\n"
                "Бесплатно доступно 15 генераций в день.\n"
                "Купи песни — и лимит снимется! 🚀",
                reply_markup=get_payment_keyboard(),
                parse_mode="HTML"
            )
        return
    
    record_text_generation(user_id)
    set_generating(user_id)
    
    data = await state.get_data()
    
    wait_msg = await message.answer("⏳ Вношу изменения в текст...")
    
    try:
        result = await improve_song_lyrics(
            occasion=data.get('occasion_text', 'Не указан'),
            genre=data.get('genre_text', 'Не указан'),
            description=data.get('description', ''),
            current_lyrics=data.get('current_lyrics', ''),
            feedback=feedback,
            artist=data.get('artist'),
            vocal_gender=data.get('vocal_gender')  # <-- НОВОЕ
        )
        
        await safe_delete(wait_msg)
        
        new_title = result["title"] if result["title"] else data.get("song_title", "")
        await state.update_data(
            current_lyrics=result["lyrics"],
            song_title=new_title
        )
        
        await save_draft(user_id, lyrics=result["lyrics"], song_title=new_title)
        
        display_lyrics = prepare_lyrics_for_user(result['lyrics'])
        
        response_text = f"{result['comment']}\n\n"
        if new_title:
            response_text += f"🎵 <b>{new_title}</b>\n\n"
        response_text += f"{display_lyrics}\n\n"
        response_text += "Как тебе теперь? Ещё что-то изменить?"
        
        await message.answer(response_text, reply_markup=get_generate_button(), parse_mode="HTML")
    finally:
        clear_generating(user_id)


# ============ ГЕНЕРАЦИЯ ПЕСНИ ============

@router.callback_query(F.data == "generate_song")
async def process_generate_song(callback: CallbackQuery, state: FSMContext, bot: Bot):
    """Генерация песни — пол голоса уже выбран ранее"""
    user_id = callback.from_user.id
    
    # Проверяем баланс
    balance = await get_balance(user_id)
    
    if balance < 1:
        from config import AUTO_GENERATE_AFTER_PAYMENT
        
        if AUTO_GENERATE_AFTER_PAYMENT:
            # Сохраняем флаг автогенерации в FSM
            await state.update_data(auto_generate=True)
            
            await callback.message.answer(
                "😔 У тебя закончились песни на балансе.\n\n"
                "Пополни баланс — песня сгенерируется автоматически! 🚀",
                reply_markup=get_payment_keyboard_with_context(has_draft=True)
            )
        else:
            await callback.message.answer(
                "😔 У тебя закончились песни на балансе.\n\n"
                "Пополни баланс, чтобы создать новую песню!",
                reply_markup=get_payment_keyboard()
            )
        await callback.answer()
        return
    
    # Берём пол из FSM (выбран ранее)
    data = await state.get_data()
    vocal_gender = data.get("vocal_gender", "random")
    is_demo_mode = False
    
    # Для duet передаём None (Suno сам разберётся с тегами в тексте)
    suno_gender = None
    if vocal_gender == "m":
        suno_gender = "m"
    elif vocal_gender == "f":
        suno_gender = "f"
    elif vocal_gender == "duet":
        suno_gender = None  # Дуэт — управляется через теги в тексте
    # random -> None
    
    await safe_delete(callback.message)
    
    # Списываем баланс
    success = await deduct_balance(user_id, 1, "Генерация песни")
    if not success:
        is_demo_mode = True
        await callback.message.answer("⚠️ Баланс закончился. Генерирую демо-версию...")
    
    if not is_demo_mode:
        await check_and_reward_referrer(user_id)
    
    # Получаем данные песни
    lyrics = data.get("current_lyrics", "")
    title = data.get("song_title", "")
    genre = data.get("genre_text", "")
    occasion = data.get("occasion_text", "")
    description = data.get("description", "")
    
    if not lyrics:
        draft = await get_draft(user_id)
        if draft:
            lyrics = draft.get("lyrics", "")
            title = draft.get("song_title", "") or title
            genre = draft.get("genre_text", "") or genre
            occasion = draft.get("occasion_text", "") or occasion
            description = draft.get("description", "") or description
    
    if not lyrics:
        if not is_demo_mode:
            await add_balance(user_id, 1, "Возврат: нет текста песни")
        await callback.message.answer("❌ Не найден текст песни. Создай новую через /song")
        return
    
    title = title or "Моя песня"
    genre = genre or "Поп"
    
    # Определяем текст голоса для сообщения
    gender_display = {
        "m": "Мужской",
        "f": "Женский",
        "duet": "Дуэт (М+Ж)",
    }
    gender_text = gender_display.get(vocal_gender, "Случайный")
    
    mode_text = "ДЕМО-ВЕРСИИ (30 сек)" if is_demo_mode else "ПЕСНИ"
    wait_msg = await callback.message.answer(
        f"🎶 <b>ГЕНЕРАЦИЯ {mode_text} НАЧАЛАСЬ!</b> ⚡️\n"
        f"🎤 Голос: {gender_text}\n\n"
        "┌ 🎼 Создание мелодии...\n"
        "├ 🎤 Синтез вокала...\n"
        "└ 🎧 Сведение трека...\n\n"
        "⏱ Обычно занимает 2-5 минут"
        "\n\nЕсли песня не сгенерировалась и не вернулась на баланс, то свяжитесь с нами используя команду /help",
        parse_mode="HTML"
    )
    
    from services.suno_service import generate_music, wait_for_music_with_progress
    
    from services.openai_service import prepare_lyrics_for_suno
    suno_lyrics = prepare_lyrics_for_suno(lyrics, vocal_gender=vocal_gender)

    gen_result = await generate_music(
        lyrics=suno_lyrics,
        title=title,
        genre=genre,
        instrumental=False,
        vocal_gender=suno_gender,  # m, f или None (для дуэта/random)
        is_promo=False
    )
    
    if not gen_result["success"]:
        if not is_demo_mode:
            await add_balance(user_id, 1, "Возврат: ошибка генерации")
        
        error_msg = gen_result.get('error', 'Неизвестная ошибка')
        
        if gen_result.get('retry_possible'):
            await wait_msg.edit_text(
                f"⚠️ <b>Временная ошибка сервера</b>\n\n"
                f"{error_msg}\n\n"
                f"Песня возвращена на баланс. Попробуй через пару минут!",
                parse_mode="HTML"
            )
        else:
            await wait_msg.edit_text(
                f"❌ Ошибка генерации:\n{error_msg}",
                parse_mode="HTML"
            )
        return
    
    task_id = gen_result["task_id"]
    provider_name = gen_result.get("provider")
    
    from services.task_manager import save_generation_task, complete_task, fail_task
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
    
    music_result = await wait_for_music_with_progress(
        task_id=task_id,
        message=wait_msg,
        timeout=900,
        interval=20,
        provider_name=provider_name
    )
    
    if music_result["status"] != "completed":
        from services.suno_service import check_music_status
        await asyncio.sleep(5)
        final_check = await check_music_status(task_id, provider_name=provider_name)
        
        if final_check["status"] == "completed":
            music_result = final_check
        else:
            if not is_demo_mode:
                await add_balance(user_id, 1, "Возврат: ошибка генерации")
            await wait_msg.edit_text(
                "❌ Ошибка: Превышено время ожидания\n\n"
                "Проблему уже решаем. Песня с баланса списана не будет. Попробуй немного позднее."
            )
            await fail_task(task_id, "Timeout")
            return
    
    await safe_delete(wait_msg)
    
    await complete_task(task_id)
    
    songs = music_result.get("songs", [])
    file_path_1 = songs[0].get("audio_url") if len(songs) > 0 else None
    file_path_2 = songs[1].get("audio_url") if len(songs) > 1 else None
    audio_id_1 = songs[0].get("id") if len(songs) > 0 else None
    audio_id_2 = songs[1].get("id") if len(songs) > 1 else None
    
    if not is_demo_mode:
        if file_path_1:
            file_path_1 = await save_file_to_web(file_path_1, user_id, f"gen_{task_id}_1")
        if file_path_2:
            file_path_2 = await save_file_to_web(file_path_2, user_id, f"gen_{task_id}_2")
    
    if is_demo_mode:
        from database.db import save_demo_song
        from services.audio_service import create_demo_audio
        
        demo_url = await create_demo_audio(file_path_1)
        if not demo_url:
            demo_url = file_path_1
        
        demo_id = await save_demo_song(
            user_id=user_id,
            title=title,
            occasion=occasion,
            genre=genre,
            description=description,
            lyrics=prepare_lyrics_for_user(lyrics),
            full_audio_url_1=file_path_1,
            full_audio_url_2=file_path_2,
            demo_audio_url=demo_url,
            suno_task_id=task_id,
            audio_id_1=audio_id_1,
            audio_id_2=audio_id_2
        )
        
        await delete_draft(user_id)
        
        await callback.message.answer(
            f"🎵 <b>Демо-версия готова!</b>\n\n"
            f"Название: {title}\n\n"
            f"<i>Это первые 30 секунд твоей песни.\n"
            f"Понравилось? Получи полную версию!</i>",
            parse_mode="HTML"
        )
        
        from aiogram.types import URLInputFile, FSInputFile
        from keyboards.inline import get_demo_payment_keyboard
        
        try:
            if demo_url.startswith('/') or demo_url.startswith('demos/'):
                audio_file = FSInputFile(demo_url, filename=f"{title}_demo.mp3")
            else:
                audio_file = URLInputFile(demo_url, filename=f"{title}_demo.mp3")
            
            await bot.send_audio(
                chat_id=user_id,
                audio=audio_file,
                title=f"{title} (демо 30 сек)",
                performer="На Репите",
                reply_markup=get_demo_payment_keyboard(demo_id)
            )
        except Exception as e:
            logger.error(f"Error sending demo: {e}")
            await callback.message.answer(
                f"🎵 Демо: {demo_url}",
                reply_markup=get_demo_payment_keyboard(demo_id)
            )
        
    else:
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
        
        await callback.message.answer(
            f"✅ <b>Песня готова!</b>\n"
            f"Второй вариант в подарок! 🎁\n\n"
            f"⚠️ <i>Файлы могут отправляться с небольшой задержкой (до 2-3 минут).</i>",
            parse_mode="HTML"
        )
        
        from aiogram.types import URLInputFile, FSInputFile
        from keyboards.inline import get_song_actions_keyboard
        
        script_dir = os.path.dirname(os.path.abspath(__file__))
        project_root = os.path.dirname(script_dir)
        cover_path = os.path.join(project_root, "assets", "cover.jpg")
        
        for i, song in enumerate(songs[:2], 1):
            audio_url = song.get("audio_url")

            if audio_url:
                try:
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
                    logger.warning(f"⚠️ Ошибка отправки по ссылке: {e}. Пробую скачать и загрузить...")
                    
                    try:
                        from services.suno_service import download_audio
                        from aiogram.types import BufferedInputFile
                        
                        file_bytes = await download_audio(audio_url)
                        
                        if file_bytes:
                            audio_file = BufferedInputFile(file_bytes, filename=f"{title}_{i}.mp3")
                            thumbnail = FSInputFile(cover_path) if os.path.exists(cover_path) else None
                            
                            await bot.send_audio(
                                chat_id=user_id,
                                audio=audio_file,
                                title=f"{title} (вариант {i})",
                                performer="На Репите",
                                thumbnail=thumbnail,
                                reply_markup=get_song_actions_keyboard(song_id, variant_number=i)
                            )
                        else:
                            raise Exception("Не удалось скачать файл")
                            
                    except Exception as e2:
                        logger.error(f"❌ Ошибка загрузки файла: {e2}")
                        await callback.message.answer(f"🎵 Вариант {i}: {audio_url}")
        
        await callback.message.answer(
            "💡 <b>Если отображаются ссылки вместо песен:</b>\n"
            "Попробуйте зайти в раздел /songs и открыть песню там — ссылки обновятся.",
            parse_mode="HTML"
        )
        
        await callback.message.answer(f"💰 Твой баланс: {new_balance} песен")

        # await send_channel_invite(callback.message, user_id)
        songs_count = await get_user_songs_count(user_id)

        if songs_count > 2:
            await _send_photo_bot_promo(callback.message)
    
    await state.clear()

async def check_and_reward_referrer(user_id: int):
    """Проверяет и награждает реферера при первой генерации"""
    from database.db import get_user, get_user_songs, reward_referrer
    
    user = await get_user(user_id)
    if not user:
        return
    
    referrer_id = user.get("referrer_id")
    if not referrer_id:
        return
    
    songs = await get_user_songs(user_id)
    if len(songs) > 0:
        return
    
    await reward_referrer(referrer_id, 1)
    await add_balance(user_id, 1, "Бонус за регистрацию по реферальной ссылке")


# ============ КНОПКА НАЗАД ============

@router.callback_query(F.data == "back_to_description_choice")
async def process_back_to_description(callback: CallbackQuery, state: FSMContext):
    """Возвращает к выбору: Описать самому или Вставить стихи"""
    await safe_delete(callback.message)
    await send_description_request(callback.message)
    await state.set_state(SongCreation.waiting_for_description)
    await callback.answer()

@router.callback_query(F.data == "back")
async def global_back_handler(callback: CallbackQuery, state: FSMContext):
    """Универсальный обработчик кнопки Назад"""
    current_state = await state.get_state()
    
    await safe_delete(callback.message)

    # 1. Жанр -> Повод
    if current_state == SongCreation.waiting_for_genre:
        await callback.message.answer(
            "Выбери повод:", 
            reply_markup=get_occasions_keyboard()
        )
        await state.set_state(SongCreation.waiting_for_occasion)

    # 2. Артист -> Жанр
    elif current_state == SongCreation.waiting_for_artist:
        await callback.message.answer(
            "В каком жанре делаем песню?", 
            reply_markup=get_genres_keyboard()
        )
        await state.set_state(SongCreation.waiting_for_genre)

    # 3. === НОВОЕ: Пол голоса -> Артист или Жанр ===
    elif current_state == SongCreation.waiting_for_voice_gender:
        data = await state.get_data()
        genre_key = data.get("genre")
        
        if genre_key in GENRE_ARTISTS and GENRE_ARTISTS[genre_key]:
            await callback.message.answer(
                "🎤 Хочешь в стиле конкретного артиста?",
                reply_markup=get_artists_keyboard(genre_key),
                parse_mode="HTML"
            )
            await state.set_state(SongCreation.waiting_for_artist)
        else:
            await callback.message.answer(
                "В каком жанре делаем песню?", 
                reply_markup=get_genres_keyboard()
            )
            await state.set_state(SongCreation.waiting_for_genre)

    # 4. === ИЗМЕНЕНО: Описание -> Пол голоса (вместо артиста) ===
    elif current_state == SongCreation.waiting_for_description:
        await send_voice_gender_request(callback.message)
        await state.set_state(SongCreation.waiting_for_voice_gender)

    # 5. Свой текст -> Описание
    elif current_state == SongCreation.waiting_for_own_lyrics:
        await send_description_request(callback.message)
        await state.set_state(SongCreation.waiting_for_description)

    await callback.answer()


# ============ СВОЙ ТЕКСТ ============

@router.callback_query(F.data == "input_own_lyrics")
async def callback_own_lyrics(callback: CallbackQuery, state: FSMContext):
    """Пользователь хочет ввести свой текст"""
    await safe_delete(callback.message)

    back_markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_description_choice")]
    ])
    
    await callback.message.answer(
        "📝 <b>Отправь мне полный текст песни</b>\n\n"
        "Я не буду его менять, а просто использую для генерации музыки.\n"
        "Желательно разметить структуру ( [Куплет], [Припев] ), но не обязательно.",
        parse_mode="HTML",
        reply_markup=back_markup
    )
    await state.set_state(SongCreation.waiting_for_own_lyrics)
    await callback.answer()

@router.message(SongCreation.waiting_for_own_lyrics, F.text)
async def process_own_lyrics_text(message: Message, state: FSMContext):
    """Обработчик ввода своего текста"""
    custom_lyrics = message.text
    user_id = message.from_user.id
    
    data = await state.get_data()
    target_lang = data.get("language_code", "ru")
    
    lines = custom_lyrics.split('\n')
    first_line = lines[0].strip() if lines else ""
    if first_line and len(first_line) < 50 and not first_line.startswith('['):
        song_title = first_line
    else:
        song_title = await generate_title_from_lyrics(custom_lyrics)
    
    await state.update_data(
        current_lyrics=custom_lyrics,
        song_title=song_title,
        description="Свой текст"
    )

    if target_lang != "ru":
        await message.answer(
            f"📝 <b>Текст принят!</b>\n\n"
            f"Ты выбрал язык песни: <b>{target_lang.upper()}</b>.\n"
            f"Твой текст будет отправлен в генератор как есть.\n\n"
            f"Хочешь, я переведу его на {target_lang.upper()} с помощью ИИ, сохранив рифму?",
            reply_markup=get_translation_keyboard(target_lang),
            parse_mode="HTML"
        )
        await state.set_state(SongCreation.waiting_for_translation_choice)
        return

    await ask_about_structure(message, state)


@router.callback_query(SongCreation.waiting_for_translation_choice, F.data == "translate:yes")
async def process_translation_yes(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    text = data.get("current_lyrics")
    lang = data.get("language_code")
    
    await callback.message.edit_text("⏳ <b>Перевожу текст...</b> (это может занять секунд 10)", parse_mode="HTML")
    
    from services.openai_service import translate_lyrics
    translated_text = await translate_lyrics(text, lang)
    
    await state.update_data(current_lyrics=translated_text)
    
    await callback.message.answer(
        f"✅ <b>Готово! Перевод:</b>\n\n{translated_text}\n\nТеперь к структуре...",
    )
    await ask_about_structure(callback.message, state)

@router.callback_query(SongCreation.waiting_for_translation_choice, F.data == "translate:no")
async def process_translation_no(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text("👌 Оставляем оригинал.")
    await ask_about_structure(callback.message, state)

async def ask_about_structure(message: Message, state: FSMContext):
    """Предложение структурировать текст"""
    await message.answer(
        "Хочешь, я расставлю теги (Куплет/Припев)?...",
        reply_markup=get_structuring_keyboard()
    )
    await state.set_state(SongCreation.waiting_for_structuring_choice)


@router.callback_query(SongCreation.waiting_for_structuring_choice, F.data == "structure:yes")
async def process_structure_yes(callback: CallbackQuery, state: FSMContext):
    """Пользователь согласился на авто-структуру"""
    data = await state.get_data()
    original_lyrics = data.get("current_lyrics", "")
    user_id = callback.from_user.id
    title = data.get("song_title", "Моя песня")
    if title in ["Моя песня", "My Song", ""] or not title.strip():
        title = await generate_title_from_lyrics(data.get("current_lyrics", ""))
        await state.update_data(song_title=title)
    
    await callback.message.edit_text("⏳ Анализирую структуру текста...")
    
    formatted_lyrics = await format_lyrics_structure(original_lyrics)
    
    await state.update_data(current_lyrics=formatted_lyrics)
    
    await save_draft(
        user_id,
        description="Авторский текст (отформатирован)",
        lyrics=formatted_lyrics,
        song_title=title
    )
    
    
    display_lyrics = prepare_lyrics_for_user(formatted_lyrics)
    
    response_text = f"✨ <b>Готово! Я расставил теги:</b>\n\n"
    response_text += f"🎵 <b>{title}</b>\n\n"
    response_text += f"{display_lyrics}\n\n"
    response_text += "Всё верно? Можно генерировать!"
    
    await callback.message.edit_text(response_text, reply_markup=get_generate_button(), parse_mode="HTML")
    await state.set_state(SongCreation.waiting_for_lyrics_feedback)


@router.callback_query(SongCreation.waiting_for_structuring_choice, F.data == "structure:no")
async def process_structure_no(callback: CallbackQuery, state: FSMContext):
    """Пользователь отказался от структуры"""
    data = await state.get_data()
    lyrics = data.get("current_lyrics", "")
    title = data.get("song_title", "Моя песня")
    if title in ["Моя песня", "My Song", ""] or not title.strip():
        title = await generate_title_from_lyrics(data.get("current_lyrics", ""))
        await state.update_data(song_title=title)
    user_id = callback.from_user.id
    
    await save_draft(
        user_id,
        description="Авторский текст",
        lyrics=lyrics,
        song_title=title
    )

    display_lyrics = prepare_lyrics_for_user(lyrics)
    
    response_text = f"✅ <b>Оставил текст как есть:</b>\n\n"
    response_text += f"🎵 <b>{title}</b>\n\n"
    preview = display_lyrics[:300] + "..." if len(display_lyrics) > 300 else display_lyrics
    response_text += f"{preview}\n\n"
    response_text += "Жми кнопку, чтобы создать музыку! 👇"
    
    await callback.message.edit_text(response_text, reply_markup=get_generate_button(), parse_mode="HTML")
    await state.set_state(SongCreation.waiting_for_lyrics_feedback)


async def _send_photo_bot_promo(message: Message):
    """Промо фото-бота"""
    text = (
        f"💡 <b>Понравился бот?</b>\n\n"
        f"Подпишись на канал {CHANNEL_USERNAME}!\n\n"
        f"🎨 <b>Также попробуй наш новый бот! Дарим бесплатную генерацию!</b>\n"
        f"{PHOTO_BOT_USERNAME} — редактор фото и генерация картинок с ИИ:\n"
        f"✨ Улучшение фото\n"
        f"🖼 Генерация изображений\n"
        f"🎭 Стилизация и эффекты"
    )
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎨 Попробовать", url=PHOTO_BOT_URL)]
    ])
    
    await message.answer(text, reply_markup=keyboard)

async def send_channel_invite(message: Message, user_id: int):
    """Приглашение в канал после генерации (показываем не каждый раз)"""
    
    text = (
        f"💡 <b>Понравился бот?</b>\n\n"
        f"Подпишись на канал {CHANNEL_USERNAME} — там:\n"
        f"🆕 Обновления\n"
        f"🎁 Ежедневные розыгрыши\n"
        f"🎟 Промокоды"
    )
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 Подписаться", url=CHANNEL_URL)]
    ])
    
    await message.answer(text, reply_markup=keyboard)