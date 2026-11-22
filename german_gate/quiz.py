"""Checking and scoring the Wortschatz / Grammatik quizzes.

Choice items and exact type-in matches are graded locally. Type-in answers that don't match the key are
sent to Claude (when online) so valid alternatives, e.g. another correct word order, still count.
"""
from __future__ import annotations

import re

from .models import Grade, QuizTask

PASS_AT = 4  # of 5


def normalize(s: str) -> str:
    s = s.casefold().replace("ß", "ss").strip()
    s = re.sub(r"[.,!?;:\"„“”'’]", "", s)
    s = s.lstrip("-_ ")
    return re.sub(r"\s+", " ", s).strip()


def local_check(task: QuizTask, answers: list[str]) -> list[bool | None]:
    """True/False where certain, None for a type-in answer that needs a smarter check."""
    out: list[bool | None] = []
    for item, ans in zip(task.items, answers):
        a = normalize(ans)
        if item.kind == "choice":
            out.append(a == normalize(item.answer))
        elif not a:
            out.append(False)
        elif a in {normalize(x) for x in [item.answer, *item.accept]}:
            out.append(True)
        else:
            out.append(None)
    return out


def build_grade(task: QuizTask, answers: list[str], correct: list[bool], notes: dict[int, str]) -> Grade:
    n_ok = sum(correct)
    lines = []
    for i, (item, ans, ok) in enumerate(zip(task.items, answers, correct)):
        if ok:
            lines.append(f"✓ {i + 1}. {ans}")
        else:
            why = notes.get(i) or item.explanation_en
            lines.append(f"✗ {i + 1}. {ans or '(leer)'}  →  {item.answer}\n     {why}")
    passed = n_ok >= PASS_AT
    head = f"{n_ok} von {len(task.items)} richtig." + ("" if passed else f" You need {PASS_AT} to pass.")
    return Grade(
        passed=passed,
        score=round(100 * n_ok / len(task.items)),
        feedback=head + "\n\n" + "\n".join(lines),
        corrected_de="",
        mistakes=sorted({item.skill for item, ok in zip(task.items, correct) if not ok})[:4],
    )
