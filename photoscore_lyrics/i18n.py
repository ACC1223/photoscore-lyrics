"""Desktop interface languages and the per-user language preference."""

import json
import os
from pathlib import Path

from .files import write_bytes
from .messages_en import ENGLISH


LANGUAGES = {"zh": "简体中文", "en": "English"}
DEFAULT_LANGUAGE = "zh"
_language = DEFAULT_LANGUAGE


def settings_path():
    if os.name == "nt":
        config = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        return config / "PhotoScore Lyrics" / "settings.json"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "photoscore-lyrics" / "settings.json"


def saved_language():
    try:
        settings = json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return DEFAULT_LANGUAGE
    language = settings.get("language") if isinstance(settings, dict) else None
    return language if isinstance(language, str) and language in LANGUAGES else DEFAULT_LANGUAGE


def startup_language(override=None):
    language = override or os.environ.get("PHOTOSCORE_LYRICS_LANGUAGE")
    return language if language in LANGUAGES else saved_language()


def save_language(language):
    if language not in LANGUAGES:
        raise ValueError(language)
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_bytes(path, (json.dumps({"language": language}) + "\n").encode("utf-8"))


def set_language(language):
    if language not in LANGUAGES:
        raise ValueError(language)
    global _language
    _language = language


def gettext(message, **values):
    if _language == "en":
        message = ENGLISH.get(message, message)
    return message.format(**values) if values else message
