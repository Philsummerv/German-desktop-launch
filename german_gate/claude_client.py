"""Question generation and grading through the Claude API."""
from __future__ import annotations

import logging
import random

import anthropic

from .config import get_api_key
from .models import TASK_MODELS, Category, Grade, QuizVerdicts

log = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Models that accept server-side refusal fallbacks (fallbacks="default").
FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-1", "claude-fable-5-2"}

SYSTEM = """You are a German tutor running a short daily drill for an English-speaking learner at CEFR {level}.
Topics the learner wants: {topics}.
Use natural, current standard German (Hochdeutsch). Keep every task answerable in 1-3 minutes.
Feedback style: give corrections in German and explain grammar in English. Be encouraging but honest."""

GEN_INSTRUCTIONS = {
    "vocabulary": "Create a VOCABULARY quiz: exactly 5 items around one concrete theme from the topic area, "
    "using useful B1-B2 words (not beginner basics like Haus or Auto). Use this mix: "
    "(1-2) 'choice': prompt is a German word or short phrase, options are 4 English meanings; "
    "(3) 'choice': prompt is a German sentence with a gap ___, options are 4 German words that look plausible; "
    "(4-5) 'type': prompt is an English word, the learner types the German word; for nouns the answer "
    "includes the article (e.g. 'die Rechnung') and accept lists synonyms with their articles. "
    "Instruction and explanation_en in English. skill: e.g. 'Bedeutung', 'Wortwahl', 'Artikel'.",
    "grammar": "Create a GRAMMAR quiz: exactly 5 items on sentence structure. Use this mix: "
    "(1-2) WORD ORDER, 'type': prompt is the words of one sentence in scrambled order separated by ' / ' "
    "(each word keeps its normal capitalisation), the learner writes the whole sentence; "
    "train V2 with inversion (time first), verb-last after weil/dass/obwohl/wenn, or modal/Perfekt brackets; "
    "answer is the most natural order and accept lists every other correct order. "
    "(3-4) ADJECTIVE ENDINGS: prompt is a sentence with the ending gapped like 'mit dem alt___ Auto'; "
    "one 'type' item whose answer is only the ending (e.g. 'en'), one 'choice' item with 4 full adjective forms; "
    "vary der/ein/no article and the case. "
    "(5) one 'choice' item on another structure point (case after a preposition, two-way prepositions, "
    "connectors, relative pronouns, Konjunktiv II or Passiv). "
    "skill: e.g. 'Wortstellung', 'Verb am Ende', 'Adjektivendung Dativ', 'Wechselpräposition'.",
    "reading": "Create a READING task: a realistic text (email, notice, short article, blog post or forum post), "
    "120-200 words, then ONE question that checks real understanding (a reason, a consequence, or a detail that is "
    "paraphrased in the text rather than copied).",
    "listening": "Create a LISTENING-TRANSLATION task: exactly 3 separate German sentences that will each be read "
    "aloud by text-to-speech, and the learner translates each into English. Natural spoken German, 8-18 words "
    "each, linked by one situation. Include at least one subordinate clause or separable verb so the meaning "
    "depends on structure, not just single words. No speaker names.",
    "writing": "Create a WRITING task: a short email, message, forum reply or opinion piece with 2-3 points to "
    "cover. Use min_words 50-70 and max_words 120-150.",
    "speaking": "Create a SPEAKING-REPLY task: someone (colleague, friend, shop assistant, landlord, ...) says "
    "something to the learner, which is played aloud (heard_de, 1-3 sentences, ends with a question or request). "
    "prompt_de briefly sets the scene and says what to do in the reply. The learner answers out loud for 15-45 "
    "seconds (min_seconds).",
}

GRADE_RUBRIC = {
    "reading": "Pass if the answer shows the learner understood the key information in the answer key. The answer "
    "can be in German or English; do not penalise grammar here, only comprehension.",
    "listening": "The learner heard each German sentence and translated it into English; their answers are numbered "
    "to match the sentences. Judge meaning, not English style or spelling. A translation is correct if it keeps "
    "the meaning, including who does what, tense, negation and the logic of any subordinate clause. Pass if at "
    "least 2 of 3 are correct and none is completely wrong. In feedback, say for each wrong one which German "
    "word or structure was misunderstood. corrected_de stays empty.",
    "writing": "Grade like a B1 exam. Pass if: the answer is in German, covers the task's points, stays near the "
    "word range, and errors do not block understanding. Fail answers that are mostly English, off-task, or far "
    "too short. In corrected_de give a corrected version of the learner's whole text.",
    "speaking": "You see an automatic transcript (Whisper) of the learner's spoken reply to what they heard "
    "(heard_de), so ignore punctuation and capitalisation, and treat odd single words as possible transcription "
    "errors. Pass if the learner replied in German with connected sentences, the reply actually fits what was "
    "said to them, it is roughly B1 level, and the errors do not block understanding. Fail if it is mostly "
    "English, does not answer what was said, or is only a few words. Comment on grammar, vocabulary and "
    "sentence structure. In corrected_de give a corrected, natural version of what they said.",
}

QUIZ_JUDGE = """These are type-in answers from a {cat} quiz that did not exactly match the answer key.
Judge each one strictly: correct only if it is fully correct German for that item (an alternative correct word
order, synonym or spelling variant counts). Ignore capitalisation, a missing final full stop and missing commas.
A wrong ending, article, word order or meaning is incorrect.

{items}"""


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

    def judge_quiz(self, category: Category, checks: list[tuple[int, object, str]]) -> QuizVerdicts:
        """checks = [(index, QuizItem, learner_answer)]"""
        items = "\n\n".join(
            f"<item index=\"{i}\">\ninstruction: {it.instruction}\nprompt: {it.prompt}\n"
            f"answer key: {it.answer}\nalso accepted: {', '.join(it.accept) or '-'}\nlearner: {ans}\n</item>"
            for i, it, ans in checks
        )
        return self._parse(QUIZ_JUDGE.format(cat=category, items=items), QuizVerdicts, effort="low")
