# German Gate — "Deutsch zuerst"

A fullscreen lock that appears when you sign in, unlock, or wake the PC. To get to your desktop you take a short
German exam (B1–B2).

## How the exam works

- **6 sections, 7 questions:** one question per section, except 📖 Lesen, which asks 2 different questions about
  the same text. 🔤 Wortschatz, 🧩 Grammatik, 📖 Lesen, 🎧 Hören (translate what you hear into
  English), ✍ Schreiben (short written replies), 🎤 Sprechen (hear someone, reply out loud).
- Go through all sections in one run. **There's no grading until the end.** Then you get one overall score.
  **5 of 7 points passes** (71.4 %: two mistakes still pass, two mistakes plus one hint too, but not plus two hints).
- **Half marks:** typed, written and spoken answers can score ½ point: a small typo, one lost detail in a
  translation, or a grammar slip in an otherwise good reply. Spoken answers are read generously, because the speech
  recognition often mishears learners. Multiple choice is right or wrong.
- Writing and speaking tasks show a green **✔ Full marks:** line that says exactly what is graded.
- **Failed?** The next try is a **variation**: the same concepts and theme, but new sentences, new options and a
  different correct answer, so memorizing doesn't help. You get **1 try** per session. A fail lets you in, and
  the next startup begins with a variation of the failed test.
- **Themes** start generic (everyday life). The gate stays on a theme until you've **collected 6 passes** on it
  (they don't have to be in a row), then moves on: friends → shopping → getting around → work → travel →
  health → …
- **Concepts:** every question is tagged with one word or structure (`schon`, `noch nicht`, `sich erholen`,
  *verb last after weil*, …). A concept keeps coming back until you answer it correctly **4 times in a row**.
- Multiple choice has **4 options**. The vocabulary section uses common everyday words, mostly in full sentences.
- **No umlaut typing:** any answer that would need ä, ö or ü is multiple choice. Where you do type German (written
  replies, the reading short answer), `ae`/`oe`/`ue` or a plain `a`/`o`/`u` count as correct spelling, and `ss` works for `ß`.
- **Hints (💡)** translate most of the question into English (a gap stays a gap), gloss 2-4 words from the question,
  and add a *Tipp* that points at the rule or meaning behind the answer. Writing and speaking hints may suggest a
  few useful words under *Nützlich*. On multiple choice with German word options they also translate 2 of the wrong
  options (−4 % each, about half a question).
- **Mark unknown words 🖍:** click any word in a German text (drag over a phrase) to mark it; click again to unmark.
  Once the day's 2 sessions are done, signing in or unlocking shows a short **word quiz** on the words marked in the
  last 24 hours (4-option multiple choice, no pass mark, at most 2 quizzes in 24 hours). No marked words, no quiz.
- **Mistakes** are explained at the end: what went wrong in your answer, and why the correct answer is right.
- **Difficulty** goes up one notch each time you finish a theme (see `level_ladder` in SETTINGS.md).
- Multiple-choice answers and exact matches are checked locally. Everything else (other typed answers,
  translations, written and spoken replies) goes to Claude in one grading call at the end.
- After a session, the next exam is built in the background, so the next startup opens right away.

**You need an Anthropic API key.** Claude writes every exam and variation. Without a key (or offline), the gate
uses a small built-in question bank. Offline passes don't count toward a theme's 20.

## Setup (once)

Run this in your own terminal. It asks for your API key and passphrase with hidden input:

```powershell
cd "C:\Users\tsupa\Desktop\Stupid Projects\German-desktop-launch"
.venv\Scripts\python.exe setup_gate.py
```

Setup does the following:
1. Stores your Anthropic API key in Windows Credential Manager.
2. Sets the **emergency passphrase**: click **Notfall** at the bottom right of the gate (or press **Ctrl+Shift+F12**;
   on laptops F12 may need the Fn key too) and type it.
3. Downloads the Whisper speech model (~500 MB).
4. Pre-renders the offline listening audio.
5. Optionally enables the Task Manager lock. This takes one UAC prompt.
6. Registers the Task Scheduler entries.

Test it:
```powershell
.venv\Scripts\python.exe -m german_gate --dev      # windowed, Esc closes, no lock
.venv\Scripts\pythonw.exe run_gate.pyw             # the real lock
.venv\Scripts\python.exe tests\claude_test.py      # live API check (some cents)
```

## How it works

| Part | What it uses |
|---|---|
| Questions + grading | Claude API (`claude-sonnet-5-5`, structured outputs, refusal fallback enabled). One call per section, in parallel, plus one grading call. |
| Listening audio | Microsoft neural voices via `edge-tts`, cached in `data/cache`. A slower version is available. |
| Speaking | Your mic → local `faster-whisper` transcript → Claude grades the transcript, with duration and Whisper confidence as hints. |
| Offline | Retries for 60 s, then samples 2 per section from `german_gate/bank.json` (everyday theme). Multiple choice is graded normally. Translations are checked by word overlap; written and spoken replies only by length, required words and that the text is German. |
| Lock | Fullscreen on all monitors, always on top. Blocks Win key, Alt+Tab, Alt+F4, Alt+Esc, Ctrl+Esc and Ctrl+Shift+Esc. Task Manager is disabled while it's open. |
| Triggers | `GermanGate-Logon`: every sign-in. `GermanGate-Wake`: unlock, leaving Modern Standby (Kernel-Power 507), resume from hibernate. |

**Limits:** No normal app can block Ctrl+Alt+Del. From that screen you can lock, sign out or shut down, and every one of
those brings you back to the gate. The gate shows at most `sessions_per_day` (2) times in any 24 hours: once two
sessions have finished (passed or failed), sign-in, unlock and wake don't show it until 24 hours after the older one. An emergency unlock doesn't count as a session.

## Settings — `data/config.json`

Every setting, with defaults and examples: see **[SETTINGS.md](SETTINGS.md)**.

- `model`: Claude model. Default `claude-sonnet-5-5` ($2/$10 per million input/output tokens). `claude-opus-5-5` is stronger at twice the price; `claude-haiku-5-5` is ~20× cheaper with weaker questions and grading. Each try is 7 calls; token counts are logged to `data/gate.log`, and `tests\claude_test.py` prints the cost per try.
- `themes` (in order), `pass_percent` (66.6), `max_tries` (1), `passes_per_theme` (6), `concept_streak` (4), `concept_rest_hours` (20).
- `sessions_per_day` (2), `word_quizzes_per_day` (2), `level_ladder` + `themes_per_level`, `offline_wait_seconds`, `whisper_model` (`small`; `medium` is more accurate but slower), `voices`.

## Files

- `data/progress.db`: every exam and answer, theme passes, concept streaks.
- `data/last_exam.json` / `data/next_exam.json`: the last exam (for variations) and the prefetched next one.
- `data/gate.log`: log for troubleshooting.

## Uninstall / rescue

```powershell
.venv\Scripts\python.exe uninstall_gate.py
```
This removes the scheduled tasks and restores Task Manager. If the gate ever crashes, the next launch restores
Task Manager automatically. To disable it temporarily, turn off the two `GermanGate-*` tasks in Task Scheduler.
