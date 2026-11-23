"""Live API check (costs some cents): generates one section of each kind, a variation, and judges sample answers."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from german_gate import grading, progress  # noqa: E402
from german_gate.claude_client import ClaudeTutor  # noqa: E402
from german_gate.config import load_config  # noqa: E402
from german_gate.models import CATEGORIES, ITEMS_PER_SECTION, N_OPTIONS, SECTION_KINDS  # noqa: E402

cfg = load_config()
tutor = ClaudeTutor(cfg["model"], progress.current_level(cfg))
tutor.ping()
print("auth ok, model", cfg["model"])
theme = cfg["themes"][0]
secs = {}
for cat in CATEGORIES:
    t0 = time.time()
    focus = ["schon", "noch nicht"] if cat == "vocabulary" else []
    sec = tutor.generate_section(cat, theme, focus, [])
    secs[cat] = sec
    problems = []
    if len(sec.items) != ITEMS_PER_SECTION:
        problems.append(f"{len(sec.items)} items")
    for it in sec.items:
        if it.kind not in SECTION_KINDS[cat]:
            problems.append(f"kind {it.kind}")
        if it.kind == "choice" and (len(it.options) != N_OPTIONS or it.answer not in it.options):
            problems.append(f"bad options: {it.prompt}")
    print(f"\n[{cat}] {time.time() - t0:.1f}s  {sec.title}  problems: {problems or 'none'}")
    for it in sec.items:
        print(f"  - ({it.kind}, {it.concept}) {it.heard_de or it.prompt}  ->  {it.answer}")

t0 = time.time()
var = tutor.generate_section("vocabulary", theme, [], [], secs["vocabulary"], ["schon"])
print(f"\n[variation] {time.time() - t0:.1f}s")
for a, b in zip(secs["vocabulary"].items, var.items):
    print(f"  {a.concept:>20}: {a.prompt}\n  {b.concept:>20}: {b.prompt}")

w = secs["writing"].items[0]
checks = [
    (0, "writing", w, w.answer),
    (1, "writing", w, "Ich habe gestern nach Berlin gefahren."),
    (2, "listening", secs["listening"].items[0], secs["listening"].items[0].answer),
]
t0 = time.time()
v = tutor.judge(checks)
print(f"\n[judge] {time.time() - t0:.1f}s\n{v.model_dump_json(indent=1)}")
assert grading.local_check(secs["vocabulary"].items[0], secs["vocabulary"].items[0].answer) is not False

# Cost of this run, and an estimate for one exam try (6 sections + 1 grading call; this test made 8 calls).
PRICES = {"claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0), "claude-haiku-5-5": (0.10, 0.50)}
pin, pout = PRICES.get(cfg["model"], (0, 0))
cost = (tutor.usage["input"] * pin + tutor.usage["output"] * pout) / 1e6
print(f"\n[usage] {tutor.usage['input']} input + {tutor.usage['output']} output tokens = ${cost:.3f} for 8 calls"
      f"  ->  about ${cost * 7 / 8:.3f} per exam try with {cfg['model']}")
