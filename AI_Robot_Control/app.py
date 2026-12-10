"""Tkinter main thread with local Qwen and a loopback MCP HTTP server."""

import argparse
import asyncio
from concurrent.futures import Future
from datetime import datetime
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk

import uvicorn

from mcp_server import CommandBridge, create_server
from local_qwen import QwenAgent
from robot import RobotController
from missions import MISSIONS, HISTORY, evaluate, load_results, save_result, summary

BG, PANEL, GRID = "#10151f", "#192231", "#253246"
TEXT, MUTED, BLUE, GREEN, ORANGE = "#e6edf7", "#99abc3", "#67c7ff", "#68dfaf", "#f29a6a"


class RobotApp:
    def __init__(self, root, port=8765, start_qwen=True):
        self.root, self.port = root, port
        self.endpoint = f"http://127.0.0.1:{port}/mcp"
        self.bridge = CommandBridge()
        self.server_events = queue.Queue()
        self.qwen_events = queue.Queue()
        self.qwen_ready = self.qwen_busy = False
        self.poll_id = None
        self.closing = False
        self.visual_position = None
        self.attempt = None
        self.loaded_mission = None
        self.results = []
        self.history_path = HISTORY
        root.title("AI Robot Control")
        root.geometry("1100x950")
        root.minsize(1000, 900)
        root.configure(bg=BG)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("TLabel", background=BG, foreground=TEXT, font=("Segoe UI", 10))
        style.configure("Title.TLabel", font=("Segoe UI", 22, "bold"))
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("TButton", background=PANEL, foreground=TEXT, padding=(10, 5), borderwidth=0)
        style.map("TButton", background=[("active", "#2b4058")])
        style.configure("TSpinbox", fieldbackground=PANEL, foreground=TEXT, arrowsize=14)
        style.configure("TEntry", fieldbackground=PANEL, foreground=TEXT)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)
        header = ttk.Frame(root, padding=(22, 16))
        header.grid(row=0, column=0, sticky="ew")
        ttk.Label(header, text="AI Robot Control", style="Title.TLabel").pack(anchor="w")
        self.status = tk.StringVar(value="Application running  •  MCP starting")
        ttk.Label(header, textvariable=self.status, style="Muted.TLabel").pack(anchor="w", pady=(4, 0))
        ttk.Label(header, text=f"{self.endpoint}   •   ChatGPT connection unverified",
                  style="Muted.TLabel").pack(anchor="w")
        body = ttk.Frame(root, padding=(20, 0))
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(body, background=PANEL, highlightthickness=0, width=700, height=440)
        self.canvas.grid(row=0, column=0, sticky="nsew", padx=(0, 20))
        controls = ttk.Frame(body, width=240)
        controls.grid(row=0, column=1, sticky="ns")
        ttk.Label(controls, text="MISSION CONTROL", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ttk.Label(controls, text="Difficulty").pack(anchor="w", pady=(8, 0))
        self.difficulty = tk.StringVar(value="Normal")
        self.difficulty_selector = ttk.Combobox(controls, textvariable=self.difficulty,
            values=("Normal", "Hard"), state="readonly", width=12)
        self.difficulty_selector.pack(anchor="w")
        self.difficulty_selector.bind("<<ComboboxSelected>>", self.change_difficulty)
        self.position_label = tk.StringVar()
        ttk.Label(controls, textvariable=self.position_label, font=("Segoe UI", 12)).pack(anchor="w", pady=8)
        arrows = ttk.Frame(controls)
        arrows.pack(pady=4)
        for label, direction, row, col in (("↑", "up", 0, 1), ("←", "left", 1, 0),
                                           ("↓", "down", 1, 1), ("→", "right", 1, 2)):
            ttk.Button(arrows, text=label, width=3,
                       command=lambda d=direction: self.manual("move", direction=d)).grid(row=row, column=col, padx=3, pady=3)
        ttk.Label(controls, text="Target coordinates", style="Muted.TLabel").pack(anchor="w", pady=(8, 4))
        target_fields = ttk.Frame(controls)
        target_fields.pack(anchor="w")
        self.target_x, self.target_y = tk.StringVar(value="8"), tk.StringVar(value="1")
        for label, value, maximum in (("X", self.target_x, 9), ("Y", self.target_y, 7)):
            ttk.Label(target_fields, text=label).pack(side="left", padx=(0, 5))
            ttk.Spinbox(target_fields, from_=0, to=maximum, textvariable=value, width=4).pack(side="left", padx=(0, 10))
        ttk.Button(controls, text="Set target", command=self.set_target).pack(fill="x", pady=(8, 12))
        for label, name in (("Reset simulation", "reset"), ("Clear trail", "clear_trail"),
                            ("Randomize obstacles", "randomize_obstacles"), ("Clear obstacles", "clear_obstacles")):
            ttk.Button(controls, text=label, command=lambda n=name: self.manual(n)).pack(fill="x", pady=3)
        ttk.Label(controls, text="Click cell: toggle obstacle\nShift + click: set target\nOrigin (0,0): top-left", style="Muted.TLabel").pack(anchor="w", pady=6)
        missions = ttk.Frame(root, padding=(20, 10, 20, 0))
        missions.grid(row=2, column=0, sticky="ew")
        selection = ttk.Frame(missions)
        selection.pack(fill="x")
        ttk.Label(selection, text="CHALLENGE").pack(side="left", padx=(0, 10))
        self.mission_choice = tk.StringVar(value=MISSIONS[0]["title"])
        self.mission_selector = ttk.Combobox(selection, textvariable=self.mission_choice,
            values=[m["title"] for m in MISSIONS], state="readonly", width=29)
        self.mission_selector.pack(side="left")
        self.language = tk.StringVar(value="EN")
        self.language_selector = ttk.Combobox(selection, textvariable=self.language,
            values=("EN", "JP"), state="readonly", width=4)
        self.language_selector.pack(side="left", padx=8)
        for selector in (self.mission_selector, self.language_selector):
            selector.bind("<<ComboboxSelected>>", self.update_mission_prompt)
        self.run_mission_button = ttk.Button(selection, text="Load mission",
                                             command=self.run_mission, state="disabled")
        self.run_mission_button.pack(side="left")
        self.score = tk.StringVar(value=summary([]))
        ttk.Label(selection, textvariable=self.score).pack(side="right")
        self.mission_prompt = tk.StringVar(value=MISSIONS[0]["prompts"]["EN"])
        ttk.Label(missions, textvariable=self.mission_prompt, wraplength=1000).pack(anchor="w", pady=(5, 0))
        self.mission_result = tk.StringVar(value="Select a challenge and language, then Load mission. Type your command and press Send.")
        ttk.Label(missions, textvariable=self.mission_result, style="Muted.TLabel").pack(anchor="w")
        command_frame = ttk.Frame(root, padding=(20, 12, 20, 0))
        command_frame.grid(row=3, column=0, sticky="ew")
        self.qwen_status = tk.StringVar(value="Qwen starting..." if start_qwen else "Qwen disabled")
        ttk.Label(command_frame, textvariable=self.qwen_status, style="Muted.TLabel").pack(anchor="w", pady=(0, 5))
        command_row = ttk.Frame(command_frame)
        command_row.pack(fill="x")
        ttk.Label(command_row, text="Your command").pack(side="left", padx=(0, 10))
        self.command = tk.StringVar()
        self.command_entry = ttk.Entry(command_row, textvariable=self.command, font=("Segoe UI", 11))
        self.command_entry.pack(side="left", fill="x", expand=True)
        self.command_entry.bind("<Return>", lambda event: self.send_qwen())
        self.send_button = ttk.Button(command_row, text="Send", command=self.send_qwen, state="disabled")
        self.send_button.pack(side="left", padx=(10, 5))
        self.stop_button = ttk.Button(command_row, text="Stop", command=self.stop_qwen, state="disabled")
        self.stop_button.pack(side="left")
        log_frame = ttk.Frame(root, padding=(20, 12, 20, 16))
        log_frame.grid(row=4, column=0, sticky="ew")
        ttk.Label(log_frame, text="EXECUTION LOG", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 6))
        log_body = ttk.Frame(log_frame)
        log_body.pack(fill="x")
        self.log_widget = tk.Text(log_body, height=7, bg=PANEL, fg=TEXT, font=("Consolas", 10),
                                  relief="flat", state="disabled", wrap="word")
        scrollbar = ttk.Scrollbar(log_body, command=self.log_widget.yview)
        self.log_widget.configure(yscrollcommand=scrollbar.set)
        self.log_widget.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        for tag, color in (("MCP", BLUE), ("QWEN", GREEN), ("USER", BLUE), ("MANUAL", "#d6b5ff"), ("ERROR", ORANGE), ("SUCCESS", GREEN)):
            self.log_widget.tag_configure(tag, foreground=color)
        self.controller = RobotController(root.after, self.render, self.log)
        self.controller.command_guard = self.guard_mission
        try:
            self.results, skipped = load_results(self.history_path)
            self.score.set(summary(self.results))
            if skipped:
                self.log("ERROR", f"Skipped {skipped} invalid history rows; file retained.")
        except (OSError, UnicodeError) as error:
            self.log("ERROR", f"Could not read mission history: {error}")
        self.canvas.bind("<Configure>", lambda event: self.render(self.visual_position))
        self.canvas.bind("<Button-1>", self.click_cell)
        self.canvas.bind("<Shift-Button-1>", lambda event: self.click_cell(event, target=True))
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.log("SYSTEM", "Application initialized. ChatGPT integration has not been verified.")
        self.mcp = create_server(self.bridge)
        self.qwen = QwenAgent(self.mcp, lambda kind, text: self.qwen_events.put((kind, text)))
        self.server = uvicorn.Server(uvicorn.Config(
            self.mcp.streamable_http_app(stateless_http=True),
            host="127.0.0.1", port=port, log_level="warning", access_log=False, ws="none", use_colors=False))
        self.server_thread = threading.Thread(target=self.serve, name="robot-mcp", daemon=True)
        self.server_thread.start()
        if start_qwen:
            threading.Thread(target=self.start_qwen, name="qwen-startup", daemon=True).start()
        self.server_reported = False
        self.render()
        self.poll()

    def serve(self):
        try:
            self.server.run()
            self.server_events.put("MCP server stopped.")
        except BaseException as error:
            self.server_events.put(f"MCP server failed: {type(error).__name__}. Check console and port {self.port}.")

    def poll(self):
        if self.closing:
            return
        self.bridge.drain(self.controller)
        while not self.server_events.empty():
            self.log("SYSTEM", self.server_events.get_nowait())
        while not self.qwen_events.empty():
            kind, text = self.qwen_events.get_nowait()
            if kind == "ready":
                self.qwen_ready = True
                self.qwen_status.set("Qwen thinking / executing..." if self.qwen_busy else text)
                self.send_button.configure(state="disabled" if self.qwen_busy else "normal")
                self.run_mission_button.configure(state="disabled" if self.qwen_busy else "normal")
                if not self.qwen_busy:
                    self.command_entry.focus_set()
            elif kind == "status":
                self.qwen_status.set(text)
            elif kind == "finished":
                if self.attempt:
                    self.finish_mission("stopped" if self.qwen.cancelled.is_set() else self.attempt["status"])
                self.qwen_busy = False
                self.qwen_status.set(text)
                self.send_button.configure(state="normal" if self.qwen_ready else "disabled")
                self.stop_button.configure(state="disabled")
                self.run_mission_button.configure(state="normal" if self.qwen_ready else "disabled")
                self.mission_selector.configure(state="readonly")
                self.language_selector.configure(state="readonly")
            elif kind == "error":
                if self.attempt:
                    self.attempt["status"] = "error"
                    self.attempt["error"] = text
                self.log("ERROR", text)
                self.qwen_status.set("Qwen error - see log")
            else:
                if self.attempt and kind == "answer":
                    self.attempt["answer"] = text
                self.log("QWEN", text)
        running = self.server.started and self.server_thread.is_alive()
        if running and not self.server_reported:
            self.log("SYSTEM", f"MCP server listening at {self.endpoint} (loopback only).")
            self.server_reported = True
        state = "GAME OVER" if self.controller.game_over else "moving" if self.controller.busy else "ready"
        self.status.set(f"Application {state}  •  MCP {'running' if running else 'offline'}  •  "
                        f"Successful commands: {self.controller.successful_commands}")
        self.poll_id = self.root.after(25, self.poll)

    def start_qwen(self):
        try:
            self.qwen.start()
        except Exception as error:
            self.qwen_events.put(("error", f"Qwen startup failed: {error}. Manual controls remain available."))

    def selected_mission(self):
        return next(m for m in MISSIONS if m["title"] == self.mission_choice.get())

    def change_difficulty(self, event=None):
        if self.qwen_busy or self.controller.busy:
            self.difficulty.set("Hard" if self.controller.hard_mode else "Normal")
            self.log("ERROR", "Wait for the current command to finish before changing difficulty.")
            return
        self.controller.hard_mode = self.difficulty.get() == "Hard"
        self.log("SYSTEM", f"Difficulty: {self.difficulty.get()}. " +
                 ("Wall or obstacle collision ends the game." if self.controller.hard_mode else
                  "Blocked movement stops without ending the game."))

    def update_mission_prompt(self, event=None):
        self.mission_prompt.set(self.selected_mission()["prompts"][self.language.get()])
        self.loaded_mission = None
        self.mission_result.set("Selection changed. Load mission to prepare this challenge; movement waits for Send.")

    def guard_mission(self, name, args, source):
        if self.attempt:
            if source != "QWEN" and name not in self.controller.read_only:
                self.log("ERROR", "A scored mission is running; use Stop first.")
                return "A scored mission is running; use Stop first."
            if source == "QWEN":
                self.attempt["actions"].append({"name": name, "arguments": dict(args)})
        elif self.loaded_mission and name not in self.controller.read_only:
            self.loaded_mission = None
            self.mission_result.set("Board changed: free play. Load mission again for a scored attempt.")
        return None

    def run_mission(self):
        if self.closing or not self.qwen_ready or self.qwen_busy or self.controller.busy:
            return
        mission = self.selected_mission()
        language = self.language.get()
        self.controller.position = mission["start"]
        self.controller.target = mission["target"]
        self.controller.obstacles = set(mission["obstacles"])
        self.controller.trail = [mission["start"]]
        self.controller.game_over, self.controller.failure_reason = False, ""
        self.visual_position = None
        self.target_x.set(str(mission["target"][0]))
        self.target_y.set(str(mission["target"][1]))
        self.loaded_mission = (mission, language)
        self.mission_result.set(f"Loaded {mission['title']} / {language}. Type your command, then press Send.")
        self.render()
        self.command_entry.focus_set()

    def finish_mission(self, status):
        attempt, self.attempt = self.attempt, None
        if attempt is None:
            return
        mission = attempt["mission"]
        passed, reason = evaluate(mission, self.controller.trail, attempt["actions"], status)
        if self.controller.game_over:
            passed, reason = False, "Game over: " + self.controller.failure_reason
        seconds = round(time.monotonic() - attempt["started"], 3)
        result = {"timestamp": datetime.now().astimezone().isoformat(),
                  "mission": mission["id"], "language": attempt["language"],
                  "model": self.qwen.model, "instruction": attempt["instruction"],
                  "difficulty": "Hard" if self.controller.hard_mode else "Normal",
                  "status": status, "passed": passed, "reason": reason, "seconds": seconds,
                  "actions": attempt["actions"], "trail": list(self.controller.trail),
                  "final": self.controller.state(), "answer": attempt.get("answer", ""),
                  "error": attempt.get("error", "")}
        self.results.append(result)
        verdict = "PASS" if passed else "FAIL" if status == "completed" else status.upper()
        label = f"{verdict} / {attempt['language']} / {seconds:.1f}s - {reason}"
        self.mission_result.set(label)
        self.score.set(summary(self.results))
        self.log("SUCCESS" if passed else "ERROR", label)
        try:
            save_result(self.history_path, result)
        except OSError as error:
            self.mission_result.set(label + " (history NOT saved)")
            self.log("ERROR", f"Could not save mission result: {error}")

    def send_qwen(self):
        if self.closing or not self.qwen_ready or self.qwen_busy:
            return "break"
        if self.controller.game_over:
            self.log("ERROR", "Game over. Reset or load a mission before sending another command.")
            return "break"
        prompt = self.command.get().strip()
        if not prompt:
            return "break"
        if len(prompt) > 2000:
            self.log("ERROR", "Keep commands under 2000 characters.")
            return "break"
        if self.loaded_mission:
            mission, language = self.loaded_mission
            self.loaded_mission = None
            self.attempt = {"mission": mission, "language": language, "actions": [],
                            "status": "completed", "started": time.monotonic(),
                            "instruction": prompt}
            self.mission_result.set(f"Running {mission['title']} / {language}...")
        self.begin_qwen(prompt)
        return "break"

    def begin_qwen(self, prompt):
        self.qwen.cancelled.clear()
        self.qwen_busy = True
        self.log("USER", prompt)
        self.command.set("")
        self.qwen_status.set("Qwen thinking / executing...")
        self.send_button.configure(state="disabled")
        self.run_mission_button.configure(state="disabled")
        self.mission_selector.configure(state="disabled")
        self.language_selector.configure(state="disabled")
        self.stop_button.configure(state="normal")
        threading.Thread(target=self.run_qwen, args=(prompt,), name="qwen-command", daemon=True).start()
        return "break"

    def run_qwen(self, prompt):
        status = "Qwen ready"
        try:
            self.qwen.start()  # Verify our local runner is still available.
            asyncio.run(self.qwen.run(prompt))
            if self.qwen.cancelled.is_set():
                status = "Qwen stopped - inspect the current board before continuing"
        except Exception as error:
            if self.qwen.cancelled.is_set():
                status = "Qwen stopped - inspect the current board before continuing"
            else:
                self.qwen_events.put(("error", f"Qwen command failed: {error}"))
                status = "Qwen command failed - see log; you can try another command"
        finally:
            self.qwen_events.put(("finished", status))

    def stop_qwen(self):
        self.qwen.cancelled.set()
        self.qwen_status.set("Stopping Qwen - waiting for any current response...")
        self.stop_button.configure(state="disabled")

    def log(self, kind, message):
        self.log_widget.configure(state="normal")
        self.log_widget.insert("end", f"{datetime.now():%H:%M:%S} [{kind}] {message}\n", kind)
        self.log_widget.see("end")
        self.log_widget.configure(state="disabled")

    def manual(self, name, **args):
        future = Future()
        self.controller.execute(name, args, future, "MANUAL")
        return future

    def set_target(self):
        try:
            x, y = int(self.target_x.get()), int(self.target_y.get())
        except ValueError:
            self.log("ERROR", "Target coordinates must be integers.")
            return
        self.manual("set_target", x=x, y=y)

    def geometry(self):
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        cell = min((max(w, 200) - 54) / 10, (max(h, 180) - 42) / 8)
        return (w - 10 * cell) / 2 + 10, (h - 8 * cell) / 2 + 8, cell

    def click_cell(self, event, target=False):
        left, top, cell = self.geometry()
        x, y = int((event.x - left) // cell), int((event.y - top) // cell)
        if not self.controller.inside((x, y)):
            return
        name = "set_target" if target else "remove_obstacle" if (x, y) in self.controller.obstacles else "add_obstacle"
        self.manual(name, x=x, y=y)
        return "break"

    def render(self, position=None):
        if position is None and self.controller.busy:
            position = self.visual_position
        self.visual_position = position
        c, r = self.canvas, self.controller
        c.delete("all")
        left, top, cell = self.geometry()

        def center(point):
            return left + (point[0] + .5) * cell, top + (point[1] + .5) * cell

        for x in range(10):
            c.create_text(left + (x + .5) * cell, top - 14, text=str(x), fill=MUTED, font=("Segoe UI", 9))
        for y in range(8):
            c.create_text(left - 16, top + (y + .5) * cell, text=str(y), fill=MUTED, font=("Segoe UI", 9))
            for x in range(10):
                px, py = left + x * cell, top + y * cell
                c.create_rectangle(px + 1, py + 1, px + cell - 1, py + cell - 1,
                                   fill="#1d293b" if (x + y) % 2 else "#202e41", outline=GRID)
        if len(r.trail) > 1:
            coords = [v for point in r.trail for v in center(point)]
            c.create_line(*coords, fill="#397c9b", width=3)
        sx, sy = center((2, 5))
        c.create_oval(sx - cell * .32, sy - cell * .32, sx + cell * .32, sy + cell * .32,
                      outline=MUTED, dash=(3, 3))
        tx, ty = center(r.target)
        for size in (.32, .18):
            c.create_oval(tx - cell * size, ty - cell * size, tx + cell * size, ty + cell * size,
                          outline=GREEN, width=2)
        c.create_line(tx - cell * .4, ty, tx + cell * .4, ty, fill=GREEN)
        c.create_line(tx, ty - cell * .4, tx, ty + cell * .4, fill=GREEN)
        for point in r.obstacles:
            ox, oy = center(point)
            a = cell * .36
            c.create_rectangle(ox - a, oy - a, ox + a, oy + a, fill="#894d3c", outline=ORANGE, width=2)
            c.create_line(ox - a * .5, oy - a * .5, ox + a * .5, oy + a * .5, fill=ORANGE, width=2)
            c.create_line(ox + a * .5, oy - a * .5, ox - a * .5, oy + a * .5, fill=ORANGE, width=2)
        rx, ry = center(position if position is not None else r.position)
        unit = cell / 48
        c.create_line(rx, ry - 12 * unit, rx, ry - 20 * unit, fill=BLUE, width=2)
        c.create_oval(rx - 3 * unit, ry - 23 * unit, rx + 3 * unit, ry - 17 * unit, fill=GREEN, outline="")
        c.create_rectangle(rx - 15 * unit, ry - 14 * unit, rx + 15 * unit, ry + 10 * unit,
                           fill=BLUE, outline="#bceaff", width=2)
        for offset in (-6, 6):
            c.create_oval(rx + (offset - 2) * unit, ry - 7 * unit,
                          rx + (offset + 2) * unit, ry - 3 * unit, fill=BG, outline="")
        c.create_line(rx - 6 * unit, ry + 4 * unit, rx + 6 * unit, ry + 4 * unit, fill=BG, width=2)
        for offset in (-10, 10):
            c.create_rectangle(rx + (offset - 4) * unit, ry + 11 * unit,
                               rx + (offset + 4) * unit, ry + 16 * unit, fill=MUTED, outline="")
        goal = "\nTARGET REACHED" if r.position == r.target else ""
        self.position_label.set(f"Robot   {r.position}\nTarget  {r.target}{goal}")
        if r.game_over or (r.position == r.target and not r.busy):
            cx, cy = left + 5 * cell, top + 4 * cell
            color = ORANGE if r.game_over else GREEN
            c.create_rectangle(cx - 2.8 * cell, cy - .85 * cell,
                               cx + 2.8 * cell, cy + .85 * cell, fill=BG, outline=color, width=3)
            c.create_text(cx, cy - .2 * cell, text="GAME OVER" if r.game_over else "GOAL!", fill=color,
                          font=("Segoe UI", 28, "bold"), tags="game_over" if r.game_over else "goal")
            c.create_text(cx, cy + .4 * cell,
                          text="Collision · Reset or load a mission" if r.game_over else "Target reached · Reset to play again", fill=TEXT,
                          font=("Segoe UI", 11))

    def close(self):
        if self.closing:
            return
        self.closing = True
        self.qwen.cancelled.set()
        if self.poll_id is not None:
            self.root.after_cancel(self.poll_id)
        if self.attempt:
            self.finish_mission("closed")
        self.controller.close()
        self.bridge.close()
        self.server.should_exit = True
        self.qwen.close()
        self.root.destroy()


def main():
    parser = argparse.ArgumentParser(description="AI Robot Control desktop simulation")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-qwen", action="store_true", help="Run manual/MCP controls without starting the local model")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Port must be between 1024 and 65535.")
    root = tk.Tk()
    app = RobotApp(root, args.port, start_qwen=not args.no_qwen)
    try:
        root.mainloop()
    finally:
        app.qwen.close()
        app.server.should_exit = True
        app.server_thread.join(timeout=3)


if __name__ == "__main__":
    main()
