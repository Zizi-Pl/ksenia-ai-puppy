"""
Ksenia's shared constants. The classes are plain collections of named strings and numbers (not Enum), so the
values go into JSON, the database and messages exactly as written here.

These strings are stored in the database or in the settings, or read by the page in www/ – changing a value
requires changes there too.
"""

# start of a message from the app (not from the child); SYSTEM_PROMPT quotes it literally
NOTE_PREFIX = "[Notatka]"


class Role:
    """Who wrote a message (column wiadomosci.rola)."""

    CHILD = "dziecko"
    KSENIA = "ksenia"
    NOTE = "notatka"  # from the app
    FROM_CHILD = (CHILD, NOTE)  # count towards the daily limit


class Mode:
    """Kind of conversation: ordinary, a game or an event from the app (column wiadomosci.tryb)."""

    CHAT = "rozmowa"
    RIDDLE = "zagadka"
    AI_QUIZ = "quiz_ai"
    TRUE_FALSE = "prawda_falsz"
    STORY = "historia"
    MATH = "matematyka"
    TIMES_TABLE = "tabliczka"
    ENGLISH = "angielski"
    RHYMES = "rymy"
    FUN_FACTS = "ciekawostki"
    QUESTION = "pytanie"  # "Zapytaj AI": the child asks a real question, factual answer
    NUDGE = "zagaduje"  # Ksenia starts talking by herself when it is quiet
    PHOTO = "zdjecie"


class Emotion:
    JOY = "radosc"
    THINKING = "zamyslenie"
    SURPRISE = "zdziwienie"
    PRIDE = "duma"
    SADNESS = "smutek"
    CALM = "spokoj"
    ALL = (JOY, THINKING, SURPRISE, PRIDE, SADNESS, CALM)


class Grade:
    """How the child answered a question (column postepy.wynik, field ocena of Claude's reply)."""

    GOOD = "dobrze"
    BAD = "zle"
    NONE = "brak"  # not answered (yet), or nothing to grade
    ALL = (GOOD, BAD, NONE)


class Reason:
    """Why Ksenia is unavailable right now."""

    PAUSE = "pauza"  # break set by the parent
    HOURS = "godziny"
    LIMIT = "limit"
    BREAK = "przerwa"  # after playing for too long


class StateKey:
    """Keys in the stan table."""

    PARENT_PAUSE = "pauza_rodzica"
    PLAY = "zabawa"
    BONES = "kosteczki"  # all bones ever earned (spending does not lower it)
    BONES_TODAY = "kosteczki_dzis"  # {"dzien": "YYYY-MM-DD", "ile": n} for the daily bone limit
    WORN = "szafa_zalozone"  # wardrobe items Ksenia wears now


class Shop:
    """Spending bones: purchase kinds and statuses (stored in the zakupy table, read by www/)."""

    WARDROBE = "szafa"  # an item for Ksenia to wear
    REWARD = "nagroda"  # a reward set by the parent, handed over in real life
    TRICK = "sztuczka"  # one show of a trick, paid each time
    BOUGHT = "kupione"  # wardrobe item: owned
    PERFORMED = "pokazana"  # trick: shown
    PENDING = "czeka"  # reward ordered, waiting for the parent
    HANDED_OVER = "wydana"  # the parent gave the reward
    CANCELLED = "anulowana"  # the parent cancelled the order; the bones went back


class Provider:
    """Cloud voice providers – the first part of a voice identifier "provider:name"."""

    AZURE = "azure"
    ELEVEN = "eleven"
    SEPARATOR = ":"


class Stt:
    """Speech recognition method (the "stt" setting)."""

    BROWSER = "przegladarka"
    AZURE = "azure"
    ALL = (BROWSER, AZURE)


class AiProvider:
    """Who answers the child (setting dostawca_ai)."""

    CLAUDE = "claude"
    LM_STUDIO = "lmstudio"  # a local model in LM Studio (OpenAI-compatible server)
    OPENAI = "openai"  # OpenAI's API (internet, own key)
    ALL = (CLAUDE, LM_STUDIO, OPENAI)


class Usage:
    """Kinds of monthly counters (column zuzycie.rodzaj)."""

    TTS_PREFIX = "tts_"  # + voice provider
    TTS_AZURE = TTS_PREFIX + Provider.AZURE
    TTS_ELEVEN = TTS_PREFIX + Provider.ELEVEN
    STT_AZURE_S = "stt_azure_s"
    CLAUDE_IN = "claude_we"
    CLAUDE_OUT = "claude_wy"
    CLAUDE_CACHE_READ = "claude_cache_odczyt"
    CLAUDE_CACHE_WRITE = "claude_cache_zapis"
    LOCAL_IN = "lokalny_we"  # tokens of the local model (free, for information only)
    LOCAL_OUT = "lokalny_wy"
    OPENAI_IN = "openai_we"  # OpenAI tokens (the bill is on platform.openai.com)
    OPENAI_OUT = "openai_wy"


class Model:
    """Claude model identifiers."""

    HAIKU = "claude-haiku-5-5"
    SONNET = "claude-sonnet-5-5"
    OPUS = "claude-opus-5-5"


class Format:
    """Date and time formats for strftime."""

    DATE = "%Y-%m-%d"
    DATE_TIME = "%Y-%m-%d %H:%M:%S"
    DATE_HOUR_MINUTE = "%Y-%m-%d %H:%M"
    MONTH = "%Y-%m"
    HOUR_MINUTE = "%H:%M"
    HOUR_MINUTE_SECOND = "%H:%M:%S"
    FILENAME_TIME = "%H%M%S"


class Time:
    SECONDS_PER_MINUTE = 60
    MINUTES_PER_HOUR = 60
    MINUTES_PER_DAY = 24 * 60
    SECONDS_PER_HOUR = 60 * 60
    SECONDS_PER_DAY = 24 * 60 * 60


class Wav:
    """Recording from the tablet: PCM 16 kHz, 16 bit, mono."""

    HEADER_B = 44
    SAMPLE_RATE_HZ = 16000
    BYTES_PER_SECOND = SAMPLE_RATE_HZ * 2


class Mime:
    JSON = "application/json; charset=utf-8"
    JSON_NO_CHARSET = "application/json"
    HTML = "text/html; charset=utf-8"
    JAVASCRIPT = "text/javascript; charset=utf-8"
    CSS = "text/css; charset=utf-8"
    MANIFEST = "application/manifest+json; charset=utf-8"
    PNG = "image/png"
    JPEG = "image/jpeg"
    WEBP = "image/webp"
    ICON = "image/x-icon"
    SVG = "image/svg+xml"
    MP3 = "audio/mpeg"
    SSML = "application/ssml+xml"
    CERTIFICATE = "application/x-x509-ca-cert"
    BINARY = "application/octet-stream"
