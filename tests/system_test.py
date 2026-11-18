"""Checks Windows integration and reverts everything it touches."""
import sys
import time
import winreg
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from german_gate import lockdown, scheduler  # noqa: E402


def taskmgr_value():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, lockdown._POLICY_KEY) as k:
            return winreg.QueryValueEx(k, "DisableTaskMgr")[0]
    except FileNotFoundError:
        return None


if lockdown.task_manager_lock_available():
    before = taskmgr_value()
    lockdown.disable_task_manager()
    assert taskmgr_value() == 1, "task manager not disabled"
    lockdown.restore_task_manager()
    assert taskmgr_value() == before, f"not restored: {taskmgr_value()} != {before}"
    print("task manager toggle ok (restored to", before, ")")
else:
    lockdown.disable_task_manager()  # must fail quietly, not raise
    print("task manager lock not granted yet (setup step 5) - skipped")

kb = lockdown.KeyboardBlocker()
kb.start()
time.sleep(0.5)
assert kb._tid, "hook thread did not start"
kb.stop()
print("keyboard hook installed + removed ok")

assert lockdown.acquire_single_instance()
print("virtual screen", lockdown.virtual_screen(), "primary", lockdown.primary_size())

if "--schedule" in sys.argv:
    for m in scheduler.install():
        print(m)
    for m in scheduler.uninstall():
        print(m)
print("SYSTEM OK")
