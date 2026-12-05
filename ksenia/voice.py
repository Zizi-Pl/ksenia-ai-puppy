"""Cloud voices: text-to-speech (Azure, ElevenLabs) with a recording cache, and speech-to-text (Azure)."""

import hashlib
import json
import os
import time
import urllib.request
from typing import Any
from xml.sax.saxutils import escape

from constants import Mime, Provider, Time, Usage, Wav
from ksenia import database, paths, settings
from utils import atomic_write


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


def _required_key(setting_name, missing_message):
    key = settings.SETTINGS[setting_name]
    if not key:
        raise VoiceError(missing_message)
    return key


def _azure_request(service, path, data, key, headers):
    """POST request to the Azure speech service ("tts" or "stt") in the region from the settings."""
    return urllib.request.Request(
        "https://%s.%s.speech.microsoft.com/%s"
        % (settings.SETTINGS["azure_region"], service, path),
        data=data,
        method="POST",
        headers={"Ocp-Apim-Subscription-Key": key, **headers},
    )


def _eleven_headers(key):
    return {"xi-api-key": key}


def azure_tts(text, voice, pitch, rate):
    key = _required_key("azure_klucz", "Brak klucza Azure w ustawieniach.")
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


def eleven_tts(text, voice, pitch, rate):
    key = _required_key("elevenlabs_klucz", "Brak klucza ElevenLabs w ustawieniach.")
    body = json.dumps({"text": text, "model_id": settings.SETTINGS["elevenlabs_model"]}).encode(
        "utf-8"
    )
    req = urllib.request.Request(
        "%s/text-to-speech/%s?output_format=mp3_44100_128" % (ELEVEN_API, voice),
        data=body,
        method="POST",
        headers={**_eleven_headers(key), "Content-Type": Mime.JSON_NO_CHARSET, "Accept": Mime.MP3},
    )
    return _http(req, timeout=ELEVEN_TTS_TIMEOUT_S)


PROVIDERS = {Provider.AZURE: azure_tts, Provider.ELEVEN: eleven_tts}


def azure_stt(wav):
    """Recognises speech in a WAV recording (PCM 16 kHz mono). Returns the recognised text ('' for silence)."""
    key = _required_key(
        "azure_klucz",
        "Brak klucza Azure w ustawieniach – rozpoznawanie mowy przez serwer nie działa.",
    )
    req = _azure_request(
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


_eleven_cache: dict[str, Any] = {"time": 0, "voices": []}


def list_voices():
    voices = []
    if settings.SETTINGS["azure_klucz"]:
        for voice in settings.SETTINGS["azure_glosy"]:
            name = voice.replace(LANGUAGE + "-", "").replace("Neural", "")
            voices.append(
                {
                    "id": Provider.AZURE + Provider.SEPARATOR + voice,
                    "name": name + " (Azure)",
                    "pitch": True,
                }
            )
    if settings.SETTINGS["elevenlabs_klucz"]:
        if time.time() - _eleven_cache["time"] > ELEVEN_LIST_TTL_S:
            try:
                req = urllib.request.Request(
                    ELEVEN_API + "/voices",
                    headers=_eleven_headers(settings.SETTINGS["elevenlabs_klucz"]),
                )
                data = json.loads(_http(req, timeout=ELEVEN_LIST_TIMEOUT_S))
                _eleven_cache["voices"] = [
                    {
                        "id": Provider.ELEVEN + Provider.SEPARATOR + v["voice_id"],
                        "name": v["name"] + " (ElevenLabs)",
                        "pitch": False,
                    }
                    for v in data.get("voices", [])
                ]
                _eleven_cache["time"] = time.time()
            except Exception as e:
                print("ElevenLabs – nie pobrano listy głosów:", e)
        voices.extend(_eleven_cache["voices"])
    return voices


def synthesize(text, voice, pitch, rate):
    """Returns (mp3, from_cache)."""
    if Provider.SEPARATOR not in voice:
        raise VoiceError("Nieznany głos.")
    provider, name = voice.split(Provider.SEPARATOR, 1)
    if provider not in PROVIDERS:
        raise VoiceError("Nieznany dostawca głosu.")
    if provider == Provider.ELEVEN:  # ElevenLabs does not change pitch – do not split the cache
        pitch = rate = NEUTRAL_VOICE
    key = hashlib.sha256(
        json.dumps([text, voice, round(pitch, 2), round(rate, 2)]).encode("utf-8")
    ).hexdigest()
    path = os.path.join(paths.required(paths.CACHE_DIR), key + ".mp3")
    if os.path.exists(path):
        with open(path, "rb") as f:
            return f.read(), True
    audio = PROVIDERS[provider](text, name, pitch, rate)
    if not audio:
        raise VoiceError("Usługa zwróciła puste nagranie.")
    database.add_usage(
        Usage.TTS_PREFIX + provider, len(text)
    )  # count only what really went to the service
    with atomic_write(path) as f:
        f.write(audio)
    return audio, False
