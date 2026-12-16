from collections import Counter
from dataclasses import astuple, replace
import gc
import json
from pathlib import Path
import socket
import tempfile
import time
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch

from app import RobotApp, configure_style
from object_lab import Studio, load_history
from object_mesh import export_text, mesh
from objects3d import CHALLENGES, SHAPES, Part, apply_edit, checks, object_prompt, parse_parts

# Known geometry for testing the checks and exports. The game has no access to these fixtures.
EXAMPLES = {
    "Tree": [
        Part("trunk", "cylinder_z", 0, 0, 0, 400, 400, 2000),
        Part("branch", "cylinder_x", 0, 0, 1820, 1680, 160, 160),
        Part("crown", "ellipsoid", 0, 0, 2000, 3200, 3000, 3000),
        Part("leaves_1", "ellipsoid", -800, 0, 1650, 1500, 1780, 2050),
        Part("leaves_2", "ellipsoid", 780, 0, 1850, 1560, 1640, 1800),
        Part("leaves_3", "ellipsoid", 0, -650, 2060, 1760, 1600, 1900),
    ],
    "House": [
        Part("body", "box", 0, 0, 0, 8000, 6000, 3000),
        Part("roof", "gable", 0, 0, 3000, 8500, 6500, 2000),
        Part("door", "box", 0, -3000, 0, 900, 140, 2100),
        Part("window_1", "box", -2200, -3000, 900, 1600, 120, 1300),
        Part("window_2", "box", 2200, -3000, 900, 1600, 120, 1300),
        Part("chimney", "box", 2300, 1300, 3300, 640, 680, 1550),
        Part("step", "box", 0, -3360, 0, 1500, 720, 140),
    ],
    "Car": [
        Part("body", "box", 0, 0, 320, 4200, 1800, 590),
        Part("cabin", "box", -160, 0, 910, 2260, 1620, 620),
        Part("windshield", "box", 970, 0, 980, 20, 1480, 480),
        Part("roof", "box", -160, 0, 1530, 2300, 1650, 55),
        *(Part("wheel", "cylinder_y", x, y, 0, 600, 225, 600)
          for x in (-1300, 1300) for y in (-925, 925)),
        *(Part("hub", "cylinder_y", x, y, 140, 320, 30, 320)
          for x in (-1300, 1300) for y in (-1040, 1040)),
        *(Part("light", "box", 2100, y, 620, 50, 365, 160) for y in (-615, 615)),
    ],
}


def reply(kind):
    return json.dumps([astuple(p) for p in EXAMPLES[kind]])


class ObjectTests(unittest.TestCase):
    def test_edits_revalidate_changes_without_mutating_the_original(self):
        original = EXAMPLES["Car"].copy()
        changed = apply_edit('{"remove":[2],"replace":{"1":["base","box",0,0,0,100,200,300]}}', original)
        self.assertEqual(changed[1:], original[2:])
        self.assertEqual(changed[0].name, "base")
        for bad in ('{"remove":[true]}', '{"replace":{"999":[]}}', '{"add":[["fake"]]}',
                    '{"remove":[1],"replace":{"1":[]}}', '{"add":[["bad","box",0,0,0,-1,10,10]]}'):
            with self.assertRaises(ValueError):
                apply_edit(bad, original)
        self.assertEqual(original, EXAMPLES["Car"])

    def test_examples_and_private_checks(self):
        for kind in EXAMPLES:
            for precision in (0, 1):
                parts = parse_parts(reply(kind))
                result = checks(kind, precision, parts)
                self.assertTrue(all(result.values()), (kind, precision, result))
                for task in CHALLENGES[kind][precision]:
                    prompt = object_prompt(task)
                    self.assertNotIn(reply(kind), prompt)
                    self.assertTrue(all(label not in prompt for label in result))
                    self.assertTrue(prompt.endswith(task))
        self.assertNotIn("wheel", object_prompt(CHALLENGES["Car"][0][0]))
        self.assertNotIn("trunk", object_prompt(CHALLENGES["Tree"][0][0]))

    def test_format_and_numeric_bounds(self):
        self.assertEqual(parse_parts("\x60\x60\x60json\n" + reply("House") + "\n\x60\x60\x60"), EXAMPLES["House"])
        part = ["body", "box", 0, 0, 0, 10, 10, 10]
        for bad in ([], [part]*41, [part[:-1]], [["a\n0", *part[1:]]], [["a", "python", *part[2:]]],
                    *[[part[:-1]+[v]] for v in (None, False, -1, 0, 100001, float("nan"), float("inf"))]):
            with self.assertRaises(ValueError):
                parse_parts(json.dumps(bad))
        for bad in ("eval('bad')", "[]", "["*5000, " "*16001):
            with self.assertRaises(ValueError):
                parse_parts(bad)
        self.assertFalse(checks("Custom", False, parse_parts(json.dumps([part]*19)))["Within the 18-part budget"])

    def test_wrong_orientation_and_floating_wheels(self):
        parts = [replace(p, z=300, shape="cylinder_x") if p.name == "wheel" else p for p in EXAMPLES["Car"]]
        result = checks("Car", True, parts)
        self.assertTrue(result["Exactly four wheels"])
        self.assertFalse(result["Round wheels, axles along Y"])
        self.assertFalse(result["All wheels grounded at body sides"])
        self.assertTrue(result["All four wheels Ø600 mm"])

    def test_disconnected_tree_and_flat_door(self):
        tree = [replace(p, z=8000) if p.name == "crown" else p for p in EXAMPLES["Tree"]]
        result = checks("Tree", True, tree)
        self.assertFalse(result["All part bounds connected"])
        self.assertFalse(result["Overall height 5000 mm"])
        house = [replace(p, d=2100, h=100) if p.name == "door" else p for p in EXAMPLES["House"]]
        result = checks("House", True, house)
        self.assertFalse(result["Front door at ground level"])
        self.assertFalse(result["One 900 × 2100 mm door"])

    def test_closed_mesh_and_export_coordinates(self):
        for shape in SHAPES:
            part = Part("a", shape, -10, 20, 0, 4, 6, 8)
            points, faces = mesh(part)
            edges = Counter((f[i-1], f[i]) for f in faces for i in range(len(f)))
            self.assertTrue(all(n == 1 and edges[b, a] == 1 for (a, b), n in edges.items()), shape)
            for axis, (low, high) in zip(zip(*points), [(-12, -8), (17, 23), (0, 8)]):
                self.assertAlmostEqual(min(axis), low)
                self.assertAlmostEqual(max(axis), high)
            self.assertTrue(all(len(f) in (3, 4) for f in faces))
            obj = export_text([part, part], "obj").splitlines()
            indices = [int(v) for line in obj if line.startswith("f ") for v in line.split()[1:]]
            self.assertEqual(set(indices), set(range(1, 2*len(points)+1)))
            dxf = export_text([part], "dxf")
            self.assertTrue(dxf.endswith("0\nEOF\n"))
            entities = dxf.split("\n3DFACE\n")[1:]
            self.assertEqual(len(entities), len(faces))
            for entity, face in zip(entities, faces):
                it = iter(entity.splitlines()[:26])
                codes = dict(zip(it, it))
                for i in range(4):
                    xyz = points[face[min(i, len(face)-1)]]
                    for axis, expected in enumerate(xyz, 1):
                        self.assertAlmostEqual(float(codes[str(axis*10+i)]), expected)


class StudioTests(unittest.TestCase):
    def test_standalone_lab_needs_no_game_and_sends_only_the_selected_design(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = tk.Tk()
        configure_style(root)
        with patch("object_lab.HISTORY", folder/"history.jsonl"), patch("object_lab.SETTINGS", folder/"settings.json"):
            studio = Studio(root, use_model=False)
        lab = studio.object_lab
        self.addCleanup(gc.collect)
        self.addCleanup(studio.qwen.close)
        self.addCleanup(lab.close)
        self.assertIsNone(studio.qwen.server)
        self.assertIs(lab.window, root)
        path = folder / "test.gguf"
        path.touch()
        with patch("object_lab.filedialog.askopenfilename", return_value=str(path)):
            lab.browse.invoke()
        self.assertEqual(studio.qwen.weights, path)
        lab.instruction.insert("end", "窓が2つある家を作って")
        root.update()
        lab.record(lab.prompt(), '{"windows":2,"width":9300}', "test")
        lab.follow.invoke()
        lab.instruction.insert("end", "Add a chimney.")
        root.update()
        with patch.object(studio.qwen, "start"), patch("local_qwen.predict", return_value={
                "choices": [{"finish_reason": "stop", "message": {"content": '{"chimney":true}'}}]}) as predict:
            lab.local.invoke()
            deadline = time.monotonic() + 5
            while lab.running:
                self.assertLess(time.monotonic(), deadline)
                root.update()
                time.sleep(.01)
        self.assertIn('"width":9300', predict.call_args.args[1][0]["content"])
        self.assertIsNone(predict.call_args.args[2])
        self.assertTrue(any(p.name == "chimney" for p in lab.parts))
        self.assertFalse(studio.qwen_busy)
        self.assertFalse((folder/"history.jsonl").exists())


class ObjectDesktopTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.root = tk.Tk()
        with patch("app.MODEL_DIRECTORY", self.folder), patch("app.HISTORY", self.folder/"history.jsonl"), patch(
                "app.SETTINGS", self.folder/"settings.json"):
            self.app = RobotApp(self.root, port, start_qwen=False)
        self.addCleanup(self.shutdown)
        self.wait(lambda: not self.app.model_loading)
        self.app.qwen_ready = True
        self.app.qwen._provenance = {"name": "Test model", "quantization": "Q4_K_M"}
        self.app.choose_robot(self.app.selected_mission())
        self.lab = self.app.open_object_lab()
        assert self.lab is not None
        self.root.update()

    def wait(self, done):
        deadline = time.monotonic() + 8
        while not done():
            self.assertLess(time.monotonic(), deadline)
            self.root.update()
            time.sleep(.01)
        self.root.update()

    def shutdown(self):
        self.app.close()
        self.app.shutdown_thread.join(4)
        self.app.server_thread.join(4)
        gc.collect()

    def test_replacing_house_instructions_keeps_the_latest_design(self):
        lab = self.lab
        assert lab is not None
        lab.instruction.insert("end", "Create a realistic single-storey house.")
        self.root.update()
        lab.record(lab.prompt(), '{"windows":2,"door":true,"chimney":true,"roof_rise":1900}', "test")
        original_door = next(p for p in lab.parts if p.name == "door")
        lab.instruction.delete("1.0", "end")
        self.root.update()
        self.assertTrue(lab.parts)
        self.assertEqual(str(lab.local["state"]), "disabled")
        lab.instruction.insert("end", "Change the roof to a flat roof and increase the number of front windows "
                                "to four. Keep the chimney and existing door dimensions.")
        self.root.update()
        self.assertEqual(lab.local["text"], "Apply with local AI")
        self.assertIn('"chimney":true', lab.prompt())
        self.assertNotIn("JSON array", lab.prompt())
        lab.record(lab.prompt(), '{"roof_rise":0,"windows":4}', "test")
        self.assertEqual(sum(p.name == "window" for p in lab.parts), 4)
        self.assertTrue(any(p.name == "chimney" for p in lab.parts))
        # The opening includes the frame. The recessed door panel is smaller.
        assert lab.current is not None and lab.current[2] is not None
        design = lab.current[2]
        self.assertEqual((design["door_width"], design["door_height"]), (900, 2100))
        self.assertEqual([p for p in lab.parts if p.name == "door"], [original_door])
        lab.instruction.delete("1.0", "end")
        lab.instruction.insert("end", "玄関ドアの幅を1100mmに変更してください。")
        self.root.update()
        self.assertIn('"roof_rise":0', lab.prompt())
        self.assertIn('"windows":4', lab.prompt())
        lab.new.invoke()
        self.assertFalse(lab.parts)
        lab.history.current(0)
        lab.replay()
        lab.instruction.insert("end", "Remove the chimney.")
        self.root.update()
        self.assertIn('"windows":4', lab.prompt())
        lab.new.invoke()
        lab.instruction.insert("end", "Build a car.")
        self.root.update()
        self.assertEqual(lab.prompt(), object_prompt("Build a car."))

    def test_custom_house_edit_history_and_fresh_tests(self):
        lab = self.lab
        assert lab is not None
        lab.instruction.insert("end", "Build a house with windows and a door")
        self.root.update()
        self.assertIn("Current design", lab.prompt())
        lab.record(lab.prompt(), '{"width":9500,"windows":2}', "test")
        lab.follow.invoke()
        lab.instruction.insert("end", "Add a window")
        self.root.update()
        self.assertIn('"width":9500', lab.prompt())
        original = lab.parts.copy()
        lab.record(lab.prompt(), '{"windows":99}', "test")
        self.assertEqual(lab.parts, original)
        lab.record(lab.prompt(), '{"windows":3}', "test")
        self.assertEqual(sum(p.name == "window" for p in lab.parts), 3)
        saved = lab.parts.copy()
        lab.close()
        lab = self.app.open_object_lab()
        assert lab is not None
        self.assertFalse(lab.parts)
        lab.history.current(0)
        lab.replay()
        self.assertEqual(lab.parts, saved)
        lab.follow.invoke()
        lab.instruction.insert("end", "煙突を追加")
        self.root.update()
        self.assertIn('"windows":3', lab.prompt())
        lab.new.invoke()
        self.assertFalse(lab.parts)
        lab.kind.set("House")
        lab.reset()
        self.assertEqual(lab.prompt(), object_prompt(CHALLENGES["House"][0][0]))

    def test_freeform_follow_up_uses_selected_parts_and_cancellation_keeps_them(self):
        lab = self.lab
        assert lab is not None
        lab.instruction.insert("end", "Build a pedestal.")
        self.root.update()
        lab.record(lab.prompt(), '[["base","box",0,0,0,500,500,700]]', "test")
        lab.follow.invoke()
        lab.instruction.insert("end", "Add a round cap.")
        self.root.update()
        self.assertIn('"1":["base","box",0,0,0,500,500,700]', lab.prompt())
        with patch.object(self.app.qwen, "start"), patch("local_qwen.predict"):
            lab.run()
            lab.stop()
            self.wait(lambda: not lab.running)
        self.assertEqual(len(lab.parts), 1)
        lab.record(lab.prompt(), '{"add":[["cap","cylinder_z",0,0,700,600,600,100]]}', "test")
        self.assertEqual([p.name for p in lab.parts], ["base", "cap"])
        lab.follow.invoke()
        lab.instruction.insert("end", "Make the cap taller.")
        self.root.update()
        self.assertIn('"2":["cap"', lab.prompt())
        self.assertNotIn("Current design", lab.prompt())

    def test_blank_start_and_generate_only_from_current_reply(self):
        lab = self.lab
        self.assertFalse(lab.preview.scene)
        self.assertEqual(lab.instruction.get("1.0", "end-1c"), "")
        self.assertTrue(all(str(b["state"]) == "disabled" for b in [lab.local, lab.paste, *lab.exports]))
        instruction = "Build a 717 mm tall cylindrical pedestal."
        lab.instruction.insert("1.0", instruction)
        self.root.update()
        answer = '[["pedestal","cylinder_z",0,0,0,285,285,717]]'
        with patch.object(self.app.qwen, "start"), patch("local_qwen.predict", return_value={
                "choices": [{"finish_reason": "stop", "message": {"content": answer}}]}) as predict:
            lab.local.invoke()
            self.wait(lambda: not self.app.qwen_busy)
        predict.assert_called_once_with(None, [{"role": "user", "content": object_prompt(instruction)}], None)
        self.assertEqual(lab.parts, [Part("pedestal", "cylinder_z", 0, 0, 0, 285, 285, 717)])
        self.assertEqual(len(lab.preview.scene), 1)
        self.assertIn("pedestal", lab.details.get("1.0", "end"))
        self.assertIn("Geometry only", lab.pages[0])
        self.assertIn("New reply", lab.status.get())
        lab.instruction.insert("end", " Add a cap.")
        self.root.update()
        self.assertFalse(lab.parts)
        self.assertFalse(lab.preview.scene)
        self.assertTrue(all(str(b["state"]) == "disabled" for b in lab.exports))
        lab.instruction.delete("1.0", "end")
        lab.instruction.insert("1.0", instruction)
        self.root.update()
        self.assertEqual(len(lab.matches), 1)
        self.assertFalse(lab.parts)
        lab.history.current(0)
        lab.replay()
        self.assertEqual(lab.parts, parse_parts(answer))
        self.assertIn("Saved reply", lab.status.get())
        lab.record(lab.prompt(), "invalid", "pasted")
        self.assertFalse(lab.preview.scene)
        self.assertFalse(lab.parts)

    def test_pasted_and_local_use_same_prompt_no_tools_no_board_changes(self):
        lab = self.lab
        self.assertFalse(lab.rows)
        lab.kind.set("Tree")
        lab.reset()
        self.assertEqual(lab.instruction.get("1.0", "end-1c"), CHALLENGES["Tree"][0][0])
        self.assertFalse(lab.parts)
        self.assertFalse(lab.history["values"])
        dialog = lab.chat()
        widgets = dialog.winfo_children()[0].winfo_children()
        areas = [w for w in widgets if isinstance(w, tk.Frame)]
        prompt, answer = [next(t for t in frame.winfo_children() if isinstance(t, tk.Text)) for frame in areas]
        request = prompt.get("1.0", "end-1c")
        answer.insert("end", reply("Tree"))
        next(b for b in widgets if isinstance(b, ttk.Button) and b["text"] == "Build & check").invoke()
        self.assertIs(lab.window.grab_current(), lab.window)
        self.assertIsNone(lab.rows[0]["provenance"])
        saved = self.app.loaded_mission
        with patch.object(self.app.qwen, "start"), patch("local_qwen.predict", return_value={
                "choices": [{"finish_reason": "stop", "message": {"content": reply("Tree")}}]}) as predict:
            lab.local.invoke()
            self.wait(lambda: not self.app.qwen_busy)
        predict.assert_called_once_with(None, [{"role": "user", "content": request}], None)
        self.assertEqual(len(lab.matches), 2)
        self.assertEqual(lab.rows[0]["checks"], lab.rows[1]["checks"])
        self.assertEqual(lab.rows, load_history(lab.path))
        self.assertIs(saved, self.app.loaded_mission)
        self.assertFalse(self.app.results)
        for fmt in ("dxf", "obj"):
            path = self.folder / ("tree." + fmt)
            with patch("object_lab.filedialog.asksaveasfilename", return_value=str(path)):
                lab.export(fmt.upper())
            self.assertEqual(path.read_text(), export_text(EXAMPLES["Tree"], fmt))
        lab.level.current(1)
        lab.reset()
        self.assertFalse(lab.matches)
        lab.close()
        reopened = self.app.open_object_lab()
        self.assertFalse(reopened.parts)
        reopened.kind.set("Tree")
        reopened.reset()
        self.assertEqual(len(reopened.matches), 2)
        self.assertFalse(reopened.parts)
        reopened.history.current(0)
        reopened.replay()
        self.assertEqual(reopened.parts, EXAMPLES["Tree"])
        reopened.instruction.insert("end", " Make it a bonsai.")
        self.root.update()
        self.assertEqual(reopened.kind.get(), "Custom")
        self.assertTrue(reopened.prompt().endswith("Make it a bonsai."))
        self.assertFalse(reopened.parts)

    def test_invalid_custom_reply_and_cancellation(self):
        lab = self.lab
        lab.kind.set("Custom")
        lab.reset()
        lab.instruction.insert("end", " Add a blue seat.")
        self.root.update()
        lab.record(lab.prompt(), "no geometry", "pasted")
        self.assertIn("Unscored", lab.score.get())
        self.assertFalse(lab.parts)
        self.assertTrue(all(str(b["state"]) == "disabled" for b in lab.exports))
        with patch.object(self.app.qwen, "start"), patch("local_qwen.predict", return_value={
                "choices": [{"finish_reason": "length"}]}):
            lab.run()
            self.wait(lambda: not self.app.qwen_busy)
            self.assertIn("Incomplete", lab.rows[-1]["error"])
            lab.run()
            self.assertTrue(lab.running)
            lab.stop()
            self.wait(lambda: not self.app.qwen_busy)
        self.assertEqual(len(lab.rows), 2)
        self.assertIn("Stopped", lab.status.get())
