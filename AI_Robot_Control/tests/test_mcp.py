import asyncio
import unittest
from mcp.types import CallToolResult

from mcp_server import CommandBridge, create_server, create_probe_server
from robot import RobotController


class MCPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bridge = CommandBridge()
        self.frames = []
        self.robot = RobotController(lambda ms, fn: self.frames.append(fn),
                                     lambda *args: None, lambda *args: None)
        self.robot.obstacles.clear()  # These tests define their own obstacle positions.
        self.server = create_server(self.bridge)

    async def call(self, name, args):
        task = asyncio.create_task(self.server.call_tool(name, args))
        for _ in range(200):
            self.bridge.drain(self.robot)
            if self.frames:
                self.frames.pop(0)()
            await asyncio.sleep(0)
            if task.done():
                result = await task
                assert isinstance(result, CallToolResult)
                assert result.structured_content is not None
                return result
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.fail("Tool failed to finish")

    async def test_probe_read_write(self):
        probe = create_probe_server()
        before = await probe.call_tool("probe_read", {})
        write = await probe.call_tool("probe_write", {})
        after = await probe.call_tool("probe_read", {})
        assert isinstance(before, CallToolResult) and before.structured_content is not None
        assert isinstance(write, CallToolResult) and write.structured_content is not None
        assert isinstance(after, CallToolResult) and after.structured_content is not None
        self.assertEqual(before.structured_content["value"], 0)
        self.assertEqual(write.structured_content["value"], 1)
        self.assertEqual(after.structured_content["value"], 1)

    async def test_tools_annotations_and_actual_shared_state(self):
        tools = await self.server.list_tools()
        self.assertEqual(len(tools), 8)
        for tool in tools:
            assert tool.annotations is not None
            self.assertFalse(tool.annotations.open_world_hint)
            self.assertEqual(tool.annotations.read_only_hint,
                             tool.name in ("get_state", "get_distance_to_target"))
        movement = await self.call("move", {"direction": "right", "steps": 3})
        self.assertEqual(movement.structured_content["robot"], {"x": 5, "y": 5})
        state = await self.call("get_state", {})
        self.assertEqual(state.structured_content["robot"], self.robot.state()["robot"])

    async def test_tool_error_is_marked_as_error(self):
        await self.call("add_obstacle", {"x": 3, "y": 5})
        result = await self.call("move", {"direction": "right"})
        self.assertTrue(result.is_error)
        self.assertEqual(result.structured_content["completed_steps"], 0)

    async def test_hard_mode_collision_reaches_mcp_and_blocks_later_moves(self):
        self.robot.hard_mode = True
        result = await self.call("move", {"direction": "left", "steps": 3})
        self.assertTrue(result.is_error)
        self.assertTrue(result.structured_content["game_over"])
        self.assertEqual(result.structured_content["completed_steps"], 2)
        blocked = await self.call("move", {"direction": "right"})
        self.assertEqual(blocked.structured_content["error_code"], "GAME_OVER")
        state = await self.call("get_state", {})
        self.assertTrue(state.structured_content["game_over"])
        self.assertEqual(state.structured_content["difficulty"], "Hard")

    async def test_guard_can_reject_external_commands_before_state_changes(self):
        sources = []
        def guard(name, args, source):
            sources.append(source)
            return "A scored mission is running."
        self.robot.command_guard = guard
        result = await self.call("move", {"direction": "right"})
        self.assertEqual(sources, ["MCP"])
        self.assertTrue(result.is_error)
        self.assertEqual(result.structured_content["error_code"], "MISSION_ACTIVE")
        self.assertEqual(self.robot.position, (2, 5))

    async def test_canceled_queued_request_does_not_execute(self):
        task = asyncio.create_task(self.bridge.request("reset", {}))
        await asyncio.sleep(0)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.bridge.drain(self.robot)
        self.assertEqual(self.robot.successful_commands, 0)

    async def test_shutdown_completes_pending_requests(self):
        task = asyncio.create_task(self.bridge.request("get_state", {}))
        await asyncio.sleep(0)
        self.bridge.close()
        result = await task
        self.assertEqual(result["error_code"], "APP_CLOSED")
        self.assertEqual((await self.bridge.request("reset", {}))["error_code"], "APP_CLOSED")


if __name__ == "__main__":
    unittest.main()
