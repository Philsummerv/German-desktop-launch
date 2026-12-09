"""Render every screen in --dev mode with a bank exam and save screenshots: python tests/ui_smoke.py [outdir]"""
import sys
import tempfile
import time
from concurrent.futures import Future
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import ImageGrab  # noqa: E402

from german_gate import bank, lockdown, progress, ui  # noqa: E402
from german_gate.config import load_config  # noqa: E402
from german_gate.models import CATEGORIES  # noqa: E402

tmp = Path(tempfile.mkdtemp())
progress.DB_PATH = tmp / "progress.db"  # keep test runs out of the real progress DB
progress.LAST_EXAM_PATH = tmp / "last_exam.json"
progress.READING_PATH = tmp / "reading.json"

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
errors = []
lockdown.set_dpi_aware()
cfg = load_config()
app = ui.GateApp(cfg, dev=True)
app.root.attributes("-topmost", True)  # screenshots grab the screen, so keep the window in front
app.root.report_callback_exception = lambda *a: errors.append(a)


class FakeTranscriber:
    def transcribe(self, a):
        return "Nein, ich bin noch nicht fertig", 0.8


app.transcriber = FakeTranscriber()


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        app.root.update()
        time.sleep(0.02)


def shot(name):
    pump(0.4)
    r = app.root
    x, y, w, h = r.winfo_rootx(), r.winfo_rooty(), r.winfo_width(), r.winfo_height()
    ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True).save(OUT / f"{name}.png")


def run_attempt(exam, n_wrong, hints=None):
    """Walk through all six sections, then answer: all correct except the first n_wrong choice items."""
    app.use_exam(exam)
    app.hints_used = set(hints or ())
    for k, cat in enumerate(CATEGORIES):
        pump(3 if cat in ("listening", "speaking") else 0.5)
        assert cat in app.sections, cat
        if exam.attempt == 1:
            shot(f"{k + 1}_{cat}")
        app.sec_index += 1
        app.show_section()
    wrong = [i for i, _, it in exam.items() if it.kind in ("choice", "type")][:n_wrong]
    for i, cat, it in exam.items():
        ans = "falsch" if i in wrong else it.answer
        if cat == "speaking":
            f = Future()
            f.set_result(ans)
            app.speech[i] = f
        else:
            app.answers[i] = ans
    app.submit_exam()
    pump(2)


def screen_text():
    return " ".join(w.cget("text") for w in app.body.winfo_children() if isinstance(w, (ui.tk.Button, ui.tk.Label)))


tries = cfg["max_tries"]
cfg["max_tries"] = 2  # check the retry screen too, whatever the live setting is
exam = bank.sample_exam(cfg["themes"][0], 1)
# the full explanation block (other options, sentence breakdown, chart) on the first wrong item
v = exam.sections["vocabulary"].items[0]
v.options_en = [f"{o}: test meaning, does not fit here." for o in v.options if o != v.answer]
v.breakdown = ["Ich warte = I am waiting", "*auf* den Bus = for the bus"]
v.translation_en = "I am waiting for the bus."
v.chart, v.chart_case, v.chart_gender = "definite_article", "akk", "m"
run_attempt(exam, n_wrong=2, hints={0})  # 4/6 - one 4% hint = 62.7%: fails at 66.6
shot("7_result_fail_retry")
assert "Versuch 2" in screen_text()
labels = [w.cget("text") for w in app.body.winfo_children() for w in [w, *w.winfo_children()]
          for w in [w, *w.winfo_children()] if isinstance(w, ui.tk.Label)]
app.canvas.yview_moveto(0.45)
shot("7b_explanation_chart")
assert "The other options" in labels and "The whole sentence in English" in labels and "den" in labels, labels

cfg["max_tries"] = 1
e4 = bank.sample_exam(cfg["themes"][0], 1, exam)
run_attempt(e4, n_wrong=3)
shot("8_result_fail_last")
assert "Ein Versuch ist genug" in screen_text() and "Versuch 2" not in screen_text()
cfg["max_tries"] = tries

e_ok = bank.sample_exam(cfg["themes"][0], 2, exam)
app.use_exam(e_ok)
pump(0.5)
hint_btns = [w for box in app.body.winfo_children() for row in box.winfo_children() if isinstance(row, ui.tk.Frame)
             for w in row.winfo_children() if isinstance(w, ui.tk.Button) and "Hinweis" in w.cget("text")]
assert hint_btns, "no hint buttons"
hint_btns[0].invoke()
pump(0.3)
shot("1b_vocabulary_hint")
assert app.hints_used == {0}
used = set(app.hints_used)
run_attempt(e_ok, n_wrong=1, hints=used)
assert any("Hinweis" in w.cget("text") for w in app.body.winfo_children() if isinstance(w, ui.tk.Label)), "penalty line missing"
shot("9_result_pass")

# word marking: clicking a word in a German text marks it and highlights it everywhere
app.use_exam(e_ok)
pump(0.5)
gt = next(t for t in app._gtexts if t.winfo_exists())
first = gt.german_text.split()[0].strip(".,!?")
x, y, _, _ = gt.bbox("1.1")
gt.event_generate("<ButtonRelease-1>", x=x, y=y)
pump(0.2)
assert progress.word_key(first) in app.marked, (first, app.marked)
assert gt.tag_ranges("marked"), "marked word not highlighted"
shot("1c_marked_word")

# right-click a word: menu with mark / meaning-in-context (fake tutor, no API call)
from german_gate.models import WordMeaning  # noqa: E402


class FakeTutor:
    calls = 0

    def word_meaning(self, word, sentence, text):
        FakeTutor.calls += 1
        return WordMeaning(unit_de="schlägt … vor", base_form="vorschlagen", meaning_en="suggests",
                           note_en="Separable verb: vor goes to the end. schlagen alone means to hit.")


saved_tutor, app.tutor = app.tutor, FakeTutor()
x, y, _, _ = gt.bbox("1.1")
gt.event_generate("<Button-3>", x=x, y=y, rootx=gt.winfo_rootx() + x, rooty=gt.winfo_rooty() + y)
pump(0.2)
assert app._pop is not None and app._pop.winfo_exists(), "right-click menu missing"
btns = [w for w in app._pop.winfo_children() if isinstance(w, ui.tk.Button)]
assert any("Markierung entfernen" in b.cget("text") for b in btns), "already-marked word should offer unmarking"
next(b for b in btns if "Was hei" in b.cget("text")).invoke()
pump(0.5)
labels = [w.cget("text") for f in app._pop.winfo_children() if isinstance(f, ui.tk.Frame) for w in f.winfo_children()
          if isinstance(w, ui.tk.Label)]
assert any("suggests" in t for t in labels), labels
shot("1d_word_meaning")
gt.event_generate("<ButtonRelease-1>", x=x, y=y)  # a click closes the menu without toggling the mark
pump(0.1)
assert app._pop is None and progress.word_key(first) in app.marked
app.tutor = saved_tutor

# word quiz screen (items from the bank, no Claude)
quiz_items = [it for _, _, it in e_ok.items() if it.kind == "choice"][:4]
app.quiz_mode = True
app.render_word_quiz(quiz_items)
pump(0.5)
shot("11_word_quiz")
app.show_word_quiz_result(quiz_items, [quiz_items[0].answer] + [it.options[-1] if it.options[-1] != it.answer else it.options[0] for it in quiz_items[1:]])
pump(0.5)
shot("12_word_quiz_result")
assert progress.word_quizzes_last_24h() == 1

app.show_emergency()
shot("10_emergency")
print("callback errors:", errors or "none")
app.root.destroy()
