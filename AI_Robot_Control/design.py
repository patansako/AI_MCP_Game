"""Small, replayable design plans. Only the engine resolves coordinates."""
from copy import deepcopy
from colorsys import rgb_to_hsv
from dataclasses import replace
import json
import re
from collections import Counter

from house import DEFAULTS, build_house, read_design
from object_mesh import Solid
from objects3d import SHAPES, connected, dimensions, touches


PALETTE = dict(red="d62e33", blue="2278cf", green="30965d", yellow="f6c335", orange="ec7024",
               black="262932", white="f9f7ef", gray="848b95", silver="bdc9d3", gold="e2ac40",
               brown="945231", wood="b57749", beige="e7ceac", pink="ed85af", purple="9047bb",
               cyan="42dcde", teal="288c8c", navy="22365b", glass="6298b5", cream="fce7c9")
HOUSE = {**DEFAULTS, "wall_color": "default", "door_color": "default", "roof_color": "default",
         "window_color": "default", "frame_color": "default", "chimney_color": "default"}
CAR = dict(length=4200, width=1800, body_height=610, cabin_height=600, wheel_diameter=600,
           wheelbase=2600, body_color="blue", wheel_color="black", glass_color="#34536a",
           mirrors=True, spoiler=False, headlights=True, bumpers=True)
FITTED = {"house": HOUSE, "car": CAR}
# Keep optional fields out of unedited v1 specs so existing history replays exactly.
CAR_OPTIONS = {"roof": True, "seat_color": "#34323a", "roof_color": "default"}
MEASUREMENT = r"\d\s*(?:mm|cm|m\b|ミリ|センチ|メートル)"
SUV = r"\bsuv\b"
SPORT = r"\bsports?[ -]+car\b|スポーツカー"
OPEN_TOP = (r"\b(?:roofless|open[- ]top|convertible|cabriolet|roadster)\b|"
            r"\b(?:no|without|remove|delete|take off)\s+(?:(?:a|the|its|car|hard|soft)\s+)*roof\b|"
            r"\broof (?:off|down)\b|オープンカー|(?:屋根|ルーフ)(?:を|が|の|は)?(?:な[いし]|無し|外|取|なく|要ら|いら)")
CLOSE_TOP = (r"\b(?:restore|replace|add|put back|bring back)\s+(?:(?:a|the|its|car)\s+)*roof\b|"
             r"\broof (?:back|on|up)\b|(?:屋根|ルーフ)を(?:戻|付|つけ)")
CONCEPT = """Imagine one real-world object before building. Identify explicit user requirements and estimate realistic overall full-size width and height in millimeters including supports. Describe only its recognizable silhouette, major connections and colors in under 30 words. No individual measurements. Return ONLY JSON in English:
{"object":"short name","requested":"explicit constraints","width_mm":number,"height_mm":number,"outline":"visual design"}
Request: """
HOUSE_PATTERN = r"\b(house|cottage|bungalow|detached home)\b|住宅|一戸建て|家を|家の|家$"
ASSEMBLY_SHAPES = (*SHAPES, "sphere", "wedge", "taper", "ring", "hexagon", "polygon")
CATALOG = ("Available solids: " + ", ".join(ASSEMBLY_SHAPES) + ". "
           "Use a box for a rectangle, a thin cylinder for a circle, a narrow box or rod for a line. "
           "Cylinder suffix is its axis. Taper narrows at the top. "
           "Polygon needs yaw 0 then a convex counterclockwise list of [x,z] vertices.\n")
FREE_CONCEPT = CATALOG + """Plan the requested object from these solids. Name essential parts, choose a shape for each and describe how they connect in the outline. Include counts, colors and the distinctive silhouette. Keep editable features separate. Omit excluded features. Return only JSON in English:
{"object":"object name","requested":"explicit requirements","width_mm":number,"height_mm":number,"outline":"one short sentence describing shapes and colors"}
width_mm is its overall longest horizontal dimension, height_mm vertical. Use full-size millimeters.
Request: """
FREEFORM = CATALOG + """Build a simple 3D object with the requested features. Return ONLY JSON in English:
{"object":"name","style":"short description","parts":[["id","shape","parent","place",X,Y,Z,"color"]]}
Use 3-8 essential groups. Give each feature a unique descriptive snake_case id. Estimate realistic positive sizes in millimeters. X length, Y depth, Z height of ONE part. Color #RRGGBB.
The first row is the main solid with parent "-" and place "root". Then attach to earlier ids. Place must be:
top, bottom, front, back, left, right (centered), top_left, top_right, top_back, top_front (on top near edge), front_base (touching front face, bottom aligned).
Symmetric groups MUST use one row: pair_top (2 on top separated in Y), pair_front (2 on front separated in X), legs (4 posts below corners), wheels (4 wheels on two axles).
Format for repeated wheels: ["wheels","cylinder_y","body","wheels",600,200,600,"black"] where body is the parent id. X along vehicle length.
Avoid overlaps. Keep removable parts separate. No extra accessories.
"""
ASSEMBLY = """Design one recognizable 3D object. First identify its silhouette, style and user constraints, then decompose it into connected solids. Fill missing sizes and colors with realistic defaults. Return ONLY JSON in English:
{"object":"name","style":"short description","requested":"only explicit user details","parts":[["id","shape","parent","placement",Xsize,Ysize,Zsize,"color"]]}
Each row is ONE component or symmetric group. Unique short snake_case id. Sizes in mm of ONE copy, positive, NOT coordinates. X width, Y depth, Z height. Color #RRGGBB or red,blue,green,yellow,black,white,brown,silver,gray,wood.
Shapes: box, sphere, cylinder_z (upright), cylinder_x, cylinder_y, cone, gable, wedge, taper (narrower top), ring, hexagon. Optional last number for yaw degrees.
First row is the main solid with parent "-" placement "root". Every other row names an earlier parent id. Placement EXACTLY one of:
top, bottom, left, right, front, back (center on that face, touching);
top_back (on top at rear edge), top_front, top_left, top_right;
legs (four identical posts under corners, ONE row), sides (one on each side), pair_front, pair_back, wheels (four identical round wheels, cylinder_y, length runs along X).
Use legs for chair/table legs. Put backrest top_back of seat. No floating parts. Do NOT create a dummy bounding box. Prefer 3-8 rows. No coordinates or comments.
Example chair:
{"object":"chair","style":"oak dining chair","requested":"wooden chair","parts":[["seat","box","-","root",460,450,48,"#AD683A"],["legs","box","seat","legs",46,46,420,"#864728"],["backrest","box","seat","top_back",450,42,445,"#AD683A"]]}
Example lamp:
{"object":"lamp","style":"round base, slim stem, flared shade","requested":"blue lamp","parts":[["base","cylinder_z","-","root",200,200,30,"blue"],["stem","cylinder_z","base","top",22,22,330,"silver"],["shade","taper","stem","top",240,240,145,"blue"]]}
Never add more legs after a legs row. Make the backrest thin in Y. Include only essential parts. For a convex polygon use shape "polygon", yaw 0 and append a counterclockwise list of [x,z] points. Use the requested colors.
"""
EDITS = CATALOG + """Edit the current assembly. Output ONLY changed fields, JSON object. Omit everything unchanged.
Allowed keys: colors (map part id to color), sizes (map id to [X,Y,Z] mm), scale (uniform multiplier),
set (array of complete new or replacement rows), remove (array of ids), style (short text).
Example: {"colors":{"seat":"red"}}. For twice the size return {"scale":2}.
Rows are [id,shape,parent,placement,Xsize,Ysize,Zsize,color,optional yaw degrees].
Placement: top,bottom,front,front_base,back,back_base,front_upper,back_upper,left,right,top_back,top_front,top_left,top_right,sides,legs,wheels,pair_front,pair_back,pair_top.
Keep ids stable. Use the exact id for a group, or id:1, id:2 etc for the color of just one copy. Refer to current parts, not the original outline.
"""


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def guide_assembly(prompt, concept):
    # Whole-object dimensions in the brief can be mistaken for individual part sizes.
    try:
        outline = _decode(concept).get("outline")
    except ValueError:
        return prompt
    if isinstance(outline, list):
        outline = ", ".join(s for s in outline[:6] if isinstance(s, str))
    if not isinstance(outline, str) or not outline.strip():
        return prompt
    return prompt + "\nSuggested silhouette (user request takes priority): " + compact(outline[:350])


def family(instruction, base=None):
    if base:
        return base["kind"]
    if re.search(HOUSE_PATTERN, instruction, re.I):
        return "house"
    if re.search(r"\b(?:convertible(?!\s+(?:sofa|bed|desk|table|chair))|roadster|cabriolet)\b|オープンカー|"
                 r"屋根(?:の|が)?(?:ない|なし|無し)車", instruction, re.I):
        return "car"
    if re.search(r"\b(car|automobile|sedan|coupe|hatchback|suv)\b|自動車|乗用車|スポーツカー|(?<![転列電汽貨])車[をのが。]|^車$", instruction, re.I):
        return "car"
    return "assembly"


def free_concept_prompt(instruction):
    return FREE_CONCEPT + instruction + _vehicle_hint(instruction)


def _vehicle_hint(instruction):
    if family(instruction) != "car":
        return ""
    hint = ("\nVehicle: X is the full length (width_mm in the outline), Y is across. Use body as root "
            "in the requested paint, ONE wheels row total (4 black cylinder_y tires automatically), "
            "and a shorter cabin on top of body. Z is each component's own thickness. "
            "Use the cabin itself for dark glass unless separate windows are requested. Never use zero sizes.")
    if not re.search(OPEN_TOP, instruction, re.I):
        hint += " Give the roof its own id roof on top of cabin."
    if re.search(SUV, instruction, re.I):
        hint += (" Typical SUV length 4300-5100 mm, overall height 1650-1950 mm. "
                 "Tall boxy cabin with dark glass, large tires.")
        if not re.search(OPEN_TOP, instruction, re.I):
            hint += " Thin roof panel 60-100 mm thick in body paint unless specified."
    elif re.search(SPORT, instruction, re.I):
        hint += (" Low sports coupe, about 4300 mm long and 1300 mm high. "
                 "Use dark glazing for the short sloping cabin, body paint for the thin roof.")
    return hint


def _car_defaults(instruction):
    if re.search(SUV, instruction, re.I):
        return dict(CAR, length=4650, width=1900, body_height=810, cabin_height=690,
                    wheel_diameter=740, wheelbase=2850)
    if re.search(SPORT, instruction, re.I):
        return dict(CAR, length=4350, body_height=580, cabin_height=440, wheel_diameter=660)
    return CAR


def design_prompt(instruction, base=None, *, freeform=False):
    kind = "assembly" if freeform else family(instruction, base)
    if base and re.fullmatch(r"(?:please\s+)?(?:change|modify|edit|update)\s+(?:the\s+|its\s+)?"
                             r"(?:roof|top panel)[.!? ]*|屋根を変更して[。 ]*", instruction.strip(), re.I):
        raise ValueError("What should change about the roof? Try “Make the roof black” or “Remove the roof”.")
    if kind in FITTED:
        current = base["spec"] if base else FITTED[kind]
        if kind == "car":
            current = {**CAR_OPTIONS, **(current if base else _car_defaults(instruction))}
        description = ("Single-storey house. windows is total front count (0-8), roof_rise 0 means flat. "
                       "Door dimensions include frame. Bare house color means wall_color."
                       if kind == "house" else
                       "Car. Set roof=false for no roof, convertible or open top. This exposes two seats "
                       "and a windshield. Set roof=true to close. Keep cabin_height positive in both cases. "
                       "Length along X, width Y. Four wheels. wheelbase is axle spacing. "
                       "Use roof_color for roof paint only. Bare car color means body_color. "
                       "Dimensions already match the vehicle type. Omit sizes unless the user requests them.")
        prompt = ("Design: " + description + " Return ONLY a flat JSON object of changed fields. "
                  "Keep everything unspecified. Use whole millimeters, booleans and English colors or #RRGGBB. "
                  'Optional style (short text), scale (uniform multiplier). To double return {"scale":2}. '
                  "Return {} to keep defaults. "
                  'For impossible features return {"error":"reason"}.\nCurrent design: ' + compact(current))
    elif base:
        prompt = EDITS + compact({k: v for k, v in base["spec"].items() if k not in ("outline", "requested")})
        if freeform:
            target = _edit_target(instruction, base["spec"])
            if target:
                prompt += "\nChange only this id: " + target
    else:
        prompt = FREEFORM + _vehicle_hint(instruction) if freeform else ASSEMBLY
        if re.search(r"\btable\b", instruction, re.I):
            prompt += ("\nFor four legs use ONE legs group below the tabletop. "
                       "A ball uses sphere, equal X Y Z diameter and placement top on the tabletop.")
    if base and base["scale"] != 1:
        prompt += (f"\nAll sizes above are before a {base['scale']:g}x multiplier. "
                   "Divide requested real sizes by that multiplier. Color edits never change scale.")
    if len(prompt) > 3900:
        raise ValueError("Design too large for a local follow-up. Use fewer groups.")
    return prompt + "\nRequest: " + instruction


def rgb(value):
    if not isinstance(value, str):
        raise ValueError("Use a color name or #RRGGBB.")
    value = value.lower().strip().replace("grey", "gray")
    code = PALETTE.get(value, value.removeprefix("#"))
    if not re.fullmatch("[0-9a-f]{6}", code):
        raise ValueError(f"Unknown color {value[:32]}. Use #RRGGBB.")
    return tuple(bytes.fromhex(code))


def number(v, low=.01, high=100000):
    if type(v) not in (int, float) or not low <= v <= high:
        raise ValueError(f"Expected a number from {low} to {high}.")
    return v


def _decode(text):
    if not isinstance(text, str) or len(text) > 16000:
        raise ValueError("Expected a short design.")
    text = text.strip().removeprefix("```json").strip().removesuffix("```").strip()
    try:
        # Some local completions append a quote or closing brace after a complete object.
        data, end = json.JSONDecoder().raw_decode(text)
        tail = text[end:]
        if not isinstance(data, dict) or tail not in ("", '"', "}"):
            raise ValueError
        compact(data)
    except (ValueError, RecursionError):
        raise ValueError("Return one complete JSON object.") from None
    if "error" in data:
        raise ValueError(str(data["error"])[:180])
    return data


def _profile(points):
    if not isinstance(points, list) or not 3 <= len(points) <= 16:
        raise ValueError("Use 3-16 convex polygon vertices.")
    if any(not isinstance(p, list) or len(p) != 2 for p in points):
        raise ValueError("Each polygon vertex must be [x,z].")
    for a, b in points:
        number(a, -100000)
        number(b, -100000)
    for i, (x, z) in enumerate(points):
        a, b = points[i-1]
        for j, (u, v) in enumerate(points):
            if j not in (i, (i-1) % len(points)) and (x-a)*(v-b) <= (z-b)*(u-a):
                raise ValueError("Use a convex polygon in counterclockwise order.")
    xs, zs = zip(*points)
    return tuple((2*(x-min(xs))/(max(xs)-min(xs))-1, 2*(z-min(zs))/(max(zs)-min(zs))-1)
                 for x, z in points)


def part_ids(parts):
    """Number copies in the deterministic order produced by the parent anchors."""
    counts = Counter(p.name for p in parts)
    indices = Counter()
    for part in parts:
        indices[part.name] += 1
        yield part.name if counts[part.name] == 1 else f"{part.name}:{indices[part.name]}"


def _edit_target(instruction, spec):
    # Only constrain unambiguous single-part commands. Adding a child needs a new id.
    if re.search(r"\b(add|attach|all|and|except|with|above|below|beside|under)\b|[,;]", instruction, re.I):
        return None
    names = {row[0].lower(): row[0] for row in spec["parts"]}
    if "roof" in names:
        instruction = re.sub(r"\btop panel\b", "roof", instruction, flags=re.I)
    tokens = re.findall(r"\b[a-z][a-z0-9_]*(?::\d+)?\b", instruction.lower())
    targets = {names[name] + suffix + index for token in tokens
               for name, suffix, index in [token.partition(":")] if name in names}
    return next(iter(targets)) if len(targets) == 1 else None


def _edit(spec, change):
    rows = {row[0]: row for row in spec["parts"]}
    if change.keys() - {"colors", "sizes", "remove", "set", "style"}:
        raise ValueError("Return just colors, sizes, set, remove, style or scale.")
    for key in ("remove", "set"):
        if not isinstance(change.get(key, []), list):
            raise ValueError(f"{key} must be an array.")
    for name in change.get("remove", []):
        if not isinstance(name, str) or name not in rows:
            raise ValueError("Cannot remove an unknown part.")
        del rows[name]
        for key in list(spec.get("copy_colors", {})):
            if key.partition(":")[0] == name:
                del spec["copy_colors"][key]
    for row in change.get("set", []):
        if not isinstance(row, list) or len(row) < 8 or not isinstance(row[0], str):
            raise ValueError("Use complete rows in set.")
        rows[row[0]] = row
    for key in ("colors", "sizes"):
        values = change.get(key, {})
        if not isinstance(values, dict):
            raise ValueError(f"Use known ids for {key}.")
        for name, value in values.items():
            if key == "colors" and ":" in name:
                spec.setdefault("copy_colors", {})[name] = value
                continue
            if name not in rows:
                raise ValueError(f"Use known ids for {key}.")
            if key == "colors":
                rows[name][7] = value
                for copy in list(spec.get("copy_colors", {})):
                    if copy.partition(":")[0] == name and copy not in values:
                        del spec["copy_colors"][copy]
            elif isinstance(value, list) and len(value) == 3:
                rows[name][4:7] = value
            else:
                raise ValueError("Expected [X,Y,Z] sizes.")
    spec["parts"] = list(rows.values())
    if not spec.get("copy_colors"):
        spec.pop("copy_colors", None)
    if "style" in change:
        spec["style"] = change["style"]


def _group_copies(rows, *, estimate_vehicle=False):
    """Small models sometimes emit one row per corner with offsets in the size fields."""
    if not 1 <= len(rows) <= 18 or not all(isinstance(r, list) and len(r) >= 8 and
                                           all(isinstance(s, str) for s in r[:4]) for r in rows):
        return
    root = rows[0]
    if root[2] in ("-", "root"):
        root[2:4] = ["-", "root"]
    if estimate_vehicle:
        # Some replies annotate the glass cabin with empty polygons. Only fold
        # unreferenced, zero-volume annotations into the existing glazing.
        cabin = next((r for r in rows if r[0] == "cabin" and r[2] == root[0]), None)
        parents = {r[2] for r in rows}
        empty = [r for r in rows if r[1:3] == ["polygon", "cabin"] and len(r) == 8
                 and r[4:7] == [0, 0, 0] and r[0] not in parents and
                 ("window" in r[0] or r[0] == "windshield")]
        if cabin and empty:
            cabin[7] = empty[0][7]
            rows[:] = [r for r in rows if r not in empty]
    for name in ("wheel", "leg"):
        copies = [r for r in rows[1:] if re.fullmatch(name + r"(?:s|_.*|\d+)?", r[0], re.I)]
        if len(copies) != 4 or any(r[2] != root[0] or len(r) != 8 or r[7] != copies[0][7] for r in copies):
            continue
        if any(r[2] in {c[0] for c in copies} for r in rows):
            continue
        x, y, z = (min(number(c[i]) for c in copies) for i in (4, 5, 6))
        if name == "wheel":
            if not all(c[1].startswith("cylinder_") for c in copies):
                continue
            # Use the largest proposed diameter that fits both axles.
            diameters = [v for v in (x, z) if y < v <= number(root[4])*.38]
            if not diameters and estimate_vehicle:
                # Four corners sometimes contain footprint offsets instead of sizes.
                diameters = [number(root[4])*.16]
                y = diameters[0]*.32
            if not diameters:
                raise ValueError("Use one wheels group with matching X and Z diameter and thinner Y.")
            shape, x, z = "cylinder_y", max(diameters), max(diameters)
        else:
            if not all(c[1] == copies[0][1] for c in copies):
                continue
            shape = "cylinder_z" if copies[0][1].startswith("cylinder_") else copies[0][1]
            if 2*x >= number(root[4]) or 2*y >= number(root[5]):
                # Half-extents specify the corner positions and leave no gaps between posts.
                x = y = min(root[4], root[5])*.15
        group = [name+"s", shape, root[0], name+"s", x, y, z, copies[0][7]]
        rows[:] = [r for r in rows if r not in copies] + [group]


def _anchors(parent, place, w, d, h, spacing=None):
    x, y, z = parent.x, parent.y, parent.z
    dx, dy = (parent.w-w)/2, (parent.d-d)/2
    mid = z+(parent.h-h)/2
    if place in ("top", "top_back", "top_front", "top_left", "top_right"):
        return [(x+{"top_left": -dx, "top_right": dx}.get(place, 0),
                 y+{"top_back": dy, "top_front": -dy}.get(place, 0), parent.top)]
    if place == "bottom":
        return [(x, y, z-h)]
    if place == "pair_top":
        if 2*d > parent.d:
            raise ValueError("Each pair_top copy must fit half the parent depth.")
        return [(x, y+s*parent.d/4, parent.top) for s in (-1, 1)]
    if place in ("front_base", "back_base", "front_upper", "back_upper"):
        sign = -1 if place.startswith("front") else 1
        return [(x, y+sign*(parent.d+d)/2, z if place.endswith("base") else parent.top-h)]
    if place in ("left", "right", "sides"):
        signs = {"left": [-1], "right": [1], "sides": [-1, 1]}[place]
        return [(x+s*(parent.w+w)/2, y, mid) for s in signs]
    if place in ("back", "front", "pair_front", "pair_back"):
        sign = -1 if place.endswith("front") else 1
        return [(x+a, y+sign*(parent.d+d)/2, mid)
                for a in ([-dx*.85, dx*.85] if place.startswith("pair") else [0])]
    if place == "legs":
        if dx*.9 < w/2 or dy*.9 < d/2:
            raise ValueError("Legs too thick for four corners.")
        return [(x+i*dx*.9, y+j*dy*.9, z-h) for i in (-1, 1) for j in (-1, 1)]
    if place == "wheels":
        spacing = spacing or parent.w*.62
        if w != h or d >= h or not w <= spacing <= parent.w-w:
            raise ValueError("Use round wheels that fit the wheelbase and body.")
        return [(x+i*spacing/2, y+j*parent.d/2, z-h*.34) for i in (-1, 1) for j in (-1, 1)]
    raise ValueError(f"Unknown placement {place[:32]}. Use top for centered, legs for four posts below corners.")


def _assembly(spec, spacing=None):
    rows = spec.get("parts")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 18:
        raise ValueError("Use 1-18 component groups.")
    groups, parts = {}, []
    for row in rows:
        if not isinstance(row, list) or len(row) not in (8, 9, 10):
            raise ValueError("Expected eight fields plus optional yaw and polygon.")
        name, shape, parent, place, w, d, h, color, *extra = row
        if (not all(isinstance(x, str) for x in row[:4]) or not re.fullmatch("[a-zA-Z][a-zA-Z0-9_]{0,31}", name)
                or name in groups):
            raise ValueError("Use unique short English ids and string shape, parent and placement.")
        if shape not in ASSEMBLY_SHAPES:
            raise ValueError("Unknown shape " + shape[:32])
        for size in (w, d, h):
            number(size)
        yaw = number(extra[0], -360, 360) if extra else 0
        profile = _profile(extra[1]) if shape == "polygon" and len(extra) == 2 else ()
        if (shape == "polygon") != bool(profile) or (len(extra) == 2 and not profile):
            raise ValueError("Only polygon needs an extra list of vertices.")
        if not parts and place == "root" and parent == "-":
            points = [(0, 0, 0)]
        elif parent in groups:
            if place == "wheels" and (shape != "cylinder_y" or yaw):
                raise ValueError("Wheels must use cylinder_y with no rotation.")
            if place == "legs" and shape in ("cylinder_x", "cylinder_y"):
                raise ValueError("Upright legs use cylinder_z.")
            points = [pt for p in groups[parent] for pt in _anchors(p, place, w, d, h, spacing)]
        else:
            raise ValueError("First row must use - and root. Other parents must be earlier ids.")
        if len(points)+len(parts) > 64:
            raise ValueError("Too many repeated parts.")
        group = [Solid(name, shape, *pt, w, d, h, rgb(color), yaw, profile) for pt in points]
        groups[name] = group
        parts.extend(group)
    colors = spec.get("copy_colors", {})
    if colors:
        ids = list(part_ids(parts))
        if colors.keys() - {key for key in ids if ":" in key}:
            raise ValueError("Unknown copy id. Use a numbered copy from Parts.")
        parts = [replace(p, color=rgb(colors[key])) if key in colors else p for key, p in zip(ids, parts)]
    ground = min(p.z for p in parts)
    return [replace(p, z=p.z-ground) for p in parts]


def _fit_vehicle(rows, width, height):
    """Bound estimated proportions only. Keep the model's shapes, groups and attachments."""
    def bound(value, low, high):
        return max(low, min(high, value))

    body = rows[0]
    length = body[4]
    # Small models often report the cross-car width as the longest dimension.
    if width < 2 * height:
        width = bound(length, 2.4 * height, 3.5 * height)
    body[5] = bound(body[5], .33 * length, .44 * length)
    # A roof directly on the body means the body already includes the cabin.
    integrated = any(r[0] == "roof" and r[2] == body[0] for r in rows)
    body[6] = (bound(body[6], .25 * length, .38 * length) if integrated else
               bound(body[6], .12 * length, .19 * length))
    for row in rows[1:]:
        if row[3] == "wheels" and row[2] == body[0]:
            row[4] = row[6] = bound(row[4], .14 * length, .19 * length)
            row[5] = bound(row[5], .24 * row[4], .38 * row[4])
        elif row[0] == "cabin" and row[2] == body[0]:
            row[4] = bound(row[4], .48 * length, .82 * length)
            row[5] = bound(row[5], .8 * body[5], body[5])
            row[6] = bound(row[6], .1 * length, .18 * length)
        elif row[0] == "roof" and row[3].startswith("top"):
            parent = next(p for p in rows if p[0] == row[2])
            row[4] = min(row[4], parent[4])
            row[5] = min(row[5], parent[5])
            row[6] = min(row[6], .025 * length)
        elif (integrated and row[2] == body[0] and "window" in row[0]
              and row[3] in ("front_base", "back_base")):
            # Glass on a combined cabin/body is a thin panel above the wheel line.
            row[3] = row[3].replace("_base", "_upper")
            row[5] = min(row[5], .025 * body[5])
            row[6] = min(row[6], .46 * body[6])
    return width


def _fit_silhouette(rows, instruction, width, height):
    """Shape the model's existing body, glass and roof together in the X/Z plane."""
    sport = bool(re.search(SPORT, instruction, re.I))
    if not sport and not re.search(SUV, instruction, re.I):
        return width, height
    if re.search(r"\b(?:toy|miniature|model|scale|cartoon|boxy|blocky|tiny|lego)\b", instruction, re.I):
        return width, height
    body = rows[0]
    cabin = next((r for r in rows if r[0] == "cabin" and r[2] == body[0]), None)
    roof = next((r for r in rows if r[0] == "roof" and r[2] == "cabin"), None)
    if not cabin or not roof or any(len(r) != 8 for r in (body, cabin, roof)):
        return width, height
    if body[1] not in ("box", "taper") or cabin[1] not in ("box", "taper", "gable"):
        return width, height

    defaults = _car_defaults(instruction)
    if not 3800 <= width <= 5300:
        width = defaults["length"]
    height = max(1150, min(1430, height)) if sport else max(1650, min(1950, height))
    length = body[4]
    # The wheel anchors put 66% of each tire above the bottom of the body.
    # Keep a margin below the hood even when the model estimates very large tires.
    wheels = next(r for r in rows if r[3] == "wheels" and r[2] == body[0])
    wheels[4] = wheels[6] = min(wheels[4], length*.16, height*length/width*.55)
    wheels[5] = min(wheels[5], wheels[4]*.36)
    if rgb(wheels[7]) == rgb(body[7]) and not re.search(r"\b(?:wheels?|tires?|tyres?|entirely|all)\b|タイヤ|車輪", instruction, re.I):
        wheels[7] = CAR["wheel_color"]
    body[5] = max(.39*length, body[5])
    body[1] = "polygon"
    nose = .18 if sport else .58
    body.extend([0, [[-1, -.45], [-.94, -1], [.94, -1], [1, -.4],
                     [1, nose], [.78, 1], [-.86, 1], [-1, .65]]])

    # The flat top edge of each extrusion is the support for the next part.
    cabin[1], cabin[3] = "polygon", "top"
    cabin[4] = max(.49*length, min(.61*length, cabin[4])) if sport else max(.65*length, min(.76*length, cabin[4]))
    cabin[5] = min(body[5]*.94, max(cabin[5], body[5]*.86))
    cabin[6] = body[6]*max(.62 if sport else .75, min(.82 if sport else 1, cabin[6]/body[6]))
    if rgb(cabin[7]) == rgb(body[7]) and not re.search(r"\b(?:glass|cabin|windows?)\b", instruction, re.I):
        cabin[7] = CAR["glass_color"]
    span = .51 if sport else .81
    cabin.extend([0, [[-1, -1], [1, -1], [span, 1], [-span, 1]]])
    roof[1:7] = ["box", cabin[0], "top", cabin[4]*span, cabin[5], max(.01*length, roof[6])]
    # A separate glass panel cannot share the roof's mounting face. Attach it
    # to the matching side of the cabin and retain the model's editable ID.
    for panel in rows:
        if (len(panel) == 8 and panel[2] == cabin[0] and panel[3].startswith("top")
                and panel[0] in ("glass", "glass_front", "glass_back", "side_window")):
            side = "back" if panel[3] == "top_back" or panel[0] == "glass_back" else "front"
            panel[1:7] = ["polygon", cabin[0], side, cabin[4]*.92, length*.004, cabin[6]*.86]
            panel.extend([0, cabin[-1]])
    return width, height


def _fit_concept(spec, parts, concept, instruction, *, vehicle=False, fit_surfaces=False):
    """Fit a new assembly once. Future edits work directly in resolved mm."""
    try:
        brief = _decode(concept)
        width, height = number(brief.get("width_mm", 0)), number(brief.get("height_mm", 0))
    except ValueError:
        spec["outline"] = "No usable scale estimate. Using the assembly dimensions."
        return parts
    spec["outline"] = str(brief.get("outline", ""))[:500]
    # An explicit user dimension takes priority over estimated proportions.
    if re.search(MEASUREMENT, instruction, re.I):
        return parts
    rows = spec["parts"]
    if vehicle and any(row[3] == "wheels" and row[2] == rows[0][0] for row in rows):
        width = _fit_vehicle(rows, width, height)
        if fit_surfaces:
            width, height = _fit_silhouette(rows, instruction, width, height)
        parts = _assembly(spec)
    w, _, h = dimensions(parts)
    horizontal = width/w
    # Fit long supports first. Uniformly shrinking a post and its housing
    # along Z could leave a circular fitting taller than the mounting face.
    supports = [r for r in rows if r[6] >= .6*h and r[6] > 2*max(r[4:6]) and r[3] == "root"]
    for row in rows:
        for i in (4, 5, 6):
            row[i] = round(row[i]*horizontal, 4)
    if supports:
        post = supports[0]
        remaining = height-(h*horizontal-post[6])
        if remaining > .25*height:
            post[6] = round(remaining, 4)
            if post[0] in ("pole", "post", "stem"):
                post[4] = post[5] = min(post[4], post[5], remaining*.14)
            return _assembly(spec)
    adjustable = [r for r in rows if r[1] != "sphere" and r[3] != "wheels" and
                  r[0] not in ("entrance", "dial", "porthole")]
    # Keep round details circular. Measure their contribution to the overall
    # height by comparing the bounds at two different vertical scales.
    if adjustable:
        for row in adjustable:
            row[6] /= 2
        half = dimensions(_assembly(spec))[2]
        delta = h*horizontal-half
        if delta > .001 and height > half-delta:
            scale = 1+(height-half)/delta
        else:
            scale = 2
        for row in adjustable:
            row[6] = round(row[6]*scale, 4)
    return _assembly(spec)

def _house(spec):
    parts = build_house(read_design(compact({key: spec[key] for key in DEFAULTS})))
    for p in parts:
        role = {"siding": "wall", "panel": "door", "seam": "roof", "ridge": "roof"}.get(p.name) or str(p.name)
        role = "wall" if role.endswith("_wall") else "roof" if role.startswith("roof") else role
        color = spec.get(role+"_color", "default")
        yield Solid(**vars(p), color=rgb(color) if color != "default" else ())


def _car(s):
    length, width, h = s["length"], s["width"], s["body_height"]
    ch, dia, ax = s["cabin_height"], s["wheel_diameter"], s["wheelbase"]
    paint, glass = s["body_color"], s["glass_color"]
    if not length > width > h > dia*.6 or not dia*1.1 < ax <= length-dia or ch > width:
        raise ValueError("Check body proportions, tire diameter, cabin and wheelbase.")
    # Both wheel pairs use one relation. Detail positions derive from their resolved hubs.
    rows = [["body", "polygon", "-", "root", length, width, h, paint, 0,
             [[-1, -.5], [-.94, -1], [.94, -1], [1, -.42], [1, .45], [.84, 1], [-.87, 1], [-1, .6]]],
            ["wheel", "cylinder_y", "body", "wheels", dia, dia*.34, dia, s["wheel_color"]]]
    closed = s.get("roof", True)
    if closed:
        rows.extend([["cabin_window", "taper", "body", "top", length*.57, width*.91, ch, glass],
                     ["roof", "box", "cabin_window", "top", length*.36, width*.71, h*.07,
                      paint if s.get("roof_color", "default") == "default" else s["roof_color"]]])
    parts = _assembly({"parts": rows}, ax)
    body = parts[0]
    top, z = body.top, body.z

    def add(name, shape, x, y, bottom, w, d, height, color, profile=()):
        parts.append(Solid(name, shape, x, y, bottom, w, d, height, rgb(color), profile=profile))

    if not closed:
        upholstery = s.get("seat_color", CAR_OPTIONS["seat_color"])
        add("cockpit", "box", 0, 0, top, length*.46, width*.84, ch*.035, "#171d27")
        add("dashboard", "taper", length*.168, 0, top, length*.108, width*.82, ch*.19, "#303541")
        slope = ((.78, -1), (1, -1), (-.78, 1), (-1, 1))
        add("windshield", "polygon", length*.194, 0, top, length*.108, width*.84, ch*.86, glass, slope)
        for side in (-1, 1):
            add("windshield_frame", "polygon", length*.194, side*width*.427, top,
                length*.108, width*.024, ch*.86, paint, slope)
            y = side*width*.207
            add("seat", "taper", -length*.038, y, top+ch*.035, length*.17, width*.33, ch*.14, upholstery)
            add("backrest", "polygon", -length*.12, y, top+ch*.035, length*.085, width*.32,
                ch*.62, upholstery, ((-.05, -1), (1, -1), (0, 1), (-1, 1)))
            add("headrest", "taper", -length*.141, y, top+ch*.655, length*.043, width*.19, ch*.21, upholstery)

    for tire in parts[1:5]:
        sign = 1 if tire.y > 0 else -1
        for name, radius, depth, color in (("rim", .355, .182, "silver"), ("hub", .233, .19, "#414959"),
                                           ("cap", .1, .20, "silver")):
            add(name, "cylinder_y", tire.x, tire.y+sign*dia*depth, dia*(.5-radius),
                2*radius*dia, dia*.04, 2*radius*dia, color)
    for side in (-1, 1):
        # Posts follow the slope of the cabin. Glass is the exposed cabin surface.
        if closed:
            add("pillar", "taper", 0, side*width*.395, top, length*.035, width*.137, ch, paint)
        add("sill", "box", 0, side*width*.5, z+h*.12, ax-dia, width*.025, h*.08, "#323641")
        for offset in (-.45, 0, .45):
            add("door_seam", "box", offset*(ax-dia), side*width*.5, z+h*.2,
                length*.002, width*.003, h*.79, "#4a3540")
        add("handle", "box", -length*.036, side*width*.504, z+h*.74,
            length*.04, width*.025, h*.06, "silver")
        if s["mirrors"]:
            add("mirror", "ellipsoid", length*.225, side*width*.488, top+ch*.04,
                length*.055, width*.18, ch*.17, paint)
        for end in (-1, 1):
            if end < 0 or s["headlights"]:
                add("headlight" if end > 0 else "taillight", "box", end*length*.497,
                    side*width*.34, z+h*.55, length*.018, width*.23, h*.16,
                    "#fff2c2" if end > 0 else "#b40916")
        if s["bumpers"]:
            add("bumper", "box", side*length*.496, 0, z+h*.17, length*.025, width*.96, h*.13, "#353b45")
    add("grille", "box", length*.502, 0, z+h*.33, length*.01, width*.47, h*.3, "#1d232a")
    if s["spoiler"]:
        for side in (-1, 1):
            add("brace", "box", -length*.414, side*width*.26, top-h*.05,
                length*.032, width*.026, h*.24, "black")
        add("spoiler", "box", -length*.414, 0, top+h*.19, length*.09, width*.91, h*.074, paint)
    return parts


def _matches(color, name):
    if not color:
        return False
    target = rgb(name)
    if name.startswith("#"):
        return color == target
    hue, saturation, light = rgb_to_hsv(*color)
    if name in ("black", "white", "gray", "silver"):
        return (light <= 64 if name == "black" else
                light >= 215 and saturation < .18 if name == "white" else saturation < .28 and 65 < light < 235)
    delta = abs(hue-rgb_to_hsv(*target)[0])
    return min(delta, 1-delta) < (.10 if name == "blue" else .075) and saturation > .22


def _requirements(instruction, kind, spec, parts, factor):
    """Independently check common explicit constraints, including color-only edits."""
    text = instruction.lower().replace(",", "")
    if kind == "car":
        text = re.sub(OPEN_TOP, " ", text)
    if re.search(r"\b(without|remove|delete|except|instead of|no)\b|なし|外し|消し|削除|なく", text):
        return
    for jp, en in (("赤", "red"), ("青", "blue"), ("緑", "green"), ("黒", "black"),
                   ("白", "white"), ("黄", "yellow"), ("紫", "purple"), ("茶色", "brown")):
        text = text.replace(jp, " "+en+" ")
    colors = re.findall(r"#[0-9a-f]{6}\b|\b(?:red|blue|green|black|white|yellow|purple|pink|brown|gray|silver|orange)\b", text)
    for name in colors:
        targets = {p.color for p in parts}
        if len(colors) == 1 and kind in FITTED:
            fields = ({"wheel": r"wheels?|tires?|車輪|タイヤ|ホイール", "glass": r"glass|windows?|窓",
                       "roof": r"roof|top panel|屋根|ルーフ",
                       "seat": r"seats?|upholstery|座席|シート"}
                      if kind == "car" else
                      {"roof": "roof|屋根", "door": "door|ドア", "window": "window|窓",
                       "chimney": "chimney|煙突", "frame": "frame|枠"})
            key = "body" if kind == "car" else "wall"
            for role, pattern in fields.items():
                if re.search(rf"{name}\s+(?:{pattern})|(?:{pattern})(?: only| to|を|だけ|の色を|\s)*{name}", text):
                    key = role
                    break
            main = re.search(rf"{name}\s+(?:sports |passenger )?(?:car|house)|{name}\s*い?(?:家|車)", text)
            if main:
                key = "body" if kind == "car" else "wall"
            if main or key not in ("body", "wall") or not any(re.search(p, text) for p in fields.values()):
                value = spec.get(key+"_color", "default")
                targets = {rgb(value)} if value != "default" else set()
        if not any(_matches(color, name) for color in targets):
            raise ValueError(f"Missing requested color {name}. Assign it to the requested component.")
    for match in re.finditer(r"(\d+(?:\.\d+)?)\s*(mm|cm|m|ミリ|センチ|メートル)(?![a-z])", text):
        value = float(match[1])*{"m": 1000, "メートル": 1000, "cm": 10, "センチ": 10}.get(match[2], 1)
        sizes = ([v*factor for k, v in spec.items() if type(v) is int and k != "windows"]
                 if kind in FITTED else [v for p in parts for v in (p.w, p.d, p.h)])
        if not any(abs(v-value) < .01 for v in sizes + list(dimensions(parts))):
            raise ValueError(f"Missing specified measurement {value:g} mm.")


def _check(parts, spec, instruction, kind):
    if max(dimensions(parts)) > 100000 or any(min(p.w, p.d, p.h) < .01 for p in parts):
        raise ValueError("Design outside size limits (0.01 to 100000 mm).")
    if not connected(parts):
        raise ValueError("Disconnected parts. Attach each group to its parent.")
    if len({(p.shape, p.x, p.y, p.z, p.w, p.d, p.h, p.yaw) for p in parts}) != len(parts):
        raise ValueError("Repeated geometry. Specify each symmetric group just once.")
    supports = {row[0] for row in spec.get("parts", []) if row[3] in ("legs", "wheels")}
    for p in parts:
        if p.name in supports | {"wheel", "wheels", "leg", "legs"} and abs(p.z) > 1:
            raise ValueError(f"{p.name} must touch the ground.")
    if kind == "assembly":
        rows = spec["parts"]
        if any(row[3] == "legs" for row in rows) and any(
                "leg" in row[0] and row[3] != "legs" for row in rows):
            raise ValueError("Use ONE legs row only. Remove all extra leg rows.")
        if "chair" in spec["object"].lower():
            if any(p.name in ("back", "backrest") and p.d > .4*p.h for p in parts):
                raise ValueError("Chair backrest must be thin in Y.")
        for i, a in enumerate(parts):
            for b in parts[:i]:
                if not touches(a, b):
                    continue
                overlap = (min(a.w, b.w, (a.w+b.w)/2-abs(a.x-b.x)),
                           min(a.d, b.d, (a.d+b.d)/2-abs(a.y-b.y)),
                           min(a.top, b.top)-max(a.z, b.z))
                if min(overlap) > .01 and all(o >= .65*min(x, y)
                        for o, x, y in zip(overlap, (a.w, a.d, a.h), (b.w, b.d, b.h))):
                    raise ValueError(f"{a.name} overlaps {b.name}. Use different faces.")
    names = " ".join(p.name for p in parts)
    for word, jp, label in (("door", "ドア", "door"), ("window", "窓", "window"),
                            ("chimney", "煙突", "chimney"), ("spoiler", "スポイラー", "spoiler"),
                            ("wheel", "車輪", "wheel"), ("mirror", "ミラー", "mirror"),
                            ("headlight", "ヘッドライト", "headlight"), ("backrest", "背もたれ", "backrest")):
        if (re.search(rf"\b{word}s?\b|{jp}", instruction, re.I) and label not in names
                and not re.search(r"remove|without|\bno\b|delete|なし|外し|消し|削除|なく", instruction, re.I)):
            raise ValueError("Missing requested component: " + word)
    if kind == "house":
        match = re.search(r"(\d+|one|two|three|four|five|six|seven|eight)\s+(?:front )?windows?\b|窓を?(\d+)(?:つ|個|枚)", instruction.lower())
        if match:
            n = match[1] or match[2]
            words = list(map(str, "zero one two three four five six seven eight".split()))
            count = int(n) if n.isdigit() else words.index(n)
            if spec["windows"] != count:
                raise ValueError(f"Expected {count} windows.")


def _check_freeform(instruction, spec, base, change, scale):
    if base:
        target = _edit_target(instruction, base["spec"])
        if target:
            edited = set(change.get("colors", {})) | set(change.get("sizes", {}))
            edited.update(change.get("remove", []))
            edited.update(row[0] for row in change.get("set", []))
            if scale != 1 or edited != {target}:
                raise ValueError(f"Change only {target}. Keep other ids and scale unchanged.")
        return
    if family(instruction) != "car":
        return
    rows = spec["parts"]
    if (not re.search(r"\b(?:without|no|two|three|six|eight|\d+)\s+(?:wheels?|tires?)\b", instruction, re.I)
            and sum(row[3] == "wheels" for row in rows) != 1):
        raise ValueError("Use one wheels group on the body for four tires.")
    if re.search(SUV, instruction, re.I) and not re.search(OPEN_TOP, instruction, re.I):
        if not any(r[0] == "roof" and r[3].startswith("top") for r in rows):
            raise ValueError("Give the SUV a separate roof id on top of the cabin.")
    paint = re.search(r"\b(\w+)\s+(?:sports? |suv )?(?:suv|car)\b", instruction.lower())
    if paint and paint[1] in PALETTE and not _matches(rgb(rows[0][7]), paint[1]):
        raise ValueError(f"Use {paint[1]} paint on the main body.")


def _normalize_groups(rows, instruction):
    """Resolve unambiguous placement aliases and round solids before checking anchors."""
    if not rows or not isinstance(rows[0], list) or len(rows[0]) < 8:
        return
    estimated = not re.search(MEASUREMENT, instruction, re.I)
    table = re.search(r"\btable\b", instruction, re.I)
    for row in rows:
        if not isinstance(row, list) or len(row) != 8 or not isinstance(row[3], str):
            continue
        if row[3] in ("top_center", "bottom_center"):
            row[3] = row[3].removesuffix("_center")
        if not estimated:
            continue
        if table and row[3] == "legs" and row[2] == rows[0][0] and row[1] in ("box", "cylinder_z", "taper"):
            # Corner coordinates can survive grouping as implausibly thick posts.
            limit = min(number(rows[0][4]), number(rows[0][5]))*.12
            row[4], row[5] = min(number(row[4]), limit), min(number(row[5]), limit)
        if row[1] == "sphere":
            # A model may put the center's X/Y offsets in the first two size fields.
            diameter = min(number(v) for v in row[4:7])
            row[4:7] = [diameter]*3
        if row[3] == "wheels" and row[1] in ("cylinder_x", "cylinder_y", "cylinder_z"):
            row[1] = "cylinder_y"
            diameter = min(number(row[4]), number(row[6]))
            row[4:7] = [diameter, min(number(row[5]), .38*diameter), diameter]


def design(instruction, answer, base=None, concept=None, *, freeform=False, legacy=False,
           assembly_version=3):
    """Merge an edit into a copy. A failed attempt cannot mutate the preview."""
    kind = "assembly" if freeform else family(instruction, base)
    if freeform and not base and isinstance(answer, str) and answer.rstrip().endswith("]]"):
        # Accept a complete parts array when only the outer closing brace is missing.
        answer = answer.rstrip() + "}"
    change = _decode(answer)
    scale = number(change.pop("scale", 1), .01, 100)
    initial = FITTED.get(kind, {})
    if kind == "car" and not base and assembly_version >= 3 and not legacy:
        initial = _car_defaults(instruction)
    spec = deepcopy(base["spec"] if base else initial)
    if kind in FITTED:
        defaults = {**CAR, **CAR_OPTIONS} if kind == "car" else HOUSE
        if (change.keys() | spec.keys()) - (defaults.keys() | {"style"}):
            raise ValueError("Use only the keys in Current design and optional style or scale.")
        spec.update(change)
        for key, default in defaults.items():
            value = spec.get(key, default)
            if type(value) is not type(default):
                raise ValueError("Wrong type for " + key)
            if key.endswith("_color") and not (value == default == "default"):
                rgb(value)
            if type(value) is int:
                number(value, 0 if kind == "house" else 1)
        if kind == "car":
            if initial != CAR and not re.search(MEASUREMENT, instruction, re.I):
                # A full vehicle height is often repeated as both component heights.
                for field in ("body_height", "cabin_height", "wheel_diameter"):
                    nominal = initial[field]
                    if not .8*nominal <= spec[field] <= 1.2*nominal:
                        spec[field] = nominal
            if re.search(CLOSE_TOP, instruction, re.I):
                if not spec.get("roof", True):
                    raise ValueError('Restore the roof with {"roof":true}.')
            elif re.search(OPEN_TOP, instruction, re.I) and spec.get("roof", True):
                raise ValueError('For an open car return {"roof":false}.')
            if base and re.fullmatch(r"(?:please )?(?:(?:remove|restore|take off) (?:only )?(?:the )?roof|"
                                     r"(?:屋根|ルーフ)(?:だけ)?を(?:外して|取って|戻して)(?:ください)?)[.!。]*",
                                     instruction, re.I):
                if scale != 1 or any(spec.get(k, v) != base["spec"].get(k, v)
                                     for k, v in defaults.items() if k != "roof"):
                    raise ValueError("Change only roof. Preserve all other values.")
        parts = list(_house(spec)) if kind == "house" else _car(spec)
    else:
        if kind != "assembly":
            raise ValueError("Unsupported design family.")
        if base:
            _edit(spec, change)
            if (freeform and scale == 1 and spec["parts"] == base["spec"]["parts"]
                    and spec.get("copy_colors") == base["spec"].get("copy_colors")):
                raise ValueError("No parts changed. Use remove, set, sizes or colors with the exact part ids.")
        else:
            spec = change
        if (spec.keys() - {"object", "style", "requested", "parts", "outline", "copy_colors"}
                or not isinstance(spec.get("object"), str) or not isinstance(spec.get("copy_colors", {}), dict)):
            raise ValueError("Use object, style, requested and parts.")
        if not base and isinstance(spec.get("parts"), list):
            if freeform:
                estimate = (assembly_version >= 3 and not legacy and concept and family(instruction) == "car"
                            and not re.search(MEASUREMENT, instruction, re.I))
                _group_copies(spec["parts"], estimate_vehicle=estimate and not re.search(
                    r"\b(?:windows?|windshield|glass)\b|窓|ガラス", instruction, re.I))
            if assembly_version >= 3 and not legacy:
                _normalize_groups(spec["parts"], instruction)
            for row in spec["parts"]:
                if (isinstance(row, list) and len(row) == 8 and row[1] in ("cylinder_z", "cylinder_x", "cylinder_y")
                        and row[3] in ("front", "back") and row[0] in ("entrance", "porthole", "dial", "clock_face")):
                    # A circular face on a vertical wall has its normal along Y.
                    row[1] = "cylinder_y"
                    row[5], row[6] = min(number(row[5]), number(row[6]), number(row[4])*.08), row[4]
        parts = _assembly(spec)
        if freeform and not legacy:
            _check_freeform(instruction, spec, base, change, scale)
        if freeform and re.search(OPEN_TOP, instruction, re.I) and not re.search(CLOSE_TOP, instruction, re.I):
            if any("roof" in p.name.lower() for p in parts):
                raise ValueError("Remove all roof groups. Keep unrelated parts.")
        if concept and not base:
            parts = _fit_concept(spec, parts, concept, instruction,
                                 vehicle=freeform and not legacy and family(instruction) == "car",
                                 fit_surfaces=assembly_version >= 3)
    if not isinstance(spec.get("outline", ""), str):
        raise ValueError("Expected a visual description.")
    for key in ("style", "object", "requested"):
        if not isinstance(spec.get(key, ""), str) or len(spec.get(key, "")) > 240:
            raise ValueError("Use short text for " + key)
    factor = number(scale*(base["scale"] if base else 1), .001, 1000)
    if factor != 1:
        parts = [replace(p, x=p.x*factor, y=p.y*factor, z=p.z*factor,
                         w=p.w*factor, d=p.d*factor, h=p.h*factor) for p in parts]
    _check(parts, spec, instruction, kind)
    _requirements(instruction, kind, spec, parts, factor)
    if base and re.search(r"\bonly\b|だけ|のみ", instruction, re.I) and re.search(
            r"red|blue|green|black|white|yellow|purple|brown|colou?r|色|赤|青|黒|白", instruction, re.I):
        if kind in FITTED:
            before = base["spec"]
            changed = [k for k in change if k != "style" and spec[k] != before.get(k)]
            if scale != 1 or len(changed) > 1 or any(not k.endswith("_color") for k in changed):
                raise ValueError("Change the requested color only. Keep all other settings.")
        elif scale != 1 or change.keys() - {"colors"}:
            raise ValueError("Change colors only.")
    plan: dict = dict(version=1, kind=kind, spec=spec, scale=factor, request=instruction)
    return plan, parts


def object_file(mode, plan):
    """Save only the resolved plan. No history, model paths or previous prompts."""
    return compact(dict(version=1, mode=mode, kind=plan["kind"], spec=plan["spec"], scale=plan["scale"]))


def read_object(text):
    """Rebuild saved millimeters without running concept fitting or new-request rules."""
    try:
        data = json.loads(text)
        if not isinstance(data, dict) or set(data) != {"version", "mode", "kind", "spec", "scale"}:
            raise ValueError("Choose an editable Object Lab JSON file.")
        mode, kind, spec = data["mode"], data["kind"], data["spec"]
        if (type(data["version"]) is not int or data["version"] != 1 or mode not in ("Design", "Freeform")
                or kind not in ("assembly", "car", "house") or mode == "Freeform" and kind != "assembly"
                or not isinstance(spec, dict) or not FITTED.get(kind, {}).keys() <= spec.keys()):
            raise ValueError("Unsupported object version or incomplete design.")
        number(data["scale"], .001, 1000)
        if kind == "assembly":
            _assembly(spec)
        plan, parts = design("", "{}", data)
        plan["request"] = "Imported object"
        return mode, plan, parts
    except (KeyError, IndexError, TypeError, AttributeError, RecursionError, OverflowError):
        raise ValueError("Invalid object file.") from None


def describe(plan):
    s, kind = plan["spec"], plan["kind"]
    title = s.get("object", kind).replace("_", " ").title()
    lines = [title, "Your request", plan["request"]]
    if s.get("outline") or s.get("style"):
        lines.extend(["", "AI concept", s.get("outline") or s.get("style")])
    lines.extend(["", f"Base dimensions   /   mm     Scale × {plan['scale']:g}"])
    if kind == "assembly":
        lines.extend(["Unspecified details estimated by AI.", ""])
        for name, shape, parent, place, w, d, h, color, *extra in s["parts"]:
            lines.extend([f"{name}  ·  {shape}  ·  {color}", f"{place}  {parent}    {w:g} × {d:g} × {h:g}"])
        for key, color in s.get("copy_colors", {}).items():
            lines.append(f"{key}  ·  {color}")
    else:
        defaults = {**CAR, **CAR_OPTIONS} if kind == "car" else HOUSE
        lines.extend(f"{key.replace('_',' ')}   {s.get(key, value)}" +
                     ("  (default)" if s.get(key, value) == value and value != "default" else "")
                     for key, value in defaults.items())
        lines.extend(["", "Openings → front wall   /   roof → walls" if kind == "house" else
                      "Cabin → body top   /   wheels → two mirrored axle pairs" if s.get("roof", True) else
                      "Open cockpit   /   two seats and a windshield"])
    return "\n".join(lines)
