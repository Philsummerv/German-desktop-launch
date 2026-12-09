"""Exam generation and grading through the Claude API."""
from __future__ import annotations

import json
import logging

import anthropic

from .config import get_api_key
from .models import N_OPTIONS, SECTION_ITEMS, Category, Section, Verdicts, WordMeaning, WordQuiz

log = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Models that accept server-side refusal fallbacks (fallbacks="default").
FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-1", "claude-fable-5-2"}

SYSTEM = """You are a German tutor writing a short daily exam for an English-speaking learner at CEFR {level}.
Pitch sentence length, vocabulary, grammar and how close the distractors are to that level.
Use natural, current standard German (Hochdeutsch). Every item must have exactly one clearly correct answer.
Explanations are in English.
The learner's keyboard cannot type the umlauts ä, ö, ü (ß they can type as ss). Still write all your own German
(prompts, options, texts, model answers) with correct umlauts; the rule only limits what the learner must type."""

UMLAUTS = set("äöüÄÖÜ")

COMMON = (
    f"Every 'choice' item has exactly {N_OPTIONS} options, all distinct, "
    "all the same word class and plausible, and the context must make exactly ONE of them correct (check this "
    "carefully, especially with particles like schon/noch/erst/doch where several often fit). 'answer' is copied "
    "character-for-character from the options. Every item gets a short reusable 'concept' tag naming the ONE "
    "word, expression or grammar point it tests (format examples only, not suggestions: 'trotzdem', 'warten auf', "
    "'Verb am Ende nach dass', 'Adjektivendung Akkusativ'). Use the tags exactly as written when a concept is given to "
    "you. Vary the concepts: pick different words and grammar points each time, not the first ones that come to mind. "
    "Every item except 'translate' gets a strong 'hint' (see the field description): 'Frage:' with an English "
    "translation of most of the question (gap kept as ___), 'Wörter:' glossing 2-4 words that appear IN THE "
    "QUESTION (never words that only appear in the model answer; for write/speak, words the learner could use "
    "go under a separate 'Nützlich:' label), and a 'Tipp' pointing at the meaning or rule that decides the answer, "
    "never stating the answer itself; 'choice' items with German single-word/short-phrase options also translate "
    "2 WRONG options in the hint. "
    "Every 'write' and 'speak' item gets 'criteria_en': exactly what a full-marks answer needs. "
    "EXPLANATIONS teach a beginner who just got the item wrong (see the field descriptions): explanation_en names "
    "the rule, case and gender that decide the answer and, when the answer is just a fixed pairing (a verb + "
    "preposition, a set phrase, a noun's gender), says so honestly and gives a way to remember it instead of a fake "
    "rule; 'choice' items explain EVERY wrong option in options_en; every item gets a chunk-by-chunk 'breakdown' "
    "of the whole sentence plus 'translation_en'; and an item about an article, ending, pronoun or a preposition's "
    "case gets a 'chart' with chart_case/chart_gender set to what this sentence uses. "
    "UMLAUT RULE: the learner cannot type ä/ö/ü, so a 'type' item's answer must never contain ä, ö or ü. If the "
    "natural answer for a 'type' item would contain one, pick a different sentence or concept for it, or make "
    "that item a 'choice' item instead."
)

GEN_INSTRUCTIONS = {
    "vocabulary": "Section VOCABULARY. Test HIGH-FREQUENCY words a learner meets every day: particles and adverbs "
    "(schon, noch, noch nicht, erst, wieder, doch, mal, eben, gerade, sogar, eigentlich, trotzdem, sonst, fast, "
    "endlich, bald, and many more), common verbs incl. reflexive/prepositional ones (sich erholen, sich freuen auf, "
    "sich kümmern um, sich gewöhnen an, warten auf, and many more), and everyday nouns/adjectives. These lists are a "
    "sample, not a menu. NOT rare or specialist words. "
    "ONE item, in a FULL SENTENCE: either a 'choice' item (a German sentence with a gap ___ and 4 German options) or "
    "a 'type' item (a sentence with a gap, the English meaning of the missing word in the instruction, answer = the "
    "word, accept = other correct words; the word must have no umlaut, otherwise make it a 'choice' item).",
    "grammar": "Section GRAMMAR. ONE item, either 'choice' or 'type'. Points: word order (V2 with inversion, "
    "verb-last after weil/dass/obwohl/wenn/als, modal and Perfekt brackets, separable verbs), adjective endings, "
    "Perfekt with haben vs sein, cases after prepositions, two-way prepositions, reflexive pronouns, comparatives. "
    "For word-order 'type' items the prompt is the words separated by ' / ' (normal capitalisation), the answer is "
    "the most natural full sentence and accept lists EVERY other correct order. For ending items the answer is only "
    "the ending (e.g. 'en'). A 'type' item whose answer would contain ä/ö/ü becomes a 'choice' item instead (for "
    "word order: 4 orderings of the words). Use full, natural sentences.",
    "reading": "Section READING. Write one realistic text (message, notice, short blog or forum post), 70-110 "
    "words, in 'text', and ONE question on it: either 'choice' (a question and 4 options in German, needing real "
    "understanding: reasons, consequences, paraphrased details) or 'type' (short answer; answer holds the key "
    "facts; German or English answers are both fine, so the instruction says 'Answer in English or German'). The "
    "text is reused in the learner's next session with a different question, so give it several details. Use some of the section's target words in the text.",
    "listening": "Section LISTENING. ONE 'translate' item: 'prompt' is one natural spoken German sentence (8-16 "
    "words) that is played aloud by text-to-speech, the learner writes it in English; 'answer' is a natural English "
    "translation. The sentence centres on its concept (a common word or structure where the meaning depends on it, "
    "e.g. schon vs noch, a subordinate clause, a separable verb). instruction: 'Translate what you hear into English'.",
    "writing": "Section WRITING. ONE 'write' item: a tiny task in German the learner answers in 1-3 sentences, e.g. "
    "'Deine Freundin schreibt: „Bist du schon zu Hause?“ Antworte in 1–2 Sätzen und benutze „noch nicht“.' It "
    "names the word or structure to use (its concept). The instruction is in English and says what to do, e.g. "
    "'Answer in 1-2 German sentences using noch nicht'. criteria_en spells out what full marks need. "
    "answer = a model answer; accept = 1-3 lowercase words the answer must contain.",
    "speaking": "Section SPEAKING. ONE 'speak' item: 'prompt' sets a short everyday scene in German, 'heard_de' is "
    "what the other person says to the learner (1-2 sentences, ends with a question or request; played aloud), "
    "the learner replies out loud in 1-2 sentences. instruction says what to use in the reply (the concept, e.g. "
    "'Answer with “schon” or “noch nicht”' or 'Use the Perfekt'). criteria_en spells out what full marks need. "
    "Keep the reply easy to say in 1-2 short sentences. answer = a model reply.",
}

JUDGE = """Grade these exam answers. Each item shows its type, the task, the answer key and the learner's answer.
Give each item a score: 1 (full marks), 0.5 (partial credit) or 0 (wrong). Be fair and a little lenient: reward
what the learner clearly knows, but do not give full marks for a real mistake in the thing being tested.
Rules per type:
- choice: the learner picked a different option than the key. Score 1 ONLY if their option is also fully correct
  and natural in this exact context (this happens with particles like schon/erst/noch/doch); otherwise 0.
- type: 1 if correct (an alternative correct word order, synonym or spelling variant counts; ignore capitalisation,
  punctuation and missing commas). A single small typo (one letter missing, extra, swapped or wrong) in an otherwise
  correct answer scores 0.5, unless the typo is exactly what is tested (a wrong ending, article or case = 0).
  Reading short answers may be in German or English: 1 if they contain the key facts, 0.5 if they get part of them.
  A wrong ending, article, word order or meaning is 0.
- translate: the learner heard the German and wrote English. 1 if the meaning is kept (who does what, tense,
  negation, particles like schon/noch/erst/wieder, the logic of any clause). 0.5 if the main meaning is right but one
  detail is lost or wrong. 0 if the meaning is mostly wrong. Ignore English style and spelling.
- write: 1 if it does the task, uses the required word/structure correctly and is understandable; small spelling
  slips and a minor grammar slip that doesn't touch the tested point are fine. 0.5 if it is on task and
  understandable but has a clear grammar mistake, uses the required word/structure wrongly, or leaves it out.
  0 only if it is off task, not German, or not understandable.
- speak: this is an automatic speech transcript (Whisper), which is often inaccurate for learners. Ignore punctuation,
  capitalisation and spelling, and read it generously: if a word looks odd, assume it is a transcription error for
  the similar-sounding word that makes sense, and grade what the learner most likely SAID. 1 if the reply fits what
  was said and uses what the instruction asks for, even with small slips. 0.5 if it fits but has a clear grammar
  mistake or misses the required word/structure. 0 only if it doesn't answer at all or is unintelligible.
If an item lists "full marks need", use that as the checklist for write/speak.
The learner's keyboard has no ä/ö/ü: ae/oe/ue, or a plain a/o/u, in place of an umlaut is NOT a mistake, unless the
umlaut is exactly what the item tests (schon/schön, hatte/hätte, a plural formed with an umlaut).
For each answer below full marks write a note in English, 1-2 sentences: what exactly is wrong or missing and why
the correct answer is right here (the meaning or rule that decides it). Address the learner as "you".
For type/write/speak answers with errors give corrected_de (a corrected version of the learner's own answer);
otherwise leave it empty.

{items}"""


def umlaut_type_items(sec: Section) -> list[str]:
    """Answers of 'type' items the learner would have to type with ä/ö/ü."""
    return [it.answer for it in sec.items if it.kind == "type" and UMLAUTS & set(it.answer)]


class ClaudeTutor:
    def __init__(self, model: str, level: str):
        key = get_api_key()
        if not key:
            raise RuntimeError("No API key stored - run setup_gate.py")
        self.client = anthropic.Anthropic(api_key=key, timeout=120.0, max_retries=2)
        self.model = model
        self.system = SYSTEM.format(level=level)
        self.usage = {"input": 0, "output": 0}  # running token totals, for cost checks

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
        u = resp.usage
        self.usage["input"] += u.input_tokens + (u.cache_read_input_tokens or 0) + (u.cache_creation_input_tokens or 0)
        self.usage["output"] += u.output_tokens
        log.info("%s call: %d in / %d out tokens", model_cls.__name__, u.input_tokens, u.output_tokens)
        if resp.stop_reason == "refusal" or resp.parsed_output is None:
            raise RuntimeError(f"No usable response (stop_reason={resp.stop_reason})")
        return resp.parsed_output

    def ping(self) -> None:
        """Cheap connectivity + auth check."""
        self.client.with_options(timeout=10.0, max_retries=0).models.retrieve(self.model)

    def generate_section(
        self, category: Category, theme: str, focus: list[str], avoid: list[str], previous: Section | None = None,
        missed: list[str] | None = None, recent: list[str] | None = None, shared: dict | None = None,
    ) -> Section:
        """focus = concepts that must come up again; avoid = mastered concepts; previous = a section to vary;
        shared = reading only: {"title", "text", "asked"}, a text the learner already read, to ask a new question on."""
        n = SECTION_ITEMS[category]
        parts = [GEN_INSTRUCTIONS[category], f"Write exactly {n} item(s). " + COMMON, f"Theme for the whole exam: {theme}."]
        if shared:
            previous = None
            parts.append(
                "Do NOT write a new text. The learner already read the text below in an earlier session. Copy it "
                f"UNCHANGED into 'text', use the title {shared.get('title', '')!r}, and ask a NEW question about a "
                "different part or detail than these earlier questions: " + " | ".join(shared.get("asked", [])) +
                "\n<text>\n" + shared["text"] + "\n</text>"
            )
        if previous is not None:
            parts.append(
                "This is a VARIATION of the section below, which the learner already saw. Test the SAME concepts "
                "(same concept tags, same item types) but with completely new sentences" +
                (" and a new text" if category == "reading" else "") +
                ", new distractors and a different correct option, so remembering the old answers does not help. "
                "Do not reuse any sentence from it.\n<previous_section>\n"
                + json.dumps(previous.model_dump(), ensure_ascii=False) + "\n</previous_section>"
            )
            if missed:
                parts.append("The learner got these wrong last time, so make them a little more central: " + "; ".join(missed) + ".")
        else:
            if focus:
                parts.append(
                    "The learner has not yet got these concepts right several times in a row, so each of them MUST "
                    "be tested again (use these exact tags), in new sentences: " + "; ".join(focus) + "."
                )
            n_new = max(0, n - len(focus))
            if n_new:
                parts.append(f"Fill the other {n_new} item(s) with concepts suited to the theme.")
            if avoid:
                parts.append("The learner has mastered these; don't use them as concepts: " + "; ".join(avoid) + ".")
            if recent:
                parts.append("These were tested in the last day; don't use them as the new concepts: "
                             + "; ".join(recent) + ".")
        prompt = "\n\n".join(parts)
        sec = self._parse(prompt, Section, effort="low")
        bad = umlaut_type_items(sec)
        if bad:  # one retry; if it still slips through, grading accepts ae/oe/ue instead
            log.info("%s: type item(s) with umlaut answers %s; regenerating", category, bad)
            fix = ("Your previous attempt broke the UMLAUT RULE: these 'type' items had answers with ä/ö/ü: "
                   + "; ".join(bad) + ". Write the section again and make those items 'choice' items "
                   f"(exactly {N_OPTIONS} options) or pick answers without umlauts.")
            try:
                retry = self._parse(prompt + "\n\n" + fix, Section, effort="low")
                if len(umlaut_type_items(retry)) < len(bad):
                    sec = retry
            except Exception:
                log.warning("Umlaut retry failed; keeping the first version", exc_info=True)
        return sec

    def judge(self, checks: list[tuple[int, str, object, str]]) -> Verdicts:
        """checks = [(index, category, ExamItem, learner_answer)]"""
        blocks = []
        for i, cat, it, ans in checks:
            lines = [f'<item index="{i}" type="{it.kind}" section="{cat}">', f"instruction: {it.instruction}"]
            if it.kind == "translate":
                lines.append(f"German heard: {it.prompt}")
                lines.append(f"reference translation: {it.answer}")
            elif it.kind == "choice":
                lines += [f"task: {it.prompt}", f"options: {' | '.join(it.options)}", f"answer key: {it.answer}"]
            elif it.kind == "speak":
                lines += [f"scene: {it.prompt}", f"other person said: {it.heard_de}", f"model reply: {it.answer}"]
            if it.criteria_en:
                lines.append(f"full marks need: {it.criteria_en}")
            else:
                lines += [f"task: {it.prompt}", f"answer key: {it.answer}", f"also accepted: {', '.join(it.accept) or '-'}"]
            lines += [f"learner: {ans or '(no answer)'}", "</item>"]
            blocks.append("\n".join(lines))
        return self._parse(JUDGE.format(items="\n\n".join(blocks)), Verdicts, effort="medium")

    def word_quiz(self, words: list[tuple[str, str]]) -> "WordQuiz":
        """words = [(word or phrase the learner marked, the sentence it was in)] -> a short multiple-choice quiz."""
        listing = "\n".join(f"- {w}  (seen in: {ctx})" if ctx else f"- {w}" for w, ctx in words)
        prompt = (
            "The learner marked these German words and phrases as unknown during today's exams. Write a SIMPLE "
            "vocabulary quiz on them: one 'choice' item per word, in the order given. About two thirds: 'prompt' is "
            "a short, new, easy German sentence using the word (word shown in it as written), instruction 'What does "
            "the marked word mean here?', options = 4 short English meanings. The rest: 'prompt' is an English "
            "meaning, instruction 'Pick the German word', options = 4 German words (distractors may be other words "
            "from the list). concept = the word as marked. answer copied exactly from the options. Distractors "
            f"must be clearly wrong but plausible. Exactly {N_OPTIONS} options each. explanation_en: 2-3 sentences "
            "with the meaning, a typical use and, for a verb with a fixed preposition or case, the full pattern "
            "(e.g. sich an etwas (Akk.) gewöhnen). options_en: what each wrong option means. When the prompt is "
            "German: breakdown (chunk = English) and translation_en of that sentence. chart: 'none' unless the word "
            "is an article, pronoun or preposition. hint: empty. Use the sense the word had in the sentence it was "
            "seen in.\n\n" + listing
        )
        return self._parse(prompt, WordQuiz, effort="low")

    def word_meaning(self, word: str, sentence: str, text: str) -> WordMeaning:
        """What a word the learner right-clicked means in the sentence it stands in."""
        prompt = (
            f"The learner right-clicked the German word «{word}» in the sentence below and wants to know what it "
            "means IN THIS SENTENCE, not its most common dictionary meaning. Look at the whole sentence first: if "
            "the word is part of a separable verb (e.g. 'schlägt … vor' = vorschlagen = to suggest, not schlagen = "
            "to hit), a reflexive verb, a verb with a fixed preposition, a set phrase or an idiom, explain the whole "
            "unit. Keep it short and plain. This text may be an exam question: explain only this word; never say "
            "what fills a gap (___) or what the answer to a question is.\n\n"
            f"<sentence>{sentence}</sentence>"
            + (f"\n<whole_text>{text}</whole_text>" if text.strip() != sentence.strip() else "")
        )
        return self._parse(prompt, WordMeaning, effort="low")
