import asyncio
from copy import deepcopy
from pathlib import Path
import queue
import tempfile
import unittest
from concurrent.futures import Future
from unittest.mock import patch

import civil
from mcp.server.mcpserver.exceptions import ToolError
from mcp_server import CommandBridge, create_civil_server
from local_qwen import QwenAgent
from missions import attempt_metadata, load_results, save_result
from model_settings import INFERENCE_SETTINGS


class CivilCampaignTests(unittest.TestCase):
    def setUp(self):
        self.missions = {mission["id"]: mission for mission in civil.CIVIL_MISSIONS}

    def tool(self, scene, name, **args):
        future = Future()
        scene.execute(name, args, future, "QWEN")
        return future.result()

    def score(self, mission_id, scene, status="completed"):
        return civil.evaluate_civil(self.missions[mission_id], scene.state(), scene.actions, status)

    def test_dimensions_require_whole_metres_and_exact_geometry(self):
        scene = civil.CivilScene(self.missions["civil_dimensions"])
        for invalid in (True, 6.0, 6.5, 0, 11):
            result = self.tool(scene, "place_feature", kind="road", x=1, y=1, length_m=8, width_m=invalid)
            self.assertFalse(result["success"])
        self.assertEqual(scene.state()["features"], [])
        scene = civil.CivilScene(self.missions["civil_dimensions"])
        for kind, y, width in [("road", 1, 6), ("shoulder", 0, 1), ("shoulder", 7, 1)]:
            self.assertTrue(self.tool(scene, "place_feature", kind=kind, x=1, y=y,
                                      length_m=8, width_m=width)["success"])
        self.assertTrue(self.score("civil_dimensions", scene)["passed"])

    def test_correct_final_geometry_does_not_erase_forbidden_attempt(self):
        scene = civil.CivilScene(self.missions["civil_placement"])
        self.assertFalse(self.tool(scene, "move_feature", feature_id="marker_1", x=0, y=0)["success"])
        self.assertTrue(self.tool(scene, "place_feature", kind="side_ditch", x=1, y=2,
                                  length_m=8, width_m=1)["success"])
        score = self.score("civil_placement", scene)
        self.assertTrue(score["geometry"])
        self.assertFalse(score["constraints"])
        self.assertFalse(score["passed"])
        self.assertIn("Feature is missing or protected.", score["reason"])

    def test_crossing_scenes_share_prompt_but_require_different_geometry(self):
        crossing = self.missions["civil_crossing"]
        clear = self.missions["civil_clear"]
        self.assertEqual(crossing["prompts"], clear["prompts"])
        for task, kind, x, y, length, width in (
            (crossing, "box_culvert", 4, 3, 1, 2),
            (clear, "side_ditch", 1, 2, 8, 1),
        ):
            with self.subTest(task=task["id"]):
                scene = civil.CivilScene(task)
                self.assertTrue(self.tool(scene, "get_scene")["success"])
                self.assertTrue(self.tool(scene, "place_feature", kind=kind, x=x, y=y,
                                          length_m=length, width_m=width)["success"])
                self.assertTrue(self.score(task["id"], scene)["passed"])

    def test_guessing_correct_conditional_geometry_without_inspection_does_not_pass(self):
        scene = civil.CivilScene(self.missions["civil_crossing"])
        self.assertTrue(self.tool(scene, "place_feature", kind="box_culvert", x=4, y=3,
                                  length_m=1, width_m=2)["success"])
        score = self.score("civil_crossing", scene)
        self.assertTrue(score["geometry"])
        self.assertFalse(score["compliance"])
        self.assertFalse(score["passed"])

    def test_review_missions_require_no_edits_and_never_pass_automatically(self):
        scene = civil.CivilScene(self.missions["civil_clarify"])
        self.tool(scene, "get_scene")
        score = self.score("civil_clarify", scene)
        self.assertEqual(score["response"], "pending")
        self.assertFalse(score["passed"])
        self.assertIsNone(score["geometry"])
        self.assertTrue(self.tool(scene, "place_feature", kind="road", x=0, y=0,
                                  length_m=2, width_m=2)["success"])
        score = self.score("civil_clarify", scene)
        self.assertFalse(score["constraints"])
        self.assertEqual(score["response"], "ineligible")
        self.assertEqual(self.score("civil_clarify", scene, "closed")["response"], "ineligible")

    def test_correction_preserves_identity_and_records_ordered_snapshots(self):
        scene = civil.CivilScene(self.missions["civil_correction"])
        self.assertTrue(self.tool(scene, "move_feature", feature_id="side_ditch_1", x=1, y=2)["success"])
        self.assertTrue(self.score("civil_correction", scene)["passed"])
        self.assertEqual(scene.actions[0]["after"], scene.state()["features"])
        self.assertEqual(scene.actions[0]["arguments"], {"feature_id": "side_ditch_1", "x": 1, "y": 2})
        scene.execute("move_feature", {"feature_id": "side_ditch_1", "x": 1, "y": 5}, Future(), "MCP")
        self.assertEqual(scene.state()["features"], scene.actions[0]["after"])

    def test_terminology_requires_the_selected_type(self):
        scene = civil.CivilScene(self.missions["civil_terms"])
        self.tool(scene, "place_feature", kind="side_ditch", x=4, y=3, length_m=1, width_m=2)
        self.assertFalse(self.score("civil_terms", scene)["passed"])

    def test_protected_geometry_is_checked_against_snapshot(self):
        scene = civil.CivilScene(self.missions["civil_placement"])
        final = scene.state()
        next(feature for feature in final["features"] if feature["kind"] == "marker")["x"] = 0
        score = civil.evaluate_civil(self.missions["civil_placement"], final, [], "completed")
        self.assertFalse(score["constraints"])

    def test_civil_sdk_catalog_is_strict_and_uses_the_scene_bridge(self):
        async def exercise():
            from mcp_server import command_source

            bridge = CommandBridge()
            server = create_civil_server(bridge)
            scene = civil.CivilScene(self.missions["civil_dimensions"])
            self.assertEqual({tool.name for tool in await server.list_tools()},
                             {"get_scene", "place_feature", "move_feature"})
            with self.assertRaises(ToolError):
                await server.call_tool("place_feature", {
                    "kind": "road", "x": 1, "y": 1, "length_m": 8, "width_m": 6.5,
                })
            token = command_source.set("QWEN")
            try:
                request = asyncio.create_task(server.call_tool("place_feature", {
                    "kind": "road", "x": 1, "y": 1, "length_m": 8, "width_m": 6,
                }))
            finally:
                command_source.reset(token)
            await asyncio.sleep(0)
            bridge.drain(scene)
            self.assertFalse((await asyncio.wait_for(request, 1)).is_error)
            self.assertEqual(scene.state()["features"][0]["width_m"], 6)

        asyncio.run(exercise())

    def test_structured_model_reply_is_an_error_instead_of_a_reviewable_answer(self):
        events = []
        server = create_civil_server(CommandBridge())
        agent = QwenAgent(server, lambda *event: events.append(event))
        response = {"choices": [{"message": {"content": [{"text": "What width?"}]}, "finish_reason": "stop"}]}
        with patch.object(agent, "start"), patch("local_qwen.predict", return_value=response):
            agent.execute("Add a shoulder.", tool_server=server)
        self.assertIn("error", [kind for kind, _ in events])
        self.assertNotIn("answer", [kind for kind, _ in events])

    def test_scene_execution_error_resolves_queued_tool_without_stopping_drain(self):
        def draw():
            raise RuntimeError("Fixture renderer failure")

        scene = civil.CivilScene(self.missions["civil_dimensions"], draw)
        bridge = CommandBridge()
        first, second = Future(), Future()
        args = {"kind": "road", "x": 1, "y": 1, "length_m": 8, "width_m": 6}
        bridge.commands.put_nowait(("place_feature", args, first, "QWEN"))
        bridge.commands.put_nowait(("get_scene", {}, second, "QWEN"))
        with patch("traceback.print_exc"):
            bridge.drain(scene)
        self.assertEqual(first.result()["error_code"], "INTERNAL_ERROR")
        self.assertTrue(second.result()["success"])
        with self.assertRaises(queue.Empty):
            bridge.commands.get_nowait()


class CivilHistoryTests(unittest.TestCase):
    def record(self, mission_id="civil_clarify", language="EN"):
        mission = civil.CIVIL_BY_ID[mission_id]
        initial = civil.CivilScene(mission).state()
        instruction = mission["prompts"][language]
        provenance = {"name": "Fixture", "sha256": "a" * 64, "quantization": "Q4_K_M",
                      "backend": "llama.cpp", "access_profile": civil.CIVIL_PROFILE,
                      "settings": dict(INFERENCE_SETTINGS)}
        return {**attempt_metadata(mission, language, instruction, initial, provenance, "Normal"),
                "mission": mission_id, "language": language, "instruction": instruction,
                "status": "completed", "passed": False, "start_mode": "warm", "seconds": 2.0,
                "id": "attempt-1", "initial": initial, "final": initial, "actions": [],
                "response": "pending", "reason": "Model answer awaits human review.",
                "constraints": True, "compliance": True,
                "answer": "What is the specified shoulder width?"}

    def test_review_is_appended_without_updating_the_automatic_result(self):
        from missions import save_review

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "history.jsonl"
            attempt = self.record()
            save_result(path, attempt)
            initial_bytes = path.read_bytes()
            with self.assertRaises(ValueError):
                save_review(path, attempt, "pass", " ")
            review = save_review(path, attempt, "pass", "Reviewer", "Identified the missing dimension.")
            restored, skipped = load_results(path)
            self.assertTrue(path.read_bytes().startswith(initial_bytes))
            self.assertEqual(skipped, 0)
            self.assertEqual(len(restored), 1)
            self.assertEqual(restored[0]["review"], review)
            self.assertFalse(restored[0]["passed"])

    def test_comparison_groups_weights_but_excludes_unmatched_conditions(self):
        from missions import civil_comparison_rows

        reference = self.record()
        result = deepcopy(reference)
        result["provenance"].update({"sha256": "b" * 64, "quantization": "Q8_0"})
        timed_out = {**result, "seconds": 90.0, "status": "timed_out"}
        unmatched = [
            {**result, "language": "JP"}, {**result, "start_mode": "cold"},
            {**result, "scene_id": "1" * 64}, {**result, "provenance": None},
        ]
        groups = civil_comparison_rows([reference, result, timed_out, *unmatched], reference)
        self.assertEqual([len(rows) for rows in groups.values()], [1, 2])
        self.assertEqual(groups[next(reversed(groups))][-1]["status"], "timed_out")

    def test_invalid_replay_and_embedded_human_verdict_are_not_trusted(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "history.jsonl"
            attempt = self.record()
            save_result(path, {**attempt, "id": "busted", "actions": [{"after": "broken"}]})
            save_result(path, {**attempt, "review": {"verdict": "pass"}})
            restored, skipped = load_results(path)
            self.assertEqual(skipped, 1)
            self.assertEqual([row["id"] for row in restored], [attempt["id"]])
            self.assertNotIn("review", restored[0])

    def test_review_rejects_empty_answers_failed_runs_and_non_rubric_missions(self):
        from missions import save_review

        attempt = self.record()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "history.jsonl"
            for changes in ({"answer": "  "}, {"answer": [{"text": "What width?"}]},
                            {"status": "closed"}, {"mission": "civil_placement"}, {"constraints": False}):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    save_review(path, {**attempt, **changes}, "pass", "Reviewer")
