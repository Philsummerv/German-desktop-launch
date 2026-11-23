"""Data shapes shared by the Claude client, the offline bank and the UI.

One session is an EXAM: 6 sections x 4 items, answered straight through and graded together at the end.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Literal

from pydantic import BaseModel, Field

Category = Literal["vocabulary", "grammar", "reading", "listening", "writing", "speaking"]
CATEGORIES: list[Category] = ["vocabulary", "grammar", "reading", "listening", "writing", "speaking"]
ITEMS_PER_SECTION = 4
N_OPTIONS = 6

# Which item kinds each section uses.
#   choice    pick one of 6 options (graded locally)
#   type      type a short answer (exact match locally, otherwise judged by Claude)
#   translate hear a German sentence (prompt, not shown), write it in English (answer = reference)
#   write     write 1-3 German sentences for a small task (answer = model answer)
#   speak     hear heard_de, reply out loud in 1-2 sentences (answer = model answer)
SECTION_KINDS = {
    "vocabulary": ("choice", "type"),
    "grammar": ("choice", "type"),
    "reading": ("choice", "type"),
    "listening": ("translate",),
    "writing": ("write",),
    "speaking": ("speak",),
}


class ExamItem(BaseModel):
    kind: Literal["choice", "type", "translate", "write", "speak"]
    concept: str = Field(
        description="The ONE word, expression or grammar point this item tests, as a short reusable tag, e.g. "
        "'schon', 'noch', 'wieder', 'sich erholen', 'Verb am Ende nach weil', 'Adjektivendung Dativ'. Reuse the "
        "exact tag text when the same concept comes up again."
    )
    instruction: str = Field(description="Short instruction in English, e.g. 'Pick the word that fits the gap'")
    prompt: str = Field(
        description="choice/type: the German sentence (gap marked ___) or question. translate: the German sentence "
        "that is played aloud (8-16 words). write: the small writing task in German. speak: the situation in German "
        "(who is talking to the learner)."
    )
    heard_de: str = Field(default="", description="speak only: what the other person says (1-2 sentences, played aloud). Otherwise empty.")
    options: List[str] = Field(default_factory=list, description="choice only: exactly 6 options, exactly one correct. Otherwise empty.")
    answer: str = Field(
        description="choice: the exact correct option text. type: the expected answer. translate: a natural English "
        "translation. write/speak: a short model answer in German."
    )
    accept: List[str] = Field(
        default_factory=list,
        description="type: other fully correct answers. write: 1-3 lowercase German words the answer must use "
        "(offline check). Otherwise empty.",
    )
    explanation_en: str = Field(
        description="2-3 sentences in English explaining WHY the correct answer is correct in this exact sentence: "
        "the meaning or rule that decides it, pointing at the words in the sentence that make it so (e.g. 'weil "
        "sends the verb to the end, so ist goes last'). For choice items, also say briefly why the most tempting "
        "wrong option doesn't fit. Shown to the learner after a mistake, so it must teach, not just restate."
    )
    hint: str = Field(
        default="",
        description="Not for 'translate' items (empty there). A STRONG hint that gets the learner most of the way: "
        "first 3-4 words or short expressions from the German prompt (or heard_de) a learner might not know, with "
        "their English meaning, like 'Wecker = alarm clock · gewöhnt = got used to · Termin = appointment'; then "
        "' — Tipp: ' and one English sentence pointing at the solution: the meaning the gap needs, the rule that "
        "decides it (e.g. 'after weil the verb goes to the end', 'mit always takes the dative'), or which options "
        "can be ruled out and why. For 'choice' items whose options are single German words or short phrases "
        "(vocabulary/grammar gaps; not English options, full-sentence options or reading questions), end with "
        "' — Optionen: ' and English translations of exactly 2 WRONG options, like 'Optionen: trotzdem = "
        "nevertheless · deshalb = therefore'. It must NOT state the answer itself or name or translate the "
        "correct option.",
    )


class Section(BaseModel):
    title: str = Field(description="Short German title")
    text: str = Field(default="", description="reading only: the German text, 120-180 words. Otherwise empty.")
    items: List[ExamItem] = Field(description="Exactly 4 items")


class ItemVerdict(BaseModel):
    index: int = Field(description="Item number as given")
    correct: bool
    note: str = Field(description="If wrong: one short English sentence on what is wrong. If right: empty string")
    corrected_de: str = Field(default="", description="write/speak/type: corrected German version of the learner's answer if it had errors, else empty")


class Verdicts(BaseModel):
    verdicts: List[ItemVerdict]


@dataclass
class Exam:
    theme: str
    attempt: int  # 1-4
    source: str  # "claude" or "bank"
    sections: dict[str, Section] = field(default_factory=dict)

    def items(self):
        """(global index, category, item) over all sections in order."""
        i = 0
        for cat in CATEGORIES:
            sec = self.sections.get(cat)
            for it in sec.items if sec else []:
                yield i, cat, it
                i += 1

    def to_json(self) -> dict:
        return {
            "theme": self.theme, "attempt": self.attempt, "source": self.source,
            "sections": {c: s.model_dump() for c, s in self.sections.items()},
        }

    @classmethod
    def from_json(cls, d: dict) -> "Exam":
        return cls(d["theme"], d.get("attempt", 1), d.get("source", "claude"),
                   {c: Section.model_validate(s) for c, s in d["sections"].items()})


@dataclass
class ItemResult:
    category: str
    item: ExamItem
    answer: str
    correct: bool
    note: str = ""
    corrected_de: str = ""
