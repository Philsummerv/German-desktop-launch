# German Gate — "Deutsch zuerst"

A fullscreen lock that appears when you sign in, unlock, or wake the PC. You get to your desktop only after you pass
six tasks (B1–B2). If you fail one, you get feedback and a new task in the same category.

| Task | What you do |
|---|---|
| 🔤 **Wortschatz** | 5-item quiz: German word → English meaning, pick the word for a gap, type the German word with its article. 4/5 to pass. |
| 🧩 **Grammatik** | 5-item quiz: word order (V2, inversion, verb-last after weil/dass/ob), adjective endings, plus one more structure point. 4/5 to pass. |
| 📖 **Lesen** | Read a short text, answer one question. |
| 🎧 **Hören** | Hear 3 German sentences, one at a time, and translate each into English. 2/3 to pass. |
| ✍ **Schreiben** | Write a short message or opinion. |
| 🎤 **Sprechen** | Hear someone speak to you, then reply out loud in German. |

Quiz answers that match the key are checked locally. A typed answer that doesn't match (for example, a different
but valid word order) goes to Claude to judge.

## Setup (once)

Run this in your own terminal. It asks for your API key and passphrase with hidden input:

```powershell
cd "C:\Users\tsupa\Desktop\Stupid Projects\German-desktop-launch"
.venv\Scripts\python.exe setup_gate.py
```

Setup does the following:
1. Stores your Anthropic API key in Windows Credential Manager.
2. Sets the **emergency passphrase**: press **Ctrl+Shift+F12** on the gate and type it.
3. Downloads the Whisper speech model (~500 MB).
4. Pre-renders the offline listening audio.
5. Optionally enables the Task Manager lock. This takes one UAC prompt.
6. Registers the Task Scheduler entries.

Test it:
```powershell
.venv\Scripts\python.exe -m german_gate --dev      # windowed, Esc closes, no lock
.venv\Scripts\pythonw.exe run_gate.pyw             # the real lock
.venv\Scripts\python.exe tests\claude_test.py      # live API check (a few cents)
```

## How it works

| Part | What it uses |
|---|---|
| Questions + grading | Claude API (`claude-opus-5-5`, structured outputs, refusal fallback enabled). Gets your recent mistake tags so they come up again. |
| Listening audio | Microsoft neural voices via `edge-tts`, cached in `data/cache`. A slower version is available. |
| Speaking | Your mic → local `faster-whisper` transcript → Claude grades the transcript, with duration and Whisper confidence as hints. |
| Offline | Retries for 60 s, then uses `german_gate/bank.json` (5 per category). Quizzes are graded normally. Translations are checked by word overlap with a reference. Other tasks only get checks for keywords, length and that the text is German. |
| Lock | Fullscreen on all monitors, always on top. Blocks Win key, Alt+Tab, Alt+F4, Alt+Esc, Ctrl+Esc and Ctrl+Shift+Esc. Task Manager is disabled while it's open. |
| Triggers | `GermanGate-Logon`: every sign-in. `GermanGate-Wake`: unlock, leaving Modern Standby (Kernel-Power 507), resume from hibernate. |

**Limits:** No normal app can block Ctrl+Alt+Del. From that screen you can lock, sign out or shut down, and every one of
those brings you back to the gate. Wake/unlock triggers are skipped for `cooldown_minutes` (15) after you finish a session.

## Settings — `data/config.json`

- `model`: Claude model. `claude-opus-5-5` costs about $0.15–0.30 per session. `claude-haiku-5-5` costs under a cent, with weaker feedback.
- `level`, `topics`, `cooldown_minutes`, `offline_wait_seconds`, `whisper_model` (`small`; `medium` is more accurate but slower), `voices`.

## Files

- `data/progress.db`: every attempt, with score and mistake tags.
- `data/gate.log`: log for troubleshooting.

## Uninstall / rescue

```powershell
.venv\Scripts\python.exe uninstall_gate.py
```
This removes the scheduled tasks and restores Task Manager. If the gate ever crashes, the next launch restores
Task Manager automatically. To disable it temporarily, turn off the two `GermanGate-*` tasks in Task Scheduler.
