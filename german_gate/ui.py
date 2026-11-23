"""Fullscreen tkinter gate.

One exam = 6 sections x 6 items, answered straight through with no grading in between. At the end everything
is graded at once; 90% passes. A failed try is followed by a varied version, up to max_tries, then the gate
lets you in and the next startup begins with a variation of the failed exam.
"""
from __future__ import annotations

import logging
import os
import queue
import random
import subprocess
import sys
import threading
import time
import tkinter as tk
from concurrent.futures import Future

from . import audio, exams, grading, progress
from .config import ROOT, check_passphrase
from .models import CATEGORIES, Category, Exam, ExamItem, Section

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


class GateApp:
    def __init__(self, cfg: dict, dev: bool = False):
        self.cfg = cfg
        self.dev = dev
        self.q: queue.Queue = queue.Queue()
        self.stage = 0
        self.tutor = None
        self.builder: exams.ExamBuilder | None = None
        self.pending: exams.PendingExam | None = None
        self.sections: dict[str, Section] = {}
        self.sec_index = 0
        self.answers: dict[int, str | None] = {}
        self.speech: dict[int, Future] = {}  # item index -> transcript future
        self.hints_used: set[int] = set()
        self.speaking_skipped = False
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
            if self.tutor is not None:
                self._spawn_prefetch()
        if self.blocker:
            self.blocker.stop()
        if not self.dev:
            from . import lockdown

            lockdown.restore_task_manager()
        audio.stop_playback()
        log.info("Gate closed (completed=%s) after %.0fs", completed, time.time() - self.started)
        self.root.destroy()
        os._exit(0)  # don't wait for daemon threads (whisper, http)

    @staticmethod
    def _spawn_prefetch():
        """Build the next startup's exam in a detached background process so it opens instantly."""
        try:
            exe = sys.executable
            if exe.lower().endswith("python.exe"):
                exe = exe[:-10] + "pythonw.exe"
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen([exe, "-m", "german_gate", "--prefetch"], cwd=str(ROOT), creationflags=flags, close_fds=True)
        except Exception:
            log.exception("Could not start prefetch")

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
        self.button("Nochmal versuchen", self.show_section)

    # ---------------------------------------------------------------- layout primitives
    def _build_shell(self):
        self.card = tk.Frame(self.root, bg=CARD, padx=36, pady=28)
        self.card.place(**self.panel_place)
        top = tk.Frame(self.card, bg=CARD)
        top.pack(fill="x")
        tk.Label(top, text="Deutsch zuerst", font=(FONT, 22, "bold"), fg=ACCENT, bg=CARD).pack(side="left")
        self.mode_lbl = tk.Label(top, text="", font=(FONT, 10), fg=MUTED, bg=CARD)
        self.mode_lbl.pack(side="right")
        self.info_lbl = tk.Label(self.card, text="", font=(FONT, 11), fg=MUTED, bg=CARD, anchor="w")
        self.info_lbl.pack(fill="x", pady=(4, 0))
        self.chips = tk.Frame(self.card, bg=CARD)
        self.chips.pack(fill="x", pady=(10, 16))
        # Body lives in a canvas so long sections and feedback scroll instead of running off small screens.
        self.canvas = tk.Canvas(self.card, bg=CARD, highlightthickness=0, width=900, height=200)
        self.canvas.pack(fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=CARD)
        self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._fit_body)
        self.root.bind_all("<MouseWheel>", self._wheel)
        self.render_chips()

    def _fit_body(self, _=None):
        win_h = self.root.winfo_height()
        max_h = (win_h if self.dev and win_h > 300 else self.screen_h) - (280 if self.dev else 260)
        self.canvas.configure(height=max(200, min(self.body.winfo_reqheight(), max_h)), scrollregion=self.canvas.bbox("all"))

    def _wheel(self, e):
        if not isinstance(e.widget, tk.Text):
            self.canvas.yview_scroll(int(-e.delta / 120) * 3, "units")

    def render_chips(self, active: int | None = None):
        for w in self.chips.winfo_children():
            w.destroy()
        for i, c in enumerate(CATEGORIES):
            if active is not None and i < active:
                fg, bg, mark = TEXT, "#2c3542", "✓ "
            elif i == active:
                fg, bg, mark = BG, ACCENT, ""
            else:
                fg, bg, mark = MUTED, FIELD, ""
            tk.Label(
                self.chips, text=f"{mark}{ICONS[c]} {LABELS[c]}", font=(FONT, 11, "bold"), fg=fg, bg=bg, padx=12, pady=6
            ).pack(side="left", padx=(0, 8))

    def clear(self):
        self.stage += 1
        audio.stop_playback()
        for w in self.body.winfo_children():
            w.destroy()
        self.canvas.yview_moveto(0)

    def h2(self, text, fg=TEXT, parent=None):
        tk.Label(parent or self.body, text=text, font=(FONT, 16, "bold"), fg=fg, bg=CARD, wraplength=880, justify="left", anchor="w").pack(fill="x", pady=(0, 6))

    def p(self, text, fg=TEXT, size=12, parent=None, pady=(0, 8), bold=False):
        lbl = tk.Label(parent or self.body, text=text, font=(FONT, size, "bold") if bold else (FONT, size), fg=fg, bg=CARD,
                       wraplength=880, justify="left", anchor="w")
        lbl.pack(fill="x", pady=pady)
        return lbl

    def textbox(self, height, readonly_text=None, parent=None):
        t = tk.Text(
            parent or self.body, height=height, width=80, wrap="word", font=(FONT, 12), bg=FIELD, fg=TEXT,
            insertbackground=TEXT, relief="flat", padx=12, pady=8, highlightthickness=1,
            highlightbackground="#2c3542", highlightcolor=ACCENT,
        )
        t.pack(fill="x", pady=(0, 6))
        if readonly_text is not None:
            t.insert("1.0", readonly_text)
            t.configure(state="disabled")
        return t

    def button(self, text, cmd, parent=None, primary=True, side=None):
        b = tk.Button(
            parent or self.body, text=text, command=cmd, font=(FONT, 12, "bold"),
            bg=ACCENT if primary else FIELD, fg=BG if primary else TEXT,
            activebackground="#ffd36b" if primary else "#2c3542", relief="flat", padx=16, pady=6, cursor="hand2",
            disabledforeground="#6b7480",
        )
        if side:
            b.pack(side=side, padx=(0, 10))
        else:
            b.pack(anchor="w", pady=(4, 4))
        return b

    def row(self, parent=None):
        f = tk.Frame(parent or self.body, bg=CARD)
        f.pack(fill="x", pady=(2, 4))
        return f

    def entry(self, parent, width=50):
        return tk.Entry(
            parent, font=(FONT, 12), width=width, bg=FIELD, fg=TEXT, insertbackground=TEXT, relief="flat",
            highlightthickness=1, highlightbackground="#2c3542", highlightcolor=ACCENT,
        )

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
            self.tutor = tutor
            self.builder = exams.ExamBuilder(self.cfg, tutor)
            self.mode_lbl.configure(text="online · Claude" if tutor else "offline · Fragenbank")
            status.configure(text="Test wird erstellt …")
            self.bg(self.builder.first, self.begin_attempt, any_stage=True)

        self.bg(connect, connected, any_stage=True)

    def use_exam(self, exam: Exam):
        """Start with a ready-made exam (tests / previews)."""
        self.builder = self.builder or exams.ExamBuilder(self.cfg, None)
        self.begin_attempt(exams.PendingExam.ready(exam))

    # ---------------------------------------------------------------- exam flow
    def begin_attempt(self, pending: exams.PendingExam):
        self.pending = pending
        self.sections = {}
        self.answers = {}
        self.speech = {}
        self.hints_used = set()
        self.sec_index = 0
        self.show_section()

    def _update_info(self):
        p = self.pending
        themes = self.cfg["themes"]
        n = themes.index(p.theme) + 1 if p.theme in themes else 0
        passes = progress.theme_passes(p.theme)
        lvl = progress.current_level(self.cfg)
        level = lvl.split(" (")[0] + ("+" if " (" in lvl else "")  # "B2+" = upper end of B2
        self.info_lbl.configure(
            text=f"Thema {n}/{len(themes)}: {p.theme}  ·  Niveau {level}  ·  {passes}/{self.cfg['passes_per_theme']} bestanden  ·  "
            f"Versuch {p.attempt} von {self.cfg['max_tries']}"
        )

    def offset(self, cat: str) -> int:
        """Global index of the first item of a section."""
        return sum(len(self.sections[c].items) for c in CATEGORIES[: CATEGORIES.index(cat)])

    def show_section(self):
        self._update_info()
        self.render_chips(self.sec_index)
        if self.sec_index >= len(CATEGORIES):
            return self.submit_exam()
        cat = CATEGORIES[self.sec_index]
        self.clear()
        self.h2(f"{ICONS[cat]} {LABELS[cat]}")
        self.p("Abschnitt wird erstellt …", fg=MUTED)
        self.bg(lambda: self.pending.get(cat), lambda sec: self.render_section(cat, sec))

    def render_section(self, cat: Category, sec: Section):
        self.sections[cat] = sec
        self.clear()
        base = self.offset(cat)
        self.h2(f"{ICONS[cat]} {LABELS[cat]}  ·  {sec.title}")
        self.p(f"Abschnitt {self.sec_index + 1} von {len(CATEGORIES)}. Die Bewertung kommt erst am Ende.", fg=MUTED, size=10)
        if cat == "reading" and sec.text:
            self.textbox(min(14, 3 + len(sec.text) // 85), readonly_text=sec.text)
        if cat == "speaking":
            self._prepare_speaking()
        getters = []
        for k, item in enumerate(sec.items):
            box = tk.Frame(self.body, bg=CARD)
            box.pack(fill="x", pady=(10, 2))
            self._instruction_row(box, k, item, base + k)
            getters.append(getattr(self, f"_item_{item.kind}")(box, item, base + k))
        last = self.sec_index == len(CATEGORIES) - 1
        r = self.row()
        msg = tk.Label(r, text="", font=(FONT, 11), fg=BAD, bg=CARD)

        def next_section():
            vals = [g() for g in getters]
            missing = [k + 1 for k, v in enumerate(vals) if v == ""]
            if missing:
                msg.configure(text="Noch offen: " + ", ".join(map(str, missing)))
                return
            for k, v in enumerate(vals):
                if v is not None and not isinstance(v, Future):
                    self.answers[base + k] = v
            self.sec_index += 1
            self.show_section()

        self.button("Test abgeben ✓" if last else "Weiter →", next_section, parent=r, side="left")
        msg.pack(side="left", padx=8)
        self.root.after(80, self._fit_body)

    def _instruction_row(self, box, k: int, item: ExamItem, idx: int):
        """'1. Pick the word …' plus a 💡 button that reveals two translated words for a small score penalty."""
        r = tk.Frame(box, bg=CARD)
        r.pack(fill="x")
        tk.Label(r, text=f"{k + 1}. {item.instruction}", font=(FONT, 10), fg=MUTED, bg=CARD).pack(side="left")
        if not item.hint.strip() or item.kind == "translate":
            return
        pen = self.cfg.get("hint_penalty", 1.5)
        hint_lbl = tk.Label(box, text="", font=(FONT, 11), fg=ACCENT, bg=CARD, anchor="w", justify="left", wraplength=860)

        def show():
            self.hints_used.add(idx)
            btn.configure(state="disabled", text="💡 Hinweis")
            hint_lbl.configure(text="💡 " + item.hint)
            hint_lbl.pack(fill="x", after=r)

        btn = tk.Button(r, text=f"💡 Hinweis (−{pen:g} %)", command=show, font=(FONT, 9), bg=FIELD, fg=MUTED,
                        activebackground="#2c3542", relief="flat", padx=8, pady=0, cursor="hand2",
                        disabledforeground="#6b7480")
        btn.pack(side="left", padx=(10, 0))
        if idx in self.hints_used:  # section re-rendered: keep it shown
            show()

    # --- item widgets: each returns a getter -> answer text, "" if unanswered, None if skipped
    def _item_choice(self, box, item: ExamItem, idx: int):
        self.p(item.prompt, size=13, parent=box, pady=(0, 4))
        var = tk.StringVar(value="")
        opts = list(item.options)
        random.shuffle(opts)
        grid = tk.Frame(box, bg=CARD)
        grid.pack(fill="x")
        for n, o in enumerate(opts):
            tk.Radiobutton(
                grid, text=o, value=o, variable=var, font=(FONT, 12), fg=TEXT, bg=CARD, selectcolor=FIELD,
                activebackground=CARD, activeforeground=ACCENT, highlightthickness=0, cursor="hand2", anchor="w",
                wraplength=270, justify="left",
            ).grid(row=n // 3, column=n % 3, sticky="w", padx=(0, 18), pady=1)
        return lambda: var.get().strip()

    def _item_type(self, box, item: ExamItem, idx: int):
        self.p(item.prompt, size=13, parent=box, pady=(0, 4))
        e = self.entry(box, width=70)
        e.pack(anchor="w")
        return lambda: e.get().strip()

    def _item_write(self, box, item: ExamItem, idx: int):
        self.p(item.prompt, size=13, parent=box, pady=(0, 4))
        t = self.textbox(3, parent=box)
        return lambda: t.get("1.0", "end").strip()

    def _player(self, parent, text: str, label: str, on_err):
        """▶ / 🐢 buttons that speak `text`. Normal speed is loaded right away, slow on first use."""
        voices = exams.voices_for(text, self.cfg["voices"])
        lines = [("A", text)]
        clips: dict[bool, object] = {}
        play_btn = self.button(label, lambda: play(False), parent=parent, side="left")
        slow_btn = self.button("🐢", lambda: play(True), parent=parent, primary=False, side="left")
        info = tk.Label(parent, text="lädt …", font=(FONT, 10), fg=MUTED, bg=CARD)
        info.pack(side="left", padx=(0, 8))
        play_btn.configure(state="disabled")
        slow_btn.configure(state="disabled")
        plays = {"n": 0}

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

    def _item_translate(self, box, item: ExamItem, idx: int):
        r = self.row(box)
        shown = {"done": False}

        def reveal(_e=None):  # only if audio is broken: show the sentence instead
            if not shown["done"]:
                shown["done"] = True
                self.p("(Audio geht nicht – hier der Satz:) " + item.prompt, fg=ACCENT, size=11, parent=box, pady=(0, 2))

        self._player(r, item.prompt, "▶ Anhören", reveal)
        e = self.entry(box, width=80)
        e.pack(anchor="w", pady=(2, 0))
        return lambda: e.get().strip()

    def _prepare_speaking(self):
        self.recorder = audio.Recorder() if audio.has_microphone() else None
        self.recording: int | None = None
        if self.recorder is None:
            self.p("Kein Mikrofon gefunden – Sprechen zählt heute nicht mit.", fg=BAD)
            self.speaking_skipped = True
        elif self.transcriber is None:
            self.p("Spracherkennung nicht verfügbar – Sprechen zählt heute nicht mit.", fg=BAD)
            self.recorder = None
            self.speaking_skipped = True

    def _item_speak(self, box, item: ExamItem, idx: int):
        self.p(item.prompt, size=12, parent=box, pady=(0, 2))
        r = self.row(box)
        heard = tk.Frame(box, bg=CARD)
        heard.pack(fill="x")
        shown = {"lbl": None}

        def reveal(_e=None):
            if shown["lbl"] is None:
                shown["lbl"] = self.p("„" + item.heard_de + "“", fg=ACCENT, size=12, parent=heard, pady=(0, 2))

        if item.heard_de:
            self._player(r, item.heard_de, "▶ Anhören", reveal)
            self.button("Text", reveal, parent=r, primary=False, side="left")
        if self.recorder is None:
            return lambda: None
        r2 = self.row(box)
        state = {"has": False}
        rec_btn = self.button("● Antwort aufnehmen", lambda: toggle(), parent=r2, side="left")
        status = tk.Label(r2, text="", font=(FONT, 11), fg=MUTED, bg=CARD, wraplength=600, justify="left")
        status.pack(side="left", padx=6)
        stage = self.stage

        def tick():
            if self.recording != idx or stage != self.stage:
                return
            s = self.recorder.seconds
            status.configure(text=f"Aufnahme {int(s) // 60}:{int(s) % 60:02d}  " + "▮" * int(self.recorder.level * 12), fg=ACCENT)
            self.root.after(100, tick)

        def toggle():
            if self.recording is None:
                try:
                    self.recorder.start()
                except Exception as e:
                    status.configure(text=f"Mikrofon-Fehler: {e}", fg=BAD)
                    return
                self.recording = idx
                rec_btn.configure(text="■ Stopp", bg=BAD)
                tick()
            elif self.recording == idx:
                self.recording = None
                clip = self.recorder.stop()
                rec_btn.configure(text="● Neu aufnehmen", bg=ACCENT)
                status.configure(text="Transkribiere …", fg=MUTED)
                fut: Future = Future()
                self.speech[idx] = fut
                state["has"] = True

                def work():
                    try:
                        fut.set_result(self.transcriber.transcribe(clip)[0])
                    except Exception as e:
                        log.exception("Transcription failed")
                        fut.set_exception(e)
                    self.q.put((stage, show, (fut,)))

                threading.Thread(target=work, daemon=True).start()

        def show(fut: Future):
            if self.speech.get(idx) is not fut:
                return  # re-recorded since
            if fut.exception():
                status.configure(text="Spracherkennung fehlgeschlagen – nochmal aufnehmen?", fg=BAD)
                return
            text = fut.result()
            status.configure(text=("„" + text + "“") if text else "Nichts gehört – nochmal, etwas lauter?",
                             fg=TEXT if text else BAD)

        return lambda: self.speech[idx] if state["has"] else ""

    # ---------------------------------------------------------------- grading
    def submit_exam(self):
        self.clear()
        self.render_chips(len(CATEGORIES))
        self.h2("Wird bewertet …")
        self.p("Alle Antworten werden jetzt geprüft. Das dauert einen Moment.", fg=MUTED)

        def work():
            exam = self.pending.exam()
            answers = dict(self.answers)
            for i, cat, _ in exam.items():
                if cat != "speaking":
                    continue
                fut = self.speech.get(i)
                if fut is None:
                    answers[i] = None  # no microphone / skipped
                    continue
                try:
                    answers[i] = fut.result(timeout=120)
                except Exception:
                    answers[i] = None  # speech recognition broke; don't count it
            results = grading.grade_exam(exam, answers, self.tutor)
            return exam, results

        self.bg(work, lambda res: self.show_result(*res))

    def show_result(self, exam: Exam, results):
        s = grading.summarize(results, self.cfg["pass_percent"], len(self.hints_used), self.cfg.get("hint_penalty", 1.5))
        try:
            progress.record_exam(exam, results, s["correct"], s["total"], s["passed"],
                                 update_concepts=exam.source == "claude", percent=s["percent"])
            progress.save_last_exam(exam, failed=not s["passed"], missed=s["missed"])
        except Exception:
            log.exception("Saving progress failed")
        max_tries = self.cfg["max_tries"]
        retry = not s["passed"] and exam.attempt < max_tries
        if retry:  # build the variation while the feedback is read
            self.next_pending = self.builder.start(exam.theme, exam.attempt + 1, exam, s["missed"])
        self._update_info()
        self.clear()
        head = f"{s['correct']} von {s['total']} richtig  ·  {s['percent']:.1f}%"
        if s["passed"]:
            self.h2("✓ Bestanden!  " + head, fg=GOOD)
        else:
            self.h2("✗ Nicht bestanden  " + head, fg=BAD)
            self.p(f"Zum Bestehen brauchst du {self.cfg['pass_percent']}%.", fg=MUTED, size=11)
        if s["hints"]:
            self.p(f"💡 {s['hints']} Hinweis(e): −{s['penalty']:g} %  (ohne Hinweise {s['raw_percent']:.0f}%)", fg=ACCENT, size=11)
        if exam.source != "claude":
            self.p("Offline-Test: zählt nicht für den Themen-Fortschritt.", fg=MUTED, size=10)
        r = self.row()
        for c in CATEGORIES:
            ok, n = s["by_cat"][c]
            if n:
                tk.Label(r, text=f"{ICONS[c]} {ok}/{n}", font=(FONT, 11, "bold"), bg=FIELD,
                         fg=GOOD if ok == n else (ACCENT if ok >= n - 1 else BAD), padx=10, pady=4).pack(side="left", padx=(0, 6))
        if self.speaking_skipped:
            self.p("Sprechen wurde nicht gewertet.", fg=MUTED, size=10)

        wrong = [r for r in results if not r.correct]
        if wrong:
            self.p("Fehler:", bold=True, pady=(12, 4))
        for res in wrong:
            f = tk.Frame(self.body, bg=FIELD, padx=12, pady=8)
            f.pack(fill="x", pady=(0, 6))
            it = res.item
            ask = it.heard_de if it.kind == "speak" else it.prompt
            self.p(f"{ICONS[res.category]} {ask}", parent=f, size=11, pady=(0, 2))
            self.p(f"Du: {res.answer or '(leer)'}", fg=BAD, parent=f, size=11, pady=(0, 2))
            right = res.corrected_de or it.answer
            self.p(f"Richtig: {right}", fg=GOOD, parent=f, size=11, pady=(0, 2))
            if res.note and res.note != "(offline check)":
                self.p(f"What went wrong: {res.note}", fg=TEXT, parent=f, size=11, pady=(4, 2))
            if it.explanation_en:
                why = f"Why “{it.answer}” is right" if it.kind in ("choice", "type") else "Why"
                self.p(f"{why}: {it.explanation_en}", fg=MUTED, parent=f, size=11, pady=(0, 0))
            for w in [f, *f.winfo_children()]:
                w.configure(bg=FIELD)
        if not wrong:
            self.p("Keine Fehler. 🎉", fg=GOOD)

        if s["passed"]:
            st = progress.stats(self.cfg["concept_streak"])
            self.p(f"Serie: {st['streak']} Tag(e) · {st['mastered']} Konzepte gemeistert.", fg=MUTED, pady=(10, 6))
            self.button("Zum Desktop", lambda: self.quit(completed=True))
        elif retry:
            self.p(f"Nächster Versuch: dieselben Themen und Konzepte, aber neue Sätze und Antworten.", fg=MUTED, pady=(10, 6))
            self.button(f"Versuch {exam.attempt + 1} von {max_tries} →", lambda: self.begin_attempt(self.next_pending))
        else:
            self.p(f"{max_tries} Versuche sind für heute genug. Beim nächsten Start kommt eine Variation dieses Tests.",
                   fg=ACCENT, pady=(10, 6))
            self.button("Zum Desktop", lambda: self.quit(completed=True))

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
