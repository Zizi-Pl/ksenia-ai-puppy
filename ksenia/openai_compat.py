"""LM Studio and OpenAI (both speak the OpenAI chat API): the call, cleaning the reply, the connection check
and the providers built on them."""

import http.client
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

from constants import Usage
from ksenia.claude import (
    KEY_CHECK_TIMEOUT_S,
    MAX_REPLY_TOKENS,
    REPLY_SCHEMA,
    ChatError,
    ChatResult,
    UsageKeys,
    ksenia_reply,
)

LOCAL_TIMEOUT_S = 120  # a local model on a home PC can be slow
LOCAL_MODEL_PREFIX = "lmstudio:"  # value of wiadomosci.model for replies of the local model
OPENAI_MODEL_PREFIX = "openai:"  # value of wiadomosci.model for OpenAI replies
OPENAI_URL = "https://api.openai.com/v1"
OPENAI_TIMEOUT_S = 60
LM_STUDIO = "LM Studio"
OPENAI = "OpenAI"
UNKNOWN_MODEL = "?"
FALLBACK_TEXT = "Hau! Nie mogę teraz odpowiedzieć. Spróbujemy jeszcze raz?"  # never show the child raw model output
REFUSAL_TEXT = "Hmm, o tym lepiej porozmawiaj z mamą albo tatą. Pobawimy się w coś innego?"
MAX_URL_LENGTH = 200
MAX_LISTED_MODELS = 8

_THINK_CLOSED = re.compile(r"<think>.*?</think>", re.S)
_THINK_OPEN = re.compile(r"<think>.*", re.S)
_FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")


def strip_thinking(text):
    """Removes the reasoning of reasoning models, also when the tags are unbalanced."""
    text = _THINK_CLOSED.sub("", text)
    if (
        "</think>" in text
    ):  # the opening tag was cut off: everything before the last closing tag is thinking
        text = text.rsplit("</think>", 1)[1]
    return _THINK_OPEN.sub("", text).strip()  # an unclosed block: the rest is thinking


def parse_local_text(text, truncated=False):
    """Turns the text of a local model into a reply dict. Raw JSON or Markdown is never returned as speech."""
    text = strip_thinking(text or "")
    text = _FENCE.sub("", text.strip()).strip()
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            data = json.loads(text[start : end + 1])
        except ValueError:
            data = None
        if isinstance(data, dict):
            return data
    if truncated:
        raise ChatError("Odpowiedź była za długa. Spróbuj zapytać krócej.")
    if not text or "{" in text or '"tekst"' in text:  # looks like broken JSON, or nothing is left
        return ksenia_reply(FALLBACK_TEXT, awaits_reply=True)
    return ksenia_reply(text)


def local_url(value):
    """Checks the address of the LM Studio server (http(s), host, valid port). Raises ValueError."""
    value = str(value).strip().rstrip("/")[:MAX_URL_LENGTH]
    try:
        parts = urllib.parse.urlsplit(value)
        parts.port  # noqa: B018 - raises ValueError for a bad port
    except ValueError:
        raise ValueError("Adres LM Studio ma niepoprawny numer portu.")
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("Adres LM Studio zacznij od http://, np. http://localhost:1234/v1.")
    return value


def _local_messages(system, messages):
    """Messages in the OpenAI format: system first, photos as data URLs."""
    result = [{"role": "system", "content": system}]
    for m in messages:
        content = m["content"]
        if isinstance(content, list):
            parts = []
            for block in content:
                if block.get("type") == "image":
                    src = block["source"]
                    url = "data:%s;base64,%s" % (src["media_type"], src["data"])
                    parts.append({"type": "image_url", "image_url": {"url": url}})
                elif block.get("type") == "text":
                    parts.append({"type": "text", "text": block["text"]})
            content = parts
        result.append({"role": m["role"], "content": content})
    return result


def _local_request(url, body=None, timeout=LOCAL_TIMEOUT_S, key=None, service=LM_STUDIO):
    """One call to an OpenAI-compatible API (LM Studio or OpenAI). Technical details go to the log, the user gets
    a Polish message."""
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        method="POST" if body is not None else "GET",
        headers=headers,
    )
    too_slow = "%s odpowiada zbyt wolno. Spróbuj za chwilę." % service
    if service == LM_STUDIO:
        too_slow = (
            "LM Studio odpowiada zbyt wolno. Model może jeszcze się ładować – spróbuj za chwilę."
        )
    not_reachable = _NOT_REACHABLE if service == LM_STUDIO else _OPENAI_NOT_REACHABLE
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        print("%s: błąd HTTP %s: %s" % (service, e.code, e.read().decode("utf-8", "replace")[:200]))
        if key and e.code == 401:
            raise ChatError("Zły klucz %s. Sprawdź go w ustawieniach rodzica." % service)
        if key and e.code == 429:
            raise ChatError("Za dużo pytań naraz albo skończyły się środki na koncie %s." % service)
        if service == LM_STUDIO:
            raise ChatError(
                "LM Studio zwróciło błąd (%s). Sprawdź, czy model jest załadowany." % e.code
            )
        raise ChatError("%s zwróciło błąd (%s). Spróbuj za chwilę." % (service, e.code))
    except TimeoutError:
        raise ChatError(too_slow)
    except urllib.error.URLError as e:
        if isinstance(e.reason, (TimeoutError, socket.timeout)):
            raise ChatError(too_slow)
        print("%s: brak połączenia: %s" % (service, e.reason))
        raise ChatError(not_reachable)
    except (http.client.HTTPException, OSError) as e:
        print("%s: błąd połączenia: %s" % (service, e))
        raise ChatError(not_reachable)
    except ValueError:
        raise ChatError("%s odpowiedziało czymś, co nie jest JSON-em." % service)
    if not isinstance(data, dict):
        raise ChatError("%s odpowiedziało w nieoczekiwany sposób." % service)
    return data


_NOT_REACHABLE = (
    "Nie mogę połączyć się z LM Studio. Uruchom LM Studio, załaduj model i włącz serwer "
    "(zakładka Developer → Start Server)."
)

_OPENAI_NOT_REACHABLE = "Brak połączenia z internetem albo z usługą OpenAI."


def ask_local(system, messages, model, base_url):
    """Asks a local model in LM Studio. Returns a ChatResult."""
    return LMStudioProvider(base_url, model).ask(system, messages)


def ask_openai(system, messages, model, key):
    """Asks OpenAI's API. Returns a ChatResult."""
    return OpenAIProvider(key, model).ask(system, messages)


def check_openai(key, model):
    """Checks the OpenAI key and that the model is available (free – the model list only)."""
    if not key:
        raise ChatError("Brak klucza OpenAI.")
    data = _local_request(
        OPENAI_URL + "/models", timeout=KEY_CHECK_TIMEOUT_S, key=key, service=OPENAI
    )
    entries = data.get("data")
    names = (
        {m.get("id") for m in entries if isinstance(m, dict)}
        if isinstance(entries, list)
        else set()
    )
    if not model:
        return "Klucz OpenAI działa. Wpisz jeszcze nazwę modelu."
    if model not in names:
        raise ChatError("Klucz OpenAI działa, ale model %s nie jest dostępny." % model)
    return (
        "Klucz OpenAI działa, model %s jest dostępny. (Środki sprawdzisz na platform.openai.com.)"
        % model
    )


def check_local_model(base_url, model):
    """Checks that LM Studio responds and has a model to use."""
    data = _local_request(base_url.rstrip("/") + "/models", timeout=KEY_CHECK_TIMEOUT_S)
    entries = data.get("data")
    names = (
        [m["id"] for m in entries if isinstance(m, dict) and m.get("id")]
        if isinstance(entries, list)
        else []
    )
    if not names:
        raise ChatError(
            "LM Studio działa, ale nie ma żadnego modelu. Pobierz i załaduj model w LM Studio."
        )
    if model and model not in names:
        raise ChatError(
            "LM Studio działa, ale nie zna modelu %s. Dostępne: %s."
            % (model, ", ".join(names[:MAX_LISTED_MODELS]))
        )
    if model:
        return "LM Studio działa. Model: %s." % model
    return (
        "LM Studio działa. Nie wybrano modelu – użyje załadowanego w LM Studio (na liście: %s)."
        % ", ".join(names[:MAX_LISTED_MODELS])
    )


class OpenAICompatibleProvider:
    """One provider on the OpenAI chat API. Subclasses set what differs: service name, timeout, token parameter."""

    service = ""
    model_prefix = ""  # prefix of the model name stored in wiadomosci.model
    usage_keys = UsageKeys("", "")
    # error when the provider is not configured (None: nothing can be missing)
    missing_message: str | None = None
    timeout_s = LOCAL_TIMEOUT_S
    token_param = "max_tokens"
    temperature: float | None = None  # None: the API default (newer OpenAI models accept only that)

    def __init__(self, base_url, model, key=None):
        self.base_url = base_url
        self.model = model
        self.key = key

    def is_configured(self):
        return True

    def model_label(self, used=None):
        return self.model_prefix + (used or UNKNOWN_MODEL)

    def ask(self, system, messages):
        if not self.is_configured():
            raise ChatError(self.missing_message)
        body = {
            "messages": _local_messages(system, messages),
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "odpowiedz_kseni", "strict": True, "schema": REPLY_SCHEMA},
            },
            self.token_param: MAX_REPLY_TOKENS,
        }
        if self.temperature is not None:
            body["temperature"] = self.temperature
        if self.model:
            body["model"] = self.model
        data = _local_request(
            self.base_url.rstrip("/") + "/chat/completions",
            body,
            timeout=self.timeout_s,
            key=self.key,
            service=self.service,
        )
        try:
            choice = data["choices"][0]
            message = choice["message"]
            text = message.get("content") or ""
        except (KeyError, IndexError, TypeError, AttributeError):
            raise ChatError("%s nie zwróciło odpowiedzi." % self.service)
        used_model = str(data.get("model") or self.model or UNKNOWN_MODEL)
        if message.get("refusal"):
            return ChatResult(ksenia_reply(REFUSAL_TEXT, awaits_reply=True), model=used_model)
        reply = parse_local_text(text, truncated=choice.get("finish_reason") == "length")
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        return ChatResult(
            reply,
            usage.get("prompt_tokens") or 0,
            usage.get("completion_tokens") or 0,
            model=used_model,
        )


class LMStudioProvider(OpenAICompatibleProvider):
    service = LM_STUDIO
    model_prefix = LOCAL_MODEL_PREFIX
    usage_keys = UsageKeys(Usage.LOCAL_IN, Usage.LOCAL_OUT)
    temperature = 0.7

    def __init__(self, base_url, model=""):
        super().__init__(base_url, model)

    def check(self):
        return check_local_model(self.base_url, self.model)


class OpenAIProvider(OpenAICompatibleProvider):
    service = OPENAI
    model_prefix = OPENAI_MODEL_PREFIX
    usage_keys = UsageKeys(Usage.OPENAI_IN, Usage.OPENAI_OUT)
    missing_message = "Brak klucza OpenAI. Rodzic musi go wpisać w ustawieniach."
    timeout_s = OPENAI_TIMEOUT_S
    token_param = "max_completion_tokens"  # newer models take this one

    def __init__(self, key, model=""):
        super().__init__(OPENAI_URL, model, key)

    def is_configured(self):
        return bool(self.key)

    def check(self):
        return check_openai(self.key, self.model)
