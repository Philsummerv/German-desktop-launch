"""Fullscreen tkinter gate: vocabulary -> grammar -> reading -> listening -> writing -> speaking, each must be passed."""
from __future__ import annotations

import logging
import os
import queue
import random
import re
import threading
import time
import tkinter as tk
import zlib
from concurrent.futures import Future, ThreadPoolExecutor

from . import audio, bank, progress, quiz
from .config import check_passphrase
from .models import CATEGORIES, QUIZ_CATEGORIES, Category, Grade

log = logging.getLogger(__name__)

BG = "#0f1216"
CARD = "#181d24"
FIELD = "#222933"
TEXT = "#e9edf2"
MUTED = "#97a3b4"
ACCENT = "#f2c14e"
GOOD = "#4fbf85"
BAD = "#e06060"
FONT = "Segoe UI"

LABELS = {
    "vocabulary": "Wortschatz", "grammar": "Grammatik", "reading": "Lesen",
    "listening": "Hören", "writing": "Schreiben", "speaking": "Sprechen",
}
ICONS = {"vocabulary": "🔤", "grammar": "🧩", "reading": "📖", "listening": "🎧", "writing": "✍", "speaking": "🎤"}


def word_count(s: str) -> int:
    return len(re.findall(r"\w+", s))


class TaskSource:
    """Hands out tasks per category: Claude when online (prefetched), otherwise the offline bank."""

    def __init__(self, tutor, voices: list[str]):
        self.tutor = tutor
        self.voices = voices
        self.pool = ThreadPoolExecutor(max_workers=4)
        self.pending: dict[str, Future] = {}
        self.used_bank: set[str] = set()

    @property
    def online(self) -> bool:
        return self.tutor is not None

    def prefetch(self, cat: Category):
        if self.online and cat not in self.pending:
            self.pending[cat] = self.pool.submit(self._generate, cat)

    def _generate(self, cat: Category):
        try:
            res = self.tutor.generate(cat, progress.weak_points(), progress.recent_topics()), "claude"
        except Exception:
            log.exception("Generation failed for %s; using bank", cat)
            res = self._bank(cat)
        self.warm_audio(cat, *res)
        return res

    def _bank(self, cat: Category):
        task = bank.pick(cat, self.used_bank)
        self.used_bank.add(bank.task_key(task))
        return task, "bank"

    def voices_for(self, task, source: str) -> list[str]:
        """Bank audio was pre-rendered with the default voice order; Claude tasks get a voice picked from the
        task itself, so the background warm-up renders exactly the clip the screen will play."""
        voices = list(self.voices)
        if source != "bank":
            k = zlib.crc32(bank.task_key(task).encode()) % len(voices)
            voices = voices[k:] + voices[:k]
        return voices

    @staticmethod
    def spoken_texts(cat: Category, task) -> list[str]:
        if cat == "listening":
            return [s.de for s in task.sentences]
        if cat == "speaking" and task.heard_de:
            return [task.heard_de]
        return []

    def warm_audio(self, cat: Category, task, source: str):
        """TTS takes several seconds per sentence, so render it to the disk cache before the screen needs it."""
        voices = self.voices_for(task, source)
        for text in self.spoken_texts(cat, task):
            try:
                audio.synthesize_lines([("A", text)], voices, shuffle=False)
            except Exception:
                log.warning("Audio warm-up failed for %s", cat, exc_info=True)
                return

    def get(self, cat: Category):
        """Blocking - call from a worker thread."""
        fut = self.pending.pop(cat, None)
        if fut is not None:
            return fut.result()
        return self._generate(cat) if self.online else self._bank(cat)

    def grade(
        self, cat: Category, task, answer: str, extra: str = "", seconds: float = 0.0, answers: list[str] | None = None
    ) -> Grade:
        if cat in QUIZ_CATEGORIES:
            return self.grade_quiz(cat, task, answers or [])
        if self.online:
            try:
                return self.tutor.grade(cat, task.model_dump_json(), answer, extra)
            except Exception:
                log.exception("Claude grading failed; using offline grader")
        if cat == "speaking":
            return bank.grade_speaking(task, answer, seconds)
        if cat == "listening":
            return bank.grade_translation(task, answers or [])
        return bank.grade(cat, task, answer)

    def grade_quiz(self, cat: Category, task, answers: list[str]) -> Grade:
        checks = quiz.local_check(task, answers)
        notes: dict[int, str] = {}
        unsure = [(i, task.items[i], answers[i]) for i, c in enumerate(checks) if c is None]
        if unsure and self.online:
            try:
                for v in self.tutor.judge_quiz(cat, unsure).verdicts:
                    if 0 <= v.index < len(checks) and checks[v.index] is None:
                        checks[v.index] = v.correct
                        if v.note and not v.correct:
                            notes[v.index] = v.note
            except Exception:
                log.exception("Quiz judging failed; counting unmatched answers as wrong")
        return quiz.build_grade(task, answers, [bool(c) for c in checks], notes)


class GateApp:
    def __init__(self, cfg: dict, dev: bool = False):
        self.cfg = cfg
        self.dev = dev
        self.q: queue.Queue = queue.Queue()
        self.stage = 0
        self.passed: dict[str, bool] = {c: False for c in CATEGORIES}
        self.cat_index = 0
        self.source: TaskSource | None = None
        self.transcriber = None
        self.blocker = None
        self.started = time.time()

        self.root = tk.Tk()
        self.root.title("Deutsch zuerst")
        self.root.configure(bg=BG)
        self._setup_window()
        self._build_shell()
        self.root.bind_all("<Control-Shift-KeyPress-F12>", lambda e: self.show_emergency())
        self.root.after(40, self._poll)

    # ---------------------------------------------------------------- window / lock
    def _setup_window(self):
        if self.dev:
            self.screen_h = 1000
            self.root.geometry("1100x1000+40+20")
            self.root.bind_all("<Escape>", lambda e: self.quit())
            self.panel_place = dict(relx=0.5, rely=0.5, anchor="center")
            return
        from . import lockdown

        vx, vy, vw, vh = lockdown.virtual_screen()
        pw, ph = lockdown.primary_size()
        self.screen_h = ph
        self.root.overrideredirect(True)
        self.root.geometry(f"{vw}x{vh}+{vx}+{vy}")
        self.root.attributes("-topmost", True)
        self.root.protocol("WM_DELETE_WINDOW", lambda: None)
        # Centre the content on the primary monitor (which sits at 0,0 in virtual-screen coordinates).
        self.panel_place = dict(x=-vx + pw // 2, y=-vy + ph // 2, anchor="center")
        lockdown.disable_task_manager()
        self.blocker = lockdown.KeyboardBlocker()
        self.blocker.start()
        self.root.after(500, self._keep_on_top)

    def _keep_on_top(self):
        from . import lockdown

        try:
            hwnd = int(self.root.wm_frame(), 16)
            lockdown.force_foreground(hwnd)
            if self.root.focus_get() is None:
                self.root.focus_force()
        except Exception:
            log.exception("keep_on_top")
        self.root.after(700, self._keep_on_top)

    def quit(self, completed: bool = False):
        if completed:
            progress.mark_done()
        if self.blocker:
            self.blocker.stop()
        if not self.dev:
            from . import lockdown

            lockdown.restore_task_manager()
        audio.stop_playback()
        log.info("Gate closed (completed=%s) after %.0fs", completed, time.time() - self.started)
        self.root.destroy()
        os._exit(0)  # don't wait for daemon threads (whisper, http)

    # ---------------------------------------------------------------- threading helpers
    def _poll(self):
        try:
            while True:
                stage, cb, args = self.q.get_nowait()
                if stage is None or stage == self.stage:
                    cb(*args)
        except queue.Empty:
            pass
        self.root.after(40, self._poll)

    def bg(self, fn, on_ok, on_err=None, any_stage=False):
        stage = None if any_stage else self.stage

        def worker():
            try:
                res = fn()
                self.q.put((stage, on_ok, (res,)))
            except Exception as e:
                log.exception("background task failed")
                self.q.put((stage, on_err or self._fatal, (e,)))

        threading.Thread(target=worker, daemon=True).start()

    def _fatal(self, e: Exception):
        self.clear()
        self.h2("Etwas ist schiefgelaufen")
        self.p(f"{type(e).__name__}: {e}", fg=BAD)
        self.button("Nochmal versuchen", self.next_task)

    # ---------------------------------------------------------------- layout primitives
    def _build_shell(self):
        self.card = tk.Frame(self.root, bg=CARD, padx=36, pady=28)
        self.card.place(**self.panel_place)
        top = tk.Frame(self.card, bg=CARD)
        top.pack(fill="x")
        tk.Label(top, text="Deutsch zuerst", font=(FONT, 22, "bold"), fg=ACCENT, bg=CARD).pack(side="left")
        self.mode_lbl = tk.Label(top, text="", font=(FONT, 10), fg=MUTED, bg=CARD)
        self.mode_lbl.pack(side="right")
        self.chips = tk.Frame(self.card, bg=CARD)
        self.chips.pack(fill="x", pady=(12, 18))
        # Body lives in a canvas so long feedback scrolls instead of running off small screens.
        self.canvas = tk.Canvas(self.card, bg=CARD, highlightthickness=0, width=880, height=200)
        self.canvas.pack(fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=CARD)
        self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._fit_body)
        self.root.bind_all("<MouseWheel>", self._wheel)
        self.render_chips()

    def _fit_body(self, _=None):
        max_h = self.root.winfo_height() - 260 if self.dev else self.screen_h - 240
        self.canvas.configure(height=max(200, min(self.body.winfo_reqheight(), max_h)), scrollregion=self.canvas.bbox("all"))

    def _wheel(self, e):
        if not isinstance(e.widget, tk.Text):
            self.canvas.yview_scroll(int(-e.delta / 120) * 3, "units")

    def render_chips(self):
        for w in self.chips.winfo_children():
            w.destroy()
        for i, c in enumerate(CATEGORIES):
            if self.passed[c]:
                fg, bg, mark = BG, GOOD, "✓ "
            elif i == self.cat_index:
                fg, bg, mark = BG, ACCENT, ""
            else:
                fg, bg, mark = MUTED, FIELD, ""
            tk.Label(
                self.chips, text=f"{mark}{ICONS[c]} {LABELS[c]}", font=(FONT, 11, "bold"), fg=fg, bg=bg, padx=14, pady=6
            ).pack(side="left", padx=(0, 8))

    def clear(self):
        self.stage += 1
        audio.stop_playback()
        for w in self.body.winfo_children():
            w.destroy()
        self.canvas.yview_moveto(0)

    def h2(self, text, fg=TEXT):
        tk.Label(self.body, text=text, font=(FONT, 16, "bold"), fg=fg, bg=CARD, wraplength=860, justify="left", anchor="w").pack(fill="x", pady=(0, 6))

    def p(self, text, fg=TEXT, size=12, parent=None, pady=(0, 8)):
        lbl = tk.Label(parent or self.body, text=text, font=(FONT, size), fg=fg, bg=CARD, wraplength=860, justify="left", anchor="w")
        lbl.pack(fill="x", pady=pady)
        return lbl

    def textbox(self, height, readonly_text=None, parent=None):
        t = tk.Text(
            parent or self.body, height=height, width=80, wrap="word", font=(FONT, 12), bg=FIELD, fg=TEXT,
            insertbackground=TEXT, relief="flat", padx=12, pady=10, highlightthickness=1,
            highlightbackground="#2c3542", highlightcolor=ACCENT,
        )
        t.pack(fill="x", pady=(0, 10))
        if readonly_text is not None:
            t.insert("1.0", readonly_text)
            t.configure(state="disabled")
        return t

    def button(self, text, cmd, parent=None, primary=True, side=None):
        b = tk.Button(
            parent or self.body, text=text, command=cmd, font=(FONT, 12, "bold"),
            bg=ACCENT if primary else FIELD, fg=BG if primary else TEXT,
            activebackground="#ffd36b" if primary else "#2c3542", relief="flat", padx=18, pady=8, cursor="hand2",
            disabledforeground="#6b7480",
        )
        if side:
            b.pack(side=side, padx=(0, 10))
        else:
            b.pack(anchor="w", pady=(4, 4))
        return b

    def row(self):
        f = tk.Frame(self.body, bg=CARD)
        f.pack(fill="x", pady=(4, 6))
        return f

    # ---------------------------------------------------------------- startup
    def start(self, tutor_factory, transcriber_factory):
        self.clear()
        self.h2("Guten Tag! 👋")
        status = self.p("Verbinde mit Claude …", fg=MUTED)
        self.transcriber = transcriber_factory()  # starts loading Whisper in the background
        wait_s = self.cfg.get("offline_wait_seconds", 60)

        def connect():
            deadline = time.time() + wait_s
            last_err = None
            while time.time() < deadline:
                try:
                    tutor = tutor_factory()
                    tutor.ping()
                    return tutor
                except Exception as e:
                    last_err = e
                    if "auth" in type(e).__name__.lower() or "No API key" in str(e):
                        break
                    remaining = int(deadline - time.time())
                    self.q.put((None, lambda r=remaining: status.configure(text=f"Warte auf Internet … ({r}s)"), ()))
                    time.sleep(3)
            log.warning("Going offline: %s", last_err)
            return None

        def connected(tutor):
            self.source = TaskSource(tutor, self.cfg["voices"])
            self.mode_lbl.configure(text="online · Claude" if tutor else "offline · Fragenbank")
            if tutor:
                for c in CATEGORIES:
                    self.source.prefetch(c)
            self.next_task()

        self.bg(connect, connected, any_stage=True)

    # ---------------------------------------------------------------- flow
    def next_task(self):
        while self.cat_index < len(CATEGORIES) and self.passed[CATEGORIES[self.cat_index]]:
            self.cat_index += 1
        self.render_chips()
        if self.cat_index >= len(CATEGORIES):
            return self.finish()
        cat = CATEGORIES[self.cat_index]
        self.clear()
        self.h2(f"{ICONS[cat]} {LABELS[cat]}")
        self.p("Aufgabe wird erstellt …", fg=MUTED)
        self.bg(lambda: self.source.get(cat), lambda res: self.render_task(cat, *res))

    def render_task(self, cat: Category, task, source: str):
        self.clear()
        self.current = (cat, task, source)
        getattr(self, f"render_{cat}")(task)

    def submit(
        self, cat: Category, task, source: str, answer: str, extra: str = "", seconds: float = 0.0,
        answers: list[str] | None = None,
    ):
        self.clear()
        self.h2(f"{ICONS[cat]} {LABELS[cat]}")
        self.p("Wird bewertet …", fg=MUTED)

        self.bg(lambda: self.source.grade(cat, task, answer, extra, seconds, answers), lambda g: self.show_result(cat, task, source, answer, g))

    def show_result(self, cat: Category, task, source: str, answer: str, g: Grade):
        topic = bank.task_key(task)
        try:
            progress.record(cat, source, topic, g.passed, g.score, g.mistakes, answer)
        except Exception:
            log.exception("progress.record failed")
        if not g.passed:
            self.source.prefetch(cat)  # get the replacement ready while feedback is read
        self.clear()
        self.h2(("✓ Bestanden" if g.passed else "✗ Noch nicht") + f"  ·  {g.score}/100", fg=GOOD if g.passed else BAD)
        self.p(g.feedback)
        if g.corrected_de.strip():
            self.p("Korrigierte Version:", fg=MUTED, size=11, pady=(6, 2))
            self.textbox(min(8, 2 + len(g.corrected_de) // 90), readonly_text=g.corrected_de)
        if cat == "reading":
            self.p("Musterlösung: " + task.answer_key, fg=MUTED, size=11)
        if cat == "listening":
            script = "\n".join(f"{i + 1}. {s.de}\n    → {s.en}" for i, s in enumerate(task.sentences))
            self.p("Die Sätze:", fg=MUTED, size=11, pady=(6, 2))
            self.textbox(min(10, 2 + len(script) // 80), readonly_text=script)
        if cat == "speaking" and task.heard_de:
            self.p("Du hast gehört: " + task.heard_de, fg=MUTED, size=11)
        if g.mistakes:
            self.p("Üben: " + " · ".join(g.mistakes), fg=ACCENT, size=11)
        if g.passed:
            self.passed[cat] = True
            self.button("Weiter →", self.next_task)
        else:
            self.button("Neue Aufgabe →", self.next_task)

    def finish(self):
        self.clear()
        s = progress.stats()
        self.h2("Super gemacht! 🎉", fg=GOOD)
        self.p(f"Alle {len(CATEGORIES)} Bereiche bestanden. Serie: {s['streak']} Tag(e) · {s['passed']} von {s['total']} Aufgaben insgesamt bestanden.")
        self.p("Bis zum nächsten Mal!", fg=MUTED)
        self.button("Zum Desktop", lambda: self.quit(completed=True))

    # ---------------------------------------------------------------- task renderers
    def _header(self, cat, *lines):
        self.h2(f"{ICONS[cat]} {LABELS[cat]}")
        for ln in lines:
            self.p(ln, fg=MUTED, size=11)

    def render_reading(self, task):
        self._header("reading", "Lies den Text und beantworte die Frage (auf Deutsch oder Englisch).")
        self.p(task.title, size=13, pady=(4, 4))
        self.textbox(min(13, 3 + len(task.text) // 85), readonly_text=task.text)
        self.p(task.question, fg=ACCENT, size=13)
        ans = self.textbox(3)
        ans.focus_set()
        self.button("Antwort abschicken", lambda: self._submit_text("reading", task, ans, min_words=2))

    def _submit_text(self, cat, task, box: tk.Text, min_words: int):
        text = box.get("1.0", "end").strip()
        if word_count(text) < min_words:
            box.configure(highlightbackground=BAD)
            return
        self.submit(cat, task, self.current[2], text)

    def _voices(self) -> list[str]:
        return self.source.voices_for(self.current[1], self.current[2])

    def _player(self, parent, text: str, voices: list[str], label: str, on_err):
        """▶ / 🐢 buttons that speak `text`. Normal speed is loaded right away, slow on first use."""
        lines = [("A", text)]
        clips: dict[bool, object] = {}
        plays = {"n": 0}
        play_btn = self.button(label, lambda: play(False), parent=parent, side="left")
        slow_btn = self.button("🐢", lambda: play(True), parent=parent, primary=False, side="left")
        info = tk.Label(parent, text="lädt …", font=(FONT, 10), fg=MUTED, bg=CARD)
        info.pack(side="left", padx=(0, 8))
        play_btn.configure(state="disabled")
        slow_btn.configure(state="disabled")

        def err(e):
            info.configure(text="Audio-Fehler", fg=BAD)
            on_err(e)

        def play(slow: bool):
            if slow not in clips:
                info.configure(text="lädt …")
                slow_btn.configure(state="disabled")

                def loaded(a):
                    clips[True] = a
                    slow_btn.configure(state="normal")
                    play(True)

                self.bg(lambda: audio.synthesize_lines(lines, voices, slow=True, shuffle=False), loaded, err)
                return
            plays["n"] += 1
            info.configure(text=f"{plays['n']}×")
            audio.play(clips[slow])

        def ready(a):
            clips[False] = a
            play_btn.configure(state="normal")
            slow_btn.configure(state="normal")
            info.configure(text="")

        self.bg(lambda: audio.synthesize_lines(lines, voices, shuffle=False), ready, err)

    def render_listening(self, task):
        self._header(
            "listening", task.situation,
            "Hör dir jeden Satz an und übersetze ihn ins Englische. Du kannst jeden Satz mehrmals hören.",
        )
        voices = self._voices()
        failed = {"shown": False}

        def audio_failed(_e):
            # Without audio this task can't be done - offer a different one (once).
            if not failed["shown"]:
                failed["shown"] = True
                self.button("Andere Aufgabe", self.next_task)

        entries: list[tk.Entry] = []
        for i, sent in enumerate(task.sentences):
            r = self.row()
            self._player(r, sent.de, voices, f"▶ Satz {i + 1}", audio_failed)
            e = self.entry(r, width=58)
            e.pack(side="left", fill="x", expand=True, padx=(4, 0))
            entries.append(e)
        for a, b in zip(entries, entries[1:]):
            a.bind("<Return>", lambda _e, nxt=b: nxt.focus_set())

        def send(_=None):
            answers = [e.get().strip() for e in entries]
            missing = [e for e, a in zip(entries, answers) if not a]
            for e in entries:
                e.configure(highlightbackground=BAD if e in missing else "#2c3542")
            if missing:
                return
            text = "\n".join(f"{i + 1}) {a}" for i, a in enumerate(answers))
            self.submit("listening", task, self.current[2], text, answers=answers)

        entries[-1].bind("<Return>", send)
        self.button("Übersetzung abschicken", send)

    def entry(self, parent, width=40):
        return tk.Entry(
            parent, font=(FONT, 12), width=width, bg=FIELD, fg=TEXT, insertbackground=TEXT, relief="flat",
            highlightthickness=1, highlightbackground="#2c3542", highlightcolor=ACCENT,
        )

    def render_vocabulary(self, task):
        self._render_quiz("vocabulary", task, "Wortschatz-Quiz: " + task.title)

    def render_grammar(self, task):
        self._render_quiz("grammar", task, "Grammatik-Quiz: " + task.title)

    def _render_quiz(self, cat, task, title):
        self._header(cat, title, f"Mindestens {quiz.PASS_AT} von {len(task.items)} richtig zum Bestehen.")
        getters = []
        marks = []
        first_entry = None
        for i, item in enumerate(task.items):
            box = tk.Frame(self.body, bg=CARD)
            box.pack(fill="x", pady=(8, 2))
            self.p(f"{i + 1}. {item.instruction}", fg=MUTED, size=10, parent=box, pady=(0, 0))
            self.p(item.prompt, size=13, parent=box, pady=(0, 4))
            if item.kind == "choice" and item.options:
                var = tk.StringVar(value="")
                opts = list(item.options)
                random.shuffle(opts)
                r = tk.Frame(box, bg=CARD, highlightthickness=1, highlightbackground=CARD)
                r.pack(fill="x")
                for o in opts:
                    tk.Radiobutton(
                        r, text=o, value=o, variable=var, font=(FONT, 12), fg=TEXT, bg=CARD, selectcolor=FIELD,
                        activebackground=CARD, activeforeground=ACCENT, highlightthickness=0, cursor="hand2",
                    ).pack(side="left", padx=(0, 14))
                getters.append(var.get)
                marks.append(r)
            else:
                e = self.entry(box, width=50)
                e.pack(anchor="w")
                first_entry = first_entry or e
                getters.append(e.get)
                marks.append(e)

        def send():
            answers = [g().strip() for g in getters]
            ok = True
            for a, m in zip(answers, marks):
                if isinstance(m, tk.Entry):
                    m.configure(highlightbackground=BAD if not a else "#2c3542")
                else:
                    m.configure(highlightbackground=BAD if not a else CARD)
                ok = ok and bool(a)
            if not ok:
                return
            text = "\n".join(f"{i + 1}) {a}" for i, a in enumerate(answers))
            self.submit(cat, task, self.current[2], text, answers=answers)

        if first_entry:
            first_entry.focus_set()
        self.button("Antworten abschicken", send)

    def render_writing(self, task):
        self._header("writing", task.hint_en)
        self.p(task.prompt_de, size=13)
        box = self.textbox(10)
        box.focus_set()
        r = self.row()
        btn = self.button("Text abschicken", lambda: self._submit_text("writing", task, box, min_words=max(10, task.min_words // 2)), parent=r, side="left")
        counter = tk.Label(r, text="", font=(FONT, 11), fg=MUTED, bg=CARD)
        counter.pack(side="left", padx=8)

        def update(_=None):
            n = word_count(box.get("1.0", "end"))
            ok = task.min_words <= n <= task.max_words
            counter.configure(text=f"{n} Wörter (Ziel {task.min_words}–{task.max_words})", fg=GOOD if ok else MUTED)

        box.bind("<KeyRelease>", update)
        update()

    def render_speaking(self, task):
        self._header("speaking", task.hint_en, f"Antworte laut auf Deutsch, mindestens {task.min_seconds} Sekunden.")
        self.p(task.prompt_de, size=13)
        if task.heard_de:
            r = self.row()
            shown = {"lbl": None}

            def reveal(_e=None):
                if shown["lbl"] is None:
                    shown["lbl"] = self.p("„" + task.heard_de + "“", fg=ACCENT, size=12, parent=heard_box)

            self._player(r, task.heard_de, self._voices(), "▶ Anhören", reveal)  # no audio -> just show the text
            self.button("Text zeigen", reveal, parent=r, primary=False, side="left")
            heard_box = tk.Frame(self.body, bg=CARD)
            heard_box.pack(fill="x")
        if not audio.has_microphone():
            self.p("Kein Mikrofon gefunden.", fg=BAD)
            self.button("Sprechen heute überspringen", lambda: self._skip_speaking("no microphone"))
            return
        rec = audio.Recorder()
        r = self.row()
        rec_btn = self.button("● Aufnahme starten", lambda: toggle(), parent=r, side="left")
        timer = tk.Label(r, text="0:00", font=(FONT, 12, "bold"), fg=MUTED, bg=CARD)
        timer.pack(side="left", padx=8)
        meter = tk.Canvas(r, width=220, height=14, bg=FIELD, highlightthickness=0)
        meter.pack(side="left", padx=8)
        bar = meter.create_rectangle(0, 0, 0, 14, fill=GOOD, width=0)
        result = tk.Frame(self.body, bg=CARD)
        result.pack(fill="x")
        state = {"recording": False}
        stage = self.stage

        def tick():
            if not state["recording"] or stage != self.stage:
                return
            secs = rec.seconds
            timer.configure(text=f"{int(secs) // 60}:{int(secs) % 60:02d}", fg=GOOD if secs >= task.min_seconds else ACCENT)
            meter.coords(bar, 0, 0, int(220 * rec.level), 14)
            self.root.after(80, tick)

        def toggle():
            if not state["recording"]:
                for w in result.winfo_children():
                    w.destroy()
                try:
                    rec.start()
                except Exception as e:
                    self.p(f"Mikrofon-Fehler: {e}", fg=BAD, parent=result)
                    return
                state["recording"] = True
                rec_btn.configure(text="■ Aufnahme stoppen", bg=BAD)
                tick()
            else:
                state["recording"] = False
                secs = rec.seconds
                clip = rec.stop()
                meter.coords(bar, 0, 0, 0, 14)
                rec_btn.configure(text="● Neu aufnehmen", bg=ACCENT, state="disabled")
                self.p("Transkribiere …", fg=MUTED, parent=result)
                self.bg(lambda: self.transcriber.transcribe(clip), lambda res: transcribed(res, secs), stt_failed)

        def stt_failed(e):
            rec_btn.configure(state="normal")
            for w in result.winfo_children():
                w.destroy()
            self.p(f"Spracherkennung fehlgeschlagen: {e}", fg=BAD, parent=result)
            self.button("Sprechen heute überspringen", lambda: self._skip_speaking(str(e)), parent=result, primary=False)

        def transcribed(res, secs):
            text, conf = res
            rec_btn.configure(state="normal")
            for w in result.winfo_children():
                w.destroy()
            if not text:
                self.p("Ich habe nichts gehört - nochmal bitte, etwas lauter.", fg=BAD, parent=result)
                return
            self.p("Das habe ich verstanden:", fg=MUTED, size=11, parent=result, pady=(6, 2))
            self.textbox(min(7, 2 + len(text) // 90), readonly_text=text, parent=result)
            if secs < task.min_seconds * 0.8:
                self.p(f"Etwas zu kurz ({secs:.0f}s) - versuch mindestens {task.min_seconds}s.", fg=ACCENT, parent=result)
            extra = (
                f"\nRecording length: {secs:.0f}s (task minimum {task.min_seconds}s). "
                f"Whisper mean confidence: {conf:.2f} (low values can indicate unclear pronunciation)."
            )
            self.button("Abschicken", lambda: self.submit("speaking", task, self.current[2], text, extra, secs), parent=result)

    def _skip_speaking(self, reason: str):
        log.warning("Speaking skipped: %s", reason)
        try:
            progress.record("speaking", "skip", reason, False, 0, [], "")
        except Exception:
            pass
        self.passed["speaking"] = True
        self.next_task()

    # ---------------------------------------------------------------- emergency unlock
    def show_emergency(self):
        if getattr(self, "_emerg", None):
            return
        f = tk.Frame(self.root, bg="#000000", padx=30, pady=24, highlightthickness=2, highlightbackground=BAD)
        f.place(**self.panel_place)
        self._emerg = f
        tk.Label(f, text="Notfall-Entsperrung", font=(FONT, 16, "bold"), fg=BAD, bg="#000000").pack(anchor="w")
        tk.Label(f, text="Passphrase eingeben:", font=(FONT, 11), fg=MUTED, bg="#000000").pack(anchor="w", pady=(8, 4))
        e = tk.Entry(f, show="•", font=(FONT, 13), width=30, bg=FIELD, fg=TEXT, insertbackground=TEXT, relief="flat")
        e.pack(anchor="w")
        e.focus_set()
        msg = tk.Label(f, text="", font=(FONT, 10), fg=BAD, bg="#000000")
        msg.pack(anchor="w", pady=(6, 0))

        def close():
            f.destroy()
            self._emerg = None

        def check(_=None):
            if check_passphrase(self.cfg, e.get()):
                log.warning("Emergency unlock used")
                self.quit(completed=False)
            else:
                e.delete(0, "end")
                msg.configure(text="Falsch.")

        e.bind("<Return>", check)
        r = tk.Frame(f, bg="#000000")
        r.pack(anchor="w", pady=(12, 0))
        tk.Button(r, text="Entsperren", command=check, font=(FONT, 11, "bold"), bg=BAD, fg="white", relief="flat", padx=12).pack(side="left")
        tk.Button(r, text="Abbrechen", command=close, font=(FONT, 11), bg=FIELD, fg=TEXT, relief="flat", padx=12).pack(side="left", padx=8)

    def run(self):
        self.root.mainloop()
