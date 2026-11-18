"""Shows the real fullscreen lock for a few seconds, screenshots all monitors, then exits by itself."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import ImageGrab  # noqa: E402

from german_gate import bank, lockdown, ui  # noqa: E402
from german_gate.config import load_config  # noqa: E402

out = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
lockdown.set_dpi_aware()
app = ui.GateApp(load_config(), dev=False)
app.source = ui.TaskSource(None, [])
app.render_task("writing", bank.pick("writing"), "bank")
app.root.after(2500, lambda: ImageGrab.grab(all_screens=True).save(out / "lock_all_screens.png"))
app.root.after(4000, app.quit)  # quit() restores everything and exits the process
app.run()
