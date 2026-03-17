import os
from dotenv import load_dotenv

load_dotenv(override=True)

# Telegram Bot Token
BOT_TOKEN = os.getenv("BOT_TOKEN", "YOUR_BOT_TOKEN")

# API Keys
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "YOUR_OPENAI_KEY")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "YOUR_GEMINI_KEY")

# Suno AI (через sunoapi.org)
SUNO_API_KEY = os.getenv("SUNO_API_KEY", "YOUR_SUNO_KEY")
SUNO_API_URL = os.getenv("SUNO_API_URL", "https://api.sunoapi.org/api/v1")

KIE_API_KEY = os.getenv("KIE_API_KEY", "")
KIE_API_URL = os.getenv("KIE_API_URL", "https://api.kie.ai/api/v1")

# Kling AI (через PiAPI)
KLING_API_KEY = os.getenv("KLING_API_KEY", "")
KLING_API_URL = os.getenv("KLING_API_URL", "https://api.piapi.ai")

# ЮKassa
YOOKASSA_SHOP_ID = os.getenv("YOOKASSA_SHOP_ID", "")
YOOKASSA_SECRET_KEY = os.getenv("YOOKASSA_SECRET_KEY", "")
YOOKASSA_RETURN_URL = os.getenv("YOOKASSA_RETURN_URL", "https://t.me/your_bot")

# Telegram Payments (токен от @BotFather → Payments)
PAYMENT_PROVIDER_TOKEN = os.getenv("PAYMENT_PROVIDER_TOKEN", "")

CHANNEL_URL = "https://t.me/na_repite_official"
CHANNEL_USERNAME = "@na_repite_official"

PHOTO_BOT_URL = "https://t.me/ne_davinci_bot?start=narepite"
PHOTO_BOT_USERNAME = "@ne_davinci_bot"

YANDEX_OAUTH_TOKEN = os.getenv("YANDEX_OAUTH_TOKEN", "")

YANDEX_METRICA_ID = "105879987"

MYSQL_HOST = os.getenv("MYSQL_HOST", "localhost")
MYSQL_USER = os.getenv("MYSQL_USER", "root")
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "password")
MYSQL_DB = os.getenv("MYSQL_DB", "brohit_db")
MYSQL_PORT = int(os.getenv("MYSQL_PORT", 3306))

# Путь на диске (куда сохранять)
LOCAL_STORAGE_PATH = "/var/www/narepite-web/public/music"

# URL для доступа из интернета
LOCAL_BASE_URL = "https://narepite.site/music"

TEST_USER_ID = 288559694


# Лимиты генерации текста
TEXT_GEN_RATE_LIMIT_PER_MINUTE = 5
TEXT_GEN_DAILY_LIMIT_FREE = 15

MAINTENANCE_MODE = False

# Цены (в рублях)
PRICES = {
    1: 99,
    2: 499,    # 1 песня = 499 руб
    7: 999,    # 5 песен = 999 руб
    35: 2999   # 30 песен = 2999 руб
}

WATERMARK_TEXT = "[Spoken Word] Песня создана в боте На Репите"

# Админы (Telegram ID через запятую)
ADMIN_IDS = [int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()]

# Выбор провайдера ИИ: "openai" или "gemini"
AI_PROVIDER = os.getenv("AI_PROVIDER", "gemini")

# Модели
#OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-5.2")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-5.2")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")

# Описания для каждого повода
OCCASION_DESCRIPTIONS = {
    "birthday": "🎂 День рождения",
    "new_year": "🎄 Новый год",
    "holiday": "🎉 Праздник / Юбилей",
    "confession": "💕 Признание в любви",
    "wedding": "💒 Свадьба",
    "anniversary": "💑 Годовщина отношений",
    "prank": "😂 Розыгрыш / Шуточная",
    "support": "🤗 Поддержка / Ободрение",
    "mothers_day": "💐 День Матери / Отца",
    "graduation": "🎓 Выпускной / Достижение",
    "friendship": "🤝 Для друга / подруги",
    "breakup": "💔 Расставание / Грусть",
    "motivation": "🔥 Мотивация / Саморазвитие",
    "corporate": "🏢 Корпоратив / Коллеге",
    "child": "👶 Для ребёнка",
    "pet": "🐾 Про питомца",
    "custom": "✨ Свой вариант"
}

# Названия кнопок поводов
OCCASION_BUTTONS = {
    "birthday": "🎂 День рождения",
    "new_year": "🎄 Новый год",
    "holiday": "🎉 Праздник / Юбилей",
    "confession": "💕 Признание",
    "wedding": "💒 Свадьба",
    "anniversary": "💑 Годовщина",
    "prank": "😂 Розыгрыш",
    "support": "🤗 Поддержка",
    "mothers_day": "💐 День Матери",
    "graduation": "🎓 Выпускной",
    "friendship": "🤝 Для друга",
    "breakup": "💔 Расставание",
    "motivation": "🔥 Мотивация",
    "corporate": "🏢 Корпоратив",
    "child": "👶 Для ребёнка",
    "pet": "🐾 Про питомца",
    "custom": "✨ Свой вариант"
}

# Жанры музыки
GENRE_DESCRIPTIONS = {
    "pop": "🎶 Поп",
    "rap": "🎤 Рэп / Хип-хоп",
    "rock": "🎸 Рок",
    "disco": "🕺 Диско / Ретро",
    "chanson": "🎻 Шансон",
    "rnb": "🎷 R&B / Соул",
    "electro": "⚡ Электронная / Dance",
    "indie": "🌿 Инди / Альтернатива",
    "jazz": "🎺 Джаз / Блюз",
    "folk": "🪕 Фолк / Акустика",
    "metal": "🤘 Метал / Хард-рок",
    "reggae": "🌴 Регги / Расслабленная",
    "classical": "🎹 Классика / Оркестр",
    "kids": "🧸 Детская / Весёлая",
    "romantic": "🌹 Романтичная / Баллада",
    "party": "🎊 Клубная / Тусовочная",
    "custom": "✨ Свой вариант"
}

GENRE_BUTTONS = {
    "pop": "🎶 Поп",
    "rap": "🎤 Рэп",
    "rock": "🎸 Рок",
    "disco": "🕺 Диско",
    "chanson": "🎻 Шансон",
    "rnb": "🎷 R&B",
    "electro": "⚡ Электро",
    "indie": "🌿 Инди",
    "jazz": "🎺 Джаз",
    "folk": "🪕 Фолк",
    "metal": "🤘 Метал",
    "reggae": "🌴 Регги",
    "classical": "🎹 Классика",
    "kids": "🧸 Детская",
    "romantic": "🌹 Баллада",
    "party": "🎊 Клубная",
    "custom": "✨ Свой вариант"
}


# Артисты по жанрам (для подсказок)
GENRE_ARTISTS = {
    "pop": [
        "Zivert", "Егор Крид", "Ёлка", "Клава Кока", "Ханна",
        "Дуа Липа", "Тейлор Свифт", "The Weeknd", "Ариана Гранде",
        "Джастин Бибер", "Эд Ширан", "Билли Айлиш", "Гарри Стайлс"
    ],
    "rap": [
        "Баста", "Oxxxymiron", "Скриптонит", "Miyagi", "Моргенштерн",
        "Хаски", "Feduk", "Элджей", "Big Baby Tape", "Kizaru",
        "Eminem", "Drake", "Kendrick Lamar", "Travis Scott", "50 Cent",
        "Post Malone", "Juice WRLD", "XXXTentacion", "Kanye West"
    ],
    "rock": [
        "Кино", "ДДТ", "Сплин", "Би-2", "Мумий Тролль", "Земфира",
        "Linkin Park", "Queen", "Nirvana", "Imagine Dragons",
        "Coldplay", "Green Day", "Metallica", "AC/DC", "The Beatles"
    ],
    "disco": [
        "ABBA", "Boney M", "Modern Talking", "Ласковый май",
        "Весёлые ребята", "Дискотека Авария", "Руки Вверх",
        "Bee Gees", "Donna Summer", "Earth Wind & Fire"
    ],
    "chanson": [
        "Михаил Круг", "Григорий Лепс", "Трофим", "Любэ",
        "Ирина Аллегрова", "Стас Михайлов", "Александр Розенбаум",
        "Вилли Токарев", "Катя Огонёк", "Ваенга"
    ],
    "rnb": [
        "Jony", "Rauf & Faik", "HammAli & Navai", "Мот", "Тима Белорусских",
        "Beyoncé", "Rihanna", "Bruno Mars", "Usher", "Chris Brown",
        "The Weeknd", "Frank Ocean", "SZA", "Alicia Keys"
    ],
    "electro": [
        "Little Big", "Руки Вверх", "Imanbek", "Filatov & Karas",
        "David Guetta", "Calvin Harris", "Marshmello", "Tiësto",
        "Martin Garrix", "Kygo", "Avicii", "Skrillex", "Daft Punk"
    ],
    "indie": [
        "Монеточка", "Макс Корж", "Мукка", "Три дня дождя", "Лсп",
        "Земфира", "Звонкий", "Нервы", "MATRANG",
        "Billie Eilish", "Lana Del Rey", "Arctic Monkeys", "The 1975"
    ],
    "jazz": [
        "Фрэнк Синатра", "Ella Fitzgerald", "Louis Armstrong",
        "Norah Jones", "Diana Krall", "Michael Bublé",
        "Nina Simone", "Nat King Cole", "Amy Winehouse"
    ],
    "folk": [
        "Пелагея", "Мельница", "Алиса", "Чиж & Co",
        "Ed Sheeran", "Mumford & Sons", "Of Monsters and Men",
        "The Lumineers", "Hozier", "Bon Iver", "Iron & Wine"
    ],
    "metal": [
        "Ария", "Кипелов", "Эпидемия", "Король и Шут",
        "Metallica", "Rammstein", "Slipknot", "System of a Down",
        "Iron Maiden", "Black Sabbath", "Nightwish", "Linkin Park",
        "Stone Sour"
    ],
    "reggae": [
        "Miyagi", "MATRANG", "Jah Khalib", "5'nizza",
        "Bob Marley", "UB40", "Shaggy", "Sean Paul", "Damian Marley"
    ],
    "classical": [
        "Ludovico Einaudi", "Hans Zimmer", "Yiruma",
        "Max Richter", "Ólafur Arnalds", "Эннио Морриконе"
    ],
    "kids": [
        "Барбарики", "Фиксики", "Маша и Медведь",
        "Бременские музыканты", "Смешарики", "Три кота"
    ],
    "romantic": [
        "Эд Ширан", "Adele", "Jony", "Rauf & Faik",
        "Полина Гагарина", "Сергей Лазарев", "Дима Билан",
        "John Legend", "Sam Smith", "Lewis Capaldi", "Lana Del Rey"
    ],
    "party": [
        "Little Big", "Artik & Asti", "Элджей", "Feduk", "Тимати",
        "Инстасамка", "Slava Marlow", "Егор Крид", "Моргенштерн",
        "Pitbull", "Jason Derulo", "Flo Rida", "LMFAO", "Black Eyed Peas"
    ],
}

AUTO_GENERATE_AFTER_PAYMENT = True
