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
progress.READING_PATH = tmp / "reading.json"

for m in (models.Section, models.Verdicts, models.WordQuiz):
    to_json_output_format(m)
print("schemas ok")

# --- bank: every item well-formed
data = bank.load_bank()
for cat in models.CATEGORIES:
    secs = [models.Section.model_validate(s) for s in data["reading"]] if cat == "reading" else None
    items = [i for s in secs for i in s.items] if secs else [models.ExamItem.model_validate(i) for i in data[cat]]
    assert len(items) >= models.SECTION_ITEMS[cat], cat
    for it in items:
        assert it.kind in models.SECTION_KINDS[cat], (cat, it.kind)
        assert it.concept.strip(), it.prompt
        if it.kind == "choice":
            assert len(it.options) == models.N_OPTIONS and it.answer in it.options and len(set(it.options)) == models.N_OPTIONS, it.prompt
        if it.kind == "speak":
            assert it.heard_de, it.prompt
    print(f"bank ok: {cat} ({len(items)} items)")

# --- sampling: 6 per section, a retry avoids the previous prompts
e1 = bank.sample_exam("Alltag", 1)
assert all(len(e1.sections[c].items) == models.SECTION_ITEMS[c] for c in models.CATEGORIES)
assert len(list(e1.items())) == models.EXAM_ITEMS == 6
e2 = bank.sample_exam("Alltag", 2, e1)
for c in ("vocabulary", "grammar", "listening"):
    assert not {i.prompt for i in e1.sections[c].items} & {i.prompt for i in e2.sections[c].items}, c
assert models.Exam.from_json(e1.to_json()).to_json() == e1.to_json()
print("sampling ok")

# --- grading: perfect answers pass offline; 2 wrong of 6 = 66.7% passes at 66.6, 3 wrong (50%) fails
perfect = {i: it.answer for i, _, it in e1.items()}
res = grading.grade_exam(e1, perfect, tutor=None)
s = grading.summarize(res, 66.6)
assert s["correct"] == 6 and s["passed"], [(r.item.prompt, r.answer) for r in res if not r.correct]
choice_idx = [i for i, _, it in e1.items() if it.kind in ("choice", "type")]  # vocabulary, grammar, reading
assert len(choice_idx) == 3
for n_wrong, should_pass in ((2, True), (3, False)):
    ans = dict(perfect)
    for i in choice_idx[:n_wrong]:
        ans[i] = "falsch"
    s = grading.summarize(grading.grade_exam(e1, ans, None), 66.6)
    assert s["passed"] == should_pass, (n_wrong, s["percent"])
# hints: 1 wrong + 1 hint = 83.3 - 4 = 79.3% passes; 2 wrong + 1 hint = 62.7% fails
r1 = grading.grade_exam(e1, {**perfect, choice_idx[0]: "falsch"}, None)
r2 = grading.grade_exam(e1, {**perfect, choice_idx[0]: "falsch", choice_idx[1]: "falsch"}, None)
assert grading.summarize(r1, 66.6, 1, 4)["passed"] and not grading.summarize(r2, 66.6, 1, 4)["passed"]
assert all(it.hint for _, _, it in e1.items() if it.kind != "translate"), "bank items need hints"
# skipped speaking isn't counted
ans = {i: (None if c == "speaking" else a) for (i, c, _), a in zip(e1.items(), perfect.values())}
assert grading.summarize(grading.grade_exam(e1, ans, None), 90)["total"] == 5
# rough offline checks
w = models.ExamItem(kind="write", concept="sich kümmern um", instruction="", prompt="", answer="", accept=["kümmere", "um"], explanation_en="")
assert grading.offline_check(w, "Ich werde mich morgen um den Hund kümmern.")
assert not grading.offline_check(w, "I will take care of the dog.")
assert grading.local_check(e1.sections["grammar"].items[0], "") is False
ch = next(it for _, _, it in e1.items() if it.kind == "choice")
assert grading.local_check(ch, ch.answer) is True
assert grading.local_check(ch, "falsch") is None and grading.offline_check(ch, "falsch") is False
# partial credit: one typo on a longer type-in = half marks offline; not on short endings
t = models.ExamItem(kind="type", concept="x", instruction="", prompt="", answer="trotzdem", explanation_en="")
assert grading.offline_score(t, "trotzdem") == 1 and grading.offline_score(t, "trozdem") == 0.5
assert grading.offline_score(t, "deshalb") == 0
end = models.ExamItem(kind="type", concept="x", instruction="", prompt="", answer="en", explanation_en="")
assert grading.offline_score(end, "em") == 0
assert grading.one_typo("trotzdme", "trotzdem") and not grading.one_typo("abc", "xyz")
half = [models.ItemResult("writing", w, "x", False, score=0.5)] + [models.ItemResult("vocabulary", ch, "x", True)] * 3
sh = grading.summarize(half, 90)
assert sh["correct"] == 3.5 and abs(sh["percent"] - 87.5) < 1e-9 and sh["by_cat"]["writing"] == [0.5, 1]


class FakeTutor:
    def judge(self, checks):
        return models.Verdicts(verdicts=[models.ItemVerdict(index=i, score=0.5, note="half") for i, *_ in checks])


ans = dict(perfect)
wi = next(i for i, c, _ in e1.items() if c == "writing")
ans[wi] = "irgendwas"
ci = choice_idx[0]
ans[ci] = "falsch"
rr = {r.item.prompt: r for r in grading.grade_exam(e1, ans, FakeTutor())}
items_by_i = {i: it for i, _, it in e1.items()}
assert rr[items_by_i[wi].prompt].score == 0.5 and not rr[items_by_i[wi].prompt].correct
assert rr[items_by_i[ci].prompt].score == 0, "no half marks on multiple choice"
print("grading ok")

# --- progress: concept streaks, theme passes, variation planning
cfg = dict(DEFAULTS)
ex = models.Exam(cfg["themes"][0], 1, "claude", e1.sections)
item = ex.sections["vocabulary"].items[0]
for ok in (True, True, False, True, True, True):
    progress.record_exam(ex, [models.ItemResult("vocabulary", item, "x", ok)], 0, 1, False, True)
assert item.concept in progress.open_concepts("vocabulary", 4)
# just asked, so it rests and isn't forced back yet, and new concepts are told to avoid it
assert item.concept not in progress.open_concepts("vocabulary", 4, rest_seconds=3600)
assert item.concept in progress.recent_concepts("vocabulary", 3600)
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
# half marks leave a concept streak alone, a wrong answer resets it
key_item = ex.sections["grammar"].items[0]
for sc in (1.0, 1.0, 0.5):
    progress.record_exam(ex, [models.ItemResult("grammar", key_item, "x", sc == 1, score=sc)], 0, 1, False, True)
with progress._conn() as c:
    assert c.execute("SELECT streak FROM concepts WHERE key=?", (progress.concept_key(key_item.concept),)).fetchone()[0] == 2

# marked words: one row per word per day, unmark removes it, quizzes counted
progress.mark_word("Wecker,", "Mein Wecker klingelt um sechs.")
progress.mark_word("wecker", "again")
progress.mark_word("in Ruhe", "Ich frühstücke in Ruhe.")
assert progress.marked_words_24h() == [("Wecker", "Mein Wecker klingelt um sechs."), ("in Ruhe", "Ich frühstücke in Ruhe.")]
progress.unmark_word("IN RUHE")
assert [w for w, _ in progress.marked_words_24h()] == ["Wecker"]
assert progress.word_quizzes_last_24h() == 0
progress.record_word_quiz(3, 4)
assert progress.word_quizzes_last_24h() == 1
print("progress ok")

# --- shared reading: the day's 2 sessions read the same text, each with a new question
assert progress.shared_reading(2) is None
s1 = bank.sample_exam("Alltag", 1)
progress.note_reading(s1)
pin = progress.shared_reading(2)
assert pin and pin["text"] == s1.sections["reading"].text and pin["sessions"] == 1
s2 = bank.sample_exam("Alltag", 1, None, pin)
assert s2.sections["reading"].text == s1.sections["reading"].text
assert s2.sections["reading"].items[0].prompt != s1.sections["reading"].items[0].prompt
b = exams.ExamBuilder({**DEFAULTS, "sessions_per_day": 2}, None)
assert b._shared_reading(1, None)["text"] == pin["text"]
progress.note_reading(s2)
assert progress.shared_reading(2) is None, "a 3rd session gets a new text"
retry = b._shared_reading(2, s2)  # a retry inside a session keeps its text and knows both earlier questions
assert retry["text"] == pin["text"] and len(retry["asked"]) == 2
print("shared reading ok")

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
from german_gate import charts  # noqa: E402

c = models.ExamItem(kind="choice", concept="x", instruction="", prompt="", answer="", explanation_en="",
                    chart="definite_article", chart_case="dat", chart_gender="f")
ch = charts.chart_for(c)
assert ch["hl"] == {(3, 2)} and ch["rows"][2][2] == "der", ch
c.chart, c.chart_case = "personal_pronouns", "akk"
assert charts.chart_for(c)["rows"][0][2] == "mich" and (1, 2) in charts.chart_for(c)["hl"]
c.chart = "none"
assert charts.chart_for(c) is None
for name in charts.CHARTS:
    c.chart, c.chart_case, c.chart_gender = name, "nom", "m"
    charts.chart_for(c)
print("charts ok")
print("ALL OK")
