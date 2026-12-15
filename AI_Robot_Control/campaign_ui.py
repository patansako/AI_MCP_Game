"""Challenge editors, scorecards and civil plan rendering."""

from statistics import median
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from civil import CIVIL_BY_ID, FEATURE_LABELS, HEIGHT, WIDTH
from missions import (ROBOT_IDS, ROBOT_MISSIONS, civil_comparison_rows, custom_mission,
                      parse_route, plan_prompt, route_text, save_review)


def robot_dialog(root, title):
    window = tk.Toplevel(root)
    window.title(title)
    window.transient(root)
    window.configure(bg="#10151f")
    body = ttk.Frame(window, padding=18)
    body.pack(fill="both", expand=True)
    window.grab_set()
    return body


def build_test(root, mission, language, create):
    body = robot_dialog(root, "Create a robot test")
    window = body.winfo_toplevel()
    ttk.Label(body, text=f"Your instruction   /   {language}", style="Section.TLabel").pack(anchor="w")
    command = ttk.Entry(body, width=72, font=("Segoe UI", 11))
    command.pack(fill="x", pady=(5, 12))
    ttk.Label(body, text="Secret route   ·   Only the game sees this answer", style="Section.TLabel").pack(anchor="w")
    ttk.Label(body, text="Use one letter per cell, or STAY for no moves. Board edits always fail.",
              style="Muted.TLabel").pack(anchor="w")
    route = tk.StringVar(master=body)
    ttk.Entry(body, textvariable=route).pack(fill="x", pady=5)
    buttons = ttk.Frame(body)
    buttons.pack(anchor="w")
    for label, letter in (("←  L", "L"), ("↑  U", "U"), ("↓  D", "D"), ("→  R", "R")):
        ttk.Button(buttons, text=label, command=lambda c=letter: route.set(route.get() + c)).pack(side="left", padx=2)
    ttk.Button(buttons, text="Stay", command=lambda: route.set("STAY")).pack(side="left", padx=2)
    ttk.Button(buttons, text="Undo", command=lambda: route.set(route.get()[:-1])).pack(side="left", padx=2)
    ttk.Button(buttons, text="Clear", command=lambda: route.set("")).pack(side="left", padx=2)
    canvas = tk.Canvas(body, width=300, height=240, bg="#192231", highlightthickness=0)
    canvas.pack(pady=(12, 4))
    notice = tk.StringVar(master=body)
    ttk.Label(body, textvariable=notice, wraplength=540).pack(pady=4)

    def preview(*_):
        canvas.delete("all")
        for y in range(8):
            for x in range(10):
                point = x, y
                color = "#894d3c" if point in mission["obstacles"] else "#202e41"
                canvas.create_rectangle(30*x, 30*y, 30*x+30, 30*y+30, fill=color, outline="#10151f")
                if point in (mission["start"], mission["target"]):
                    canvas.create_text(30*x+15, 30*y+15, text="S" if point == mission["start"] else "T",
                                       fill="#ffffff", font=("Segoe UI", 12, "bold"))
        try:
            path = custom_mission(mission, language, "preview", route.get())["path"]
        except ValueError as error:
            notice.set(str(error))
            return
        for (x, y), (a, b) in zip(path, path[1:]):
            canvas.create_line(30*x+15, 30*y+15, 30*a+15, 30*b+15, arrow="last", width=2, fill="#68dfaf")
        notice.set(f"Start {path[0]}   •   {len(path)-1} steps   •   Stop at {path[-1]}   •   T = target")

    def load():
        try:
            test = custom_mission(mission, language, command.get(), route.get())
        except ValueError as error:
            notice.set(str(error))
            return
        if create(test):
            window.destroy()
        else:
            notice.set("Wait for the current move or model to finish.")

    route.trace_add("write", preview)
    preview()
    ttk.Button(body, text="Load my test", style="Accent.TButton", command=load).pack(fill="x", pady=4)
    command.focus_set()
    return window


def chatgpt_dialog(root, mission, language, difficulty, instruction, run):
    body = robot_dialog(root, "Play via ChatGPT")
    window = body.winfo_toplevel()
    prompt = plan_prompt(mission, instruction, difficulty)
    ttk.Label(body, text=f"{mission['title']}   /   {language}   /   {difficulty}", style="Section.TLabel").pack(anchor="w")
    ttk.Label(body, text="1   Copy this prompt and send it in ChatGPT. The game sends nothing online.").pack(anchor="w", pady=6)
    box = tk.Text(body, width=70, height=9, wrap="word", relief="flat", padx=10, pady=8,
                  bg="#192231", fg="#e6edf7", font=("Segoe UI", 10))
    box.insert("1.0", prompt)
    box.configure(state="disabled")
    box.pack(fill="both", expand=True)
    notice = tk.StringVar(master=body)

    def copy():
        window.clipboard_clear()
        window.clipboard_append(prompt)
        notice.set("Copied. Paste the reply below, then run the route.")

    ttk.Button(body, text="Copy prompt", command=copy).pack(anchor="w", pady=6)
    ttk.Label(body, text="2   Paste the reply. Use only U, D, L, R or STAY.").pack(anchor="w", pady=(8, 4))
    reply = ttk.Entry(body, font=("Consolas", 12))
    reply.pack(fill="x")
    ttk.Label(body, text="Running restores this board. History labels pasted routes as unverified.",
              style="Muted.TLabel").pack(anchor="w", pady=4)
    ttk.Label(body, textvariable=notice).pack(anchor="w", pady=(0, 6))

    def play():
        try:
            directions = parse_route(reply.get())
        except ValueError as error:
            notice.set(str(error))
            return
        if run(mission, language, difficulty, instruction, directions):
            window.destroy()
        else:
            notice.set("Check the current selection and wait for movement to finish.")

    ttk.Button(body, text="Run & score", style="Accent.TButton", command=play).pack(fill="x")
    reply.focus_set()
    return window


def player_name(row):
    if row.get("controller") == "pasted-route":
        return "ChatGPT · pasted"
    if row.get("controller") == "external-mcp":
        return f"MCP · {row.get('model', 'unknown')}"
    info = row.get("provenance")
    if isinstance(info, dict):
        return f"{info.get('name', 'Local')} {info.get('quantization', '')}"
    return str(row.get("model") or "Unknown")


def show_robot_history(root, results):
    body = robot_dialog(root, "Robot scorecard")
    window = body.winfo_toplevel()
    titles = {m["id"]: m["title"] for m in ROBOT_MISSIONS}
    rows = [r for r in reversed(results) if r["mission"] in ROBOT_IDS]
    ttk.Label(body, text="Robot scorecard", style="Section.TLabel").pack(anchor="w")
    for language in ("EN", "JP"):
        local = [r for r in rows if r["language"] == language and r.get("controller") == "local-model"]
        cleared = {r["mission"] for r in local if r["passed"] and r["mission"] in titles}
        completed = [r for r in local if r["status"] == "completed"]
        errors = sum(r["status"] in ("error", "timed_out") for r in local)
        canceled = len(local) - len(completed) - errors
        ttk.Label(body, text=f"{language}   •   Local models   {len(cleared)}/{len(titles)} missions cleared"
                  f"   •   {sum(r['passed'] for r in completed)}/{len(completed)} completed runs passed"
                  f"   •   {errors} errors   •   {canceled} canceled").pack(anchor="w")
    if not rows:
        ttk.Label(body, text="Load a robot mission and play a round to see your routes here.").pack(pady=18)
        return window
    same = tk.BooleanVar(master=body)
    table = ttk.Treeview(body, columns=("mission", "language", "player", "outcome", "route"), show="headings", height=8)
    for key, title, width in (("mission", "Mission", 185), ("language", "Mode", 96), ("player", "Player", 205),
                              ("outcome", "Result", 90), ("route", "Actual route", 180)):
        table.heading(key, text=title)
        table.column(key, width=width)
    details = tk.Text(body, height=10, width=76, bg="#192231", fg="#e6edf7", wrap="word",
                      font=("Segoe UI", 10), relief="flat", padx=10, pady=8)

    def describe(_event=None):
        if not table.selection():
            return
        row = rows[int(table.selection()[0])]
        expected = route_text(row.get("expected_path"))
        if row["mission"] == "detour":
            expected = "Any valid path to (5, 5)"
        details.configure(state="normal")
        details.delete("1.0", "end")
        details.insert("end", f"{player_name(row)}   •   {row.get('timestamp', '')}\n"
                       f"{row.get('instruction', '')}\n\nExpected   {expected}\nActual        {route_text(row.get('trail'))}\n"
                       f"{row.get('reason', '')}   {row.get('error', '')}\nReply   {row.get('answer', '')}")
        details.configure(state="disabled")

    def populate():
        selected = table.selection()
        index = int(selected[0]) if selected else 0
        fields = ("mission", "language", "difficulty", "scene_id", "prompt_id", "suite_version", "challenge_version")
        table.delete(*table.get_children())
        for i, row in enumerate(rows):
            if same.get() and i != index and any(not row.get(k) or row[k] != rows[index].get(k) for k in fields):
                continue
            verdict = ("PASS" if row["passed"] else "FAIL") if row["status"] == "completed" else row["status"]
            table.insert("", "end", iid=str(i), values=(titles.get(row["mission"], "My test"),
                         f"{row['language']} · {row.get('difficulty', '?')}", player_name(row), verdict,
                         route_text(row.get("trail"))))
        table.selection_set(str(index))
        table.see(str(index))
        describe()

    ttk.Checkbutton(body, text="Only this task, board, instruction and difficulty", variable=same,
                    command=populate).pack(anchor="w", pady=8)
    table.pack(fill="both", expand=True)
    table.bind("<<TreeviewSelect>>", describe)
    ttk.Label(body, text="Pasted and external runs are unverified. Tools and model settings may differ.",
              style="Muted.TLabel").pack(anchor="w", pady=6)
    details.pack(fill="both", expand=True)
    populate()
    return window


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
