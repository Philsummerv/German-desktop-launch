"""Offline fallback: a small built-in question bank with simple rule-based grading."""
from __future__ import annotations

import json
import random
import re
from pathlib import Path

from .models import TASK_MODELS, Category, Grade

BANK_PATH = Path(__file__).with_name("bank.json")

# Very common German function words; used to check an answer is actually German.
GERMAN_WORDS = set(
    "der die das den dem des ein eine einen einem einer und oder aber weil dass wenn ich du er sie es wir ihr "
    "mich mir dich dir sich uns euch ist bin bist sind war hat habe hast haben wird werden kann können möchte "
    "nicht kein keine auch noch schon sehr mit von zu zum zur für auf in im an am bei nach aus über um wie was "
    "warum wo dann denn also mein meine dein deine sein seine ihr ihre unser es gibt man gern gerne hier da".split()
)


def load_bank() -> dict:
    return json.loads(BANK_PATH.read_text(encoding="utf-8"))


def pick(category: Category, exclude: set[str] | None = None):
    items = load_bank()[category]
    exclude = exclude or set()
    choices = [i for i in items if _key(i) not in exclude] or items
    return TASK_MODELS[category].model_validate(random.choice(choices))


def _key(item: dict) -> str:
    return item.get("title") or item.get("situation") or item.get("prompt_de", "")[:60]


def task_key(task) -> str:
    return _key(task.model_dump())


def german_ratio(text: str) -> float:
    words = re.findall(r"[a-zäöüß]+", text.lower())
    if not words:
        return 0.0
    return sum(w in GERMAN_WORDS for w in words) / len(words)


EN_STOP = set(
    "a an the to of in on at for and or but is are was were be been it i you he she we they me my your his her "
    "our their this that there here with from by as do does did not no so if then than will would can could "
    "have has had just very".split()
)


def _content_words(s: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z']+", s.lower()) if w not in EN_STOP and len(w) > 1}


def grade_translation(task, answers: list[str]) -> Grade:
    """Offline: overlap of content words with the reference translation."""
    ok_count, lines = 0, []
    for i, (s, ans) in enumerate(zip(task.sentences, answers)):
        ref = _content_words(s.en)
        overlap = len(ref & _content_words(ans)) / max(1, len(ref))
        ok = overlap >= 0.5
        ok_count += ok
        lines.append(f"{'✓' if ok else '✗'} {i + 1}. {s.de}\n     → {s.en}")
    passed = ok_count >= 2
    return Grade(
        passed=passed,
        score=round(100 * ok_count / len(task.sentences)),
        feedback="Offline check (word overlap with a reference translation, so it's rough).\n\n" + "\n".join(lines),
        corrected_de="",
        mistakes=[],
    )


def grade(category: Category, task, answer: str) -> Grade:
    text = answer.strip()
    low = text.lower()
    words = re.findall(r"\w+", text)
    if category == "reading":
        hits = [k for k in task.accept_keywords if k in low]
        ok = bool(hits) and len(words) >= 2
        return Grade(
            passed=ok,
            score=90 if ok else 20,
            feedback=("Looks right (offline check - keyword match only). " if ok else "Not quite (offline check). ")
            + f"Model answer: {task.answer_key}",
            corrected_de="",
            mistakes=[],
        )
    if category == "writing":
        n = len(words)
        ratio = german_ratio(text)
        ok = n >= task.min_words * 0.8 and ratio >= 0.18
        problems = []
        if n < task.min_words * 0.8:
            problems.append(f"too short ({n} words, aim for {task.min_words}-{task.max_words})")
        if ratio < 0.18:
            problems.append("doesn't look like German")
        fb = "Offline mode: only length and language were checked, not grammar. "
        fb += "Accepted - re-read it for verb position (V2 in main clauses, verb last after weil/dass/wenn)." if ok else "Not accepted: " + ", ".join(problems) + "."
        return Grade(passed=ok, score=70 if ok else 20, feedback=fb, corrected_de="", mistakes=[])
    raise ValueError("speaking is graded in grade_speaking")


def grade_speaking(task, transcript: str, seconds: float) -> Grade:
    words = re.findall(r"\w+", transcript)
    ratio = german_ratio(transcript)
    long_enough = seconds >= task.min_seconds * 0.8 and len(words) >= task.min_seconds * 0.8
    ok = long_enough and ratio >= 0.15
    problems = []
    if not long_enough:
        problems.append(f"too short ({seconds:.0f}s, {len(words)} words - aim for {task.min_seconds}s of speech)")
    if ratio < 0.15:
        problems.append("the transcript doesn't look like German")
    fb = "Offline mode: only length and language were checked. "
    fb += "Accepted." if ok else "Not accepted: " + "; ".join(problems) + "."
    return Grade(passed=ok, score=70 if ok else 20, feedback=fb, corrected_de="", mistakes=[])
