"""Official MCP SDK tools and a thread-safe bridge to the Tkinter thread."""

import argparse
import asyncio
import json
import queue
import threading
from concurrent.futures import Future
from contextlib import AsyncExitStack, asynccontextmanager
from contextvars import ContextVar
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field, StrictInt
from starlette.applications import Starlette

from robot import resolve

X = Annotated[StrictInt, Field(ge=0, le=9, description="Column 0-9, increasing rightward.")]
Y = Annotated[StrictInt, Field(ge=0, le=7, description="Row 0-7, increasing downward.")]
Steps = Annotated[StrictInt, Field(ge=1, le=80)]
command_source = ContextVar("command_source", default="MCP")
CHALLENGE_PATHS = {"robot": "/mcp/robot", "civil": "/mcp/civil"}
ATTEMPT_BEARER_PREFIX = "Bearer ai-game-"


class CommandBridge:
    def __init__(self):
        self.commands = queue.Queue(maxsize=64)
        self.closed = False
        self.lock = threading.Lock()

    async def request(self, name, args):
        future = Future()
        with self.lock:
            if self.closed:
                return {"success": False, "error_code": "APP_CLOSED", "message": "Application is closed."}
            try:
                self.commands.put_nowait((name, args, future, command_source.get()))
            except queue.Full:
                return {"success": False, "error_code": "QUEUE_FULL", "message": "Too many pending commands."}
        try:
            return await asyncio.wait_for(asyncio.wrap_future(future), timeout=12)
        except TimeoutError:
            future.cancel()
            return {"success": False, "error_code": "EXECUTION_TIMEOUT",
                    "message": "Request timed out. Movement may have partially completed; call get_state before retrying."}
        except asyncio.CancelledError:
            future.cancel()
            raise

    def drain(self, controller):
        for _ in range(64):
            try:
                name, args, future, source = self.commands.get_nowait()
            except queue.Empty:
                break
            if not future.done():
                try:
                    controller.execute(name, args, future, source)
                except Exception:
                    controller.log("ERROR", f"Internal error executing {name}; check application console.")
                    resolve(future, {"success": False, "error_code": "INTERNAL_ERROR",
                                     "message": "Execution failed; inspect get_state before retrying."})
                    import traceback
                    traceback.print_exc()

    def close(self):
        with self.lock:
            self.closed = True
            while not self.commands.empty():
                _, _, future, _ = self.commands.get_nowait()
                resolve(future, {"success": False, "error_code": "APP_CLOSED", "message": "Application is closed."})


def annotations(read_only=False, destructive=False, idempotent=False):
    return ToolAnnotations(read_only_hint=read_only, destructive_hint=destructive,
                           idempotent_hint=idempotent, open_world_hint=False)


def tool_result(result):
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(result))],
                          structured_content=result, is_error=not result["success"])


def game_http_app(robot, external_bridge):
    def session_middleware(kind):
        async def call(ctx, next_handler):
            if ctx.method != "tools/call":
                return await next_handler(ctx)
            credential = getattr(ctx.request, "headers", {}).get("authorization", "")
            if kind is None:
                if credential.startswith(ATTEMPT_BEARER_PREFIX):
                    return tool_result({"success": False, "error_code": "INVALID_SESSION",
                                        "message": "Use the scored URL shown in the game."})
                return await next_handler(ctx)
            source = command_source.set((kind, credential))
            try:
                result = await next_handler(ctx)
                # The SDK has already serialized the tool result at this middleware layer.
                if isinstance(result, dict) and result.get("isError") and result.get("structuredContent") is None:
                    await external_bridge.request("rejected_tool", {})
                return result
            finally:
                command_source.reset(source)
        return call

    scored_robot = create_server(external_bridge)
    scored_civil = create_civil_server(external_bridge)
    robot.middleware.append(session_middleware(None))
    scored_robot.middleware.append(session_middleware("robot"))
    scored_civil.middleware.append(session_middleware("civil"))
    apps = [server.streamable_http_app(streamable_http_path=path, stateless_http=True)
            for server, path in ((robot, "/mcp"), (scored_robot, CHALLENGE_PATHS["robot"]),
                                 (scored_civil, CHALLENGE_PATHS["civil"]))]

    @asynccontextmanager
    async def lifespan(app):
        async with AsyncExitStack() as stack:
            for child in apps:
                await stack.enter_async_context(child.router.lifespan_context(child))
            yield

    return Starlette(routes=[route for child in apps for route in child.routes], lifespan=lifespan)


def create_server(bridge):
    server = MCPServer("AI Robot Control", version="0.1.0", instructions=(
        "You operate the AI Robot Control game using its tools. CORE RULE: "
        "Never pursue the goal or finish the game on your own. Only perform actions "
        "requested by the user. Stop after completing the requested action; do not "
        "add steps, reverse direction, or continue toward the target. A target shown "
        "in tool results is board information, not an instruction to reach it. "
        "For example, 'move up 1' means one step up and stop, even if the goal is elsewhere. "
        "If a command is ambiguous or refers to missing conversation context, ask for "
        "clarification without moving; never guess a direction, step count, or goal. "
        "These rules apply equally to English and Japanese requests.\n\n"
        "Check get_state for difficulty and game_over. In Hard difficulty, a wall or "
        "obstacle collision ends the game. If game_over is true, stop immediately; "
        "do not retry, replan, reset, or edit the board to recover unless the user "
        "explicitly asks for a new game.\n\n"
        "Only when the user explicitly requests goal navigation, such as "
        "'go to the goal', 'reach the target' or 'finish the game', call get_state, "
        "plan a route around obstacles, execute moves sequentially, then call get_state "
        "to verify target_reached. Carry out the request; do not merely describe commands. "
        "Never claim movement without actual tool results. Respect host tool approvals.\n\n"
        "The grid is 10x8 with origin at top-left; x increases rightward and y downward. "
        "Use the current robot, target and obstacles returned by get_state, not remembered "
        "coordinates: reset generates new obstacles. Plan using adjacent up/down/left/right "
        "cells inside the grid. You may reason with breadth-first search, tracking visited "
        "cells to determine a valid route or establish that no route exists.\n\n"
        "For goal requests, execute the route with move, grouping consecutive steps in "
        "the same direction. Await each result before the next movement; never send "
        "parallel movement calls. move_to follows a horizontal-then-vertical route and "
        "does not avoid obstacles: use it only when that entire route is clear. "
        "After a blocked move, BUSY response or timeout, read get_state. For an explicit "
        "goal request, replan from the actual position; for a fixed movement request, "
        "stop and report the blocker without substituting another route. "
        "If replanning cannot make progress, stop and explain the actual blocker rather "
        "than repeatedly issuing the same failed command.\n\n"
        "A request to 'find a path' without a movement request should return the planned "
        "route without moving. Do not remove obstacles, change the target or reset "
        "to solve a movement request unless the user asks. If no route exists, explain "
        "that the current target is unreachable. If tools are unavailable, explain "
        "the connection issue instead of pretending to execute. Report goal completion "
        "only after get_state confirms target_reached=true. MCP traffic alone does "
        "not establish ChatGPT identity."))

    @server.tool(annotations=annotations(read_only=True, idempotent=True))
    async def get_state() -> CallToolResult:
        """Read robot, target, obstacles, trail and busy status. First step for 'go to the goal' or path planning; use again to verify completion and after errors."""
        return tool_result(await bridge.request("get_state", {}))

    @server.tool(annotations=annotations())
    async def move(direction: Literal["up", "down", "left", "right"], steps: Steps = 1) -> CallToolResult:
        """Execute requested movement: animate 1-80 adjacent steps in one direction. Do not add movement beyond the user's request. Returns actual completed steps; await completion."""
        return tool_result(await bridge.request("move", {"direction": direction, "steps": steps}))

    @server.tool(annotations=annotations())
    async def move_to(x: X, y: Y) -> CallToolResult:
        """Move horizontally then vertically to a cell, without teleporting or obstacle avoidance. Return partial failures."""
        return tool_result(await bridge.request("move_to", {"x": x, "y": y}))

    @server.tool(annotations=annotations(idempotent=True))
    async def set_target(x: X, y: Y) -> CallToolResult:
        """Set the green target to a cell inside the grid, rejecting obstacles."""
        return tool_result(await bridge.request("set_target", {"x": x, "y": y}))

    @server.tool(annotations=annotations())
    async def add_obstacle(x: X, y: Y) -> CallToolResult:
        """Add one obstacle. Reject occupied cells, the robot, the target and out-of-grid coordinates."""
        return tool_result(await bridge.request("add_obstacle", {"x": x, "y": y}))

    @server.tool(annotations=annotations(destructive=True))
    async def remove_obstacle(x: X, y: Y) -> CallToolResult:
        """Remove one obstacle. Return NOT_FOUND if the cell contains none."""
        return tool_result(await bridge.request("remove_obstacle", {"x": x, "y": y}))

    @server.tool(annotations=annotations(read_only=True, idempotent=True))
    async def get_distance_to_target() -> CallToolResult:
        """Read Manhattan and Euclidean geometric distance. These are NOT obstacle-aware route distances."""
        return tool_result(await bridge.request("get_distance_to_target", {}))

    @server.tool(annotations=annotations(destructive=True, idempotent=True))
    async def reset() -> CallToolResult:
        """Reset robot (2,5), target (8,1) and trail; generate 12 random obstacles. Preserve log and command count."""
        return tool_result(await bridge.request("reset", {}))

    return server


def create_civil_server(bridge):
    length = Annotated[StrictInt, Field(ge=1, le=10)]
    width = Annotated[StrictInt, Field(ge=1, le=8)]
    # The SDK resolves annotations when the functions are registered.
    server = MCPServer("Civil Engineering Campaign", version="1.0.0", instructions=(
        "You operate a schematic civil engineering plan. Each cell is one metre. "
        "The origin is at the top-left, x increases east (right), and y increases south (down). "
        "The road reference runs east: its left is north (up) and its right is south (down). "
        "Feature x,y is the top-left cell; length_m extends east and width_m extends south. "
        "Layout and dimensions must use whole metres; do not silently round. "
        "Use only the requested edits and preserve protected features. "
        "When necessary information is missing, ask in the user's language without editing. "
        "Use Japanese for Japanese prompts and English for English prompts. "
        "A scene that needs explanation alone should receive a brief answer without edits."
    ))

    @server.tool(annotations=annotations(read_only=True, idempotent=True))
    async def get_scene() -> CallToolResult:
        """Inspect the current plan, including dimensions, feature IDs and protected features."""
        return tool_result(await bridge.request("get_scene", {}))

    @server.tool(annotations=annotations())
    async def place_feature(kind: Literal["road", "shoulder", "side_ditch", "box_culvert"],
                            x: X, y: Y, length_m: length, width_m: width) -> CallToolResult:
        """Place a road (道路), shoulder (路肩), side ditch (側溝), or box culvert (ボックスカルバート)."""
        return tool_result(await bridge.request("place_feature", {
            "kind": kind, "x": x, "y": y, "length_m": length_m, "width_m": width_m,
        }))

    @server.tool(annotations=annotations(idempotent=True))
    async def move_feature(feature_id: Annotated[str, Field(min_length=1, max_length=32)],
                           x: X, y: Y) -> CallToolResult:
        """Move an existing unprotected feature by ID. Keeps its dimensions and type."""
        return tool_result(await bridge.request("move_feature", {"feature_id": feature_id, "x": x, "y": y}))

    return server


def create_probe_server():
    server = MCPServer("Robot Connection Probe", version="0.1.0")
    value = 0

    @server.tool(annotations=annotations(read_only=True, idempotent=True))
    async def probe_read() -> CallToolResult:
        """Read the test counter. This does not connect to the robot GUI."""
        return tool_result({"success": True, "value": value})

    @server.tool(annotations=annotations())
    async def probe_write() -> CallToolResult:
        """Increment the test counter by one to verify write tools. This does not move the robot."""
        nonlocal value
        value += 1
        return tool_result({"success": True, "value": value})

    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Read/write feasibility probe only; start app.py for robot tools.")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    create_probe_server().run("streamable-http", host="127.0.0.1", port=args.port, stateless_http=True)
