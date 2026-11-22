"""Live API check (costs a few cents): generates one task per category and grades a sample answer."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from german_gate.claude_client import ClaudeTutor  # noqa: E402
from german_gate.config import load_config  # noqa: E402
from german_gate.models import CATEGORIES  # noqa: E402

cfg = load_config()
tutor = ClaudeTutor(cfg["model"], cfg["level"], cfg["topics"])
tutor.ping()
print("auth ok, model", cfg["model"])
tasks = {}
for cat in CATEGORIES:
    t0 = time.time()
    tasks[cat] = tutor.generate(cat, ["Dativ nach mit"], [])
    print(f"\n[{cat}] {time.time() - t0:.1f}s\n{tasks[cat].model_dump_json(indent=1)[:600]}")
t0 = time.time()
g = tutor.grade("writing", tasks["writing"].model_dump_json(), "Hallo, ich habe gestern nach Berlin gefahren mit mein Freund. Es war sehr schön und wir haben viel gesehen.")
print(f"\n[grade] {time.time() - t0:.1f}s\n{g.model_dump_json(indent=1)}")

from german_gate import bank, models  # noqa: E402

q = models.QuizTask.model_validate(bank.load_bank()["grammar"][2])
checks = [
    (1, q.items[1], "Ich muss den Kunden heute noch anrufen"),  # valid alternative -> should be correct
    (0, q.items[0], "Obwohl es regnet, wir gehen spazieren"),  # wrong verb position -> should be wrong
]
t0 = time.time()
v = tutor.judge_quiz("grammar", checks)
print(f"\n[judge] {time.time() - t0:.1f}s\n{v.model_dump_json(indent=1)}")
