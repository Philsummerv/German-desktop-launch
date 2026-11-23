# Handoff: German Gate (2026-11-22)

## State

- Everything is committed on `main`. Latest commits:
  - `596aa8f` Hints translate 2 wrong options on German-word multiple choice
  - `c2bd85a` Redesign the gate as one graded exam with tries, themes and hints
- **Live on this PC:** setup has been run. API key in Windows Credential Manager, emergency passphrase set (Ctrl+Shift+F12),
  Whisper `small` downloaded, scheduled tasks `GermanGate-Logon` and `GermanGate-Wake` registered.
- **Task Manager lock:** not enabled. That setup step was skipped and is optional.
- **Tests:** all pass: `tests/smoke_test.py` (offline) and `tests/ui_smoke.py <outdir>` (screens).
  - Pass an output folder to `ui_smoke.py`, or it drops PNGs in the project root.
  - `tests/claude_test.py` was run live and works (~$0.09).
- **What's next:** the user is testing real sessions by hand. No known bugs.

## How it works now

- **The exam:** 6 sections (Wortschatz, Grammatik, Lesen, Hören, Schreiben, Sprechen) × 4 questions = 24.
  Answered straight through and graded once at the end. 90% passes (max 2 mistakes). Multiple choice has 6 options.
- **Failed tries:** a failed try gets a *variation*: same concepts, new sentences and options. Max 4 tries, then the user is let in.
  The next session starts with a variation of the failed exam.
- **Themes:** 10 themes, generic first. Each needs 20 *accumulated* passes. Offline-bank passes don't count.
  - Concepts repeat until answered correctly 4 times in a row.
  - Difficulty rises along `level_ladder` every 2 finished themes.
- **How often:** at most 2 finished sessions in any 24 hours, across sign-in, unlock and wake. Emergency unlock doesn't count.
  The `manual` trigger (running it by hand) is never limited.
- **Hints (💡):** −1.5 points each. A hint is 3–4 glossed words, a *Tipp* sentence, and, on German-word multiple choice,
  translations of 2 WRONG options. A hint never names or translates the answer.
- **Umlauts:** the user's keyboard can't type ä/ö/ü.
  - Type-in answers never require them; generation retries once if they slip through.
  - Grading folds ä→ae etc. and accepts ae/oe/ue or plain vowels.
- **Grading:** multiple choice and exact type-ins are checked locally. Everything else goes to one Claude grading call,
  including a non-key multiple-choice pick, because particles like schon/erst can make two options right.
- **Model:** `claude-sonnet-5-5`. Measured about **$0.08 per try**. Sections are generated in parallel, and the next exam is
  prefetched by a detached `--prefetch` process after a session. Token counts go to `data/gate.log`.

## Code map

| File | Role |
|---|---|
| `german_gate/models.py` | `ExamItem`/`Section` schemas (the field descriptions are Claude's instructions), `Exam`, `ITEMS_PER_SECTION`, `N_OPTIONS` |
| `german_gate/claude_client.py` | Generation prompts (per section, variation mode, umlaut rule) and the grading prompt |
| `german_gate/exams.py` | Picks the next exam (theme / new vs variation), builds the sections in parallel, prefetches to `data/next_exam.json` |
| `german_gate/grading.py` | Local checks, offline fallbacks, `summarize()` with the hint penalty |
| `german_gate/progress.py` | SQLite: exams, items, concept streaks, theme passes, sessions (2-per-24h), `current_level()` |
| `german_gate/ui.py` | tkinter flow: sections → submit → result → retry / desktop. Also the hint button, recorder and emergency unlock |
| `german_gate/bank.json` | Offline pools (everyday theme, all with hints) |
| `german_gate/main.py` | Entry point: triggers, the 24h limit, `--dev`, `--prefetch` |
| `SETTINGS.md` | Every user-facing setting (`data/config.json`) explained |

## User preferences (don't re-ask)

- Rules above were the user's explicit choices; also in Claude memory (`german-gate-exam-rules`, `german-gate-decisions`).
- **Standards:** the user wants a high bar (90%, 2 mistakes is "hard but appropriate"). Vocabulary: common everyday words in full sentences,
  not niche nouns.
- **Passphrase file:** `emergencypassphrase.txt` is the user's note and is git-ignored. The user is fine with it being there.

## Possible next steps (none requested yet)

- Tune from real-session feedback: ambiguous questions, hint strength, grading fairness.
- `bank_hints` regeneration was a one-off scratch script, not in the repo. To redo offline hints, ask Claude with the
  `ExamItem.hint` field description as the rule.
- Optional: enable the Task Manager lock (re-run `setup_gate.py`, step 5).
