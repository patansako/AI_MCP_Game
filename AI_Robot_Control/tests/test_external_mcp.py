import asyncio
import gc
import queue
import socket
import tempfile
import threading
import time
import tkinter as tk
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from tkinter import ttk
from unittest.mock import patch

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app import RobotApp
from civil import CIVIL_BY_ID
from missions import MISSIONS, comparison_key, load_results


@asynccontextmanager
async def connect(url, credential=""):
    async with httpx.AsyncClient(headers={"Authorization": credential} if credential else {},
                                 limits=httpx.Limits(max_keepalive_connections=0),
                                 trust_env=False) as http:
        async with streamable_http_client(url, http_client=http) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()
                yield client


class ExternalMCPTests(unittest.TestCase):
    def tearDown(self):
        gc.collect()

    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.history = Path(folder) / "results.jsonl"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.root = tk.Tk()
        with patch("app.HISTORY", self.history), patch("app.MODEL_DIRECTORY", Path(folder)), patch(
            "app.SETTINGS", Path(folder) / "selection.json"
        ):
            self.app = RobotApp(self.root, port, start_qwen=False)
        self.addCleanup(self.shutdown)
        self.wait_for(lambda: self.app.server.started and not self.app.model_loading)

    def shutdown(self):
        self.app.close()
        self.app.server_thread.join(timeout=3)
        self.app.shutdown_thread.join(timeout=3)

    def wait_for(self, condition):
        deadline = time.monotonic() + 8
        while not condition():
            self.assertLess(time.monotonic(), deadline)
            self.root.update()
            time.sleep(.005)

    def http(self, exercise):
        results = queue.Queue()

        def run():
            try:
                results.put((asyncio.run(exercise()), None))
            except BaseException as error:
                results.put((None, error))

        threading.Thread(target=run, daemon=True).start()
        self.wait_for(lambda: not results.empty())
        value, error = results.get_nowait()
        if error:
            raise error
        return value

    def test_robot_claim_captures_actions_and_closes_old_endpoint_credential(self):
        app = self.app
        self.assertTrue(app.prepare_external())
        self.assertIsNone(app.attempt)
        self.assertTrue(app.start_external("Example model"))
        url, credential = app.external_connection()
        self.assertEqual(app.manual("move", direction="right").result()["error_code"], "MISSION_ACTIVE")
        app.qwen_ready = True
        app.command.set("Go right")
        app.send_qwen()
        self.assertFalse(app.qwen_busy)
        app.difficulty.set("Hard")
        app.change_difficulty()
        self.assertFalse(app.controller.hard_mode)

        async def exercise():
            async with connect(app.endpoint) as free, connect(url) as other, connect(url, credential) as owner:
                self.assertEqual(len((await free.list_tools()).tools), 8)
                self.assertTrue((await free.call_tool("move", {"direction": "left"})).is_error)
                self.assertTrue((await other.call_tool("move", {"direction": "right"})).is_error)
                result = await owner.call_tool("move", {"direction": "right", "steps": 2})
                self.assertFalse(result.is_error, result.content)

        self.http(exercise)
        self.assertTrue(app.end_external("completed", "Moved two cells."))
        rows, skipped = load_results(self.history)
        self.assertEqual(skipped, 0)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["passed"])
        self.assertEqual(rows[0]["actions"], [{"name": "move", "arguments": {"direction": "right", "steps": 2}}])
        self.assertEqual(rows[0]["controller"], "external-mcp")
        self.assertEqual(rows[0]["provenance"]["identity"], "user-declared")
        self.assertIsNone(comparison_key(rows[0]))
        self.assertNotIn(credential, self.history.read_text(encoding="utf-8"))

        self.assertTrue(app.prepare_external())
        self.assertTrue(app.start_external("Example model"))
        self.assertNotEqual(app.external_connection()[1], credential)

        async def late():
            async with connect(url, credential) as owner:
                self.assertTrue((await owner.call_tool("move", {"direction": "left"})).is_error)

        self.http(late)
        self.assertEqual(app.controller.position, (2, 5))
        app.stop_qwen()
        self.http(late)
        async def free_play():
            async with connect(app.endpoint, credential) as misconfigured, connect(app.endpoint) as free:
                self.assertTrue((await misconfigured.call_tool("move", {"direction": "left"})).is_error)
                self.assertFalse((await free.call_tool("move", {"direction": "down"})).is_error)

        self.http(free_play)
        self.assertEqual(app.controller.position, (2, 6))

    def test_japanese_civil_attempt_records_inspection_and_saves_timeout(self):
        app = self.app
        mission = CIVIL_BY_ID["civil_placement"]
        app.mission_choice.set(mission["title"])
        app.language.set("JP")
        app.update_mission_prompt()
        self.assertTrue(app.prepare_external())
        self.assertTrue(app.start_external("Example model"))
        url, credential = app.external_connection()

        async def edit():
            async with connect(url, credential) as owner:
                self.assertEqual({tool.name for tool in (await owner.list_tools()).tools},
                                 {"get_scene", "place_feature", "move_feature"})
                self.assertFalse((await owner.call_tool("get_scene")).is_error)
                result = await owner.call_tool("place_feature", {
                    "kind": "side_ditch", "x": 1, "y": 2, "length_m": 8, "width_m": 1,
                })
                self.assertFalse(result.is_error, result.content)

        self.http(edit)
        self.assertTrue(app.end_external("completed"))
        row = load_results(self.history)[0][0]
        self.assertTrue(row["passed"])
        self.assertEqual(row["instruction"], mission["prompts"]["JP"])
        self.assertEqual([step["name"] for step in row["actions"]], ["get_scene", "place_feature"])
        self.assertTrue(app.prepare_external())
        self.assertTrue(app.start_external("Example model"))
        url, credential = app.external_connection()
        app.attempt["deadline"] = time.monotonic() - 1
        async def rejected():
            async with connect(url, credential) as owner:
                self.assertTrue((await owner.call_tool("get_scene")).is_error)

        self.http(rejected)
        rows, skipped = load_results(self.history)
        self.assertEqual(skipped, 0)
        self.assertEqual(rows[-1]["status"], "timed_out")
        self.assertEqual(rows[-1]["actions"], [])

    def test_stop_cancels_animating_move_and_does_not_interrupt_next_free_play_move(self):
        app = self.app
        app.mission_choice.set(MISSIONS[-1]["title"])
        app.update_mission_prompt()
        self.assertTrue(app.prepare_external())
        self.assertTrue(app.start_external("Example model"))
        url, credential = app.external_connection()
        manual = None

        def stop_then_move():
            nonlocal manual
            if app.controller.position == (3, 5) and app.controller.busy:
                self.assertFalse(app.end_external("completed"))
                app.stop_qwen()
                manual = app.manual("move", direction="up", steps=2)
            else:
                self.root.after(5, stop_then_move)

        async def movement():
            async with connect(url, credential) as owner:
                return await owner.call_tool("move", {"direction": "right", "steps": 7})

        self.root.after(5, stop_then_move)
        result = self.http(movement)
        self.assertEqual(result.structured_content["error_code"], "SESSION_ENDED")
        self.wait_for(manual.done)
        self.assertTrue(manual.result()["success"])
        self.assertEqual(app.controller.position, (3, 3))
        row = load_results(self.history)[0][0]
        self.assertEqual(row["status"], "stopped")
        self.assertEqual(row["final"]["robot"], {"x": 3, "y": 5})
        self.assertFalse(row["final"]["busy"])

    def test_animation_cannot_commit_a_cell_after_deadline_between_polls(self):
        app = self.app
        self.assertTrue(app.prepare_external())
        self.assertTrue(app.start_external("Example model"))
        url, credential = app.external_connection()

        def expire_between_polls():
            if app.controller.busy:
                self.root.after_cancel(app.poll_id)
                app.poll_id = None
                app.attempt["deadline"] = time.monotonic() - 1
            else:
                self.root.after(5, expire_between_polls)

        async def movement():
            async with connect(url, credential) as owner:
                return await owner.call_tool("move", {"direction": "right", "steps": 2})

        self.root.after(5, expire_between_polls)
        result = self.http(movement)
        self.assertTrue(result.is_error)
        self.assertEqual(app.controller.position, (2, 5))
        row = load_results(self.history)[0][0]
        self.assertEqual(row["status"], "timed_out")
        self.assertEqual(row["trail"], [[2, 5]])

    def test_civil_schema_rejection_is_recorded_even_with_correct_final_geometry(self):
        app = self.app
        mission = CIVIL_BY_ID["civil_placement"]
        app.mission_choice.set(mission["title"])
        app.update_mission_prompt()
        self.assertTrue(app.prepare_external())
        self.assertTrue(app.start_external("Example model"))
        url, credential = app.external_connection()
        placement = {"kind": "side_ditch", "x": 1, "y": 2, "length_m": 8, "width_m": 1}

        async def edit():
            async with connect(url) as other, connect(url, credential) as owner:
                self.assertTrue((await other.call_tool("place_feature", dict(placement, length_m="8"))).is_error)
                self.assertTrue((await owner.call_tool("place_feature", dict(placement, length_m="8"))).is_error)
                self.assertFalse((await owner.call_tool("place_feature", placement)).is_error)

        self.http(edit)
        self.assertTrue(app.end_external("completed"))
        row = load_results(self.history)[0][0]
        self.assertTrue(row["geometry"])
        self.assertFalse(row["passed"])
        self.assertEqual([step["name"] for step in row["actions"]], ["rejected_tool", "place_feature"])

    def test_dialog_starts_and_saves_pasted_answer_for_human_review(self):
        app = self.app
        mission = next(item for item in CIVIL_BY_ID.values() if "rubric" in item)
        app.mission_choice.set(mission["title"])
        app.language.set("JP")
        app.update_mission_prompt()
        self.root.update()
        app.external_button.invoke()
        body = app.external_window.winfo_children()[0]
        self.assertIsNone(app.attempt)
        model = next(child for child in body.winfo_children() if isinstance(child, ttk.Entry))
        model.insert(0, "Demo client")

        def button(text):
            return next(child for child in body.winfo_children()
                        if isinstance(child, ttk.Button) and child.cget("text") == text)

        button("Start session").invoke()
        url, credential = app.external_connection()
        self.assertEqual([entry.get() for entry in body.winfo_children() if isinstance(entry, ttk.Entry)],
                         ["Demo client", url, credential, mission["prompts"]["JP"]])
        answer = "詳細を教えてください。"
        next(child for child in body.winfo_children() if isinstance(child, tk.Text)).insert("1.0", answer)
        button("Finish & score").invoke()
        self.assertIsNone(app.external_window)
        rows, skipped = load_results(self.history)
        self.assertEqual(skipped, 0)
        self.assertEqual(rows[0]["answer"], answer)
        self.assertEqual(rows[0]["response"], "pending")
        self.assertFalse(rows[0]["passed"])
        self.assertEqual(rows[0]["provenance"]["name"], "Demo client")
        app.open_civil_history()
        self.root.update()
        self.assertTrue(app.civil_history_window.winfo_ismapped())
        self.assertTrue(app.prepare_external())
        self.assertTrue(app.start_external("Demo client"))
        app.close()
        rows, skipped = load_results(self.history)
        self.assertEqual(skipped, 0)
        self.assertEqual([row["status"] for row in rows], ["completed", "closed"])
