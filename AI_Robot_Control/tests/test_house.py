import json
import unittest

from house import house_prompt, read_design, build_house
from object_mesh import export_text
from objects3d import connected


class HouseTests(unittest.TestCase):
    def test_openings_are_recessed_in_real_gaps(self):
        plan = read_design('{"width":8000,"windows":2,"door":true}')
        parts = build_house(plan)
        self.assertTrue(connected(parts))
        front = -plan["depth"]/2
        walls = [p for p in parts if p.name == "front_wall"]
        self.assertTrue(walls)
        openings = [p for p in parts if p.name in ("window", "door")]
        self.assertEqual(len(openings), 3)
        for p in openings:
            self.assertGreater(p.y-p.d/2, front)
            self.assertLess(p.y+p.d/2, front+160)
            for wall in walls:
                self.assertTrue(abs(wall.x-p.x) >= (wall.w+p.w)/2 or
                                wall.top <= p.z or wall.z >= p.top)
        self.assertIn("roof_left", export_text(parts, "obj"))
        self.assertIn("sill", export_text(parts, "dxf"))

    def test_changes_keep_other_dimensions_and_reject_impossible_layouts(self):
        base = read_design('{"width":9000,"windows":2,"door":true,"roof_rise":1900}')
        prompt = house_prompt("Add one more window.", base)
        self.assertIn('"width":9000', prompt)
        changed = read_design('{"windows":3}', base)
        self.assertEqual(changed, {**base, "windows": 3})
        self.assertEqual(sum(p.name == "window" for p in build_house(changed)), 3)
        self.assertFalse(any(p.name == "door" for p in build_house(read_design('{"door":false}', base))))
        for bad in ({}, {"width": False}, {"windows": 2.5}, {"windows": 90}, {"depth": float("nan")},
                    {"width": 3000, "windows": 6}, {"door_height": 5000}, {"pool": True}):
            with self.assertRaises(ValueError, msg=bad):
                build_house(read_design(json.dumps(bad), base))
