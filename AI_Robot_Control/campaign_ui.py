"""Plan-view rendering and a history window for civil attempts."""

from statistics import median
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from civil import CIVIL_BY_ID, FEATURE_LABELS, HEIGHT, WIDTH
from missions import civil_comparison_rows, save_review


def draw_plan(canvas, left, top, cell, features):
    palette = {"road": "#4b5669", "shoulder": "#826b43", "side_ditch": "#146870",
               "box_culvert": "#5f4687", "crossing": "#e7b86f", "marker": "#196a46"}
    for x in range(WIDTH):
        canvas.create_text(left + (x + .5) * cell, top - 10, text=x, fill="#b5c5d9")
    for y in range(HEIGHT):
        canvas.create_text(left - 11, top + (y + .5) * cell, text=y, fill="#b5c5d9")
        for x in range(WIDTH):
            px, py = left + x * cell, top + y * cell
            canvas.create_rectangle(px, py, px + cell, py + cell, fill="#233248", outline="#374963")
    for item in features:
        x, y = left + item["x"] * cell, top + item["y"] * cell
        width, height = item["length_m"] * cell, item["width_m"] * cell
        kind = item["kind"]
        crossing = kind == "crossing"
        color = palette[kind]
        canvas.create_rectangle(x + 2, y + 2, x + width - 2, y + height - 2,
                                fill="" if crossing else color, outline=color if crossing else "#a5b8c8",
                                width=2, dash=(4, 3) if crossing or item["protected"] else (),
                                tags="civil_feature")
        if crossing:
            continue
        label = {"marker": "M", "box_culvert": "BC"}.get(kind, FEATURE_LABELS[kind].split(" / ")[0])
        canvas.create_text(x + width / 2, y + height / 2, text=label, fill="white",
                           font=("Segoe UI", max(8, min(11, int(cell / 4))), "bold"))


def comparison_text(results, reference):
    groups = civil_comparison_rows(results, reference)
    if not groups:
        if reference.get("controller") == "external-mcp":
            return "Matched comparison unavailable for manually run external attempts with unknown settings."
        return "Matched comparison unavailable. This attempt has incomplete model or startup information."
    lines = [f"Matched {reference['language']} / {reference['start_mode']} runs"]
    for (sha256, quantization), group in groups.items():
        name = group[-1]["provenance"].get("name", "Model")
        automatic = [row for row in group if row.get("response") == "ungraded"]
        outcomes = f"{len(group)} attempts"
        if automatic:
            outcomes += f", {sum(row['passed'] for row in automatic)}/{len(automatic)} automatic passes"
        for key in ("error", "timed_out", "stopped", "closed"):
            count = sum(row["status"] == key for row in group)
            if count:
                outcomes += f", {count} {key.replace('_', ' ')}"
        pending = [row for row in group if row.get("response") == "pending"]
        if pending:
            verdicts = [row.get("review", {}).get("verdict") for row in pending]
            outcomes += (f", {verdicts.count('pass')} reviewed pass, {verdicts.count('fail')} reviewed fail"
                         f", {verdicts.count(None)} awaiting review")
        timings = [row["seconds"] for row in group if isinstance(row.get("seconds"), (int, float))]
        if timings:
            outcomes += f", median {median(timings):.1f}s ({min(timings):.1f}–{max(timings):.1f}s)"
        lines.append(f"{name} / {quantization} / {sha256[:8]} · {outcomes}")
    return "\n".join(lines)


def show_history(root, results, path):
    window = tk.Toplevel(root)
    window.title("Civil Engineering · Attempt History")
    window.geometry("940x700")
    window.minsize(785, 590)
    window.configure(bg="#10151f")
    body = ttk.Frame(window, padding=12)
    body.pack(fill="both", expand=True)
    body.columnconfigure(0, weight=1)
    body.columnconfigure(1, weight=2)
    body.rowconfigure(1, weight=1)
    rows = [row for row in results if row["mission"] in CIVIL_BY_ID]
    if not rows:
        ttk.Label(body, text="Run a civil challenge to see attempts here.").grid(sticky="w")
        return window

    tree_frame = ttk.Frame(body)
    tree_frame.grid(row=0, column=0, rowspan=2, sticky="nsew", padx=(0, 12))
    attempts = ttk.Treeview(tree_frame, show="headings", selectmode="browse",
                            columns=("mission", "lang", "outcome"), height=15)
    for name, title, width in (("mission", "Challenge", 150), ("lang", "Language", 65), ("outcome", "Outcome", 110)):
        attempts.heading(name, text=title)
        attempts.column(name, width=width)
    scrollbar = ttk.Scrollbar(tree_frame, command=attempts.yview)
    attempts.configure(yscrollcommand=scrollbar.set)
    attempts.pack(side="left", fill="both", expand=True)
    scrollbar.pack(side="left", fill="y")
    for index, row in reversed(list(enumerate(rows))):
        outcome = ("Gold" if row["passed"] else row.get("review", {}).get("verdict", "Review pending")
                   if row.get("response") == "pending" else row["status"].replace("_", " ")
                   if row["status"] != "completed" else "Fail")
        attempts.insert("", "end", iid=str(index),
                        values=(CIVIL_BY_ID[row["mission"]]["title"], row["language"], outcome))

    replay_area = ttk.Frame(body)
    replay_area.grid(row=0, column=1, sticky="ew")
    plan = tk.Canvas(replay_area, height=255, bg="#192231", highlightthickness=0)
    plan.pack(fill="x")
    step_message = tk.StringVar(master=window)
    ttk.Label(replay_area, textvariable=step_message, wraplength=430).pack(anchor="w")
    buttons = ttk.Frame(replay_area)
    buttons.pack(fill="x")
    text_frame = ttk.Frame(body)
    text_frame.grid(row=1, column=1, sticky="nsew", pady=(8, 0))
    details = tk.Text(text_frame, wrap="word", height=12, width=45, bg="#192231", fg="#e6edf7",
                      font=("Segoe UI", 10), relief="flat")
    scrollbar = ttk.Scrollbar(text_frame, command=details.yview)
    details.configure(yscrollcommand=scrollbar.set)
    details.pack(side="left", fill="both", expand=True)
    scrollbar.pack(side="left", fill="y")
    current, step = rows[-1], 0

    def render_replay():
        actions = current["actions"]
        snapshot = current["initial"]["features"] if step == 0 else actions[step - 1]["after"]
        plan.delete("all")
        w, h = plan.winfo_width(), plan.winfo_height()
        cell = max(8, min((w - 30) / WIDTH, (h - 30) / HEIGHT))
        draw_plan(plan, (w - WIDTH * cell) / 2, (h - HEIGHT * cell) / 2, cell, snapshot)
        message = "Initial plan" if step == 0 else (
            f"{actions[step - 1]['name']} {actions[step - 1]['arguments']} • {actions[step - 1]['message']}")
        step_message.set(f"Step {step}/{len(actions)} · {message}")
        previous.configure(state="normal" if step else "disabled")
        next_step.configure(state="normal" if step < len(actions) else "disabled")

    def move_replay(delta):
        nonlocal step
        step = max(0, min(step + delta, len(current["actions"])))
        render_replay()

    def render_details():
        mission = CIVIL_BY_ID[current["mission"]]
        breakdown = ("Geometry", "Compliance", "Constraints")
        checks = " · ".join(f"{label}: " + {True: "pass", False: "fail"}.get(current.get(label.lower()), "n/a")
                            for label in breakdown)
        timing = " · ".join(f"{label}: {current[key]:.2f}s" for label, key in (
            ("Whole attempt", "seconds"), ("Prepare", "prepare_seconds"), ("Inference", "inference_seconds"))
            if isinstance(current.get(key), (float, int)))
        text = f"{current['instruction']}\n\n{current['reason']}\n{checks}\n{timing}"
        if current.get("controller") == "external-mcp":
            provenance = current.get("provenance")
            model = provenance.get("name", "Unknown model") if isinstance(provenance, dict) else "Unknown model"
            text += f"\nExternal MCP · {model} (user-declared) · manual session"
        if current.get("error"):
            text += f"\n{current['error']}"
        text += f"\n\nModel answer\n{current.get('answer') or '(No answer)'}"
        if "rubric" in mission:
            text += f"\n\nHuman rubric\n{mission['rubric'][current['language']]}"
        if "review" in current:
            review = current["review"]
            text += f"\n{review['verdict'].upper()} · {review['reviewer']} · {review['timestamp']}\n{review['notes']}"
        text += "\n\n" + comparison_text(results, current)
        details.configure(state="normal")
        details.delete("1.0", "end")
        details.insert("1.0", text)
        details.configure(state="disabled")
        can_review = current.get("response") == "pending" and current.get("history_saved") is not False
        review_button.configure(state="normal" if can_review else "disabled")

    def select(_event=None):
        nonlocal current, step
        selected = attempts.selection()
        if selected:
            current, step = rows[int(selected[0])], 0
            render_replay()
            render_details()

    def record_review():
        rubric = CIVIL_BY_ID[current["mission"]]["rubric"][current["language"]]
        choice = messagebox.askyesnocancel("Does the answer meet the rubric?", rubric, parent=window)
        if choice is None:
            return
        label = simpledialog.askstring("Record review", "Reviewer name or label", parent=window)
        if label is None:
            return
        notes = simpledialog.askstring("Record review", "Notes (optional)", parent=window)
        if notes is None:
            return
        verdict = "pass" if choice else "fail"
        try:
            save_review(path, current, verdict, label, notes)
        except (OSError, ValueError) as error:
            messagebox.showerror("Review not saved", str(error), parent=window)
        else:
            attempts.set(attempts.selection()[0], "outcome", verdict)
            render_details()

    previous = ttk.Button(buttons, text="Previous step", command=lambda: move_replay(-1))
    next_step = ttk.Button(buttons, text="Next step", command=lambda: move_replay(1))
    review_button = ttk.Button(buttons, text="Record review", command=record_review)
    for button in (previous, next_step, review_button):
        button.pack(side="left", padx=(0, 6))
    attempts.bind("<<TreeviewSelect>>", select)
    plan.bind("<Configure>", lambda _event: render_replay())
    attempts.selection_set(str(len(rows) - 1))
    select()
    return window
