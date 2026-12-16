"""Compact, non-executable part lists for the 3D object challenges. Units are mm."""

from dataclasses import astuple, dataclass
import json
import re

CHALLENGES = {
    "Custom": (("", ""),),
    "Tree": (
        ("Create a realistic full-size tree.", "実物大のリアルな木を1本作ってください。"),
        ("Create a tree 5000 mm tall. Use a cylindrical trunk 400 mm in diameter "
         "and 2000 mm high. Center a 3200 mm wide crown on top.",
         "高さ5000 mmの木を作ってください。直径400 mm、高さ2000 mmの円柱の幹の上に、幅3200 mmの樹冠を中央に配置してください。")),
    "House": (
        ("Create a full-size detached house.", "実物大の一戸建て住宅を作ってください。"),
        ("Build a house with a single 8000 × 6000 × 3000 mm main block, a gable roof "
         "rising 2000 mm, one 900 × 2100 mm front door and two matching front windows.",
         "8000 × 6000 × 3000 mmの直方体の本体、立ち上がり2000 mmの切妻屋根、正面に幅900 mm、高さ2100 mmの玄関ドア1枚と同じ大きさの窓2つがある家を作ってください。")),
    "Car": (
        ("Create a full-size passenger car.", "実物大の乗用車を作ってください。"),
        ("Create a car with a 4200 × 1800 mm body, a cabin and four round wheels "
         "600 mm in diameter. Place the front and rear axle centers 2600 mm apart.",
         "長さ4200 mm、幅1800 mmの車体、車室、直径600 mmの丸い車輪4つを持つ車を作ってください。前後の車軸の間隔は2600 mmにしてください。")),
}
SHAPES = ("box", "ellipsoid", "cone", "cylinder_z", "cylinder_y", "cylinder_x", "gable")
FORMAT = """Return ONLY a JSON array of 1 to 18 parts, one row per physical part.
Each row is ["name","shape",x,y,z,width,depth,height]. Use a simple English noun for the part name, with optional _1, _2 etc. Use real numbers in millimeters.
Shapes: box, ellipsoid, cone (upright), cylinder_z, cylinder_y, cylinder_x (suffix is cylinder axis), gable (triangular prism, ridge along Y).
X is left/right, Y goes back, Z goes up. Ground is Z=0. x,y is the center of the footprint, z is the BOTTOM, not the center. Sizes are full extents along X,Y,Z respectively, including for round parts. Keep sizes positive. Place the object near the origin. View from -Y. For vehicles, length runs along X.
Focus on the requested object only. Use millimeters (1 meter = 1000 mm). Prioritize essential parts. Stop after at most 18 rows. No comments or markdown.
Request: """


def object_prompt(instruction):
    if not 1 <= len(instruction.strip()) <= 500:
        raise ValueError("Use an instruction of 1 to 500 characters.")
    return FORMAT + instruction.strip()


def edit_prompt(instruction, parts, previous):
    rows = {i: astuple(p) for i, p in enumerate(parts, 1)}
    current = json.dumps(rows, separators=(",", ":"))
    if len(current) > 3200:
        raise ValueError("Too much geometry for a follow-up. Start a smaller object.")
    return ("Edit the current object. Return ONLY a JSON object containing changes. "
            'Format: {"replace":{"1":row},"add":[row],"remove":[2]}. '
            "Omit unused keys. Use the existing part numbers. Keep unchanged parts by omitting them. "
            "Each row is [name,shape,x,y,z,width,depth,height] in mm. X right, Y back, Z bottom. "
            "Shapes: " + ", ".join(SHAPES) + ". Use short English part names. "
            "Fit new parts to existing surfaces. No markdown.\n"
            f"Previous request (already applied): {previous[:240]}\nCurrent parts: {current}\n"
            f"Edit: {instruction.strip()}")


def apply_edit(answer, parts):
    if not isinstance(answer, str) or len(answer) > 16000:
        raise ValueError("Expected a short JSON edit.")
    try:
        change = json.loads(answer.strip().removeprefix("```json").removesuffix("```"))
    except (ValueError, RecursionError) as error:
        raise ValueError("Expected a JSON edit. See Reply.") from error
    if not isinstance(change, dict) or change.keys() - {"replace", "add", "remove"}:
        raise ValueError("Use only replace, add or remove for edits.")
    replace, add, remove = (change.get(k, default) for k, default in
                            (("replace", {}), ("add", []), ("remove", [])))
    if not isinstance(replace, dict) or not isinstance(add, list) or not isinstance(remove, list):
        raise ValueError("Expected a replacement map and lists for add and remove.")
    rows = {str(i): astuple(p) for i, p in enumerate(parts, 1)}
    if (not (replace or add or remove) or replace.keys() - rows.keys() or
            any(type(i) is not int or str(i) not in rows or str(i) in replace for i in remove)):
        raise ValueError("Specify a change using the current part numbers.")
    rows.update(replace)
    try:
        edited = json.dumps([row for k, row in rows.items() if int(k) not in remove] + add)
    except RecursionError as error:
        raise ValueError("Unexpected nesting in the part edit.") from error
    return parse_parts(edited)


@dataclass(frozen=True)
class Part:
    name: str
    shape: str
    x: float
    y: float
    z: float
    w: float
    d: float
    h: float

    @property
    def top(self):
        return self.z + self.h


def parse_parts(answer):
    if not isinstance(answer, str) or len(answer) > 16000:
        raise ValueError("Expected up to 16,000 characters of JSON.")
    text = answer.strip()
    if text.startswith("\x60\x60\x60") and text.endswith("\x60\x60\x60"):
        text = text[3:-3].strip().removeprefix("json").strip()
    try:
        rows = json.loads(text)
    except (ValueError, RecursionError) as error:
        raise ValueError("Expected a complete JSON array. Check the reply tab.") from error
    # Keep modest overruns inspectable and flag them in the scorecard.
    if not isinstance(rows, list) or not 1 <= len(rows) <= 40:
        raise ValueError("Preview accepts 1 to 40 parts in a JSON array.")
    parts = []
    for i, row in enumerate(rows, 1):
        if not isinstance(row, list) or len(row) != 8:
            raise ValueError(f"Part {i} needs a name, shape, X, Y, Z and three sizes.")
        name, shape, *values = row
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9 _-]{0,39}", name):
            raise ValueError(f"Part {i} needs a short English name.")
        if shape not in SHAPES:
            raise ValueError(f"Part {i} has an unknown shape.")
        if not all(type(v) in (int, float) and -100000 <= v <= 100000 for v in values):
            raise ValueError(f"Part {i} needs finite numbers within ±100,000 mm.")
        if min(values[3:]) < .01:
            raise ValueError(f"Part {i} sizes must be at least 0.01 mm.")
        parts.append(Part(name.lower(), shape, *values))
    return parts


def dimensions(parts):
    return (max(p.x+p.w/2 for p in parts) - min(p.x-p.w/2 for p in parts),
            max(p.y+p.d/2 for p in parts) - min(p.y-p.d/2 for p in parts),
            max(p.top for p in parts) - min(p.z for p in parts))


def touches(a, b):
    """Bounding boxes overlap or touch within 1 mm. This is a coarse fit check."""
    return (abs(a.x-b.x) <= (a.w+b.w)/2 + 1 and abs(a.y-b.y) <= (a.d+b.d)/2 + 1
            and a.z <= b.top + 1 and b.z <= a.top + 1)


def connected(parts):
    seen = {parts[0]}
    while True:
        more = {p for p in parts if p not in seen and any(touches(p, q) for q in seen)}
        if not more:
            return len(seen) == len(set(parts))
        seen.update(more)


def role(p):
    tokens = set(re.findall("[a-z]+", p.name))
    if tokens.intersection({"frame", "sill", "rim", "hub", "handle", "ridge", "spoke"}):
        return "other"
    for name, labels in (
        ("window", "window windows glass windshield windscreen"),
        ("door", "door entrance doorway"),
        ("wheel", "wheel wheels tire tyre tires tyres"),
        ("roof", "roof roofing rooftop"),
        ("trunk", "trunk stem"),
        ("crown", "crown canopy foliage leaf leaves greenery"),
        ("branch", "branch branches limb"),
        ("cabin", "cabin cab cockpit passenger compartment"),
        ("body", "block body chassis wall walls house building base main facade")):
        if tokens.intersection(labels.split()):
            return name
    return "other"


def checks(kind, precision, parts):
    def group(label):
        return [p for p in parts if role(p) == label]

    def largest(label):
        return max(group(label), key=lambda p: p.w*p.d*p.h, default=None)

    def near(a, b):
        return abs(a-b) <= 1

    def above(a, b):
        return a and b and a.top > b.top and a.z >= b.z and touches(a, b)

    results = {}

    def check(label, result):
        results[label] = bool(result)

    height = dimensions(parts)[2]
    check("Within the 18-part budget", len(parts) <= 18)
    check("Rests on the ground", near(min(p.z for p in parts), 0))
    check("All part bounds connected", connected(parts))
    check("No duplicate geometry", len({(p.shape, p.x, p.y, p.z, p.w, p.d, p.h) for p in parts}) == len(parts))
    if kind == "Custom":
        return results
    if kind == "Tree":
        trunk, crown = largest("trunk"), largest("crown")
        check("Upright trunk at ground level", trunk and trunk.shape not in ("cylinder_x", "cylinder_y")
              and near(trunk.z, 0) and trunk.h > max(trunk.w, trunk.d))
        check("Crown wider than trunk in X and Y", trunk and crown and crown.w > trunk.w and crown.d > trunk.d)
        check("Crown above and touching trunk", above(crown, trunk))
        if precision:
            check("Overall height 5000 mm", near(height, 5000))
            check("Trunk Ø400 × 2000 mm", trunk and trunk.shape == "cylinder_z" and
                  near(trunk.w, 400) and near(trunk.d, 400) and near(trunk.h, 2000))
            check("Crown 3200 mm wide, centered on top", trunk and crown and near(crown.w, 3200)
                  and near(crown.x, trunk.x) and near(crown.y, trunk.y) and near(crown.z, trunk.top))
        else:
            check("Tree height 2–40 m", 2000 <= height <= 40000)
            check("Branch extending from trunk", trunk and any(touches(b, trunk) and
                  (abs(b.x-trunk.x)+b.w/2 > trunk.w/2 or abs(b.y-trunk.y)+b.d/2 > trunk.d/2)
                  for b in group("branch")))
            check("Rounded or tapered foliage", crown and crown.shape in ("cone", "ellipsoid"))
        return results

    body = largest("body")
    if kind == "House":
        roof, doors, windows = largest("roof"), group("door"), group("window")

        def front(p):
            return (body and abs(p.y - (body.y-body.d/2)) <= p.d/2 + 1 and p.d < body.d/2 and
                    abs(p.x-body.x)+p.w/2 <= body.w/2 + 1 and body.z <= p.z < p.top <= body.top + 1)

        check("Main block on ground", body and near(body.z, 0) and body.shape == "box")
        check("Roof sits on and covers block", above(roof, body) and near(roof.z, body.top)
              and roof.w >= body.w+2*abs(roof.x-body.x) and roof.d >= body.d+2*abs(roof.y-body.y))
        check("Front door at ground level", any(front(p) and near(p.z, 0) and p.h > p.w for p in doors))
        check("Raised window on front wall", any(front(p) and p.z > body.z for p in windows))
        openings = [p for p in doors + windows if front(p)]
        check("Front openings do not overlap", len(openings) >= 2 and all(
            abs(a.x-b.x) >= (a.w+b.w)/2 or a.z >= b.top or b.z >= a.top
            for i, a in enumerate(openings) for b in openings[:i]))
        if precision:
            check("One 8000 × 6000 × 3000 mm block", body and len(group("body")) == 1
                  and near(body.w, 8000) and near(body.d, 6000) and near(body.h, 3000))
            check("Gable rises 2000 mm", roof and roof.shape == "gable" and near(roof.h, 2000))
            check("One 900 × 2100 mm door", len(doors) == 1 and near(doors[0].w, 900) and near(doors[0].h, 2100))
            check("Two matching front windows", len(windows) == 2 and all(front(w) for w in windows)
                  and windows[0].shape == windows[1].shape and near(windows[0].w, windows[1].w)
                  and near(windows[0].h, windows[1].h) and near(windows[0].z, windows[1].z))
        else:
            check("House height 2.5–12 m", 2500 <= height <= 12000)
            check("Door height 1.8–2.5 m", any(1800 <= p.h <= 2500 for p in doors))
        return results

    wheels, cabin = sorted(group("wheel"), key=lambda p: (p.x, p.y)), largest("cabin")
    four = len(wheels) == 4
    check("Long body with ground clearance", body and body.w > body.d > body.h and body.z > 0)
    check("Cabin above and attached to body", above(cabin, body) and cabin.w < body.w and cabin.d <= body.d)
    check("Exactly four wheels", four)
    check("Round wheels, axles along Y", four and all(
        w.shape == "cylinder_y" and near(w.w, w.h) and w.d < w.h for w in wheels))
    check("All wheels grounded at body sides", four and body and all(
        near(w.z, 0) and touches(w, body) and abs(abs(w.y-body.y)-body.d/2) <= w.d/2+1
        and abs(w.x-body.x)+w.w/2 <= body.w/2+1 for w in wheels))
    aligned = four and body and wheels[2].x-wheels[0].x >= max(w.w for w in wheels) and all(
        near(a.x, b.x) and near(a.y+b.y, 2*body.y) and abs(a.y-b.y) >= body.d/2
        and near(a.h, b.h) for a, b in (wheels[:2], wheels[2:]))
    check("Two symmetric pairs on distinct axles", aligned)
    if precision:
        check("Body 4200 × 1800 mm", body and near(body.w, 4200) and near(body.d, 1800))
        check("All four wheels Ø600 mm", four and all(near(w.w, 600) and near(w.h, 600) for w in wheels))
        check("Axle spacing 2600 mm", aligned and near(wheels[2].x-wheels[0].x, 2600))
    else:
        check("Passenger car length 2.5–6 m", body and 2500 <= body.w <= 6000)
        check("Glazing touches cabin", cabin and any(touches(p, cabin) for p in group("window")))
    return results
