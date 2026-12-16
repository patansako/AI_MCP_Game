"""Tkinter main thread with local Qwen and a loopback MCP HTTP server."""

import argparse
from concurrent.futures import Future
from datetime import datetime
import queue
from pathlib import Path
from secrets import compare_digest, token_urlsafe
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog
from uuid import uuid4

import uvicorn

from civil import CIVIL_BY_ID, CIVIL_MISSIONS, CivilScene, evaluate_civil
from campaign_ui import build_test, chatgpt_dialog, draw_plan, show_history, show_robot_history
from mcp_server import (ATTEMPT_BEARER_PREFIX, CHALLENGE_PATHS, CommandBridge,
                        create_civil_server, create_server, game_http_app)
from local_qwen import QwenAgent, WEIGHTS
from object_lab import ObjectLab, Studio
from robot import RobotController, resolve
from missions import (MISSIONS, ADVANCED, ROBOT_MISSIONS, HISTORY, evaluate, load_results, save_result, summary,
                      attempt_metadata, comparison_summary, LEGACY_HISTORY, import_legacy_history)
from model_settings import SETTINGS, inspect_model, load_selection, save_selection

MODEL_DIRECTORY = Path(__file__).resolve().parent.parent / 'models'
CHALLENGES = [*MISSIONS, *CIVIL_MISSIONS, *ADVANCED]
EXTERNAL_TIMEOUT = 180

BG, PANEL, GRID = "#10151f", "#192231", "#253246"
TEXT, MUTED, BLUE, GREEN, ORANGE = "#e6edf7", "#99abc3", "#67c7ff", "#68dfaf", "#f29a6a"


class GameHTTPServer(uvicorn.Server):
    def __init__(self, config):
        super().__init__(config)
        self.stop_requested = threading.Event()

    async def on_tick(self, counter):
        # Uvicorn skips graceful shutdown if should_exit is set during startup.
        return self.stop_requested.is_set() or await super().on_tick(counter)


def configure_style(root):
    root.configure(bg=BG)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("TFrame", background=BG)
    style.configure("TLabel", background=BG, foreground=TEXT, font=("Segoe UI", 10))
    style.configure("Title.TLabel", font=("Segoe UI", 17, "bold"))
    style.configure("Section.TLabel", font=("Segoe UI", 11, "bold"), foreground=BLUE)
    style.configure("Muted.TLabel", foreground=MUTED)
    style.configure("TButton", background=PANEL, foreground=TEXT, padding=(10, 5), borderwidth=0)
    style.map("TButton", background=[("active", "#2b4058")], foreground=[("disabled", "#8292ab")])
    style.configure("Accent.TButton", background=GREEN, foreground=BG, font=("Segoe UI", 10, "bold"))
    style.map("Accent.TButton", background=[("disabled", PANEL), ("active", "#99f7cb")],
              foreground=[("disabled", "#8292ab")])
    style.configure("TCheckbutton", background=BG, foreground=TEXT)
    style.map("TCheckbutton", background=[("active", PANEL)])
    style.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=TEXT, rowheight=25)
    style.map("Treeview", background=[("selected", "#265673")])
    style.configure("TCombobox", padding=3, background=GRID, arrowcolor=BLUE, bordercolor=GRID)
    style.map("TCombobox", fieldbackground=[("readonly", PANEL), ("disabled", PANEL)],
              foreground=[("disabled", MUTED), ("readonly", TEXT)],
              selectbackground=[("readonly", PANEL)], selectforeground=[("readonly", TEXT)],
              background=[("active", "#30485d")])
    style.configure("Tile.TButton", padding=(2, 5), font=("Segoe UI", 9, "bold"))
    style.configure("Cleared.Tile.TButton", foreground=GREEN, background="#163933")
    style.configure("Current.Tile.TButton", foreground=BG, background=BLUE)
    style.map("Current.Tile.TButton", background=[("active", "#99dbff")])
    style.configure("TSpinbox", fieldbackground=PANEL, foreground=TEXT, arrowsize=14)
    style.configure("TEntry", fieldbackground=PANEL, foreground=TEXT, insertcolor=TEXT, padding=4)


class RobotApp:
    def __init__(self, root, port=8765, start_qwen=True):
        self.root, self.port = root, port
        self.endpoint = f"http://127.0.0.1:{port}/mcp"
        self.bridge = CommandBridge()
        self.civil_bridge = CommandBridge()
        self.external_bridge = CommandBridge()
        self.civil_server = create_civil_server(self.civil_bridge)
        self.civil_scene = self.civil_mission = self.civil_batch = None
        self.civil_history_window = None
        self.external_prepared = self.external_window = None
        self.server_events = queue.Queue()
        self.qwen_events = queue.Queue()
        self.qwen_ready = self.qwen_busy = False
        self.model_loading = False
        self.model_generation = 0
        self.pending_ready = None
        self.model_catalog = []
        self.model_groups = {}
        self.variant_files = {}
        self.poll_id = None
        self.closing = False
        self.visual_position = None
        self.attempt = None
        self.attempt_sequence = 0
        self.loaded_mission = None
        self.challenges = CHALLENGES.copy()
        self.robot_result = None
        self.object_lab = None
        self.robot_memory = {}
        self.suggested_command = None
        self.results = []
        self.history_path = HISTORY
        root.title("AI Robot Control")
        root.geometry(f"1120x{min(910, max(710, root.winfo_screenheight() - 90))}")
        root.minsize(1000, 710)
        configure_style(root)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(2, weight=1)
        header = ttk.Frame(root, padding=(20, 9, 20, 5))
        header.grid(row=0, column=0, sticky="ew")
        ttk.Label(header, text="AI Robot Control", style="Title.TLabel").pack(side="left")
        self.status = tk.StringVar(value="Application running  •  MCP starting")
        ttk.Label(header, textvariable=self.status, style="Muted.TLabel").pack(side="left", padx=18)
        self.history_button = ttk.Button(header, text="Robot scorecard", command=lambda: show_robot_history(root, self.results))
        self.history_button.pack(side="right")
        self.object_button = ttk.Button(header, text="3D Object Lab", command=self.open_object_lab,
                                        style="Accent.TButton")
        self.object_button.pack(side="right", padx=5)
        self.score = tk.StringVar(value=summary([]))
        ttk.Label(header, textvariable=self.score).pack(side="right", padx=12)
        body = ttk.Frame(root, padding=(20, 0))
        body.grid(row=2, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(body, background=PANEL, highlightthickness=0, width=700, height=440)
        self.canvas.grid(row=0, column=0, sticky="nsew", padx=(0, 20))
        controls = self.robot_controls = ttk.Frame(body, width=240)
        controls.grid(row=0, column=1, sticky="ns")
        self.progress = tk.StringVar()
        ttk.Label(controls, textvariable=self.progress, style="Section.TLabel").pack(anchor="w")
        track = ttk.Frame(controls)
        track.pack(fill="x", pady=(3, 6))
        self.tiles = []
        for i, mission in enumerate(ROBOT_MISSIONS):
            tile = ttk.Button(track, text=mission["title"].split(".")[0], width=2,
                              command=lambda m=mission: self.choose_robot(m))
            track.columnconfigure(i, weight=1)
            tile.grid(row=0, column=i, sticky="ew", padx=1)
            self.tiles.append(tile)
        settings = ttk.Frame(controls)
        settings.pack(fill="x")
        ttk.Label(settings, text="Difficulty").pack(side="left")
        self.difficulty = tk.StringVar(value="Normal")
        self.difficulty_selector = ttk.Combobox(settings, textvariable=self.difficulty,
            values=("Normal", "Hard"), state="readonly", width=12)
        self.difficulty_selector.pack(side="right")
        self.difficulty_selector.bind("<<ComboboxSelected>>", self.change_difficulty)
        self.position_label = tk.StringVar()
        ttk.Label(controls, textvariable=self.position_label, font=("Segoe UI", 10)).pack(anchor="w", pady=4)
        arrows = ttk.Frame(controls)
        arrows.pack(pady=2)
        for label, direction, row, col in (("↑", "up", 0, 1), ("←", "left", 1, 0),
                                           ("↓", "down", 1, 1), ("→", "right", 1, 2)):
            ttk.Button(arrows, text=label, width=3,
                       command=lambda d=direction: self.manual("move", direction=d)).grid(row=row, column=col, padx=3, pady=1)
        target_fields = ttk.Frame(controls)
        target_fields.pack(anchor="w", pady=4)
        self.target_x, self.target_y = tk.StringVar(value="8"), tk.StringVar(value="1")
        for label, value, maximum in (("X", self.target_x, 9), ("Y", self.target_y, 7)):
            ttk.Label(target_fields, text=label).pack(side="left", padx=(0, 5))
            ttk.Spinbox(target_fields, from_=0, to=maximum, textvariable=value, width=4).pack(side="left", padx=(0, 10))
        ttk.Button(target_fields, text="Set target", padding=(8, 2), command=self.set_target).pack(side="left")
        tools = ttk.Frame(controls)
        tools.pack(fill="x")
        tools.columnconfigure((0, 1), weight=1)
        for i, (label, name) in enumerate((("Reset simulation", "reset"), ("Clear trail", "clear_trail"),
                                           ("Random obstacles", "randomize_obstacles"), ("Clear obstacles", "clear_obstacles"))):
            ttk.Button(tools, text=label, padding=(6, 3), command=lambda n=name: self.manual(n)).grid(
                row=i // 2, column=i % 2, sticky="ew", padx=1, pady=1)
        ttk.Label(controls, text="Click: obstacle    Shift + click: target",
                  style="Muted.TLabel").pack(anchor="w", pady=4)
        self.build_button = ttk.Button(controls, text="Create my own test…", command=self.open_builder)
        self.build_button.pack(fill="x", pady=2)
        self.next_robot_button = ttk.Button(controls, text="Next robot mission  →", command=self.next_robot_mission)
        self.next_robot_button.pack(fill="x", pady=2)
        self.civil_controls = ttk.Frame(body)
        ttk.Label(self.civil_controls, text="CIVIL ENGINEERING").pack(anchor="w")
        self.civil_plan_label = tk.StringVar()
        ttk.Label(self.civil_controls, textvariable=self.civil_plan_label,
                  wraplength=232, style="Muted.TLabel").pack(anchor="w", pady=(4, 6))
        self.series_button = ttk.Button(self.civil_controls, text="Run ×3",
                                        command=lambda: self.run_civil_trials(3))
        self.retry_button = ttk.Button(self.civil_controls, text="Run once",
                                       command=lambda: self.run_civil_trials(1))
        self.next_button = ttk.Button(self.civil_controls, text="Next challenge", command=self.next_civil_mission)
        for button in (self.series_button, self.retry_button, self.next_button):
            button.pack(fill="x", pady=2)
        ttk.Button(self.civil_controls, text="History, replay & review", command=self.open_civil_history).pack(fill="x", pady=2)
        ttk.Label(self.civil_controls, text="Run uses the mission prompt.\nSend tests your own command.", style="Muted.TLabel").pack(anchor="w", pady=(6, 0))
        missions = ttk.Frame(root, padding=(20, 3, 20, 8))
        missions.grid(row=1, column=0, sticky="ew")
        selection = ttk.Frame(missions)
        selection.pack(fill="x")
        ttk.Label(selection, text="Mission", style="Section.TLabel").pack(side="left", padx=(0, 10))
        self.mission_choice = tk.StringVar(value=MISSIONS[0]["title"])
        self.mission_selector = ttk.Combobox(selection, textvariable=self.mission_choice,
            values=[m["title"] for m in self.challenges], state="readonly", width=29, height=18)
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
        self.use_button = ttk.Button(selection, text="Use prompt", command=self.use_prompt)
        self.use_button.pack(side="left", padx=6)
        self.chat_button = ttk.Button(selection, text="Play via ChatGPT…", command=self.open_chatgpt)
        self.chat_button.pack(side="left")
        self.external_button = ttk.Button(selection, text="External MCP…", command=self.open_external_panel,
                                          state="disabled")
        self.external_button.pack(side="left", padx=8)
        self.repeat_button = ttk.Button(selection, text="Retry same prompt", state="disabled",
                                        command=self.retry_robot)
        self.repeat_button.pack(side="right")
        self.mission_prompt = tk.StringVar(value=MISSIONS[0]["prompts"]["EN"])
        prompt_label = ttk.Label(missions, textvariable=self.mission_prompt, wraplength=940, font=("Segoe UI", 11))
        prompt_label.pack(anchor="w", pady=(5, 0))
        self.mission_result = tk.StringVar(value="Free play   •   Choose Use prompt to prepare a scored round, or play via ChatGPT.")
        ttk.Label(missions, textvariable=self.mission_result, foreground=BLUE, wraplength=940).pack(anchor="w")
        self.comparison = tk.StringVar()
        ttk.Label(missions, textvariable=self.comparison, style='Muted.TLabel').pack(anchor='w')
        command_frame = ttk.Frame(root, padding=(20, 8, 20, 0))
        command_frame.grid(row=3, column=0, sticky="ew")
        model_row = ttk.Frame(command_frame)
        model_row.pack(fill="x", pady=(0, 6))
        ttk.Label(model_row, text="Model").pack(side="left", padx=(0, 6))
        self.model_choice, self.bit_choice = tk.StringVar(), tk.StringVar()
        self.model_selector = ttk.Combobox(model_row, textvariable=self.model_choice,
                                          state="readonly", width=27)
        self.model_selector.pack(side="left")
        self.model_selector.bind('<<ComboboxSelected>>', self.update_variants)
        ttk.Label(model_row, text="Bits").pack(side="left", padx=6)
        self.bit_selector = ttk.Combobox(model_row, textvariable=self.bit_choice,
                                        state="readonly", width=35)
        self.bit_selector.pack(side="left")
        self.bit_selector.bind('<<ComboboxSelected>>', self.selection_changed)
        self.browse_button = ttk.Button(model_row, text="Browse", command=self.choose_model_file)
        self.browse_button.pack(side="left", padx=6)
        self.load_model_button = ttk.Button(model_row, text="Load", command=self.load_selected_model)
        self.load_model_button.pack(side="left")
        self.qwen_status = tk.StringVar(value="Qwen starting..." if start_qwen else "Qwen disabled")
        ttk.Label(command_frame, textvariable=self.qwen_status, style="Muted.TLabel").pack(anchor="w", pady=(0, 5))
        command_row = ttk.Frame(command_frame)
        command_row.pack(fill="x")
        ttk.Label(command_row, text="Local AI command").pack(side="left", padx=(0, 10))
        self.command = tk.StringVar()
        self.command_entry = ttk.Entry(command_row, textvariable=self.command, font=("Segoe UI", 11))
        self.command_entry.pack(side="left", fill="x", expand=True)
        self.command_entry.bind("<Return>", lambda event: self.send_qwen())
        self.send_button = ttk.Button(command_row, text="Send to local AI", style="Accent.TButton", command=self.send_qwen, state="disabled")
        self.send_button.pack(side="left", padx=(10, 5))
        self.stop_button = ttk.Button(command_row, text="Stop", command=self.stop_qwen, state="disabled")
        self.stop_button.pack(side="left")
        log_frame = ttk.Frame(root, padding=(20, 6, 20, 10))
        log_frame.grid(row=4, column=0, sticky="ew")
        log_body = ttk.Frame(log_frame)
        log_body.pack(fill="x")
        self.log_widget = tk.Text(log_body, height=4, bg=PANEL, fg=TEXT, font=("Consolas", 10),
                                  relief="flat", state="disabled", wrap="word")
        scrollbar = ttk.Scrollbar(log_body, command=self.log_widget.yview)
        self.log_widget.configure(yscrollcommand=scrollbar.set)
        self.log_widget.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        for tag, color in (("MCP", BLUE), ("QWEN", GREEN), ("USER", BLUE), ("MANUAL", "#d6b5ff"), ("ERROR", ORANGE), ("SUCCESS", GREEN)):
            self.log_widget.tag_configure(tag, foreground=color)
        self.controller = RobotController(root.after, self.render, self.log, before_move_step=self.expire_external,
                                          on_blocked=self.record_block)
        self.controller.command_guard = self.guard_mission
        try:
            self.results, skipped = load_results(self.history_path)
            self.score.set(summary(self.results))
            if skipped:
                self.log("ERROR", f"Skipped {skipped} invalid history rows; file retained.")
        except (OSError, UnicodeError) as error:
            self.log("ERROR", f"Could not read mission history: {error}")
        self.update_progress()
        self.canvas.bind("<Configure>", lambda event: self.render(self.visual_position))
        self.canvas.bind("<Button-1>", self.click_cell)
        self.canvas.bind("<Shift-Button-1>", lambda event: self.click_cell(event, target=True))
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.log("SYSTEM", "Numbered tiles prepare robot missions. Press Send to start the local AI.")
        self.mcp = create_server(self.bridge)
        self.qwen = QwenAgent(self.mcp, lambda kind, text, events=self.qwen_events: events.put((kind, text)))
        self.server = GameHTTPServer(uvicorn.Config(
            game_http_app(self.mcp, self.external_bridge),
            host="127.0.0.1", port=port, log_level="warning", access_log=False, ws="none", use_colors=False))
        self.server_thread = threading.Thread(target=self.serve, name="robot-mcp", daemon=True)
        self.server_thread.start()
        self.refresh_models(start=start_qwen)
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
        self.expire_external()
        self.bridge.drain(self.controller)
        self.external_bridge.drain(self)
        if self.attempt and "directions" in self.attempt:
            self.advance_route()
        if self.civil_scene is not None and self.qwen_busy and not self.qwen.cancelled.is_set():
            self.civil_bridge.drain(self.civil_scene)
        while not self.server_events.empty():
            self.log("SYSTEM", self.server_events.get_nowait())
        while not self.qwen_events.empty():
            event = self.qwen_events.get_nowait()
            if not self.accept_model_event(event):
                continue
            kind, text = event[:2]
            if self.object_lab and self.object_lab.running:
                self.object_lab.event(kind, text)
                if kind == "answer":
                    continue
            if kind == 'prepared':
                attempt_id, provenance, accepted = text
                active = self.attempt is not None and self.attempt.get('id') == attempt_id
                if active:
                    self.attempt['metadata']['provenance'] = provenance
                accepted.set_result(active)
                continue
            if kind == 'unavailable':
                self.qwen_ready = False
                self.send_button.configure(state='disabled')
                self.run_mission_button.configure(state='disabled')
                self.qwen_status.set(text)
                continue
            if kind == 'catalog':
                self.install_catalog(*text)
                continue
            if kind == 'load_done':
                self.model_loading = False
                if self.pending_ready and not self.qwen.cancelled.is_set():
                    self.qwen_events.put(('ready', self.pending_ready, self.model_generation))
                self.pending_ready = None
                self.stop_button.configure(state='disabled')
                continue
            if kind == "ready":
                if self.model_loading:
                    self.pending_ready = text
                    continue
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
                    status = "stopped" if self.qwen.cancelled.is_set() else self.attempt["status"]
                    self.finish_mission(status)
                self.qwen_busy = False
                self.qwen_status.set(text)
                self.send_button.configure(state="normal" if self.qwen_ready else "disabled")
                self.stop_button.configure(state="disabled")
                self.run_mission_button.configure(state="normal" if self.qwen_ready else "disabled")
                self.mission_selector.configure(state="readonly")
                self.language_selector.configure(state="readonly")
                if self.civil_batch:
                    if self.qwen_ready and not self.qwen.cancelled.is_set() and self.civil_batch["left"]:
                        self.start_civil_trial()
                    else:
                        self.civil_batch = None
            elif kind in ("error", "timed_out"):
                if self.attempt:
                    self.attempt["status"] = kind
                    self.attempt["error"] = text
                self.log("ERROR", text)
                self.qwen_status.set("Qwen error - see log")
            elif kind == "timing":
                if self.attempt:
                    key, value = text
                    self.attempt[key] = value
            elif kind == "inference_seconds":
                if self.attempt:
                    self.attempt["inference_seconds"] = self.attempt.get("inference_seconds", 0) + text
            elif kind == "scene_rejection":
                if self.civil_scene is not None:
                    name, arguments = text
                    self.civil_scene.record(name, arguments, False, "Tool schema rejected this request.")
            else:
                if self.attempt and kind == "answer":
                    self.attempt["answer"] = text
                self.log("QWEN", text)
        running = self.server.started and self.server_thread.is_alive()
        if running and not self.server_reported:
            self.log("SYSTEM", f"MCP server listening at {self.endpoint} (loopback only).")
            self.server_reported = True
        state = "GAME OVER" if self.controller.game_over else "Moving" if self.controller.busy else "Ready"
        if self.qwen_busy and self.attempt:
            elapsed = int(time.monotonic() - self.attempt["started"])
            state = f"Local AI · {elapsed}s"
        selection_busy = self.model_loading or self.qwen_busy or self.controller.busy or bool(self.attempt)
        self.external_button.configure(state="normal" if running and not selection_busy else "disabled")
        for selector in (self.model_selector, self.bit_selector):
            selector.configure(state='disabled' if selection_busy else 'readonly')
        self.browse_button.configure(state='disabled' if selection_busy else 'normal')
        self.load_model_button.configure(state='disabled' if selection_busy or not self.variant_files else 'normal')
        robot = self.selected_mission()["id"] not in CIVIL_BY_ID
        self.history_button.configure(state="disabled" if self.attempt else "normal")
        self.object_button.configure(state="disabled" if selection_busy or self.external_window else "normal")
        self.repeat_button.configure(state="normal" if self.robot_result and not selection_busy
                                      and not self.external_window else "disabled")
        for button in (*self.tiles, self.chat_button, self.build_button, self.use_button, self.next_robot_button):
            button.configure(state="normal" if robot and not selection_busy and not self.external_window else "disabled")
        if not self.qwen_busy:
            self.send_button.configure(text="Send & score" if self.loaded_mission else "Send · free play")
        board_busy = self.qwen_busy or self.controller.busy or self.attempt or (not robot and self.model_loading)
        self.run_mission_button.configure(state="disabled" if board_busy else "normal")
        if not self.attempt and not self.qwen_busy:
            self.language_selector.configure(state="disabled" if self.selected_mission()["id"] == "custom" else "readonly")
        if self.civil_scene is not None:
            runnable = self.qwen_ready and not selection_busy
            for button in (self.series_button, self.retry_button):
                button.configure(state="normal" if runnable else "disabled")
            self.next_button.configure(state="normal" if not selection_busy and
                                       self.civil_mission is not CIVIL_MISSIONS[-1] else "disabled")
        self.status.set(f"{state}   •   MCP {self.port if running else 'offline'}   •   "
                        f"{self.controller.successful_commands} commands")
        self.poll_id = self.root.after(25, self.poll)

    def start_qwen(self):
        try:
            self.qwen.start()
        except Exception as error:
            self.qwen_events.put(("error", f"Qwen startup failed: {error}. Manual controls remain available."))

    def accept_model_event(self, event):
        return len(event) == 2 or event[2] == self.model_generation

    def model_selection_busy(self):
        return (self.closing or self.model_loading or self.qwen_busy or self.controller.busy
                or bool(self.attempt))

    def refresh_models(self, extra=None, start=False):
        if self.model_selection_busy():
            self.log('ERROR', 'Wait for model loading or the current command to finish.')
            return
        self.model_loading = True
        self.model_generation += 1
        generation = self.model_generation
        self.qwen.cancelled.clear()
        self.qwen_ready = False
        self.pending_ready = None
        self.send_button.configure(state='disabled')
        self.run_mission_button.configure(state='disabled')
        self.stop_button.configure(state='normal')
        self.qwen_status.set('Inspecting local model files...')
        known = [m['path'] for m in self.model_catalog]
        agent, events = self.qwen, self.qwen_events
        settings, directory = SETTINGS, MODEL_DIRECTORY
        agent.emit = lambda kind, text: events.put((kind, text, generation))

        def worker():
            try:
                selected = extra
                if selected is None:
                    try:
                        selected = load_selection(settings)
                    except (OSError, ValueError) as error:
                        agent.emit('error', f'Saved model selection unavailable: {error}')
                paths = list(dict.fromkeys([*known, *directory.rglob('*.gguf'),
                                           *([selected] if selected is not None else [])]))
                catalog = []
                for path in paths:
                    if agent.cancelled.is_set():
                        return
                    try:
                        catalog.append(inspect_model(path))
                    except (OSError, ValueError) as error:
                        agent.emit('error', f'Cannot inspect {path.name}: {error}')
                if agent.cancelled.is_set():
                    return
                if selected is None:
                    selected = next((m['path'] for m in catalog if m['path'] == WEIGHTS.resolve()), None)
                agent.emit('catalog', (catalog, selected))
                if start and selected is not None and any(m['path'] == selected for m in catalog):
                    agent.select_model(selected)
                    agent.start()
                    if not agent.cancelled.is_set():
                        try:
                            save_selection(settings, selected)
                        except OSError as error:
                            agent.emit('error', f'Model loaded; selection NOT saved: {error}')
                elif start:
                    agent.emit('error', 'No valid model selected. Browse to an installed GGUF file.')
                else:
                    agent.emit('status', 'Select a model and bit setting, then Load. No model started.')
            except Exception as error:
                agent.emit('error', f'Model load failed: {error}. Manual/MCP controls remain available.')
            finally:
                agent.emit('load_done', None)

        threading.Thread(target=worker, name='model-loader', daemon=True).start()

    def install_catalog(self, catalog, selected):
        self.model_catalog = catalog
        self.model_groups = {}
        for index, info in enumerate(catalog):
            label = f"{info['name']} ({info['architecture']})"
            if not info['named'] or info['architecture'] == 'unknown':
                label += f' [{index + 1}]'
            self.model_groups.setdefault(label, []).append(info)
        self.model_selector.configure(values=list(self.model_groups))
        choice = next((label for label, variants in self.model_groups.items()
                       if any(m['path'] == selected for m in variants)), next(iter(self.model_groups), ''))
        self.model_choice.set(choice)
        self.update_variants(selected=selected)

    def update_variants(self, event=None, selected=None):
        variants = self.model_groups.get(self.model_choice.get(), [])
        self.variant_files = {f"{m['quantization']} | {m['path'].name} [{index + 1}]": m['path']
                              for index, m in enumerate(variants)}
        self.bit_selector.configure(values=list(self.variant_files))
        choice = next((label for label, path in self.variant_files.items() if path == selected),
                      next(iter(self.variant_files), ''))
        self.bit_choice.set(choice)
        self.selection_changed()

    def selection_changed(self, event=None):
        self.robot_memory = {}
        self.qwen_ready = False
        self.comparison.set("Numbered tiles load robot missions. Green marks local AI clears in this language.")
        if not self.model_loading:
            self.qwen_status.set('Selection changed. Click Load to use this model and bit setting.')
        if self.loaded_mission and not self.model_loading:
            self.mission_result.set('Model selection changed. Load the model, then load the mission again.')
            self.loaded_mission = None
        self.send_button.configure(state='disabled')
        self.run_mission_button.configure(state='disabled')

    def choose_model_file(self):
        if self.model_selection_busy():
            return
        path = filedialog.askopenfilename(parent=self.root, title='Select installed model',
                                          filetypes=[('GGUF models', '*.gguf')])
        if path:
            self.refresh_models(extra=Path(path).resolve())

    def load_selected_model(self):
        if self.model_selection_busy():
            self.log('ERROR', 'Wait for the current operation before loading a model.')
            return
        selected = self.variant_files.get(self.bit_choice.get())
        if selected:
            self.loaded_mission = None
            self.mission_result.set('Model selection changed. Load mission again before a scored attempt.')
            self.refresh_models(extra=selected, start=True)

    def selected_mission(self):
        return next(m for m in self.challenges if m["title"] == self.mission_choice.get())

    def retry_robot(self):
        if self.robot_result:
            self.use_prompt(self.robot_result["instruction"])

    def use_prompt(self, instruction=None):
        mission = self.selected_mission()
        if self.model_selection_busy() or mission["id"] in CIVIL_BY_ID:
            return
        self.run_mission()
        self.suggested_command = instruction or mission["prompts"][self.language.get()]
        self.command.set(self.suggested_command)
        self.command_entry.icursor("end")
        self.command_entry.selection_range(0, "end")

    def next_robot_mission(self):
        if self.model_selection_busy():
            return
        current = self.selected_mission()
        index = ROBOT_MISSIONS.index(current) + 1 if current in ROBOT_MISSIONS else 0
        self.choose_robot(ROBOT_MISSIONS[index % len(ROBOT_MISSIONS)])

    def choose_robot(self, mission):
        if self.model_selection_busy():
            return
        self.mission_choice.set(mission["title"])
        self.update_mission_prompt()
        self.use_prompt()

    def update_progress(self):
        language = self.language.get()
        cleared = {r["mission"] for r in self.results if r["language"] == language and r["passed"]
                   and r.get("controller") == "local-model" and r["mission"] != "custom" and r["mission"] not in CIVIL_BY_ID}
        self.progress.set(f"Local AI   /   {language}   •   {len(cleared)} of {len(self.tiles)} cleared")
        for tile, mission in zip(self.tiles, ROBOT_MISSIONS):
            style = "Current." if mission is self.selected_mission() else "Cleared." if mission["id"] in cleared else ""
            tile.configure(style=style + "Tile.TButton")

    def open_object_lab(self):
        if self.model_selection_busy() or self.external_window:
            return
        if self.object_lab is None:
            self.object_lab = ObjectLab(self)
        return self.object_lab

    def open_builder(self):
        if self.model_selection_busy() or self.selected_mission()["id"] in CIVIL_BY_ID:
            return
        return build_test(self.root, self.selected_mission(), self.language.get(), self.install_test)

    def install_test(self, mission):
        if self.model_selection_busy():
            return False
        self.challenges = [*CHALLENGES, mission]
        self.mission_selector.configure(values=[m["title"] for m in self.challenges])
        self.mission_choice.set(mission["title"])
        self.update_mission_prompt()
        self.use_prompt()
        return True

    def open_chatgpt(self):
        if self.model_selection_busy() or self.selected_mission()["id"] in CIVIL_BY_ID:
            return
        mission, language = self.selected_mission(), self.language.get()
        instruction = mission["prompts"][language]
        if self.loaded_mission and self.command.get().strip():
            instruction = self.command.get().strip()
        elif self.robot_result:
            instruction = self.robot_result["instruction"]
        if len(instruction) > 2000:
            self.mission_result.set("Keep commands within 2,000 characters.")
            return
        return chatgpt_dialog(self.root, mission, language, self.difficulty.get(), instruction, self.start_route)

    def start_route(self, mission, language, difficulty, instruction, directions):
        if (self.model_selection_busy() or self.external_window or mission is not self.selected_mission()
                or language != self.language.get() or difficulty != self.difficulty.get()):
            return False
        self.load_challenge(mission, language)
        self.loaded_mission = None
        initial = self.controller.state()
        metadata = attempt_metadata(mission, language, instruction, initial, None, difficulty)
        metadata.update(controller="pasted-route", access_profile="route-text-v1",
                        provenance={"name": "ChatGPT", "identity": "user-declared"})
        self.attempt = {"mission": mission, "language": language, "initial": initial, "metadata": metadata,
                        "started": time.monotonic(), "instruction": instruction, "actions": [],
                        "directions": iter(directions), "answer": "".join(d[0].upper() for d in directions) or "STAY"}
        self.log("USER", f"ChatGPT (pasted) · {instruction} → {self.attempt['answer']}")
        self.mission_result.set("Playing the pasted route… Use Stop to cancel.")
        for widget in (self.mission_selector, self.language_selector, self.run_mission_button, self.send_button):
            widget.configure(state="disabled")
        self.stop_button.configure(state="normal")
        return True

    def advance_route(self):
        previous = self.attempt.get("movement")
        if previous and not previous.done():
            return
        direction = next(self.attempt["directions"], None)
        if not direction or (previous and not previous.result()["success"]):
            self.end_route("completed")
            return
        move = self.attempt["movement"] = Future()
        self.controller.execute("move", {"direction": direction}, move, "PASTED")

    def end_route(self, status):
        if not self.attempt or "directions" not in self.attempt:
            return False
        if self.controller.busy:
            self.controller.cancel_movement("SESSION_ENDED", "Pasted route canceled.")
        self.finish_mission(status)
        self.stop_button.configure(state="disabled")
        self.mission_selector.configure(state="readonly")
        self.language_selector.configure(state="disabled" if self.selected_mission()["id"] == "custom" else "readonly")
        self.send_button.configure(state="normal" if self.qwen_ready else "disabled")
        return True

    def change_difficulty(self, event=None):
        if self.qwen_busy or self.controller.busy or self.attempt:
            self.difficulty.set("Hard" if self.controller.hard_mode else "Normal")
            self.log("ERROR", "Wait for the current command to finish before changing difficulty.")
            return
        self.controller.hard_mode = self.difficulty.get() == "Hard"
        self.comparison.set('Comparison: difficulty changed; complete a scored attempt.')
        self.log("SYSTEM", f"Difficulty: {self.difficulty.get()}. " +
                 ("Wall or obstacle collision ends the game." if self.controller.hard_mode else
                  "Blocked movement stops without ending the game."))

    def update_mission_prompt(self, event=None):
        if self.qwen_busy or self.attempt:
            return
        self.robot_memory = {}
        mission = self.selected_mission()
        civil = mission["id"] in CIVIL_BY_ID
        if self.command.get() == self.suggested_command:
            self.command.set("")
        self.suggested_command = None
        if mission["id"] == "custom":
            self.language.set(next(iter(mission["prompts"])))
        self.language_selector.configure(state="disabled" if mission["id"] == "custom" else "readonly")
        self.update_progress()
        prompt = mission["prompts"][self.language.get()]
        self.mission_prompt.set(prompt if mission["id"] != "custom" or len(prompt) <= 150 else prompt[:147] + "…")
        self.comparison.set('Comparison: challenge/language changed; complete a scored attempt.')
        self.loaded_mission = None
        self.robot_result = None
        if self.civil_scene is not None:
            self.civil_scene = self.civil_mission = None
            self.civil_controls.grid_remove()
            self.robot_controls.grid()
        self.render()
        self.run_mission_button.configure(text="Load plan" if civil else "Load mission",
                                          state="normal")
        self.mission_result.set("Load plan to inspect this challenge." if civil else
                                "Selection changed. Load mission to prepare this challenge; movement waits for Send.")

    def record_block(self, point):
        if self.attempt and self.attempt["actions"]:
            self.attempt["actions"][-1]["blocked_at"] = point

    def guard_mission(self, name, args, source):
        if source != "QWEN" and name not in self.controller.read_only:
            # Detach any in-flight free-play worker from the new board's memory.
            self.robot_memory = {}
        if self.attempt:
            owner = "EXTERNAL" if self.external_active() else "PASTED" if "directions" in self.attempt else "QWEN"
            if source != owner and name not in self.controller.read_only:
                self.log("ERROR", "A scored mission is running; use Stop first.")
                return "A scored mission is running; use Stop first."
            if source == owner:
                self.attempt["actions"].append({"name": name, "arguments": dict(args)})
        elif (self.loaded_mission or self.robot_result) and name not in self.controller.read_only:
            self.loaded_mission = None
            self.robot_result = None
            self.mission_result.set("Board changed: free play. Load mission again for a scored attempt.")
        return None

    def run_mission(self):
        if self.closing or self.qwen_busy or self.controller.busy or self.attempt:
            return
        if self.selected_mission()["id"] in CIVIL_BY_ID and self.model_loading:
            return
        self.load_challenge(self.selected_mission(), self.language.get())
        self.command_entry.focus_set()

    def load_challenge(self, mission, language):
        self.robot_memory = {}
        self.robot_result = None
        if mission["id"] in CIVIL_BY_ID:
            self.civil_mission = mission
            self.civil_scene = CivilScene(mission, self.render, self.log)
            self.loaded_mission = None
            self.robot_controls.grid_remove()
            self.civil_controls.grid(row=0, column=1, sticky="nsw")
            self.mission_result.set("Plan loaded. Use Run ×3 or Run once for a scored attempt.")
            self.comparison.set("History compares the same mission, language, tools and startup mode.")
            self.render()
            return
        if self.civil_scene is not None:
            self.civil_scene = self.civil_mission = None
            self.civil_controls.grid_remove()
            self.robot_controls.grid()
        self.controller.position = mission["start"]
        self.controller.target = mission["target"]
        self.controller.obstacles = set(mission["obstacles"])
        self.controller.trail = [mission["start"]]
        self.controller.game_over, self.controller.failure_reason = False, ""
        self.visual_position = None
        self.target_x.set(str(mission["target"][0]))
        self.target_y.set(str(mission["target"][1]))
        self.loaded_mission = (mission, language)
        self.comparison.set("Scoring uses this mission’s rules. Create your own test for a different route.")
        self.mission_result.set(f"Ready to score   •   {mission['title']} / {language}   •   Enter your command or use the prompt, then Send.")
        self.render()

    def external_active(self):
        return self.attempt is not None and "credential" in self.attempt

    def prepare_external(self):
        if self.model_selection_busy() or not self.server.started:
            return False
        mission, language = self.selected_mission(), self.language.get()
        self.external_prepared = mission, language
        self.load_challenge(mission, language)
        self.loaded_mission = None
        self.mission_result.set("External challenge prepared. Start the session before sending the prompt.")
        return True

    def start_external(self, label):
        if (self.external_prepared is None or self.model_selection_busy() or not self.server.started
                or self.external_prepared != (self.selected_mission(), self.language.get())):
            return False
        label = label.strip() or "Unknown model"
        if len(label) > 120:
            return False
        mission, language = self.external_prepared
        self.external_prepared = None
        self.load_challenge(mission, language)
        self.loaded_mission = None
        civil = mission["id"] in CIVIL_BY_ID
        initial = self.civil_scene.state() if civil else self.controller.state()
        instruction = mission["prompts"][language]
        metadata = attempt_metadata(mission, language, instruction, initial, None,
                                    "Normal" if civil else initial["difficulty"])
        metadata.update(controller="external-mcp", orchestration="manual",
                        provenance={"name": label, "identity": "user-declared", "backend": "unknown",
                                    "sha256": "unknown", "quantization": "unknown", "settings": "unknown",
                                    "access_profile": metadata["access_profile"]})
        started = time.monotonic()
        record_id = uuid4().hex
        self.attempt = {"record_id": record_id, "batch_id": record_id, "trial": 1, "trials": 1,
                        "mission": mission, "language": language, "initial": initial, "instruction": instruction,
                        "actions": [], "metadata": metadata, "started": started,
                        "deadline": started + EXTERNAL_TIMEOUT, "kind": "civil" if civil else "robot",
                        "credential": ATTEMPT_BEARER_PREFIX + token_urlsafe(32)}
        for widget in (self.mission_selector, self.language_selector, self.run_mission_button, self.send_button):
            widget.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.mission_result.set(f"External MCP running / {language}. Finish after the client replies.")
        return True

    def external_connection(self):
        return ("http://127.0.0.1:" + str(self.port) + CHALLENGE_PATHS[self.attempt["kind"]],
                self.attempt["credential"])

    def expire_external(self):
        if self.external_active() and time.monotonic() >= self.attempt["deadline"]:
            self.end_external("timed_out")

    def execute(self, name, args, future, source):
        # Check again on the Tk thread, where the board is changed.
        self.expire_external()
        if (not self.external_active() or not isinstance(source, tuple)
                or self.attempt["kind"] != source[0]
                or not compare_digest(self.attempt["credential"].encode("ascii"), source[1].encode("utf-8"))):
            resolve(future, {"success": False, "error_code": "INVALID_SESSION",
                             "message": "Start a scored session in the game and use its current credential."})
            return
        if name == "rejected_tool":
            if self.attempt["kind"] == "civil":
                self.civil_scene.record(name, {}, False, "Tool schema rejected this request.")
            else:
                self.attempt["actions"].append({"name": name, "arguments": {}})
            resolve(future, {"success": True})
        else:
            board = self.civil_scene if self.attempt["kind"] == "civil" else self.controller
            board.execute(name, args, future, "EXTERNAL")

    def end_external(self, status, answer=""):
        if not self.external_active():
            return False
        if status == "completed":
            if time.monotonic() >= self.attempt["deadline"]:
                self.end_external("timed_out")
                return False
            if self.controller.busy or len(answer) > 8000:
                return False
        elif self.controller.busy:
            self.controller.cancel_movement("SESSION_ENDED", "Scored session ended during movement.")
            self.render()
        self.attempt["answer"] = answer.strip()
        self.finish_mission(status)
        self.dismiss_external_panel()
        self.stop_button.configure(state="disabled")
        for selector in (self.mission_selector, self.language_selector):
            selector.configure(state="readonly")
        self.send_button.configure(state="normal" if self.qwen_ready else "disabled")
        self.run_mission_button.configure(state="normal" if self.qwen_ready or self.civil_scene else "disabled")
        return True

    def dismiss_external_panel(self):
        self.external_prepared = None
        if self.external_window is not None:
            self.external_window.destroy()
            self.external_window = None

    def open_external_panel(self):
        if self.external_window is not None:
            self.external_window.lift()
            return
        if not self.prepare_external():
            return
        window = self.external_window = tk.Toplevel(self.root)
        window.title("Scored External MCP")
        window.transient(self.root)
        body = ttk.Frame(window, padding=16)
        body.pack(fill="both", expand=True)
        mission, language = self.external_prepared
        ttk.Label(body, text=f"{mission['title']} / {language}").pack(anchor="w")

        def field(label, value="", readonly=False):
            ttk.Label(body, text=label).pack(anchor="w", pady=(8, 2))
            entry = ttk.Entry(body, width=75)
            entry.insert(0, value)
            if readonly:
                entry.configure(state="readonly")
            entry.pack(fill="x")
            return entry

        model = field("Model label (user-declared)")
        notice = tk.StringVar(master=window)

        def start():
            if not self.start_external(model.get()):
                notice.set("Check the challenge selection, model label (120 characters), and game status.")
                return
            model.configure(state="readonly")
            start_button.destroy()
            url, credential = self.external_connection()
            field("Streamable HTTP URL", url, readonly=True)
            field("Authorization header value (private, valid for this attempt)", credential, readonly=True)
            field("Prompt to send to the client", mission["prompts"][language], readonly=True)
            ttk.Label(body, text=f"Session expires after {EXTERNAL_TIMEOUT // 60} minutes.").pack(anchor="w", pady=(6, 2))
            ttk.Label(body, text="Paste the client's answer for replay or human review (optional).").pack(anchor="w")
            answer = tk.Text(body, width=65, height=4, wrap="word")
            answer.pack(fill="x", pady=(2, 6))

            def finish():
                if not self.end_external("completed", answer.get("1.0", "end-1c")) and self.external_active():
                    notice.set("Wait for movement to finish and keep the answer within 8,000 characters.")

            ttk.Button(body, text="Finish & score", command=finish).pack(side="left")
            ttk.Button(body, text="Stop", command=close_panel).pack(side="left", padx=6)

        def close_panel():
            if not self.end_external("stopped"):
                self.dismiss_external_panel()
                self.mission_result.set("External preparation canceled.")

        ttk.Label(body, textvariable=notice, wraplength=470).pack(anchor="w", pady=(4, 4))
        start_button = ttk.Button(body, text="Start session", command=start)
        start_button.pack(anchor="w")
        window.protocol("WM_DELETE_WINDOW", close_panel)
        model.focus_set()

    def finish_mission(self, status):
        attempt, self.attempt = self.attempt, None
        if attempt is None:
            return
        mission = attempt["mission"]
        if mission["id"] in CIVIL_BY_ID:
            self.finish_civil_trial(attempt, status)
            return
        passed, reason = evaluate(mission, self.controller.trail, attempt["actions"], status)
        if self.controller.game_over:
            passed, reason = False, "Game over: " + self.controller.failure_reason
        seconds = round(time.monotonic() - attempt["started"], 3)
        result = {"timestamp": datetime.now().astimezone().isoformat(),
                  "mission": mission["id"], "language": attempt["language"],
                  "model": (attempt["metadata"]["provenance"]["name"] if "credential" in attempt or "directions" in attempt
                            else self.qwen.model), "instruction": attempt["instruction"],
                  "difficulty": "Hard" if self.controller.hard_mode else "Normal",
                  "status": status, "passed": passed, "reason": reason, "seconds": seconds,
                  "actions": attempt["actions"], "trail": list(self.controller.trail),
                  "final": self.controller.state(), "answer": attempt.get("answer", ""),
                  "error": attempt.get("error", ""), **attempt.get('metadata', {})}
        result["expected_path"] = mission.get("path")
        if "initial" in attempt:
            result["initial"] = attempt["initial"]
        self.results.append(result)
        verdict = "PASS" if passed else "FAIL" if status == "completed" else status.upper()
        controller = "External MCP" if "credential" in attempt else "ChatGPT (pasted)" if "directions" in attempt else "Local AI"
        timing = "" if "directions" in attempt else f"  •  {seconds:.1f}s"
        label = f"{verdict}  •  {controller} / {attempt['language']}{timing}  •  {reason}"
        self.mission_result.set(label)
        self.score.set(summary(self.results))
        if hasattr(self, 'comparison'):
            self.robot_result = result
            self.update_progress()
            if result["error"]:
                self.comparison.set(str(result["error"])[:125])
            elif controller == "Local AI":
                self.comparison.set(comparison_summary(self.results, result))
            else:
                self.comparison.set("Unverified model. Open Robot scorecard to compare routes for this instruction.")
            self.render()
        self.log("SUCCESS" if passed else "ERROR", label)
        try:
            save_result(self.history_path, result)
        except OSError as error:
            self.mission_result.set(label + " (history NOT saved)")
            self.log("ERROR", f"Could not save mission result: {error}")

    def send_qwen(self):
        if self.model_selection_busy() or not self.qwen_ready:
            return "break"
        if self.controller.game_over and self.civil_scene is None:
            self.log("ERROR", "Game over. Reset or load a mission before sending another command.")
            return "break"
        prompt = self.command.get().strip()
        if not prompt:
            return "break"
        if len(prompt) > 2000:
            self.log("ERROR", "Keep commands under 2000 characters.")
            return "break"
        if self.civil_scene is not None:
            self.civil_scene.actions.clear()
            self.mission_result.set("Free play. Edits appear on the plan without a benchmark score.")
        if self.loaded_mission:
            mission, language = self.loaded_mission
            self.loaded_mission = None
            self.attempt_sequence += 1
            initial = self.controller.state()
            self.attempt = {"id": self.attempt_sequence, "mission": mission, "language": language, "actions": [],
                            "status": "completed", "started": time.monotonic(),
                            "instruction": prompt, "initial": initial,
                            "metadata": attempt_metadata(mission, language, prompt, initial, None, initial["difficulty"])}
            self.mission_result.set(f"Running {mission['title']} / {language}...")
        self.begin_qwen(prompt)
        return "break"

    def run_civil_trials(self, repeats):
        if (self.civil_scene is None or not self.qwen_ready or self.model_selection_busy()
                or self.civil_mission is not self.selected_mission()):
            return
        self.civil_batch = {"id": uuid4().hex, "total": repeats, "left": repeats, "language": self.language.get()}
        self.start_civil_trial()

    def start_civil_trial(self):
        batch, mission = self.civil_batch, self.civil_mission
        language = batch["language"]
        instruction = mission["prompts"][language]
        self.civil_scene = CivilScene(mission, self.render, self.log)
        self.attempt_sequence += 1
        trial = batch["total"] - batch["left"] + 1
        batch["left"] -= 1
        initial = self.civil_scene.state()
        self.attempt = {"id": self.attempt_sequence, "record_id": uuid4().hex, "batch_id": batch["id"],
                        "trial": trial, "trials": batch["total"], "mission": mission, "language": language,
                        "initial": initial, "instruction": instruction, "actions": [], "status": "completed",
                        "started": time.monotonic(),
                        "metadata": attempt_metadata(mission, language, instruction, initial, None, "Normal")}
        self.mission_result.set(f"Running trial {trial} of {batch['total']} / {language}…")
        self.render()
        self.begin_qwen(instruction)

    def finish_civil_trial(self, attempt, status):
        mission = attempt["mission"]
        scene = self.civil_scene
        final = scene.state()
        score = evaluate_civil(mission, final, scene.actions, status)
        answer = attempt.get("answer", "")
        if score["response"] == "pending" and not answer.strip():
            score.update(response="ineligible", reason="No model answer to review.")
        result = {**attempt["metadata"], **score, "status": status, "mission": mission["id"],
                  "id": attempt["record_id"], "batch_id": attempt["batch_id"], "trial": attempt["trial"],
                  "trials": attempt["trials"], "timestamp": datetime.now().astimezone().isoformat(),
                  "language": attempt["language"], "instruction": attempt["instruction"],
                  "seconds": round(time.monotonic() - attempt["started"], 3), "answer": answer,
                  "error": attempt.get("error", ""), "start_mode": attempt.get("start_mode", "unknown"),
                  "prepare_seconds": attempt.get("prepare_seconds"),
                  "inference_seconds": round(attempt["inference_seconds"], 6) if "inference_seconds" in attempt else None,
                  "initial": attempt["initial"], "final": final, "actions": scene.actions.copy()}
        self.results.append(result)
        verdict = ("Gold" if result["passed"] else "Review pending" if result["response"] == "pending"
                   else "Fail" if status == "completed" else status.replace("_", " ").title())
        label = f"{verdict} • trial {result['trial']}/{result['trials']} • {result['seconds']:.1f}s • {result['reason']}"
        self.mission_result.set(label)
        self.log("SUCCESS" if result["passed"] else "SYSTEM", label)
        try:
            save_result(self.history_path, result)
        except OSError:
            result["history_saved"] = False
            self.log("ERROR", "History could not be saved. This result is available until you close the game.")
            self.mission_result.set(label + " (history not saved)")

    def next_civil_mission(self):
        if self.civil_mission not in CIVIL_MISSIONS or self.model_selection_busy():
            return
        index = CIVIL_MISSIONS.index(self.civil_mission) + 1
        if index < len(CIVIL_MISSIONS):
            self.mission_choice.set(CIVIL_MISSIONS[index]["title"])
            self.update_mission_prompt()
            self.run_mission()

    def open_civil_history(self):
        if self.civil_history_window is not None and self.civil_history_window.winfo_exists():
            self.civil_history_window.destroy()
        self.civil_history_window = show_history(self.root, self.results, self.history_path)

    def begin_qwen(self, prompt):
        self.qwen.cancelled.clear()
        self.qwen_busy = True
        self.log("USER", prompt)
        if self.civil_batch is None:
            self.command.set("")
        self.qwen_status.set("Qwen thinking / executing...")
        self.send_button.configure(state="disabled")
        self.run_mission_button.configure(state="disabled")
        self.mission_selector.configure(state="disabled")
        self.language_selector.configure(state="disabled")
        self.stop_button.configure(state="normal")
        attempt_id = self.attempt['id'] if self.attempt else None
        arguments = (prompt, attempt_id)
        if self.civil_scene is not None:
            arguments += (self.civil_server,)
        options = {"memory": self.robot_memory} if self.civil_scene is None and not self.attempt else {}
        threading.Thread(target=self.qwen.execute, args=arguments, kwargs=options,
                         name="qwen-command", daemon=True).start()
        return "break"

    def run_qwen(self, prompt):
        self.qwen.execute(prompt, self.attempt['id'] if self.attempt else None)

    def stop_qwen(self):
        if self.end_route("stopped") or self.end_external("stopped"):
            return
        self.qwen.cancelled.set()
        self.robot_memory = {}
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
        margin = 0 if self.civil_scene is not None else 104
        cell = min((max(w, 200) - 54 - margin) / 10, (max(h, 180) - 42) / 8)
        return max(margin + 20, (w - 10 * cell) / 2 + 10), (h - 8 * cell) / 2 + 8, cell

    def click_cell(self, event, target=False):
        if self.civil_scene is not None:
            return "break"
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
        if self.civil_scene is not None:
            draw_plan(c, left, top, cell, self.civil_scene.features)
            self.civil_plan_label.set("1 cell = 1 m · North ↑\nEastbound road → · Left = north\n\nBC  Box culvert\nM   Survey marker\nGold outline: drainage crossing")
            return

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
        if self.robot_result and self.robot_result.get("expected_path") and not self.robot_result["passed"]:
            expected = self.robot_result["expected_path"]
            if len(expected) > 1:
                c.create_line(*(v for p in expected for v in center(p)), fill=GREEN,
                              width=6, dash=(5, 5), tags="expected")
        if len(r.trail) > 1:
            coords = [v for point in r.trail for v in center(point)]
            c.create_line(*coords, fill=BLUE, width=3)
            for point in r.trail[1:-1]:
                x, y = center(point)
                c.create_oval(x-3, y-3, x+3, y+3, fill=BLUE, outline="")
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
        self.position_label.set(f"Robot {r.position}    Target {r.target}")
        if self.robot_result:
            result = self.robot_result
            verdict = ("PASS" if result["passed"] else "FAIL") if result["status"] == "completed" else result["status"].upper()
            color = GREEN if result["passed"] else ORANGE
            c.create_text(14, 12, anchor="nw", text=verdict, fill=color,
                          font=("Segoe UI", 14, "bold"), tags="verdict")
            steps = len(r.trail) - 1
            c.create_text(14, 42, anchor="nw", text=f"{steps} step" if steps == 1 else f"{steps} steps",
                          fill=TEXT, font=("Segoe UI", 10))
            if c.find_withtag("expected"):
                c.create_text(14, 68, anchor="nw", text="– – Expected", fill=GREEN)
                c.create_text(14, 88, anchor="nw", text="━━ Actual", fill=BLUE)
        if r.game_over or (r.position == r.target and not r.busy and not self.attempt and not self.robot_result):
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
        if self.attempt and not self.end_route("closed") and not self.end_external("closed"):
            self.finish_mission("closed")
        self.controller.close()
        self.bridge.close()
        self.civil_bridge.close()
        self.external_bridge.close()
        self.server.stop_requested.set()
        self.shutdown_thread = threading.Thread(target=self.qwen.close, name='model-shutdown', daemon=True)
        self.shutdown_thread.start()
        self.root.destroy()


def main():
    parser = argparse.ArgumentParser(description="AI Robot Control desktop simulation")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-qwen", action="store_true", help="Run manual/MCP controls without starting the local model")
    parser.add_argument("--objects", action="store_true", help="Open only 3D Object Lab without robot or MCP")
    args = parser.parse_args()
    if args.objects:
        root = tk.Tk()
        configure_style(root)
        studio = Studio(root, use_model=not args.no_qwen)
        try:
            root.mainloop()
        finally:
            studio.qwen.close()
        return
    if not 1024 <= args.port <= 65535:
        parser.error("Port must be between 1024 and 65535.")
    history_error = None
    try:
        import_legacy_history(HISTORY, LEGACY_HISTORY)
    except OSError as error:
        history_error = error
    root = tk.Tk()
    app = RobotApp(root, args.port, start_qwen=not args.no_qwen)
    if history_error is not None:
        app.log("ERROR", f"Could not import legacy history: {history_error}")
    try:
        root.mainloop()
    finally:
        app.qwen.close()
        app.server.stop_requested.set()
        app.server_thread.join(timeout=3)


if __name__ == "__main__":
    main()
