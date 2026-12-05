"""The AI providers behind one interface: Claude, LM Studio and OpenAI. Chat code never branches on the provider."""

from typing import TYPE_CHECKING, Protocol

from constants import AiProvider, Usage
from ksenia import claude, openai_compat, settings
from ksenia.claude import ChatResult, UsageKeys

if TYPE_CHECKING:  # type only: the context sits above this module
    from ksenia.context import AppContext


class ChatProvider(Protocol):
    @property
    def usage_keys(self) -> UsageKeys: ...

    @property
    def missing_message(self) -> str | None:
        """The error shown when the provider is not configured (None: it is always configured)."""
        ...

    def is_configured(self) -> bool: ...

    def ask(self, system, messages) -> ChatResult: ...

    def banner(self) -> str | None:
        """The line printed at startup about this provider (None: nothing to say)."""
        ...

    def check(self) -> str:
        """Checks the connection / key; returns a message for the parent or raises ChatError."""
        ...

    def model_label(self, used=None) -> str:
        """The model name stored with a reply (wiadomosci.model); `used` is ChatResult.model."""
        ...


class ClaudeProvider:
    usage_keys = UsageKeys(
        Usage.CLAUDE_IN, Usage.CLAUDE_OUT, Usage.CLAUDE_CACHE_READ, Usage.CLAUDE_CACHE_WRITE
    )
    missing_message = "Brak klucza Anthropic. Rodzic musi go wpisać w ustawieniach."

    def __init__(self, key, model):
        self.key = key
        self.model = model

    def is_configured(self):
        return bool(self.key)

    def ask(self, system, messages):
        # called through the module so tests can replace claude.ask_claude
        return claude.ask_claude(system, messages, self.model, self.key)

    def banner(self):
        if self.is_configured():
            return None
        return "Brak klucza Anthropic – Ksenia tylko powtarza wpisane zdania."

    def check(self):
        return claude.check_anthropic_key(self.key, self.model)

    def model_label(self, used=None):
        return self.model


def _value(values, key):
    """A setting from `values`, or its default when empty (like settings.setting)."""
    return values.get(key) or settings.DEFAULTS[key]


def provider_for(values) -> ChatProvider:
    """The provider chosen in `values`, a settings dictionary (AppContext.provider passes the live one)."""
    choice = values.get("dostawca_ai")
    if choice == AiProvider.LM_STUDIO:
        return openai_compat.LMStudioProvider(
            _value(values, "lmstudio_adres"), str(values.get("lmstudio_model") or "")
        )
    if choice == AiProvider.OPENAI:
        return openai_compat.OpenAIProvider(
            values.get("openai_klucz") or "", _value(values, "openai_model")
        )
    return ClaudeProvider(values.get("anthropic_klucz") or "", _value(values, "model"))


def provider_to_check(ctx: "AppContext", data) -> ChatProvider:
    """The provider named in a "check the key" request, built from the values typed in the form (or the
    saved ones where the form holds a masked or empty key)."""
    name = data.get("provider")
    if name == AiProvider.OPENAI:
        key = str(data.get("key") or "").strip()
        if not key or settings.MASK_CHAR in key:
            key = ctx.settings.get("openai_klucz") or ""
        return openai_compat.OpenAIProvider(
            key, str(data.get("model") or ctx.settings.setting("openai_model")).strip()
        )
    if name == AiProvider.LM_STUDIO:
        url = openai_compat.local_url(data.get("url") or ctx.settings.setting("lmstudio_adres"))
        model = str(data.get("model") or "").strip()[: openai_compat.MAX_URL_LENGTH]
        return openai_compat.LMStudioProvider(url, model)
    key = str(data.get("key") or "").strip()
    if not key or key == settings.MASK:
        key = ctx.settings.get("anthropic_klucz") or ""
    return ClaudeProvider(key, str(data.get("model") or ctx.settings.setting("model")))
