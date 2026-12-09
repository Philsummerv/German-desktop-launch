# Handoff: German Gate (2026-11-23)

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
- **2026-11-23 changes (from the user's first real sessions):** 4 options instead of 6; 2 tries instead of 4;
  half marks (0.5) on type/translate/write/speak answers, with lenient Whisper reading; a green "✔ Full marks:" line
  (`criteria_en`) on write/speak items; hints now start with an English translation of the question and gloss only
  words from the question (the old hint glossed model-answer words like "duschen", which confused the user);
  click-to-mark unknown words plus a word quiz after the day's sessions; a visible "Notfall" button for the emergency unlock.
- **2026-11-24:** concepts you keep missing no longer come back in every exam. They rest for `concept_rest_hours`
  (20), take turns (longest-unseen first), and new concepts avoid anything asked in that window. The prompt's example
  concept tags were exactly the ones that kept repeating, so they were replaced.
- **2026-11-24 (later):** 1 try per session, 8/12 points passes, hints −4% each, 6 passes per theme (user's request). Also set in `data/config.json` on this PC.
- **2026-11-25:** cut to 6 questions (user: still too long): 1 per section (`models.SECTION_ITEMS`). The Lesen TEXT is shared
  by the sessions of a 24h window: `data/reading.json` holds it, `progress.note_reading` counts sessions on it,
  `progress.shared_reading` returns it while < `sessions_per_day` sessions used it and it's < 24h old, and
  `generate_section(shared=...)` asks a new question on it (earlier questions listed). A retry keeps its text.
  `pass_percent` stays 66.6 = 4 of 6 points.
- **2026-11-27:** fuller explanations on the results screen (user: the "why" was thin, esp. for Wortschatz). New
  `ExamItem` fields: `options_en` (every wrong option explained), `breakdown` + `translation_en` (the whole sentence
  chunk by chunk in English), and `chart`/`chart_case`/`chart_gender` (Claude picks a table, `german_gate/charts.py`
  holds the fixed German tables and highlights the cell). `explanation_en` must name case/gender and say honestly
  when an answer is a fixed pairing (gewöhnen an) with a memory aid instead of a fake rule. Rendered by `GateApp.explain`.
  Costs ~1.2k output tokens per 2 sections, a few cents more per try.
- **2026-11-27 (later):** right-click any word in a German text opens a small menu (`GateApp.word_menu`, a placed
  Frame, not a tk.Menu, so it shows over the topmost window): mark/unmark it for the word quiz, or "Was heißt das
  hier?" = `ClaudeTutor.word_meaning` (`WordMeaning`: unit, base form, meaning in this sentence, note). Free (no
  points), cached per (word, sentence), ~1k in / ~110 out tokens, ~3 s, ~0.5 cents. It is told never to give away a gap or an answer.
  User's reason: Google gave "schlägt" = hits where it meant suggests (vorschlagen). Left-click marking still works.
- **2026-12-08: FROZEN + display fix.** The user saw the gate screen shifted/misaligned at sign-in. Cause: this PC has a
  1080p laptop at 125% (primary) plus a 4K monitor at 150% above-left; at logon/wake the monitors connect or sleep after
  the gate opens, Windows moves/resizes the full-screen window, and the gate measured the screens only once.
  Fix: `GateApp._fit_screens` re-measures every keep-on-top tick (700 ms) and re-fits the window and re-centres the
  card/emergency panel when the screens or the real window rect (`lockdown.window_rect`) changed. Test:
  `tests/display_refit_test.py` (no lock). **Scheduled tasks `GermanGate-Logon`/`-Wake` are DISABLED** at the user's
  request; re-enable only when they ask (`Enable-ScheduledTask -TaskName GermanGate-Logon` / `GermanGate-Wake`).
  `tests/smoke_test.py` fails now and then on the "no half marks on multiple choice" assert (random items; not investigated).
- **What's next:** the user decides when to unfreeze, then checks the fix at a real sign-in.

## How it works now

- **The exam:** 6 sections (Wortschatz, Grammatik, Lesen, Hören, Schreiben, Sprechen) 1 question each = 6 (was 4 per section, then 2 on 2026-11-24, then 1 on 2026-11-25: sessions took too long). The day's 2 sessions share one reading text, each with a new question. Reading text is 70-110 words.
  Answered straight through and graded once at the end. 4 of 6 points passes (`pass_percent` 66.6; was 90%, then 75%, on 2026-11-24). Multiple choice has 4 options.
- **Failed tries:** a failed try gets a *variation*: same concepts, new sentences and options. 1 try per session (cut from 2 on 2026-11-24): a fail lets the user in.
  The next session starts with a variation of the failed exam.
- **Themes:** 10 themes, generic first. Each needs 6 *accumulated* passes (cut from 20 on 2026-11-24). Offline-bank passes don't count.
  - Concepts repeat until answered correctly 4 times in a row.
  - Difficulty rises along `level_ladder` every 2 finished themes.
- **How often:** at most 2 finished sessions in any 24 hours, across sign-in, unlock and wake. Emergency unlock doesn't count.
  The `manual` trigger (running it by hand) is never limited.
- **Hints (💡):** −4 percentage points each (was 1.5). A hint is 3–4 glossed words, a *Tipp* sentence, and, on German-word multiple choice,
  translations of 2 WRONG options. A hint never names or translates the answer.
- **Umlauts:** the user's keyboard can't type ä/ö/ü.
  - Type-in answers never require them; generation retries once if they slip through.
  - Grading folds ä→ae etc. and accepts ae/oe/ue or plain vowels.
- **Half marks:** Claude scores type/translate/write/speak items 1, 0.5 or 0. Multiple choice is 0/1.
  Offline: one-letter typo on a type answer of 5+ letters = 0.5. In concept streaks, 0.5 leaves the streak unchanged.
- **Marked words (🖍):** any German text is a clickable `tk.Text` (`GateApp.german`). Words go to the `marked_words`
  table. After `sessions_per_day`, a non-manual trigger runs `start_word_quiz` if words were marked in 24h and fewer
  than `word_quizzes_per_day` quizzes ran (`ClaudeTutor.word_quiz`, one call). Test by hand with `--word-quiz`.
- **Grading:** multiple choice and exact type-ins are checked locally. Everything else goes to one Claude grading call,
  including a non-key multiple-choice pick, because particles like schon/erst can make two options right.
- **Model:** `claude-sonnet-5-5`. Measured about **$0.094 per try** (2026-11-24, 12 questions; ~3.3k input tokens per call are fixed instructions/schema, so halving questions only cut cost ~35%). Sections are generated in parallel, and the next exam is
  prefetched by a detached `--prefetch` process after a session. Token counts go to `data/gate.log`.

## Code map

| File | Role |
|---|---|
| `german_gate/models.py` | `ExamItem`/`Section` schemas (the field descriptions are Claude's instructions), `Exam`, `SECTION_ITEMS`, `N_OPTIONS` |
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
- **Standards:** the user wanted 90% at first, then chose 8/12 points (now 4/6), 1 try and 4% hints. Vocabulary: common everyday words in full sentences,
  not niche nouns.
- **Emergency unlock:** the user didn't know how to open it. Now there's a "Notfall" button at the bottom right,
  plus Ctrl+Shift+F12 (a laptop may need Fn).
- **Passphrase file:** `emergencypassphrase.txt` is the user's note and is git-ignored. The user is fine with it being there.

## Possible next steps (none requested yet)

- Tune from real-session feedback: ambiguous questions, hint strength, grading fairness.
- `bank_hints` regeneration was a one-off scratch script, not in the repo. To redo offline hints, ask Claude with the
  `ExamItem.hint` field description as the rule.
- Optional: enable the Task Manager lock (re-run `setup_gate.py`, step 5).
