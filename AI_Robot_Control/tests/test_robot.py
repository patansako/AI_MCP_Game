import unittest
from concurrent.futures import Future

from robot import RobotController


class RobotTests(unittest.TestCase):
    def setUp(self):
        self.frames = []
        self.logs = []
        self.robot = RobotController(lambda ms, fn: self.frames.append(fn),
                                     lambda *args: None,
                                     lambda kind, message: self.logs.append((kind, message)))
        self.initial_obstacles = self.robot.obstacles.copy()
        self.robot.obstacles.clear()  # Movement tests use explicit obstacle layouts.

    def command(self, name, **args):
        result = Future()
        self.robot.execute(name, args, result, "TEST")
        return result

    def finish(self, result):
        while self.frames:
            self.frames.pop(0)()
        return result.result(timeout=1)

    def test_initial_state_and_distances(self):
        state = self.command("get_state").result()
        self.assertEqual(state["robot"], {"x": 2, "y": 5})
        self.assertEqual(state["target"], {"x": 8, "y": 1})
        distance = self.command("get_distance_to_target").result()
        self.assertEqual(distance["manhattan"], 10)
        self.assertAlmostEqual(distance["euclidean"], 52 ** 0.5)

    def test_hard_mode_fourth_step_obstacle_ends_game_until_reset(self):
        self.robot.hard_mode = True
        self.command("add_obstacle", x=6, y=5)
        result = self.finish(self.command("move", direction="right", steps=4))
        self.assertTrue(result["game_over"])
        self.assertEqual(result["error_code"], "OBSTACLE_BLOCKED")
        self.assertEqual(result["completed_steps"], 3)
        self.assertEqual(self.robot.position, (5, 5))
        self.assertTrue(self.command("get_state").result()["game_over"])
        for name, args in (("move", {"direction": "up"}), ("move_to", {"x": 0, "y": 0}),
                           ("clear_obstacles", {})):
            self.assertEqual(self.command(name, **args).result()["error_code"], "GAME_OVER")
        self.command("reset")
        self.assertFalse(self.robot.state()["game_over"])
        self.assertTrue(self.robot.hard_mode)
        self.robot.obstacles.clear()
        self.assertTrue(self.finish(self.command("move", direction="up"))["success"])

    def test_hard_mode_wall_collision_but_not_stopping_at_edge_ends_game(self):
        self.robot.hard_mode = True
        result = self.finish(self.command("move", direction="left", steps=2))
        self.assertTrue(result["success"])
        self.assertFalse(self.robot.state()["game_over"])
        result = self.finish(self.command("move", direction="left"))
        self.assertEqual(result["error_code"], "OUT_OF_BOUNDS")
        self.assertTrue(result["game_over"])
        self.assertEqual(self.robot.position, (0, 5))

    def test_animation_busy_and_partial_obstacle_result(self):
        self.command("add_obstacle", x=4, y=5)
        movement = self.command("move", direction="right", steps=3)
        self.assertFalse(movement.done())
        self.assertTrue(self.command("get_state").result()["busy"])
        self.assertEqual(self.command("reset").result()["error_code"], "BUSY")
        result = self.finish(movement)
        self.assertFalse(result["success"])
        self.assertEqual(result["error_code"], "OBSTACLE_BLOCKED")
        self.assertEqual(result["robot"], {"x": 3, "y": 5})
        self.assertEqual(result["completed_steps"], 1)

    def test_horizontal_first_route_and_boundary(self):
        self.command("add_obstacle", x=3, y=5)
        result = self.finish(self.command("move_to", x=5, y=1))
        self.assertEqual(result["completed_steps"], 0)
        self.command("clear_obstacles")
        result = self.finish(self.command("move", direction="left", steps=5))
        self.assertEqual(result["error_code"], "OUT_OF_BOUNDS")
        self.assertEqual(result["completed_steps"], 2)
        self.assertEqual(result["robot"], {"x": 0, "y": 5})

    def test_strict_validation_and_occupied_cells(self):
        for args in ({"direction": "north"}, {"direction": "up", "steps": 0},
                     {"direction": "up", "steps": True}, {"direction": "up", "steps": "2"}):
            self.assertFalse(self.command("move", **args).result()["success"])
        for x, y in ((-1, 0), (10, 0), (2, 5), (8, 1)):
            self.assertFalse(self.command("add_obstacle", x=x, y=y).result()["success"])
        self.command("add_obstacle", x=4, y=4)
        self.assertFalse(self.command("set_target", x=4, y=4).result()["success"])
        self.assertEqual(self.command("remove_obstacle", x=1, y=1).result()["error_code"], "NOT_FOUND")

    def test_goal_and_reset_preserve_log_and_count(self):
        result = self.finish(self.command("move_to", x=8, y=1))
        self.assertTrue(result["success"])
        self.assertTrue(self.robot.state()["target_reached"])
        count = self.robot.successful_commands
        log_size = len(self.logs)
        self.command("reset")
        state = self.robot.state()
        self.assertEqual(state["trail"], [{"x": 2, "y": 5}])
        self.assertEqual(len(state["obstacles"]), 12)
        self.assertNotIn((2, 5), self.robot.obstacles)
        self.assertNotIn((8, 1), self.robot.obstacles)
        self.assertGreater(len(self.logs), log_size)
        self.assertEqual(self.robot.successful_commands, count + 1)

    def test_canceled_movement_stops_and_releases_busy(self):
        result = self.command("move", direction="right", steps=3)
        result.cancel()
        while self.frames:
            self.frames.pop(0)()
        self.assertFalse(self.robot.busy)
        self.assertEqual(self.robot.state()["robot"], {"x": 2, "y": 5})

    def test_random_obstacles_exclude_robot_and_target(self):
        self.command("randomize_obstacles")
        self.assertNotIn((2, 5), self.robot.obstacles)
        self.assertNotIn((8, 1), self.robot.obstacles)
        self.assertEqual(len(self.robot.obstacles), 12)

    def test_startup_and_each_reset_generate_obstacles(self):
        self.assertEqual(len(self.initial_obstacles), 12)
        self.assertNotIn((2, 5), self.initial_obstacles)
        self.assertNotIn((8, 1), self.initial_obstacles)
        from unittest.mock import patch
        cells = [(x, y) for x in range(10) for y in range(8) if (x, y) not in ((2, 5), (8, 1))]
        with patch("robot.random.sample", side_effect=[cells[:12], cells[-12:]]) as sample:
            self.command("reset")
            first = self.robot.obstacles.copy()
            self.command("reset")
            self.assertEqual(sample.call_count, 2)
            self.assertNotEqual(first, self.robot.obstacles)

    def test_visit_four_corners_and_return_to_start(self):
        for x, y in ((0, 0), (9, 0), (9, 7), (0, 7), (2, 5)):
            result = self.finish(self.command("move_to", x=x, y=y))
            self.assertTrue(result["success"])
            self.assertEqual(result["robot"], {"x": x, "y": y})

    def test_explicit_recovery_route_and_concurrent_move_rejection(self):
        self.command("add_obstacle", x=3, y=5)
        self.assertFalse(self.finish(self.command("move_to", x=4, y=5))["success"])
        first = self.command("move", direction="up")
        self.assertEqual(self.command("move", direction="right").result()["error_code"], "BUSY")
        self.finish(first)
        self.assertTrue(self.finish(self.command("move_to", x=4, y=5))["success"])


if __name__ == "__main__":
    unittest.main()
