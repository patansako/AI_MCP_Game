import gc
from pathlib import Path
import socket
import tempfile
import time
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch

from app import RobotApp
from campaign_ui import show_robot_history
from missions import (ADVANCED, MISSIONS, attempt_metadata, comparison_key, custom_mission,
                      evaluate, load_results, parse_route, plan_prompt, route_text)


class RouteTests(unittest.TestCase):
    def test_exact_routes_can_stop_short_and_wrong_stops_are_explained(self):
        for mission in ADVANCED:
            with self.subTest(mission=mission["id"]):
                self.assertEqual(set(mission["prompts"]), {"EN", "JP"})
                path = mission["path"]
                self.assertNotEqual(path[-1], mission["target"])
                self.assertTrue(evaluate(mission, path, [])[0])
                self.assertIn("got stop", evaluate(mission, path[:-1], [])[1])
                self.assertIn("expected stop", evaluate(mission, path + [path[-2]], [])[1])
        self.assertIn("Step 1", evaluate(ADVANCED[1], [(2, 5), (3, 5)], [])[1])

    def test_custom_route_is_private_and_part_of_the_task_identity(self):
        first = custom_mission(MISSIONS[0], "EN", "Take the turn", "UR")
        other = custom_mission(MISSIONS[0], "EN", "Take the turn", "RU")
        self.assertEqual(plan_prompt(first, "Take the turn", "Hard"), plan_prompt(other, "Take the turn", "Hard"))
        self.assertNotEqual(attempt_metadata(first, "EN", "Take the turn", {}, None, "Hard")["scene_id"],
                            attempt_metadata(other, "EN", "Take the turn", {}, None, "Hard")["scene_id"])
        self.assertEqual(route_text(first["path"]), "↑ →")
        self.assertFalse(evaluate(first, other["path"], [])[0])
        self.assertFalse(evaluate(first, first["path"], [{"name": "reset"}])[0])

    def test_route_input_is_bounded_and_never_executes_free_text(self):
        self.assertEqual(parse_route(" r  U\nl d "), ["right", "up", "left", "down"])
        for bad in ("", "R" * 81, "R2", "RIGHT", "R; reset", "STAY U"):
            with self.assertRaises(ValueError):
                parse_route(bad)
        for bad in ("R", "LLL"):
            with self.assertRaises(ValueError):
                custom_mission(MISSIONS[2], "EN", "Try", bad)
        with self.assertRaises(ValueError):
            custom_mission(MISSIONS[0], "EN", "  ", "U")

    def test_stay_rejects_move_attempts_even_without_displacement(self):
        mission = custom_mission(MISSIONS[0], "EN", "Stay still", "STAY")
        self.assertTrue(evaluate(mission, mission["path"], [{"name": "get_state"}])[0])
        self.assertFalse(evaluate(mission, mission["path"], [{"name": "move_to"}])[0])
        self.assertFalse(evaluate(mission, mission["path"], [], "error")[0])


class RobotRoundDesktopTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.root = tk.Tk()
        with patch("app.MODEL_DIRECTORY", folder), patch("app.HISTORY", folder / "history.jsonl"), patch(
                "app.SETTINGS", folder / "selection.json"):
            self.app = RobotApp(self.root, port, start_qwen=False)
        self.addCleanup(self.shutdown)
        self.wait(lambda: not self.app.model_loading)

    def shutdown(self):
        self.app.close()
        self.app.server_thread.join(3)
        self.app.shutdown_thread.join(3)
        gc.collect()

    def wait(self, condition):
        deadline = time.monotonic() + 8
        while not condition():
            self.assertLess(time.monotonic(), deadline)
            self.root.update()
            time.sleep(.01)
        self.root.update()

    def play(self, route):
        app = self.app
        mission = app.selected_mission()
        self.assertTrue(app.start_route(mission, app.language.get(), app.difficulty.get(),
                                        mission["prompts"][app.language.get()], parse_route(route)))

    def test_repeat_in_free_play_is_exact_and_reset_clears_it(self):
        app = self.app
        app.qwen_ready = True
        app.controller.obstacles.clear()
        move = {"role": "assistant", "tool_calls": [{"id": "a", "function": {
            "name": "move", "arguments": '{"direction":"right","steps":2}'}}]}
        done = {"role": "assistant", "content": "Moved."}
        replies = [{"choices": [{"finish_reason": "stop", "message": m}]} for m in (move, done, done)]

        def send(text):
            app.command.set(text)
            app.send_qwen()
            self.wait(lambda: not app.qwen_busy)

        with patch.object(app.qwen, "start"), patch("local_qwen.predict", side_effect=replies) as predict:
            send("Go right twice")
            self.assertEqual(app.controller.position, (4, 5))
            send("now again same move")
            self.assertEqual(app.controller.position, (6, 5))
            send("もう一度")
            self.assertEqual(app.controller.position, (8, 5))
            self.assertEqual(predict.call_count, 2)
            send("Which way was that?")
            self.assertEqual(predict.call_args.args[1][1]["content"], "Go right twice")
            app.manual("reset")
            self.assertFalse(app.robot_memory)
            send("repeat that")
            self.assertEqual(app.controller.position, (2, 5))
            self.assertEqual(predict.call_count, 3)

    def test_tiles_paste_and_scorecard_without_a_local_model(self):
        app = self.app
        app.tiles[5].invoke()
        self.assertEqual(app.command.get(), ADVANCED[0]["prompts"]["EN"])
        self.assertIsNone(app.attempt)
        self.assertFalse(app.qwen_busy)
        app.command.set("Only two steps east.")
        dialog = app.open_chatgpt()
        children = dialog.winfo_children()[0].winfo_children()
        self.assertIn(app.command.get(), next(c for c in children if isinstance(c, tk.Text)).get("1.0", "end"))
        reply = next(c for c in children if isinstance(c, ttk.Entry))
        run = next(c for c in children if isinstance(c, ttk.Button) and c["text"] == "Run & score")
        reply.insert(0, "reset")
        run.invoke()
        self.assertIsNone(app.attempt)
        reply.delete(0, "end")
        reply.insert(0, "RR")
        run.invoke()
        self.assertEqual(app.manual("reset").result()["error_code"], "MISSION_ACTIVE")
        self.wait(lambda: not app.attempt)
        result = load_results(app.history_path)[0][-1]
        self.assertTrue(result["passed"])
        self.assertEqual(result["controller"], "pasted-route")
        self.assertIsNone(comparison_key(result))
        self.assertEqual(result["instruction"], "Only two steps east.")
        self.assertIn("0 of 9", app.progress.get())
        self.assertFalse(app.canvas.find_withtag("goal"))
        self.assertTrue(app.canvas.find_withtag("verdict"))
        self.play("R")
        self.wait(lambda: not app.attempt)
        self.assertTrue(app.canvas.find_withtag("expected"))
        history = show_robot_history(self.root, app.results)
        widgets = history.winfo_children()[0].winfo_children()
        table = next(c for c in widgets if isinstance(c, ttk.Treeview))
        self.assertEqual(len(table.get_children()), 2)
        next(c for c in widgets if isinstance(c, ttk.Checkbutton)).invoke()
        self.assertEqual(len(table.get_children()), 1)

    def test_stop_during_animation_does_not_leak_moves_to_next_round(self):
        app = self.app
        self.play("RRRRR")
        self.wait(lambda: app.controller.position == (3, 5) and app.controller.busy)
        app.stop_button.invoke()
        self.assertEqual(app.results[-1]["status"], "stopped")
        self.assertFalse(app.controller.busy)
        self.play("RR")
        self.wait(lambda: not app.attempt)
        self.assertTrue(app.results[-1]["passed"])
        self.assertEqual(app.controller.trail, MISSIONS[0]["path"])

    def test_retry_uses_identical_instruction_and_hides_custom_answer_from_local_ai(self):
        app = self.app
        prompt = "右に1マスだけ進んで止まってください。"
        app.install_test(custom_mission(MISSIONS[0], "JP", prompt, "R"))
        self.play("RR")
        self.wait(lambda: not app.attempt)
        self.assertFalse(app.results[-1]["passed"])
        app.repeat_button.invoke()
        self.assertIsNone(app.attempt)
        self.assertEqual(app.controller.position, (2, 5))
        self.assertEqual(app.command.get(), prompt)
        sent = []

        def predict(model, messages, tools):
            sent.append(messages[1]["content"])
            self.assertNotIn("expected_path", str(messages))
            message = {"role": "assistant", "content": "Done"}
            if len(sent) == 1:
                message["tool_calls"] = [{"id": "turn", "type": "function", "function": {
                    "name": "move", "arguments": '{"direction":"right"}'}}]
            return {"choices": [{"message": message, "finish_reason": "stop"}]}

        with patch.object(app.qwen, "start"), patch("local_qwen.predict", side_effect=predict):
            app.qwen_ready = True
            app.send_qwen()
            self.wait(lambda: not app.qwen_busy)
        self.assertEqual(sent, [prompt, prompt])
        pasted, local = app.results
        self.assertTrue(local["passed"])
        self.assertEqual(local["controller"], "local-model")
        for field in ("scene_id", "prompt_id", "language", "difficulty"):
            self.assertEqual(pasted[field], local[field])

    def test_custom_builder_and_blocked_overrun(self):
        app = self.app
        app.choose_robot(ADVANCED[3])
        dialog = app.open_builder()
        widgets = dialog.winfo_children()[0].winfo_children()
        command, route = [c for c in widgets if isinstance(c, ttk.Entry)]
        command.insert(0, "Stop just before the wall.")
        route.insert(0, "RR")
        next(c for c in widgets if isinstance(c, ttk.Button) and c["text"] == "Load my test").invoke()
        self.assertEqual(app.selected_mission()["id"], "custom")
        self.assertEqual(app.command.get(), "Stop just before the wall.")
        self.play("RRR")
        self.wait(lambda: not app.attempt)
        row = load_results(app.history_path)[0][-1]
        self.assertEqual(row["trail"], row["expected_path"])
        self.assertFalse(row["passed"])
        self.assertIn("blocked", row["reason"])
        self.assertEqual(row["actions"][-1]["blocked_at"], [5, 5])
        self.assertFalse(app.canvas.find_withtag("goal"))
        app.next_robot_mission()
        self.assertEqual(app.selected_mission(), MISSIONS[0])
        self.assertEqual(str(app.language_selector["state"]), "readonly")
