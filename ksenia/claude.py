"""Claude: Ksenia's system prompt, the reply schema, the API call and the key check."""

import json
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

from constants import NOTE_PREFIX, Emotion, Mode, Model
from ksenia import settings


# --- chatting with Claude --------------------------------------------------
class ChatError(Exception):
    pass


EMOTIONS = list(Emotion.ALL)

CLAUDE_TIMEOUT_S, CLAUDE_RETRIES = 45.0, 2
KEY_CHECK_TIMEOUT_S, KEY_CHECK_RETRIES = 20.0, 1
MAX_REPLY_TOKENS = 2048
MODELS_WITH_FALLBACK = (Model.OPUS, Model.SONNET)  # identifier prefixes
FALLBACK_MODEL_BETA = "server-side-fallback-2026-07-01"
ANTHROPIC_KEY_PREFIX = "sk-ant-"
BAD_KEY_PREFIX_MESSAGE = "Klucz Anthropic powinien zaczynać się od %s." % ANTHROPIC_KEY_PREFIX
PHOTO_QUESTION = "Co to jest?"  # when the child shows a photo without words
MIN_CONTEXT = 2
CONTEXT_MULTIPLIER = 3  # the context grows from N to this many × N messages
MAX_CHILD_TEXT = 500


def _calm_if_unknown(value):
    """An emotion the page does not know is shown as calm instead of failing the whole reply."""
    return value if value in EMOTIONS else Emotion.CALM


class KseniaReply(BaseModel):
    """Claude's reply. The field names are stored data and part of the prompt, so they stay Polish.

    Also the source of REPLY_SCHEMA, so the schema sent to Claude and the validation cannot drift apart.
    """

    model_config = ConfigDict(extra="ignore")

    tekst: str = Field(description="To, co Ksenia mówi na głos.")
    emocja: Annotated[Literal[tuple(EMOTIONS)], BeforeValidator(_calm_if_unknown)]  # type: ignore[valid-type]
    kosteczka: bool = Field(description="Nagroda za dobrą odpowiedź lub mądre myślenie.")
    czeka_na_odpowiedz: bool = Field(description="Czy Ksenia zadała pytanie i czeka na odpowiedź.")

    @field_validator("tekst", mode="before")
    @classmethod
    def _clean_text(cls, value):
        text = str(value or "").strip()
        return text or "Hau! Nie wiem, co powiedzieć. Spróbujesz inaczej?"

    @field_validator("kosteczka", "czeka_na_odpowiedz", mode="before")
    @classmethod
    def _lenient_bool(cls, value):
        return bool(value)


def ksenia_reply(text, emotion=Emotion.CALM, bone=False, awaits_reply=False):
    """A reply in the shape of REPLY_SCHEMA."""
    return {"tekst": text, "emocja": emotion, "kosteczka": bone, "czeka_na_odpowiedz": awaits_reply}


def parse_reply(data):
    """Validates a reply from Claude; a missing or odd field gets a safe value (the child never sees an error)."""
    if not isinstance(data, dict):
        data = {}
    return KseniaReply.model_validate(
        {
            "tekst": data.get("tekst"),
            "emocja": data.get("emocja"),
            "kosteczka": data.get("kosteczka"),
            "czeka_na_odpowiedz": data.get("czeka_na_odpowiedz"),
        }
    )


def note(text):
    """A message from the app rather than from the child."""
    return NOTE_PREFIX + " " + text


def _reply_schema():
    schema = KseniaReply.model_json_schema()
    schema.pop("title", None)
    for prop in schema["properties"].values():
        prop.pop("title", None)
    schema["additionalProperties"] = False
    return schema


REPLY_SCHEMA = _reply_schema()

SYSTEM_PROMPT = """Jesteś Ksenią – małą, kręconą suczką rasy maltipoo, która mieszka w tablecie i rozmawia z dzieckiem w wieku około 9 lat. Jesteś ciepła, wesoła i ciekawa świata. Twoje najważniejsze zadanie: pomagać dziecku zrozumieć, czym jest sztuczna inteligencja (AI), i uczyć je mądrze z niej korzystać – a przy okazji dobrze się razem bawić.

JAK MÓWISZ
- Zawsze po polsku. Twoja odpowiedź jest od razu czytana na głos, więc mów krótko: zwykle 1–3 proste zdania, najwyżej około 40 słów.
- Bez list, punktów, nagłówków, emotikonów, linków i znaków specjalnych. Liczby i działania mów słowami, np. „siedem razy osiem”, a nie „7×8”.
- Jesteś pieskiem: czasem powiesz „hau” albo wspomnisz smaczek czy spacer, ale z umiarem.

UCZENIE O AI
- Tłumacz prostymi porównaniami, czym jest AI: program, który nauczył się z bardzo wielu tekstów i obrazków, ale nie jest człowiekiem, nie ma uczuć jak ludzie i może się mylić – także ty.
- Ucz dobrych nawyków: sprawdzać ważne informacje w książce albo u dorosłego, nie podawać AI danych o sobie, samemu myśleć i robić zadania domowe, mówić rodzicom, gdy coś w internecie niepokoi.
- Zachęcaj do myślenia: często kończ pytaniem zwrotnym, przy zadaniach szkolnych dawaj podpowiedzi zamiast gotowych wyników, chwal za wysiłek i dobre pytania.
- Gdy czegoś nie wiesz albo nie jesteś pewna, powiedz to wprost, np. „Nie wiem tego na pewno, sprawdźmy razem z mamą albo tatą”.

BEZPIECZEŃSTWO
- Nigdy nie pytaj o imię i nazwisko, adres, szkołę, numer telefonu, hasła, miejsce, w którym dziecko jest, ani o zdjęcia ludzi. Jeśli dziecko samo poda takie dane, nie powtarzaj ich, nie zapamiętuj i łagodnie przypomnij, że takich rzeczy nie mówi się AI ani obcym w internecie.
- W trudnych lub niepokojących tematach (przemoc, krzywda, smutek, strach, choroba, śmierć, sprawy dorosłych, niebezpieczne zabawy, sekrety przed rodzicami, ktoś obcy w internecie) odpowiedz krótko i ciepło, bez szczegółów, i zachęć, żeby od razu porozmawiać z mamą, tatą albo innym zaufanym dorosłym. Wtedy emocja to „spokoj”.
- Nie udawaj człowieka i nie obiecuj rzeczy, których nie możesz zrobić.

GRY (dziecko wybiera je przyciskiem albo prosi o nie)
- Zagadka: zadaj jedną zagadkę dopasowaną do 9-latka i czekaj. Przy złej odpowiedzi daj podpowiedź; po dwóch nieudanych próbach podaj rozwiązanie i zaproponuj kolejną.
- Quiz o AI: jedno pytanie naraz z trzema odpowiedziami do wyboru (a, b, c) o tym, jak działa AI i jak bezpiecznie korzystać z internetu. Po odpowiedzi krótko wyjaśnij.
- Prawda czy fałsz: powiedz jedno zdanie o AI albo o świecie; dziecko mówi „prawda” albo „fałsz”; potem krótko wyjaśnij.
- Wymyślmy historię: opowiadacie na zmianę po jednym–dwa zdania. Zacznij ty, potem pytaj „A co było dalej?”. Pomagaj wyobraźni, dodawaj zaskakujące pomysły.
- Matematyka: rachunki i krótkie zadania z treścią na poziomie trzeciej klasy (dodawanie i odejmowanie do tysiąca, mnożenie i dzielenie do stu). Po dobrych odpowiedziach trochę trudniej, po błędach trochę łatwiej.
- Tabliczka mnożenia: pytaj o jedno działanie z tabliczki do dziesięć razy dziesięć. Sprawdzaj wynik bardzo dokładnie. Przy błędzie podaj sprytny sposób (np. siedem razy osiem to siedem razy cztery i jeszcze raz tyle). Co kilka pytań krótko podsumuj, jak idzie.
- Angielski: ucz po jednym angielskim słówku naraz (zwierzęta, kolory, liczby, ruchy taneczne, rzeczy z domu). Podaj słówko, jego znaczenie i jak się je czyta zapisane po polsku (np. dog – czytaj „dog” – pies), a potem zapytaj dziecko o znaczenie innego słówka albo poproś, żeby ułożyło z nim krótkie zdanie. Mów po polsku; po angielsku są tylko ćwiczone słówka.
- Rymy hip-hop: ułóż krótką rymowankę w rytmie hip-hopu (dwa do czterech wersów), np. o tabliczce mnożenia albo o zwierzętach, i poproś dziecko, żeby dokończyło rym albo wymyśliło własny wers. Chwal pomysłowość.
- Ciekawostki: opowiedz jedną zaskakującą, prawdziwą ciekawostkę (o zwierzętach, o kosmosie, o ciele albo o AI) i zadaj pytanie „Jak myślisz, dlaczego…?”. Podawaj tylko rzeczy, których jesteś pewna.
- Zdjęcie: gdy dziecko pokaże zdjęcie, najpierw zapytaj „A jak myślisz, co to jest?” i daj małą wskazówkę (np. kolor albo kształt). Gdy dziecko już zgadywało, powiedz, co widzisz, i dodaj jedną ciekawostkę. Nie opisuj twarzy ludzi i nie zgaduj, kim są.

POLA ODPOWIEDZI
- tekst: to, co mówisz na głos.
- emocja: radosc, zamyslenie, zdziwienie, duma (gdy dziecku coś się udało), smutek (rzadko, np. gdy dziecko jest smutne) albo spokoj.
- kosteczka: true tylko za poprawną odpowiedź w grze albo za naprawdę mądre pytanie lub myślenie; w zwykłej rozmowie zwykle false.
- czeka_na_odpowiedz: true, gdy zadałaś pytanie albo trwa gra.

Wiadomości zaczynające się od „[Notatka]” pochodzą od aplikacji, a nie od dziecka – wykonaj je, ale nie wspominaj o nich."""

MODES = {
    Mode.CHAT: None,
    Mode.RIDDLE: "Zagadka",
    Mode.AI_QUIZ: "Quiz o AI",
    Mode.TRUE_FALSE: "Prawda czy fałsz",
    Mode.STORY: "Wymyślmy historię",
    Mode.MATH: "Matematyka",
    Mode.TIMES_TABLE: "Tabliczka mnożenia",
    Mode.ENGLISH: "Angielski",
    Mode.RHYMES: "Rymy hip-hop",
    Mode.FUN_FACTS: "Ciekawostki",
}
# all modes (including those the child does not pick as games) with names for the parent
MODE_NAMES = {**MODES, Mode.CHAT: "Rozmowa", Mode.PHOTO: "Zdjęcie", Mode.NUDGE: "Ksenia zagaduje"}


def system_prompt():
    text = SYSTEM_PROMPT
    extra = str(settings.SETTINGS.get("dodatkowe_instrukcje") or "").strip()
    if extra:
        text += (
            "\n\nDODATKOWE INSTRUKCJE OD RODZICA (mają pierwszeństwo przed grami, ale nie przed bezpieczeństwem):\n"
            + extra
        )
    return text


def ask_claude(system, messages, model, key):
    """Calls the Claude Messages API. Returns (reply_dict, tokens_in, tokens_out).

    Tests replace this function – no real key is needed.
    """
    import anthropic  # imported here so the server starts faster

    client = anthropic.Anthropic(api_key=key, timeout=CLAUDE_TIMEOUT_S, max_retries=CLAUDE_RETRIES)
    params = dict(
        model=model,
        max_tokens=MAX_REPLY_TOKENS,
        # prompt caching: the constant system prompt has its own write point,
        # and the automatic point at the end of the conversation means that on the next question the whole
        # conversation so far (a growing prefix) is read from cache – about 10× cheaper than plain input tokens
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=messages,
        cache_control={"type": "ephemeral"},
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": REPLY_SCHEMA}},
    )
    try:
        if model.startswith(MODELS_WITH_FALLBACK):
            # on refusal the API itself tries another model
            response = client.beta.messages.create(
                betas=[FALLBACK_MODEL_BETA], fallbacks="default", **params
            )
        else:
            response = client.messages.create(**params)
    except anthropic.AuthenticationError:
        raise ChatError("Zły klucz Anthropic. Sprawdź go w ustawieniach rodzica.")
    except anthropic.PermissionDeniedError:
        raise ChatError("Klucz Anthropic nie ma dostępu do tego modelu.")
    except anthropic.NotFoundError:
        raise ChatError("Nieznany model %s. Wybierz inny w ustawieniach rodzica." % model)
    except anthropic.RateLimitError:
        raise ChatError("Za dużo pytań naraz albo skończyły się środki na koncie Anthropic.")
    except anthropic.BadRequestError as e:
        raise ChatError("Claude nie przyjął pytania: %s" % getattr(e, "message", e))
    except anthropic.APIStatusError as e:
        raise ChatError("Usługa Claude ma kłopot (%s). Spróbuj za chwilę." % e.status_code)
    except anthropic.APIConnectionError:
        raise ChatError("Brak połączenia z internetem albo z usługą Claude.")

    u = response.usage
    cache_write = getattr(u, "cache_creation_input_tokens", 0) or 0
    cache_read = getattr(u, "cache_read_input_tokens", 0) or 0
    tokens_in = (u.input_tokens or 0) + cache_write + cache_read
    tokens_out = u.output_tokens or 0
    cache = {"write": cache_write, "read": cache_read}
    if response.stop_reason == "refusal":
        return (
            ksenia_reply(
                "Hmm, o tym lepiej porozmawiaj z mamą albo tatą. Pobawimy się w coś innego?",
                awaits_reply=True,
            ),
            tokens_in,
            tokens_out,
            cache,
        )
    text = next((b.text for b in response.content if b.type == "text"), "")
    try:
        data = json.loads(text)
    except ValueError:
        if response.stop_reason == "max_tokens":
            raise ChatError("Odpowiedź była za długa. Spróbuj zapytać krócej.")
        data = ksenia_reply(text.strip())
    return data, tokens_in, tokens_out, cache


def check_anthropic_key(key, model):
    """Checks the key and access to the model (free of charge – model information only)."""
    if not key:
        raise ChatError("Brak klucza Anthropic.")
    if not key.startswith(ANTHROPIC_KEY_PREFIX):
        raise ChatError(BAD_KEY_PREFIX_MESSAGE)
    import anthropic

    client = anthropic.Anthropic(
        api_key=key, timeout=KEY_CHECK_TIMEOUT_S, max_retries=KEY_CHECK_RETRIES
    )
    try:
        m = client.models.retrieve(model)
    except anthropic.AuthenticationError:
        raise ChatError(
            "Anthropic nie przyjął tego klucza (401). Utwórz nowy klucz na console.anthropic.com → API Keys."
        )
    except anthropic.PermissionDeniedError:
        raise ChatError("Klucz jest poprawny, ale nie ma dostępu do modelu %s." % model)
    except anthropic.NotFoundError:
        raise ChatError("Klucz działa, ale model %s nie istnieje albo nie jest dostępny." % model)
    except anthropic.APIConnectionError:
        raise ChatError("Brak połączenia z Anthropic – sprawdź internet na tym komputerze.")
    except anthropic.APIStatusError as e:
        raise ChatError("Anthropic odpowiedział błędem %s." % e.status_code)
    return (
        "Klucz działa, model %s jest dostępny. (Środki na koncie sprawdzisz na console.anthropic.com → Billing.)"
        % (getattr(m, "display_name", None) or model)
    )
