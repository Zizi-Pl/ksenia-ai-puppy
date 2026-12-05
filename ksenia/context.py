"""AppContext: everything one running Ksenia owns (folders, settings, database, logins, tablet, certificate, voice cache).

There is no module-level state in the package: `AppContext.create()` is called by `app.main()` and by
every test, and the context is handed to the servers (`server.ctx`), the tray and the services.
Two contexts (two data folders) can live in one process.
"""

import os

from ksenia import providers
from ksenia.auth import Auth
from ksenia.database import Database
from ksenia.network import Connection, TabletTracker
from ksenia.paths import Paths
from ksenia.providers import ChatProvider
from ksenia.settings import Settings
from ksenia.voice import TtsProvider, VoiceListCache, build_providers


class AppContext:
    def __init__(self, paths: Paths, settings: Settings, database: Database):
        self.paths = paths
        self.settings = settings
        self.database = database
        self.auth = Auth()
        self.tablet = TabletTracker()
        self.connection = Connection()
        self.voice_cache = VoiceListCache()
        # Providers capture this Settings object and rely on replace() mutating it in place,
        # so nothing may assign ctx.settings.
        self.tts_providers: dict[str, TtsProvider] = build_providers(settings, self.voice_cache)
        self.last_error: dict = {
            "time": None,
            "text": "",
        }  # for the parent: the real reason behind „coś mi nie wyszło”

    @classmethod
    def create(cls, data_dir: str | None = None) -> "AppContext":
        """Chooses the data folder, creates it and loads the settings.

        Without an argument: KSENIA_DANE, else dane/ next to the program.
        """
        paths = Paths.for_data_dir(data_dir)
        os.makedirs(paths.cache_dir, exist_ok=True)
        return cls(paths, Settings.load(paths), Database(paths.db_file))

    def provider(self, values: dict | None = None) -> ChatProvider:
        """The AI provider chosen in the settings (`values`: other settings, e.g. a form not saved yet)."""
        return providers.provider_for(self.settings.values if values is None else values)
