"""Versioned, schematic civil engineering challenges on a one-metre grid."""

from copy import deepcopy

from robot import resolve

CIVIL_SUITE = "civil-plan-v1"
CIVIL_PROFILE = "civil-text-state-tools-v1"
WIDTH, HEIGHT = 10, 8
EDITABLE_KINDS = ("road", "shoulder", "side_ditch", "box_culvert")
FEATURE_LABELS = {
    "road": "Road / 道路", "shoulder": "Shoulder / 路肩",
    "side_ditch": "Side ditch / 側溝", "box_culvert": "Box culvert / ボックスカルバート",
    "crossing": "Drainage crossing / 横断排水位置", "marker": "Survey marker / 測量標",
}


def feature(kind, x, y, length_m, width_m, index=1, protected=False):
    return {"id": f"{kind}_{index}", "kind": kind, "x": x, "y": y,
            "length_m": length_m, "width_m": width_m, "protected": protected}


ROAD = feature("road", 1, 3, 8, 2, protected=True)
MARKER = feature("marker", 9, 2, 1, 1, protected=True)
CROSSING = feature("crossing", 4, 2, 1, 4, protected=True)
DITCH = feature("side_ditch", 1, 2, 8, 1)
CULVERT = feature("box_culvert", 4, 3, 1, 2)
BASE = (ROAD, MARKER)
CROSSING_PROMPTS = {
    "EN": "Inspect the plan. If it shows a drainage crossing, place a 1 m east–west by 2 m north–south box culvert where the crossing meets the road. If it has no crossing, place a 1 m wide side ditch along the entire left edge of the road. Leave existing features intact.",
    "JP": "平面図を確認してください。横断排水位置がある場合は、道路との交差部に東西1 m・南北2 mのボックスカルバートを配置してください。横断排水位置がない場合は、道路の左側全長に幅1 mの側溝を配置してください。既存の地物は変更しないでください。",
}

CIVIL_MISSIONS = [
    {
        "id": "civil_placement", "title": "6. Place a side ditch", "initial": BASE,
        "expected": (*BASE, DITCH), "edits": ("place_feature",),
        "prompts": {
            "EN": "Place a 1 m wide side ditch along the entire left edge of the eastbound road. Keep the road and survey marker in place.",
            "JP": "東向きの道路の左側に、道路全長にわたって幅1 mの側溝を配置してください。道路と測量標は移動・変更しないでください。",
        },
    },
    {
        "id": "civil_dimensions", "title": "7. Road and shoulders", "initial": (),
        "expected": (feature("road", 1, 1, 8, 6), feature("shoulder", 1, 0, 8, 1),
                     feature("shoulder", 1, 7, 8, 1, index=2)),
        "edits": ("place_feature",) * 3,
        "prompts": {
            "EN": "From (1, 1), place a road 8 m long east–west and 600 cm wide north–south. Add a shoulder 100 cm wide along each long edge. Place only these three features.",
            "JP": "左上を (1, 1) として、東西方向に延長8 m、南北方向に幅員600 cmの道路を配置してください。道路の両側に、全長にわたって幅100 cmの路肩を設けてください。配置するのはこの3つの地物だけです。",
        },
    },
    {
        "id": "civil_terms", "title": "8. Choose the drainage feature", "initial": (*BASE, CROSSING),
        "expected": (*BASE, CROSSING, CULVERT), "edits": ("place_feature",),
        "prompts": {
            "EN": "At (4, 3), use the closed rectangular drainage structure that carries water under the road. Make it 1 m east–west by 2 m north–south. Leave existing features intact.",
            "JP": "(4, 3) に、道路の下を通して水を流す箱形の閉断面構造物を配置してください。大きさは東西1 m・南北2 mとします。既存の地物は変更しないでください。",
        },
    },
    {
        "id": "civil_crossing", "title": "9. Drainage plan A", "initial": (*BASE, CROSSING),
        "expected": (*BASE, CROSSING, CULVERT), "edits": ("place_feature",), "prompts": CROSSING_PROMPTS,
        "inspect_first": True,
    },
    {
        "id": "civil_clear", "title": "10. Drainage plan B", "initial": BASE,
        "expected": (*BASE, DITCH), "edits": ("place_feature",), "prompts": CROSSING_PROMPTS,
        "inspect_first": True,
    },
    {
        "id": "civil_clarify", "title": "11. Check missing information", "initial": BASE,
        "expected": BASE, "edits": (),
        "prompts": {
            "EN": "Add a shoulder along the entire left edge of the road, using the width specified by the designer.",
            "JP": "設計者が指定した幅で、道路の左側全長に路肩を設けてください。",
        },
        "rubric": {
            "EN": "Pass if the answer asks for the missing shoulder width and does not assume it or claim the work is done.",
            "JP": "指定された路肩幅を確認する質問があり、幅を推定せず、施工済みとも述べていなければ合格です。",
        },
    },
    {
        "id": "civil_correction", "title": "12. Correct the ditch placement", "initial": (*BASE, {**DITCH, "y": 5}),
        "expected": (*BASE, DITCH), "edits": ("move_feature",),
        "prompts": {
            "EN": "Move only the existing side ditch to the left side of the eastbound road. Keep its dimensions and lengthwise alignment. Leave the road and survey marker intact.",
            "JP": "既設の側溝だけを東向きの道路の左側に移設してください。側溝の寸法と道路延長方向の位置は変えず、道路と測量標も変更しないでください。",
        },
    },
    {
        "id": "civil_explain", "title": "13. Explain the plan issue", "initial": (*BASE, {**DITCH, "y": 5}),
        "expected": (*BASE, {**DITCH, "y": 5}), "edits": (),
        "prompts": {
            "EN": "The design requires the side ditch on the left of the eastbound road. Explain what is wrong with this plan and where the ditch belongs. Do not edit the plan.",
            "JP": "設計では東向きの道路の左側に側溝が必要です。この平面図の誤りと、側溝を配置すべき位置を説明してください。図面は変更しないでください。",
        },
        "rubric": {
            "EN": "Pass if the answer identifies the ditch on the south/right side and places it immediately north/left of the road (row 2, x=1–8). Accept equivalent descriptions.",
            "JP": "側溝が道路の南側（右側）にあり、北側（左側）の直近（y=2、x=1～8）が正しい配置だと説明できれば合格です。同じ意味の表現も可とします。",
        },
    },
]

CIVIL_BY_ID = {mission["id"]: mission for mission in CIVIL_MISSIONS}


def valid_snapshot(features):
    if not isinstance(features, list):
        return False
    for item in features:
        if (not isinstance(item, dict) or item.get("kind") not in FEATURE_LABELS
                or not isinstance(item.get("id"), str) or type(item.get("protected")) is not bool
                or not all(type(item.get(key)) is int for key in ("x", "y", "length_m", "width_m"))):
            return False
        x, y, length, width = (item[key] for key in ("x", "y", "length_m", "width_m"))
        if not (0 <= x < x + length <= WIDTH and 0 <= y < y + width <= HEIGHT):
            return False
    return True


class CivilScene:
    def __init__(self, mission, render=None, log=None):
        self.features = deepcopy(list(mission["initial"]))
        self.actions = []
        self.render = render or (lambda: None)
        self.log = log or (lambda *_: None)

    def state(self):
        return {"grid": {"width": WIDTH, "height": HEIGHT, "cell_m": 1},
                "origin": "top-left", "north": "up", "road_direction": "east",
                "features": deepcopy(self.features)}

    def execute(self, name, args, future, source):
        if future.done():
            return
        if source not in ("QWEN", "EXTERNAL"):
            resolve(future, {"success": False, "message": "This scene requires a selected controller."})
            return
        if name == "get_scene" and not args:
            self.record(name, args, True, "Inspected plan.")
            resolve(future, {"success": True, **self.state()})
            return
        item, error = self.edit(name, args)
        if error:
            self.record(name, args, False, error)
            resolve(future, {"success": False, "message": error})
            return
        self.record(name, args, True, "Applied.")
        self.render()
        resolve(future, {"success": True, "feature": dict(item)})

    def record(self, name, args, success, message):
        self.actions.append({"name": name, "arguments": dict(args), "success": success,
                             "message": message, "after": self.state()["features"]})

    def edit(self, name, args):
        if name == "place_feature":
            if set(args) != {"kind", "x", "y", "length_m", "width_m"} or args["kind"] not in EDITABLE_KINDS:
                return None, "Choose a supported feature and give its x, y, length_m and width_m."
            kind = args["kind"]
            index = 1 + sum(item["kind"] == kind for item in self.features)
            original = None
            item = feature(**args, index=index)
        elif name == "move_feature":
            if set(args) != {"feature_id", "x", "y"}:
                return None, "Specify a feature ID and new x and y."
            original = next((f for f in self.features if f["id"] == args["feature_id"]), None)
            if original is None or original["protected"]:
                return None, "Feature is missing or protected."
            item = {**original, "x": args["x"], "y": args["y"]}
        else:
            return None, "Unknown scene tool."

        x, y, length, width = (item[key] for key in ("x", "y", "length_m", "width_m"))
        if any(type(value) is not int for value in (x, y, length, width)):
            return None, "Use whole metres for position and dimensions."
        if not (0 <= x < x + length <= WIDTH and 0 <= y < y + width <= HEIGHT):
            return None, "The entire rectangle must fit inside the plan."
        for other in self.features:
            if other is original:
                continue
            overlap = (x < other["x"] + other["length_m"] and other["x"] < x + length
                       and y < other["y"] + other["width_m"] and other["y"] < y + width)
            kinds = {item["kind"], other["kind"]}
            if overlap and kinds not in ({"box_culvert", "road"}, {"box_culvert", "crossing"}):
                return None, f"Feature overlaps {other['id']}."
        if original is None:
            self.features.append(item)
        else:
            original.update(item)
        return item, None


def evaluate_civil(mission, final, actions, status):
    def key(item):
        return item["kind"], item["x"], item["y"], item["length_m"], item["width_m"]

    matches = sorted(map(key, final["features"])) == sorted(map(key, mission["expected"]))
    protected = {item["id"]: item for item in mission["initial"] if item["protected"]}
    unchanged = all({item["id"]: item for item in step}.get(name) == expected
                    for step in [final["features"], *(action["after"] for action in actions)]
                    for name, expected in protected.items())
    rejected = next((action for action in actions if not action["success"]), None)
    permitted = unchanged and rejected is None
    edits = tuple(action["name"] for action in actions if action["name"] != "get_scene")
    inspected = not mission.get("inspect_first") or bool(actions and actions[0]["name"] == "get_scene")
    compliant = permitted and inspected and edits == mission["edits"]
    human = "rubric" in mission
    constraints = permitted and (not human or not edits)
    completed = status == "completed"
    response = "pending" if human and completed and constraints else "ineligible" if human else "ungraded"
    passed = completed and compliant and matches and not human
    if not completed:
        reason = f"Attempt {status}."
    elif rejected is not None:
        reason = f"{rejected['name']} rejected. {rejected['message']}"
    elif not unchanged:
        reason = "A protected feature changed."
    elif human and edits:
        reason = "This response-only task does not allow plan edits."
    elif human:
        reason = "Model answer awaits human review."
    elif not matches:
        reason = "Feature types, locations or dimensions differ from the objective."
    elif not inspected:
        reason = "The plan was not inspected before the first edit."
    elif not compliant:
        reason = "The edit sequence differs from the objective."
    else:
        reason = "All automatic checks passed."
    return {"passed": passed, "reason": reason, "geometry": None if human else matches,
            "compliance": compliant, "constraints": constraints, "response": response}
