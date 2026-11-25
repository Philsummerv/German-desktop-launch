"""SQLite log of exams, per-item results, theme progress and concept streaks."""
from __future__ import annotations

import json
import sqlite3
import time

from .config import DB_PATH, LAST_EXAM_PATH, READING_PATH


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH)
    c.executescript(
        """CREATE TABLE IF NOT EXISTS exams (
            id INTEGER PRIMARY KEY, ts REAL, theme TEXT, attempt INTEGER, source TEXT,
            correct INTEGER, total INTEGER, percent REAL, passed INTEGER);
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY, exam_id INTEGER, ts REAL, category TEXT, concept TEXT,
            prompt TEXT, answer TEXT, correct INTEGER);
        CREATE TABLE IF NOT EXISTS concepts (
            key TEXT PRIMARY KEY, concept TEXT, category TEXT, streak INTEGER, seen INTEGER,
            right INTEGER, last_ts REAL, last_wrong_ts REAL);
        CREATE TABLE IF NOT EXISTS sessions (id INTEGER PRIMARY KEY, ts REAL);
        CREATE TABLE IF NOT EXISTS marked_words (id INTEGER PRIMARY KEY, ts REAL, key TEXT, word TEXT, context TEXT);
        CREATE TABLE IF NOT EXISTS word_quizzes (id INTEGER PRIMARY KEY, ts REAL, correct REAL, total INTEGER);"""
    )
    return c


def concept_key(concept: str) -> str:
    return " ".join(concept.casefold().split())


def record_exam(exam, results, correct: int, total: int, passed: bool, update_concepts: bool,
                percent: float | None = None) -> None:
    """results: list of ItemResult. Concept streaks only move for reliably graded exams (online)."""
    now = time.time()
    with _conn() as c:
        cur = c.execute(
            "INSERT INTO exams (ts, theme, attempt, source, correct, total, percent, passed) VALUES (?,?,?,?,?,?,?,?)",
            (now, exam.theme, exam.attempt, exam.source, correct, total,
             100 * correct / max(1, total) if percent is None else percent, int(passed)),
        )
        exam_id = cur.lastrowid
        for r in results:
            c.execute(
                "INSERT INTO items (exam_id, ts, category, concept, prompt, answer, correct) VALUES (?,?,?,?,?,?,?)",
                (exam_id, now, r.category, r.item.concept, r.item.prompt, r.answer, r.score),
            )
            if not update_concepts or not r.item.concept.strip():
                continue
            key = concept_key(r.item.concept)
            row = c.execute("SELECT streak FROM concepts WHERE key=?", (key,)).fetchone()
            old = row[0] if row else 0
            # full marks extend the streak, half marks leave it where it is, a wrong answer resets it
            streak = old + 1 if r.correct else (old if r.score > 0 else 0)
            c.execute(
                """INSERT INTO concepts (key, concept, category, streak, seen, right, last_ts, last_wrong_ts)
                   VALUES (?,?,?,?,1,?,?,?)
                   ON CONFLICT(key) DO UPDATE SET streak=excluded.streak, seen=seen+1, right=right+excluded.right,
                     last_ts=excluded.last_ts, category=excluded.category,
                     last_wrong_ts=COALESCE(excluded.last_wrong_ts, last_wrong_ts)""",
                (key, r.item.concept.strip(), r.category, streak, int(r.correct), now, None if r.correct else now),
            )


def theme_passes(theme: str) -> int:
    """Passed exams on this theme. Offline (bank) exams don't count: the bank is small and graded loosely."""
    with _conn() as c:
        return c.execute(
            "SELECT COUNT(*) FROM exams WHERE theme=? AND passed=1 AND source='claude'", (theme,)
        ).fetchone()[0]


def current_theme(themes: list[str], needed: int) -> str:
    """First theme without enough passes. After the last one, start over with the least-practised theme."""
    counts = [(theme_passes(t), t) for t in themes]
    for n, t in counts:
        if n < needed:
            return t
    return min(counts)[1]


def themes_done(themes: list[str], needed: int) -> int:
    return sum(theme_passes(t) >= needed for t in themes)


def current_level(cfg: dict) -> str:
    """The CEFR level to write exams at: one notch harder for every finished theme.

    Default ladder (B1-B2, B2, B2-C1, C1), 2 themes per level: theme 1 = B1-B2, theme 2 = upper B1-B2,
    theme 3 = B2, theme 4 = upper B2, ... theme 8 and later = upper C1.
    """
    ladder = cfg.get("level_ladder") or ["B1-B2"]
    per = max(1, int(cfg.get("themes_per_level", 2)))
    step = themes_done(cfg["themes"], cfg["passes_per_theme"])
    i, rest = divmod(step, per)
    upper = " (the upper, harder end of this level)"
    if i >= len(ladder):
        return ladder[-1] + (upper if per > 1 else "")
    return ladder[i] + (upper if rest else "")


def open_concepts(category: str, streak_needed: int, limit: int = 6, rest_seconds: float = 0) -> list[str]:
    """Concepts seen but not yet answered correctly `streak_needed` times in a row.

    A concept rests for `rest_seconds` after it was last asked, so the same one doesn't come back in every exam;
    among the rested ones, the longest-unseen comes first so open concepts take turns."""
    with _conn() as c:
        rows = c.execute(
            "SELECT concept FROM concepts WHERE category=? AND streak<? AND COALESCE(last_ts, 0)<=? "
            "ORDER BY last_ts ASC LIMIT ?",
            (category, streak_needed, time.time() - rest_seconds, limit),
        ).fetchall()
    return [r[0] for r in rows]


def recent_concepts(category: str, since_seconds: float, limit: int = 30) -> list[str]:
    """Concepts asked in the last `since_seconds`, newest first."""
    with _conn() as c:
        rows = c.execute(
            "SELECT concept FROM concepts WHERE category=? AND last_ts>? ORDER BY last_ts DESC LIMIT ?",
            (category, time.time() - since_seconds, limit),
        ).fetchall()
    return [r[0] for r in rows]


def mastered_concepts(category: str, streak_needed: int, limit: int = 40) -> list[str]:
    with _conn() as c:
        rows = c.execute(
            "SELECT concept FROM concepts WHERE category=? AND streak>=? ORDER BY last_ts DESC LIMIT ?",
            (category, streak_needed, limit),
        ).fetchall()
    return [r[0] for r in rows]


def save_last_exam(exam, failed: bool, missed: dict[str, list[str]]) -> None:
    """Remember the session's last exam; if the session ended failed, the next one is a variation of it."""
    LAST_EXAM_PATH.write_text(
        json.dumps({"exam": exam.to_json(), "failed": failed, "missed": missed, "ts": time.time()}, ensure_ascii=False),
        encoding="utf-8",
    )


def load_last_exam() -> dict | None:
    try:
        return json.loads(LAST_EXAM_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def stats(streak_needed: int = 4) -> dict:
    with _conn() as c:
        total, passed = c.execute("SELECT COUNT(*), COALESCE(SUM(passed),0) FROM exams").fetchone()
        days = c.execute("SELECT DISTINCT date(ts, 'unixepoch', 'localtime') FROM exams").fetchall()
        mastered = c.execute("SELECT COUNT(*) FROM concepts WHERE streak>=?", (streak_needed,)).fetchone()[0]
    import datetime as dt

    streak, day = 0, dt.date.today()
    have = {d for (d,) in days}
    while day.isoformat() in have:
        streak += 1
        day -= dt.timedelta(days=1)
    return {"total": total, "passed": passed, "streak": streak, "mastered": mastered}


def mark_done() -> None:
    """A session ended normally (passed, or all tries used). Emergency unlocks don't count."""
    with _conn() as c:
        c.execute("INSERT INTO sessions (ts) VALUES (?)", (time.time(),))


def sessions_last_24h() -> int:
    with _conn() as c:
        return c.execute("SELECT COUNT(*) FROM sessions WHERE ts > ?", (time.time() - 86400,)).fetchone()[0]


DAY = 86400


def word_key(word: str) -> str:
    return " ".join(word.casefold().strip(" .,!?;:\"„“”'’()–-").split())


def mark_word(word: str, context: str = "") -> None:
    """The learner marked a word as unknown. One row per word per 24 hours."""
    key = word_key(word)
    if not key:
        return
    with _conn() as c:
        if c.execute("SELECT 1 FROM marked_words WHERE key=? AND ts>?", (key, time.time() - DAY)).fetchone():
            return
        c.execute("INSERT INTO marked_words (ts, key, word, context) VALUES (?,?,?,?)",
                  (time.time(), key, word.strip(" .,!?;:\"„“”'’()"), context[:300]))


def unmark_word(word: str) -> None:
    with _conn() as c:
        c.execute("DELETE FROM marked_words WHERE key=? AND ts>?", (word_key(word), time.time() - DAY))


def marked_words_24h() -> list[tuple[str, str]]:
    """[(word, context sentence)] marked in the last 24 hours, oldest first."""
    with _conn() as c:
        return c.execute("SELECT word, context FROM marked_words WHERE ts>? ORDER BY ts", (time.time() - DAY,)).fetchall()


def record_word_quiz(correct: float, total: int) -> None:
    with _conn() as c:
        c.execute("INSERT INTO word_quizzes (ts, correct, total) VALUES (?,?,?)", (time.time(), correct, total))


def word_quizzes_last_24h() -> int:
    with _conn() as c:
        return c.execute("SELECT COUNT(*) FROM word_quizzes WHERE ts > ?", (time.time() - DAY,)).fetchone()[0]


def last_reading() -> dict:
    """{"title", "text", "asked": [questions asked on it], "ts", "sessions"}, or {} if none yet."""
    try:
        return json.loads(READING_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def shared_reading(max_sessions: int, window: float = 86400) -> dict | None:
    """The reading text to reuse: first used less than `window` ago and in fewer than max_sessions sessions,
    or None (write a new text)."""
    d = last_reading()
    if not d.get("text") or time.time() - d.get("ts", 0) > window or d.get("sessions", 0) >= max_sessions:
        return None
    return d


def note_reading(exam) -> None:
    """After a try: remember its reading text and question. A first try counts as a new session on that text."""
    sec = exam.sections.get("reading")
    if sec is None or not sec.text:
        return
    d = last_reading()
    asked = [i.prompt for i in sec.items]
    if d.get("text") == sec.text:
        d["sessions"] = d.get("sessions", 0) + (1 if exam.attempt == 1 else 0)
        d["asked"] = d.get("asked", []) + [a for a in asked if a not in d.get("asked", [])]
    else:
        d = {"title": sec.title, "text": sec.text, "asked": asked, "ts": time.time(), "sessions": 1}
    READING_PATH.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
