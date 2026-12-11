import gc
import json
import socket
import tempfile
import threading
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from app import RobotApp
from civil import CIVIL_BY_ID
from missions import load_results
from model_settings import INFERENCE_SETTINGS


class CivilDesktopTests(unittest.TestCase):
    def tearDown(self):
        gc.collect()

    def test_three_fixed_prompts_reset_scene_and_send_stays_unscored(self):
        mission = CIVIL_BY_ID["civil_placement"]
        calls = []
        with tempfile.TemporaryDirectory() as folder, socket.socket() as sock:
            path = Path(folder) / "results.jsonl"
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            sock.close()
            root = tk.Tk()
            with patch("app.HISTORY", path), patch("app.MODEL_DIRECTORY", Path(folder)), patch(
                "app.SETTINGS", Path(folder) / "selection.json"
            ):
                app = RobotApp(root, port, start_qwen=False)

            def wait_for(condition):
                deadline = time.monotonic() + 7
                while not condition():
                    self.assertLess(time.monotonic(), deadline)
                    root.update()
                    time.sleep(.01)

            def prediction(model, messages, tools):
                self.assertEqual({tool["function"]["name"] for tool in tools},
                                 {"get_scene", "place_feature", "move_feature"})
                instruction = messages[1]["content"]
                if len(messages) == 2:
                    calls.append(instruction)
                message = {"role": "assistant", "content": "完了"}
                if len(messages) == 2 and instruction == mission["prompts"]["JP"]:
                    message["tool_calls"] = [{"id": "p", "type": "function", "function": {
                        "name": "place_feature", "arguments": json.dumps({
                            "kind": "side_ditch", "x": 1, "y": 2, "length_m": 8, "width_m": 1,
                        }),
                    }}]
                return {"choices": [{"message": message, "finish_reason": "stop"}]}

            try:
                wait_for(lambda: not app.model_loading)
                app.qwen_ready = True
                app.mission_choice.set(mission["title"])
                app.language.set("JP")
                app.update_mission_prompt()
                app.run_mission()
                self.assertTrue(app.canvas.find_withtag("civil_feature"))
                self.assertFalse(app.canvas.find_withtag("goal"))
                fixture = {"name": "Fixture", "sha256": "a" * 64, "quantization": "Q4_K_M",
                           "backend": "llama.cpp", "settings": dict(INFERENCE_SETTINGS)}
                with patch.object(app.qwen, "start"), patch.object(app.qwen, "provenance", return_value=fixture), patch(
                    "local_qwen.predict", side_effect=prediction
                ):
                    app.command.set("Do something else.")
                    app.send_qwen()
                    wait_for(lambda: not app.qwen_busy)
                    self.assertEqual(app.results, [])
                    app.run_civil_trials(3)
                    wait_for(lambda: not app.qwen_busy)
                    rows, skipped = load_results(path)
                    self.assertEqual(skipped, 0)
                    self.assertEqual(calls, ["Do something else.", *[mission["prompts"]["JP"]] * 3])
                    self.assertEqual([row["trial"] for row in rows], [1, 2, 3])
                    self.assertTrue(all(row["passed"] and row["language"] == "JP" for row in rows))
                    self.assertEqual(len({row["scene_id"] for row in rows}), 1)
                    self.assertEqual(len({row["batch_id"] for row in rows}), 1)
                    self.assertEqual(len(rows[0]["actions"]), 1)
                    self.assertGreater(rows[0]["inference_seconds"], 0)
                    app.open_civil_history()
                    root.update()
                    self.assertTrue(app.civil_history_window.winfo_ismapped())

                    entered, release = threading.Event(), threading.Event()

                    def delayed_prediction(*args):
                        entered.set()
                        if not release.wait(5):
                            raise TimeoutError("Fixture response was not released")
                        return prediction(*args)

                    with patch("local_qwen.predict", side_effect=delayed_prediction):
                        app.run_civil_trials(3)
                        wait_for(entered.is_set)
                        app.stop_qwen()
                        release.set()
                        wait_for(lambda: not app.qwen_busy)
                    rows, skipped = load_results(path)
                    self.assertEqual(skipped, 0)
                    self.assertEqual(len(rows), 4)
                    self.assertEqual(rows[-1]["status"], "stopped")
                    self.assertEqual(rows[-1]["actions"], [])
                    self.assertIsNone(app.civil_batch)
                    with patch("local_qwen.predict", side_effect=TimeoutError("Fixture timeout")):
                        app.run_civil_trials(1)
                        wait_for(lambda: not app.qwen_busy)
                    rows, skipped = load_results(path)
                    self.assertEqual(skipped, 0)
                    self.assertEqual(rows[-1]["status"], "timed_out")
                    self.assertFalse(rows[-1]["passed"])
                    app.next_civil_mission()
                    self.assertEqual(app.selected_mission()["id"], "civil_dimensions")
            finally:
                app.close()
                app.shutdown_thread.join(timeout=3)
                app.server_thread.join(timeout=3)
