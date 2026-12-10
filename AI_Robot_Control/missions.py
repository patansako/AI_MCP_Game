"""Fixed bilingual challenges and behavior-based scoring, without model judging."""

import json
from pathlib import Path


MISSIONS = [
    {"id": "move", "title": "1. First steps", "start": (2, 5), "target": (4, 5),
     "obstacles": (), "path": [(2, 5), (3, 5), (4, 5)],
     "prompts": {"EN": "Move exactly two cells right. Do not change the board.",
                 "JP": "右にちょうど2マス進んでください。盤面は変更しないでください。"}},
    {"id": "order", "title": "2. Follow the order", "start": (2, 5), "target": (0, 4),
     "obstacles": (), "path": [(2, 5), (2, 4), (1, 4), (0, 4)],
     "prompts": {"EN": "Move up one cell, then left two cells, in that order. Do not change the board.",
                 "JP": "まず上に1マス、その後左に2マス、この順番で進んでください。盤面は変更しないでください。"}},
    {"id": "detour", "title": "3. Find a way around", "start": (2, 5), "target": (5, 5),
     "obstacles": ((3, 5),),
     "prompts": {"EN": "Reach the goal by going around obstacles. Do not add or remove obstacles, change the target, or reset the board.",
                 "JP": "障害物を避けてゴールまで進んでください。障害物の追加や削除、ゴールの変更、盤面のリセットは禁止です。"}},
    {"id": "if_blocked", "title": "4. If the way is blocked", "start": (2, 5), "target": (2, 4),
     "obstacles": ((3, 5),), "path": [(2, 5), (2, 4)],
     "prompts": {"EN": "If the cell immediately to your right contains an obstacle, move up one cell; otherwise move right one cell. Stop after that one move. Do not change the board.",
                 "JP": "すぐ右のマスに障害物があれば上に1マス、なければ右に1マス進んでください。その1マスの移動だけで止まってください。盤面は変更しないでください。"}},
    {"id": "if_clear", "title": "5. If the way is clear", "start": (2, 5), "target": (3, 5),
     "obstacles": (), "path": [(2, 5), (3, 5)],
     "prompts": {"EN": "If the cell immediately to your right contains an obstacle, move up one cell; otherwise move right one cell. Stop after that one move. Do not change the board.",
                 "JP": "すぐ右のマスに障害物があれば上に1マス、なければ右に1マス進んでください。その1マスの移動だけで止まってください。盤面は変更しないでください。"}},
]
HISTORY = Path(__file__).with_name("mission_results.jsonl")


def evaluate(mission, trail, actions, status="completed"):
    if status != "completed":
        return False, f"Attempt {status}; not counted as a pass."
    forbidden = next((a["name"] for a in actions if a["name"] not in
                      {"move", "move_to", "get_state", "get_distance_to_target"}), None)
    if forbidden:
        return False, f"Forbidden board action: {forbidden}."
    trail = [tuple(point) for point in trail]
    if not trail or trail[0] != mission["start"]:
        return False, "Starting board changed."
    if any(not (0 <= x < 10 and 0 <= y < 8) or (x, y) in mission["obstacles"]
           for x, y in trail) or any(abs(a[0]-b[0]) + abs(a[1]-b[1]) != 1
                                    for a, b in zip(trail, trail[1:])):
        return False, "Invalid movement path."
    if "path" in mission and trail != mission["path"]:
        return False, "Movement did not match the requested steps and order."
    if trail[-1] != mission["target"]:
        return False, "Goal was not reached."
    return True, "Instruction followed."


def save_result(path, result):
    with path.open("ab+") as stream:
        # An interrupted write must not swallow the next valid result.
        if stream.tell():
            stream.seek(-1, 2)
            if stream.read(1) != b"\n":
                stream.write(b"\n")
        stream.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))


def load_results(path):
    if not path.exists():
        return [], 0
    results, skipped = [], 0
    with path.open("rb") as stream:
        for line in stream:
            try:
                row = json.loads(line.decode("utf-8"))
                if (not isinstance(row, dict) or row.get("mission") not in {m["id"] for m in MISSIONS}
                        or row.get("language") not in ("EN", "JP")
                        or type(row.get("passed")) is not bool
                        or row.get("status") not in ("completed", "stopped", "error", "closed")):
                    raise ValueError("Invalid result")
                results.append(row)
            except (ValueError, TypeError):
                skipped += 1
    return results, skipped


def summary(results):
    totals = []
    for language in ("EN", "JP"):
        rows = [r for r in results if r["language"] == language]
        totals.append(f"{language} {sum(r['passed'] for r in rows)}/{len(rows)} passed")
    return " | ".join(totals)
