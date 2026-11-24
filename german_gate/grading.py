"""Grading a whole exam at the end.

Choice items and exact type-in matches are checked locally. Everything else (other type-in answers,
translations, written and spoken replies) goes to Claude in one call. Offline, rough rules stand in.
"""
from __future__ import annotations

import logging
import re

from .models import CATEGORIES, Exam, ExamItem, ItemResult

log = logging.getLogger(__name__)


UMLAUT_FOLD = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def normalize(s: str) -> str:
    """Lowercase, no punctuation, umlauts spelled out (ä = ae), so 'fuer' matches 'für' when typed."""
    s = s.casefold().translate(UMLAUT_FOLD).strip()
    s = re.sub(r"[.,!?;:\"„“”'’]", "", s)
    s = s.lstrip("-_ ")
    return re.sub(r"\s+", " ", s).strip()


def local_check(item: ExamItem, answer: str) -> bool | None:
    """True/False where certain, None when a smarter check is needed."""
    a = normalize(answer)
    if not a:
        return False
    if item.kind == "choice":
        # A different option goes to Claude: with particles (schon/erst/noch) two options can both fit.
        return True if a == normalize(item.answer) else None
    if item.kind == "type" and a in {normalize(x) for x in [item.answer, *item.accept]}:
        return True
    return None


# Very common German function words; used to check an answer is actually German.
GERMAN_WORDS = set(
    "der die das den dem des ein eine einen einem einer und oder aber weil dass wenn ich du er sie es wir ihr "
    "mich mir dich dir sich uns euch ist bin bist sind war hat habe hast haben wird werden kann können möchte "
    "nicht kein keine auch noch schon sehr mit von zu zum zur für auf in im an am bei nach aus über um wie was "
    "warum wo dann denn also mein meine dein deine sein seine ihr ihre unser es gibt man gern gerne hier da "
    "ja nein doch mal wieder erst gerade heute morgen gestern jetzt bald".split()
)
EN_STOP = set(
    "a an the to of in on at for and or but is are was were be been it i you he she we they me my your his her "
    "our their this that there here with from by as do does did not no so if then than will would can could "
    "have has had just very".split()
)


def german_ratio(text: str) -> float:
    words = re.findall(r"[a-zäöüß]+", text.lower())
    return sum(w in GERMAN_WORDS for w in words) / len(words) if words else 0.0


def _content_words(s: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z']+", s.lower()) if w not in EN_STOP and len(w) > 1}


def one_typo(a: str, b: str) -> bool:
    """True if a and b differ by exactly one letter added, dropped, changed or swapped with its neighbour."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
    short, long_ = sorted((a, b), key=len)
    return any(long_[:i] + long_[i + 1:] == short for i in range(len(long_)))


def offline_score(item: ExamItem, answer: str) -> float:
    """Rough 0 / 0.5 / 1 score without Claude."""
    if local_check(item, answer) or offline_check(item, answer):
        return 1.0
    if item.kind == "type":
        # half marks for one small typo, but not on short answers like endings ('en' vs 'em'), where it IS the mistake
        a = normalize(answer)
        if any(len(k) >= 5 and one_typo(a, k) for k in (normalize(x) for x in [item.answer, *item.accept])):
            return 0.5
    if item.kind in ("write", "speak"):
        words = re.findall(r"\w+", answer)
        if len(words) >= 3 and german_ratio(answer) >= 0.1:
            return 0.5  # German and on the way, but the required words weren't found
    return 0.0


def offline_check(item: ExamItem, answer: str) -> bool:
    words = re.findall(r"\w+", answer.casefold().translate(UMLAUT_FOLD))
    if item.kind == "translate":
        ref = _content_words(item.answer)
        return len(ref & _content_words(answer)) / max(1, len(ref)) >= 0.5
    if item.kind == "write":
        # accept holds required words; match on the stem so other inflections (kümmere/kümmern) still count
        stems = [w.casefold().translate(UMLAUT_FOLD)[:4] for w in item.accept]
        return len(words) >= 3 and german_ratio(answer) >= 0.15 and all(any(x.startswith(st) for x in words) for st in stems)
    if item.kind == "speak":
        return len(words) >= 3 and german_ratio(answer) >= 0.12
    return False  # unmatched type-in / other choice option


def grade_exam(exam: Exam, answers: dict[int, str | None], tutor=None) -> list[ItemResult]:
    """answers: global item index -> answer; None means skipped (e.g. no microphone) and is not scored."""
    results: dict[int, ItemResult] = {}
    unsure: list[tuple[int, str, ExamItem, str]] = []
    for i, cat, item in exam.items():
        ans = answers.get(i)
        if ans is None:
            continue
        ok = local_check(item, ans)
        if ok is None:
            unsure.append((i, cat, item, ans))
        else:
            results[i] = ItemResult(cat, item, ans, ok)
    if unsure and tutor is not None:
        try:
            for v in tutor.judge(unsure).verdicts:
                match = next((u for u in unsure if u[0] == v.index), None)
                if match and v.index not in results:
                    score = min((0.0, 0.5, 1.0), key=lambda x: abs(x - v.score))
                    if match[2].kind == "choice":
                        score = 1.0 if score == 1.0 else 0.0  # no half marks for picking an option
                    results[v.index] = ItemResult(match[1], match[2], match[3], score == 1.0, v.note, v.corrected_de, score)
        except Exception:
            log.exception("Claude judging failed; using offline checks")
    for i, cat, item, ans in unsure:
        if i not in results:
            sc = offline_score(item, ans)
            results[i] = ItemResult(cat, item, ans, sc == 1.0, "(offline check)", score=sc)
    return [results[i] for i in sorted(results)]


def summarize(results: list[ItemResult], pass_percent: float, hints_used: int = 0, hint_penalty: float = 0.0) -> dict:
    correct = sum(r.score for r in results)  # points: half marks count 0.5
    total = len(results)
    raw = 100 * correct / total if total else 0.0
    penalty = hints_used * hint_penalty
    percent = max(0.0, raw - penalty)
    by_cat = {c: [0, 0] for c in CATEGORIES}
    for r in results:
        by_cat[r.category][0] += r.score
        by_cat[r.category][1] += 1
    return {
        "correct": correct, "total": total, "percent": percent, "raw_percent": raw, "hints": hints_used,
        "penalty": penalty, "passed": total > 0 and percent >= pass_percent,
        "by_cat": by_cat,
        "missed": {c: sorted({r.item.concept for r in results if r.category == c and not r.correct}) for c in CATEGORIES},
    }
