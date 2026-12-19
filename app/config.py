"""Settings and paths for the YouTube AI Agent."""
import json
import os
import threading
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
JOBS_DIR = DATA_DIR / "jobs"
TOKENS_DIR = DATA_DIR / "tokens"
ASSETS_DIR = BASE_DIR / "assets"
FONTS_DIR = ASSETS_DIR / "fonts"
SETTINGS_FILE = DATA_DIR / "settings.json"

load_dotenv(BASE_DIR / ".env")

for _d in (DATA_DIR, JOBS_DIR, TOKENS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

DEFAULTS = {
    "niche": "मोटिवेशन और सफलता की कहानियाँ",
    "language": "hindi",
    "voice": "hi-IN-SwaraNeural",
    "format": "short",
    "scene_count": 5,
    "privacy": "public",
    "category_id": "22",
    "made_for_kids": False,
    "yt_client_id": "",
    "yt_client_secret": "",
    "auto_mode": True,
    "auto_upload": True,
    "posts_per_day": 3,
    "topic_queue": "",
}

_lock = threading.Lock()


def get_settings() -> dict:
    with _lock:
        data = dict(DEFAULTS)
        if SETTINGS_FILE.exists():
            try:
                data.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
            except Exception:
                pass
        return data


def save_settings(update: dict) -> dict:
    with _lock:
        data = dict(DEFAULTS)
        if SETTINGS_FILE.exists():
            try:
                data.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
            except Exception:
                pass
        for k, v in update.items():
            if k in DEFAULTS and v is not None:
                data[k] = v
        SETTINGS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return data


def yt_credentials() -> tuple[str, str]:
    """Client ID and secret: env vars win, then settings.json."""
    s = get_settings()
    cid = (os.environ.get("YOUTUBE_CLIENT_ID") or s.get("yt_client_id") or "").strip()
    secret = (os.environ.get("YOUTUBE_CLIENT_SECRET") or s.get("yt_client_secret") or "").strip()
    return cid, secret
