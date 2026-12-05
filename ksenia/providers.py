"""The AI providers behind one interface: Claude, LM Studio and OpenAI. Chat code never branches on the provider."""

from typing import Protocol

from constants import AiProvider, Usage
from ksenia import claude, openai_compat, settings
from ksenia.claude import ChatResult, UsageKeys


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


def provider_for(values=None) -> ChatProvider:
    """The provider chosen in the settings (`values`: a settings dictionary, default the current settings)."""
    values = settings.SETTINGS if values is None else values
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
