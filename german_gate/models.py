"""Data shapes shared by the Claude client, the offline bank and the UI.

One session is an EXAM: 6 sections x 1 item, answered straight through and graded together at the end.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Literal

from pydantic import BaseModel, Field

Category = Literal["vocabulary", "grammar", "reading", "listening", "writing", "speaking"]
CATEGORIES: list[Category] = ["vocabulary", "grammar", "reading", "listening", "writing", "speaking"]
# Questions per section. The reading TEXT is shared by the day's sessions (each asks a new question on it).
SECTION_ITEMS = {"vocabulary": 1, "grammar": 1, "reading": 1, "listening": 1, "writing": 1, "speaking": 1}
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
        description="3-5 sentences in English that TEACH why the correct answer is correct in this exact sentence. "
        "Say what the tested word or rule means, then point at the words in the sentence that decide it (e.g. "
        "'weil sends the verb to the end, so ist goes last'). Name the case and gender whenever an article, ending "
        "or preposition is involved, and say which word shows it (e.g. 'Morgenstunden is plural and an here takes "
        "the accusative, so die'). BE HONEST ABOUT FIXED PAIRINGS: if the answer is right only because German "
        "always combines these words (a verb + preposition like sich gewöhnen an, a set phrase, a gender), say so "
        "plainly, e.g. 'There is no logic that picks an: German simply pairs gewöhnen with an, the way English "
        "says get used TO and not get used AT. Learn it as one chunk: sich an etwas (Akk.) gewöhnen.' Then give "
        "something to remember it by: the English parallel, a similar pair that takes the same preposition, or "
        "the full pattern with a short second example. Never just restate the answer ('the verb is X + Y, so Y')."
    )
    options_en: List[str] = Field(
        default_factory=list,
        description="choice only (otherwise empty): one entry per WRONG option, in option order, saying what it "
        "means and why it does not fit HERE, e.g. 'auf: on/for. It goes with warten auf (wait for) and sich "
        "freuen auf (look forward to), never with gewöhnen.' or 'Option 3: Lena gets up at seven; she picks Frau "
        "Weber up at nine.'",
    )
    breakdown: List[str] = Field(
        default_factory=list,
        description="A chunk-by-chunk English breakdown of the WHOLE German sentence with the answer filled in "
        "(choice/type: the prompt with the gap filled; reading: the question and the correct option; translate: "
        "the sentence heard; write/speak: the model answer). 3-8 entries, each 'German chunk = literal English', "
        "in sentence order, covering every word, e.g. ['Mein Bruder = my brother', 'arbeitet jetzt = works now', "
        "'im Schichtdienst = in shift work']. Mark the tested chunk with * around it, e.g. '*an* die frühen "
        "Morgenstunden = to the early morning hours'.",
    )
    translation_en: str = Field(
        default="",
        description="A natural English translation of the same whole sentence(s) the breakdown covers.",
    )
    chart: Literal[
        "none", "definite_article", "indefinite_article", "adjective_weak", "adjective_mixed", "adjective_strong",
        "personal_pronouns", "preposition_cases",
    ] = Field(
        default="none",
        description="A reference table shown with the explanation. Pick one whenever the item or its explanation "
        "turns on an article, an adjective ending, a pronoun or a preposition's case (otherwise 'none'): "
        "definite_article (der/die/das by case), indefinite_article (ein/kein/mein by case), adjective_weak "
        "(endings after der/die/das), adjective_mixed (after ein/kein/mein), adjective_strong (no article), "
        "personal_pronouns (ich/mich/mir...), preposition_cases (which prepositions take Akk/Dat/Gen). For a "
        "verb + preposition item, pick the article chart for the noun after the preposition.",
    )
    chart_case: Literal["", "nom", "akk", "dat", "gen"] = Field(
        default="", description="The case used in this sentence, highlighted in the chart. Empty if chart is 'none'."
    )
    chart_gender: Literal["", "m", "f", "n", "pl"] = Field(
        default="", description="Gender (or plural) of the noun involved, highlighted in the chart. Empty if not "
        "relevant (pronoun and preposition charts)."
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


class WordMeaning(BaseModel):
    unit_de: str = Field(description="The whole unit the word belongs to IN THIS SENTENCE, as it appears there, e.g. "
                         "'schlägt … vor', 'freut sich auf', 'in Ruhe', or just the word")
    base_form: str = Field(description="Dictionary form of that unit, e.g. 'vorschlagen', 'sich freuen auf (+ Akk.)', "
                           "'der Wecker (-)'")
    meaning_en: str = Field(description="What it means in THIS sentence, 1-6 English words")
    note_en: str = Field(description="1-2 short English sentences: why it means this here (separable verb, reflexive, "
                         "fixed preposition, idiom, case) and, if a dictionary lookup of the bare word would mislead, "
                         "what the bare word means instead")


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
