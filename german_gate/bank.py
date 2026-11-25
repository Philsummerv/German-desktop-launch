"""Offline fallback: pools of exam items; each offline exam samples a few per section so retries differ."""
from __future__ import annotations

import json
import random
from pathlib import Path

from .models import CATEGORIES, SECTION_ITEMS, Exam, ExamItem, Section

BANK_PATH = Path(__file__).with_name("bank.json")
TITLES = {
    "vocabulary": "Wortschatz: Alltag", "grammar": "Grammatik: Alltag", "listening": "Hören: Alltag",
    "writing": "Schreiben: kurze Antworten", "speaking": "Sprechen: kurze Antworten",
}


def load_bank() -> dict:
    return json.loads(BANK_PATH.read_text(encoding="utf-8"))


def sample_section(category: str, data: dict, avoid: set[str] | None = None, rng=random,
                   shared: dict | None = None) -> Section:
    """avoid = prompts seen in the previous try; they're used only if the pool runs out.
    shared = reading only: a text read in an earlier session; if it's a bank text, ask a question not asked yet."""
    avoid = avoid or set()
    if category == "reading":
        passages = [Section.model_validate(s) for s in data["reading"]]
        same = [s for s in passages if shared and s.text == shared["text"]]
        if same:
            sec = same[0].model_copy(deep=True)
            asked = set(shared.get("asked", []))
            sec.items = [i for i in sec.items if i.prompt not in asked] or sec.items
        else:
            fresh = [s for s in passages if s.text not in avoid] or passages
            sec = rng.choice(fresh).model_copy(deep=True)
        keep = sorted(rng.sample(range(len(sec.items)), min(SECTION_ITEMS[category], len(sec.items))))
        sec.items = [sec.items[k] for k in keep]
        return sec
    pool = [ExamItem.model_validate(i) for i in data[category]]
    fresh = [i for i in pool if i.prompt not in avoid]
    rng.shuffle(fresh)
    stale = [i for i in pool if i.prompt in avoid]
    rng.shuffle(stale)
    return Section(title=TITLES[category], items=(fresh + stale)[:SECTION_ITEMS[category]])


def sample_exam(theme: str, attempt: int, previous: Exam | None = None, shared: dict | None = None) -> Exam:
    data = load_bank()
    seen: set[str] = set()
    if previous is not None:
        for sec in previous.sections.values():
            seen.add(sec.text)
            seen.update(i.prompt for i in sec.items)
    return Exam(theme, attempt, "bank", {c: sample_section(c, data, seen, shared=shared) for c in CATEGORIES})


def spoken_texts(data: dict | None = None) -> list[str]:
    """All bank sentences that get played aloud (for pre-rendering audio in setup)."""
    data = data or load_bank()
    return [i["prompt"] for i in data["listening"]] + [i["heard_de"] for i in data["speaking"] if i.get("heard_de")]
