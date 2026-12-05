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

    def check(self):
        return claude.check_anthropic_key(self.key, self.model)

    def model_label(self, used=None):
        return self.model


def provider_for() -> ChatProvider:
    """The provider chosen in the settings."""
    choice = settings.SETTINGS.get("dostawca_ai")
    if choice == AiProvider.LM_STUDIO:
        return openai_compat.LMStudioProvider(
            settings.setting("lmstudio_adres"), str(settings.SETTINGS.get("lmstudio_model") or "")
        )
    if choice == AiProvider.OPENAI:
        return openai_compat.OpenAIProvider(
            settings.SETTINGS.get("openai_klucz") or "", settings.setting("openai_model")
        )
    return ClaudeProvider(settings.SETTINGS.get("anthropic_klucz") or "", settings.setting("model"))
