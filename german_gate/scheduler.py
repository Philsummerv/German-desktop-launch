"""Register / remove the Task Scheduler entries that launch the gate."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from .config import ROOT

TASKS = {
    # Every sign-in (includes boots; Fast Startup still produces a fresh sign-in).
    "GermanGate-Logon": "logon",
    # Unlock after sleep/lock, leaving Modern Standby (Kernel-Power 507) and resume from hibernate.
    "GermanGate-Wake": "wake",
}


def _user() -> str:
    return f"{os.environ.get('USERDOMAIN', '')}\\{os.environ['USERNAME']}".lstrip("\\")


def _event(provider: str, event_id: int) -> str:
    q = (
        f"<QueryList><Query Id=\"0\" Path=\"System\"><Select Path=\"System\">"
        f"*[System[Provider[@Name='{provider}'] and EventID={event_id}]]</Select></Query></QueryList>"
    )
    return f"<EventTrigger><Enabled>true</Enabled><Subscription>{escape(q)}</Subscription></EventTrigger>"


def _xml(trigger: str) -> str:
    user = escape(_user())
    if trigger == "logon":
        triggers = f"<LogonTrigger><Enabled>true</Enabled><UserId>{user}</UserId></LogonTrigger>"
    else:
        triggers = (
            f"<SessionStateChangeTrigger><Enabled>true</Enabled><StateChange>SessionUnlock</StateChange>"
            f"<UserId>{user}</UserId></SessionStateChangeTrigger>"
            + _event("Microsoft-Windows-Kernel-Power", 507)
            + _event("Microsoft-Windows-Power-Troubleshooter", 1)
        )
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    launcher = ROOT / "run_gate.pyw"
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>German practice gate ({trigger})</Description></RegistrationInfo>
  <Triggers>{triggers}</Triggers>
  <Principals>
    <Principal id="Author"><UserId>{user}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>4</Priority>
    <IdleSettings><StopOnIdleEnd>false</StopOnIdleEnd><RestartOnIdle>false</RestartOnIdle></IdleSettings>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>"{escape(str(pythonw))}"</Command>
      <Arguments>"{escape(str(launcher))}" --trigger {trigger}</Arguments>
      <WorkingDirectory>{escape(str(ROOT))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>"""


def install() -> list[str]:
    msgs = []
    for name, trigger in TASKS.items():
        with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False, encoding="utf-16") as f:
            f.write(_xml(trigger))
            path = f.name
        r = subprocess.run(["schtasks", "/Create", "/TN", name, "/XML", path, "/F"], capture_output=True, text=True)
        os.unlink(path)
        msgs.append(f"{name}: {(r.stdout or r.stderr).strip()}")
        if r.returncode != 0:
            raise RuntimeError("\n".join(msgs))
    return msgs


def uninstall() -> list[str]:
    msgs = []
    for name in TASKS:
        r = subprocess.run(["schtasks", "/Delete", "/TN", name, "/F"], capture_output=True, text=True)
        msgs.append(f"{name}: {(r.stdout or r.stderr).strip()}")
    return msgs
