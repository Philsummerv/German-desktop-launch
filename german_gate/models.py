"""Data shapes shared by the Claude client, the offline bank and the UI.

One session is an EXAM: 6 sections, 1 item each except reading (2 questions on one text), 7 in all, answered straight through and graded together at the end.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Literal

from pydantic import BaseModel, Field

Category = Literal["vocabulary", "grammar", "reading", "listening", "writing", "speaking"]
CATEGORIES: list[Category] = ["vocabulary", "grammar", "reading", "listening", "writing", "speaking"]
# Questions per section. Reading asks 2 different questions about the same text; every other section asks 1.
SECTION_ITEMS = {"vocabulary": 1, "grammar": 1, "reading": 2, "listening": 1, "writing": 1, "speaking": 1}
EXAM_ITEMS = sum(SECTION_ITEMS.values())
N_OPTIONS = 4

# Which item kinds each section uses.
#   choice    pick one of 4 options (graded locally)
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
    options: List[str] = Field(default_factory=list, description="choice only: exactly 4 options, exactly one correct. Otherwise empty.")
    answer: str = Field(
        description="choice: the exact correct option text. type: the expected answer. translate: a natural English "
        "translation. write/speak: a short model answer in German."
    )
    accept: List[str] = Field(
        default_factory=list,
        description="type: other fully correct answers. write: 1-3 lowercase German words the answer must use "
        "(offline check). Otherwise empty.",
    )
    criteria_en: str = Field(
        default="",
        description="write/speak only (otherwise empty): one or two short English sentences telling the learner "
        "exactly what a FULL-MARKS answer needs: what to talk about, how many sentences, which word or structure to "
        "use and how (e.g. 'Full marks: 1-2 sentences about two things you do in the morning. Use nachdem, and put "
        "its verb at the end of that clause.'). Concrete, so the learner knows what is graded. Do NOT give the "
        "model answer or a ready-made sentence.",
    )
    explanation_en: str = Field(
        description="2-3 sentences in English explaining WHY the correct answer is correct in this exact sentence: "
        "the meaning or rule that decides it, pointing at the words in the sentence that make it so (e.g. 'weil "
        "sends the verb to the end, so ist goes last'). For choice items, also say briefly why the most tempting "
        "wrong option doesn't fit. Shown to the learner after a mistake, so it must teach, not just restate."
    )
    hint: str = Field(
        default="",
        description="Not for 'translate' items (empty there). A STRONG hint in three parts, in this order: "
        "(1) 'Frage: ' and an English translation of most of the question or task (the German prompt, and for "
        "speak items also heard_de), keeping any gap as ___ so the translation does not give the answer away, e.g. "
        "'Frage: Your friend asks: What does your morning look like? Describe your morning in 1-2 sentences and "
        "use nachdem.'; "
        "(2) ' — Wörter: ' and 2-4 words or short expressions THAT APPEAR IN THE GERMAN PROMPT (or heard_de) a "
        "learner might not know, with their English meaning, like 'Wecker = alarm clock · gewöhnt = got used to'. "
        "Only words the learner can actually see or hear in the question, never words from the model answer. "
        "For write/speak items you MAY add ' — Nützlich: ' and 2-3 words the learner could use in their own answer "
        "(e.g. 'Nützlich: aufstehen = to get up · frühstücken = to have breakfast'); "
        "(3) ' — Tipp: ' and one English sentence pointing at the solution: the meaning the gap needs, the rule "
        "that decides it (e.g. 'after weil the verb goes to the end', 'mit always takes the dative'), or which "
        "options can be ruled out and why. For 'choice' items whose options are single German words or short "
        "phrases (vocabulary/grammar gaps; not English options, full-sentence options or reading questions), end "
        "with ' — Optionen: ' and English translations of exactly 2 WRONG options, like 'Optionen: trotzdem = "
        "nevertheless · deshalb = therefore'. It must NOT state the answer itself or name or translate the "
        "correct option.",
    )


class Section(BaseModel):
    title: str = Field(description="Short German title")
    text: str = Field(default="", description="reading only: the German text, 70-110 words. Otherwise empty.")
    items: List[ExamItem] = Field(description="Exactly as many items as the instructions ask for")


class WordQuiz(BaseModel):
    items: List[ExamItem] = Field(description="One 'choice' item per marked word, in the order given")


class ItemVerdict(BaseModel):
    index: int = Field(description="Item number as given")
    score: float = Field(description="1 = full marks, 0.5 = half marks (partial credit), 0 = wrong")
    note: str = Field(description="If not full marks: one or two short English sentences on what is wrong or missing. If full marks: empty string")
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
    correct: bool  # full marks
    note: str = ""
    corrected_de: str = ""
    score: float | None = None  # 0, 0.5 or 1; None = 1 if correct else 0

    def __post_init__(self):
        if self.score is None:
            self.score = 1.0 if self.correct else 0.0
