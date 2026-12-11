from pathlib import Path
import queue
import gc
import socket
import tempfile
import time
import threading
import weakref
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from app import RobotApp
from test_model_settings import gguf
from model_settings import load_selection
from missions import MISSIONS, load_results


class ModelControlTests(unittest.TestCase):
    def test_loading_or_running_rejects_second_loader(self):
        app = RobotApp.__new__(RobotApp)
        app.closing = False
        app.model_loading = True
        app.qwen_busy = False
        app.controller = Mock(busy=False)
        app.log = Mock()
        app.refresh_models()
        app.log.assert_called_once()

    def test_stale_model_events_are_ignored(self):
        app = RobotApp.__new__(RobotApp)
        app.model_generation = 3
        self.assertFalse(app.accept_model_event(('ready', 'old', 2)))
        self.assertTrue(app.accept_model_event(('ready', 'new', 3)))
        self.assertTrue(app.accept_model_event(('ready', 'legacy test')))


class ModelDesktopTests(unittest.TestCase):
    def tearDown(self):
        # Destroyed Tk cycles must be collected on the Tk thread between windows.
        gc.collect()

    def test_closed_window_is_not_retained_by_catalog_worker(self):
        entered, release = threading.Event(), threading.Event()
        with tempfile.TemporaryDirectory() as folder:
            model = gguf(Path(folder) / 'model.gguf')
            def inspect(path):
                entered.set()
                release.wait(5)
                return {'path': model, 'name': 'Test', 'architecture': 'test',
                        'named': True, 'quantization': 'unknown'}
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            with patch('app.MODEL_DIRECTORY', Path(folder)), patch(
                'app.SETTINGS', Path(folder) / 'settings.json'), patch('app.inspect_model', side_effect=inspect):
                root = tk.Tk()
                app = RobotApp(root, port, start_qwen=False)
                self.assertTrue(entered.wait(2))
                worker = next(t for t in threading.enumerate() if t.name == 'model-loader')
                reference = weakref.ref(app)
                app.close()
                app.server_thread.join(timeout=3)
                del app
                try:
                    gc.collect()
                    self.assertIsNone(reference(), 'Background catalog worker must not retain Tk widgets')
                finally:
                    held = reference()  # Keep cleanup on this thread even when the assertion fails.
                    release.set()
                    worker.join(timeout=5)
                    del held

    def test_closed_window_is_not_retained_by_command_worker(self):
        entered, release = threading.Event(), threading.Event()
        with tempfile.TemporaryDirectory() as folder, patch('app.MODEL_DIRECTORY', Path(folder)), patch(
            'app.SETTINGS', Path(folder) / 'settings.json'):
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            root = tk.Tk()
            app = RobotApp(root, port, start_qwen=False)
            deadline = time.monotonic() + 3
            while app.model_loading and time.monotonic() < deadline:
                root.update()
                time.sleep(.01)
            agent = app.qwen
            def predict(*args):
                entered.set()
                release.wait(5)
                return {'choices': [{'message': {'role': 'assistant', 'content': 'Stopped.'},
                                     'finish_reason': 'stop'}]}
            with patch.object(agent, 'start'), patch('local_qwen.predict', side_effect=predict):
                agent.model = 'fixture'
                app.begin_qwen('Read state')
                self.assertTrue(entered.wait(2))
                worker = next(t for t in threading.enumerate() if t.name == 'qwen-command')
                reference = weakref.ref(app)
                app.close()
                app.server_thread.join(timeout=3)
                del app
                try:
                    gc.collect()
                    self.assertIsNone(reference(), 'Command worker must not retain a closed Tk window')
                finally:
                    held = reference()
                    release.set()
                    worker.join(timeout=5)
                    del held

    def test_close_does_not_wait_for_runner_termination_on_tk_thread(self):
        entered, release = threading.Event(), threading.Event()
        with tempfile.TemporaryDirectory() as folder, patch('app.MODEL_DIRECTORY', Path(folder)), patch(
            'app.SETTINGS', Path(folder) / 'settings.json'):
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            root = tk.Tk()
            app = RobotApp(root, port, start_qwen=False)
            def slow_close():
                entered.set()
                release.wait(2)
            try:
                with patch.object(app.qwen, 'close', side_effect=slow_close):
                    before = time.monotonic()
                    app.close()
                    self.assertLess(time.monotonic() - before, .5)
                    self.assertTrue(entered.wait(1))
            finally:
                release.set()
                app.server_thread.join(timeout=3)

    def test_missing_default_does_not_automatically_load_another_model(self):
        with tempfile.TemporaryDirectory() as folder, patch('app.MODEL_DIRECTORY', Path(folder)), patch(
            'app.SETTINGS', Path(folder) / 'settings.json'), patch('app.WEIGHTS', Path(folder) / 'absent.gguf'):
            gguf(Path(folder) / 'unrelated.gguf')
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            root = tk.Tk()
            with patch('local_qwen.QwenAgent.start') as start:
                app = RobotApp(root, port)
                try:
                    deadline = time.monotonic() + 3
                    while app.model_loading and time.monotonic() < deadline:
                        root.update()
                        time.sleep(.01)
                    self.assertFalse(app.model_loading)
                    start.assert_not_called()
                    self.assertFalse(app.qwen_ready)
                finally:
                    app.close()
                    app.server_thread.join(timeout=3)

    def test_close_before_preparation_keeps_saved_provenance_unknown(self):
        entered, release = threading.Event(), threading.Event()
        with tempfile.TemporaryDirectory() as folder, patch('app.MODEL_DIRECTORY', Path(folder)), patch(
            'app.SETTINGS', Path(folder) / 'settings.json'), patch('app.HISTORY', Path(folder) / 'history.jsonl'):
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            root = tk.Tk()
            app = RobotApp(root, port, start_qwen=False)
            deadline = time.monotonic() + 3
            while app.model_loading and time.monotonic() < deadline:
                root.update()
                time.sleep(.01)
            def prepare():
                entered.set()
                release.wait(5)
            try:
                app.qwen_ready = True
                app.qwen._provenance = {'sha256': 'stale previous identity'}
                app.run_mission()
                app.command.set(MISSIONS[0]['prompts']['EN'])
                with patch.object(app.qwen, 'start', side_effect=prepare), patch('local_qwen.predict') as predict:
                    app.send_qwen()
                    self.assertTrue(entered.wait(2))
                    self.assertIsNone(app.attempt['metadata']['provenance'])
                    app.close()
                    saved = load_results(app.history_path)[0][-1]
                    self.assertEqual(saved['status'], 'closed')
                    self.assertIsNone(saved['provenance'])
                    worker = next(t for t in threading.enumerate() if t.name == 'qwen-command')
                    release.set()
                    worker.join(timeout=5)
                    predict.assert_not_called()
            finally:
                release.set()
                if not app.closing:
                    app.close()
                app.server_thread.join(timeout=3)

    def test_preparation_failure_disables_send_and_saves_path_free_error(self):
        with tempfile.TemporaryDirectory() as folder, patch('app.MODEL_DIRECTORY', Path(folder)), patch(
            'app.SETTINGS', Path(folder) / 'settings.json'), patch('app.HISTORY', Path(folder) / 'history.jsonl'):
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            root = tk.Tk()
            app = RobotApp(root, port, start_qwen=False)
            try:
                deadline = time.monotonic() + 3
                while app.model_loading and time.monotonic() < deadline:
                    root.update()
                    time.sleep(.01)
                app.qwen_ready = True
                app.run_mission()
                app.command.set(MISSIONS[0]['prompts']['EN'])
                with patch.object(app.qwen, 'start', side_effect=FileNotFoundError(
                    2, 'Model file not found', str(Path(folder) / 'private' / 'weights.gguf'))):
                    app.send_qwen()
                    deadline = time.monotonic() + 3
                    while app.qwen_busy and time.monotonic() < deadline:
                        root.update()
                        time.sleep(.01)
                self.assertFalse(app.qwen_busy)
                self.assertFalse(app.qwen_ready)
                self.assertEqual(str(app.send_button['state']), 'disabled')
                result = load_results(app.history_path)[0][-1]
                self.assertEqual(result['status'], 'error')
                self.assertNotIn(folder, result['error'])
                self.assertIsNone(result['provenance'])
            finally:
                app.close()
                app.server_thread.join(timeout=3)

    def test_browse_catalog_bits_busy_guard_and_no_automatic_start(self):
        with tempfile.TemporaryDirectory() as folder:
            one = gguf(Path(folder) / 'one.gguf', **{
                'general.name': 'Example', 'general.architecture': 'example', 'general.file_type': 15})
            two = gguf(Path(folder) / '\u65e5\u672c\u8a9e Q8.gguf', **{
                'general.name': 'Example', 'general.architecture': 'example', 'general.file_type': 7})
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            root = tk.Tk()
            app = None
            try:
                with patch('app.SETTINGS', Path(folder) / 'settings.json'), patch(
                    'app.MODEL_DIRECTORY', Path(folder)), patch('app.WEIGHTS', two), patch('local_qwen.QwenAgent.start') as start:
                    app = RobotApp(root, port, start_qwen=False)
                    deadline = time.monotonic() + 5
                    while app.model_loading and time.monotonic() < deadline:
                        root.update()
                        time.sleep(.01)
                    root.update()
                    self.assertFalse(app.model_loading)
                    self.assertEqual(len(app.model_selector['values']), 1)
                    self.assertEqual(len(app.bit_selector['values']), 2)
                    self.assertEqual(set(app.variant_files.values()), {one.resolve(), two.resolve()})
                    self.assertEqual(app.variant_files[app.bit_choice.get()], two.resolve())
                    start.assert_not_called()
                    with patch('app.filedialog.askopenfilename', return_value=str(two)):
                        app.choose_model_file()
                    deadline = time.monotonic() + 5
                    while app.model_loading and time.monotonic() < deadline:
                        root.update()
                        time.sleep(.01)
                    self.assertEqual(app.variant_files[app.bit_choice.get()], two.resolve())
                    start.assert_not_called()
                    start.side_effect = lambda: app.qwen.emit('ready', 'Example / Q8 ready')
                    app.load_selected_model()
                    deadline = time.monotonic() + 5
                    while (app.model_loading or not app.qwen_ready) and time.monotonic() < deadline:
                        root.update()
                        time.sleep(.01)
                    self.assertTrue(app.qwen_ready)
                    self.assertEqual(app.qwen.weights, two.resolve())
                    self.assertEqual(load_selection(Path(folder) / 'settings.json'), two.resolve())
                    app.comparison.set('Matched old model')
                    app.selection_changed()
                    self.assertNotIn('Matched old model', app.comparison.get())
                    app.comparison.set('Matched old task')
                    app.update_mission_prompt()
                    self.assertNotIn('Matched old task', app.comparison.get())
                    app.qwen_ready = True
                    app.qwen_events.put(('unavailable', 'Reload required', app.model_generation))
                    app.poll()
                    self.assertFalse(app.qwen_ready)
                    self.assertEqual(str(app.send_button['state']), 'disabled')
                    root.geometry('1000x900')
                    root.update()
                    controls = app.canvas.master.winfo_children()[1]
                    bottom = controls.winfo_rooty() + controls.winfo_height()
                    for widget in controls.winfo_children():
                        self.assertLessEqual(widget.winfo_rooty() + widget.winfo_height(), bottom,
                                             'Manual controls must fit at minimum window size')
                    app.qwen_busy = True
                    app.load_selected_model()
                    start.assert_called_once()
                    app.qwen_busy = False
                    app.qwen.cancelled.set()
            finally:
                if app:
                    app.close()
                    app.server_thread.join(timeout=3)
                else:
                    root.destroy()
