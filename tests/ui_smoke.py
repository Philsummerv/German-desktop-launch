"""Render every screen in --dev mode with bank tasks and save screenshots. Needs: pip install pillow"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import ImageGrab  # noqa: E402

from german_gate import bank, lockdown, ui  # noqa: E402

lockdown.set_dpi_aware()
from german_gate.config import load_config  # noqa: E402
from german_gate.models import Grade  # noqa: E402

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
errors = []

ui.progress.record = lambda *a, **k: None  # keep test runs out of the real progress DB
cfg = load_config()
app = ui.GateApp(cfg, dev=True)
app.root.report_callback_exception = lambda *a: errors.append(a)
app.source = ui.TaskSource(None, cfg["voices"])


class FakeTranscriber:
    def transcribe(self, a):
        return "Am Wochenende bin ich mit Freunden wandern gegangen", 0.8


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


pump(0.5)
for i, cat in enumerate(ui.CATEGORIES):
    app.cat_index = i
    app.render_chips()
    app.render_task(cat, bank.pick(cat), "bank")
    pump(3 if cat in ("listening", "speaking") else 0.3)
    shot(f"{i + 1}_{cat}")

q = bank.pick("grammar")
answers = [it.answer for it in q.items]
answers[1] = "Ich bleibe zu Hause weil ich habe Fieber"
app.show_result("grammar", q, "bank", "", app.source.grade("grammar", q, "", answers=answers))
shot("0_grammar_result")

task = bank.pick("writing")
app.show_result("writing", task, "bank", "Ich habe gestern...", Grade(
    passed=False, score=48,
    feedback="Gute Idee, aber: 'Ich habe gestern nach Berlin gefahren' → 'Ich bin gestern nach Berlin gefahren'. "
    "Verbs of motion (fahren, gehen) take 'sein' in the Perfekt.",
    corrected_de="Ich bin gestern nach Berlin gefahren, weil ich meine Freundin besuchen wollte.",
    mistakes=["Perfekt mit sein", "Verbposition im Nebensatz"]))
shot("7_feedback_fail")
app.passed = {c: True for c in app.passed}
app.cat_index = len(ui.CATEGORIES)
app.next_task()
shot("8_finish")
app.show_emergency()
shot("9_emergency")
print("callback errors:", errors or "none")
app.root.destroy()
