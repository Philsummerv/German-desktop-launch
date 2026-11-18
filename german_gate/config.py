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
LAST_DONE_PATH = DATA_DIR / "last_done.txt"
LOG_PATH = DATA_DIR / "gate.log"

KEYRING_SERVICE = "GermanGate"
KEYRING_USER = "anthropic_api_key"

DEFAULTS = {
    # claude-opus-5-5 gives the best grading; claude-haiku-5-5 is ~40x cheaper.
    "model": "claude-opus-5-5",
    "level": "B1-B2",
    "topics": ["Alltag (everyday life)", "Reisen & Kultur (travel & culture)", "Arbeit & Studium (work & study)"],
    "whisper_model": "small",
    # Minutes after finishing a session during which unlock/wake will not trigger again.
    "cooldown_minutes": 15,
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
