from aiogram import Router, F, Bot
from aiogram.types import (
    CallbackQuery, Message, LabeledPrice, PreCheckoutQuery, URLInputFile,
    InlineKeyboardMarkup, InlineKeyboardButton
)
from aiogram.fsm.context import FSMContext
from states.song import SongCreation

from keyboards.inline import (
    get_payment_keyboard, get_card_prices_keyboard, 
    get_stars_prices_keyboard, get_new_song_button, get_generate_button
)
from database.db import get_user, save_payment, add_balance, get_balance, update_user_contact, get_song
from services.yookassa_service import create_payment_async
from services.yandex_api import metrica
from config import PRICES
from config import ADMIN_IDS
from database.db import get_user_songs, update_song_stems

router = Router()

# Цены для Telegram Stars
STARS_PRICES = {
    2: 400,
    7: 800,
    35: 2400
}

# Склонение слова "песня"
def plural_songs(n):
    if n % 10 == 1 and n % 100 != 11:
        return "песня"
    elif 2 <= n % 10 <= 4 and (n % 100 < 10 or n % 100 >= 20):
        return "песни"
    else:
        return "песен"

# ============ ВЫБОР СПОСОБА ОПЛАТЫ ============

@router.callback_query(F.data.startswith("pay:card:"))
async def pay_card(callback: CallbackQuery):
    """Оплата картой - показываем цены"""
    parts = callback.data.split(":")
    context = parts[2] if len(parts) > 2 else "menu"
    
    user_id = callback.from_user.id
    
    # === УСЛОВИЕ ПОКАЗА ПРОМО ===
    # Пока показываем только админам (как договаривались для теста)
    # Позже заменишь на: show_promo = await is_new_user(user_id)
    songs = await get_user_songs(user_id)

    # Если песен нет (длина списка 0) ИЛИ пользователь админ — показываем промо
    is_new = len(songs) == 0
    show_promo = is_new
    
    await callback.message.edit_text(
        "💳 <b>Оплата картой</b>\n\n"
        "Выбери пакет:",
        # 👇 Передаем флаг show_promo в клавиатуру
        reply_markup=get_card_prices_keyboard(context, show_promo=show_promo),
        parse_mode="HTML"
    )
    await callback.answer()


@router.callback_query(F.data.startswith("pay:stars:"))
async def pay_stars_select(callback: CallbackQuery):
    """Оплата Stars - показываем цены"""
    context = callback.data.split(":")[2]  # menu или draft
    await callback.message.edit_text(
        "⭐ <b>Оплата Telegram Stars</b>\n\n"
        "Выбери пакет:",
        reply_markup=get_stars_prices_keyboard(context),
        parse_mode="HTML"
    )
    await callback.answer()


@router.callback_query(F.data == "pay:back")
async def pay_back(callback: CallbackQuery):
    """Назад к генерации"""
    await callback.message.delete()
    await callback.answer()


@router.callback_query(F.data == "pay:back_to_methods")
async def pay_back_to_methods(callback: CallbackQuery):
    """Назад к выбору способа оплаты"""
    await callback.message.edit_text(
        "💸 Выбери способ оплаты:\n\n👇👇👇",
        reply_markup=get_payment_keyboard()
    )
    await callback.answer()


# ============ ОПЛАТА КАРТОЙ (прямая интеграция с ЮKassa) ============

@router.callback_query(F.data.startswith("buy:card:"))
async def buy_card(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    
    parts = callback.data.split(":")
    songs_count = int(parts[2])
    price = int(parts[3])
    context = parts[4] if len(parts) > 4 else "menu"
    
    user = await get_user(user_id)
    saved_contact = user.get("contact")
    
    if saved_contact:
        await callback.message.edit_text("⏳ Генерирую ссылку на оплату...")
        
        result = await create_payment_async(user_id, songs_count, user_contact=saved_contact, custom_price=price)
        print(result)
        if not result["success"]:
            # Если сохранённый контакт невалидный — сбрасываем и просим заново
            if result.get("error") == "invalid_contact":
                await update_user_contact(user_id, None)  # Сбрасываем кривой контакт
                
                await state.update_data(
                    payment_songs_count=songs_count,
                    payment_price=price,
                    payment_context=context
                )
                
                await callback.message.edit_text(
                    "⚠️ <b>Сохранённый контакт устарел</b>\n\n"
                    "Введите Email или телефон для чека:\n"
                    "Например: `mymail@gmail.com` или `+79001234567`",
                    parse_mode="HTML"
                )
                await state.set_state(SongCreation.waiting_for_contact)
                return
            
            await callback.message.edit_text(f"❌ Ошибка: {result.get('error')}", reply_markup=get_payment_keyboard())
            return
        
        await save_payment(user_id, result["payment_id"], songs_count, str(price), context)
        await callback.message.delete()

        
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💳 Оплатить картой", url=result['payment_url'])]
        ])

        await callback.message.answer(
            f"✅ <b>Счет сформирован</b>\n\n"
            f"Нажми кнопку ниже, чтобы оплатить <b>{songs_count} {plural_songs(songs_count)}</b>.\n"
            "───────\n"
            # "📄 Оферта: https://narepite.com/oferta"
            "\n\n<i>Если у вас возникли проблемы при оплате, то используйте команду /help и сообщите нам об этом, указав дату/время и сумму платежа</i>",
            reply_markup=keyboard,  # Передаем кнопку
            parse_mode="HTML"
        )
        return

    # Если контакта НЕТ — запоминаем данные и просим ввести
    await state.update_data(
        payment_songs_count=songs_count,
        payment_price=price,
        payment_context=context
    )
    
    await callback.message.edit_text(
        "🧾 <b>Для отправки чека введите ваш Email или номер телефона.</b>\n\n"
        "Например: `mymail@gmail.com` или `+79001234567`",
        parse_mode="HTML"
    )
    
    
    await state.set_state(SongCreation.waiting_for_contact)
    await callback.answer()


@router.message(SongCreation.waiting_for_contact)
async def process_payment_contact(message: Message, state: FSMContext):
    """Сохраняем новый контакт и создаем платеж"""
    contact = message.text.strip()
    user_id = message.from_user.id
    
    # Улучшенная валидация
    is_email = '@' in contact and '.' in contact.split('@')[-1]
    
    # Для телефона: должно быть минимум 10 цифр
    digits = ''.join(filter(str.isdigit, contact))
    is_phone = len(digits) >= 10
    
    if not is_email and not is_phone:
        await message.answer(
            "❌ <b>Некорректный формат</b>\n\n"
            "Введите Email (например: mymail@gmail.com)\n"
            "или телефон (например: +79001234567)",
            parse_mode="HTML"
        )
        return

    # Достаем данные заказа
    data = await state.get_data()
    songs_count = data.get("payment_songs_count")
    price = data.get("payment_price")
    context = data.get("payment_context")
    
    msg = await message.answer("⏳ Создаю ссылку...")

    # Создаем платеж
    result = await create_payment_async(user_id, songs_count, user_contact=contact, custom_price=price)
    
    if not result["success"]:
        # Если контакт невалидный — просим ввести заново (НЕ сохраняем!)
        if result.get("error") == "invalid_contact":
            await msg.edit_text(
                f"❌ {result.get('message', 'Некорректный контакт')}\n\n"
                "Попробуйте ещё раз:",
                parse_mode="HTML"
            )
            return  # Остаёмся в состоянии waiting_for_contact
        
        await msg.edit_text(f"❌ Ошибка: {result.get('error')}")
        await state.clear()
        return
    
    # Платёж создан успешно — ТЕПЕРЬ сохраняем контакт
    await update_user_contact(user_id, contact)
    await state.clear()
    
    await save_payment(user_id, result["payment_id"], songs_count, str(price), context)
    
    await msg.delete()

    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💳 Оплатить картой", url=result['payment_url'])]
    ])

    await message.answer(
        f"✅ <b>Данные сохранены, счет создан!</b>\n\n"
        f"Нажми кнопку ниже, чтобы оплатить <b>{songs_count} {plural_songs(songs_count)}</b>.\n"
        "───────\n"
        # "📄 Оферта: https://narepite.com/oferta"
        "\n\n<i>Если у вас возникли проблемы при оплате, то используйте команду /help и сообщите нам об этом, указав дату/время и сумму платежа</i>",
        reply_markup=keyboard, # Передаем кнопку
        parse_mode="HTML"
    )


# Удаляем старый обработчик check_payment - он больше не нужен
# Telegram Payments автоматически вызывает pre_checkout_query и successful_payment


# ============ ОПЛАТА TELEGRAM STARS ============

@router.callback_query(F.data.startswith("buy:stars:"))
async def buy_stars(callback: CallbackQuery, bot: Bot):
    """Обработка покупки через Telegram Stars"""
    import logging
    logger = logging.getLogger(__name__)
    
    # buy:stars:количество:цена_в_звёздах:контекст
    parts = callback.data.split(":")
    songs_count = int(parts[2])
    stars_price = int(parts[3])
    context = parts[4] if len(parts) > 4 else "menu"
    
    logger.info(f"Stars payment: {songs_count} songs for {stars_price} stars, context={context}")
    
    try:
        # Создаём инвойс для Telegram Stars
        prices = [LabeledPrice(label=f"{plural_songs(songs_count)} песен", amount=stars_price)]
        
        await bot.send_invoice(
            chat_id=callback.from_user.id,
            title=f"Пакет {songs_count} песен",
            description=f"Покупка {songs_count} песен для генерации музыки в На Репите",
            payload=f"songs:{songs_count}:{context}",  # Добавляем контекст в payload
            provider_token="",  # Пустой для Telegram Stars
            currency="XTR",
            prices=prices,
            start_parameter=f"buy_{songs_count}_songs"
        )
        logger.info("Invoice sent successfully")
        
        # Удаляем сообщение с кнопками
        await callback.message.delete()
        
    except Exception as e:
        logger.error(f"Invoice error: {e}")
        await callback.message.answer(f"❌ Ошибка создания платежа:\n<code>{e}</code>", parse_mode="HTML")
    
    await callback.answer()


@router.pre_checkout_query()
async def process_pre_checkout(pre_checkout_query: PreCheckoutQuery):
    """Подтверждение перед оплатой"""
    import logging
    logger = logging.getLogger(__name__)
    
    logger.info(f"Pre-checkout query from user {pre_checkout_query.from_user.id}")
    logger.info(f"Payload: {pre_checkout_query.invoice_payload}")
    logger.info(f"Currency: {pre_checkout_query.currency}")
    logger.info(f"Total amount: {pre_checkout_query.total_amount}")
    
    try:
        await pre_checkout_query.answer(ok=True)
        logger.info("Pre-checkout approved")
    except Exception as e:
        logger.error(f"Pre-checkout error: {e}", exc_info=True)
        await pre_checkout_query.answer(ok=False, error_message=str(e))


@router.message(F.successful_payment)
async def process_successful_payment(message: Message):
    """Успешная оплата (Stars или карта)"""
    import logging
    logger = logging.getLogger(__name__)
    
    payment = message.successful_payment
    
    logger.info(f"=== SUCCESSFUL PAYMENT ===")
    logger.info(f"User: {message.from_user.id}")
    logger.info(f"Payload: {payment.invoice_payload}")
    logger.info(f"Currency: {payment.currency}")
    logger.info(f"Amount: {payment.total_amount}")
    
    # Парсим payload: "songs:количество:контекст"
    payload = payment.invoice_payload
    parts = payload.split(":")
    songs_count = int(parts[1])
    context = parts[2] if len(parts) > 2 else "menu"
    
    user_id = message.from_user.id
    currency = payment.currency
    amount = payment.total_amount

    revenue_rub = 0
    
    # Определяем тип оплаты
    if currency == "XTR":
        payment_type = "Telegram Stars"
        amount_str = f"{amount} Stars"
        revenue_rub = PRICES.get(songs_count, 0)
    else:
        # Для RUB amount в копейках
        payment_type = "Карта (ЮKassa)"
        amount_str = f"{amount // 100} ₽"
        revenue_rub = amount / 100
    
    logger.info(f"Payment type: {payment_type}, songs: {songs_count}")

    try:
        # Используем user_id как ClientID (так же, как в analytics)
        # goal_name="payment" - это ID цели, который нужно создать в Метрике
        await metrica.upload_conversion(
            client_id=str(user_id),
            goal_name="payment", 
            price=revenue_rub
        )
        logger.info(f"Отправляем конверсию в Метрику")
        # Можно дополнительно отправить быстрый хит для realtime отображения
        #await metrica.send_hit_fast(str(user_id), "payment_hit")
        
    except Exception as e:
        logger.error(f"❌ Не удалось отправить конверсию в Метрику: {e}")
    
    # Начисляем песни
    new_balance = await add_balance(
        user_id, 
        songs_count, 
        f"Покупка за {amount_str}"
    )
    
    logger.info(f"New balance: {new_balance}")
    
    # Уведомляем админов
    from services.notifications import notify_payment
    await notify_payment(
        message.bot,
        user_id=user_id,
        amount=amount_str,
        songs_count=songs_count,
        payment_type=payment_type
    )
    
    
    
    # Выбираем кнопку и текст в зависимости от контекста
    if context == "draft":
        # Пользователь оплатил из процесса создания песни
        button = get_generate_button()
        action_text = "Теперь можешь сгенерировать песню!"
    else:
        # Пользователь просто купил песни через меню
        button = get_new_song_button()
        action_text = "Теперь можешь создать свою песню!"
    
    await message.answer(
        f"✅ <b>Спасибо за оплату!</b>\n\n"
        f"🎵 Начислено: {songs_count} {plural_songs(songs_count)}\n"
        f"💰 Твой баланс: {new_balance} {plural_songs(new_balance)}\n\n"
        f"{action_text}",
        parse_mode="HTML",
        reply_markup=button
    )


# ============ МИНУСОВКА ============

@router.callback_query(F.data.startswith("split:"))
async def generate_stem_split(callback: CallbackQuery, bot: Bot):
    """Генерация разбивки (Минус + Вокал)"""
    
    parts = callback.data.split(":")
    song_id = int(parts[1])
    variant_number = int(parts[2]) if len(parts) > 2 else 1
    user_id = callback.from_user.id
    
    song = await get_song(song_id)
    if not song:
        await callback.answer("❌ Песня не найдена", show_alert=True)
        return

    # === 1. ПРОВЕРКА КЭША ===
    # Проверяем, есть ли ссылки в базе
    cached_inst = song.get(f"instrumental_url_{variant_number}")
    cached_vocal = song.get(f"vocal_url_{variant_number}")
    
    # Если есть хотя бы инструментал (вокал мог не сохраниться в старых версиях, но проверим)
    if cached_inst:
        await callback.answer("✅ Файлы найдены в архиве!")
        await send_stems(bot, user_id, song, variant_number, cached_inst, cached_vocal)
        return

    # === 2. ГЕНЕРАЦИЯ ===
    if variant_number == 2:
        target_audio_id = song.get("audio_id_2")
    else:
        target_audio_id = song.get("audio_id_1")
        
    original_task_id = song.get("suno_task_id")
    
    if not target_audio_id or not original_task_id:
         await callback.answer("❌ Невозможно разделить этот трек (нет данных)", show_alert=True)
         return

    await callback.message.answer(
        f"✂️ <b>Разделяю трек (Вариант {variant_number})...</b>\n"
        f"1. Вырезаю голос...\n"
        f"2. Сохраняем музыку...\n"
        f"⏳ Жди 1-2 минуты."
    )
    await callback.answer()
    
    from services.suno_service import separate_vocals, wait_for_vocal_separation

    provider_name = song.get("provider_name")
    
    # Запрос к API
    req = await separate_vocals(original_task_id, target_audio_id, provider_name=provider_name)
    if not req["success"]:
        await callback.message.answer(f"❌ Ошибка API: {req.get('error')}")
        return
        
    # Ожидание
    result = await wait_for_vocal_separation(req["task_id"], provider_name=provider_name)
    
    if result["status"] == "completed":
        inst_url = result["instrumental_url"]
        vocal_url = result["vocal_url"]
        
        # Сохраняем ОБА файла в базу
        await update_song_stems(song_id, inst_url, vocal_url, variant_number)
        
        # Отправляем
        await send_stems(bot, user_id, song, variant_number, inst_url, vocal_url)
    else:
        await callback.message.answer(f"❌ Ошибка разделения: {result.get('error')}")

# === Вспомогательная функция отправки ===
async def send_stems(bot: Bot, chat_id: int, song: dict, variant: int, inst_url: str, vocal_url: str):
    """Отправляет два файла подряд"""
    title = song.get('title', 'Трек')
    
    # 1. Отправляем Минусовку
    if inst_url:
        try:
            await bot.send_audio(
                chat_id=chat_id,
                audio=URLInputFile(inst_url, filename=f"{title}_v{variant}_Instrumental.mp3"),
                title=f"{title} (Instrumental)",
                performer="На Репите",
                caption=f"🎹 <b>Минусовка</b> (Вариант {variant})"
            )
        except Exception as e:
            await bot.send_message(chat_id, f"🎹 Минусовка: {inst_url}")

    # 2. Отправляем Вокал (если есть)
    if vocal_url:
        try:
            await bot.send_audio(
                chat_id=chat_id,
                audio=URLInputFile(vocal_url, filename=f"{title}_v{variant}_Vocals.mp3"),
                title=f"{title} (Vocals Only)",
                performer="На Репите",
                caption=f"🎤 <b>Чистый голос</b> (Вариант {variant})"
            )
        except Exception as e:
             await bot.send_message(chat_id, f"🎤 Вокал: {vocal_url}")



@router.callback_query(F.data.startswith("unlock_demo:"))
async def unlock_demo(callback: CallbackQuery):
    """Попытка разблокировать демо (проверка баланса)"""
    demo_id = int(callback.data.split(":")[1])
    user_id = callback.from_user.id
    
    from database.db import get_pending_demo, get_balance
    
    demo = await get_pending_demo(user_id)
    
    if not demo or demo['id'] != demo_id:
        await callback.answer("❌ Демо не найдено или уже получено", show_alert=True)
        return
    
    balance = await get_balance(user_id)
    
    if balance < 1:
        # Нет баланса — предлагаем купить
        from keyboards.inline import get_demo_purchase_keyboard
        await callback.message.answer(
            "💸 <b>Для получения полной версии нужна 1 песня</b>\n\n"
            "Пополни баланс, и песня сразу придёт тебе!",
            reply_markup=get_demo_purchase_keyboard(demo_id),
            parse_mode="HTML"
        )
        await callback.answer()
        return
    
    # Есть баланс — разблокируем
    await unlock_demo_song(callback, demo_id, user_id)
    await callback.answer()


@router.callback_query(F.data.startswith("buy_for_demo:"))
async def buy_for_demo(callback: CallbackQuery):
    """Показать варианты покупки для демо"""
    demo_id = int(callback.data.split(":")[1])
    
    from keyboards.inline import get_demo_purchase_keyboard
    
    await callback.message.edit_text(
        "💳 <b>Выбери пакет</b>\n\n"
        "После оплаты ты сразу получишь полную версию песни!",
        reply_markup=get_demo_purchase_keyboard(demo_id),
        parse_mode="HTML"
    )
    await callback.answer()


async def unlock_demo_song(callback_or_message, demo_id: int, user_id: int, bot: Bot = None):
    """Разблокирует демо и отправляет полную версию"""
    from database.db import claim_demo_song, deduct_balance, save_song
    from aiogram.types import URLInputFile
    
    if bot is None:
        bot = callback_or_message.bot
    
    # Списываем баланс
    success = await deduct_balance(user_id, 1, "Разблокировка демо-песни")
    if not success:
        if hasattr(callback_or_message, 'answer'):
            await callback_or_message.answer("❌ Недостаточно баланса", show_alert=True)
        return
    
    # Получаем и помечаем демо
    demo = await claim_demo_song(demo_id, user_id)
    if not demo:
        # Возвращаем баланс
        from database.db import add_balance
        await add_balance(user_id, 1, "Возврат: демо не найдено")
        return
    
    # Сохраняем как полноценную песню
    song_id = await save_song(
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
    
    # Отправляем полную версию
    await bot.send_message(
        user_id,
        f"🎉 <b>Полная версия разблокирована!</b>\n\n"
        f"🎵 {demo['title']}",
        parse_mode="HTML"
    )
    
    for i, url in enumerate([demo['full_audio_url_1'], demo['full_audio_url_2']], 1):
        if url:
            try:
                audio_file = URLInputFile(url, filename=f"{demo['title']}_{i}.mp3")
                await bot.send_audio(
                    chat_id=user_id,
                    audio=audio_file,
                    title=f"{demo['title']} (вариант {i})",
                    performer="На Репите"
                )
            except:
                await bot.send_message(user_id, f"🎵 Вариант {i}: {url}")
    
    new_balance = await get_balance(user_id)
    await bot.send_message(user_id, f"💰 Баланс: {new_balance} песен")
