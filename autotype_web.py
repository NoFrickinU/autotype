"""AutoType (Natural Docs Typer) web UI for the launcher.

All the typing, training, pacing, humanize and model logic is natural_typer.py, unchanged.
This file swaps its tkinter window for a web page: the widgets become small in-memory stand-ins
that the page reads and writes, and every UI action runs on one "UI thread", like tkinter did.
The desktop app (natural_typer.py / AutoType.exe) still works on its own and shares the same data.

Run standalone: `python autotype_web.py` then open http://127.0.0.1:5000
"""
import heapq
import itertools
import os
import sys
import threading
import time
import types

from flask import Flask, jsonify, request

PORT = int(os.environ.get("PORT", 5000))


# ---------------------------------------------------------------- tkinter stand-ins
class TclError(Exception):
    pass


class _Var:
    cast = str

    def __init__(self, master=None, value=None):
        self._v = value

    def get(self):
        try:
            return self.cast(self._v)
        except (TypeError, ValueError) as e:
            raise TclError(str(e))

    def set(self, v):
        self._v = v


class StringVar(_Var):
    cast = str


class IntVar(_Var):
    cast = int


class DoubleVar(_Var):
    cast = float


class BooleanVar(_Var):
    cast = bool


class Widget:
    """Label / button / frame stand-in: remembers text, colours and state for the page."""

    def __init__(self, text="", state="normal", **kw):
        self.opts = {"text": text, "state": state, **kw}

    def config(self, **kw):
        if "foreground" in kw:
            kw["fg"] = kw.pop("foreground")
        self.opts.update(kw)

    configure = config

    def cget(self, k):
        return self.opts.get(k)

    def __setitem__(self, k, v):
        self.opts[k] = v

    def __getitem__(self, k):
        return self.opts.get(k)

    def focus_set(self):
        pass

    def winfo_ismapped(self):
        return True

    def pack(self, *a, **k):
        pass

    def pack_forget(self):
        pass


class Text(Widget):
    """ScrolledText stand-in. Only the indexes natural_typer uses: "1.0", "end", "end-1c", "insert"."""

    def __init__(self):
        super().__init__()
        self.value = ""
        self.cursor = 0
        self.rev = 0  # bumped when the app changes the text, so the page knows to reload it

    def _pos(self, idx):
        if idx in ("1.0", None):
            return 0
        if idx in ("end", "end-1c"):
            return len(self.value)
        if idx == "insert":
            return min(self.cursor, len(self.value))
        raise TclError(f"index {idx!r} not supported")

    def get(self, a="1.0", b="end"):
        return self.value[self._pos(a):self._pos(b)]

    def delete(self, a="1.0", b=None):
        i, j = self._pos(a), self._pos(b) if b is not None else self._pos(a) + 1
        self.value = self.value[:i] + self.value[j:]
        self.rev += 1

    def insert(self, idx, text, *tags):
        i = self._pos(idx)
        self.value = self.value[:i] + text + self.value[i:]
        self.cursor = i + len(text)
        self.rev += 1

    def mark_set(self, name, idx):
        if name == "insert":
            self.cursor = self._pos(idx)

    def edit_modified(self, flag=None):
        return False

    def see(self, *a):
        pass


class Root:
    """tk.Tk stand-in. after() queues work on the UI thread."""

    def __init__(self, ui):
        self.ui = ui
        self.title_text = "AutoType"

    def after(self, ms, fn=None, *args):
        if fn is not None:
            self.ui.schedule(ms / 1000.0, fn, *args)

    def title(self, t=None):
        if t is not None:
            self.title_text = t
        return self.title_text

    def winfo_exists(self):
        return True

    def __getattr__(self, name):  # geometry, minsize, iconbitmap, lift, attributes, focus_force, protocol, destroy...
        return lambda *a, **k: None


class UIThread:
    """Runs everything that touched widgets one at a time, like tkinter's mainloop."""

    def __init__(self):
        self.q, self.cv, self.seq = [], threading.Condition(), itertools.count()
        threading.Thread(target=self._loop, daemon=True, name="ui").start()

    def schedule(self, delay, fn, *args):
        with self.cv:
            heapq.heappush(self.q, (time.monotonic() + delay, next(self.seq), fn, args, None))
            self.cv.notify()

    def call(self, fn, *args, timeout=30):
        box = {"done": threading.Event()}
        with self.cv:
            heapq.heappush(self.q, (time.monotonic(), next(self.seq), fn, args, box))
            self.cv.notify()
        if not box["done"].wait(timeout):
            raise TimeoutError("The app is busy, try again.")
        if "err" in box:
            raise box["err"]
        return box.get("res")

    def _loop(self):
        while True:
            with self.cv:
                while not self.q or self.q[0][0] > time.monotonic():
                    self.cv.wait(None if not self.q else max(0.0, self.q[0][0] - time.monotonic()))
                _, _, fn, args, box = heapq.heappop(self.q)
            try:
                res = fn(*args)
                if box:
                    box["res"] = res
            except Exception as e:  # tkinter would print and keep going
                import traceback
                traceback.print_exc()
                if box:
                    box["err"] = e
            finally:
                if box:
                    box["done"].set()


dialogs, _dialog_ids = [], itertools.count(1)


def _dialog(kind):
    def show(title="", message="", **_):
        dialogs.append({"id": next(_dialog_ids), "kind": kind, "title": title, "message": message})
        return "ok"
    return show


messagebox = types.ModuleType("tkinter.messagebox")
messagebox.showinfo, messagebox.showerror, messagebox.showwarning = _dialog("info"), _dialog("error"), _dialog("warning")
messagebox.askyesno = lambda *a, **k: True  # the page asks before calling (only Reset Profile uses this)
ttk = types.ModuleType("tkinter.ttk")
scrolledtext = types.ModuleType("tkinter.scrolledtext")
scrolledtext.ScrolledText = Text
tk = types.ModuleType("tkinter")
tk.__dict__.update(StringVar=StringVar, IntVar=IntVar, DoubleVar=DoubleVar, BooleanVar=BooleanVar, TclError=TclError,
                   END="end", INSERT="insert", Tk=Root, messagebox=messagebox, ttk=ttk, scrolledtext=scrolledtext)
sys.modules.update({"tkinter": tk, "tkinter.messagebox": messagebox, "tkinter.ttk": ttk,
                    "tkinter.scrolledtext": scrolledtext})

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import natural_typer as nt  # noqa: E402  (must come after the stand-ins are in place)

HEAVY = nt.HEAVY_MODEL_LABEL


class Key:
    """A key event from the page, with the browser's own timestamp (seconds)."""

    def __init__(self, e):
        self.keycode = e.get("code") or e.get("key")
        k = e.get("key") or ""
        self.keysym = {"Backspace": "BackSpace", "Enter": "Return", "Tab": "Tab"}.get(k, k)
        self.char = "\r" if k == "Enter" else "\t" if k == "Tab" else k if len(k) == 1 else ""
        self.t = float(e.get("t", 0)) / 1000.0


# ---------------------------------------------------------------- the app, minus its window
class WebTyper(nt.NaturalTyperApp):
    def __init__(self, ui):
        self.ui = ui
        self.flags = {"humanize": False}
        self.summary = None
        self.mm = {"progress": "Ready.", "downloading": None, "cancelled": False, "proc": None}
        self.countdown_until = None
        super().__init__(Root(ui))

    # the window, as stand-ins with the same names natural_typer uses
    def _build_ui(self):
        W = Widget
        self.status_label = W("STATUS: IDLE", bg="#4a5568")
        self.stats_label, self.ollama_status_label, self.persona_label = W(""), W("AI: Checking..."), W("")
        self.model_combo = W(values=[])
        self.ai_frame, self.train_frame = W("Local Qwen 2.5 Coder AI Engine"), W(
            "1. Train Your Typing Cadence (Record naturally, then AI analyzes your habits)" if self.has_ai
            else "1. Train Your Typing Cadence (Record naturally to personalize your typing)")
        self.record_btn, self.prompt_btn = W("Start Recording"), W("AI Practice Prompt")
        self.train_info_label = W("Type 2-3 sentences naturally.")
        self.train_box, self.draft_box, self.input_box = Text(), Text(), Text()
        self.humanize_style_combo, self.humanize_btn = W(), W("Humanize")
        self.progress_var = DoubleVar(value=0.0)
        self.progress_bar, self.progress_label = W(), W("0 / 0 keystrokes")
        self.toggle_type_btn, self.preplan_btn = W("Start / Pause Typing (F8)"), W("Pre-Plan Pacing with AI")
        self._update_humanize_button_state()

    def _update_humanize_button_state(self):
        self.flags["humanize"] = HEAVY in self.ollama.list_models()
        if self.flags["humanize"]:
            self.humanize_btn.config(state="normal")

    def _sync_ai_visibility(self):
        self.has_ai = bool(self.ollama.list_models())
        self.train_frame.config(text="1. Train Your Typing Cadence (Record naturally, then AI analyzes your habits)"
                                if self.has_ai else "1. Train Your Typing Cadence (Record naturally to personalize your typing)")
        self._update_humanize_button_state()
        self.refresh_ollama_models()

    # typing-cadence recording, timed by the browser (network delay doesn't skew it)
    def _on_train_key_press(self, event):
        if not self.is_recording:
            return
        now = event.t
        if event.keycode not in self._press_times:
            self._press_times[event.keycode] = now
        ch = self._event_to_char(event)
        if ch and self._last_release_time is not None and self._last_char:
            self._rec_flights.append((self._last_char, ch, max(0.0, now - self._last_release_time)))

    def _on_train_key_release(self, event):
        if not self.is_recording:
            return
        now = event.t
        pressed_at = self._press_times.pop(event.keycode, None)
        if pressed_at is not None:
            self._rec_dwells.append(max(0.0, now - pressed_at))
        if event.keysym == "BackSpace":
            self._rec_backspaces += 1
            self._rec_keys += 1
            self._last_release_time = now
            return
        ch = self._event_to_char(event)
        if ch:
            self._rec_keys += 1
            self._last_char = ch
            self._last_release_time = now
            self.train_info_label.config(text=f"Recording... {self._rec_keys} keystrokes captured")

    @staticmethod
    def _event_to_char(event):
        if event.keysym == "Return":
            return "\n"
        if event.keysym == "Tab":
            return "\t"
        if event.char and len(event.char) == 1 and ord(event.char) >= 32:
            return event.char
        return ""

    # humanize summary: shown as a dialog on the page
    def _show_humanize_summary(self, original_text, humanized_text, changes):
        self.summary = {"original": original_text, "orig_words": len(original_text.split()),
                        "new_words": len(humanized_text.split()), "changes": changes}

    def revert_humanize(self):
        if self.summary:
            self.input_box.delete("1.0", "end")
            self.input_box.insert("1.0", self.summary["original"])
            self._on_texts_changed()
            self._set_status("REVERTED HUMANIZE", "#4a5568")
        self.summary = None

    # AI model manager (was a popup window)
    def model_rows(self):
        installed = set(self.ollama.list_models())
        rows = []
        for label, fname in nt.MODEL_TIERS.items():
            path = os.path.join(nt.MODELS_DIR, fname)
            part = os.path.getsize(path) / (1024 ** 3) if os.path.exists(path) else 0
            rows.append({"label": label, "file": fname, "installed": label in installed,
                         "gb": round(part, 2)})
        return rows

    def mm_delete(self, label):
        fname = nt.MODEL_TIERS[label]
        if self.selected_model.get() == label:
            self.ollama.stop()
        try:
            os.remove(os.path.join(nt.MODELS_DIR, fname))
        except OSError:
            pass
        self._sync_ai_visibility()

    def mm_cancel(self):
        self.mm["cancelled"] = True
        p = self.mm.get("proc")
        if p and p.poll() is None:
            try:
                p.terminate()
            except Exception:
                pass

    def mm_download(self, label):
        import subprocess
        if self.mm["downloading"]:
            return
        fname = nt.MODEL_TIERS[label]
        dest = os.path.join(nt.MODELS_DIR, fname)
        self.mm.update(downloading=label, cancelled=False, progress=f"Starting {fname}...")

        def _worker():
            ok, last_err = False, "Download failed."
            for url in nt.MODEL_URLS.get(label, []):
                if self.mm["cancelled"]:
                    break
                proc = subprocess.Popen(["curl.exe", "-L", "-f", "-s", "-S", "-C", "-", "--retry", "5",
                                         "--retry-delay", "2", "-o", dest, url],
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.PIPE, creationflags=0x08000000)
                self.mm["proc"] = proc
                while proc.poll() is None:
                    if self.mm["cancelled"]:
                        proc.terminate()
                        break
                    mb = os.path.getsize(dest) / (1024 ** 2) if os.path.exists(dest) else 0.0
                    self.mm["progress"] = f"Downloading {fname}... {mb:,.0f} MB saved (keep AutoType open)"
                    time.sleep(0.6)
                _, err = proc.communicate()
                if not self.mm["cancelled"] and proc.returncode == 0 and os.path.isfile(dest) \
                        and os.path.getsize(dest) > 50_000_000:
                    ok = True
                    break
                last_err = err.decode("utf-8", "ignore").strip() or f"exit code {proc.returncode}"

            def _finish():
                self.mm["downloading"] = None
                if self.mm["cancelled"]:
                    self.mm["progress"] = "Download cancelled (partial file kept for resume)."
                elif ok:
                    self.mm["progress"] = f"Installed {fname}! Unlocking AI features..."
                    self.selected_model.set(label)
                    self._sync_ai_visibility()
                else:
                    self.mm["progress"] = f"Error: {last_err[:120]}"
            self.root.after(0, _finish)

        threading.Thread(target=_worker, daemon=True).start()

    # start with a countdown, so there's time to click into the Doc
    def start_countdown(self, seconds):
        if self.is_typing.is_set() or self.is_recording:
            return
        self.countdown_until = time.time() + seconds

        def tick():
            if self.countdown_until is None:
                return
            left = self.countdown_until - time.time()
            if left <= 0.05:
                self.countdown_until = None
                if not self.is_typing.is_set():
                    self.toggle_typing()
                return
            self._set_status(f"STARTING IN {int(left) + 1}s - CLICK INTO YOUR DOC", "#d69e2e")
            self.root.after(min(250, int(left * 1000)), tick)
        tick()

    def cancel_countdown(self):
        if self.countdown_until is not None:
            self.countdown_until = None
            self._set_status("IDLE", "#4a5568")

    def set_hotkey(self, key):
        if key in ("F6", "F7", "F8", "F9", "F10"):
            self.hotkey_name.set(key)
            self._bind_global_hotkey()

    def set_text(self, box, text, cursor=None, from_app=False):
        w = {"train": self.train_box, "draft": self.draft_box, "final": self.input_box}[box]
        if w.value != text:
            w.value = text
            if from_app:
                w.rev += 1
            if box != "train":
                self._on_texts_changed()
        if cursor is not None:
            w.cursor = int(cursor)

    def snapshot(self):
        o = lambda w: dict(w.opts)  # noqa: E731
        script_len = len(self._script) if self._script else 0
        return {
            "title": self.root.title_text, "has_ai": self.has_ai, "status": o(self.status_label),
            "stats": self.stats_label["text"], "ai_status": o(self.ollama_status_label),
            "models": list(self.model_combo["values"] or []), "model": self.selected_model.get(),
            "ai_pacing": bool(self.use_ai_pacing.get()), "persona": self.persona_label["text"],
            "train_title": self.train_frame["text"], "record": o(self.record_btn), "prompt": o(self.prompt_btn),
            "train_info": self.train_info_label["text"], "humanize": {**o(self.humanize_btn), "visible": self.flags["humanize"]},
            "style": self.humanize_style.get(), "revise_pct": self.revise_pct._v, "speed": self.speed_mult._v,
            "join_wrapped": bool(self.join_wrapped.get()), "break_level": self.break_level.get(),
            "break_levels": list(nt.BREAK_LEVELS), "hotkey": self.hotkey_name.get(),
            "progress": self.progress_var._v, "progress_text": self.progress_label["text"],
            "toggle": o(self.toggle_type_btn), "preplan": o(self.preplan_btn),
            "typing": self.is_typing.is_set(), "recording": self.is_recording, "countdown": self.countdown_until is not None,
            "index": self.current_index, "total": script_len,
            "texts": {k: {"rev": w.rev} for k, w in (("train", self.train_box), ("draft", self.draft_box), ("final", self.input_box))},
            "dialogs": dialogs[-5:], "summary": self.summary,
            "mm": {"rows": self.model_rows(), "progress": self.mm["progress"], "downloading": self.mm["downloading"],
                   "folder": nt.MODELS_DIR},
        }


ui = UIThread()
typer = ui.call(WebTyper, ui, timeout=60)
app = Flask(__name__)
app.json.sort_keys = False

ACTIONS = {
    "toggle_typing": lambda: typer.toggle_typing(),
    "start_countdown": lambda seconds=5: typer.start_countdown(max(0, min(30, float(seconds)))),
    "cancel_countdown": lambda: typer.cancel_countdown(),
    "reset_progress": lambda: typer.reset_progress(),
    "toggle_recording": lambda: typer.toggle_recording(),
    "practice_prompt": lambda: typer.generate_practice_prompt(),
    "reset_profile": lambda: typer.reset_profile(),
    "clear_train": lambda: typer.train_box.delete("1.0", "end"),
    "humanize": lambda: typer.trigger_humanize_final(),
    "revert_humanize": lambda: typer.revert_humanize(),
    "close_summary": lambda: setattr(typer, "summary", None),
    "copy_to_draft": lambda: typer._copy_final_to_draft(),
    "add_mistakes": lambda: typer._add_draft_mistakes(),
    "from_cursor": lambda: typer._start_from_cursor(),
    "preplan": lambda: typer.trigger_preplan(),
    "refresh_models": lambda: typer.refresh_ollama_models(),
    "set_hotkey": lambda key: typer.set_hotkey(key),
    "mm_download": lambda label: typer.mm_download(label),
    "mm_cancel": lambda: typer.mm_cancel(),
    "mm_delete": lambda label: typer.mm_delete(label),
    "dismiss": lambda id: dialogs.__setitem__(slice(None), [d for d in dialogs if d["id"] != id]),
}


def _set_field(name, value):
    t = typer
    if name == "model":
        if value in (t.model_combo["values"] or []):
            t.selected_model.set(value)
            t.refresh_ollama_models()
    elif name == "ai_pacing":
        t.use_ai_pacing.set(bool(value))
    elif name == "style" and value in ("Natural", "Academic"):
        t.humanize_style.set(value)
    elif name == "revise_pct":
        t.revise_pct.set(max(0, min(100, int(value))))
        t._on_revise_changed()
    elif name == "speed":
        t.speed_mult.set(max(0.5, min(4.0, round(float(value), 2))))
    elif name == "join_wrapped":
        t.join_wrapped.set(bool(value))
        t._on_texts_changed()
    elif name == "break_level" and value in nt.BREAK_LEVELS:
        t.break_level.set(value)


@app.get("/")
def home():
    return PAGE


@app.get("/api/state")
def api_state():
    return jsonify(typer.snapshot())


@app.get("/api/text")
def api_text_get():
    return jsonify({k: {"value": w.value, "rev": w.rev} for k, w in
                    (("train", typer.train_box), ("draft", typer.draft_box), ("final", typer.input_box))})


@app.post("/api/text")
def api_text():
    b = request.get_json(force=True)
    ui.call(typer.set_text, b["box"], b.get("text", ""), b.get("cursor"))
    return jsonify(ok=True)


@app.post("/api/set")
def api_set():
    b = request.get_json(force=True)
    try:
        ui.call(_set_field, b["name"], b.get("value"))
    except (ValueError, TypeError):
        return jsonify(ok=False)
    return jsonify(ok=True)


@app.post("/api/action")
def api_action():
    b = request.get_json(force=True)
    fn = ACTIONS.get(b.get("name"))
    if not fn:
        return jsonify(ok=False, message="unknown action"), 400
    if "cursor" in b:  # "From cursor" sends where the caret is in the Final box
        ui.call(lambda: setattr(typer.input_box, "cursor", int(b["cursor"])))
    try:
        ui.call(fn, *b.get("args", []))
    except Exception as e:
        return jsonify(ok=False, message=str(e))
    return jsonify(ok=True)


@app.post("/api/keys")
def api_keys():
    def apply(events):
        for e in events:
            (typer._on_train_key_press if e.get("type") == "down" else typer._on_train_key_release)(Key(e))
    ui.call(apply, request.get_json(force=True).get("events", []))
    return jsonify(ok=True)


@app.post("/launcher/action")
def launcher_action():
    """Other launcher projects (e.g. CouncilAI) can hand text to AutoType."""
    b = request.get_json(force=True)
    p = b.get("payload")
    text = p if isinstance(p, str) else (p or {}).get("text", "")
    if b.get("action") not in ("type_text", "draft_text") or not str(text).strip():
        return jsonify(ok=False, message="Send some text.")
    box = "draft" if b["action"] == "draft_text" else "final"
    ui.call(typer.set_text, box, str(text), None, True)
    ui.call(typer._set_status, f"TEXT FROM {str(b.get('from') or 'ANOTHER APP').upper()} - CLICK INTO YOUR DOC AND PRESS {typer.hotkey_name.get()}", "#2b6cb0")
    return jsonify(ok=True, message="Text is in AutoType.", open="/")


PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><title>AutoType</title><style>
:root{--bg:var(--lx-bg,#16161a);--panel:var(--lx-panel,#1f1f25);--line:var(--lx-line,#2c2c34);--text:var(--lx-text,#ececf1);
--muted:var(--lx-muted,#9a9aa6);--accent:var(--lx-accent,#d97757);--danger:var(--lx-danger,#e5534b)}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.45 var(--lx-font,system-ui,sans-serif)}
.wrap{max-width:1240px;margin:0 auto;padding:16px 20px;display:flex;flex-direction:column;gap:12px;min-height:100vh}
.top{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.status{color:#fff;font-weight:700;padding:5px 12px;border-radius:8px;font-size:13px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px}h2{font-size:13px;margin:0 0 8px;color:var(--muted);font-weight:600}
button{background:var(--line);color:var(--text);border:0;border-radius:8px;padding:6px 12px;cursor:pointer;font:inherit;white-space:nowrap}
button:hover{filter:brightness(1.2)}button.primary{background:var(--accent);color:#fff}button.danger{background:var(--danger);color:#fff}
button:disabled{opacity:.45;cursor:default;filter:none}select,input{background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:8px;padding:5px 8px;font:inherit}
textarea{width:100%;background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:10px;padding:10px;font:14px/1.5 var(--lx-font,system-ui,sans-serif);resize:vertical}
textarea:focus{outline:1px solid var(--accent)}.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.muted{color:var(--muted)}.sp{flex:1}
.panes{display:grid;grid-template-columns:1fr 1fr;gap:12px}.panes textarea{height:300px}.lbl{display:flex;align-items:center;gap:6px;margin-bottom:6px}
.bar{height:10px;background:var(--bg);border-radius:99px;overflow:hidden;margin:10px 0 6px}.bar div{height:100%;background:var(--accent);transition:width .3s}
.rec textarea{outline:2px solid #c53030}.big{padding:9px 18px;font-size:15px}
.modal{position:fixed;inset:0;background:#0009;display:flex;align-items:center;justify-content:center;z-index:9}
.dlg{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:18px;width:min(640px,92vw);max-height:85vh;overflow:auto}
.dlg h3{margin:0 0 8px}.mrow{display:flex;align-items:center;gap:8px;background:var(--bg);border-radius:10px;padding:10px;margin:8px 0}
.toast{position:fixed;right:16px;bottom:16px;display:flex;flex-direction:column;gap:8px;z-index:8}
.toast div{background:var(--panel);border:1px solid var(--line);border-left:4px solid var(--accent);border-radius:10px;padding:10px 12px;max-width:380px}
.toast .error{border-left-color:var(--danger)}.hint{font-size:12.5px;color:var(--muted)}
</style></head><body><div class="wrap">
<div class="top"><span class="status" id="status">STATUS: IDLE</span><span id="stats" class="muted"></span><span class="sp"></span>
<span class="row" style="flex-wrap:nowrap"><button onclick="openMM()">AI Models…</button><label class="muted" style="white-space:nowrap">On/Off hotkey</label>
<select id="hotkey" onchange="act('set_hotkey',[this.value])"></select></span></div>

<div class="card" id="aiCard"><h2>Local Qwen 2.5 Coder AI engine</h2><div class="row"><span id="aiStatus"></span><span class="sp"></span>
<label><input type="checkbox" id="aiPacing" onchange="setf('ai_pacing',this.checked)"> AI context pacing</label>
<label class="muted">Model</label><select id="model" onchange="setf('model',this.value)"></select><button onclick="act('refresh_models')">Refresh</button></div>
<div id="persona" class="hint" style="margin-top:6px"></div></div>

<div class="card" id="trainCard"><h2 id="trainTitle"></h2><div class="row" style="margin-bottom:8px">
<button id="recBtn" onclick="rec()">Start Recording</button><button id="promptBtn" onclick="act('practice_prompt')">AI Practice Prompt</button>
<button onclick="act('clear_train')">Clear Box</button><span id="trainInfo" class="muted"></span><span class="sp"></span>
<button onclick="if(confirm('Clear all learned typing data and AI persona?'))act('reset_profile')">Reset Profile</button></div>
<textarea id="train" rows="4" placeholder="Click Start Recording, then type 2-3 sentences here naturally."></textarea></div>

<div class="card"><h2>2. Draft + Final (click into your Doc, then press the hotkey, or use Start with countdown)</h2>
<div class="panes"><div><div class="lbl"><span>Draft (optional) - typed first, then revised</span><span class="sp"></span><button onclick="act('add_mistakes')">Add Mistakes</button></div>
<textarea id="draft"></textarea></div>
<div><div class="lbl"><span>Final text</span><span class="sp"></span><span id="humanizeBox"><select id="style" onchange="setf('style',this.value)"><option>Natural</option><option>Academic</option></select>
<button id="humanizeBtn" onclick="act('humanize')">Humanize</button></span>
<button onclick="fromCursor()" title="Click in the Final box where your Doc text ends, then press this">From cursor</button><button onclick="act('copy_to_draft')">Copy → Draft</button></div>
<textarea id="final"></textarea></div></div>
<div class="row" style="margin-top:10px"><label class="muted">Use draft revisions (%)</label><input type="number" id="revise" min="0" max="100" step="10" style="width:70px" onchange="setf('revise_pct',this.value)">
<label class="muted">Speed (×)</label><input type="number" id="speed" min="0.5" max="4" step="0.1" style="width:70px" onchange="setf('speed',this.value)">
<label><input type="checkbox" id="joinWrapped" onchange="setf('join_wrapped',this.checked)"> Fix wrapped lines</label>
<label class="muted">Breaks</label><select id="breaks" onchange="setf('break_level',this.value)"></select></div>
<div class="hint" style="margin-top:4px">Tip: turn off Docs autocorrect (Tools › Preferences) so backspacing stays accurate.</div>
<div class="bar"><div id="bar" style="width:0"></div></div>
<div class="row"><span id="progress" class="muted">0 / 0 keystrokes</span><span class="sp"></span>
<button id="preplanBtn" onclick="act('preplan')">Pre-Plan Pacing with AI</button>
<select id="delay" title="Countdown before typing starts"><option value="3">3 s</option><option value="5" selected>5 s</option><option value="10">10 s</option></select>
<button class="primary big" id="startBtn" onclick="startStop()">Start</button><button id="toggleBtn" onclick="act('toggle_typing')"></button>
<button onclick="act('reset_progress')">Reset Progress</button></div></div></div>

<div class="modal" id="mm" style="display:none"><div class="dlg"><h3>AI Model Manager (private local Qwen 2.5 Coder)</h3>
<div class="hint">Runs privately only while AutoType is open. Storage folder: <span id="mmFolder"></span></div><div id="mmRows"></div>
<div id="mmProg" class="muted" style="margin:8px 0"></div><div class="row"><button id="mmCancel" onclick="act('mm_cancel')">Cancel Download</button><span class="sp"></span>
<button onclick="mm.style.display='none'">Close</button></div></div></div>
<div class="modal" id="sum" style="display:none"><div class="dlg"><h3>Humanize Final: summary of changes</h3><div id="sumHead" class="muted"></div>
<div id="sumBody" style="margin:10px 0"></div><div class="row"><button onclick="act('revert_humanize')">Revert to Original</button><span class="sp"></span>
<button class="primary" onclick="act('close_summary')">Done</button></div></div></div>
<div class="toast" id="toasts"></div>
<script>
const $=id=>document.getElementById(id),esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
$('hotkey').innerHTML=['F6','F7','F8','F9','F10'].map(k=>`<option>${k}</option>`).join('');
let S=null,revs={},dirty={},timers={},keyQ=[],sending=false,shownDlg=new Set();
async function post(u,b){return (await fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b||{})})).json()}
async function act(name,args,extra){await flush();const r=await post('/api/action',Object.assign({name,args:args||[]},extra||{}));if(r&&r.ok===false&&r.message)toast('error','',r.message);tick()}
async function setf(name,value){await post('/api/set',{name,value});tick()}
function rec(){act('toggle_recording').then(()=>{if(S.recording)$('train').focus()})}
function fromCursor(){act('from_cursor',[],{cursor:$('final').selectionStart})}
function startStop(){if(S.countdown)act('cancel_countdown');else if(S.typing)act('toggle_typing');else act('start_countdown',[$('delay').value])}
function openMM(){$('mm').style.display='flex';tick()}
// text boxes: the page owns what you type; the app's own edits (humanize, add mistakes...) come back with a new rev
for(const id of ['train','draft','final']){const el=$(id);el.addEventListener('input',()=>{dirty[id]=true;clearTimeout(timers[id]);timers[id]=setTimeout(()=>sendText(id),350)})}
async function sendText(id){if(!dirty[id])return;dirty[id]=false;await post('/api/text',{box:id,text:$(id).value,cursor:$(id).selectionStart})}
async function flush(){for(const id of ['train','draft','final']){clearTimeout(timers[id]);await sendText(id)}}
async function loadTexts(force){const t=await (await fetch('/api/text')).json();for(const id in t){if(force||(t[id].rev!==revs[id]&&!dirty[id])){revs[id]=t[id].rev;if($(id).value!==t[id].value)$(id).value=t[id].value}}}
// cadence recording: browser timestamps, sent in order
const tb=$('train');
tb.addEventListener('keydown',e=>{if(!S||!S.recording)return;if(e.key==='Tab'){e.preventDefault();document.execCommand('insertText',false,'\t')}
 if(!e.repeat)keyQ.push({type:'down',code:e.code,key:e.key,t:e.timeStamp||performance.now()});pump()});
tb.addEventListener('keyup',e=>{if(!S||!S.recording)return;keyQ.push({type:'up',code:e.code,key:e.key,t:e.timeStamp||performance.now()});pump()});
async function pump(){if(sending||!keyQ.length)return;sending=true;const ev=keyQ.splice(0);try{await post('/api/keys',{events:ev})}finally{sending=false;if(keyQ.length)pump()}}
function toast(kind,title,msg){const d=document.createElement('div');d.className=kind;d.innerHTML=(title?`<b>${esc(title)}</b><br>`:'')+esc(msg);$('toasts').append(d);setTimeout(()=>d.remove(),7000)}
function render(){const s=S;$('status').textContent=s.status.text;$('status').style.background=s.status.bg;$('stats').textContent=s.stats;
 $('aiCard').style.display=s.has_ai?'':'none';$('aiStatus').textContent=s.ai_status.text;$('aiStatus').style.color=s.ai_status.fg||'';
 $('model').innerHTML=s.models.map(m=>`<option ${m==s.model?'selected':''}>${esc(m)}</option>`).join('');$('aiPacing').checked=s.ai_pacing;
 $('persona').textContent=s.persona.replace(/^AI Style Profile:\s*$/,'');$('trainTitle').textContent=s.train_title;
 $('recBtn').textContent=s.record.text;$('recBtn').className=s.recording?'danger':'';$('trainCard').classList.toggle('rec',s.recording);
 $('promptBtn').style.display=s.has_ai?'':'none';$('promptBtn').disabled=s.prompt.state=='disabled';$('trainInfo').textContent=s.train_info;
 $('humanizeBox').style.display=s.humanize.visible?'':'none';$('humanizeBtn').disabled=s.humanize.state=='disabled';
 if(document.activeElement!==$('style'))$('style').value=s.style;if(document.activeElement!==$('hotkey'))$('hotkey').value=s.hotkey;
 for(const[id,k]of[['revise','revise_pct'],['speed','speed']])if(document.activeElement!==$(id))$(id).value=s[k];
 $('joinWrapped').checked=s.join_wrapped;$('breaks').innerHTML=s.break_levels.map(b=>`<option ${b==s.break_level?'selected':''}>${b}</option>`).join('');
 $('bar').style.width=(s.progress||0)+'%';$('progress').textContent=s.progress_text;
 $('preplanBtn').style.display=s.has_ai?'':'none';$('preplanBtn').disabled=s.preplan.state=='disabled';
 $('startBtn').textContent=s.countdown?'Cancel countdown':s.typing?'Pause':'Start';$('startBtn').className=(s.typing||s.countdown?'danger':'primary')+' big';
 $('toggleBtn').textContent=`${s.typing?'Pause':'Start'} now (${s.hotkey})`;$('toggleBtn').title='Same as the hotkey: starts typing into whatever window has focus right away';
 for(const id of ['draft','final'])$(id).readOnly=s.typing;
 for(const d of s.dialogs)if(!shownDlg.has(d.id)){shownDlg.add(d.id);toast(d.kind,d.title,d.message);post('/api/action',{name:'dismiss',args:[d.id]})}
 const m=s.mm;$('mmFolder').textContent=m.folder;$('mmProg').textContent=m.progress;$('mmCancel').disabled=!m.downloading;
 $('mmRows').innerHTML=m.rows.map(r=>`<div class="mrow"><div style="flex:1"><b>${esc(r.label)}</b><div class="muted">${r.installed?`Installed (${r.gb} GB)`:r.gb?`Not installed (${r.gb} GB downloaded so far)`:'Not installed'}</div></div>
  <button ${m.downloading?'disabled':''} onclick="act('mm_download',['${esc(r.label)}'])">${r.installed?'Re-download':'Download & Enable'}</button>
  <button ${!r.installed||m.downloading?'disabled':''} onclick="if(confirm('Remove this model file?'))act('mm_delete',['${esc(r.label)}'])">Remove</button></div>`).join('');
 const sm=s.summary;$('sum').style.display=sm?'flex':'none';if(sm){$('sumHead').textContent=`Word count: ${sm.orig_words} → ${sm.new_words} words · ${sm.changes.length} key adjustments`;
  $('sumBody').innerHTML=sm.changes.length?sm.changes.map((c,i)=>`<p><b>${i+1}. ${esc(c.change)}</b><br><span class="muted">Why: ${esc(c.why)}</span></p>`).join(''):'<p>Minor phrasing polish applied while preserving your original structure.</p>'}
 document.title=s.typing?'AutoType · typing':'AutoType'}
async function tick(){try{S=await (await fetch('/api/state')).json();const need=Object.keys(S.texts).some(k=>S.texts[k].rev!==revs[k]);if(need)await loadTexts();render()}catch(e){}}
loadTexts(true).then(tick);setInterval(tick,500);
</script></body></html>"""


if __name__ == "__main__":
    import atexit
    atexit.register(lambda: (typer.is_typing.clear(), typer._save_session(), typer.ollama.stop()))
    app.run(host="127.0.0.1", port=PORT, threaded=True)
