"""Data shapes shared by the Claude client, the offline bank and the UI."""
from __future__ import annotations

from typing import List, Literal

from pydantic import BaseModel, Field

Category = Literal["vocabulary", "grammar", "reading", "listening", "writing", "speaking"]
CATEGORIES: list[Category] = ["vocabulary", "grammar", "reading", "listening", "writing", "speaking"]
QUIZ_CATEGORIES = ("vocabulary", "grammar")


class QuizItem(BaseModel):
    kind: Literal["choice", "type"] = Field(description="'choice' = pick one of the options; 'type' = learner types the answer")
    skill: str = Field(description="Short German tag for what this item trains, e.g. 'Adjektivendung', 'Wortstellung', 'Bedeutung'")
    instruction: str = Field(description="Short instruction in English, e.g. 'Fill in the adjective ending' or 'Put the words in the right order'")
    prompt: str = Field(description="The German sentence / word / scrambled words the item is about. Mark a gap with ___")
    options: List[str] = Field(default_factory=list, description="3-4 options for 'choice' items (exactly one correct); empty for 'type'")
    answer: str = Field(description="The correct answer: the exact option text for 'choice', the expected text for 'type'")
    accept: List[str] = Field(default_factory=list, description="Other fully correct answers for 'type' items (e.g. alternative word orders); may be empty")
    explanation_en: str = Field(description="One sentence in English explaining why the answer is right")


class QuizTask(BaseModel):
    title: str = Field(description="Short German title naming the theme or grammar focus")
    items: List[QuizItem] = Field(description="Exactly 5 items")


class ReadingTask(BaseModel):
    title: str = Field(description="Short German title of the text")
    text: str = Field(description="German text, 120-200 words")
    question: str = Field(description="One comprehension question in German that needs understanding, not word-matching")
    answer_key: str = Field(description="Model answer in German, plus the key facts a correct answer must contain")
    accept_keywords: List[str] = Field(default_factory=list, description="3-6 lowercase German keywords; used only for offline grading")


class TranslationSentence(BaseModel):
    de: str = Field(description="One natural spoken German sentence, 8-18 words")
    en: str = Field(description="A natural English translation")


class ListeningTask(BaseModel):
    situation: str = Field(description="Short German theme, e.g. 'Im Restaurant'")
    sentences: List[TranslationSentence] = Field(description="Exactly 3 sentences, each heard separately and translated into English")


class WritingTask(BaseModel):
    prompt_de: str = Field(description="The writing task in German, with 2-3 bullet points to cover")
    hint_en: str = Field(description="One-line English hint about what is expected")
    min_words: int
    max_words: int


class SpeakingTask(BaseModel):
    prompt_de: str = Field(description="The situation, in German: who is talking to the learner and what they should do in reply")
    heard_de: str = Field(default="", description="What the other person says to the learner (1-3 sentences, played aloud). The learner replies to this.")
    hint_en: str = Field(description="One-line English hint, e.g. which tense or structure to use")
    min_seconds: int = Field(description="Minimum speaking time, 15-45")


class Grade(BaseModel):
    passed: bool
    score: int = Field(description="0-100")
    feedback: str = Field(
        description="2-5 sentences. Quote corrections in German; explain grammar points in English."
    )
    corrected_de: str = Field(description="Corrected version of the learner's German answer, or empty string")
    mistakes: List[str] = Field(
        description="0-4 short reusable tags for grammar/vocab weak points, e.g. 'Dativ nach mit', 'Verbposition im Nebensatz'"
    )


class ItemVerdict(BaseModel):
    index: int = Field(description="Item number as given")
    correct: bool
    note: str = Field(description="If wrong: one short English sentence on what is wrong. If right: empty string")


class QuizVerdicts(BaseModel):
    verdicts: List[ItemVerdict]


TASK_MODELS = {
    "vocabulary": QuizTask,
    "grammar": QuizTask,
    "reading": ReadingTask,
    "listening": ListeningTask,
    "writing": WritingTask,
    "speaking": SpeakingTask,
}
