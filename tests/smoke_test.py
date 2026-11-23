"""Offline smoke tests: python tests/smoke_test.py [--audio]   (uses a temporary progress DB)"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anthropic.resources.beta.messages.messages import to_json_output_format  # noqa: E402

from german_gate import bank, exams, grading, models, progress, scheduler  # noqa: E402
from german_gate.config import DEFAULTS  # noqa: E402

tmp = Path(tempfile.mkdtemp())
progress.DB_PATH = tmp / "progress.db"
progress.LAST_EXAM_PATH = tmp / "last_exam.json"

for m in (models.Section, models.Verdicts):
    to_json_output_format(m)
print("schemas ok")

# --- bank: every item well-formed
data = bank.load_bank()
for cat in models.CATEGORIES:
    secs = [models.Section.model_validate(s) for s in data["reading"]] if cat == "reading" else None
    items = [i for s in secs for i in s.items] if secs else [models.ExamItem.model_validate(i) for i in data[cat]]
    assert len(items) >= models.ITEMS_PER_SECTION, cat
    for it in items:
        assert it.kind in models.SECTION_KINDS[cat], (cat, it.kind)
        assert it.concept.strip(), it.prompt
        if it.kind == "choice":
            assert len(it.options) == models.N_OPTIONS and it.answer in it.options and len(set(it.options)) == 6, it.prompt
        if it.kind == "speak":
            assert it.heard_de, it.prompt
    print(f"bank ok: {cat} ({len(items)} items)")

# --- sampling: 6 per section, a retry avoids the previous prompts
e1 = bank.sample_exam("Alltag", 1)
assert all(len(e1.sections[c].items) == 4 for c in models.CATEGORIES)
assert len(list(e1.items())) == 24
e2 = bank.sample_exam("Alltag", 2, e1)
for c in ("vocabulary", "grammar", "listening"):
    assert not {i.prompt for i in e1.sections[c].items} & {i.prompt for i in e2.sections[c].items}, c
assert models.Exam.from_json(e1.to_json()).to_json() == e1.to_json()
print("sampling ok")

# --- grading: perfect answers pass offline; 2 wrong of 24 = 91.7% passes, 3 wrong (87.5%) fails
perfect = {i: it.answer for i, _, it in e1.items()}
res = grading.grade_exam(e1, perfect, tutor=None)
s = grading.summarize(res, 90)
assert s["correct"] == 24 and s["passed"], [(r.item.prompt, r.answer) for r in res if not r.correct]
choice_idx = [i for i, _, it in e1.items() if it.kind == "choice"]
for n_wrong, should_pass in ((2, True), (3, False)):
    ans = dict(perfect)
    for i in choice_idx[:n_wrong]:
        ans[i] = "falsch"
    s = grading.summarize(grading.grade_exam(e1, ans, None), 90)
    assert s["passed"] == should_pass, (n_wrong, s["percent"])
# hints: 2 wrong + 1 hint = 91.7 - 1.5 = 90.2% passes; 2 wrong + 2 hints = 88.7% fails
ans = dict(perfect)
for i in choice_idx[:2]:
    ans[i] = "falsch"
r2 = grading.grade_exam(e1, ans, None)
assert grading.summarize(r2, 90, 1, 1.5)["passed"] and not grading.summarize(r2, 90, 2, 1.5)["passed"]
assert all(it.hint for _, _, it in e1.items() if it.kind != "translate"), "bank items need hints"
# skipped speaking isn't counted
ans = {i: (None if c == "speaking" else a) for (i, c, _), a in zip(e1.items(), perfect.values())}
assert grading.summarize(grading.grade_exam(e1, ans, None), 90)["total"] == 20
# rough offline checks
w = models.ExamItem(kind="write", concept="sich kümmern um", instruction="", prompt="", answer="", accept=["kümmere", "um"], explanation_en="")
assert grading.offline_check(w, "Ich werde mich morgen um den Hund kümmern.")
assert not grading.offline_check(w, "I will take care of the dog.")
assert grading.local_check(e1.sections["grammar"].items[0], "") is False
ch = next(it for _, _, it in e1.items() if it.kind == "choice")
assert grading.local_check(ch, ch.answer) is True
assert grading.local_check(ch, "falsch") is None and grading.offline_check(ch, "falsch") is False
print("grading ok")

# --- progress: concept streaks, theme passes, variation planning
cfg = dict(DEFAULTS)
ex = models.Exam(cfg["themes"][0], 1, "claude", e1.sections)
item = ex.sections["vocabulary"].items[0]
for ok in (True, True, False, True, True, True):
    progress.record_exam(ex, [models.ItemResult("vocabulary", item, "x", ok)], 0, 1, False, True)
assert item.concept in progress.open_concepts("vocabulary", 4)
progress.record_exam(ex, [models.ItemResult("vocabulary", item, "x", True)], 0, 1, False, True)
assert item.concept not in progress.open_concepts("vocabulary", 4)
assert item.concept in progress.mastered_concepts("vocabulary", 4)

assert progress.current_theme(cfg["themes"], 20) == cfg["themes"][0]
for _ in range(20):
    progress.record_exam(ex, [], 36, 36, True, False)
assert progress.theme_passes(cfg["themes"][0]) == 20
assert progress.current_theme(cfg["themes"], 20) == cfg["themes"][1]
bank_ex = models.Exam(cfg["themes"][1], 1, "bank", e1.sections)
progress.record_exam(bank_ex, [], 36, 36, True, False)
assert progress.theme_passes(cfg["themes"][1]) == 0, "offline passes must not count"

failed = models.Exam(cfg["themes"][1], 4, "claude", e1.sections)
progress.save_last_exam(failed, failed=True, missed={"vocabulary": ["schon"]})
p = exams.plan(cfg)
assert p["previous"] is not None and p["missed"]["vocabulary"] == ["schon"] and p["key"].startswith("var|")
progress.save_last_exam(failed, failed=False, missed={})
assert exams.plan(cfg)["previous"] is None
assert progress.sessions_last_24h() == 0
progress.mark_done()
progress.mark_done()
assert progress.sessions_last_24h() == 2
print("progress ok")

xml = scheduler._xml("wake")
assert "Kernel-Power" in xml and "SessionUnlock" in xml
print("scheduler xml ok")

if "--audio" in sys.argv:
    import time

    import numpy as np

    from german_gate import audio
    from german_gate.stt import Transcriber

    text = data["listening"][0]["prompt"]
    t0 = time.time()
    a = audio.synthesize_lines([("A", text)], exams.voices_for(text, cfg["voices"]), shuffle=False)
    print(f"tts ok: {len(a) / audio.TTS_RATE:.1f}s audio in {time.time() - t0:.1f}s")
    a16 = np.interp(np.linspace(0, len(a), int(len(a) * 16000 / 24000), endpoint=False), np.arange(len(a)), a).astype(np.float32)
    tr = Transcriber(cfg["whisper_model"])
    t0 = time.time()
    print(f"stt ok ({time.time() - t0:.1f}s): {tr.transcribe(a16)[0]}")
print("ALL OK")
