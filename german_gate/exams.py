"""Deciding what the next exam is, building it (sections in parallel), and prefetching it to disk.

- Theme: the first theme in config["themes"] with fewer than passes_per_theme passed exams.
- If the last session ended failed (all tries used up), the next startup starts with a variation of that exam.
- Otherwise a new exam: concepts not yet right `concept_streak` times in a row come back, the rest is new.
- A retry inside a session is always a variation of the exam just failed.
"""
from __future__ import annotations

import json
import logging
import time
import zlib
from concurrent.futures import Future, ThreadPoolExecutor

from . import audio, bank, progress
from .config import NEXT_EXAM_PATH
from .models import CATEGORIES, SECTION_ITEMS, Exam, Section

log = logging.getLogger(__name__)


def voices_for(text: str, voices: list[str]) -> list[str]:
    """Deterministic voice per sentence, so pre-rendered audio and the screen use the same clip."""
    k = zlib.crc32(text.encode()) % len(voices)
    return voices[k:] + voices[:k]


def spoken(sec: Section) -> list[str]:
    return [i.prompt if i.kind == "translate" else i.heard_de for i in sec.items if i.kind in ("translate", "speak")]


def warm_audio(sec: Section, voices: list[str]) -> None:
    """TTS takes a few seconds per sentence; render to the disk cache before the screen needs it."""
    for text in spoken(sec):
        if not text:
            continue
        try:
            audio.synthesize_lines([("A", text)], voices_for(text, voices), shuffle=False)
        except Exception:
            log.warning("Audio warm-up failed", exc_info=True)
            return


def plan(cfg: dict) -> dict:
    theme = progress.current_theme(cfg["themes"], cfg["passes_per_theme"])
    last = progress.load_last_exam()
    if last and last.get("failed") and last["exam"]["theme"] == theme:
        return {"theme": theme, "previous": Exam.from_json(last["exam"]), "missed": last.get("missed", {}),
                "key": f"var|{theme}|{last.get('ts')}"}
    return {"theme": theme, "previous": None, "missed": {}, "key": f"new|{theme}|{last.get('ts') if last else 0}"}


class PendingExam:
    """Sections arrive one by one; get() blocks for a single section so the first screen opens early."""

    def __init__(self, theme: str, attempt: int, futures: dict[str, Future]):
        self.theme = theme
        self.attempt = attempt
        self.futures = futures

    @classmethod
    def ready(cls, exam: Exam) -> "PendingExam":
        futs = {}
        for c in CATEGORIES:
            f: Future = Future()
            f.set_result((exam.sections[c], exam.source))
            futs[c] = f
        return cls(exam.theme, exam.attempt, futs)

    def get(self, cat: str) -> Section:
        return self.futures[cat].result()[0]

    def exam(self) -> Exam:
        """Blocking. Source is 'claude' only if every section came from Claude."""
        parts = {c: f.result() for c, f in self.futures.items()}
        src = "claude" if all(s == "claude" for _, s in parts.values()) else "bank"
        return Exam(self.theme, self.attempt, src, {c: sec for c, (sec, _) in parts.items()})


class ExamBuilder:
    def __init__(self, cfg: dict, tutor):
        self.cfg = cfg
        self.tutor = tutor
        self.pool = ThreadPoolExecutor(max_workers=len(CATEGORIES))

    def _shared_reading(self, attempt: int, previous: Exam | None) -> dict | None:
        """The day's sessions share one reading text: a retry keeps its text, a new session reuses the window's text."""
        ps = previous.sections.get("reading") if previous is not None else None
        if attempt > 1 and ps is not None and ps.text:
            asked = [i.prompt for i in ps.items]
            last = progress.last_reading()
            if last.get("text") == ps.text:
                asked = last.get("asked", []) + [a for a in asked if a not in last.get("asked", [])]
            return {"title": ps.title, "text": ps.text, "asked": asked}
        return progress.shared_reading(self.cfg.get("sessions_per_day", 2))

    def _section(self, cat: str, theme: str, attempt: int, previous: Exam | None, missed: dict, bank_prev: Exam | None):
        streak = self.cfg["concept_streak"]
        sec, src = None, "bank"
        shared = self._shared_reading(attempt, previous) if cat == "reading" else None
        if self.tutor is not None:
            try:
                prev_sec = previous.sections.get(cat) if previous else None
                if prev_sec is not None and shared is None:
                    sec = self.tutor.generate_section(cat, theme, [], [], prev_sec, missed.get(cat))
                else:
                    rest = self.cfg.get("concept_rest_hours", 20) * 3600
                    focus = progress.open_concepts(cat, streak, limit=max(1, SECTION_ITEMS[cat] - 1), rest_seconds=rest)
                    avoid = progress.mastered_concepts(cat, streak)
                    recent = [c for c in progress.recent_concepts(cat, rest) if c not in focus]
                    sec = self.tutor.generate_section(cat, theme, focus, avoid, recent=recent, shared=shared)
                sec.items = sec.items[:SECTION_ITEMS[cat]]
                if shared:  # keep the text exactly as read before
                    sec.text, sec.title = shared["text"], shared.get("title") or sec.title
                src = "claude"
            except Exception:
                log.exception("Generating %s failed; using the offline bank", cat)
        if sec is None:
            sec = bank.sample_exam(theme, 1, bank_prev, shared).sections[cat]
        warm_audio(sec, self.cfg["voices"])
        return sec, src

    def start(self, theme: str, attempt: int, previous: Exam | None = None, missed: dict | None = None) -> PendingExam:
        if self.tutor is None:
            return PendingExam.ready(self._bank_exam(theme, attempt, previous, self._shared_reading(attempt, previous)))
        bank_prev = previous if previous is not None and previous.source == "bank" else None
        futs = {c: self.pool.submit(self._section, c, theme, attempt, previous, missed or {}, bank_prev) for c in CATEGORIES}
        return PendingExam(theme, attempt, futs)

    def _bank_exam(self, theme: str, attempt: int, previous: Exam | None, shared: dict | None = None) -> Exam:
        exam = bank.sample_exam(theme, attempt, previous, shared)
        for sec in exam.sections.values():
            warm_audio(sec, self.cfg["voices"])
        return exam

    def first(self) -> PendingExam:
        """The first exam of a session: the prefetched one if it still fits, else build it now."""
        p = plan(self.cfg)
        cached = take_prefetched(p["key"])
        if cached is not None and (self.tutor is not None or cached.source == "bank"):
            log.info("Using prefetched exam")
            return PendingExam.ready(cached)
        return self.start(p["theme"], 1, p["previous"], p["missed"])


def take_prefetched(key: str) -> Exam | None:
    try:
        d = json.loads(NEXT_EXAM_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    try:
        NEXT_EXAM_PATH.unlink()
    except OSError:
        pass
    if d.get("key") != key:
        return None
    try:
        return Exam.from_json(d["exam"])
    except Exception:
        log.exception("Bad prefetched exam")
        return None


def prefetch(cfg: dict, tutor) -> None:
    """Run in a separate process after a session: build the next startup's exam and its audio."""
    t0 = time.time()
    p = plan(cfg)
    exam = ExamBuilder(cfg, tutor).start(p["theme"], 1, p["previous"], p["missed"]).exam()
    if exam.source != "claude":
        log.info("Prefetch fell back to the bank; not saving")
        return
    NEXT_EXAM_PATH.write_text(json.dumps({"key": p["key"], "exam": exam.to_json()}, ensure_ascii=False), encoding="utf-8")
    log.info("Prefetched next exam (%s) in %.0fs", p["key"], time.time() - t0)
