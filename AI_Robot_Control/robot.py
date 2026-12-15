"""Single authoritative simulation state; all methods run on the GUI thread."""

import math
import random
from concurrent.futures import InvalidStateError
from collections.abc import Callable


def resolve(future, result):
    try:
        future.set_result(result)
    except InvalidStateError:
        pass  # The client may cancel while a frame finishes.


class RobotController:
    width, height = 10, 8
    directions = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
    read_only = {"get_state", "get_distance_to_target"}
    no_args = read_only | {"reset", "clear_trail", "clear_obstacles", "randomize_obstacles"}
    coordinate_tools = {"move_to", "set_target", "add_obstacle", "remove_obstacle"}

    def __init__(self, schedule, render, log, *, before_move_step=None, on_blocked=None):
        self.schedule, self.render, self.log = schedule, render, log
        self.before_move_step = before_move_step
        self.on_blocked = on_blocked
        self.position = (2, 5)
        self.target = (8, 1)
        self.obstacles = set()
        self.trail = [self.position]
        self.busy = False
        self.hard_mode = False
        self.game_over = False
        self.failure_reason = ""
        self.successful_commands = 0
        self.active = None
        self.command_guard: Callable[[str, dict, str], str | None] | None = None
        self.randomize_obstacles()

    def randomize_obstacles(self):
        cells = [(x, y) for x in range(self.width) for y in range(self.height)
                 if (x, y) not in (self.position, self.target)]
        self.obstacles = set(random.sample(cells, 12))

    @staticmethod
    def point(position):
        return dict(zip(("x", "y"), position))

    def state(self):
        return {"success": True, "grid": {"width": self.width, "height": self.height},
                "robot": self.point(self.position), "target": self.point(self.target),
                "start": {"x": 2, "y": 5},
                "obstacles": [self.point(p) for p in sorted(self.obstacles)],
                "trail": [self.point(p) for p in self.trail], "busy": self.busy,
                "difficulty": "Hard" if self.hard_mode else "Normal",
                "game_over": self.game_over, "failure_reason": self.failure_reason,
                "target_reached": self.position == self.target,
                "successful_commands": self.successful_commands}

    def inside(self, point):
        return 0 <= point[0] < self.width and 0 <= point[1] < self.height

    def validate(self, name, args):
        if name == "move":
            if set(args) - {"direction", "steps"} or args.get("direction") not in self.directions:
                return "INVALID_ARGUMENT", "Direction must be up, down, left or right."
            steps = args.get("steps", 1)
            if type(steps) is not int or not 1 <= steps <= 80:
                return "INVALID_ARGUMENT", "Steps must be an integer from 1 to 80."
        elif name in self.coordinate_tools:
            if set(args) != {"x", "y"} or any(type(args[k]) is not int for k in ("x", "y")):
                return "INVALID_ARGUMENT", "x and y must be integers."
            if not self.inside((args["x"], args["y"])):
                return "OUT_OF_BOUNDS", "Coordinates must satisfy 0 <= x < 10 and 0 <= y < 8."
        elif name not in self.no_args:
            return "UNKNOWN_COMMAND", "Unknown command."
        elif args:
            return "INVALID_ARGUMENT", "This command takes no arguments."
        return None

    def complete(self, future, name, success=True, message="Completed.", **extra):
        result = {"success": success, "message": message,
                  "robot": self.point(self.position), "game_over": self.game_over,
                  "failure_reason": self.failure_reason, **extra}
        if success:
            self.successful_commands += 1
        self.log("SUCCESS" if success else "ERROR", f"{name}: {message}")
        resolve(future, result)
        self.render()

    def execute(self, name, args, future, source="MANUAL"):
        if future.done():
            return
        if self.command_guard:
            refusal = self.command_guard(name, args, source)
            if refusal:
                resolve(future, {"success": False, "error_code": "MISSION_ACTIVE", "message": refusal})
                return
        self.log(source, f"{name}({str(args)[:200]})")
        if self.game_over and name not in self.read_only | {"reset"}:
            self.complete(future, name, False, "Game over. Reset or load a mission to play again.",
                          error_code="GAME_OVER")
            return
        error = self.validate(name, args)
        if error:
            self.complete(future, name, False, error[1], error_code=error[0])
            return
        if name not in self.read_only and self.busy:
            self.complete(future, name, False, "Robot is moving; retry after completion.", error_code="BUSY")
            return
        if name == "get_state":
            self.complete(future, name, **{k: v for k, v in self.state().items() if k != "success"})
        elif name == "get_distance_to_target":
            dx, dy = (self.target[i] - self.position[i] for i in (0, 1))
            self.complete(future, name, manhattan=abs(dx) + abs(dy), euclidean=math.hypot(dx, dy),
                          message="Geometric distances only; obstacles are not considered.")
        elif name in ("move", "move_to"):
            if name == "move":
                route = [self.directions[args["direction"]]] * args.get("steps", 1)
            else:
                dx, dy = args["x"] - self.position[0], args["y"] - self.position[1]
                route = [(1 if dx > 0 else -1, 0)] * abs(dx)
                route += [(0, 1 if dy > 0 else -1)] * abs(dy)
            self.busy = True
            self.active = future
            self.render()
            self.advance(name, route, 0, future)
        else:
            point = (args.get("x"), args.get("y"))
            if name in ("set_target", "add_obstacle") and point in self.obstacles:
                self.complete(future, name, False, "Cell already contains an obstacle.", error_code="OCCUPIED")
                return
            if name == "add_obstacle" and point in (self.position, self.target):
                self.complete(future, name, False, "Cannot obstruct the robot or target.", error_code="OCCUPIED")
                return
            if name == "remove_obstacle" and point not in self.obstacles:
                self.complete(future, name, False, "No obstacle exists at that cell.", error_code="NOT_FOUND")
                return
            if name == "set_target":
                self.target = point
            elif name == "add_obstacle":
                self.obstacles.add(point)
            elif name == "remove_obstacle":
                self.obstacles.remove(point)
            elif name == "clear_obstacles":
                self.obstacles.clear()
            elif name == "clear_trail":
                self.trail = [self.position]
            elif name == "randomize_obstacles":
                self.randomize_obstacles()
            elif name == "reset":
                self.game_over, self.failure_reason = False, ""
                self.position, self.target = (2, 5), (8, 1)
                self.randomize_obstacles()
                self.trail = [self.position]
            self.complete(future, name)
            if name == "set_target" and self.position == self.target:
                self.log("SUCCESS", "Target reached.")

    def advance(self, name, route, completed, future):
        if future.done():
            if self.active is future:
                self.busy, self.active = False, None
                self.log("SYSTEM", "Movement canceled; stopped at last completed cell.")
                self.render()
            return
        if completed == len(route):
            self.busy, self.active = False, None
            self.complete(future, name, message=f"Robot arrived at {self.position}.",
                          requested_steps=len(route), completed_steps=completed)
            return
        start = self.position
        delta = route[completed]
        end = (start[0] + delta[0], start[1] + delta[1])
        error = "OUT_OF_BOUNDS" if not self.inside(end) else "OBSTACLE_BLOCKED" if end in self.obstacles else None
        if error:
            self.busy, self.active = False, None
            if self.on_blocked is not None:
                self.on_blocked(end)
            if self.hard_mode:
                self.game_over = True
                self.failure_reason = f"Hit {'wall' if error == 'OUT_OF_BOUNDS' else 'obstacle'} at {end}."
                self.log("ERROR", f"GAME OVER: {self.failure_reason}")
            self.complete(future, name, False, f"Movement blocked at {end}.", error_code=error,
                          requested_steps=len(route), completed_steps=completed)
            return

        def frame(index=1):
            if future.done():
                self.advance(name, route, completed, future)
                return
            fraction = index / 8
            self.render((start[0] + delta[0] * fraction, start[1] + delta[1] * fraction))
            if index < 8:
                self.schedule(20, lambda: frame(index + 1))
            else:
                if self.before_move_step is not None:
                    self.before_move_step()
                    if future.done():
                        self.advance(name, route, completed, future)
                        return
                self.position = end
                self.trail.append(end)
                self.log("POSITION", f"Robot moved from {start} to {end}.")
                if end == self.target:
                    self.log("SUCCESS", "Target reached.")
                self.advance(name, route, completed + 1, future)

        self.schedule(20, frame)

    def cancel_movement(self, code, message):
        if self.active is not None:
            resolve(self.active, {"success": False, "error_code": code, "message": message,
                                  "robot": self.point(self.position)})
        self.busy, self.active = False, None

    def close(self):
        self.cancel_movement("APP_CLOSED", "Application closed during movement.")
