from aiogram import Router, F, Bot
from aiogram.types import Message, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from keyboards.inline import (
    get_main_menu_keyboard, get_new_song_button, get_generate_button,
    get_payment_keyboard, get_occasions_keyboard,
    get_language_keyboard
)
from database.db import (
    get_balance, get_draft, get_user_songs, get_user,
    get_referral_count, use_promo_code
)
from states.song import SongCreation
from config import ADMIN_IDS
from database.db import get_user_songs
from services.file_storage import save_file_to_web
from config import CHANNEL_URL, CHANNEL_USERNAME


router = Router()


# ============ КОМАНДА /menu ============

@router.message(Command("menu"))
async def cmd_menu(message: Message):
    """Главное меню"""
    user_id = message.from_user.id
    
    await message.answer("Выбери действие:", reply_markup=get_main_menu_keyboard(user_id))

@router.message(Command("webapp"))
async def cmd_webapp(message: Message):
    user_id = message.from_user.id
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="🌐 Открыть приложение",
            web_app=WebAppInfo(url="https://narepite.site/miniapp")
        )],
        [InlineKeyboardButton(
            text="🏆 Чарты",
            web_app=WebAppInfo(url="https://narepite.site/miniapp?redirect=/charts")
        )],
    ])
    
    await message.answer(
        "🎵 <b>На Репите — приложение</b>\n\n"
        "Выбери куда хочешь перейти:",
        reply_markup=keyboard,
        parse_mode="HTML"
    )

@router.message(Command("channel"))
async def cmd_channel(message: Message):
    """Команда /channel — ссылка на канал"""
    text = (
        f"📢 <b>Наш официальный канал</b>\n\n"
        f"🎁 Ежедневные розыгрыши\n"
        f"🎟 Промокоды\n"
        f"🆕 Новости и обновления бота\n"
        f"🎵 Лучшие песни от пользователей\n\n"
        f"👉 <b>{CHANNEL_USERNAME}</b>"
    )
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 Подписаться на канал", url=CHANNEL_URL)]
    ])
    
    await message.answer(text, reply_markup=keyboard)

# ============ КОМАНДА /balance ============

@router.message(Command("balance"))
async def cmd_balance(message: Message):
    """Показать баланс"""
    user_id = message.from_user.id
    balance = await get_balance(user_id)
    
    await message.answer(
        f"💰 <b>Твой баланс:</b> {balance} песен",
        parse_mode="HTML"
    )


# ============ КОМАНДА /buy ============

@router.message(Command("buy"))
async def cmd_buy(message: Message):
    """Купить песни"""
    keyboard = get_payment_keyboard()
    user_id = message.from_user.id

    songs = await get_user_songs(user_id)

    # Если песен нет (длина списка 0) ИЛИ пользователь админ — показываем промо
    is_new = len(songs) == 0
    show_promo = is_new
    
    # --- ЛОГИКА ДЛЯ ТЕСТА (ПОКА ТОЛЬКО АДМИНЫ) ---
    # Позже заменим условие на: if await is_new_user(user_id):
    if show_promo:
        # Добавляем кнопку "Тестовая песня" первой в списке
        # callback_data: buy:card:кол-во:цена:контекст
        # test_btn = InlineKeyboardButton(
        #     text="🔥 Тестовая песня (с рекламой) — 99₽", 
        #     callback_data="buy:card:1:99:promo"
        # )
        test_btn = InlineKeyboardButton(
            text="🎁 Первая песня — 199₽", 
            callback_data="buy:card:1:199:first_song"
        )
        # Вставляем кнопку в начало клавиатуры
        keyboard.inline_keyboard.insert(0, [test_btn])
    # ---------------------------------------------

    await message.answer(
        "💸 Выбери способ оплаты:\n\n👇👇👇",
        reply_markup=keyboard
    )


# ============ КОМАНДА /song ============

@router.message(Command("song"))
async def cmd_song(message: Message, state: FSMContext):
    """Начало создания песни (команда /song)"""
    from config import MAINTENANCE_MODE
    if MAINTENANCE_MODE:
        await message.answer(
            "🔧 <b>Технические работы</b>\n\n"
            "Сейчас бот временно недоступен — ведём обновление.\n"
            "Пожалуйста, дождитесь уведомления. Все не сгенерерированные песни - вернутся на баланс. Скоро всё заработает!\n\n",
            parse_mode="HTML"
        )
        return
    await state.clear()
    
    user_name = message.from_user.first_name or "друг"
    
    text = (
        f"👋 Привет, {user_name}!\n"
        f"Давай создадим новый хит.\n\n"
        f"На каком языке будем писать песню?\n"
        f"👇👇👇"
    )
    

    await message.answer(text, reply_markup=get_language_keyboard(message.from_user.id))
    await state.set_state(SongCreation.waiting_for_language)


# ============ КОМАНДА /current_song (черновик) ============

@router.message(Command("current_song"))
async def cmd_current_song(message: Message, state: FSMContext, user_id: int = None):
    """Показать текущий черновик"""
    
    # 2. Если ID не передан явно (как при команде), берем его из сообщения
    if user_id is None:
        user_id = message.from_user.id
        
    draft = await get_draft(user_id)
    
    if not draft or not draft.get("occasion"):
        await message.answer(
            "📝 Песни ещё нет. Нажми «Новая песня», чтобы начать! 👇👇👇",
            reply_markup=get_new_song_button()
        )
        return
    
    # Формируем информацию о черновике
    text = "📝 <b>Твой черновик:</b>\n\n"
    
    if draft.get("occasion_text"):
        text += f"📌 Повод: {draft['occasion_text']}\n"
    
    if draft.get("genre_text"):
        text += f"🎵 Жанр: {draft['genre_text']}\n"
    
    if draft.get("description"):
        desc = draft['description'][:100] + "..." if len(draft['description']) > 100 else draft['description']
        text += f"💬 Идея: {desc}\n"
    
    if draft.get("song_title"):
        text += f"\n🎶 <b>{draft['song_title']}</b>\n"
    
    if draft.get("lyrics"):
        text += f"\n{draft['lyrics']}\n"
    
    # Восстанавливаем состояние FSM
    await state.update_data(
        occasion=draft.get("occasion"),
        occasion_text=draft.get("occasion_text"),
        genre=draft.get("genre"),
        genre_text=draft.get("genre_text"),
        description=draft.get("description"),
        current_lyrics=draft.get("lyrics"),
        song_title=draft.get("song_title")
    )
    
    if draft.get("lyrics"):
        text += "\nГотов сгенерировать песню?"
        await message.answer(text, reply_markup=get_generate_button(), parse_mode="HTML")
        await state.set_state(SongCreation.waiting_for_lyrics_feedback)
    else:
        await message.answer(text, reply_markup=get_new_song_button(), parse_mode="HTML")


# ============ КОМАНДА /songs (мои песни) ============

@router.message(Command("songs"))
async def cmd_my_songs(message: Message):
    """Показать список песен пользователя"""
    user_id = message.from_user.id
    songs = await get_user_songs(user_id, limit=10)
    
    if not songs:
        await message.answer(
            "🎵 У тебя пока нет готовых песен.\n\n"
            "Создай свою первую песню! 👇",
            reply_markup=get_new_song_button()
        )
        return
    
    from keyboards.inline import get_songs_list_keyboard
    
    await message.answer(
        "🎵 <b>Твои последние треки:</b>",
        reply_markup=get_songs_list_keyboard(songs),
        parse_mode="HTML"
    )


# ============ ПОКАЗ КОНКРЕТНОЙ ПЕСНИ ============

@router.callback_query(F.data.startswith("show_song:"))
async def show_song_details(callback: CallbackQuery, bot: Bot):
    """Показать детали песни и отправить MP3 (с авто-обновлением ссылок)"""
    from database.db import get_song, update_song_paths
    from services.suno_service import check_music_status, download_audio
    from keyboards.inline import get_song_actions_keyboard
    from aiogram.types import URLInputFile, BufferedInputFile, FSInputFile
    
    song_id = int(callback.data.split(":")[1])
    user_id = callback.from_user.id
    
    song = await get_song(song_id)
    
    if not song:
        await callback.answer("❌ Песня не найдена", show_alert=True)
        return
    
    if song.get("user_id") != user_id:
        await callback.answer("❌ Это не твоя песня", show_alert=True)
        return
    
    # === ЛОГИКА ОБНОВЛЕНИЯ ССЫЛОК ===
    file_path_1 = song.get("file_path")
    file_path_2 = song.get("file_path_2")
    suno_task_id = song.get("suno_task_id")

    is_local_1 = file_path_1 and "narepite.site" in file_path_1
    is_local_2 = file_path_2 and "narepite.site" in file_path_2
    
    # Если есть Task ID, пробуем тихо обновить ссылки перед отправкой
    if suno_task_id and (not is_local_1 or not is_local_2):
        try:
            fresh_data = await check_music_status(suno_task_id)
            if fresh_data.get("status") == "completed" and fresh_data.get("songs"):
                songs_data = fresh_data["songs"]
                new_url_1 = songs_data[0].get("audio_url") if len(songs_data) > 0 else None
                new_url_2 = songs_data[1].get("audio_url") if len(songs_data) > 1 else None
                
                # Если ссылки изменились, обновляем в БД и в текущих переменных
                if new_url_1 and (new_url_1 != file_path_1 or new_url_2 != file_path_2):
                    await update_song_paths(song_id, new_url_1, new_url_2)
                    file_path_1 = new_url_1
                    file_path_2 = new_url_2
        except Exception:
            # Если API недоступен, просто используем старые ссылки молча
            pass
    # ================================

    # Формируем описание
    title = song.get("title", "Без названия")
    occasion = song.get("occasion", "")
    genre = song.get("genre", "")
    
    description = f"🎵 <b>{title}</b>\n\n"
    if occasion:
        description += f"📌 Повод: {occasion}\n"
    if genre:
        description += f"🎸 Жанр: {genre}\n"
    
    await callback.message.answer(description, parse_mode="HTML")
    
    # Отправляем аудио файлы
    audio_urls = []
    if file_path_1: audio_urls.append(file_path_1)
    if file_path_2: audio_urls.append(file_path_2)
    
    for i, audio_url in enumerate(audio_urls, 1):
        try:
            # Попытка 1: Быстрая отправка по ссылке
            audio_file = URLInputFile(audio_url, filename=f"{title}_{i}.mp3")
            await bot.send_audio(
                chat_id=user_id,
                audio=audio_file,
                title=f"{title} (вариант {i})",
                performer="На Репите",
                reply_markup=get_song_actions_keyboard(song_id, i)
            )
        except Exception as e:
            # Попытка 2: Скачивание файла и отправка напрямую
            try:
                file_bytes = await download_audio(audio_url)
                if file_bytes:
                    audio_file = BufferedInputFile(file_bytes, filename=f"{title}_{i}.mp3")
                    await bot.send_audio(
                        chat_id=user_id,
                        audio=audio_file,
                        title=f"{title} (вариант {i})",
                        performer="На Репите",
                        reply_markup=get_song_actions_keyboard(song_id, i)
                    )
                else:
                    raise Exception("Не удалось скачать файл")
            except Exception as e2:
                # Если всё сломалось — отправляем ссылку
                await callback.message.answer(f"🎵 Вариант {i}: {audio_url}")
    
    await callback.answer()


@router.callback_query(F.data == "menu:back")
async def menu_back(callback: CallbackQuery):
    """Кнопка назад - возврат в главное меню"""
    await callback.message.edit_text(
        "Выбери действие:",
        reply_markup=get_main_menu_keyboard()
    )
    await callback.answer()


# ============ КОМАНДА /invite_friend ============

@router.message(Command("invite_friend"))
async def cmd_invite_friend(message: Message):
    """Реферальная ссылка"""
    user_id = message.from_user.id
    bot_username = (await message.bot.me()).username
    referral_count = await get_referral_count(user_id)
    
    text = (
        f"🎁 <b>Пригласи друга и получи бесплатную песню!</b>\n\n"
        f"🔗 Твоя реферальная ссылка:\n"
        f"https://t.me/{bot_username}?start=ref_{user_id}\n\n"
        f"Когда новый пользователь перейдёт по ссылке и создаст первую песню, "
        f"вы оба получите бесплатную песню!\n\n"
        f"👥 Приглашено друзей: {referral_count}"
    )
    
    await message.answer(text, parse_mode="HTML")


# ============ КОМАНДА /promo_code ============

@router.message(Command("promo_code"))
async def cmd_promo_code(message: Message, state: FSMContext):
    """Ввод промокода"""
    await message.answer(
        "✨ Введи свой промокод ниже — и получи бонус!"
    )
    await state.set_state(SongCreation.waiting_for_promo_code)

@router.callback_query(F.data == "menu:promo")
async def callback_enter_promo(callback: CallbackQuery, state: FSMContext):
    """Пользователь нажал кнопку Промокод"""
    await callback.message.answer(
        "🎁 <b>Введи промокод:</b>\n\n"
        "Если у тебя есть код на скидку или бесплатные песни, напиши его ниже 👇",
        parse_mode="HTML"
    )
    # Ставим состояние "Ждем код"
    await state.set_state(SongCreation.waiting_for_promo_code)
    await callback.answer()

@router.message(SongCreation.waiting_for_promo_code)
async def process_user_promo(message: Message, state: FSMContext):
    """Обработка введенного промокода"""
    code = message.text.strip()
    user_id = message.from_user.id
    
    # Проверяем код в базе
    result = await use_promo_code(user_id, code)
    
    if not result["success"]:
        await message.answer(f"❌ {result['message']}\nПопробуй ещё раз.")
        return # Не сбрасываем состояние, даем ввести еще раз
    
    # Если успешно - сбрасываем состояние
    await state.clear()
    
    # === ВАРИАНТ 1: СКИДКА ===
    if result.get("type") == "discount":
        price = result["price"]
        songs = result["songs"]

        promo_context = f"promo_{code}"
        
        # Генерируем кнопку покупки по спеццене
        # callback: buy:card:КОЛВО:ЦЕНА:КОНТЕКСТ
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(
                text=f"💳 Купить за {price}₽", 
                callback_data=f"buy:card:{songs}:{price}:{promo_context}"
            )]
        ])
        
        await message.answer(result["message"], reply_markup=keyboard)
        
    # === ВАРИАНТ 2: ОБЫЧНЫЙ КОД (БЕСПЛАТНЫЙ) ===
    else:
        await message.answer(f"✅ {result['message']}")


# ============ КОМАНДА /help ============

@router.message(Command("help"))
async def cmd_help(message: Message):
    """Частые вопросы и помощь"""
    user_id = message.from_user.id
    
    text = """<b>❓ ЧАСТО ЗАДАВАЕМЫЕ ВОПРОСЫ</b>

<b>💳 Сделал(а) оплату, а песни нет?</b>
Скорее всего, вы пополнили баланс, но не запустили генерацию.
👉 Зайдите в <b>Черновик</b> и нажмите «Сгенерировать песню», либо начните <b>Новую песню</b>.

<b>🔄 Ошибся в жанре/стиле/тексте?</b>
Просто нажмите кнопку <b>Новая песня</b>.
💰 За создание текста и настройку песни баланс <b>не списывается</b>. Списание происходит только при получении аудио.

<b>©️ Могу использовать текст популярной песни?</b>
Нет, модель не пропустит такой запрос из-за авторских прав. Внесите изменения в текст или напишите свой.

<b>⏳ Бот пишет «Песня готова», но файлов нет?</b>
Файлы в Telegram могут отправляться с задержкой из-за известных причин.
👉 Пожалуйста, <b>подождите 10 минут</b>, прежде чем писать в поддержку.

<b>💰 Оплатил(а), а на балансе 0?</b>
Удостоверьтесь, что оплату вы проводили именно в боте <b>«На Репите»</b>, а не в другом сервисе.

<b>📝 Бот поменял слова моей песни?</b>
ИИ может адаптировать текст под ритм.
👉 Чтобы сохранить текст точь-в-точь, при создании когда бот вас спросит - нажмите кнопку: <b>Ввести свой готовый текст</b>.

<b>🤖 Не нравится текст от бота?</b>
Наш бот пишет тексты на базе популярного ИИ. Если результат не устраивает:
1. Сгенерируйте текст в любом другом ИИ (ChatGPT, Deepseek и т.д.).
2. В боте нажмите <b>Ввести свой готовый текст</b>.

<b>👫 Выбрал дуэт, а поет один голос/наоборот?</b>
Модель не всегда идеально распределяет партии между М и Ж.
👉 Совет: выбирайте дуэт для нейтральных песен, где роли не так критичны.

────────────────
💬 Оферта: https://narepite.com/oferta
🆘 Поддержка: https://narepite.com/support?user_id=""" + str(user_id)
    
    await message.answer(text, parse_mode="HTML")


# ============ КОМАНДА /myid ============

@router.message(Command("myid"))
async def cmd_myid(message: Message):
    """Показать ID пользователя"""
    await message.answer(f"🆔 Твой ID: <code>{message.from_user.id}</code>", parse_mode="HTML")


# ============ ТЕСТОВАЯ КОМАНДА /addbalance ============

@router.message(Command("addbalance"))
async def cmd_add_balance(message: Message):
    return
    """Тестовая команда для пополнения баланса"""
    # from database.db import add_balance
    
    # user_id = message.from_user.id
    
    # # Добавляем 5 песен
    # new_balance = await add_balance(user_id, 5, "Тестовое пополнение")
    
    # await message.answer(
    #     f"✅ Баланс пополнен!\n\n"
    #     f"💰 Твой баланс: {new_balance} песен"
    # )


# ============ CALLBACK МЕНЮ ============

@router.callback_query(F.data == "menu:new_song")
async def menu_new_song(callback: CallbackQuery, state: FSMContext):
    """Новая песня из меню"""
    await callback.message.delete()
    await cmd_song(callback.message, state)
    await callback.answer()


@router.callback_query(F.data == "menu:draft")
async def menu_draft(callback: CallbackQuery, state: FSMContext):
    """Черновик из меню"""
    await callback.message.delete()
    
    # 3. Явно передаем ID пользователя, нажавшего кнопку
    await cmd_current_song(callback.message, state, user_id=callback.from_user.id)
    
    await callback.answer()


@router.callback_query(F.data == "menu:my_songs")
async def menu_my_songs(callback: CallbackQuery):
    """Мои песни из меню"""
    await callback.message.delete()
    await cmd_my_songs(callback.message)
    await callback.answer()


@router.callback_query(F.data == "menu:balance")
async def menu_balance(callback: CallbackQuery):
    """Баланс из меню"""
    await callback.message.delete()
    await cmd_balance(callback.message)
    await callback.answer()


@router.callback_query(F.data == "menu:buy")
async def menu_buy(callback: CallbackQuery):
    """Купить из меню"""
    await callback.message.delete()
    await cmd_buy(callback.message)
    await callback.answer()


@router.callback_query(F.data == "menu:promo")
async def menu_promo(callback: CallbackQuery, state: FSMContext):
    """Промокод из меню"""
    await callback.message.delete()
    await cmd_promo_code(callback.message, state)
    await callback.answer()


@router.callback_query(F.data == "menu:invite")
async def menu_invite(callback: CallbackQuery):
    """Пригласить друга из меню"""
    await callback.message.delete()
    await cmd_invite_friend(callback.message)
    await callback.answer()


@router.callback_query(F.data == "new_song")
async def callback_new_song(callback: CallbackQuery, state: FSMContext):
    """Кнопка новой песни"""
    await callback.message.delete()
    await cmd_song(callback.message, state)
    await callback.answer()

@router.callback_query(F.data == "start_promo_creation")
async def callback_start_promo(callback: CallbackQuery, state: FSMContext):
    """Начало создания промо-песни"""
    await callback.message.delete()
    
    # 1. Запускаем стандартный процесс (выбор повода и т.д.)
    # Используем ту же функцию, что и для обычной песни
    await cmd_song(callback.message, state)
    
    # 2. НО ставим флажок в FSM
    await state.update_data(is_promo=True)
    
    await callback.answer()

# 2. ДОБАВЛЯЕМ НОВЫЙ ОБРАБОТЧИК (Продолжение черновика после оплаты)
@router.callback_query(F.data == "continue_promo_draft")
async def callback_continue_promo_draft(callback: CallbackQuery, state: FSMContext):
    """Продолжить черновик после покупки промо"""
    user_id = callback.from_user.id
    
    # Восстанавливаем черновик в state
    from database.db import get_draft
    draft = await get_draft(user_id)
    
    if not draft or not draft.get("lyrics"):
        await callback.answer("Черновик устарел, создай новую", show_alert=True)
        await cmd_song(callback.message, state)
        return

    # Загружаем данные в FSM
    await state.update_data(
        occasion=draft.get("occasion"),
        occasion_text=draft.get("occasion_text"),
        genre=draft.get("genre"),
        genre_text=draft.get("genre_text"),
        description=draft.get("description"),
        current_lyrics=draft.get("lyrics"),
        song_title=draft.get("song_title"),
        is_promo=True  # <--- ГАРАНТИРУЕМ ФЛАГ
    )
    
    # Сразу перекидываем на этап генерации (или редактирования текста)
    from keyboards.inline import get_generate_button
    
    response_text = f"📝 <b>Твой черновик (Промо-режим):</b>\n\n"
    if draft.get("song_title"):
        response_text += f"🎵 <b>{draft['song_title']}</b>\n\n"
    response_text += f"{draft['lyrics']}\n\n"
    response_text += "Всё готово к генерации!"
    
    await callback.message.edit_text(response_text, reply_markup=get_generate_button(), parse_mode="HTML")
    # Ставим правильное состояние, чтобы кнопка "Сгенерировать" сработала
    await state.set_state(SongCreation.waiting_for_lyrics_feedback)

@router.callback_query(F.data == "menu:faq")
async def menu_faq(callback: CallbackQuery):
    """Кнопка Частые вопросы"""
    await callback.message.delete()
    await cmd_help(callback.message)
    await callback.answer()
