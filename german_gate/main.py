"""Entry point.  pythonw run_gate.pyw [--trigger logon|wake|manual] [--dev]"""
from __future__ import annotations

import argparse
import logging
import os
import sys

from .config import LOG_PATH, load_config


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--trigger", default="manual", choices=["logon", "wake", "manual"])
    ap.add_argument("--dev", action="store_true", help="windowed, no keyboard lock (for testing)")
    args = ap.parse_args(argv)

    logging.basicConfig(
        filename=LOG_PATH, level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", encoding="utf-8"
    )
    log = logging.getLogger("gate")
    log.info("Start trigger=%s dev=%s", args.trigger, args.dev)
    # Whisper model is downloaded by setup; don't let Hugging Face phone home on every boot.
    os.environ.setdefault("HF_HUB_OFFLINE", "1")

    from . import lockdown, progress

    lockdown.restore_task_manager()  # recover from a previous crash, if any
    if not lockdown.acquire_single_instance():
        log.info("Already running")
        return 0

    cfg = load_config()
    if not args.dev and not cfg.get("passphrase_hash"):
        log.error("No emergency passphrase configured - refusing to hard-lock. Run setup_gate.py.")
        return 1
    if args.trigger == "wake" and progress.minutes_since_done() < cfg.get("cooldown_minutes", 15):
        log.info("Within cooldown, skipping")
        return 0

    lockdown.set_dpi_aware()

    from .claude_client import ClaudeTutor
    from .stt import Transcriber
    from .ui import GateApp

    app = GateApp(cfg, dev=args.dev)
    app.start(
        tutor_factory=lambda: ClaudeTutor(cfg["model"], cfg["level"], cfg["topics"]),
        transcriber_factory=lambda: Transcriber(cfg["whisper_model"]),
    )
    try:
        app.run()
    finally:
        lockdown.restore_task_manager()
    return 0


if __name__ == "__main__":
    sys.exit(main())
