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
    ap.add_argument("--prefetch", action="store_true", help="build the next startup's exam in the background")
    ap.add_argument("--word-quiz", action="store_true", help="show the marked-words quiz now (for testing)")
    args = ap.parse_args(argv)

    logging.basicConfig(
        filename=LOG_PATH, level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", encoding="utf-8"
    )
    log = logging.getLogger("gate")
    log.info("Start trigger=%s dev=%s", args.trigger, args.dev)
    # Whisper model is downloaded by setup; don't let Hugging Face phone home on every boot.
    os.environ.setdefault("HF_HUB_OFFLINE", "1")

    if args.prefetch:
        from . import exams, progress
        from .claude_client import ClaudeTutor

        cfg = load_config()
        try:
            tutor = ClaudeTutor(cfg["model"], progress.current_level(cfg))
            tutor.ping()
            exams.prefetch(cfg, tutor)
        except Exception:
            log.exception("Prefetch failed")
        return 0

    from . import lockdown, progress

    lockdown.restore_task_manager()  # recover from a previous crash, if any
    if not lockdown.acquire_single_instance():
        log.info("Already running")
        return 0

    cfg = load_config()
    if not args.dev and not cfg.get("passphrase_hash"):
        log.error("No emergency passphrase configured - refusing to hard-lock. Run setup_gate.py.")
        return 1
    limit = cfg.get("sessions_per_day", 2)
    quiz = args.word_quiz
    if args.trigger != "manual" and progress.sessions_last_24h() >= limit:
        # The day's exams are done. If words were marked in the last 24 hours, a short word quiz instead
        # (at most word_quizzes_per_day of them); otherwise sign in normally.
        q_limit = cfg.get("word_quizzes_per_day", 2)
        if q_limit and progress.marked_words_24h() and progress.word_quizzes_last_24h() < q_limit:
            quiz = True
        else:
            log.info("Already %d sessions in the last 24 hours, skipping", limit)
            return 0

    lockdown.set_dpi_aware()

    from .claude_client import ClaudeTutor
    from .ui import GateApp

    tutor_factory = lambda: ClaudeTutor(cfg["model"], progress.current_level(cfg))  # noqa: E731
    app = GateApp(cfg, dev=args.dev)
    if quiz:
        words = progress.marked_words_24h()[-cfg.get("word_quiz_max_words", 12):]
        if not words:
            log.info("Word quiz requested but no words are marked")
            app.quit()
        log.info("Word quiz on %d words", len(words))
        app.start_word_quiz(tutor_factory, words, progress.word_quizzes_last_24h() + 1, cfg.get("word_quizzes_per_day", 2))
    else:
        from .stt import Transcriber

        app.start(tutor_factory=tutor_factory, transcriber_factory=lambda: Transcriber(cfg["whisper_model"]))
    try:
        app.run()
    finally:
        lockdown.restore_task_manager()
    return 0


if __name__ == "__main__":
    sys.exit(main())
