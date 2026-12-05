"""LM Studio and OpenAI (both speak the OpenAI chat API): the call, cleaning the reply and the connection check."""

import http.client
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

from ksenia.claude import (
    KEY_CHECK_TIMEOUT_S,
    MAX_REPLY_TOKENS,
    REPLY_SCHEMA,
    ChatError,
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
        too_slow = "LM Studio odpowiada zbyt wolno. Model może jeszcze się ładować – spróbuj za chwilę."
    not_reachable = _NOT_REACHABLE if service == LM_STUDIO else _OPENAI_NOT_REACHABLE
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        print("%s: błąd HTTP %s: %s" % (service, e.code, e.read().decode("utf-8", "replace")[:200]))
        if key and e.code == 401:
            raise ChatError("Zły klucz %s. Sprawdź go w ustawieniach rodzica." % service)
        if key and e.code == 429:
            raise ChatError(
                "Za dużo pytań naraz albo skończyły się środki na koncie %s." % service
            )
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
    """Asks a local model in LM Studio.

    Returns (reply_dict, tokens_in, tokens_out, cache, model_name); the first three are like ask_claude.
    Tests replace this function – LM Studio is not needed.
    """
    return _ask_openai_compatible(system, messages, model, base_url, key=None, service=LM_STUDIO)


def ask_openai(system, messages, model, key):
    """Asks OpenAI's API. Returns the same tuple as ask_local.

    Tests replace this function – no real key is needed.
    """
    if not key:
        raise ChatError("Brak klucza OpenAI. Rodzic musi go wpisać w ustawieniach.")
    return _ask_openai_compatible(system, messages, model, OPENAI_URL, key=key, service=OPENAI)


def _ask_openai_compatible(system, messages, model, base_url, key, service):
    body = {
        "messages": _local_messages(system, messages),
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "odpowiedz_kseni", "strict": True, "schema": REPLY_SCHEMA},
        },
    }
    if key:
        # OpenAI: newer models take max_completion_tokens and only the default temperature
        body["max_completion_tokens"] = MAX_REPLY_TOKENS
    else:
        body["max_tokens"] = MAX_REPLY_TOKENS
        body["temperature"] = 0.7
    if model:
        body["model"] = model
    data = _local_request(
        base_url.rstrip("/") + "/chat/completions",
        body,
        timeout=OPENAI_TIMEOUT_S if key else LOCAL_TIMEOUT_S,
        key=key,
        service=service,
    )
    try:
        choice = data["choices"][0]
        message = choice["message"]
        text = message.get("content") or ""
    except (KeyError, IndexError, TypeError, AttributeError):
        raise ChatError("%s nie zwróciło odpowiedzi." % service)
    cache = {"write": 0, "read": 0}
    if message.get("refusal"):
        reply = ksenia_reply(REFUSAL_TEXT, awaits_reply=True)
        return reply, 0, 0, cache, str(data.get("model") or model or UNKNOWN_MODEL)
    reply = parse_local_text(text, truncated=choice.get("finish_reason") == "length")
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    used_model = str(data.get("model") or model or UNKNOWN_MODEL)
    return (
        reply,
        usage.get("prompt_tokens") or 0,
        usage.get("completion_tokens") or 0,
        cache,
        used_model,
    )


def check_openai(key, model):
    """Checks the OpenAI key and that the model is available (free – the model list only)."""
    if not key:
        raise ChatError("Brak klucza OpenAI.")
    data = _local_request(
        OPENAI_URL + "/models", timeout=KEY_CHECK_TIMEOUT_S, key=key, service=OPENAI
    )
    entries = data.get("data")
    names = {m.get("id") for m in entries if isinstance(m, dict)} if isinstance(entries, list) else set()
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
