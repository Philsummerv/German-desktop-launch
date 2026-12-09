"""Fullscreen tkinter gate.

One exam = 6 sections x 1 question (the day's 2 sessions share one reading text), answered straight through with no grading in between. At the end everything
is graded at once (half marks possible on typed, written and spoken answers); 4 of 6 points passes. A failed try is followed
by a varied version, up to max_tries, then the gate lets you in and the next startup begins with a variation.

Any German text can be clicked word by word to mark unknown words; once the day's sessions are used up, sign-in
shows a short quiz on them instead (start_word_quiz). Right-clicking a word opens a small menu: mark it, or ask
Claude what it means in that sentence (free, no points lost).
"""
from __future__ import annotations

import logging
import os
import queue
import random
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from concurrent.futures import Future

from . import audio, charts, exams, grading, progress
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
MARK_BG = "#5a4a12"  # highlight behind words marked as unknown
MARK_FG = "#ffe08a"

LABELS = {
    "vocabulary": "Wortschatz", "grammar": "Grammatik", "reading": "Lesen",
    "listening": "Hören", "writing": "Schreiben", "speaking": "Sprechen",
}
ICONS = {"vocabulary": "🔤", "grammar": "🧩", "reading": "📖", "listening": "🎧", "writing": "✍", "speaking": "🎤"}


def sentence_at(text: str, offset: int) -> str:
    """The sentence of `text` that contains character `offset`."""
    pos = 0
    for part in re.split(r"(?<=[.!?])\s+", text):
        start = text.find(part, pos)
        if start <= offset < start + len(part) + 1:
            return part.strip()
        pos = start + len(part)
    return text.strip()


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
        self.quiz_mode = False
        self._gtexts: list[tk.Text] = []  # clickable German texts on screen, for re-highlighting
        self._pop: tk.Frame | None = None  # the right-click word menu, if open
        self._meanings: dict[tuple[str, str], object] = {}  # (word, sentence) -> WordMeaning, so repeats are free
        try:
            self.marked = {progress.word_key(w) for w, _ in progress.marked_words_24h()}
        except Exception:
            log.exception("Loading marked words failed")
            self.marked = set()
        self.transcriber = None
        self.blocker = None
        self.started = time.time()

        self.root = tk.Tk()
        self.root.title("Deutsch zuerst")
        self.root.configure(bg=BG)
        self._setup_window()
        self._build_shell()
        self.root.bind_all("<Control-Shift-KeyPress-F12>", lambda e: self.show_emergency())
        self.root.bind_all("<Button-1>", self._click_outside_pop, add="+")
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

        self._screens = None
        self.root.overrideredirect(True)
        self._fit_screens()
        self.root.attributes("-topmost", True)
        self.root.protocol("WM_DELETE_WINDOW", lambda: None)
        lockdown.disable_task_manager()
        self.blocker = lockdown.KeyboardBlocker()
        self.blocker.start()
        self.root.after(500, self._keep_on_top)

    def _fit_screens(self):
        """Cover every monitor and centre the content on the primary one, and keep it so.

        The gate opens at sign-in and on wake, while monitors are still connecting or going to sleep (here a
        1080p laptop at 125% plus a 4K screen at 150%). Each time the layout changes, Windows moves or resizes
        this window, so the layout measured at startup goes stale and the content ends up shifted or cut off.
        Called on every keep-on-top tick: it re-measures and re-fits whenever the screens or the window changed.
        """
        from . import lockdown

        vx, vy, vw, vh = lockdown.virtual_screen()
        pw, ph = lockdown.primary_size()
        screens = (vx, vy, vw, vh, pw, ph)
        try:
            actual = lockdown.window_rect(int(self.root.wm_frame(), 16))
        except Exception:
            actual = None
        if screens == self._screens and actual in (None, (vx, vy, vw, vh)):
            return
        if self._screens is not None and screens != self._screens:
            log.info("Display changed: screens %s -> %s, window was at %s; re-fitting", self._screens, screens, actual)
        self._screens = screens
        self.screen_h = ph
        self.root.geometry(f"{vw}x{vh}+{vx}+{vy}")
        # Centre the content on the primary monitor (which sits at 0,0 in virtual-screen coordinates).
        self.panel_place = dict(x=-vx + pw // 2, y=-vy + ph // 2, relx=0, rely=0, anchor="center")
        for w in (getattr(self, "card", None), getattr(self, "_emerg", None)):
            if w is not None and w.winfo_exists():
                w.place(**self.panel_place)
        if getattr(self, "card", None) is not None:
            self._fit_body()

    def _keep_on_top(self):
        from . import lockdown

        try:
            self._fit_screens()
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
        foot = tk.Frame(self.card, bg=CARD)
        foot.pack(fill="x", pady=(10, 0))
        self.mark_lbl = tk.Label(foot, text="", font=(FONT, 10), fg=MUTED, bg=CARD)
        self.mark_lbl.pack(side="left")
        tk.Button(foot, text="Notfall (Strg+Umschalt+F12)", command=self.show_emergency, font=(FONT, 9),
                  bg=CARD, fg="#6b7480", activebackground=FIELD, activeforeground=MUTED, relief="flat", bd=0,
                  cursor="hand2").pack(side="right")
        self._update_mark_lbl()
        self.render_chips()

    def _fit_body(self, _=None):
        win_h = self.root.winfo_height()
        max_h = (win_h if self.dev and win_h > 300 else self.screen_h) - (320 if self.dev else 300)
        self.canvas.configure(height=max(200, min(self.body.winfo_reqheight(), max_h)), scrollregion=self.canvas.bbox("all"))

    def _wheel(self, e):
        self.close_pop()
        if not getattr(e.widget, "own_scroll", False):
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
        self.close_pop()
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

    # ---------------------------------------------------------------- clickable German text (word marking)
    def german(self, text: str, parent=None, size=12, fg=TEXT, prefix: str = "", pady=(0, 8), width=870):
        """Read-only German text. Click a word (or drag over a phrase) to mark it as unknown; click again to unmark."""
        parent = parent or self.body
        bg = parent.cget("bg")
        holder = tk.Frame(parent, bg=bg, width=width, height=size * 2)
        holder.pack(anchor="w", fill="x", pady=pady)
        holder.pack_propagate(False)
        font = (FONT, size)
        t = tk.Text(holder, wrap="word", font=font, bg=bg, fg=fg, relief="flat", bd=0, highlightthickness=0, padx=0,
                    pady=0, height=1, width=1, cursor="arrow", selectbackground="#3a4a60", exportselection=False,
                    inactiveselectbackground="#3a4a60")
        t.pack(fill="both", expand=True)
        if prefix:
            t.insert("end", prefix, ("prefix",))
        t.insert("end", text)
        t.tag_configure("prefix", foreground=MUTED)
        t.tag_configure("marked", background=MARK_BG, foreground=MARK_FG)
        t.configure(state="disabled")
        t.german_text = text
        line_px = tkfont.Font(font=font).metrics("linespace")

        def fit(_e=None):
            try:
                n = t.count("1.0", "end", "displaylines")
            except tk.TclError:
                return
            n = n[0] if isinstance(n, tuple) else (n or 1)
            holder.configure(height=max(1, n) * line_px + 4)

        def release(e):
            if self._pop is not None:  # a click while the word menu is open only closes it
                self.close_pop()
                t.tag_remove("sel", "1.0", "end")
                return
            if t.tag_ranges("sel"):
                phrase = t.get("sel.first", "sel.last")
                t.tag_remove("sel", "1.0", "end")
                if phrase.strip() and len(phrase.split()) <= 5:
                    self.toggle_mark(phrase, text)
                return
            idx = t.index(f"@{e.x},{e.y}")
            if "prefix" in t.tag_names(idx):
                return
            word = t.get(f"{idx} wordstart", f"{idx} wordend")
            if any(ch.isalpha() for ch in word):
                self.toggle_mark(word, text)

        def right_click(e):
            idx = t.index(f"@{e.x},{e.y}")
            if "prefix" in t.tag_names(idx):
                return "break"
            word = t.get(f"{idx} wordstart", f"{idx} wordend").strip()
            if any(ch.isalpha() for ch in word):
                offset = len(t.get("1.0", idx)) - len(prefix)
                self.word_menu(e, word, sentence_at(text, offset), text)
            return "break"

        t.bind("<ButtonRelease-1>", release)
        t.bind("<Button-3>", right_click)
        t.bind("<Double-Button-1>", lambda e: "break")
        t.bind("<Configure>", fit)
        self.root.after_idle(fit)
        self._gtexts.append(t)
        self._highlight(t)
        return t

    def toggle_mark(self, word: str, context: str):
        key = progress.word_key(word)
        if not key:
            return
        sentence = next((x for x in re.split(r"(?<=[.!?])\s+", context) if key in x.casefold()), context)
        try:
            if key in self.marked:
                progress.unmark_word(word)
                self.marked.discard(key)
            else:
                progress.mark_word(word, sentence.strip())
                self.marked.add(key)
        except Exception:
            log.exception("Saving a marked word failed")
        self._gtexts = [t for t in self._gtexts if t.winfo_exists()]
        for t in self._gtexts:
            self._highlight(t)
        self._update_mark_lbl()

    # ---------------------------------------------------------------- right-click word menu
    def close_pop(self):
        if self._pop is not None:
            try:
                self._pop.destroy()
            except tk.TclError:
                pass
            self._pop = None

    def _click_outside_pop(self, e):
        pop = self._pop
        if pop is None or not pop.winfo_exists():
            return
        w = e.widget
        while w is not None:
            if w is pop:
                return
            w = getattr(w, "master", None)
        if not hasattr(e.widget, "german_text"):  # German texts close it themselves (without marking a word)
            self.close_pop()

    def word_menu(self, e, word: str, sentence: str, context: str):
        """Small floating menu at the cursor: mark the word for the quiz, or see what it means in this sentence."""
        self.close_pop()
        pop = tk.Frame(self.root, bg=FIELD, padx=14, pady=10, highlightthickness=1, highlightbackground="#3a4556")
        self._pop = pop
        top = tk.Frame(pop, bg=FIELD)
        top.pack(fill="x")
        tk.Label(top, text=word, font=(FONT, 13, "bold"), fg=ACCENT, bg=FIELD).pack(side="left")
        tk.Button(top, text="✕", command=self.close_pop, font=(FONT, 10), bg=FIELD, fg=MUTED, relief="flat", bd=0,
                  activebackground=CARD, activeforeground=TEXT, cursor="hand2").pack(side="right")
        key = progress.word_key(word)

        def menu_btn(label, cmd):
            b = tk.Button(pop, text=label, command=cmd, font=(FONT, 11), bg=FIELD, fg=TEXT, anchor="w", relief="flat",
                          bd=0, padx=4, pady=3, activebackground="#2c3542", activeforeground=TEXT, cursor="hand2")
            b.pack(fill="x", pady=(4, 0))
            return b

        def mark():
            self.toggle_mark(word, sentence)
            self.close_pop()

        out = tk.Frame(pop, bg=FIELD)

        def meaning():
            look.configure(state="disabled", text="🔎 Bedeutung wird gesucht …")
            cached = self._meanings.get((key, sentence))
            if cached is not None:
                show(cached)
                return
            if self.tutor is None:
                look.configure(text="🔎 Offline – keine Übersetzung möglich")
                return

            def done(m):
                self._meanings[(key, sentence)] = m
                if self._pop is pop and pop.winfo_exists():
                    show(m)

            def failed(err):
                if self._pop is pop and pop.winfo_exists():
                    look.configure(text=f"🔎 Ging nicht ({type(err).__name__})", state="normal")

            self.bg(lambda: self.tutor.word_meaning(word, sentence, context), done, failed)

        def show(m):
            look.pack_forget()
            out.pack(fill="x", pady=(8, 0))
            unit = m.unit_de if m.unit_de.strip().casefold() != word.casefold() else ""
            head = f"{unit}  →  {m.base_form}" if unit else m.base_form
            tk.Label(out, text=head, font=(FONT, 11), fg=MUTED, bg=FIELD, wraplength=360, justify="left",
                     anchor="w").pack(fill="x")
            tk.Label(out, text=f"hier: {m.meaning_en}", font=(FONT, 12, "bold"), fg=TEXT, bg=FIELD, wraplength=360,
                     justify="left", anchor="w").pack(fill="x", pady=(2, 2))
            if m.note_en:
                tk.Label(out, text=m.note_en, font=(FONT, 10), fg=TEXT, bg=FIELD, wraplength=360, justify="left",
                         anchor="w").pack(fill="x")
            self.root.after_idle(place)

        menu_btn("🖍 Markierung entfernen" if key in self.marked else "🖍 Für das Wörter-Quiz markieren", mark)
        look = menu_btn("🔎 Was heißt das hier? (kostenlos)", meaning)

        def place():
            if not pop.winfo_exists():
                return
            pop.update_idletasks()
            rw, rh = self.root.winfo_width(), self.root.winfo_height()
            pw, ph = max(pop.winfo_reqwidth(), 260), pop.winfo_reqheight()
            x = min(e.x_root - self.root.winfo_rootx() + 6, rw - pw - 8)
            y = e.y_root - self.root.winfo_rooty() + 18
            if y + ph > rh - 8:
                y = max(8, e.y_root - self.root.winfo_rooty() - ph - 10)
            pop.place(x=max(8, x), y=y)
            pop.lift()

        place()

    def _highlight(self, t: tk.Text):
        t.tag_remove("marked", "1.0", "end")
        for key in self.marked:
            pat = r"\m" + "".join(ch if ch.isalnum() else ("\\s+" if ch == " " else "\\" + ch) for ch in key) + r"\M"
            start = "1.0"
            while True:
                cnt = tk.IntVar()
                pos = t.search(pat, start, stopindex="end", regexp=True, nocase=True, count=cnt)
                if not pos or not cnt.get():
                    break
                end = f"{pos}+{cnt.get()}c"
                if "prefix" not in t.tag_names(pos):
                    t.tag_add("marked", pos, end)
                start = end

    def _update_mark_lbl(self):
        n = len(self.marked)
        self.mark_lbl.configure(
            text="🖍 Wort anklicken = markieren  ·  Rechtsklick = Bedeutung im Satz" + (f"  ·  {n} markiert" if n else ""))

    def textbox(self, height, readonly_text=None, parent=None):
        t = tk.Text(
            parent or self.body, height=height, width=80, wrap="word", font=(FONT, 12), bg=FIELD, fg=TEXT,
            insertbackground=TEXT, relief="flat", padx=12, pady=8, highlightthickness=1,
            highlightbackground="#2c3542", highlightcolor=ACCENT,
        )
        t.pack(fill="x", pady=(0, 6))
        t.own_scroll = True  # the mouse wheel scrolls inside it, not the page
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
            text=f"Thema {n}/{len(themes)}: {p.theme}  ·  Niveau {level}  ·  {passes}/{self.cfg['passes_per_theme']} bestanden"
            + (f"  ·  Versuch {p.attempt} von {self.cfg['max_tries']}" if self.cfg["max_tries"] > 1 else "")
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
            self.german(sec.text, pady=(0, 6))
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
            hint_lbl.configure(text="💡 " + item.hint.replace(" — ", "\n"))
            hint_lbl.pack(fill="x", after=r)

        btn = tk.Button(r, text=f"💡 Hinweis (−{pen:g} %)", command=show, font=(FONT, 9), bg=FIELD, fg=MUTED,
                        activebackground="#2c3542", relief="flat", padx=8, pady=0, cursor="hand2",
                        disabledforeground="#6b7480")
        btn.pack(side="left", padx=(10, 0))
        if idx in self.hints_used:  # section re-rendered: keep it shown
            show()

    # --- item widgets: each returns a getter -> answer text, "" if unanswered, None if skipped
    def _item_choice(self, box, item: ExamItem, idx: int):
        self.german(item.prompt, size=13, parent=box, pady=(0, 4))
        var = tk.StringVar(value="")
        opts = list(item.options)
        random.shuffle(opts)
        grid = tk.Frame(box, bg=CARD)
        grid.pack(fill="x")
        for n, o in enumerate(opts):
            tk.Radiobutton(
                grid, text=o, value=o, variable=var, font=(FONT, 12), fg=TEXT, bg=CARD, selectcolor=FIELD,
                activebackground=CARD, activeforeground=ACCENT, highlightthickness=0, cursor="hand2", anchor="w",
                wraplength=420, justify="left",
            ).grid(row=n // 2, column=n % 2, sticky="w", padx=(0, 24), pady=1)
        return lambda: var.get().strip()

    def _item_type(self, box, item: ExamItem, idx: int):
        self.german(item.prompt, size=13, parent=box, pady=(0, 4))
        e = self.entry(box, width=70)
        e.pack(anchor="w")
        return lambda: e.get().strip()

    def _criteria(self, box, item: ExamItem):
        """What a full-marks answer needs (write/speak)."""
        text = item.criteria_en.strip()
        if not text and item.accept:
            text = "Full marks: answer the task in 1-2 correct German sentences and use " + ", ".join(
                f"„{w}“" for w in item.accept) + "."
        if text:
            self.p("✔ " + text, fg=GOOD, size=11, parent=box, pady=(0, 4))

    def _item_write(self, box, item: ExamItem, idx: int):
        self.german(item.prompt, size=13, parent=box, pady=(0, 2))
        self._criteria(box, item)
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
                self.german(item.prompt, fg=ACCENT, size=11, parent=box, pady=(0, 2), prefix="(Audio geht nicht – hier der Satz:) ")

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
        self.german(item.prompt, size=12, parent=box, pady=(0, 2))
        self._criteria(box, item)
        r = self.row(box)
        heard = tk.Frame(box, bg=CARD)
        heard.pack(fill="x")
        shown = {"lbl": None}

        def reveal(_e=None):
            if shown["lbl"] is None:
                shown["lbl"] = self.german(item.heard_de, fg=ACCENT, size=12, parent=heard, pady=(0, 2))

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
            progress.note_reading(exam)
        except Exception:
            log.exception("Saving progress failed")
        max_tries = self.cfg["max_tries"]
        retry = not s["passed"] and exam.attempt < max_tries
        if retry:  # build the variation while the feedback is read
            self.next_pending = self.builder.start(exam.theme, exam.attempt + 1, exam, s["missed"])
        self._update_info()
        self.clear()
        head = f"{s['correct']:g} von {s['total']} Punkten  ·  {s['percent']:.1f}%"
        if s["passed"]:
            self.h2("✓ Bestanden!  " + head, fg=GOOD)
        else:
            self.h2("✗ Nicht bestanden  " + head, fg=BAD)
            need = -(-s["total"] * self.cfg["pass_percent"] * 2 // 100) / 2  # points, rounded up to the next half
            per_hint = f" (jeder Hinweis −{self.cfg['hint_penalty']:g} %)" if self.cfg["hint_penalty"] else ""
            self.p(f"Zum Bestehen brauchst du {need:g} von {s['total']} Punkten{per_hint}.", fg=MUTED, size=11)
        if s["hints"]:
            self.p(f"💡 {s['hints']} Hinweis(e): −{s['penalty']:g} %  (ohne Hinweise {s['raw_percent']:.0f}%)", fg=ACCENT, size=11)
        if exam.source != "claude":
            self.p("Offline-Test: zählt nicht für den Themen-Fortschritt.", fg=MUTED, size=10)
        r = self.row()
        for c in CATEGORIES:
            ok, n = s["by_cat"][c]
            if n:
                tk.Label(r, text=f"{ICONS[c]} {ok:g}/{n}", font=(FONT, 11, "bold"), bg=FIELD,
                         fg=GOOD if ok == n else (ACCENT if ok >= n - 1 else BAD), padx=10, pady=4).pack(side="left", padx=(0, 6))
        if self.speaking_skipped:
            self.p("Sprechen wurde nicht gewertet.", fg=MUTED, size=10)

        wrong = [r for r in results if not r.correct]
        if wrong:
            self.p("Fehler und halbe Punkte (Wörter anklicken zum Markieren):", bold=True, pady=(12, 4))
        for res in wrong:
            f = tk.Frame(self.body, bg=FIELD, padx=12, pady=8)
            f.pack(fill="x", pady=(0, 6))
            it = res.item
            ask = it.heard_de if it.kind == "speak" else it.prompt
            if res.score:
                self.p(f"½ Punkt", fg=ACCENT, parent=f, size=10, pady=(0, 0), bold=True)
            self.german(ask, parent=f, size=11, pady=(0, 2), prefix=f"{ICONS[res.category]} ", width=850)
            self.p(f"Du: {res.answer or '(leer)'}", fg=ACCENT if res.score else BAD, parent=f, size=11, pady=(0, 2))
            right = res.corrected_de or it.answer
            if it.kind == "translate":
                self.p(f"Richtig: {right}", fg=GOOD, parent=f, size=11, pady=(0, 2))
            else:
                self.german(right, fg=GOOD, parent=f, size=11, pady=(0, 2), prefix="Richtig: ", width=850)
            if res.note and res.note != "(offline check)":
                self.p(f"What went wrong: {res.note}", fg=TEXT, parent=f, size=11, pady=(4, 2))
            for w in [f, *f.winfo_children()]:
                w.configure(bg=FIELD)
            self.explain(f, it)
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
            tries = "Ein Versuch ist" if max_tries == 1 else f"{max_tries} Versuche sind"
            self.p(f"{tries} genug für diese Sitzung. Beim nächsten Start kommt eine Variation dieses Tests.",
                   fg=ACCENT, pady=(10, 6))
            self.button("Zum Desktop", lambda: self.quit(completed=True))

    # ---------------------------------------------------------------- explanations (results screens)
    def _sub(self, parent, text):
        tk.Label(parent, text=text, font=(FONT, 10, "bold"), fg=ACCENT, bg=parent.cget("bg"), anchor="w").pack(fill="x", pady=(8, 2))

    def _line(self, parent, text, fg=TEXT, size=11, bold=False):
        tk.Label(parent, text=text, font=(FONT, size, "bold") if bold else (FONT, size), fg=fg, bg=parent.cget("bg"),
                 wraplength=840, justify="left", anchor="w").pack(fill="x")

    def explain(self, f, it: ExamItem):
        """Why the answer is right, what the other options mean, the whole sentence in English, and a chart."""
        if it.explanation_en:
            self._sub(f, f"Why “{it.answer}” is right" if it.kind in ("choice", "type") else "Why")
            self._line(f, it.explanation_en)
        if it.options_en:
            self._sub(f, "The other options")
            for o in it.options_en:
                self._line(f, "• " + o, fg=MUTED)
        if it.breakdown or it.translation_en:
            self._sub(f, "The whole sentence in English")
            if it.breakdown:
                g = tk.Frame(f, bg=f.cget("bg"))
                g.pack(anchor="w", fill="x")
                for r, chunk in enumerate(it.breakdown):
                    de, _, en = chunk.partition(" = ")
                    hot = "*" in de
                    de = de.replace("*", "")
                    tk.Label(g, text=de, font=(FONT, 11, "bold"), fg=ACCENT if hot else TEXT, bg=g.cget("bg"),
                             anchor="w", wraplength=380, justify="left").grid(row=r, column=0, sticky="nw", padx=(8, 14))
                    tk.Label(g, text=en.replace("*", ""), font=(FONT, 11), fg=ACCENT if hot else MUTED, bg=g.cget("bg"),
                             anchor="w", wraplength=440, justify="left").grid(row=r, column=1, sticky="nw")
            if it.translation_en:
                self._line(f, "= " + it.translation_en, fg=GOOD)
        ch = charts.chart_for(it)
        if ch:
            self._sub(f, ch["title"])
            g = tk.Frame(f, bg=BG, padx=1, pady=1)
            g.pack(anchor="w")
            grid = [ch["cols"], *ch["rows"]]
            for r, cells in enumerate(grid):
                for c, cell in enumerate(cells):
                    hot = (r, c) in ch["hl"]
                    head = r == 0 or c == 0
                    tk.Label(g, text=cell, font=(FONT, 11, "bold") if head or hot else (FONT, 11),
                             fg=BG if hot else (MUTED if head else TEXT), bg=ACCENT if hot else (CARD if head else FIELD),
                             padx=10, pady=3, anchor="w", wraplength=420, justify="left").grid(row=r, column=c, sticky="nsew", padx=1, pady=1)
            if ch["note"]:
                self._line(f, ch["note"], fg=MUTED, size=10)

    # ---------------------------------------------------------------- word quiz (after the day's sessions)
    def start_word_quiz(self, tutor_factory, words: list[tuple[str, str]], quiz_no: int, quiz_max: int):
        """A short multiple-choice quiz on the words marked in the last 24 hours. No pass mark, no retries."""
        self.quiz_mode = True
        for w in self.chips.winfo_children():
            w.destroy()
        self.info_lbl.configure(text=f"Wörter-Quiz {quiz_no} von {quiz_max} heute  ·  {len(words)} markierte Wörter")
        self.clear()
        self.h2("🖍 Deine markierten Wörter")
        status = self.p("Quiz wird erstellt …", fg=MUTED)

        def build():
            deadline = time.time() + min(30, self.cfg.get("offline_wait_seconds", 60))
            while True:
                try:
                    tutor = tutor_factory()
                    tutor.ping()
                    self.tutor = tutor  # also lets right-click meanings work on the quiz screen
                    break
                except Exception:
                    if time.time() > deadline:
                        return None
                    time.sleep(3)
            return tutor.word_quiz(words)

        def built(quiz):
            if quiz is None or not quiz.items:
                status.configure(text="Offline – das Wörter-Quiz fällt diesmal aus.", fg=BAD)
                self.button("Zum Desktop", lambda: self.quit())
                return
            self.mode_lbl.configure(text="online · Claude")
            self.render_word_quiz(quiz.items)

        def failed(e):
            status.configure(text=f"Das Wörter-Quiz ging nicht ({type(e).__name__}).", fg=BAD)
            self.button("Zum Desktop", lambda: self.quit())

        self.bg(build, built, failed)

    def render_word_quiz(self, items: list[ExamItem]):
        items = [it for it in items if it.kind == "choice" and it.answer in it.options]
        self.clear()
        self.h2("🖍 Wörter-Quiz")
        self.p("Wörter, die du heute markiert hast. Kein Bestehen nötig – einfach üben.", fg=MUTED, size=10)
        getters = []
        for k, it in enumerate(items):
            box = tk.Frame(self.body, bg=CARD)
            box.pack(fill="x", pady=(10, 2))
            tk.Label(box, text=f"{k + 1}. {it.instruction}", font=(FONT, 10), fg=MUTED, bg=CARD, anchor="w").pack(fill="x")
            getters.append(self._item_choice(box, it, k))
        r = self.row()
        msg = tk.Label(r, text="", font=(FONT, 11), fg=BAD, bg=CARD)

        def done():
            vals = [g() for g in getters]
            missing = [k + 1 for k, v in enumerate(vals) if not v]
            if missing:
                msg.configure(text="Noch offen: " + ", ".join(map(str, missing)))
                return
            self.show_word_quiz_result(items, vals)

        self.button("Fertig ✓", done, parent=r, side="left")
        msg.pack(side="left", padx=8)
        self.root.after(80, self._fit_body)

    def show_word_quiz_result(self, items: list[ExamItem], answers: list[str]):
        right = [grading.normalize(a) == grading.normalize(it.answer) for it, a in zip(items, answers)]
        try:
            progress.record_word_quiz(sum(right), len(items))
        except Exception:
            log.exception("Saving the word quiz failed")
        self.clear()
        n = sum(right)
        self.h2(f"{'✓' if n == len(items) else '🖍'} {n} von {len(items)} richtig", fg=GOOD if n == len(items) else ACCENT)
        for it, a, ok in zip(items, answers, right):
            if ok:
                continue
            f = tk.Frame(self.body, bg=FIELD, padx=12, pady=8)
            f.pack(fill="x", pady=(0, 6))
            self.german(it.prompt, parent=f, size=11, pady=(0, 2), width=850)
            self.p(f"Du: {a}", fg=BAD, parent=f, size=11, pady=(0, 2))
            self.p(f"Richtig: {it.answer}", fg=GOOD, parent=f, size=11, pady=(0, 2))
            for w in [f, *f.winfo_children()]:
                w.configure(bg=FIELD)
            self.explain(f, it)
        if n == len(items):
            self.p("Alles richtig. 🎉", fg=GOOD)
        self.button("Zum Desktop", lambda: self.quit(), parent=self.body)
        self.root.after(80, self._fit_body)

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
