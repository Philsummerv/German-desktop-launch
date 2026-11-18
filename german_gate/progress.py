"""SQLite log of attempts, used to feed weak points back into new questions."""
from __future__ import annotations

import json
import sqlite3
import time
from collections import Counter

from .config import DB_PATH, LAST_DONE_PATH


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH)
    c.execute(
        """CREATE TABLE IF NOT EXISTS attempts (
            id INTEGER PRIMARY KEY, ts REAL, category TEXT, source TEXT, topic TEXT,
            passed INTEGER, score INTEGER, mistakes TEXT, answer TEXT)"""
    )
    return c


def record(category: str, source: str, topic: str, passed: bool, score: int, mistakes: list[str], answer: str):
    with _conn() as c:
        c.execute(
            "INSERT INTO attempts (ts, category, source, topic, passed, score, mistakes, answer) VALUES (?,?,?,?,?,?,?,?)",
            (time.time(), category, source, topic, int(passed), score, json.dumps(mistakes, ensure_ascii=False), answer),
        )


def weak_points(limit: int = 6) -> list[str]:
    """Most frequent mistake tags from the last 30 attempts."""
    with _conn() as c:
        rows = c.execute("SELECT mistakes FROM attempts ORDER BY ts DESC LIMIT 30").fetchall()
    counts: Counter[str] = Counter()
    for (m,) in rows:
        try:
            counts.update(json.loads(m or "[]"))
        except json.JSONDecodeError:
            pass
    return [tag for tag, _ in counts.most_common(limit)]


def recent_topics(limit: int = 12) -> list[str]:
    with _conn() as c:
        rows = c.execute("SELECT topic FROM attempts ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
    return [t for (t,) in rows if t]


def stats() -> dict:
    with _conn() as c:
        total, passed = c.execute("SELECT COUNT(*), COALESCE(SUM(passed),0) FROM attempts").fetchone()
        days = c.execute(
            "SELECT DISTINCT date(ts, 'unixepoch', 'localtime') FROM attempts WHERE passed=1 ORDER BY 1 DESC"
        ).fetchall()
    # streak of consecutive days with at least one pass, ending today
    import datetime as dt

    streak, day = 0, dt.date.today()
    have = {d for (d,) in days}
    while day.isoformat() in have:
        streak += 1
        day -= dt.timedelta(days=1)
    return {"total": total, "passed": passed, "streak": streak}


def mark_done() -> None:
    LAST_DONE_PATH.write_text(str(time.time()))


def minutes_since_done() -> float:
    try:
        return (time.time() - float(LAST_DONE_PATH.read_text())) / 60
    except (OSError, ValueError):
        return float("inf")
