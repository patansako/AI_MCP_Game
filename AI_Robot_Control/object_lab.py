"""3D creation and model tests, standalone or using the game's model and queue."""

from dataclasses import astuple
from datetime import datetime
import json
from pathlib import Path
import queue
import re
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk
from tkinter.scrolledtext import ScrolledText

from campaign_ui import robot_dialog
from design import (CONCEPT, HOUSE_PATTERN, describe, design, design_prompt, family, free_concept_prompt,
                    guide_assembly, object_file, part_ids, read_object)
from house import build_house, house_prompt, read_design
from local_qwen import FREEFORM_TEMPERATURE, OBJECT_SETTINGS, QwenAgent, WEIGHTS
from missions import HISTORY, save_result
from model_settings import SETTINGS, load_selection, save_selection
from object_mesh import export_text
from object_view import Preview
from objects3d import CHALLENGES, apply_edit, checks, dimensions, edit_prompt, object_prompt, parse_parts

DESIGN_MODES = ("Design", "Freeform")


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


def assess(kind, precision, answer, mode="raw", base=""):
    try:
        if mode == "house":
            plan = read_design(answer, read_design(base) if base else None)
            return build_house(plan), {}, ""
        parts = apply_edit(answer, parse_parts(base)) if mode == "edit" else parse_parts(answer)
    except ValueError as error:
        return [], {}, str(error)
    return parts, checks(kind, precision, parts), ""


def resolve_design(row):
    if row["error"]:
        return [], {}, row["error"], None
    try:
        base = json.loads(row["base"]) if row.get("base") else None
        if base is not None and (not isinstance(base, dict) or base.get("version") != 1):
            raise ValueError("Unsupported design version.")
        plan, parts = design(row["instruction"], row["answer"], base, row.get("concept"),
                             freeform=row.get("kind") == "Freeform",
                             assembly_version=row.get("assembly_version", 2),
                             legacy="design" in row and "assembly_version" not in row)
        if "design" in row and row["design"] != plan:
            raise ValueError("Saved design differs from the validated result.")
        return parts, {"Connected part bounds": True, "No duplicate solids": True,
                       "Ground contact": True}, "", plan
    except (KeyError, IndexError, TypeError, AttributeError, RecursionError, OverflowError):
        return [], {}, "Invalid saved design.", None
    except ValueError as error:
        return [], {}, str(error), None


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
                        and all(isinstance(row.get(k, ""), str) for k in ("base", "instruction"))
                        and row.get("mode", "raw") in ("raw", "edit", "house", "design")
                        and row["kind"] in (*DESIGN_MODES, *CHALLENGES) and type(row.get("precision")) is bool):
                    if "revision" in row and (not isinstance(row["revision"], dict) or not all(
                            isinstance(row["revision"].get(k), str) for k in ("answer", "error", "prompt"))):
                        continue
                    if "concept" in row and not all(isinstance(row.get(k), str) for k in ("concept", "concept_prompt")):
                        continue
                    rows.append(row)
            except (ValueError, RecursionError):
                continue
    return rows


class Studio:
    """Standalone text-only model host. No game board, missions or tool server."""

    def __init__(self, root, use_model=True):
        self.root = root
        self.history_path = HISTORY
        self.language = tk.StringVar(value="EN")
        self.events = queue.Queue()
        self.qwen_busy = False
        self.selection = SETTINGS.with_name("object_selection.json")
        selected = None
        if use_model:
            try:
                selected = load_selection(self.selection) or load_selection(SETTINGS)
            except (OSError, ValueError) as error:
                self.log("ERROR", str(error))
            selected = selected or (WEIGHTS if WEIGHTS.is_file() else None)
        self.qwen_ready = selected is not None
        self.model_label = tk.StringVar(value=selected.name if selected else "Choose a GGUF model or paste a reply.")
        self.qwen = QwenAgent(None, lambda kind, text, events=self.events: events.put((kind, text)), selected)
        self.object_lab = ObjectLab(self, standalone=True)
        self.poll()

    def log(self, kind, text):
        print(f"[{kind}] {text}")

    def model_selection_busy(self):
        return self.qwen_busy

    def choose_model(self):
        if self.qwen_busy:
            return
        path = filedialog.askopenfilename(parent=self.root, title="Select a local model",
                                          filetypes=[("GGUF models", "*.gguf")])
        if path:
            try:
                self.qwen.select_model(path)
            except (OSError, RuntimeError) as error:
                self.object_lab.status.set(str(error))
                return
            self.model_label.set(Path(path).name)
            self.qwen_ready = True
            self.object_lab.local.configure(state="normal" if self.object_lab.instruction.get("1.0", "end").strip()
                                            else "disabled")
            self.object_lab.status.set("The selected model will load on your next request.")

    def stop_qwen(self):
        self.qwen.cancelled.set()

    def poll(self):
        while not self.events.empty():
            kind, text = self.events.get_nowait()
            if kind == "finished":
                self.qwen_busy = False
            elif kind == "ready" and self.qwen.weights and not self.qwen.cancelled.is_set():
                try:
                    save_selection(self.selection, self.qwen.weights)
                except OSError as error:
                    self.log("ERROR", str(error))
            elif kind == "status" and not self.qwen.cancelled.is_set():
                self.object_lab.status.set(text)
            self.object_lab.event(kind, text)
        self.poll_id = self.root.after(35, self.poll)


class ObjectLab:
    def __init__(self, app, standalone=False):
        self.app = app
        self.path = app.history_path.with_name("object_results.jsonl")
        self.running = False
        self.parts = []
        self.base: tuple | None = None
        self.current: tuple | None = None
        self.standalone = standalone
        if standalone:
            app.root.title("3D Object Lab")
            body = ttk.Frame(app.root, padding=18)
            body.pack(fill="both", expand=True)
            model = ttk.Frame(body)
            model.pack(side="bottom", fill="x", pady=(8, 0))
            self.browse = ttk.Button(model, text="Choose model…", command=app.choose_model)
            self.browse.pack(side="left", padx=(0, 10))
            ttk.Label(model, textvariable=app.model_label, style="Muted.TLabel").pack(side="left")
        else:
            body = robot_dialog(app.root, "3D Object Lab")
        self.window = body.winfo_toplevel()
        self.window.geometry("1050x710" if standalone else "1000x660")
        self.window.minsize(930, 580)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.status = tk.StringVar()
        header = ttk.Frame(body)
        header.pack(fill="x")
        ttk.Label(header, text="3D Object Lab", style="Title.TLabel").pack(side="left", padx=(0, 16))
        ttk.Label(header, text="Prompt", style="Muted.TLabel").pack(side="left", padx=(0, 4))
        self.kind = ttk.Combobox(header, values=[*DESIGN_MODES, *CHALLENGES], state="readonly", width=11)
        self.tests = ttk.Frame(header)
        self.level = ttk.Combobox(self.tests, values=["Discovery", "Precision"], state="readonly", width=12)
        self.lang = ttk.Combobox(self.tests, values=["EN", "JP"], state="readonly", width=4)
        self.kind.set("Design" if standalone else "Custom")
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
        self.follow = ttk.Button(bar, text="Follow up", command=self.follow_up)
        self.follow.pack(side="left")
        self.new = ttk.Button(bar, text="New object", command=self.new_object)
        self.new.pack(side="left", padx=(5, 14))
        ttk.Label(bar, text="History", style="Section.TLabel").pack(side="left", padx=(0, 10))
        self.history = ttk.Combobox(bar, state="readonly", width=12)
        self.history.pack(side="left", fill="x", expand=True)
        self.history.bind("<<ComboboxSelected>>", self.replay)
        self.assist = tk.BooleanVar(value=True)
        self.fit = ttk.Checkbutton(header, text="Auto-fit houses", variable=self.assist, command=self.refresh)
        self.exports = []
        for fmt in ("OBJ", "DXF"):
            button = ttk.Button(bar, text=f"Save {fmt}…", command=lambda f=fmt: self.export(f))
            button.pack(side="right", padx=(7, 0))
            self.exports.append(button)
        self.save_button = ttk.Button(bar, text="Save object…", command=self.save_object)
        self.save_button.pack(side="right", padx=(7, 0))
        self.import_button = ttk.Button(bar, text="Import…", command=self.import_object)
        self.import_button.pack(side="right", padx=(7, 0))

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
        for i, title in enumerate(("Checks", "Parts", "Reply", "Prompt", "Design")):
            b = ttk.Button(tabs, text=title, width=7, command=lambda index=i: self.tab(index))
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
        if self.standalone:
            self.window.after_cancel(self.app.poll_id)
        self.app.object_lab = None
        self.window.destroy()

    def reset(self, _=None):
        self.base = None
        self.prompt_controls()
        instruction = CHALLENGES.get(self.kind.get(), CHALLENGES["Custom"])[self.level.current()][self.lang.current()]
        replace(self.instruction, instruction, editable=True)
        self.instruction.edit_modified(False)
        self.refresh()

    def new_object(self):
        if self.kind.get() not in DESIGN_MODES:
            self.kind.set("Custom")
        self.reset()
        self.instruction.focus_set()

    def follow_up(self, *, clear=True):
        if not self.current or self.running:
            return
        self.base = self.current
        self.kind.set(self.base[0]["kind"] if self.base[0].get("mode") == "design" else "Custom")
        self.prompt_controls()
        if clear:
            replace(self.instruction, "", editable=True)
            self.instruction.edit_modified(False)
        self.refresh()
        self.instruction.focus_set()

    def prompt_controls(self):
        custom = self.kind.get() in (*DESIGN_MODES, "Custom")
        if custom:
            self.level.current(0)
            self.tests.pack_forget()
            if self.base or self.kind.get() in DESIGN_MODES:
                self.fit.pack_forget()
            else:
                self.fit.pack(side="left", padx=6)
        else:
            self.fit.pack_forget()
            self.tests.pack(side="left")
        self.hint.set("Try “Build a house with two windows and a door.” Use Follow up to change the result."
                      if custom else "Precision   /   Check the requested measurements and how the parts fit."
                      if self.level.current() else "Discovery   /   See which parts the AI remembers without a parts list.")
        if self.kind.get() == "Design":
            self.hint.set("Cars and houses use fitted designs. Try “Create a red sports car.” Choose Freeform for AI-selected parts.")
        elif self.kind.get() == "Freeform":
            self.hint.set("Try “Build a red SUV.” Find IDs in Parts, then ask “Make the roof black.” Save object keeps it editable.")
        elif self.kind.get() == "Custom":
            self.hint.set("Custom tests raw geometry. Choose Design or Freeform for car paint, fitted wheels and editable objects.")
        if self.base:
            self.hint.set("Editing the preview. Describe just the change, or choose New object to start over.")

    def edited(self, _):
        if self.instruction.edit_modified():
            self.instruction.edit_modified(False)
            if not self.running:
                # Keep the selected design even during the empty step of a paste.
                if self.current and self.current[2] is not None:
                    self.follow_up(clear=False)
                    return
                if self.kind.get() not in (*DESIGN_MODES, "Custom"):
                    # The original test's measurements no longer apply to an edited request.
                    self.kind.set("Custom")
                    self.prompt_controls()
                self.refresh()

    def mode(self):
        if self.kind.get() in DESIGN_MODES:
            return "design"
        if self.base:
            return "house" if self.base[0].get("mode") == "house" else "edit"
        if self.kind.get() == "Custom" and self.assist.get() and re.search(
                HOUSE_PATTERN,
                self.instruction.get("1.0", "end-1c"), re.I):
            return "house"
        return "raw"

    def prompt(self):
        instruction = self.instruction.get("1.0", "end-1c").strip()
        raw = object_prompt(instruction)
        if self.mode() == "design":
            return design_prompt(instruction, self.base[2] if self.base else None, freeform=self.kind.get() == "Freeform")
        if self.mode() == "house":
            return house_prompt(instruction, self.base[2] if self.base else None)
        if self.base:
            row, parts, _ = self.base
            return edit_prompt(instruction, parts, row.get("instruction", row["prompt"].split("Request: ")[-1]))
        return raw

    def refresh(self, new_result=None):
        if self.standalone:
            self.browse.configure(state="normal")
        self.local.configure(state="normal" if self.app.qwen_ready else "disabled", command=self.run,
                             text="Apply with local AI" if self.base else "Create with local AI")
        self.paste.configure(state="normal")
        self.new.configure(state="normal")
        self.import_button.configure(state="normal")
        self.fit.configure(state="normal")
        self.status.set("Choose Follow up after a result to edit it. Blank Custom shows all saved replies."
                        if self.app.qwen_ready else "Close the lab and load a local model, or choose Use ChatGPT.")
        if self.mode() == "house":
            self.status.set("Assisted house   •   AI chooses dimensions and features. The game fits the parts. One storey, front openings.")
        elif self.mode() == "design":
            self.status.set(self.kind.get() + "   •   The lab fits the shapes. Choose Custom or a benchmark for raw tests.")
        elif self.base:
            self.status.set("Follow-up   •   Only the parts the AI edits will change.")
        if self.standalone and not self.app.qwen_ready:
            self.status.set("Choose a local model below or use a pasted reply.")
        try:
            prompt = self.prompt()
        except ValueError as error:
            if self.instruction.get("1.0", "end-1c").strip():
                self.status.set(str(error))
            self.local.configure(state="disabled")
            self.paste.configure(state="disabled")
            prompt = ""
        browse = not self.base and not self.instruction.get("1.0", "end-1c").strip()
        self.matches = [r for r in reversed(self.rows) if browse or (
            r["prompt"] == prompt and r["kind"] == self.kind.get() and r["precision"] == bool(self.level.current()))]
        options = [f"#{i}   •   {r['date']}   •   " +
                   ({"house": "Assisted house   •   ", "design": r["kind"] + "   •   "}.get(r.get("mode"), "")) +
                   (r.get("instruction", r["kind"])[:38] + "   •   " if browse else "") + r["player"] +
                   (f"   •   {r['score']}" if r["kind"] not in ("Custom", *DESIGN_MODES) else "")
                   for i, r in zip(range(len(self.matches), 0, -1), self.matches)]
        self.history.configure(values=options, state="readonly" if options else "disabled")
        if new_result is not None:
            self.history.current(0)
            row, parts = new_result
            self.show_row(row, parts, row["checks"], row["error"])
            self.status.set(f"New reply   •   {row['player']}   •   " +
                            ("Replace the text to edit this design." if self.current and self.current[2] else
                             "Choose Follow up to edit this result." if parts else "See Checks and Reply for details."))
        else:
            self.history.set("Browse saved replies" if browse and options else
                             "Select a previous reply for this request" if options else "No replies for this request")
            self.current = None
            self.display(self.base[1] if self.base else [], {}, "", "", prompt)
        self.follow.configure(state="normal" if self.current else "disabled")

    def replay(self, _=None):
        if self.history.current() < 0:
            return
        row = self.matches[self.history.current()]
        if row.get("mode") == "design":
            parts, result, error, row["design"] = resolve_design(row)
            self.show_row(row, parts, result, error)
            self.status.set(f"Saved design   •   {row['player']}   •   {row['date']}")
            return
        parts, result, error = assess(row["kind"], row["precision"], row["answer"],
                                      row.get("mode"), row.get("base"))
        self.show_row(row, parts, result, row["error"] or error)
        self.status.set(f"Saved reply   •   {row['player']}   •   {row['date']}")

    def show_row(self, row, parts, result, error):
        self.current = None
        self.prompt_controls()
        if parts and not error:
            plan = None
            if row.get("mode") == "design":
                plan = row["design"]
                self.hint.set("Replace the text to edit this design. Choose New object to start over.")
            elif row.get("mode") == "house":
                plan = read_design(row["answer"], read_design(row["base"]) if row.get("base") else None)
                self.hint.set("House selected   •   Replace the text or click Follow up to edit it. Choose New object to start over.")
            self.current = (row, parts, plan)
        self.follow.configure(state="normal" if self.current else "disabled")
        self.display(parts or (self.base[1] if self.base else []), result, error, row["answer"], row["prompt"])

    def display(self, parts, result, error, answer, prompt):
        if self.parts is not parts:
            self.parts = parts
            self.preview.show(parts)
        for button in self.exports:
            button.configure(state="normal" if parts else "disabled")
        active = self.current or self.base
        custom = (active[0]["kind"] if active else self.kind.get()) in (*DESIGN_MODES, "Custom")
        planned = active and active[0].get("mode") == "design"
        self.save_button.configure(state="normal" if planned and parts and not self.running else "disabled")
        if parts:
            count = "1 part" if len(parts) == 1 else f"{len(parts)} parts"
            self.score.set(f"{count}   •   Compare with your request" if custom else
                           f"{sum(result.values())} / {len(result)} checks met   •   {count}")
            self.size.set(" × ".join(f"{v:,.2f}".rstrip("0").rstrip(".") for v in dimensions(parts)) + " mm   (X, Y, Z)")
            if error or not self.current:
                self.score.set("Previous model   •   Edit not applied" if error else "Editing previous model")
            elif planned and active:
                self.score.set(f"{active[0]['kind']}   •   {count}")
            elif active and active[2]:
                self.score.set(f"Assisted house   •   {count}")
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
        if planned:
            report = "Geometry checks   /   mm\n" + report + "\n\nInspect the silhouette and fit in the preview."
        elif active and active[2]:
            report = ("Single-storey house   /   mm\nThe game fits the walls, roof and trim to the AI design. "
                      "Dimensions above include overhangs.\n\n" +
                      "\n".join(f"{k.replace('_', ' ').capitalize()}   {v}" for k, v in active[2].items()))
        assembly = planned and active[2]["kind"] == "assembly"
        ids = part_ids(parts) if assembly else (p.name for p in parts)
        listing = "\n\n".join(f"{i}. {key}   /   {p.shape}\nPosition   {p.x:g}, {p.y:g}, {p.z:g}\n"
                              f"Size   {p.w:g} × {p.d:g} × {p.h:g} mm"
                              for i, (key, p) in enumerate(zip(ids, parts), 1))
        if assembly:
            listing = ("Use the ID to edit a part. Use group:1 for one copy’s color, or the group ID for all copies.\n\n"
                       + listing)
        guide = ("Try asking for a desk lamp with a round base. Then change one detail and create it again."
                 if custom and not prompt else "Compare the parts and dimensions with your request.")
        if self.current and self.current[0].get("revision"):
            revision = self.current[0]["revision"]
            answer += f"\n\nFirst attempt rejected: {revision['error']}\n{revision['answer']}"
            prompt = revision["prompt"]
        if self.current and self.current[0].get("concept"):
            row = self.current[0]
            answer = "Concept\n" + row["concept"] + "\n\nAssembly\n" + answer
            if not row.get("revision") and isinstance(row.get("assembly_prompt"), str):
                prompt = row["assembly_prompt"]
            prompt = row["concept_prompt"] + "\n\n" + prompt
        self.pages = (error or report or guide + "\n\nOpen Reply to see exactly what the AI returned.",
                      listing or "No parts yet.", answer or "No reply.", prompt,
                      describe(active[2]) if active and planned else "Choose Design to see the object plan.")
        self.tab(4 if planned and self.current and not error else
                 1 if custom and parts and not error and not (active and active[2]) else 0)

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
        if self.standalone:
            self.browse.configure(state="disabled")
        for control in (self.kind, self.level, self.lang, self.paste, self.history, self.instruction,
                        self.follow, self.new, self.fit, self.import_button):
            control.configure(state="disabled")
        self.display(self.base[1] if self.base else [], {}, "", "", self.request)
        self.history.set("Generating a new model…")
        self.status.set("Checking the local model…")
        self.revision = None
        self.concept = None
        self.assembly_prompt = None
        options: dict = {"text_only": True}
        if self.mode() == "design":
            instruction = self.instruction.get("1.0", "end-1c").strip()
            base = self.base[2] if self.base else None
            freeform = self.kind.get() == "Freeform"
            options["review"] = lambda answer, concept: design(instruction, answer, base, concept, freeform=freeform)
            if not base and (freeform or family(instruction) == "assembly"):
                options["concept_prompt"] = free_concept_prompt(instruction) if freeform else CONCEPT + instruction
                if freeform:
                    options["guide"] = guide_assembly
        threading.Thread(target=self.app.qwen.execute, args=(self.request,), kwargs=options,
                         name="object-test", daemon=True).start()

    def stop(self):
        if not self.running:
            return
        self.app.stop_qwen()
        self.status.set("Stopping… Waiting for the current response to finish.")
        self.local.configure(state="disabled")

    def event(self, kind, text):
        if kind == "concept":
            self.concept = text
            self.status.set("Choosing shapes and connecting parts…")
        elif kind == "assembly_prompt":
            self.assembly_prompt = text
        elif kind == "revision":
            self.revision = text
            self.status.set("Correcting the design once   •   " + text["error"])
        elif kind == "answer":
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
                        round(time.monotonic()-self.started, 2), self.revision, self.concept)

    def record(self, request, answer, player, error="", provenance=None, seconds=None, revision=None, concept=None):
        kind, precision = self.kind.get(), bool(self.level.current())
        mode = self.mode()
        base = ""
        if self.base:
            _, previous, plan = self.base
            base = json.dumps(plan or [astuple(p) for p in previous], separators=(",", ":"))
        parts, result, issue = ([], {}, "") if mode == "design" else assess(kind, precision, answer, mode, base)
        row: dict = dict(suite="object-v1", date=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                   mode=mode, base=base, instruction=self.instruction.get("1.0", "end-1c").strip(),
                   prompt=request, kind=kind, precision=precision, player=player, provenance=provenance,
                   answer=answer, error=error or issue, seconds=seconds, checks=result,
                   score="Unscored" if error or issue or not result else f"{sum(result.values())}/{len(result)}")
        if mode == "design":
            row["assembly_version"] = 3
            if concept:
                row.update(concept=concept, concept_prompt=free_concept_prompt(row["instruction"])
                           if kind == "Freeform" else CONCEPT + row["instruction"])
                if kind == "Freeform" and self.assembly_prompt:
                    row["assembly_prompt"] = self.assembly_prompt
                    if provenance:
                        provenance["settings"]["concept_temperature"] = FREEFORM_TEMPERATURE
            if revision:
                row["revision"] = revision
            parts, row["checks"], row["error"], row["design"] = resolve_design(row)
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

    def save_object(self):
        active = self.current or self.base
        if not active or active[0].get("mode") != "design":
            return
        path = filedialog.asksaveasfilename(parent=self.window, defaultextension=".json",
                                            filetypes=[("Editable 3D object", "*.json")])
        if path:
            try:
                Path(path).write_text(object_file(active[0]["kind"], active[2]), encoding="utf-8")
                self.status.set(f"Saved {Path(path).name}   •   Import to continue editing.")
            except (OSError, ValueError) as error:
                self.status.set(f"Save failed. {error}")

    def import_object(self):
        path = filedialog.askopenfilename(parent=self.window, filetypes=[("Editable 3D object", "*.json")])
        if not path:
            return
        try:
            with Path(path).open("rb") as stream:
                data = stream.read(65537)
            if len(data) > 65536:
                raise ValueError("Object file exceeds 64 KiB.")
            kind, plan, parts = read_object(data.decode("utf-8-sig"))
        except (OSError, ValueError) as error:
            self.status.set(f"Import failed. {error}")
            return
        self.current = (dict(kind=kind, mode="design"), parts, plan)
        self.follow_up()
        self.tab(4)
        self.status.set(f"Imported {Path(path).name}   •   Describe the change and apply it.")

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
