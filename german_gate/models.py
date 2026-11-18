"""Data shapes shared by the Claude client, the offline bank and the UI."""
from __future__ import annotations

from typing import List, Literal

from pydantic import BaseModel, Field

Category = Literal["reading", "listening", "writing", "speaking"]
CATEGORIES: list[Category] = ["reading", "listening", "writing", "speaking"]


class ReadingTask(BaseModel):
    title: str = Field(description="Short German title of the text")
    text: str = Field(description="German text, 120-200 words")
    question: str = Field(description="One comprehension question in German that needs understanding, not word-matching")
    answer_key: str = Field(description="Model answer in German, plus the key facts a correct answer must contain")
    accept_keywords: List[str] = Field(default_factory=list, description="3-6 lowercase German keywords; used only for offline grading")


class SpokenLine(BaseModel):
    speaker: Literal["A", "B"]
    text: str


class ListeningTask(BaseModel):
    situation: str = Field(description="One-line German description of the situation, e.g. 'Am Bahnhof: eine Durchsage'")
    lines: List[SpokenLine] = Field(description="4-10 lines of natural spoken German; one speaker for monologues")
    question: str = Field(description="One comprehension question in German about a specific detail or the gist")
    answer_key: str
    accept_keywords: List[str] = Field(default_factory=list)


class WritingTask(BaseModel):
    prompt_de: str = Field(description="The writing task in German, with 2-3 bullet points to cover")
    hint_en: str = Field(description="One-line English hint about what is expected")
    min_words: int
    max_words: int


class SpeakingTask(BaseModel):
    prompt_de: str = Field(description="A question or situation to respond to out loud, in German")
    hint_en: str = Field(description="One-line English hint, e.g. which tense or structure to use")
    min_seconds: int = Field(description="Minimum speaking time, 20-60")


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


TASK_MODELS = {
    "reading": ReadingTask,
    "listening": ListeningTask,
    "writing": WritingTask,
    "speaking": SpeakingTask,
}
