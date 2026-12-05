"""Cloud voices: text-to-speech (Azure, ElevenLabs) with a recording cache, and speech-to-text (Azure)."""

import hashlib
import json
import os
import threading
import time
import urllib.request
from typing import TYPE_CHECKING
from xml.sax.saxutils import escape

from constants import Mime, Provider, Time, Usage, Wav
from utils import atomic_write

if TYPE_CHECKING:  # type only: the context sits above this module
    from ksenia.context import AppContext
    from ksenia.settings import Settings


# --- voice providers -------------------------------------------------------
class VoiceError(Exception):
    pass


LANGUAGE = "pl-PL"
SERVICE_TIMEOUT_S = 30
ELEVEN_TTS_TIMEOUT_S = 60  # synthesising long sentences takes longer
ELEVEN_LIST_TIMEOUT_S = 15
ELEVEN_LIST_TTL_S = 10 * Time.SECONDS_PER_MINUTE
ELEVEN_API = "https://api.elevenlabs.io/v1"
MAX_ERROR_BODY = 300  # how many characters of a service response we show in the message
NEUTRAL_VOICE = 1.0  # “natural” pitch and rate
VOICE_MIN, VOICE_MAX = 0.5, 2.0
AZURE_PITCH_PERCENT = 50  # percent of tone change per slider unit
AZURE_RATE_PERCENT = 100


def _clamp(value, low, high):
    return min(high, max(low, value))


def _http(req, timeout=SERVICE_TIMEOUT_S):
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:MAX_ERROR_BODY]
        if e.code in (401, 403):
            raise VoiceError(
                "Zły klucz lub brak dostępu (%s). Sprawdź klucz w ustawieniach." % e.code
            )
        raise VoiceError("Usługa głosu zwróciła błąd %s: %s" % (e.code, body))
    except urllib.error.URLError as e:
        raise VoiceError("Brak połączenia z usługą głosu: %s" % e.reason)


def _required_key(settings: "Settings", setting_name, missing_message):
    key = settings.values[setting_name]
    if not key:
        raise VoiceError(missing_message)
    return key


def _azure_request(settings: "Settings", service, path, data, key, headers):
    """POST request to the Azure speech service ("tts" or "stt") in the region from the settings."""
    return urllib.request.Request(
        "https://%s.%s.speech.microsoft.com/%s" % (settings.values["azure_region"], service, path),
        data=data,
        method="POST",
        headers={"Ocp-Apim-Subscription-Key": key, **headers},
    )


def _eleven_headers(key):
    return {"xi-api-key": key}


class VoiceListCache:
    """The ElevenLabs voice list of one app, fetched at most every ELEVEN_LIST_TTL_S."""

    def __init__(self):
        self.lock = threading.Lock()
        self.time = 0.0
        self.voices: list = []

    def expire(self):
        with self.lock:
            self.time = 0.0


class TtsProvider:
    """One text-to-speech service. Gets the settings it needs, not the whole app context."""

    name = ""
    changes_pitch = (
        True  # False: pitch and rate do not change the audio, so they stay out of the cache key
    )

    def __init__(self, settings: "Settings"):
        self.settings = settings

    def list_voices(self) -> list:
        raise NotImplementedError

    def synthesize(self, text, voice, pitch, rate) -> bytes:
        raise NotImplementedError


class AzureTts(TtsProvider):
    name = Provider.AZURE

    def list_voices(self):
        values = self.settings.values
        if not values["azure_klucz"]:
            return []
        voices = []
        for voice in values["azure_glosy"]:
            short = voice.replace(LANGUAGE + "-", "").replace("Neural", "")
            voices.append(
                {
                    "id": Provider.AZURE + Provider.SEPARATOR + voice,
                    "name": short + " (Azure)",
                    "pitch": True,
                }
            )
        return voices

    def synthesize(self, text, voice, pitch, rate):
        key = _required_key(self.settings, "azure_klucz", "Brak klucza Azure w ustawieniach.")
        # slider 1.0 = natural; 1.35 ≈ +18% higher
        pitch_percent = "%+d%%" % round((pitch - NEUTRAL_VOICE) * AZURE_PITCH_PERCENT)
        rate_percent = "%+d%%" % round((rate - NEUTRAL_VOICE) * AZURE_RATE_PERCENT)
        ssml = (
            "<speak version='1.0' xml:lang='%s'><voice name='%s'>"
            "<prosody pitch='%s' rate='%s'>%s</prosody></voice></speak>"
            % (LANGUAGE, escape(voice, {"'": "&apos;"}), pitch_percent, rate_percent, escape(text))
        )
        return _http(
            _azure_request(
                self.settings,
                "tts",
                "cognitiveservices/v1",
                ssml.encode("utf-8"),
                key,
                {
                    "Content-Type": Mime.SSML,
                    "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
                    "User-Agent": "KseniaSerwer",
                },
            )
        )


class ElevenTts(TtsProvider):
    name = Provider.ELEVEN
    changes_pitch = False

    def __init__(self, settings: "Settings", cache: VoiceListCache):
        super().__init__(settings)
        self.cache = cache

    def list_voices(self):
        key = self.settings.values["elevenlabs_klucz"]
        if not key:
            return []
        cache = self.cache
        # The lock only guards time and voices; the slow HTTP call runs outside it,
        # so expire() and cached reads never wait for ElevenLabs (a rare duplicate fetch is fine).
        with cache.lock:
            fresh = time.time() - cache.time <= ELEVEN_LIST_TTL_S
        if not fresh:
            try:
                req = urllib.request.Request(ELEVEN_API + "/voices", headers=_eleven_headers(key))
                data = json.loads(_http(req, timeout=ELEVEN_LIST_TIMEOUT_S))
                voices = [
                    {
                        "id": Provider.ELEVEN + Provider.SEPARATOR + v["voice_id"],
                        "name": v["name"] + " (ElevenLabs)",
                        "pitch": False,
                    }
                    for v in data.get("voices", [])
                ]
                with cache.lock:
                    cache.voices = voices
                    cache.time = time.time()
            except Exception as e:
                print("ElevenLabs – nie pobrano listy głosów:", e)
        with cache.lock:
            return list(cache.voices)

    def synthesize(self, text, voice, pitch, rate):
        key = _required_key(
            self.settings, "elevenlabs_klucz", "Brak klucza ElevenLabs w ustawieniach."
        )
        body = json.dumps(
            {"text": text, "model_id": self.settings.values["elevenlabs_model"]}
        ).encode("utf-8")
        req = urllib.request.Request(
            "%s/text-to-speech/%s?output_format=mp3_44100_128" % (ELEVEN_API, voice),
            data=body,
            method="POST",
            headers={
                **_eleven_headers(key),
                "Content-Type": Mime.JSON_NO_CHARSET,
                "Accept": Mime.MP3,
            },
        )
        return _http(req, timeout=ELEVEN_TTS_TIMEOUT_S)


def build_providers(settings: "Settings", cache: VoiceListCache) -> dict[str, TtsProvider]:
    """The TTS providers of one app by name, in the order their voices are listed."""
    providers = [AzureTts(settings), ElevenTts(settings, cache)]
    return {p.name: p for p in providers}


def azure_stt(ctx: "AppContext", wav):
    """Recognises speech in a WAV recording (PCM 16 kHz mono). Returns the recognised text ('' for silence)."""
    key = _required_key(
        ctx.settings,
        "azure_klucz",
        "Brak klucza Azure w ustawieniach – rozpoznawanie mowy przez serwer nie działa.",
    )
    req = _azure_request(
        ctx.settings,
        "stt",
        "speech/recognition/conversation/cognitiveservices/v1?language=%s&format=simple&profanity=masked"
        % LANGUAGE,
        wav,
        key,
        {
            "Content-Type": "audio/wav; codecs=audio/pcm; samplerate=%d" % Wav.SAMPLE_RATE_HZ,
            "Accept": Mime.JSON_NO_CHARSET,
        },
    )
    reply = json.loads(_http(req) or b"{}")
    status = reply.get("RecognitionStatus")
    if status == "Success":
        return (reply.get("DisplayText") or "").strip()
    if status in ("NoMatch", "InitialSilenceTimeout", "BabbleTimeout"):
        return ""
    raise VoiceError("Azure nie rozpoznał mowy (%s)." % status)


def wav_duration(wav):
    """Length of a 16 kHz 16 bit mono WAV recording in seconds (for the usage counter)."""
    return max(0, len(wav) - Wav.HEADER_B) / float(Wav.BYTES_PER_SECOND)


def list_voices(ctx: "AppContext"):
    voices = []
    for provider in ctx.tts_providers.values():
        voices.extend(provider.list_voices())
    return voices


def speak(ctx: "AppContext", text, voice, pitch=NEUTRAL_VOICE, rate=NEUTRAL_VOICE):
    """The /api/tts request: pitch and rate are clamped, the result is logged in the history.
    Returns (mp3, from_cache)."""
    pitch = _clamp(float(pitch), VOICE_MIN, VOICE_MAX)
    rate = _clamp(float(rate), VOICE_MIN, VOICE_MAX)
    audio, from_cache = synthesize(ctx, text, voice, pitch, rate)
    ctx.database.save_history(text, voice, from_cache)
    return audio, from_cache


def transcribe(ctx: "AppContext", wav):
    """Azure speech recognition of a recording, counted in the usage report."""
    text = azure_stt(ctx, wav)
    ctx.database.usage_add(Usage.STT_AZURE_S, round(wav_duration(wav)))
    return text


def is_wav(data):
    return data[:4] == b"RIFF" and data[8:12] == b"WAVE"


def clear_cache(ctx: "AppContext"):
    """Deletes the cached recordings. Returns how many were removed."""
    n = 0
    for f in os.listdir(ctx.paths.cache_dir):
        try:
            os.remove(os.path.join(ctx.paths.cache_dir, f))
            n += 1
        except OSError:
            pass
    return n


def synthesize(ctx: "AppContext", text, voice, pitch, rate):
    """Returns (mp3, from_cache)."""
    if Provider.SEPARATOR not in voice:
        raise VoiceError("Nieznany głos.")
    provider_name, name = voice.split(Provider.SEPARATOR, 1)
    provider = ctx.tts_providers.get(provider_name)
    if provider is None:
        raise VoiceError("Nieznany dostawca głosu.")
    if not provider.changes_pitch:  # e.g. ElevenLabs does not change pitch – do not split the cache
        pitch = rate = NEUTRAL_VOICE
    key = hashlib.sha256(
        json.dumps([text, voice, round(pitch, 2), round(rate, 2)]).encode("utf-8")
    ).hexdigest()
    path = os.path.join(ctx.paths.cache_dir, key + ".mp3")
    if os.path.exists(path):
        with open(path, "rb") as f:
            return f.read(), True
    audio = provider.synthesize(text, name, pitch, rate)
    if not audio:
        raise VoiceError("Usługa zwróciła puste nagranie.")
    ctx.database.usage_add(
        Usage.TTS_PREFIX + provider_name, len(text)
    )  # count only what really went to the service
    with atomic_write(path) as f:
        f.write(audio)
    return audio, False
