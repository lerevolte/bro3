from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
from config import OCCASION_BUTTONS, GENRE_BUTTONS, GENRE_ARTISTS, ADMIN_IDS

from config import CHANNEL_URL, CHANNEL_USERNAME

def get_occasions_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура выбора повода песни"""
    buttons = []
    
    # Основные кнопки в 2 столбца (без custom)
    occasion_keys = [k for k in OCCASION_BUTTONS.keys() if k != "custom"]
    
    for i in range(0, len(occasion_keys), 2):
        key1 = occasion_keys[i]
        key2 = occasion_keys[i + 1] if i + 1 < len(occasion_keys) else None
        
        row = [InlineKeyboardButton(text=OCCASION_BUTTONS[key1], callback_data=f"occasion:{key1}")]
        if key2:
            row.append(InlineKeyboardButton(text=OCCASION_BUTTONS[key2], callback_data=f"occasion:{key2}"))
        buttons.append(row)
    
    # Кнопка "Свой вариант" на всю ширину
    buttons.append([
        InlineKeyboardButton(text=OCCASION_BUTTONS["custom"], callback_data="occasion:custom")
    ])
    
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_genres_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура выбора жанра"""
    buttons = []
    
    # Основные кнопки в 2 столбца (без custom)
    genre_keys = [k for k in GENRE_BUTTONS.keys() if k != "custom"]
    
    for i in range(0, len(genre_keys), 2):
        key1 = genre_keys[i]
        key2 = genre_keys[i + 1] if i + 1 < len(genre_keys) else None
        
        row = [InlineKeyboardButton(text=GENRE_BUTTONS[key1], callback_data=f"genre:{key1}")]
        if key2:
            row.append(InlineKeyboardButton(text=GENRE_BUTTONS[key2], callback_data=f"genre:{key2}"))
        buttons.append(row)
    
    # Кнопка "Свой вариант" на всю ширину
    buttons.append([
        InlineKeyboardButton(text=GENRE_BUTTONS["custom"], callback_data="genre:custom")
    ])

    buttons.append([
        InlineKeyboardButton(text="⬅️ Назад", callback_data="back")
    ])
    
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_artists_keyboard(genre: str) -> InlineKeyboardMarkup:
    """Клавиатура выбора артиста для конкретного жанра"""
    buttons = []
    
    artists = GENRE_ARTISTS.get(genre, [])
    
    # Артисты в 2 столбца
    for i in range(0, len(artists), 2):
        artist1 = artists[i]
        artist2 = artists[i + 1] if i + 1 < len(artists) else None
        
        row = [InlineKeyboardButton(text=f"🎤 {artist1}", callback_data=f"artist:{artist1}")]
        if artist2:
            row.append(InlineKeyboardButton(text=f"🎤 {artist2}", callback_data=f"artist:{artist2}"))
        buttons.append(row)
    
    # Кнопка "Свой артист"
    buttons.append([
        InlineKeyboardButton(text="✍️ Указать своего артиста", callback_data="artist:custom")
    ])
    
    # Кнопка "Пропустить" (без конкретного артиста)
    buttons.append([
        InlineKeyboardButton(text="⏭ Пропустить (без артиста)", callback_data="artist:skip")
    ])

    buttons.append([
        InlineKeyboardButton(text="⬅️ Назад", callback_data="back")
    ])
    
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def get_gender_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура выбора пола голоса"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="Мужской", callback_data="gender:m"),
            InlineKeyboardButton(text="Женский", callback_data="gender:f")
        ],
        [
            InlineKeyboardButton(text="Случайный", callback_data="gender:random")
        ]
    ])

def get_voice_gender_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура выбора пола голоса (расширенная, с дуэтом)"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="👨 Мужской", callback_data="voice_gender:m"),
            InlineKeyboardButton(text="👩 Женский", callback_data="voice_gender:f")
        ],
        [
            InlineKeyboardButton(text="👫 Дуэт (М+Ж)", callback_data="voice_gender:duet")
        ],
        [
            InlineKeyboardButton(text="🎲 Случайный", callback_data="voice_gender:random")
        ]
    ])

def get_generate_button() -> InlineKeyboardMarkup:
    """Кнопка генерации песни"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎵 Сгенерировать песню", callback_data="generate_song")]
    ])


def get_new_song_button() -> InlineKeyboardMarkup:
    """Кнопка создания новой песни"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎵 Новая песня", callback_data="new_song")]
    ])


# ============ ОПЛАТА ============

def get_payment_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура выбора способа оплаты"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💳 Оплата картой", callback_data="pay:card:menu")],
        [InlineKeyboardButton(text="⭐ Telegram Stars", callback_data="pay:stars:menu")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="pay:back")]
    ])


def get_payment_keyboard_with_context(has_draft: bool = False) -> InlineKeyboardMarkup:
    """Клавиатура выбора способа оплаты с контекстом"""
    context = "draft" if has_draft else "menu"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💳 Оплата картой", callback_data=f"pay:card:{context}")],
        [InlineKeyboardButton(text="⭐ Telegram Stars", callback_data=f"pay:stars:{context}")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="pay:back")]
    ])


def get_card_prices_keyboard(context: str = "menu", show_promo: bool = False) -> InlineKeyboardMarkup:
    """Клавиатура цен для оплаты картой"""
    buttons = []
    
    # 👇 Добавляем промо-кнопку первым пунктом, если нужно
    if show_promo:
        buttons.append([
            # InlineKeyboardButton(text="🔥 Тестовая песня (с рекламой) — 99₽", callback_data="buy:card:1:99:promo")
            InlineKeyboardButton(text="🎁 Первая песня — 199₽", callback_data="buy:card:1:199:first_song")
        ])
    
    # Стандартные кнопки
    buttons.extend([
        [InlineKeyboardButton(text="🎵 2 песни — 499 ₽", callback_data=f"buy:card:2:499:{context}")],
        [InlineKeyboardButton(text="🎵 7 песен — 999 ₽ 💥", callback_data=f"buy:card:7:999:{context}")],
        [InlineKeyboardButton(text="🎵 35 песен — 2999 ₽ 🔥", callback_data=f"buy:card:35:2999:{context}")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="pay:back_to_methods")]
    ])
    
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_stars_prices_keyboard(context: str = "menu") -> InlineKeyboardMarkup:
    """Клавиатура цен для Telegram Stars"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎵 2 песни — ⭐ 400", callback_data=f"buy:stars:2:400:{context}")],
        [InlineKeyboardButton(text="🎵 7 песен — ⭐ 800 💥", callback_data=f"buy:stars:7:800:{context}")],
        [InlineKeyboardButton(text="🎵 35 песен — ⭐ 2400 🔥", callback_data=f"buy:stars:35:2400:{context}")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="pay:back_to_methods")]
    ])


# ============ МЕНЮ ============

def get_main_menu_keyboard(user_id: int = None) -> InlineKeyboardMarkup:
    """Главное меню"""
    keyboard = [
        [
            InlineKeyboardButton(text="🎵 Новая песня", callback_data="menu:new_song"),
            InlineKeyboardButton(text="📝 Черновик", callback_data="menu:draft")
        ],
        [
            InlineKeyboardButton(text="🎶 Мои песни", callback_data="menu:my_songs"),
            InlineKeyboardButton(text="💰 Баланс", callback_data="menu:balance")
        ],
        [
            InlineKeyboardButton(text="🛒 Купить песни", callback_data="menu:buy"),
            InlineKeyboardButton(text="🎁 Промокод", callback_data="menu:promo")
        ],
        [
            InlineKeyboardButton(text="❓ Частые вопросы", callback_data="menu:faq")
        ],
        [
            InlineKeyboardButton(text="📢 Канал — розыгрыши 🎁", url=CHANNEL_URL),
            InlineKeyboardButton(text="👥 Пригласить друга", callback_data="menu:invite")
        ]
    ]

    
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def get_song_actions_keyboard(song_id: int, variant_number: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="✂️ Разделить минус и голос",
            callback_data=f"split:{song_id}:{variant_number}"
        )]
    ])


def get_songs_list_keyboard(songs: list) -> InlineKeyboardMarkup:
    """Клавиатура со списком песен пользователя"""
    buttons = []
    
    for song in songs[:10]:  # Максимум 10 песен
        song_id = song.get("id")
        title = song.get("title", "Без названия")[:30]  # Обрезаем длинные названия
        buttons.append([
            InlineKeyboardButton(
                text=f"🎵 {title}", 
                callback_data=f"show_song:{song_id}"
            )
        ])
    
    # Кнопка назад
    buttons.append([
        InlineKeyboardButton(text="◀️ Назад", callback_data="menu:back")
    ])
    
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def get_demo_payment_keyboard(demo_id: int) -> InlineKeyboardMarkup:
    """Клавиатура после демо — получить полную версию"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="🎵 Получить полную версию", 
            callback_data=f"unlock_demo:{demo_id}"
        )],
        [InlineKeyboardButton(
            text="💳 Пополнить баланс", 
            callback_data=f"buy_for_demo:{demo_id}"
        )],
    ])


def get_demo_purchase_keyboard(demo_id: int) -> InlineKeyboardMarkup:
    """Клавиатура покупки для разблокировки демо"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="🎵 2 песни — 499 ₽", 
            callback_data=f"buy:card:2:499:demo_{demo_id}"
        )],
        [InlineKeyboardButton(
            text="🎵 7 песен — 999 ₽ 💥", 
            callback_data=f"buy:card:7:999:demo_{demo_id}"
        )],
        [InlineKeyboardButton(
            text="🎵 35 песен — 2999 ₽ 🔥", 
            callback_data=f"buy:card:35:2999:demo_{demo_id}"
        )],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="pay:back")]
    ])

def get_description_choice_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура выбора: генерация или свой текст"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✍️ Ввести свой готовый текст", callback_data="input_own_lyrics")]
    ])

def get_structuring_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура предложения структурировать текст"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✨ Расставить теги (Куплет/Припев)", callback_data="structure:yes")],
        [InlineKeyboardButton(text="✅ Оставить как есть", callback_data="structure:no")]
    ])

def get_language_keyboard(user_id: int) -> InlineKeyboardMarkup:
    """Клавиатура выбора языка (расширенная для админов)"""
    
    # Базовые кнопки
    buttons = [
        [
            InlineKeyboardButton(text="🇷🇺 Русский", callback_data="lang:ru"),
            InlineKeyboardButton(text="🇬🇧 English", callback_data="lang:en")
        ]
    ]
    
    # Доп. языки для админов
    # if user_id in ADMIN_IDS:
    buttons.append([
        InlineKeyboardButton(text="🇩🇪 DE", callback_data="lang:de"),
        InlineKeyboardButton(text="🇪🇸 ES", callback_data="lang:es"),
        InlineKeyboardButton(text="🇫🇷 FR", callback_data="lang:fr"),
    ])
        
    return InlineKeyboardMarkup(inline_keyboard=buttons)

# Также добавьте новую клавиатуру для предложения перевода
def get_translation_keyboard(target_lang_code: str) -> InlineKeyboardMarkup:
    """Кнопки: Оставить как есть ИЛИ Перевести"""
    
    # Эмодзи флага
    flags = {"en": "🇬🇧", "de": "🇩🇪", "es": "🇪🇸", "fr": "🇫🇷", "ru": "🇷🇺"}
    flag = flags.get(target_lang_code, "🏳️")
    
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"{flag} Перевести текст", callback_data="translate:yes")],
        [InlineKeyboardButton(text="Оставить мой оригинал", callback_data="translate:no")]
    ])
