import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from local_qwen import QwenAgent
from mcp_server import CommandBridge, create_server
from robot import RobotController
from mcp.server.mcpserver.exceptions import ToolError
from test_model_settings import gguf


def reply(name=None, args="{}", content=None):
    message = {"role": "assistant", "content": content}
    if name:
        message["tool_calls"] = [{"id": "call_1", "type": "function",
                                  "function": {"name": name, "arguments": args}}]
    return {"choices": [{"message": message, "finish_reason": "stop"}]}


class QwenTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fixture_folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.fixture_folder.cleanup)
        default = gguf(Path(self.fixture_folder.name) / 'default.gguf', **{
            'general.name': 'Fixture', 'general.architecture': 'qwen35',
            'general.file_type': 15, 'tokenizer.chat_template': '{{tools}}'})
        weights = patch('local_qwen.WEIGHTS', default)
        weights.start()
        self.addCleanup(weights.stop)
        self.bridge = CommandBridge()
        self.frames, self.events = [], []
        self.robot = RobotController(lambda ms, fn: self.frames.append(fn),
                                     lambda *a: None, lambda *a: None)
        self.robot.obstacles.clear()
        self.agent = QwenAgent(create_server(self.bridge),
                               lambda kind, text: self.events.append((kind, text)))
        self.agent.model = "qwen-test"

    async def drive(self):
        task = asyncio.create_task(self.agent.run("Move three steps right"))
        for _ in range(4000):
            self.bridge.drain(self.robot)
            if self.frames:
                self.frames.pop(0)()
            await asyncio.sleep(.001)
            if task.done():
                return await task
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.fail("Qwen worker did not finish")

    def test_selected_weights_are_loaded_and_provenance_has_no_path(self):
        process = Mock()
        process.poll.return_value = None
        with tempfile.TemporaryDirectory() as folder:
            selected = gguf(Path(folder) / 'other model.gguf', **{
                'general.name': 'Other', 'general.architecture': 'example',
                'general.file_type': 7, 'tokenizer.chat_template': '{{tools}}'})
            agent = QwenAgent(self.agent.server, self.agent.emit, weights=selected)
            with patch('local_qwen.SERVER', selected), patch('local_qwen.LOG', Path(folder) / 'server.log'), patch(
                'local_qwen.socket.create_connection', side_effect=ConnectionRefusedError), patch(
                'local_qwen.subprocess.Popen', return_value=process) as launch, patch(
                'local_qwen.urllib.request.urlopen') as health:
                health.return_value.__enter__.return_value.read.return_value = b'{"status":"ok"}'
                agent.start()
                args = launch.call_args.args[0]
                self.assertEqual(args[args.index('--model') + 1], str(selected.resolve()))
                provenance = agent.provenance()
                self.assertEqual(provenance['quantization'], 'Q8_0')
                self.assertEqual(len(provenance['sha256']), 64)
                self.assertNotIn(str(Path(folder)), str(provenance))
                provenance['settings']['temperature'] = 99
                self.assertEqual(agent.provenance()['settings']['temperature'], 0)
                selected.write_bytes(selected.read_bytes() + b'changed')
                with self.assertRaisesRegex(RuntimeError, 'changed'):
                    agent.start()
                self.assertIsNone(agent.provenance())
                agent.close()

    def test_switch_rejects_active_operation_and_clears_loaded_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            selected = gguf(Path(folder) / 'new.gguf')
            process = Mock()
            process.poll.return_value = None
            self.agent.process = process
            self.agent.operation_lock.acquire()
            try:
                with self.assertRaisesRegex(RuntimeError, 'busy'):
                    self.agent.select_model(selected)
            finally:
                self.agent.operation_lock.release()
            process.terminate.assert_not_called()
            self.agent.select_model(selected)
            process.terminate.assert_called_once()
            self.assertIsNone(self.agent.provenance())
            self.assertEqual(self.agent.weights, selected.resolve())

    def test_changed_bytes_are_detected_even_when_all_file_timestamps_collide(self):
        from model_settings import file_identity
        process = Mock()
        process.poll.return_value = None
        with tempfile.TemporaryDirectory() as folder:
            selected = gguf(Path(folder) / 'model.gguf', **{'general.file_type': 15})
            identity = file_identity(selected)
            agent = QwenAgent(self.agent.server, self.agent.emit, weights=selected)
            with patch('local_qwen.SERVER', selected), patch('local_qwen.LOG', Path(folder) / 'server.log'), patch(
                'local_qwen.file_identity', return_value=identity), patch(
                'model_settings.file_identity', return_value=identity), patch(
                'local_qwen.socket.create_connection', side_effect=ConnectionRefusedError), patch(
                'local_qwen.subprocess.Popen', return_value=process) as launch, patch(
                'local_qwen.urllib.request.urlopen') as health:
                health.return_value.__enter__.return_value.read.return_value = b'{"status":"ok"}'
                agent.start()
                gguf(selected, **{'general.file_type': 7})
                with self.assertRaisesRegex(RuntimeError, 'changed'):
                    agent.start()
                self.assertIsNone(agent.provenance())
                self.assertEqual(launch.call_count, 1)

    async def test_model_calls_move_on_real_controller_and_reports_answer(self):
        with patch("local_qwen.predict", side_effect=[
            reply("get_state"), reply("move", '{"direction":"right","steps":3}'),
            reply("get_state"), reply(content="Robot is at (5, 5).")]):
            await self.drive()
        self.assertEqual(self.robot.position, (5, 5))
        self.assertIn(("answer", "Robot is at (5, 5)."), self.events)

    async def test_hard_mode_collision_stops_model_before_it_can_retry(self):
        self.robot.hard_mode = True
        self.robot.obstacles.add((3, 5))
        with patch("local_qwen.predict", side_effect=[
            reply("move", '{"direction":"right","steps":3}'),
            reply("reset")]) as predict:
            await self.drive()
        self.assertEqual(predict.call_count, 1)
        self.assertTrue(self.robot.game_over)
        self.assertEqual(self.robot.position, (2, 5))

    async def test_core_rule_is_sent_to_model_before_user_command(self):
        def clarify(model, messages, tools):
            self.assertEqual(messages[0]["role"], "system")
            instructions = messages[0]["content"]
            self.assertIn("Never pursue the goal or finish the game on your own", instructions)
            self.assertIn("Stop after completing the requested action", instructions)
            self.assertIn("ask for clarification without moving", instructions)
            self.assertIn("English and Japanese", instructions)
            return reply(content="Which move should I repeat?")

        with patch("local_qwen.predict", side_effect=clarify):
            await self.agent.run("now again same move")
        self.assertTrue(self.bridge.commands.empty())
        self.assertEqual(self.robot.position, (2, 5))

    def test_preparation_failure_has_path_free_error_and_unavailable_event(self):
        with tempfile.TemporaryDirectory() as folder:
            agent = QwenAgent(self.agent.server, self.agent.emit,
                              weights=Path(folder) / 'private folder' / 'missing.gguf')
            agent.execute('Move', attempt_id=12)
            errors = [text for kind, text in self.events if kind == 'error']
            self.assertTrue(errors)
            self.assertNotIn(folder, str(errors))
            self.assertIn('unavailable', [kind for kind, _ in self.events])
            self.assertNotIn('prepared', [kind for kind, _ in self.events])

    async def test_qwen_source_is_preserved_at_controller_guard(self):
        sources = []
        self.robot.command_guard = lambda name, args, source: sources.append(source)
        with patch("local_qwen.predict", side_effect=[reply("get_state"), reply(content="Read.")]):
            await self.drive()
        self.assertEqual(sources, ["QWEN"])

    async def test_schema_rejected_tool_does_not_claim_observed_support(self):
        self.agent._provenance = {'tool_support': 'unverified'}
        with patch('local_qwen.predict', side_effect=[
            reply('move', '{"direction":"invalid"}'), reply(content='Could not move.')]):
            with self.assertRaises(ToolError):
                await self.drive()
        self.assertEqual(self.agent.provenance()['tool_support'], 'unverified')
        self.assertEqual(self.robot.position, (2, 5))

    def test_file_changed_during_port_check_is_not_launched(self):
        with tempfile.TemporaryDirectory() as folder:
            selected = gguf(Path(folder) / 'model.gguf')
            agent = QwenAgent(self.agent.server, self.agent.emit, weights=selected)
            def changed(*args, **kwargs):
                selected.write_bytes(selected.read_bytes() + b'change')
                raise ConnectionRefusedError()
            with patch('local_qwen.SERVER', selected), patch(
                'local_qwen.socket.create_connection', side_effect=changed), patch(
                'local_qwen.subprocess.Popen') as launch:
                with self.assertRaisesRegex(RuntimeError, 'changed'):
                    agent.start()
                launch.assert_not_called()

    async def test_unlisted_tool_is_rejected_without_state_change(self):
        with patch("local_qwen.predict", return_value=reply("run_shell")):
            with self.assertRaisesRegex(ValueError, "unavailable tool"):
                await self.drive()
        self.assertEqual(self.robot.position, (2, 5))

    async def test_stop_during_model_response_prevents_movement(self):
        def stop_then_reply(*args):
            self.agent.cancelled.set()
            return reply("move", '{"direction":"right","steps":3}')
        with patch("local_qwen.predict", side_effect=stop_then_reply):
            await self.drive()
        self.assertEqual(self.robot.position, (2, 5))

    async def test_stop_cancels_queued_game_command(self):
        with patch("local_qwen.predict", return_value=reply("move", '{"direction":"right"}')):
            task = asyncio.create_task(self.agent.run("Move right"))
            for _ in range(100):
                if not self.bridge.commands.empty():
                    break
                await asyncio.sleep(.01)
            self.assertFalse(self.bridge.commands.empty())
            self.agent.cancelled.set()
            await asyncio.wait_for(task, 2)
            self.bridge.drain(self.robot)
        self.assertEqual(self.robot.position, (2, 5))

    async def test_truncated_response_is_an_error_not_a_success_answer(self):
        response = reply(content="I moved the robot")
        response["choices"][0]["finish_reason"] = "length"
        with patch("local_qwen.predict", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "response limit"):
                await self.drive()
        self.assertEqual(self.robot.position, (2, 5))
        self.assertFalse(any(kind == "answer" for kind, _ in self.events))

    def test_startup_launches_owned_runner_once_and_reuses_it(self):
        process = Mock()
        process.poll.return_value = None
        with tempfile.TemporaryDirectory() as folder, patch("local_qwen.LOG", Path(folder) / "server.log"), patch(
            "local_qwen.Path.is_file", return_value=True), patch(
            "local_qwen.socket.create_connection", side_effect=ConnectionRefusedError), patch(
            "local_qwen.urllib.request.urlopen") as health, patch(
            "local_qwen.subprocess.Popen", return_value=process) as launch:
            health.return_value.__enter__.return_value.read.return_value = b'{"status":"ok"}'
            self.agent.start()
            self.agent.start()
            self.assertEqual(launch.call_count, 1)
            args = launch.call_args.args[0]
            self.assertTrue(args[0].endswith("llama-server.exe"))
            self.assertIn("127.0.0.1", args)
            self.assertIn("4096", args)
            self.assertEqual(args[args.index("--flash-attn") + 1], "off")
            self.assertFalse(any("lmstudio" in arg.lower() for arg in args))
            self.agent.close()
        self.assertEqual(self.agent.model, "qwen35-game")
        process.terminate.assert_called_once()
        self.assertTrue(any(kind == "ready" for kind, _ in self.events))

    def test_missing_runner_does_not_launch_anything(self):
        with patch("local_qwen.Path.is_file", return_value=False), patch("local_qwen.subprocess.Popen") as launch:
            with self.assertRaisesRegex(RuntimeError, "llama-server"):
                self.agent.start()
        launch.assert_not_called()

    def test_occupied_port_does_not_launch_or_stop_another_service(self):
        with patch("local_qwen.Path.is_file", return_value=True), patch(
            "local_qwen.socket.create_connection"), patch("local_qwen.subprocess.Popen") as launch:
            with self.assertRaisesRegex(RuntimeError, "8081.*in use"):
                self.agent.start()
            self.agent.close()
        launch.assert_not_called()

    def test_runner_exit_is_reported_with_log_location(self):
        process = Mock()
        process.poll.return_value = 1
        process.returncode = 1
        with tempfile.TemporaryDirectory() as folder, patch("local_qwen.LOG", Path(folder) / "server.log"), patch(
            "local_qwen.Path.is_file", return_value=True), patch(
            "local_qwen.socket.create_connection", side_effect=ConnectionRefusedError), patch(
            "local_qwen.subprocess.Popen", return_value=process):
            with self.assertRaisesRegex(RuntimeError, "exit code 1.*server.log"):
                self.agent.start()
        self.assertFalse(self.agent.cancelled.is_set(), "A runner error must not be mislabeled as user cancellation")

    def test_close_during_startup_prevents_ready_and_stops_owned_runner(self):
        process = Mock()
        process.poll.return_value = None
        def cancel(*args, **kwargs):
            self.agent.close()
            raise ConnectionRefusedError()
        with tempfile.TemporaryDirectory() as folder, patch("local_qwen.LOG", Path(folder) / "server.log"), patch(
            "local_qwen.Path.is_file", return_value=True), patch(
            "local_qwen.socket.create_connection", side_effect=ConnectionRefusedError), patch(
            "local_qwen.urllib.request.urlopen", side_effect=cancel), patch(
            "local_qwen.subprocess.Popen", return_value=process):
            with self.assertRaisesRegex(RuntimeError, "stopped"):
                self.agent.start()
        process.terminate.assert_called_once()
        self.assertFalse(any(kind == "ready" for kind, _ in self.events))


if __name__ == "__main__":
    unittest.main()
