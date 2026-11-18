"""Question generation and grading through the Claude API."""
from __future__ import annotations

import logging
import random

import anthropic

from .config import get_api_key
from .models import TASK_MODELS, Category, Grade

log = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Models that accept server-side refusal fallbacks (fallbacks="default").
FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-1", "claude-fable-5-2"}

SYSTEM = """You are a German tutor running a short daily drill for an English-speaking learner at CEFR {level}.
Topics the learner wants: {topics}.
Use natural, current standard German (Hochdeutsch). Keep every task answerable in 1-3 minutes.
Feedback style: give corrections in German and explain grammar in English. Be encouraging but honest."""

GEN_INSTRUCTIONS = {
    "reading": "Create a READING task: a realistic text (email, notice, short article, blog post or forum post), "
    "120-200 words, then ONE question that checks real understanding (a reason, a consequence, or a detail that is "
    "paraphrased in the text rather than copied).",
    "listening": "Create a LISTENING task: a script that will be read aloud by text-to-speech. Use a dialogue "
    "between speakers A and B or an announcement or voicemail by A. 60-140 words in total, natural spoken style. "
    "No stage directions, no speaker names inside the text. Then ONE question about a detail or the gist.",
    "writing": "Create a WRITING task: a short email, message, forum reply or opinion piece with 2-3 points to "
    "cover. Use min_words 50-70 and max_words 120-150.",
    "speaking": "Create a SPEAKING task: something to answer out loud for 30-60 seconds, e.g. describe an "
    "experience, give and justify an opinion, explain a plan, or role-play a request.",
}

GRADE_RUBRIC = {
    "reading": "Pass if the answer shows the learner understood the key information in the answer key. The answer "
    "can be in German or English; do not penalise grammar here, only comprehension.",
    "listening": "Pass if the answer shows the learner understood the key information in the answer key. The answer "
    "can be in German or English; do not penalise grammar or spelling here, only comprehension.",
    "writing": "Grade like a B1 exam. Pass if: the answer is in German, covers the task's points, stays near the "
    "word range, and errors do not block understanding. Fail answers that are mostly English, off-task, or far "
    "too short. In corrected_de give a corrected version of the learner's whole text.",
    "speaking": "You see an automatic transcript (Whisper) of the learner's speech, so ignore punctuation and "
    "capitalisation, and treat odd single words as possible transcription errors. Pass if the learner answered "
    "the task in German with connected sentences, at roughly B1 level, and the errors do not block understanding. "
    "Fail if it is mostly English, off-topic, or only a few words. Comment on grammar, vocabulary and sentence "
    "structure. In corrected_de give a corrected, natural version of what they said.",
}


class ClaudeTutor:
    def __init__(self, model: str, level: str, topics: list[str]):
        key = get_api_key()
        if not key:
            raise RuntimeError("No API key stored - run setup_gate.py")
        self.client = anthropic.Anthropic(api_key=key, timeout=90.0, max_retries=2)
        self.model = model
        self.system = SYSTEM.format(level=level, topics=", ".join(topics))
        self.topics = topics

    def _parse(self, prompt: str, model_cls, effort: str):
        extra = {}
        if self.model in FALLBACK_MODELS:
            # On a safety-classifier decline, the API re-runs the request on a fallback model.
            extra = {"betas": [FALLBACK_BETA], "fallbacks": "default"}
        resp = self.client.beta.messages.parse(
            model=self.model,
            max_tokens=16000,
            **extra,
            system=self.system,
            output_config={"effort": effort},
            output_format=model_cls,
            messages=[{"role": "user", "content": prompt}],
        )
        if resp.stop_reason == "refusal" or resp.parsed_output is None:
            raise RuntimeError(f"No usable response (stop_reason={resp.stop_reason})")
        return resp.parsed_output

    def ping(self) -> None:
        """Cheap connectivity + auth check."""
        self.client.with_options(timeout=10.0, max_retries=0).models.retrieve(self.model)

    def generate(self, category: Category, weak_points: list[str], recent_topics: list[str]):
        topic = random.choice(self.topics)
        parts = [GEN_INSTRUCTIONS[category], f"Topic area for this one: {topic}."]
        if weak_points:
            parts.append(
                "The learner recently struggled with: " + "; ".join(weak_points)
                + ". Where it fits naturally, make the task exercise one of these."
            )
        if recent_topics:
            parts.append("Avoid repeating these recent themes: " + "; ".join(recent_topics[-12:]) + ".")
        return self._parse("\n".join(parts), TASK_MODELS[category], effort="low")

    def grade(self, category: Category, task_json: str, answer: str, extra: str = "") -> Grade:
        prompt = (
            f"Grade this {category.upper()} answer.\n\nRubric: {GRADE_RUBRIC[category]}\n\n"
            f"<task>\n{task_json}\n</task>\n\n<learner_answer>\n{answer}\n</learner_answer>\n{extra}"
        )
        return self._parse(prompt, Grade, effort="medium")
