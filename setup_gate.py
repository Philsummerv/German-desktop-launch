"""One-time setup. Run in a normal terminal:  .venv\\Scripts\\python.exe setup_gate.py"""
from __future__ import annotations

import getpass
import sys

from german_gate import config


def ask_yes(q: str, default=True) -> bool:
    a = input(f"{q} [{'Y/n' if default else 'y/N'}] ").strip().lower()
    return default if not a else a.startswith("y")


def step_api_key(cfg):
    print("\n1) Anthropic API key")
    if config.get_api_key() and not ask_yes("   A key is already stored. Replace it?", default=False):
        return
    key = getpass.getpass("   Paste API key (hidden): ").strip()
    if not key:
        print("   Skipped - the gate will run in offline mode only.")
        return
    import anthropic

    try:
        anthropic.Anthropic(api_key=key).models.retrieve(cfg["model"])
        print("   Key works.")
    except anthropic.AuthenticationError:
        sys.exit("   That key was rejected. Run setup again.")
    except Exception as e:
        print(f"   Couldn't verify ({e}); storing it anyway.")
    config.set_api_key(key)
    print("   Stored in Windows Credential Manager (service 'GermanGate').")


def step_passphrase(cfg):
    print("\n2) Emergency passphrase  (Ctrl+Shift+F12 on the gate screen, then type it)")
    if cfg.get("passphrase_hash") and not ask_yes("   Already set. Change it?", default=False):
        return
    while True:
        p1 = getpass.getpass("   New passphrase (hidden, 8+ chars): ")
        if len(p1) < 8:
            print("   Too short.")
            continue
        if getpass.getpass("   Repeat: ") != p1:
            print("   Didn't match.")
            continue
        config.set_passphrase(cfg, p1)
        config.save_config(cfg)
        print("   Saved (only a salted hash is stored).")
        return


def step_whisper(cfg):
    print(f"\n3) Downloading the Whisper '{cfg['whisper_model']}' speech model (~500 MB, one time) …")
    from faster_whisper import WhisperModel

    WhisperModel(cfg["whisper_model"], device="cpu", compute_type="int8", download_root=str(config.MODEL_DIR))
    print("   Ready.")


def step_bank_audio(cfg):
    print("\n4) Pre-rendering audio for the offline question bank …")
    from german_gate import audio, bank

    data = bank.load_bank()
    jobs = [(item["situation"], [s["de"] for s in item["sentences"]]) for item in data["listening"]]
    jobs += [(item["heard_de"][:40] + " …", [item["heard_de"]]) for item in data["speaking"] if item.get("heard_de")]
    for name, texts in jobs:
        for text in texts:
            for slow in (False, True):
                audio.synthesize_lines([("A", text)], cfg["voices"], slow=slow, shuffle=False)
        print("   ✓", name)


def step_taskmgr():
    print("\n5) Task Manager lock (optional, one admin prompt)")
    from german_gate import lockdown

    if lockdown.task_manager_lock_available():
        print("   Already enabled.")
        return
    print("   Windows only lets admins write the policy that disables Task Manager. One UAC prompt lets\n"
          "   your account toggle just that value, so the gate can block Task Manager while it's open.")
    if not ask_yes("   Enable it?"):
        print("   Skipped - Task Manager stays reachable via Ctrl+Alt+Del.")
        return
    import subprocess

    sid_line = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True).stdout
    user, sid = [s.strip('"') for s in sid_line.strip().split(",")]
    script = config.ROOT / "tools" / "grant_taskmgr_policy.ps1"
    inner = f"-NoProfile -ExecutionPolicy Bypass -File \"{script}\" -Sid {sid} -User \"{user}\""
    subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         f"Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '{inner}'"]
    )
    print("   Enabled." if lockdown.task_manager_lock_available() else "   Not enabled (prompt declined or failed).")


def step_schedule():
    print("\n6) Launch at sign-in, unlock and wake")
    if not ask_yes("   Register the Task Scheduler entries now?"):
        print("   Skipped. Re-run setup later to enable.")
        return
    from german_gate import scheduler

    for m in scheduler.install():
        print("  ", m)


def main():
    cfg = config.load_config()
    config.save_config(cfg)
    print("German Gate setup")
    step_api_key(cfg)
    step_passphrase(cfg)
    step_whisper(cfg)
    step_bank_audio(cfg)
    step_taskmgr()
    step_schedule()
    print(
        "\nDone.\n"
        "  Try it windowed first:   .venv\\Scripts\\python.exe -m german_gate --dev\n"
        "  Try the real lock:       .venv\\Scripts\\pythonw.exe run_gate.pyw\n"
        f"  Settings:                {config.CONFIG_PATH}\n"
    )


if __name__ == "__main__":
    main()
