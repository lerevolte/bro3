from aiogram.fsm.state import State, StatesGroup


class SongCreation(StatesGroup):
    """Состояния создания песни"""
    
    waiting_for_contact = State()
    waiting_for_language = State()
    
    # Выбор повода
    waiting_for_occasion = State()        # Ожидание выбора повода
    waiting_for_custom_occasion = State() # Ожидание ввода своего повода

    waiting_for_voice_gender = State()
    
    # Выбор жанра
    waiting_for_genre = State()           # Ожидание выбора жанра
    waiting_for_custom_genre = State()    # Ожидание ввода своего жанра
    
    # Выбор артиста (НОВОЕ)
    waiting_for_artist = State()          # Ожидание выбора артиста
    waiting_for_custom_artist = State()   # Ожидание ввода своего артиста
    
    waiting_for_gender = State()
    
    # Описание песни
    waiting_for_description = State()     # Ожидание описания/идеи песни
    
    # Работа с текстом
    waiting_for_lyrics_feedback = State() # Ожидание комментариев к тексту
    
    # Генерация
    generating_lyrics = State()           # Генерация текста
    generating_song = State()             # Генерация песни
    
    # Промокод
    waiting_for_promo_code = State()      # Ожидание ввода промокода

    waiting_for_own_lyrics = State()

    waiting_for_structuring_choice = State()
    waiting_for_translation_choice = State()