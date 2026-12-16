from collections import Counter
import json
from pathlib import Path
import tempfile
import tkinter as tk
import time
import unittest
from unittest.mock import patch

from design import (ASSEMBLY_SHAPES, compact, design, design_prompt, free_concept_prompt,
                    object_file, part_ids, read_object, rgb)
from object_lab import Studio, load_history, resolve_design
from object_mesh import export_text, mesh
from objects3d import dimensions


CHAIR = {"object": "chair", "style": "oak", "parts": [
    ["seat", "box", "-", "root", 460, 450, 48, "wood"],
    ["legs", "box", "seat", "legs", 46, 46, 420, "wood"],
    ["backrest", "box", "seat", "top_back", 450, 42, 445, "wood"]]}


SUV = {"object": "SUV", "parts": [
    ["body", "box", "-", "root", 4700, 1800, 740, "red"],
    ["wheels", "cylinder_y", "body", "wheels", 760, 220, 760, "black"],
    ["cabin", "taper", "body", "top", 3300, 1720, 700, "glass"],
    ["roof", "box", "cabin", "top", 2100, 1720, 90, "red"]]}


class DesignTests(unittest.TestCase):
    def test_vehicle_surfaces_follow_the_cabin_and_survive_edits(self):
        # Recorded Qwen proportions: a roof only 180 mm across on a 4.5 m SUV.
        reply = compact({"object": "SUV", "parts": [
            ["body", "taper", "-", "root", 4500, 200, 1800, "red"],
            ["cabin", "box", "body", "top_left", 2250, 180, 1600, "#111111"],
            ["roof", "box", "cabin", "top", 2250, 180, 100, "red"],
            ["wheels", "cylinder_y", "body", "wheels", 600, 200, 600, "black"]]})
        request = "Build red SUV car ."
        concept = '{"width_mm":4500,"height_mm":1800}'
        plan, parts = design(request, reply, concept=concept, freeform=True)
        body, cabin, roof = parts[:3]
        self.assertEqual(cabin.x, body.x)
        self.assertGreater(roof.d, 1400)
        self.assertEqual(roof.z, cabin.top)
        points = [p for p in mesh(cabin)[0] if abs(p[2]-roof.z) < .001]
        self.assertAlmostEqual(max(x for x,y,z in points)-min(x for x,y,z in points), roof.w)
        self.assertAlmostEqual(max(y for x,y,z in points)-min(y for x,y,z in points), roof.d)
        self.assertEqual(read_object(object_file("Freeform", plan))[2], parts)
        _, edited = design("Make the roof black", '{"colors":{"roof":"black"}}', plan, freeform=True)
        self.assertEqual([a.name for a, b in zip(parts, edited) if a != b], ["roof"])
        row = dict(kind="Freeform", instruction=request, answer=reply, concept=concept, error="")
        self.assertEqual(resolve_design(dict(row, assembly_version=3, design=plan))[0], parts)
        old_parts, _, _, old = resolve_design(dict(row, assembly_version=2))
        self.assertEqual(old_parts[2].d, 180)
        self.assertEqual(resolve_design(dict(row, assembly_version=2, design=old))[0], old_parts)

    def test_freeform_corner_offsets_and_empty_glazing(self):
        rows = [["body", "box", "-", "root", 4500, 2000, 1800, "red"],
                ["cabin", "box", "body", "top", 3000, 1800, 2200, "red"],
                ["roof", "box", "cabin", "top", 2800, 1700, 80, "red"],
                ["windshield", "polygon", "cabin", "front_base", 0, 0, 0, "#111111"],
                *[[f"wheel_{i}", "cylinder_y", "body", "front_base", x, 1000, z, "red"]
                  for i, (x, z) in enumerate([(600, 1800), (1850, 1800), (600, 3000), (1850, 3000)])]]
        reply = compact({"object": "SUV", "parts": rows})
        concept = '{"width_mm":4800,"height_mm":1800}'
        _, parts = design("Build red SUV car", reply, concept=concept, freeform=True)
        self.assertEqual(parts[1].color, rgb("#111111"))
        self.assertEqual(len({(p.x, p.y) for p in parts if p.name == "wheels" and p.z == 0}), 4)
        self.assertEqual(parts[-1].color, rgb("black"))
        _, red = design("Build red SUV with red wheels", reply, concept=concept, freeform=True)
        self.assertEqual(red[-1].color, rgb("red"))
        for request in ("SUV with separate windows", "SUV 4800 mm long"):
            with self.assertRaises(ValueError):
                design(request, reply, concept=concept, freeform=True)

    def test_freeform_glass_panels_keep_ids_and_clear_the_roof(self):
        rows = SUV["parts"] + [
            ["glass", "box", "cabin", "top_back", 4500, 950, 10, "black"],
            ["glass_front", "box", "cabin", "top_front", 4500, 950, 10, "black"]]
        plan, parts = design("Build red SUV car", compact(dict(SUV, parts=rows)),
                             concept='{"width_mm":4800,"height_mm":1800}', freeform=True)
        by_id = dict(zip(part_ids(parts), parts))
        self.assertLess(by_id["glass_front"].y, 0)
        self.assertGreater(by_id["glass"].y, 0)
        for key in ("glass", "glass_front"):
            self.assertLess(by_id[key].top, by_id["roof"].z)
            self.assertAlmostEqual(abs(by_id[key].y), (by_id["cabin"].d+by_id[key].d)/2)
        _, saved, restored = read_object(object_file("Freeform", plan))
        self.assertEqual(restored, parts)
        _, changed = design("Make glass_front blue", '{"colors":{"glass_front":"blue"}}', saved, freeform=True)
        self.assertEqual([a.name for a, b in zip(parts, changed) if a != b], ["glass_front"])

    def test_sports_car_is_low_with_sloped_windows(self):
        reply = compact({"object": "sport_car", "parts": [
            ["body", "box", "-", "root", 2500, 1800, 50, "red"],
            ["cabin", "box", "body", "top", 2500, 1200, 150, "red"],
            ["roof", "box", "cabin", "top", 2500, 1000, 20, "red"],
            ["wheels", "cylinder_y", "body", "wheels", 600, 200, 600, "#333333"]]})
        _, parts = design("create red sport car", reply, concept='{"width_mm":1900,"height_mm":1200}',
                          freeform=True)
        body, cabin, roof = parts[:3]
        self.assertGreater(body.w, 3800)
        self.assertLess(dimensions(parts)[2], 1450)
        self.assertNotEqual(body.color, cabin.color)
        self.assertLess(roof.w, cabin.w*.7)
        self.assertGreater(len(mesh(body)[0]), 8)
        self.assertLess(max(p.top for p in parts if p.name == "wheels"), body.top)

    def test_fitted_suv_and_roof_edit(self):
        plan, parts = design("Build red SUV car .", '{"body_height":1800,"cabin_height":1800,"body_color":"red"}')
        self.assertTrue(1650 <= dimensions(parts)[2] <= 1950)
        self.assertIn('"roof_color"', design_prompt("Change the roof to black.", plan))
        changed, after = design("Change the roof to black.", '{"roof_color":"black"}', plan)
        self.assertEqual([a.name for a, b in zip(parts, after) if a != b], ["roof"])
        self.assertEqual(read_object(object_file("Design", changed))[2], after)
        tall, _ = design("SUV body height 1800 mm", '{"body_height":1800}')
        self.assertEqual(tall["spec"]["body_height"], 1800)
        with self.assertRaises(ValueError):
            design("SUV body height 2100 mm", '{"body_height":2100}')

    def test_table_with_corner_legs_and_centered_ball(self):
        rows = [["table_top", "box", "-", "root", 1200, 800, 20, "blue"],
                *[[f"leg_{i}", "cylinder_z", "table_top", place, x, y, 1200, "#8B4513"]
                  for i, (place, x, y) in enumerate([("bottom_left", 300, 400), ("bottom_right", 900, 400),
                                                     ("bottom_front_left", 300, 600), ("bottom_front_right", 900, 600)])],
                ["sphere", "sphere", "table_top", "top_center", 600, 400, 100, "#FFD700"]]
        request = "Build a blue table with four wooden legs and a yellow ball on top."
        plan, parts = design(request, compact({"object": "table", "parts": rows}),
                             concept='{"width_mm":1200,"height_mm":750}', freeform=True)
        top, ball = parts[:2]
        self.assertEqual((ball.w, ball.d, ball.h), (100, 100, 100))
        self.assertAlmostEqual(ball.z, top.top)
        self.assertEqual(len({(p.x, p.y) for p in parts if p.name == "legs" and p.z == 0}), 4)
        self.assertLess(max(p.w for p in parts if p.name == "legs"), top.d*.15)
        self.assertEqual(read_object(object_file("Freeform", plan))[2], parts)

    def test_freeform_catalog_and_suv_constraints(self):
        request = "Build a red SUV car"
        for prompt in (free_concept_prompt(request), design_prompt(request, freeform=True)):
            for shape in ASSEMBLY_SHAPES:
                self.assertIn(shape, prompt)
            self.assertIn("roof", prompt)
        for index in (1, 3):
            rows = SUV["parts"][:index] + SUV["parts"][index+1:]
            with self.assertRaises(ValueError):
                design(request, compact(dict(SUV, parts=rows)), freeform=True)
        plan, parts = design(request, compact(SUV), freeform=True)
        self.assertEqual(len({(p.x, p.y) for p in parts if p.name == "wheels"}), 4)
        for wrong in ({"colors": {"body": "black"}}, {"colors": {"body": "black", "roof": "black"}}):
            with self.assertRaises(ValueError):
                design("Make the roof black", compact(wrong), plan, freeform=True)
        self.assertEqual(plan["spec"], SUV)

    def test_numbered_copy_color_and_editable_file(self):
        plan, parts = design("SUV", compact(SUV), freeform=True)
        self.assertEqual(list(part_ids(parts))[1:5], [f"wheels:{i}" for i in range(1, 5)])
        edited, changed = design("Make wheels:2 blue", '{"colors":{"wheels:2":"blue"}}', plan, freeform=True)
        self.assertEqual([i for i, pair in enumerate(zip(parts, changed)) if pair[0] != pair[1]], [2])
        self.assertEqual(changed[2].color, rgb("blue"))
        mode, loaded, restored = read_object(object_file("Freeform", edited))
        self.assertEqual((mode, restored), ("Freeform", changed))
        _, reset = design("Make wheels black", '{"colors":{"wheels":"black"}}', loaded, freeform=True)
        self.assertEqual(reset, parts)
        with self.assertRaises(ValueError):
            design("Make wheels:9 blue", '{"colors":{"wheels:9":"blue"}}', plan, freeform=True)
        for subject in ("house", "car"):
            fitted, before = design(subject, '{"scale":2}')
            self.assertEqual(read_object(object_file("Design", fitted))[2], before)

    def test_vehicle_estimates_and_legacy_replay(self):
        # Local Qwen used the cross-car width for length and stacked absolute Z heights.
        reply = compact({"object": "SUV", "parts": [
            ["body", "box", "-", "root", 2500, 1800, 2000, "red"],
            ["cabin", "box", "body", "top", 2500, 1200, 1800, "glass"],
            ["roof", "box", "cabin", "top", 2500, 1100, 1600, "black"],
            ["wheels", "cylinder_y", "body", "wheels", 600, 200, 600, "black"]]})
        concept = '{"width_mm":1800,"height_mm":1800}'
        row = dict(kind="Freeform", instruction="Build a red SUV", answer=reply, concept=concept, error="")
        parts, _, error, plan = resolve_design(row)
        self.assertFalse(error)
        self.assertGreater(dimensions(parts)[0], 4000)
        self.assertLess(parts[2].h, 130)
        self.assertEqual(resolve_design(dict(row, design=plan, assembly_version=2))[0], parts)
        old, original = design(row["instruction"], reply, concept=concept, freeform=True, legacy=True)
        self.assertEqual(dimensions(original)[0], 1800)
        self.assertEqual(resolve_design(dict(row, design=old))[0], original)
        _, explicit = design("SUV length 2500 mm", reply, concept=concept, freeform=True)
        self.assertEqual(dimensions(explicit)[0], 2500)

    def test_suv_with_integrated_cabin_and_opposing_windows(self):
        reply = compact({"object": "suv", "parts": [
            ["body", "box", "-", "root", 4500, 2000, 1800, "#CC0000"],
            ["roof", "box", "body", "top", 4400, 1900, 1600, "#CC0000"],
            ["window_front", "box", "body", "front_base", 1500, 1800, 1700, "#000000"],
            ["window_rear", "box", "body", "back_base", 1500, 1800, 1700, "#000000"],
            *[["wheel_"+key, "cylinder_y", "body", place, x, 1000, 1750, "#111111"]
              for key, place, x in (("fl", "front_base", 1200), ("fr", "front_base", 3300),
                                    ("rl", "back_base", 1200), ("rr", "back_base", 3300))]]})
        plan, parts = design("Build a red SUV car.", reply, concept='{"width_mm":1950,"height_mm":1850}',
                             freeform=True)
        self.assertEqual(len(parts), 8)
        self.assertLess(parts[2].y, 0)
        self.assertGreater(parts[3].y, 0)
        self.assertAlmostEqual(parts[2].top, parts[1].z)
        self.assertLess(parts[3].d, 60)
        _, loaded, restored = read_object(object_file("Freeform", plan))
        self.assertEqual(parts, restored)
        _, edited = design("Make the roof black", '{"colors":{"roof":"black"}}', loaded, freeform=True)
        self.assertEqual([a.name for a, b in zip(parts, edited) if a != b], ["roof"])

    def test_concept_fits_once_and_explicit_measurements_win(self):
        concept = '{"outline":"chair","width_mm":510,"height_mm":900}'
        plan, parts = design("Chair", compact(CHAIR), concept=concept)
        self.assertAlmostEqual(dimensions(parts)[2], 900, places=3)
        self.assertEqual(dimensions(parts)[0], 510)
        _, edited = design("Make the seat blue", '{"colors":{"seat":"blue"}}', plan)
        self.assertEqual(dimensions(edited), dimensions(parts))
        _, fixed = design("Chair 460 mm wide", compact(CHAIR), concept=concept)
        self.assertEqual(dimensions(fixed)[0], 460)

    def test_tall_support_preserves_round_wall_detail(self):
        spec = {"object": "birdhouse", "parts": [
            ["post", "cylinder_z", "-", "root", 120, 120, 1800, "wood"],
            ["body", "box", "post", "top", 200, 150, 120, "purple"],
            ["roof", "gable", "body", "top", 210, 150, 120, "wood"],
            ["entrance", "cylinder_x", "body", "front", 60, 60, 40, "black"]]}
        concept = '{"outline":"birdhouse","width_mm":350,"height_mm":1200}'
        _, parts = design("birdhouse", compact(spec), concept=concept)
        self.assertAlmostEqual(dimensions(parts)[2], 1200, places=3)
        self.assertEqual(parts[-1].shape, "cylinder_y")
        self.assertEqual(parts[-1].w, parts[-1].h)
        self.assertLess(parts[-1].h, parts[1].h)
        self.assertLess(parts[-1].d, parts[-1].w/10)

    def test_graph_positions_color_and_follow_up(self):
        plan, parts = design("木の椅子を作って", compact(CHAIR))
        legs = [p for p in parts if p.name == "legs"]
        self.assertEqual(len(legs), 4)
        self.assertEqual({p.z for p in legs}, {0})
        self.assertEqual({p.top for p in legs}, {parts[0].z})
        self.assertEqual(sum(p.x for p in legs), 0)
        self.assertEqual(sum(p.y for p in legs), 0)
        edit, changed = design("Make only the seat red", '{"colors":{"seat":"red"}}', plan)
        self.assertEqual(changed[1:], parts[1:])
        self.assertEqual(changed[0].color, rgb("red"))
        self.assertEqual(plan["spec"], CHAIR)
        _, bigger = design("Double it", '{"scale":2}', edit)
        self.assertEqual(dimensions(bigger), tuple(x*2 for x in dimensions(parts)))
        self.assertIn("backrest", design_prompt("Make it bigger", plan))
        _, updated = design("Add a cushion", compact({"set": [
            ["cushion", "box", "seat", "top_front", 410, 370, 35, "cream"]]}), plan)
        self.assertEqual(updated[-1].z, parts[0].top)

    def test_closed_primitives_both_exports_and_rotation(self):
        for shape in ("sphere", "taper", "wedge", "hexagon", "ring", "polygon"):
            row = ["solid", shape, "-", "root", 100, 90, 80, "#fcab20", 25]
            if shape == "polygon":
                row.append([[0, 0], [1, 0], [2, 1], [1, 2], [0, 1]])
            _, parts = design("test", compact({"object": "test", "parts": [row]}))
            points, faces = mesh(parts[0])
            edges = Counter((f[i-1], f[i]) for f in faces for i in range(len(f)))
            self.assertTrue(all(n == 1 and edges[b, a] == 1 for (a, b), n in edges.items()), shape)
            for axis, size in zip(zip(*points), (100, 90, 80)):
                self.assertAlmostEqual(max(axis)-min(axis), size)
            self.assertEqual(export_text(parts, "obj").count("\nf "), len(faces))
            self.assertEqual(export_text(parts, "dxf").count("3DFACE"), len(faces))

    def test_fitted_car_is_symmetric_and_editable(self):
        plan, parts = design("赤いスポーツカーを作って", '{"body_color":"red","cabin_height":450}')
        tires = [p for p in parts if p.name == "wheel"]
        self.assertEqual({p.x for p in tires}, {-1300, 1300})
        self.assertEqual({p.y for p in tires}, {-900, 900})
        self.assertEqual({p.z for p in tires}, {0})
        self.assertEqual(len(tires), 4)
        _, red = design("Change only the wheels to red", '{"wheel_color":"red"}', plan)
        self.assertEqual([p for p in parts if p.name != "wheel"], [p for p in red if p.name != "wheel"])
        self.assertTrue(all(p.color == rgb("red") for p in red if p.name == "wheel"))
        with self.assertRaises(ValueError):
            design("Change only the wheels to red", '{"wheel_color":"red","width":1600}', plan)

    def test_remove_and_restore_car_roof_including_old_history(self):
        old, original = design("Create a red car", '{"body_color":"red","spoiler":true}')
        old["spec"].pop("roof", None)
        row = dict(instruction=old["request"], answer='{"body_color":"red","spoiler":true}', error="", design=old)
        self.assertEqual(resolve_design(row)[0], original)
        self.assertIn('"roof":true', design_prompt("Remove the roof.", old))
        opened, parts = design("Remove the roof.", '{"roof":false}', old)
        names = Counter(p.name for p in parts)
        self.assertFalse({"roof", "cabin_window", "pillar"} & names.keys())
        self.assertEqual((names["seat"], names["windshield"]), (2, 1))
        self.assertEqual([p for p in original if p.name not in ("roof", "cabin_window", "pillar")],
                         [p for p in parts if p.name in {q.name for q in original}])
        edited, _ = design("Change only the wheels to blue", '{"wheel_color":"blue"}', opened)
        self.assertFalse(edited["spec"]["roof"])
        _, restored = design("屋根を戻して", '{"roof":true}', opened)
        self.assertEqual(original, restored)
        for answer in ('{}', '{"style":"convertible"}', '{"roof":false,"width":1500}'):
            with self.assertRaises(ValueError):
                design("Remove the roof.", answer, old)

    def test_open_top_creation(self):
        for request in ("no roof car", "Make a convertible", "屋根のない車", "オープンカーを作って"):
            with self.subTest(request=request):
                with self.assertRaises(ValueError):
                    design(request, "{}")
                plan, parts = design(request, '{"roof":false}')
                self.assertEqual(plan["kind"], "car")
                self.assertEqual(sum(p.name == "wheel" for p in parts), 4)
                self.assertFalse(any(p.name == "roof" for p in parts))

    def test_freeform_uses_model_groups_for_all_objects_and_rejects_noop(self):
        spec = {"object": "car", "parts": [
            ["body", "taper", "-", "root", 4400, 1800, 560, "teal"],
            ["rollers", "cylinder_y", "body", "wheels", 650, 180, 650, "black"],
            ["seat", "box", "body", "pair_top", 650, 430, 280, "cream"],
            ["roof", "box", "seat", "top", 650, 430, 50, "blue"]]}
        for instruction in ("Create a car", "Create a house", "Create a lamp"):
            prompt = design_prompt(instruction, freeform=True)
            self.assertNotIn("Current design", prompt)
            self.assertNotIn("Example", prompt)
        plan, original = design("car", compact(spec), freeform=True)
        self.assertEqual(plan["kind"], "assembly")
        self.assertEqual(len(original), 9)
        with self.assertRaises(ValueError):
            design("Remove the roof", '{"style":"open"}', plan, freeform=True)
        with self.assertRaises(ValueError):
            design("Remove the roof", '{"remove":["rollers"]}', plan, freeform=True)
        change = '{"remove":["roof"]}'
        edited, parts = design("Remove the roof", change, plan, freeform=True)
        self.assertEqual(original[:-2], parts)
        self.assertEqual(plan["spec"], spec)
        row = dict(kind="Freeform", instruction="Remove the roof", base=compact(plan),
                   answer=change, error="", design=edited)
        self.assertEqual(resolve_design(row)[0], parts)
        with self.assertRaises(ValueError):
            design("Create a car", '{"roof":false}', freeform=True)

    def test_freeform_recovers_observed_corner_rows_and_missing_final_brace(self):
        spec = {"object": "car", "parts": [
            ["base", "box", "-", "bottom", 4200, 1600, 570, "red"],
            *[[f"wheel_{i}", "cylinder_y", "base", "bottom", w, 200, h, "black"]
              for i, (w, h) in enumerate([(600, 600), (1400, 600), (600, 1400), (1400, 1400)])]]}
        plan, parts = design("no roof car", compact(spec)[:-1], freeform=True)
        self.assertEqual(plan["spec"]["parts"][-1][3:7], ["wheels", 600, 200, 600])
        self.assertEqual(len(parts), 5)
        self.assertTrue(all(p.z == 0 for p in parts[1:]))
        with self.assertRaises(ValueError):
            design("car", compact(spec)[:-2], freeform=True)
        stool = {"object": "stool", "parts": [
            ["seat", "box", "-", "root", 400, 200, 150, "wood"],
            *[[f"leg_{i}", "cylinder_y", "seat", "bottom", 200, 100, 800, "wood"] for i in range(4)]]}
        _, result = design("stool", compact(stool), freeform=True)
        self.assertEqual(len(result), 5)
        self.assertEqual({p.shape for p in result[1:]}, {"cylinder_z"})
        self.assertTrue(all(p.top == result[0].z and p.z == 0 for p in result[1:]))

    def test_requested_open_car_color_and_seats(self):
        with self.assertRaises(ValueError):
            design("Red car without a roof", '{"roof":false}')
        plan, original = design("Red car without a roof", '{"roof":false,"body_color":"red"}')
        _, result = design("Make only the seats beige", '{"seat_color":"beige"}', plan)
        changed = [b for a, b in zip(original, result) if a != b]
        self.assertEqual({p.name for p in changed}, {"seat", "headrest", "backrest"})
        self.assertEqual({p.color for p in changed}, {rgb("beige")})

    def test_fitted_house_preserves_openings(self):
        plan, parts = design("青い家", '{"wall_color":"#0000ff","chimney":true,"door_width":1100}')
        self.assertIn((0, 0, 255), [p.color for p in parts])
        edited, model = design("Flat roof and four windows", '{"roof_rise":0,"windows":4}', plan)
        self.assertTrue(edited["spec"]["chimney"])
        self.assertEqual(edited["spec"]["door_width"], 1100)
        self.assertEqual(sum(p.name == "window" for p in model), 4)
        self.assertEqual(edited["spec"]["wall_color"], "#0000ff")

    def test_reject_conflicts_and_untrusted_graphs(self):
        for request, reply in [("Build a house with four windows", "{}"),
                               ("Build a car 5000 mm long", "{}"),
                               ("Build a red car", "{}"), ("Build a house with a chimney", "{}"),
                               ("Create a car", '{"wheelbase":4000}'), ("car", '{"scale":true}'),
                               ("chair", '{"object":"chair","parts":[]}'),
                               ("lamp", '{"object":"lamp","parts":[{}]}')]:
            with self.assertRaises(ValueError, msg=request):
                design(request, reply)
        for row in [["seat", "box", "seat", "top", 20, 30, 40, "blue"],
                    ["extra", "box", "missing", "top", 20, 30, 40, "red"],
                    ["extra", "box", "seat", "top_back", 450, 42, 445, "blue"],
                    ["extra", "box", "seat", "top", True, 3, 4, "blue"],
                    ["extra", "box", "seat", "top", 1, 3, 4, "unknown"],
                    ["extra", "polygon", "seat", "top", 1, 3, 4, "red", 0, [[0, 0]]*3]]:
            with self.assertRaises(ValueError):
                design("chair", compact(dict(CHAIR, parts=CHAIR["parts"]+[row])))
        self.assertTrue(resolve_design({"base": "[]", "answer": "{}", "error": "", "instruction": "chair"})[2])


class DesignDesktopTests(unittest.TestCase):
    def test_import_then_edit_roof(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = tk.Tk()
        with patch("object_lab.HISTORY", folder/"h.jsonl"):
            studio = Studio(root, use_model=False)
        lab = studio.object_lab
        self.addCleanup(studio.qwen.close)
        self.addCleanup(lab.close)
        lab.kind.set("Freeform")
        lab.reset()
        lab.instruction.insert("end", "Build a red SUV")
        root.update()
        lab.record(lab.prompt(), compact(SUV), "test")
        original = lab.parts
        self.assertIn("wheels:4", lab.pages[1])
        path = folder/"suv.json"
        with patch("object_lab.filedialog.asksaveasfilename", return_value=str(path)):
            lab.save_button.invoke()
        lab.kind.set("Design")
        lab.reset()
        with patch("object_lab.filedialog.askopenfilename", return_value=str(path)):
            lab.import_button.invoke()
            root.update()
            self.assertEqual(lab.parts, original)
            self.assertEqual(lab.kind.get(), "Freeform")
            path.write_text("{}", encoding="utf-8")
            lab.import_button.invoke()
            self.assertIn("Import failed", lab.status.get())
            self.assertEqual(lab.parts, original)
        lab.instruction.insert("end", "Change the roof.")
        root.update()
        self.assertIn("What", lab.status.get())
        self.assertEqual(lab.parts, original)
        self.assertEqual(str(lab.paste["state"]), "disabled")
        lab.instruction.delete("1.0", "end")
        lab.instruction.insert("end", "Make the roof black")
        root.update()
        self.assertIn("Change only this id: roof", lab.prompt())
        lab.record(lab.prompt(), '{"colors":{"roof":"black"}}', "test")
        self.assertEqual(lab.parts[:-1], original[:-1])
        self.assertEqual(lab.parts[-1].color, rgb("black"))
        self.assertEqual(resolve_design(load_history(lab.path)[-1])[0], lab.parts)

    def test_correction_history_and_failed_follow_up(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = tk.Tk()
        with patch("object_lab.HISTORY", folder/"h.jsonl"):
            studio = Studio(root, use_model=False)
        lab = studio.object_lab
        self.addCleanup(studio.qwen.close)
        self.addCleanup(lab.close)
        studio.qwen_ready = True

        def send(request, answers):
            lab.instruction.delete("1.0", "end")
            root.update()
            lab.instruction.insert("end", request)
            root.update()
            choices = [{"choices": [{"finish_reason": "stop", "message": {"content": a}}]} for a in answers]
            with patch.object(studio.qwen, "start"), patch("local_qwen.predict", side_effect=choices) as predict:
                lab.local.invoke()
                deadline = time.monotonic()+5
                while lab.running:
                    self.assertLess(time.monotonic(), deadline)
                    root.update()
                    time.sleep(.01)
                self.assertEqual(predict.call_count, len(answers))

        send("Create a red car", ["{}", '{"body_color":"red"}'])
        self.assertIn("rejected", lab.pages[2])
        self.assertIn("body color", lab.pages[4])
        original = lab.parts
        send("Make wheel diameter 700 mm", ["{}", '{"wheel_diameter":9000}'])
        self.assertIn("Edit not applied", lab.score.get())
        self.assertEqual(original, lab.parts)
        self.assertEqual(len(load_history(lab.path)), 2)
        send("Change only the wheels to blue", ['{"wheel_color":"blue"}'])
        saved = load_history(lab.path)
        self.assertEqual(len(saved), 3)
        self.assertEqual(json.loads(saved[-1]["base"]), saved[0]["design"])
        lab.new.invoke()
        root.update()
        lab.history.current(0)
        lab.replay()
        assert lab.current is not None
        self.assertEqual(lab.current[2], saved[-1]["design"])
        self.assertTrue(all(p.color == rgb("blue") for p in lab.parts if p.name == "wheel"))
        lab.new.invoke()
        root.update()
        send("Make a wooden chair", ['{"outline":"oak chair","width_mm":500,"height_mm":900}', compact(CHAIR)])
        self.assertIn("oak chair", lab.pages[4])
        self.assertAlmostEqual(dimensions(lab.parts)[2], 900, places=3)
        row = load_history(lab.path)[-1]
        self.assertEqual(resolve_design(row)[0], lab.parts)

        lab.kind.set("Freeform")
        lab.reset()
        root.update()
        house = {"object": "house", "parts": [
            ["walls", "box", "-", "root", 6000, 4500, 2700, "beige"],
            ["roof", "gable", "walls", "top", 6300, 4800, 1500, "green"],
            ["door", "box", "walls", "front_base", 1000, 80, 2100, "wood"]]}
        send("Build a house", ['{"outline":"a low cottage","width_mm":6300,"height_mm":4200}', compact(house)])
        self.assertIn("a low cottage", load_history(lab.path)[-1]["assembly_prompt"])
        self.assertEqual(lab.parts[-1].z, 0)
        send("Remove the roof.", ['{"remove":["roof"]}'])
        self.assertEqual([p.name for p in lab.parts], ["walls", "door"])
        self.assertEqual(lab.kind.get(), "Freeform")
        lab.kind.set("Design")
        lab.reset()
        root.update()
        lab.history.current(0)
        lab.replay()
        lab.follow.invoke()
        self.assertEqual(lab.kind.get(), "Freeform")
        lab.instruction.insert("end", "Make the walls blue.")
        root.update()
        self.assertIn('"walls"', lab.pages[3])
