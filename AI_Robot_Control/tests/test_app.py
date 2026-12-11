"""Real Tk event loop and loopback HTTP MCP client; no ChatGPT claims."""

import asyncio
import gc
from concurrent.futures import Future
import queue
import socket
import threading
import tkinter as tk
import time
import unittest
from typing import Any
from pathlib import Path
import tempfile
from unittest.mock import Mock, patch

import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app import RobotApp
from app import main
from missions import MISSIONS, load_results


class ShutdownTests(unittest.TestCase):
    def test_finishing_without_active_mission_is_a_no_op(self):
        app = RobotApp.__new__(RobotApp)
        app.attempt = None
        with patch("app.save_result") as save:
            app.finish_mission("stopped")
        save.assert_not_called()

    def test_keyboard_interrupt_stops_owned_model_runner(self):
        root, app = Mock(), Mock()
        root.mainloop.side_effect = KeyboardInterrupt
        with patch("app.tk.Tk", return_value=root), patch("app.RobotApp", return_value=app), patch(
            "sys.argv", ["app.py"]):
            with self.assertRaises(KeyboardInterrupt):
                main()
        app.qwen.close.assert_called_once()
        app.server.stop_requested.set.assert_called_once()
        app.server_thread.join.assert_called_once_with(timeout=3)


class DesktopHTTPTests(unittest.TestCase):
    def tearDown(self):
        # Tk objects from each destroyed window must be collected on its owner thread.
        gc.collect()

    def test_close_during_mcp_startup_runs_graceful_shutdown(self):
        entered, release, stopped = threading.Event(), threading.Event(), threading.Event()
        startup, shutdown = uvicorn.Server.startup, uvicorn.Server.shutdown

        async def delayed_startup(server, sockets=None):
            entered.set()
            if not await asyncio.to_thread(release.wait, 5):
                raise TimeoutError("Test did not release server startup")
            await startup(server, sockets)

        async def tracked_shutdown(server, sockets=None):
            await shutdown(server, sockets)
            stopped.set()

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with tempfile.TemporaryDirectory() as folder, patch("app.HISTORY", Path(folder) / "results.jsonl"), patch(
            "app.MODEL_DIRECTORY", Path(folder)
        ), patch.object(uvicorn.Server, "startup", delayed_startup), patch.object(
            uvicorn.Server, "shutdown", tracked_shutdown
        ):
            root = tk.Tk()
            app = RobotApp(root, port, start_qwen=False)
            try:
                self.assertTrue(entered.wait(3))
                app.close()
            finally:
                release.set()
                app.close()
                app.server_thread.join(timeout=3)
                app.shutdown_thread.join(timeout=3)
            self.assertFalse(app.server_thread.is_alive())
            self.assertTrue(stopped.is_set(), "Uvicorn must shut down its lifespan and listener.")

    def test_hard_mode_collision_overlay_locks_movement_and_mission_load_recovers(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with tempfile.TemporaryDirectory() as folder, patch("app.HISTORY", Path(folder) / "results.jsonl"):
            root = tk.Tk()
            app = RobotApp(root, port, start_qwen=False)
            errors = []

            def verify(movement):
                try:
                    if not movement.done():
                        root.after(10, lambda: verify(movement))
                        return
                    self.assertTrue(movement.result()["game_over"])
                    self.assertEqual(app.controller.position, (5, 5))
                    self.assertTrue(app.canvas.find_withtag("game_over"))
                    self.assertFalse(app.canvas.find_withtag("goal"))
                    self.assertEqual(app.manual("move", direction="up").result()["error_code"], "GAME_OVER")
                    app.qwen_ready = True
                    app.command.set("Move up")
                    app.send_qwen()
                    self.assertFalse(app.qwen_busy)
                    # Switching difficulty must not revive a lost game.
                    app.difficulty.set("Normal")
                    app.change_difficulty()
                    self.assertTrue(app.controller.game_over)
                    app.run_mission_button.configure(state="normal")
                    app.run_mission_button.invoke()
                    self.assertFalse(app.controller.game_over)
                    self.assertFalse(app.canvas.find_withtag("game_over"))
                    self.assertFalse(app.qwen_busy)
                    self.assertEqual(app.controller.position, MISSIONS[0]["start"])
                except BaseException as error:
                    errors.append(error)
                finally:
                    if movement.done():
                        app.close()

            def start():
                try:
                    app.difficulty.set("Hard")
                    app.difficulty_selector.event_generate("<<ComboboxSelected>>")
                    self.assertTrue(app.controller.hard_mode)
                    app.controller.obstacles = {(6, 5)}
                    movement = app.manual("move", direction="right", steps=4)
                    app.difficulty.set("Normal")
                    app.change_difficulty()
                    self.assertEqual(app.difficulty.get(), "Hard")
                    root.after(10, lambda: verify(movement))
                except BaseException as error:
                    errors.append(error)
                    app.close()

            def deadline():
                errors.append(TimeoutError("Hard mode desktop test exceeded 5 seconds"))
                app.close()

            root.after(10, start)
            root.after(5000, deadline)
            root.mainloop()
            app.server_thread.join(timeout=3)
            if errors:
                raise errors[0]

    def test_challenge_and_language_changes_wait_for_explicit_send(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with tempfile.TemporaryDirectory() as folder, patch("app.HISTORY", Path(folder) / "results.jsonl"):
            root = tk.Tk()
            app = RobotApp(root, port, start_qwen=False)
            errors = []

            def verify_idle():
                try:
                    self.assertFalse(app.qwen_busy)
                    self.assertIsNone(app.attempt)
                    self.assertEqual(app.controller.position, MISSIONS[2]["start"])
                    self.assertEqual(app.controller.trail, [MISSIONS[2]["start"]])
                    self.assertEqual(app.results, [])
                    self.assertNotIn("[USER]", app.log_widget.get("1.0", "end"))
                    # A manual board edit must return to unscored free play.
                    app.manual("clear_obstacles")
                    self.assertIsNone(app.loaded_mission)
                except BaseException as error:
                    errors.append(error)
                finally:
                    app.close()

            def change_selection():
                try:
                    app.qwen_ready = True
                    app.run_mission_button.configure(state="normal")
                    app.mission_choice.set(MISSIONS[2]["title"])
                    app.mission_selector.event_generate("<<ComboboxSelected>>")
                    app.run_mission_button.invoke()
                    app.language.set("JP")
                    app.language_selector.event_generate("<<ComboboxSelected>>")
                    self.assertIsNone(app.loaded_mission)
                    self.assertEqual(app.mission_prompt.get(), MISSIONS[2]["prompts"]["JP"])
                    app.run_mission_button.invoke()
                    app.send_qwen()  # Empty Send must also leave the mission waiting.
                    root.after(400, verify_idle)
                except BaseException as error:
                    errors.append(error)
                    app.close()

            with patch("local_qwen.predict") as predict:
                root.after(10, change_selection)
                root.mainloop()
                predict.assert_not_called()
            app.server_thread.join(timeout=3)
            if errors:
                raise errors[0]

    def test_bilingual_missions_reset_score_and_preserve_free_play(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with tempfile.TemporaryDirectory() as folder, patch("app.HISTORY", Path(folder) / "results.jsonl"):
            root = tk.Tk()
            app = RobotApp(root, port, start_qwen=False)
            errors, prompts = [], []
            phase = 0
            responses = []

            def predict(model, messages, tools):
                prompts.append(messages[1]["content"])
                return responses.pop(0)

            def response(name=None, args="{}"):
                message: dict[str, Any] = {"role": "assistant", "content": "Done."}
                if name:
                    message["tool_calls"] = [{"id": "x", "type": "function",
                                              "function": {"name": name, "arguments": args}}]
                return {"choices": [{"message": message, "finish_reason": "stop"}]}

            def tick():
                nonlocal phase
                try:
                    if app.qwen_ready and not app.qwen_busy:
                        if phase < 2:
                            if phase:
                                self.assertTrue(app.results[-1]["passed"])
                            language = ("EN", "JP")[phase]
                            app.language.set(language)
                            app.update_mission_prompt()
                            self.assertEqual(app.mission_prompt.get(), MISSIONS[0]["prompts"][language])
                            app.controller.position = (8, 7)  # Run must restore the fixed start.
                            responses.extend([response("move", '{"direction":"right","steps":2}'), response()])
                            app.run_mission_button.invoke()
                            self.assertEqual(app.controller.position, (2, 5))
                            self.assertFalse(app.qwen_busy)
                            self.assertIsNone(app.attempt)
                            self.assertEqual(prompts.count(MISSIONS[0]["prompts"][language]), 0)
                            app.command.set("   ")
                            app.send_button.invoke()
                            self.assertFalse(app.qwen_busy)
                            app.command.set(MISSIONS[0]["prompts"][language] + " ")
                            app.send_button.invoke()
                            self.assertEqual(app.manual("reset").result()["error_code"], "MISSION_ACTIVE")
                            self.assertEqual(app.guard_mission("move", {}, "MCP"),
                                             "A scored mission is running; use Stop first.")
                            phase += 1
                        elif phase == 2:
                            self.assertTrue(app.results[-1]["passed"])
                            self.assertEqual(app.score.get(), "EN 1/1 passed | JP 1/1 passed")
                            self.assertEqual(len(load_results(app.history_path)[0]), 2)
                            self.assertIn(MISSIONS[0]["prompts"]["JP"], prompts)
                            # Free play must not become another scored mission.
                            responses.extend([response("move", '{"direction":"left"}'), response()])
                            app.command.set("Move left")
                            app.send_button.invoke()
                            phase += 1
                        else:
                            self.assertEqual(len(app.results), 2)
                            self.assertEqual(app.controller.position, (3, 5))
                            app.close()
                            return
                except BaseException as error:
                    errors.append(error)
                    app.close()
                    return
                root.after(10, tick)

            def deadline():
                errors.append(TimeoutError("Mission GUI test exceeded 12 seconds"))
                app.close()

            with patch("local_qwen.predict", side_effect=predict), patch.object(app.qwen, "start"):
                app.qwen.model = "test-model"
                app.qwen_events.put(("ready", "Test ready"))
                root.after(10, tick)
                root.after(12000, deadline)
                root.mainloop()
            app.server_thread.join(timeout=3)
            if errors:
                raise errors[0]

    def test_gui_manual_controls_and_http_share_state(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        root = tk.Tk()
        app = RobotApp(root, port, start_qwen=False)
        gui_calls = queue.Queue()
        results = queue.Queue()

        async def on_gui(callback):
            future = Future()
            gui_calls.put((callback, future))
            return await asyncio.wrap_future(future)

        async def exercise():
            async with streamable_http_client(app.endpoint) as (read, write):
                async with ClientSession(read, write) as client:
                    await client.initialize()
                    tools = await client.list_tools()
                    self.assertEqual(len(tools.tools), 8)

                    async def call(name, **args):
                        result = await client.call_tool(name, args)
                        return result.structured_content

                    self.assertEqual((await call("get_state"))["robot"], {"x": 2, "y": 5})
                    self.assertEqual(len((await call("get_state"))["obstacles"]), 12)
                    self.assertFalse(await on_gui(lambda: app.canvas.find_withtag("goal")))
                    await on_gui(lambda: app.manual("clear_obstacles"))
                    # Invoke the actual arrow button, then await the controller's animation.
                    def press_right():
                        def visit(widget):
                            for child in widget.winfo_children():
                                if child.winfo_class() == "TButton" and child.cget("text") == "→":
                                    child.invoke()
                                    return True
                                if visit(child):
                                    return True
                            return False
                        self.assertTrue(visit(root))
                    await on_gui(press_right)
                    for _ in range(100):
                        state = await call("get_state")
                        if not state["busy"]:
                            break
                        await asyncio.sleep(.02)
                    else:
                        self.fail("Manual movement did not finish before the polling limit")
                    self.assertEqual(state["robot"], {"x": 3, "y": 5})

                    def click_obstacle():
                        left, top, cell = app.geometry()
                        app.canvas.event_generate("<Button-1>", x=int(left + 4.5 * cell), y=int(top + 5.5 * cell))
                    await on_gui(click_obstacle)
                    blocked = await call("move", direction="right", steps=3)
                    self.assertFalse(blocked["success"])
                    self.assertEqual(blocked["error_code"], "OBSTACLE_BLOCKED")
                    await call("remove_obstacle", x=4, y=5)
                    result = await call("move_to", x=8, y=1)
                    self.assertTrue(result["success"])
                    self.assertTrue((await call("get_state"))["target_reached"])
                    self.assertEqual(await on_gui(lambda: app.canvas.itemcget(app.canvas.find_withtag("goal")[0], "text")), "GOAL!")
                    invalid = await client.call_tool("move", {"direction": "up", "steps": "2"})
                    self.assertTrue(invalid.is_error)
                    reset = await call("reset")
                    self.assertEqual(reset["robot"], {"x": 2, "y": 5})
                    self.assertEqual(len((await call("get_state"))["obstacles"]), 12)
                    self.assertFalse(await on_gui(lambda: app.canvas.find_withtag("goal")))
                    self.assertIn("[MCP]", await on_gui(lambda: app.log_widget.get("1.0", "end")))
                    self.assertIn("[MANUAL]", await on_gui(lambda: app.log_widget.get("1.0", "end")))

        def run_client():
            try:
                asyncio.run(exercise())
                results.put(None)
            except BaseException as error:
                results.put(error)

        started = False

        def tick():
            nonlocal started
            while not gui_calls.empty():
                callback, future = gui_calls.get_nowait()
                try:
                    future.set_result(callback())
                except BaseException as error:
                    future.set_exception(error)
            if app.server.started and not started:
                started = True
                threading.Thread(target=run_client, daemon=True).start()
            if not results.empty():
                app.close()
            elif not app.closing:
                root.after(10, tick)

        def deadline():
            results.put(TimeoutError("Desktop HTTP integration test exceeded 20 seconds"))
            app.close()

        root.after(10, tick)
        root.after(20000, deadline)
        root.mainloop()
        app.server_thread.join(timeout=3)
        error = results.get(timeout=1)
        if error is not None:
            raise error

    def test_command_field_executes_tools_without_blocking_tk(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        root = tk.Tk()
        app = RobotApp(root, port, start_qwen=False)
        app.controller.obstacles.clear()
        gui_thread = threading.get_ident()
        ticks, errors = [], []
        calls = iter([
            {"id": "read", "type": "function", "function": {"name": "get_state", "arguments": "{}"}},
            {"id": "move", "type": "function", "function": {"name": "move", "arguments": '{"direction":"right","steps":3}'}},
        ])

        def predict(*args):
            self.assertNotEqual(threading.get_ident(), gui_thread)
            time.sleep(.08)
            call = next(calls, None)
            message: dict[str, Any] = {"role": "assistant", "content": "Moved to (5, 5)."}
            if call:
                message["tool_calls"] = [call]
            return {"choices": [{"message": message, "finish_reason": "stop"}]}

        sent = False

        def tick():
            nonlocal sent
            ticks.append(time.monotonic())
            if app.qwen_ready and not sent:
                app.send_qwen()  # Blank requests must do nothing.
                self.assertFalse(app.qwen_busy)
                app.command.set("Move three steps right")
                app.send_button.invoke()
                sent = True
                app.send_qwen()  # A second request must not start another worker.
                self.assertTrue(app.qwen_busy)
            if sent and not app.qwen_busy:
                try:
                    self.assertEqual(app.controller.position, (5, 5))
                    self.assertGreater(len(ticks), 10)
                    self.assertEqual(str(app.send_button["state"]), "normal")
                    self.assertIn("Moved to (5, 5).", app.log_widget.get("1.0", "end"))
                    prepare.assert_called_once()
                except BaseException as error:
                    errors.append(error)
                try:
                    poll_id = app.poll_id
                    app.close()
                    self.assertNotIn(poll_id, root.tk.call("after", "info"))
                except BaseException as error:
                    errors.append(error)
                    app.close()
            elif not app.closing:
                root.after(10, tick)

        def deadline():
            errors.append(TimeoutError("Qwen GUI test exceeded 10 seconds"))
            app.close()

        with patch("local_qwen.predict", side_effect=predict), patch.object(app.qwen, "start") as prepare:
            app.qwen.model = "test-model"
            app.qwen_events.put(("ready", "Test Qwen ready"))
            root.after(10, tick)
            root.after(10000, deadline)
            root.mainloop()
        app.server_thread.join(timeout=3)
        if errors:
            raise errors[0]


if __name__ == "__main__":
    unittest.main()
