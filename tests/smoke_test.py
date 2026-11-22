"""Offline smoke tests: python tests/smoke_test.py [--audio]"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anthropic.resources.beta.messages.messages import to_json_output_format  # noqa: E402

from german_gate import bank, models, quiz, scheduler  # noqa: E402

for name, m in {**models.TASK_MODELS, "grade": models.Grade}.items():
    to_json_output_format(m)
    print(f"schema ok: {name}")

bank_data = bank.load_bank()
for cat in models.CATEGORIES:
    for item in bank_data[cat]:
        models.TASK_MODELS[cat].model_validate(item)
    print(f"bank ok: {cat} ({len(bank_data[cat])} items)")

fit = models.ReadingTask.model_validate(bank_data["reading"][0])
assert bank.grade("reading", fit, "Man kann eine Woche keine Abendkurse buchen").passed
assert not bank.grade("reading", fit, "Die Sauna ist offen").passed
w = models.WritingTask.model_validate(bank_data["writing"][0])
assert not bank.grade("writing", w, "Hallo ich kann nicht").passed
good = (
    "Liebe Frau Weber, leider kann ich morgen nicht zu unserem Treffen kommen, weil ich krank bin. Ich habe "
    "Fieber und muss zu Hause bleiben. Können wir uns vielleicht am Donnerstag um zehn Uhr treffen? Soll ich "
    "für das Treffen etwas vorbereiten? Ich kann die Präsentation mitbringen, wenn Sie möchten. Viele Grüße"
)
assert bank.grade("writing", w, good).passed
assert not bank.grade("writing", w, "Dear Ms Weber, I cannot come tomorrow because I am sick. " * 3).passed
sp = models.SpeakingTask.model_validate(bank_data["speaking"][0])
assert bank.grade_speaking(sp, good, 45).passed
assert not bank.grade_speaking(sp, "ja", 3).passed
assert all(s["heard_de"] for s in bank_data["speaking"])

for cat in models.QUIZ_CATEGORIES:
    for item in bank_data[cat]:
        q = models.QuizTask.model_validate(item)
        assert len(q.items) == 5, q.title
        for it in q.items:
            if it.kind == "choice":
                assert it.answer in it.options and len(set(it.options)) == len(it.options), (q.title, it.prompt)
        perfect = [it.answer for it in q.items]
        assert quiz.local_check(q, perfect) == [True] * 5, q.title
        assert quiz.build_grade(q, perfect, [True] * 5, {}).passed
gq = models.QuizTask.model_validate(bank_data["grammar"][0])
answers = [it.answer for it in gq.items]
answers[0] = "morgen muss ich zum arzt gehen."  # case + full stop don't matter
answers[2] = "-en"
assert quiz.local_check(gq, answers)[0] is True and quiz.local_check(gq, answers)[2] is True
answers[1] = "Ich bleibe zu Hause weil ich habe Fieber"  # wrong order -> needs a judge, counts wrong offline
assert quiz.local_check(gq, answers)[1] is None
answers[3] = "älterer"
answers[4] = "dem"
res = quiz.build_grade(gq, answers, [True, False, True, False, False], {})
assert not res.passed and res.score == 40 and "Wechselpräposition" in res.mistakes

lt = models.ListeningTask.model_validate(bank_data["listening"][0])
assert len(lt.sentences) == 3
assert bank.grade_translation(lt, [s.en for s in lt.sentences]).passed
assert not bank.grade_translation(lt, ["I like dogs", "Hello", "Where is the station"]).passed
print("offline grading ok")

xml = scheduler._xml("wake")
assert "Kernel-Power" in xml and "SessionUnlock" in xml
print("scheduler xml ok")

if "--audio" in sys.argv:
    import time

    from german_gate import audio
    from german_gate.config import load_config
    from german_gate.stt import Transcriber

    cfg = load_config()
    item = bank_data["listening"][0]
    t0 = time.time()
    a = audio.synthesize_lines([("A", s["de"]) for s in item["sentences"]], cfg["voices"], shuffle=False)
    print(f"tts ok: {len(a) / audio.TTS_RATE:.1f}s audio in {time.time() - t0:.1f}s")
    # resample 24k -> 16k for whisper
    import numpy as np

    a16 = np.interp(np.linspace(0, len(a), int(len(a) * 16000 / 24000), endpoint=False), np.arange(len(a)), a).astype(np.float32)
    tr = Transcriber(cfg["whisper_model"])
    t0 = time.time()
    text, conf = tr.transcribe(a16)
    print(f"stt ok ({time.time() - t0:.1f}s, conf {conf:.2f}): {text}")
print("ALL OK")
