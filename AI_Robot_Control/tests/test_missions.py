import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from typing import cast
from unittest.mock import Mock, patch

from missions import MISSIONS, evaluate, save_result, load_results, summary


class MissionTests(unittest.TestCase):
    def test_collision_fails_mission_even_when_trail_matches_expected_path(self):
        from app import RobotApp
        mission = MISSIONS[0]
        app = cast(RobotApp, SimpleNamespace(
            attempt={"mission": mission, "language": "EN", "actions": [],
                     "instruction": mission["prompts"]["EN"], "started": 0},
            controller=SimpleNamespace(trail=mission["path"], game_over=True, hard_mode=True,
                                       failure_reason="Hit obstacle at (5, 5).", state=lambda: {"game_over": True}),
            qwen=SimpleNamespace(model="test-model"), results=[], log=Mock(),
            score=Mock(), mission_result=Mock(), history_path=Path("unused")))
        with patch("app.save_result"):
            RobotApp.finish_mission(app, "completed")
        self.assertFalse(app.results[0]["passed"])
        self.assertIn("Game over", app.results[0]["reason"])
        self.assertEqual(app.results[0]["difficulty"], "Hard")

    def test_append_after_interrupted_history_row_preserves_new_result(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "history.jsonl"
            path.write_text('{"mission":', encoding="utf-8")
            row = {"mission": "move", "language": "JP", "passed": True, "status": "completed"}
            save_result(path, row)
            self.assertEqual(load_results(path), ([row], 1))

    def test_truncated_japanese_character_does_not_discard_valid_history(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "history.jsonl"
            row = {"mission": "move", "language": "EN", "passed": True, "status": "completed"}
            save_result(path, row)
            with path.open("ab") as stream:
                stream.write(b'{"answer":"\xe5')
            save_result(path, dict(row, language="JP"))
            self.assertEqual(load_results(path), ([row, dict(row, language="JP")], 1))

    def test_stopped_error_and_closed_results_survive_save_failure_in_ui(self):
        from app import RobotApp
        for status in ("stopped", "error", "closed"):
            mission = MISSIONS[0]
            score, mission_result = Mock(), Mock()
            app = cast(RobotApp, SimpleNamespace(
                attempt={"mission": mission, "language": "JP", "actions": [],
                         "instruction": mission["prompts"]["JP"], "started": 0},
                controller=SimpleNamespace(trail=mission["path"], state=lambda: {},
                                           game_over=False, hard_mode=False),
                qwen=SimpleNamespace(model="test-model"), results=[], log=Mock(),
                score=score, mission_result=mission_result, history_path=Path("unused")))
            with patch("app.save_result", side_effect=PermissionError("read-only")):
                RobotApp.finish_mission(app, status)
            self.assertIsNone(app.attempt)
            self.assertFalse(app.results[0]["passed"])
            self.assertEqual(app.results[0]["status"], status)
            self.assertIn("history NOT saved", mission_result.set.call_args.args[0])
            score.set.assert_called_once_with("EN 0/0 passed | JP 0/1 passed")

    def test_paired_fixtures_and_exact_movement_order(self):
        for mission in MISSIONS:
            self.assertEqual(set(mission["prompts"]), {"EN", "JP"})
            self.assertNotIn(mission["start"], mission["obstacles"])
            self.assertNotIn(mission["target"], mission["obstacles"])
            if mission.get("path"):
                self.assertEqual(mission["path"][0], mission["start"])
                for a, b in zip(mission["path"], mission["path"][1:]):
                    self.assertEqual(abs(a[0]-b[0])+abs(a[1]-b[1]), 1)
                    self.assertNotIn(b, mission["obstacles"])
                self.assertEqual(evaluate(mission, mission["path"], []), (True, "Instruction followed."))
        ordered = MISSIONS[1]
        wrong_order = [(2, 5), (1, 5), (0, 5), (0, 4)]
        self.assertFalse(evaluate(ordered, wrong_order, [])[0])

    def test_detour_accepts_different_routes_but_rejects_board_edits(self):
        mission = MISSIONS[2]
        trail = [(2, 5), (2, 6), (3, 6), (4, 6), (5, 6), (5, 5)]
        self.assertTrue(evaluate(mission, trail, [])[0])
        for tool in ("reset", "remove_obstacle", "add_obstacle", "set_target"):
            self.assertFalse(evaluate(mission, trail, [{"name": tool, "arguments": {}}])[0])
        self.assertFalse(evaluate(mission, [(2, 5), (5, 5)], [])[0])
        self.assertFalse(evaluate(mission, [(2, 5)], [])[0])

    def test_stops_and_errors_never_pass_even_after_arrival(self):
        mission = MISSIONS[0]
        for status in ("stopped", "error", "closed"):
            self.assertFalse(evaluate(mission, mission["path"], [], status)[0])

    def test_history_round_trip_and_language_totals_with_corrupt_line(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "history.jsonl"
            self.assertEqual(load_results(path), ([], 0))
            for language, passed, status in (("EN", True, "completed"),
                                              ("JP", False, "stopped")):
                save_result(path, {"mission": MISSIONS[0]["id"], "language": language,
                                   "passed": passed, "status": status})
            with path.open("a", encoding="utf-8") as stream:
                stream.write('broken\n' + json.dumps({"passed": "yes"}) + '\n')
            results, skipped = load_results(path)
            self.assertEqual(skipped, 2)
            self.assertEqual(len(results), 2)
            self.assertEqual(summary(results), "EN 1/1 passed | JP 0/1 passed")


if __name__ == "__main__":
    unittest.main()
