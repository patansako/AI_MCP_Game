"""Custom house designs. The model chooses parameters, the game fits the parts."""

import json

from objects3d import Part


DEFAULTS = dict(width=8000, depth=6000, wall_height=3000, roof_rise=1900,
                windows=2, window_width=1300, window_height=1300, sill=850,
                door=True, door_width=900, door_height=2100, chimney=False)


def house_prompt(instruction, base=None):
    design = json.dumps(base or DEFAULTS, separators=(",", ":"))
    return ("Design a single-storey house. Return ONLY a JSON object of changed fields in mm. "
            "Use only the keys below. windows is the TOTAL front window count (0-8). "
            "door and chimney are booleans. roof_rise is height above walls (0 for flat). "
            "Keep unspecified values. If nothing changes return the current design. "
            'For unsupported requests return {"error":"brief reason"}.\n'
            f"Current design: {design}\nRequest: {instruction.strip()}")


def read_design(answer, base=None):
    if not isinstance(answer, str) or len(answer) > 16000:
        raise ValueError("Expected a short JSON house design.")
    try:
        change = json.loads(answer.strip().removeprefix("```json").removesuffix("```"))
    except (ValueError, RecursionError) as error:
        raise ValueError("Expected a JSON house design. See Reply.") from error
    if isinstance(change, dict) and isinstance(change.get("error"), str):
        raise ValueError("AI could not apply this design. " + change["error"][:150])
    if not isinstance(change, dict) or not change or change.keys() - DEFAULTS.keys():
        raise ValueError("Use only the fields shown in the house design prompt.")
    plan = {**DEFAULTS, **(base or {}), **change}
    for key, value in plan.items():
        if key not in DEFAULTS or type(value) is not type(DEFAULTS[key]):
            raise ValueError(f"Check {key}. Use whole millimeters, whole counts and true/false switches.")
        if type(value) is int and not 0 <= value <= 40000:
            raise ValueError(f"Invalid house measurement or count for {key}.")
    return plan


def build_house(plan):
    w, d, h, rise = (plan[k] for k in ("width", "depth", "wall_height", "roof_rise"))
    count, ww, wh, sill = (plan[k] for k in ("windows", "window_width", "window_height", "sill"))
    dw, dh = plan["door_width"], plan["door_height"]
    if min(w, d) < 2500 or h < 2200 or rise > w or count > 8:
        raise ValueError("Use a footprint at least 2500 × 2500 mm, walls ≥2200 mm, roof rise ≤ width and 0–8 windows.")
    if count and (min(ww, wh, sill) < 300 or sill+wh > h-150):
        raise ValueError("Windows need at least 300 mm width, height and sill height, and 150 mm above.")
    if plan["door"] and (dw < 500 or not 1500 <= dh <= h-150):
        raise ValueError("The door needs at least 500 × 1500 mm and 150 mm above it.")
    openings = [("window", ww, sill, wh)] * count
    if plan["door"]:
        openings.insert(count//2, ("door", dw, 0, dh))
    gap = (w-sum(o[1] for o in openings))/(len(openings)+1)
    if gap < 250:
        raise ValueError("Openings need 250 mm of wall between them. Widen the house or use smaller windows.")

    parts = []
    front = -d/2

    def add(name, x, y, z, width, depth, height, shape="box"):
        parts.append(Part(name, shape, x, y, z, width, depth, height))

    # Build a hollow shell and leave actual gaps in the front wall for the joinery.
    for sign in (-1, 1):
        add("side_wall", sign*(w/2-80), 0, 0, 160, d-320, h)
        add("plinth", sign*(w/2+15), 0, 0, 30, d, 230)
        add("trim", sign*(w/2+15), 0, h-160, 30, d, 160)
        for end in (-1, 1):
            add("trim", sign*(w/2+15), end*(d/2-70), 230, 30, 140, h-390)
        for z in range(480, h-180, 250):
            add("siding", sign*(w/2+10), 0, z, 20, d-280, 25)
    add("back_wall", 0, d/2-80, 0, w, 160, h)
    add("floor", 0, 0, 0, w-320, d-320, 80)
    add("trim", 0, front-20, h-140, w, 40, 140)
    left = -w/2
    for name, width, bottom, height in openings:
        # Keep the centre exact when repeated fractional gaps flank the door.
        x = 0 if name == "door" and count % 2 == 0 else left + gap + width/2
        top = bottom + height
        add("front_wall", left+gap/2, front+80, 0, gap, 160, h)
        add("plinth", left+gap/2, front-15, 0, gap, 30, 230)
        add("front_wall", x, front+80, top, width, 160, h-top)
        for sign in (-1, 1):
            add("frame", x+sign*(width/2-30), front+20, bottom, 100, 160, height)
        add("frame", x, front+20, top-65, width+100, 160, 100)
        add(name, x, front+80, bottom, width-140, 45, height-60)
        if name == "window":
            add("front_wall", x, front+80, 0, width, 160, bottom)
            add("plinth", x, front-15, 0, width, 30, 230)
            add("sill", x, front-30, bottom-60, width+200, 260, 100)
            add("trim", x, front+30, bottom, 55, 65, height-65)
            add("trim", x, front+30, bottom+height*.6, width-160, 65, 45)
        else:
            add("step", x, front-240, 0, width+450, 480, 100)
            for z, size in ((.12, .3), (.52, .36)):
                add("panel", x, front+35, dh*z, width-320, 50, dh*size)
            add("handle", x+width/2-135, front-5, dh*.46, 85, 145, 85, "ellipsoid")
        left += gap+width
    add("front_wall", left+gap/2, front+80, 0, gap, 160, h)
    add("plinth", left+gap/2, front-15, 0, gap, 30, 230)

    if rise:
        add("gable_wall", 0, 0, h, w, d, rise, "gable")
        if rise >= 1000:
            radius = min(280, rise*.18, w*.08)
            add("vent_trim", 0, front-30, h+rise*.38-radius, radius*2, 60, radius*2, "cylinder_y")
            add("vent", 0, front-75, h+rise*.38-radius*.74, radius*1.48, 30, radius*1.48, "cylinder_y")
            for i in (-1, 0, 1):
                add("louver", 0, front-95, h+rise*.38+radius*.35*i, radius*1.35, 20, 30)
        # Extend both slopes past the walls while keeping their undersides on the gable.
        eave = min(300, w/12)
        drop = eave*rise/(w/2)
        for side, sign in (("left", -1), ("right", 1)):
            span = w/2 + eave
            add("roof_"+side, sign*span/2, 0, h-drop, span, d+500, rise+drop+130, "slope_"+side)
            # Standing seams follow the pitch of each roof plane.
            divisions = min(32, round((d+500)/550))
            for i in range(1, divisions):
                y = (d+500)*(i/divisions-.5)
                add("seam", sign*span/2, y, h-drop+32, span, 38, rise+drop+130, "slope_"+side)
        add("ridge", 0, 0, h+rise+75, 170, d+540, 120, "cylinder_y")
    else:
        add("roof", 0, 0, h, w+450, d+450, 200)
    if plan["chimney"]:
        add("chimney", w/4, d/5, h, 540, 600, rise+700)
        add("cap", w/4, d/5, h+rise+700, 670, 730, 130)
    return parts
