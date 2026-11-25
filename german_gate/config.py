"""Paths, user config, and secret storage."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
BANK_AUDIO_DIR = DATA_DIR / "bank_audio"
MODEL_DIR = DATA_DIR / "whisper"
CONFIG_PATH = DATA_DIR / "config.json"
DB_PATH = DATA_DIR / "progress.db"
LOCK_PATH = DATA_DIR / "running.lock"
LAST_EXAM_PATH = DATA_DIR / "last_exam.json"  # the most recent exam + whether the session ended failed
READING_PATH = DATA_DIR / "reading.json"  # the reading text shared by the sessions of one 24h window
NEXT_EXAM_PATH = DATA_DIR / "next_exam.json"  # generated after a session so the next startup is instant
LOG_PATH = DATA_DIR / "gate.log"

KEYRING_SERVICE = "GermanGate"
KEYRING_USER = "anthropic_api_key"

DEFAULTS = {
    # claude-sonnet-5-5: good questions and grading at half Opus's price.
    # claude-opus-5-5 is the strongest; claude-haiku-5-5 is ~20x cheaper than Sonnet but weaker.
    "model": "claude-sonnet-5-5",
    # Difficulty rises as themes are finished: every `themes_per_level` finished themes moves one step up the
    # ladder, and the theme in between asks for the upper end of the current step. Past the end it stays at the top.
    "level_ladder": ["B1-B2", "B2", "B2-C1", "C1"],
    "themes_per_level": 2,
    # Themes in order, generic first. A theme stays until it has `passes_per_theme` passed exams.
    "themes": [
        "Alltag: Tagesablauf, Zuhause, Wetter und Pläne",
        "Freunde, Freizeit und Verabredungen",
        "Einkaufen, Essen und Restaurant",
        "Unterwegs: Verkehr, Wege und Termine",
        "Arbeit und Büro",
        "Reisen und Unterkunft",
        "Gesundheit und Arztbesuch",
        "Wohnen, Nachbarn und Behörden",
        "Gefühle, Meinungen und Diskussionen",
        "Nachrichten, Medien und Gesellschaft",
    ],
    "pass_percent": 66.6,  # overall score needed to pass an exam (4 of 6 points = 66.7%)
    "hint_penalty": 4,  # percentage points taken off the final score per hint used
    "max_tries": 1,  # tries per session before the gate lets you in anyway
    "passes_per_theme": 6,  # passed exams (accumulated, not in a row) before moving to the next theme
    "concept_streak": 4,  # correct answers in a row before a concept stops being repeated
    # A concept that's still being repeated waits this long after it was asked before it comes back, and new
    # concepts avoid anything asked within it, so exams don't keep asking the same things.
    "concept_rest_hours": 20,
    "whisper_model": "small",
    # At most this many finished sessions in any 24 hours; sign-in/unlock/wake after that don't show the gate.
    "sessions_per_day": 2,
    # After the day's sessions are used up, sign-in/unlock shows a short quiz on the words you marked (click a word
    # in any German text to mark it). At most this many word quizzes in 24 hours; 0 turns them off.
    "word_quizzes_per_day": 2,
    "word_quiz_max_words": 12,
    "offline_wait_seconds": 60,
    "voices": ["de-DE-KatjaNeural", "de-DE-ConradNeural", "de-DE-AmalaNeural", "de-DE-KillianNeural"],
    "passphrase_salt": "",
    "passphrase_hash": "",
}

for d in (DATA_DIR, CACHE_DIR, BANK_AUDIO_DIR, MODEL_DIR):
    d.mkdir(parents=True, exist_ok=True)


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            pass
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def _hash(passphrase: str, salt_hex: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", passphrase.encode(), bytes.fromhex(salt_hex), 200_000).hex()


def set_passphrase(cfg: dict, passphrase: str) -> None:
    salt = secrets.token_hex(16)
    cfg["passphrase_salt"] = salt
    cfg["passphrase_hash"] = _hash(passphrase, salt)


def check_passphrase(cfg: dict, passphrase: str) -> bool:
    if not cfg.get("passphrase_hash"):
        return False
    return hmac.compare_digest(_hash(passphrase, cfg["passphrase_salt"]), cfg["passphrase_hash"])


def get_api_key() -> str | None:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return os.environ["ANTHROPIC_API_KEY"]
    try:
        import keyring

        return keyring.get_password(KEYRING_SERVICE, KEYRING_USER)
    except Exception:
        return None


def set_api_key(key: str) -> None:
    import keyring

    keyring.set_password(KEYRING_SERVICE, KEYRING_USER, key)
