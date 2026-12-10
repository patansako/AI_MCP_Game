"""Exercise all bilingual missions through the real Tk UI and local model."""

import json
from pathlib import Path
import socket
import sys
import time
import tkinter as tk

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "AI_Robot_Control"))
import app as game
from missions import MISSIONS


def main():
    # Keep validation attempts separate from the user's scoreboard.
    game.HISTORY = Path(__file__).with_name("mission-live-results.jsonl")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    root = tk.Tk()
    app = game.RobotApp(root, port)
    jobs = [(mission, language) for mission in MISSIONS for language in ("EN", "JP")]
    index, count = 0, len(app.results)
    started = time.monotonic()
    failures = []

    def tick():
        nonlocal index, count, started
        if time.monotonic() - started > 240:
            failures.append("Startup/attempt exceeded 240 seconds")
            print(failures[-1], flush=True)
            app.close()
            return
        if app.qwen_ready and not app.qwen_busy:
            if len(app.results) > count:
                result = app.results[-1]
                print(json.dumps({k: result[k] for k in
                    ("mission", "language", "status", "passed", "seconds", "reason", "model")}), flush=True)
                if result["status"] != "completed":
                    failures.append(result.get("error") or result["status"])
                count = len(app.results)
            if index == len(jobs):
                try:
                    from PIL import ImageGrab
                    root.update_idletasks()
                    ImageGrab.grab(window=int(root.frame(), 16)).save(
                        Path(__file__).with_name("bilingual-missions.png"))
                except Exception as error:
                    print(f"Screenshot unavailable: {error}", flush=True)
                print("Completed all 10 EN/JP attempts.", flush=True)
                app.close()
                return
            mission, language = jobs[index]
            app.mission_choice.set(mission["title"])
            app.language.set(language)
            app.update_mission_prompt()
            app.run_mission_button.invoke()
            app.command.set(mission["prompts"][language])
            app.send_button.invoke()
            index += 1
            started = time.monotonic()
        root.after(50, tick)

    root.after(50, tick)
    root.mainloop()
    app.server_thread.join(timeout=3)
    # A model failing a task is a measured result, not a harness failure.
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
