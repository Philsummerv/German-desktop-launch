# German Gate settings

All everyday settings are in **`data/config.json`**. Open it in any text editor, change a value, save. The change
applies the next time the gate starts. Nothing needs reinstalling.

> Keep the file valid JSON: values separated by commas, text in "double quotes", no comma after the last entry.
> If the file breaks, the gate quietly falls back to the defaults below. Don't touch `passphrase_salt` /
> `passphrase_hash`; to change the passphrase, run `setup_gate.py` again.

## Scoring and penalties

| Setting | Default | What it does |
|---|---|---|
| `pass_percent` | `66.6` | Final score needed to pass. With 6 questions, 66.6 means 4 points (66.7%): 2 mistakes with no hints pass, 2 mistakes plus any hint fail. 75 or 80 would mean 5 points (1 mistake), 90 no mistakes at all. |
| `hint_penalty` | `4` | Percentage points taken off the final score for each 💡 hint you open. A hint translates most of the question into English, glosses 2-4 words from it and adds a *Tipp* pointing at the rule or meaning that decides the answer. On multiple choice with German word options it also translates 2 of the wrong options. One question is worth 8.3%, so a hint costs about half a question. Example: 3 mistakes (75%) + 2 hints = 67% → pass; + 3 hints = 63% → fail. Set to `0` for free hints. |
| `max_tries` | `1` | Tries per session. After this many failed tries the gate lets you in, and the next session starts with a variation of the failed test. With `1`, a fail lets you in straight away. |

## How often the gate appears

| Setting | Default | What it does |
|---|---|---|
| `sessions_per_day` | `2` | The most sessions in any 24 hours. A session counts when it ends normally (passed, or all tries used). An emergency unlock doesn't count. After that, sign-in, unlock and wake show no exam until 24 hours after the older session (only the word quiz below, if you marked words). Running the gate yourself always works. |
| `word_quizzes_per_day` | `2` | After the day's sessions are used up, sign-in/unlock/wake shows a short quiz on the words you marked (🖍, click a word in any German text) in the last 24 hours, at most this many times in 24 hours. No pass mark. `0` turns it off. To try it by hand: `.venv\Scripts\pythonw.exe run_gate.pyw --word-quiz` |
| `word_quiz_max_words` | `12` | The most words in one quiz (the most recently marked). |

## Learning progression

| Setting | Default | What it does |
|---|---|---|
| `themes` | 10 themes, everyday life first | The order of topics. Each exam uses the current theme. |
| `passes_per_theme` | `6` | Passed exams on a theme (added up, not in a row) before moving to the next theme. Offline-bank passes don't count. |
| `concept_streak` | `4` | How many times in a row you must get a concept right (e.g. `schon`, `sich erholen`, *verb last after weil*) before it stops being repeated. One mistake resets it to 0; a half mark leaves it where it is. |
| `concept_rest_hours` | `20` | A concept you haven't mastered yet waits this long after it was asked before it comes back, so the same question doesn't show up in every exam. Brand-new concepts also avoid anything asked in this window. |
| `level_ladder` | `["B1-B2", "B2", "B2-C1", "C1"]` | The CEFR levels Claude writes at, easiest first. Difficulty goes up each time you finish a theme (6 passes): see below. For a fixed level, use one entry, e.g. `["B1"]`. |
| `themes_per_level` | `2` | Finished themes per step on the ladder. With `2`: theme 1 is B1-B2, theme 2 upper B1-B2, theme 3 B2, theme 4 upper B2, theme 5 B2-C1, … theme 8 onward upper C1. With `1`, every theme is one full level up. |

**How difficulty rises:** when a theme reaches `passes_per_theme` passes, the next exam moves to the next theme
*and* one notch up in difficulty. The current level shows in the gate's top line (`Niveau B2+`, where `+` means
the upper end of B2). It only ever goes up as themes are finished. To make it easier again, put an easier level first in
`level_ladder`.

**Editing `themes`:** you can reorder, add or remove themes freely. Progress is stored per theme *name*, though.
If you rename a theme, it starts again at 0 passes.

## Claude (cost and quality)

| Setting | Default | What it does |
|---|---|---|
| `model` | `"claude-sonnet-5-5"` | The model that writes and grades the exams. Measured cost: about **$0.09 per try** with Sonnet (measured with 12 questions: 6 generation calls + 1 grading call; with 6 questions it is a little less, since most input tokens are fixed instructions), so at most about $0.38 a day with 2 sessions. A word quiz is about $0.01. `"claude-opus-5-5"` gives stronger questions and grading at about twice the price. `"claude-haiku-5-5"` is about 20× cheaper, but its questions and grading are weaker. |
| `offline_wait_seconds` | `60` | How long the gate waits for internet at startup before falling back to the offline question bank. |

Token counts for every Claude call are logged to `data/gate.log`. `tests\claude_test.py` prints the cost of one try.

## Audio and speech

| Setting | Default | What it does |
|---|---|---|
| `voices` | 4 German neural voices | The text-to-speech voices for Hören and Sprechen. Any `de-DE-…Neural` or `de-AT-…`/`de-CH-…` voice from Microsoft Edge TTS works. |
| `whisper_model` | `"small"` | The speech-recognition model for Sprechen. `"medium"` is more accurate but slower and needs a ~1.5 GB download (run `setup_gate.py` again after changing it). |

## Built into the code (not in config.json)

These change the exam's shape. Edit them in `german_gate/models.py`:

| Constant | Value | What it does |
|---|---|---|
| `SECTION_ITEMS` | `1` each | Questions per section (6 in total). The reading text is kept in `data/reading.json` and reused for `sessions_per_day` sessions within 24 hours, each with a new question. The generation prompts in `claude_client.py` (`GEN_INSTRUCTIONS`) name the item mix per section, so change those too. Remember that `pass_percent` then means a different number of mistakes. The offline bank supports up to 6. |
| `N_OPTIONS` | `4` | Answer options per multiple-choice question. Changing it also means updating the offline bank (`german_gate/bank.json`), which has exactly 4 options per question. |

## Turning it off

- **For a while:** in Task Scheduler, disable the two `GermanGate-*` tasks.
- **For good:** run `.venv\Scripts\python.exe uninstall_gate.py`.
- **Stuck at the gate:** click **Notfall** at the bottom right (or press Ctrl+Shift+F12; on a laptop maybe Fn+Ctrl+Shift+F12) and type your emergency passphrase.
