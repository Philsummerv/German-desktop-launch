"""Display changes at sign-in/wake must not leave the gate shifted (no lock, no keyboard block).

Simulates (1) Windows moving/resizing the gate window and (2) a monitor disconnecting and reconnecting,
and checks the window covers every screen again and the card is centred on the primary monitor.
Run: .venv/Scripts/python.exe tests/display_refit_test.py
"""
import ctypes
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from german_gate import lockdown, ui  # noqa: E402
from german_gate.config import load_config  # noqa: E402

lockdown.set_dpi_aware()
app = ui.GateApp(load_config(), dev=True)
root = app.root
root.overrideredirect(True)
app._screens = None
app._fit_screens()
root.update()
hwnd = int(root.wm_frame(), 16)
real_vs, real_ps = lockdown.virtual_screen, lockdown.primary_size


def check(label):
    app._fit_screens()
    root.update()
    vx, vy, vw, vh = lockdown.virtual_screen()
    pw, ph = lockdown.primary_size()
    rect = lockdown.window_rect(hwnd)
    assert rect == (vx, vy, vw, vh), f"{label}: window at {rect}, screens {(vx, vy, vw, vh)}"
    cx = app.card.winfo_rootx() + app.card.winfo_width() // 2
    cy = app.card.winfo_rooty() + app.card.winfo_height() // 2
    assert abs(cx - pw // 2) <= 2 and abs(cy - ph // 2) <= 2, f"{label}: card centre {(cx, cy)}, primary {(pw, ph)}"
    print(f"ok  {label}: window {rect}, card centre {(cx, cy)}")


check("startup")
# 1) Windows shoves the window (as when a monitor goes to sleep under it).
ctypes.windll.user32.SetWindowPos(hwnd, None, 300, 200, 1200, 700, 0x4 | 0x10)  # NOZORDER | NOACTIVATE
root.update()
print("    moved by Windows to", lockdown.window_rect(hwnd))
check("after Windows moved it")
# 2) The external monitor disconnects: only the primary is left...
pw, ph = real_ps()
lockdown.virtual_screen = lambda: (0, 0, pw, ph)
check("external monitor gone")
# ...and reconnects.
lockdown.virtual_screen = real_vs
check("external monitor back")
root.destroy()
print("all display re-fit checks passed")
