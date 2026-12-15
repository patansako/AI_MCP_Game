"""A separate test window using the game's loaded model and event queue."""

from datetime import datetime
import json
from pathlib import Path
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk
from tkinter.scrolledtext import ScrolledText

from campaign_ui import robot_dialog
from local_qwen import OBJECT_SETTINGS
from missions import save_result
from object_mesh import export_text
from object_view import Preview
from objects3d import CHALLENGES, checks, dimensions, object_prompt, parse_parts


def text_area(parent, **options):
    return ScrolledText(parent, bg="#192231", fg="#e6edf7", insertbackground="white",
                        font=("Segoe UI", 10), wrap="word", relief="flat", padx=10, pady=8,
                        width=36, height=7, **options)


def replace(widget, text, editable=False):
    widget.configure(state="normal")
    widget.delete("1.0", "end")
    widget.insert("end", text)
    if not editable:
        widget.configure(state="disabled")


def assess(kind, precision, answer):
    try:
        parts = parse_parts(answer)
    except ValueError as error:
        return [], {}, str(error)
    return parts, checks(kind, precision, parts), ""


def load_history(path):
    if not path.exists():
        return []
    rows = []
    with path.open("rb") as stream:
        for line in stream:
            try:
                row = json.loads(line)
                if (isinstance(row, dict) and row.get("suite") == "object-v1"
                        and all(isinstance(row.get(k), str) for k in
                                ("prompt", "player", "answer", "error", "date", "kind", "score"))
                        and row["kind"] in CHALLENGES and type(row.get("precision")) is bool):
                    rows.append(row)
            except (ValueError, RecursionError):
                continue
    return rows


class ObjectLab:
    def __init__(self, app):
        self.app = app
        self.path = app.history_path.with_name("object_results.jsonl")
        self.running = False
        self.parts = []
        body = robot_dialog(app.root, "3D Object Lab")
        self.window = body.winfo_toplevel()
        self.window.geometry("1000x660")
        self.window.minsize(930, 580)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.status = tk.StringVar()
        header = ttk.Frame(body)
        header.pack(fill="x")
        ttk.Label(header, text="3D Object Lab", style="Title.TLabel").pack(side="left", padx=(0, 16))
        ttk.Label(header, text="Prompt", style="Muted.TLabel").pack(side="left", padx=(0, 4))
        self.kind = ttk.Combobox(header, values=list(CHALLENGES), state="readonly", width=11)
        self.tests = ttk.Frame(header)
        self.level = ttk.Combobox(self.tests, values=["Discovery", "Precision"], state="readonly", width=12)
        self.lang = ttk.Combobox(self.tests, values=["EN", "JP"], state="readonly", width=4)
        self.kind.set("Custom")
        self.level.current(0)
        self.lang.set(app.language.get())
        for control in (self.kind, self.level, self.lang):
            control.pack(side="left", padx=3)
            control.bind("<<ComboboxSelected>>", self.reset)
        self.local = ttk.Button(header, text="Create with local AI", style="Accent.TButton", command=self.run)
        self.local.pack(side="right")
        self.paste = ttk.Button(header, text="Use ChatGPT…", command=self.chat)
        self.paste.pack(side="right", padx=8)
        self.hint = tk.StringVar()
        ttk.Label(body, textvariable=self.hint, style="Muted.TLabel").pack(anchor="w", pady=(5, 3))
        self.instruction = tk.Text(body, height=3, wrap="word", bg="#192231", fg="#e6edf7",
                                   font=("Segoe UI", 11), insertbackground="white", relief="flat", padx=9, pady=6)
        self.instruction.pack(fill="x")
        self.instruction.bind("<<Modified>>", self.edited)
        bar = ttk.Frame(body)
        bar.pack(fill="x", pady=10)
        ttk.Label(bar, text="History", style="Section.TLabel").pack(side="left", padx=(0, 10))
        self.history = ttk.Combobox(bar, state="readonly", width=62)
        self.history.pack(side="left", fill="x", expand=True)
        self.history.bind("<<ComboboxSelected>>", self.replay)
        self.exports = []
        for fmt in ("OBJ", "DXF"):
            button = ttk.Button(bar, text=f"Save {fmt}…", command=lambda f=fmt: self.export(f))
            button.pack(side="right", padx=(7, 0))
            self.exports.append(button)

        ttk.Label(body, textvariable=self.status, foreground="#67c7ff", wraplength=890).pack(
            side="bottom", fill="x", pady=(8, 0))
        stage = ttk.Frame(body)
        stage.pack(fill="both", expand=True)
        stage.columnconfigure(0, weight=1)
        stage.rowconfigure(0, weight=1)
        self.preview = Preview(stage)
        self.preview.grid(row=0, column=0, sticky="nsew")
        viewbar = ttk.Frame(stage)
        viewbar.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        for label, yaw, tilt in (("3D", 32, 22), ("Front", 0, 0), ("Side", 90, 0), ("Top", 0, 90)):
            ttk.Button(viewbar, text=label, width=5, command=lambda y=yaw, t=tilt:
                       self.preview.angle(y, t)).pack(side="left", padx=(0, 4))
        ttk.Label(viewbar, text="Drag to rotate", style="Muted.TLabel").pack(side="right")
        info = ttk.Frame(stage, width=402)
        info.grid(row=0, column=1, rowspan=2, sticky="ns", padx=(16, 0))
        info.pack_propagate(False)
        self.score, self.size = tk.StringVar(), tk.StringVar()
        ttk.Label(info, textvariable=self.score, style="Section.TLabel").pack(anchor="w")
        ttk.Label(info, textvariable=self.size, style="Muted.TLabel", wraplength=390).pack(anchor="w", pady=(2, 8))
        tabs = ttk.Frame(info)
        tabs.pack(fill="x")
        self.buttons = []
        for i, title in enumerate(("Checks", "Parts", "Reply", "Prompt")):
            b = ttk.Button(tabs, text=title, command=lambda index=i: self.tab(index))
            b.pack(side="left", expand=True, fill="x", padx=1)
            self.buttons.append(b)
        self.details = text_area(info)
        self.details.pack(fill="both", expand=True, pady=(6, 0))
        self.details.tag_configure("yes", foreground="#68dfaf")
        self.details.tag_configure("no", foreground="#ffad84")
        self.rows = []
        try:
            self.rows = load_history(self.path)
        except OSError as error:
            app.log("ERROR", f"Could not load 3D history: {error}")
        self.reset()
        self.instruction.focus_set()

    def close(self):
        if self.running:
            self.stop()
            return
        self.app.object_lab = None
        self.window.destroy()

    def reset(self, _=None):
        self.prompt_controls()
        instruction = CHALLENGES[self.kind.get()][self.level.current()][self.lang.current()]
        replace(self.instruction, instruction, editable=True)
        self.instruction.edit_modified(False)
        self.refresh()

    def prompt_controls(self):
        custom = self.kind.get() == "Custom"
        if custom:
            self.level.current(0)
            self.tests.pack_forget()
        else:
            self.tests.pack(side="left")
        self.hint.set("Describe the object you want the AI to create. Include any dimensions or details that matter."
                      if custom else "Precision   /   Check the requested measurements and how the parts fit."
                      if self.level.current() else "Discovery   /   See which parts the AI remembers without a parts list.")

    def edited(self, _):
        if self.instruction.edit_modified():
            self.instruction.edit_modified(False)
            if not self.running:
                if self.kind.get() != "Custom":
                    # The original test's measurements no longer apply to an edited request.
                    self.kind.set("Custom")
                    self.prompt_controls()
                self.refresh()

    def prompt(self):
        return object_prompt(self.instruction.get("1.0", "end-1c"))

    def refresh(self, new_result=None):
        self.local.configure(state="normal" if self.app.qwen_ready else "disabled", command=self.run,
                             text="Create with local AI")
        self.paste.configure(state="normal")
        self.status.set("Ready to create from your instruction. Each run starts from scratch."
                        if self.app.qwen_ready else "Close the lab and load a local model, or choose Use ChatGPT.")
        try:
            prompt = self.prompt()
        except ValueError as error:
            if self.instruction.get("1.0", "end-1c").strip():
                self.status.set(str(error))
            self.local.configure(state="disabled")
            self.paste.configure(state="disabled")
            prompt = ""
        self.matches = [r for r in reversed(self.rows) if r["prompt"] == prompt and r["kind"] == self.kind.get()
                        and r["precision"] == bool(self.level.current())]
        options = [f"#{i}   •   {r['date']}   •   {r['player']}" +
                   (f"   •   {r['score']}" if r["kind"] != "Custom" else "")
                   for i, r in zip(range(len(self.matches), 0, -1), self.matches)]
        self.history.configure(values=options, state="readonly" if options else "disabled")
        if new_result is not None:
            self.history.current(0)
            row, parts = new_result
            self.display(parts, row["checks"], row["error"], row["answer"], row["prompt"])
            self.status.set(f"New reply   •   {row['player']}   •   " +
                            ("Drag to inspect the model." if parts else "See Checks and Reply for details."))
        else:
            self.history.set("Select a previous reply for this request" if options else "No replies for this request")
            self.display([], {}, "", "", prompt)

    def replay(self, _=None):
        if self.history.current() < 0:
            return
        row = self.matches[self.history.current()]
        parts, result, error = assess(row["kind"], row["precision"], row["answer"])
        self.display(parts, result, row["error"] or error, row["answer"], row["prompt"])
        self.status.set(f"Saved reply   •   {row['player']}   •   {row['date']}")

    def display(self, parts, result, error, answer, prompt):
        self.parts = parts
        self.preview.show(parts)
        for button in self.exports:
            button.configure(state="normal" if parts else "disabled")
        custom = self.kind.get() == "Custom"
        if parts:
            count = "1 part" if len(parts) == 1 else f"{len(parts)} parts"
            self.score.set(f"{count}   •   Compare with your request" if custom else
                           f"{sum(result.values())} / {len(result)} checks met   •   {count}")
            self.size.set(" × ".join(f"{v:,.2f}".rstrip("0").rstrip(".") for v in dimensions(parts)) + " mm   (X, Y, Z)")
        else:
            self.score.set("Unscored" if error else "Creating…" if self.running else "Your results")
            self.size.set("No valid model to display." if error else "Waiting for the AI reply." if self.running
                          else "The AI chooses the parts, sizes and positions.")
        report = "\n".join(("✓   " if value else "×   ") + label for label, value in result.items())
        if result and custom:
            report = ("Geometry only. A model can pass all four checks and still miss your instructions.\n\n"
                      + report + "\n\nCheck the sizes and shapes in Parts and inspect how they fit in the preview.")
        elif result:
            report += "\n\nChecks use English part names and outer bounds. Inspect the model for gaps and proportions."
        listing = "\n\n".join(f"{p.name}   /   {p.shape}\nPosition   {p.x:g}, {p.y:g}, {p.z:g}\n"
                              f"Size   {p.w:g} × {p.d:g} × {p.h:g} mm" for p in parts)
        guide = ("Try asking for a desk lamp with a round base. Then change one detail and create it again."
                 if custom and not prompt else "Compare the parts and dimensions with your request.")
        self.pages = (error or report or guide + "\n\nOpen Reply to see exactly what the AI returned.",
                      listing or "No parts yet.", answer or "No reply.", prompt)
        self.tab(1 if custom and parts else 0)

    def tab(self, index):
        for i, button in enumerate(self.buttons):
            button.configure(style="Current.Tile.TButton" if index == i else "Tile.TButton")
        replace(self.details, self.pages[index])
        if index == 0:
            for i, line in enumerate(self.pages[0].splitlines(), 1):
                if line.startswith(("✓", "×")):
                    self.details.tag_add("yes" if line.startswith("✓") else "no", f"{i}.0", f"{i}.end")

    def run(self):
        if self.app.model_selection_busy() or not self.app.qwen_ready:
            return
        try:
            self.request = self.prompt()
        except ValueError as error:
            self.status.set(str(error))
            return
        self.running = self.app.qwen_busy = True
        self.answer = self.error = ""
        self.started = time.monotonic()
        self.app.qwen.cancelled.clear()
        self.local.configure(text="Stop", command=self.stop)
        for control in (self.kind, self.level, self.lang, self.paste, self.history, self.instruction):
            control.configure(state="disabled")
        self.display([], {}, "", "", self.request)
        self.history.set("Generating a new model…")
        self.status.set("Checking the local model…")
        threading.Thread(target=self.app.qwen.execute, args=(self.request,), kwargs={"text_only": True},
                         name="object-test", daemon=True).start()

    def stop(self):
        if not self.running:
            return
        self.app.stop_qwen()
        self.status.set("Stopping… Waiting for the current response to finish.")
        self.local.configure(state="disabled")

    def event(self, kind, text):
        if kind == "answer":
            self.answer = text
        elif kind == "error":
            self.error = text
        elif kind == "ready" and not self.app.qwen.cancelled.is_set():
            self.status.set("Building the model locally…")
        elif kind == "finished":
            self.running = False
            for control in (self.kind, self.level, self.lang, self.history):
                control.configure(state="readonly")
            self.instruction.configure(state="normal")
            if self.app.qwen.cancelled.is_set():
                self.refresh()
                self.status.set("Stopped. No new attempt saved.")
                return
            provenance = self.app.qwen.provenance() or {}
            provenance.update(access_profile="object-text-v1", settings={
                **provenance.get("settings", {}), **OBJECT_SETTINGS, "max_tool_turns": 0})
            player = f"{provenance.get('name', 'Local AI')} {provenance.get('quantization', '')}"
            self.record(self.request, self.answer, player, self.error, provenance,
                        round(time.monotonic()-self.started, 2))

    def record(self, request, answer, player, error="", provenance=None, seconds=None):
        kind, precision = self.kind.get(), bool(self.level.current())
        parts, result, issue = assess(kind, precision, answer)
        row = dict(suite="object-v1", date=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                   prompt=request, kind=kind, precision=precision, player=player, provenance=provenance,
                   answer=answer, error=error or issue, seconds=seconds, checks=result,
                   score="Unscored" if error or issue else f"{sum(result.values())}/{len(result)}")
        self.rows.append(row)
        self.refresh(new_result=(row, parts))
        try:
            save_result(self.path, row)
        except OSError as exc:
            self.status.set(f"History could not be saved. {exc}")

    def chat(self):
        try:
            request = self.prompt()
        except ValueError as error:
            self.status.set(str(error))
            return
        self.display([], {}, "", "", request)
        self.history.set("Waiting for a ChatGPT reply…")
        panel = robot_dialog(self.window, "Use ChatGPT")
        window = panel.winfo_toplevel()
        window.geometry("660x510")
        ttk.Label(panel, text="1   Copy this request into a new ChatGPT chat", style="Section.TLabel").pack(anchor="w")
        field = text_area(panel)
        field.pack(fill="both", expand=True, pady=5)
        replace(field, request)

        def copy():
            window.clipboard_clear()
            window.clipboard_append(request)
            button.configure(text="Copied")

        button = ttk.Button(panel, text="Copy request", command=copy)
        button.pack(anchor="w")
        ttk.Label(panel, text="2   Paste the reply below", style="Section.TLabel").pack(anchor="w", pady=(10, 2))
        reply = text_area(panel)
        reply.pack(fill="both", expand=True)
        note = tk.StringVar(value="Pasted replies are saved locally as unverified.")
        ttk.Label(panel, textvariable=note).pack(anchor="w", pady=5)

        def close():
            window.destroy()
            self.window.grab_set()
            self.refresh()

        def submit():
            answer = reply.get("1.0", "end-1c").strip()
            if not 1 <= len(answer) <= 16000:
                note.set("Paste 1 to 16,000 characters.")
                return
            close()
            self.record(request, answer, "ChatGPT (pasted, unverified)")

        window.protocol("WM_DELETE_WINDOW", close)
        ttk.Button(panel, text="Build & check", command=submit, style="Accent.TButton").pack(anchor="e")
        return window

    def export(self, fmt):
        if not self.parts:
            return
        ext = "." + fmt.lower()
        path = filedialog.asksaveasfilename(parent=self.window, defaultextension=ext,
                                            initialfile=self.kind.get().lower()+ext, filetypes=[(fmt, "*"+ext)])
        if path:
            try:
                Path(path).write_text(export_text(self.parts, fmt.lower()), encoding="ascii")
                self.status.set(f"Saved {Path(path).name}   •   Surface mesh in mm, Z up.")
            except OSError as error:
                self.status.set(f"Export failed. {error}")
