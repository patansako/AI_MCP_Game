"""One real-model test of startup and command submission through the Tk GUI."""

import json
import argparse
from pathlib import Path
import socket
import sys
import time
import tkinter as tk

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "AI_Robot_Control"))
from app import RobotApp
from local_qwen import API


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--simulate-runner-exit", action="store_true")
    parser.add_argument("--language", choices=("EN", "JP"), default="EN")
    args = parser.parse_args()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    root = tk.Tk()
    app = RobotApp(root, port)
    app.controller.obstacles = {(3, 5)}
    app.controller.target = (5, 5)
    app.render()
    started = time.monotonic()
    phase = "startup"
    record = {"scenario": "Automatic model startup, then command-field obstacle detour",
              "backend": "llama.cpp", "api": API, "language": args.language,
              "initial": app.controller.state()}

    def finish(error=None):
        record.update(error=error, passed=error is None and app.controller.position == (5, 5),
                      final=app.controller.state(), status=app.qwen_status.get(),
                      model=app.qwen.model, total_seconds=round(time.monotonic() - started, 3),
                      log=app.log_widget.get("1.0", "end"))
        try:
            from PIL import ImageGrab
            root.update_idletasks()
            ImageGrab.grab(window=int(root.frame(), 16)).save(
                Path(__file__).with_name("command-field.png"))
        except Exception as screenshot_error:
            record["screenshot_error"] = str(screenshot_error)
        Path(__file__).with_name("visible-game-results.json").write_text(
            json.dumps(record, indent=2), encoding="utf-8")
        print(json.dumps({k: v for k, v in record.items() if k not in ("log", "initial", "final")}), flush=True)
        process = app.qwen.process
        app.close()
        record["runner_stopped_on_close"] = process is None or process.poll() is not None
        Path(__file__).with_name("visible-game-results.json").write_text(
            json.dumps(record, indent=2), encoding="utf-8")

    def tick():
        nonlocal phase
        if time.monotonic() - started > 240:
            finish("Startup or command exceeded 240 seconds")
            return
        if phase == "startup" and app.qwen_ready:
            record["startup_seconds"] = round(time.monotonic() - started, 3)
            if args.simulate_runner_exit:
                app.qwen.process.terminate()
                app.qwen.process.wait(timeout=5)
                record["simulated_runner_exit"] = True
            app.command.set("障害物を避けてゴールまで進み、到着を確認してください。" if args.language == "JP"
                            else "Go to the target, avoiding obstacles, and verify arrival.")
            app.send_button.invoke()
            phase = "command"
        elif phase == "command" and not app.qwen_busy:
            finish(None if app.controller.position == (5, 5) else "Robot did not reach target")
            return
        elif "startup failed" in app.log_widget.get("1.0", "end").lower():
            finish("Qwen startup failed")
            return
        root.after(50, tick)

    root.after(50, tick)
    root.mainloop()
    app.server_thread.join(timeout=3)
    return 0 if record.get("passed") else 1


if __name__ == "__main__":
    sys.exit(main())
