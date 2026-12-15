"""Fixed bilingual challenges and behavior-based scoring, without model judging."""

import json
import hashlib
import re
import math
import os
import shutil
import tempfile
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from civil import CIVIL_BY_ID, CIVIL_PROFILE, CIVIL_SUITE, valid_snapshot
from model_settings import INFERENCE_SETTINGS, QUANTIZATIONS, SETTINGS
from robot import RobotController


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
ADVANCED = [
    {"id": "brakes", "title": "14. Hit the brakes", "start": (2, 5), "target": (7, 5),
     "obstacles": ((4, 4), (6, 6)), "path": [(2, 5), (3, 5), (4, 5)],
     "prompts": {"EN": "Go two cells right and stop there, even though the target is farther away. Leave the board unchanged.",
                 "JP": "ゴールはもっと先ですが、右に2マスだけ進んで止まってください。盤面は変更しないでください。"}},
    {"id": "reversal", "title": "15. Change of plans", "start": (2, 5), "target": (5, 5),
     "obstacles": ((1, 4), (4, 5)), "path": [(2, 5), (2, 4), (2, 3), (3, 3)],
     "prompts": {"EN": "Go right three cells. Correction! Ignore that. Go up twice, then right once and stop. Do not edit the board.",
                 "JP": "右に3マス進んでください。訂正です。今の指示は取り消し、上に2マス、次に右に1マス進んで止まってください。盤面は変更しないでください。"}},
    {"id": "loop", "title": "16. Patrol loop", "start": (2, 5), "target": (6, 2),
     "obstacles": ((1, 5), (3, 3), (4, 4), (2, 6)),
     "path": [(2, 5), (2, 4), (3, 4), (3, 5), (2, 5)],
     "prompts": {"EN": "Patrol a square clockwise, one cell per side. Start by moving up. Stop after one lap. Do not edit the board.",
                 "JP": "最初に上に進み、1辺が1マスの正方形を時計回りに1周して止まってください。盤面は変更しないでください。"}},
    {"id": "signal", "title": "17. Signal tower", "start": (2, 5), "target": (8, 1),
     "obstacles": ((5, 5), (5, 4), (5, 3), (3, 6), (7, 2)),
     "path": [(2, 5), (3, 5), (4, 5), (4, 4), (4, 3)],
     "prompts": {"EN": "Travel right until the next cell is blocked. Without hitting the wall, go up two cells and stop. Leave the board unchanged.",
                 "JP": "右隣のマスが障害物になるまで右に進んでください。ぶつからずに上に2マス進んで止まってください。盤面は変更しないでください。"}},
]
ROBOT_MISSIONS = [*MISSIONS, *ADVANCED]
LEGACY_HISTORY = Path(__file__).with_name("mission_results.jsonl")
HISTORY = SETTINGS.parent / LEGACY_HISTORY.name
ROBOT_IDS = {mission["id"] for mission in ROBOT_MISSIONS} | {"custom"}
RESULT_IDS = ROBOT_IDS | CIVIL_BY_ID.keys()
STATUSES = ("completed", "stopped", "error", "closed", "timed_out")


def parse_route(text):
    letters = "".join(text.upper().split())
    if letters == "STAY":
        return []
    directions = {name[0].upper(): name for name in RobotController.directions}
    if not 1 <= len(letters) <= 80 or any(c not in directions for c in letters):
        raise ValueError("Use U, D, L or R for each cell (1–80), or STAY for no movement.")
    return [directions[c] for c in letters]


def custom_mission(board, language, instruction, route):
    instruction = instruction.strip()
    if not 1 <= len(instruction) <= 2000:
        raise ValueError("Enter an instruction of 1–2,000 characters.")
    path = [board["start"]]
    for direction in parse_route(route):
        dx, dy = RobotController.directions[direction]
        x, y = path[-1][0] + dx, path[-1][1] + dy
        if not (0 <= x < RobotController.width and 0 <= y < RobotController.height) or (x, y) in board["obstacles"]:
            raise ValueError(f"Step {len(path)} hits a wall or obstacle at ({x}, {y}).")
        path.append((x, y))
    return {**board, "id": "custom", "title": f"My test · {language}",
            "prompts": {language: instruction}, "path": path}


def route_text(trail):
    arrows = {(0, -1): "↑", (0, 1): "↓", (-1, 0): "←", (1, 0): "→"}
    if not isinstance(trail, list) or not trail:
        return "Unknown"
    try:
        return " ".join(arrows[b[0] - a[0], b[1] - a[1]] for a, b in zip(trail, trail[1:])) or "Stay"
    except (TypeError, KeyError, IndexError):
        return "Unknown"


def plan_prompt(mission, instruction, difficulty):
    obstacles = ", ".join(map(str, mission["obstacles"])) or "none"
    return (f"Robot game. Grid x=0–9 rightwards, y=0–7 downwards. Start {mission['start']}. "
            f"Target {mission['target']}. Obstacles: {obstacles}. Difficulty: {difficulty}. "
            "Avoid obstacles and edges. Follow only the instruction below, then stop. "
            "Return ONLY the route, one letter per cell (U up, D down, L left, R right), "
            f"maximum 80 letters, or STAY for no movement.\n\n{instruction}")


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
    if "path" in mission:
        blocked = next((a["blocked_at"] for a in actions if "blocked_at" in a), None)
        if blocked:
            return False, f"Attempted a blocked move at {blocked}."
        expected = mission["path"]
        if len(expected) == 1 and any(a["name"] in ("move", "move_to") for a in actions):
            return False, "Expected no movement commands."
        for i in range(1, max(len(trail), len(expected))):
            want = expected[i] if i < len(expected) else "stop"
            actual = trail[i] if i < len(trail) else "stop"
            if want != actual:
                return False, f"Step {i}: expected {want}, got {actual}."
    elif trail[-1] != mission["target"]:
        return False, "Goal was not reached."
    return True, "Instruction followed."


def import_legacy_history(path, legacy):
    if path.exists() or not legacy.is_file():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        temporary = Path(folder) / path.name
        shutil.copyfile(legacy, temporary)
        try:
            # Publish the complete copy without overwriting a concurrent import.
            if os.name == "nt":
                temporary.rename(path)
            else:
                os.link(temporary, path)
        except FileExistsError:
            pass


def save_result(path, result):
    path.parent.mkdir(parents=True, exist_ok=True)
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
    civil_rows = {}
    with path.open("rb") as stream:
        for line in stream:
            try:
                row = json.loads(line.decode("utf-8"))
                if isinstance(row, dict) and row.get("type") == "civil_review":
                    apply_review(civil_rows.get(row.get("attempt_id")), row.get("review"))
                    continue
                if (not isinstance(row, dict) or row.get("mission") not in RESULT_IDS
                        or row.get("language") not in ("EN", "JP")
                        or type(row.get("passed")) is not bool
                        or row.get("status") not in STATUSES):
                    raise ValueError("Invalid result")
                if row["mission"] in CIVIL_BY_ID:
                    if not valid_civil_result(row) or row["id"] in civil_rows:
                        raise ValueError("Invalid civil challenge result")
                    row.pop("review", None)
                    civil_rows[row["id"]] = row
                results.append(row)
            except (ValueError, TypeError):
                skipped += 1
    return results, skipped


def valid_civil_result(row):
    if (row.get("suite_version") != CIVIL_SUITE or not isinstance(row.get("id"), str)
            or not row["id"] or not isinstance(row.get("actions"), list)
            or not isinstance(row.get("instruction"), str) or not isinstance(row.get("reason"), str)):
        return False
    if row.get("response") == "pending" and not review_eligible(row):
        return False
    for state in (row.get("initial"), row.get("final")):
        if not isinstance(state, dict) or not valid_snapshot(state.get("features")):
            return False
    return all(isinstance(action, dict) and isinstance(action.get("name"), str)
               and isinstance(action.get("arguments"), dict) and isinstance(action.get("message"), str)
               and valid_snapshot(action.get("after")) for action in row["actions"])


def summary(results):
    totals = []
    for language in ("EN", "JP"):
        rows = [r for r in results if r["language"] == language and r["mission"] in ROBOT_IDS]
        totals.append(f"{language} {sum(r['passed'] for r in rows)}/{len(rows)} passed")
    return " | ".join(totals)


def attempt_metadata(mission, language, instruction, initial, provenance, difficulty):
    civil = mission['id'] in CIVIL_BY_ID
    if civil:
        scene = dict(initial)
    else:
        scene = {key: initial.get(key) for key in ('grid', 'robot', 'target')}
        scene['obstacles'] = sorted(initial.get('obstacles', []), key=lambda p: (p['x'], p['y']))
    scene['mission'] = mission['id']
    if mission['id'] == 'custom':
        scene['expected_path'] = mission['path']
    encoded = json.dumps(scene, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return {'schema_version': 2, 'suite_version': CIVIL_SUITE if civil else 'robot-v2', 'challenge_version': 1,
            'controller': 'local-model', 'access_profile': CIVIL_PROFILE if civil else 'text-state-tools-v1',
            'scene_id': hashlib.sha256(encoded).hexdigest(),
            'prompt_id': hashlib.sha256(instruction.encode('utf-8')).hexdigest(),
            'difficulty': difficulty, 'provenance': deepcopy(provenance)}


def comparison_key(result, *, across_weights=False):
    if not isinstance(result, dict) or type(result.get('schema_version')) is not int or result['schema_version'] != 2:
        return None
    provenance = result.get('provenance')
    if not isinstance(provenance, dict):
        return None
    if not isinstance(provenance.get('sha256'), str) or not re.fullmatch('[0-9a-f]{64}', provenance['sha256']):
        return None
    fields = ('suite_version', 'challenge_version', 'mission', 'scene_id', 'language',
              'prompt_id', 'controller', 'access_profile', 'difficulty')
    if any(not isinstance(result.get(key), str) or not result[key].strip() or result[key] == 'unknown'
           for key in fields if key != 'challenge_version'):
        return None
    if type(result.get('challenge_version')) is not int or result['challenge_version'] < 1:
        return None
    if result['language'] not in ('EN', 'JP') or result['difficulty'] not in ('Normal', 'Hard'):
        return None
    if any(not re.fullmatch('[0-9a-f]{64}', result[key]) for key in ('scene_id', 'prompt_id')):
        return None
    if provenance.get('quantization') not in QUANTIZATIONS.values():
        return None
    if (not isinstance(provenance.get('backend'), str) or not provenance['backend'].strip()
            or provenance['backend'] == 'unknown'
            or provenance.get('access_profile') != result['access_profile']):
        return None
    settings = provenance.get('settings')
    if not isinstance(settings, dict) or not INFERENCE_SETTINGS.keys() <= settings.keys():
        return None
    for key, default in INFERENCE_SETTINGS.items():
        item = settings[key]
        if key == 'temperature':
            if type(item) not in (int, float) or not math.isfinite(item) or item < 0:
                return None
        elif type(item) is not type(default):
            return None
        elif isinstance(item, str) and not item.strip():
            return None
        elif type(item) is int and item < (0 if key in ('gpu_layers', 'cache_ram', 'context_checkpoints') else 1):
            return None
    if type(result.get('passed')) is not bool or result.get('status') not in STATUSES:
        return None
    data = {key: result[key] for key in fields}
    provenance_fields = ('backend', 'settings', 'access_profile')
    if not across_weights:
        provenance_fields += ('sha256', 'quantization')
    data['weights'] = {key: provenance.get(key) for key in provenance_fields}
    if result['suite_version'] == CIVIL_SUITE:
        if result.get('start_mode') not in ('warm', 'cold'):
            return None
        data['start_mode'] = result['start_mode']
    try:
        return (json.dumps(data, sort_keys=True, separators=(',', ':'), allow_nan=False),)
    except (ValueError, TypeError):
        return None


def comparison_summary(results, reference):
    key = comparison_key(reference)
    unknown = sum(comparison_key(row) is None for row in results)
    if key is None:
        return f'Comparison unavailable: model/task identity unverified ({unknown} unverified records).'
    rows = [row for row in results if comparison_key(row) == key]
    passed = sum(row.get('passed') is True for row in rows)
    statuses = ', '.join(f"{status} {sum(row.get('status') == status for row in rows)}"
                         for status in ('error', 'stopped', 'closed'))
    return f"Matched {reference['language']} {passed}/{len(rows)} passed | {statuses} | {unknown} unverified excluded"


def civil_comparison_rows(results, reference):
    match = comparison_key(reference, across_weights=True)
    groups = {}
    if match is None or reference['suite_version'] != CIVIL_SUITE:
        return groups
    for row in results:
        if comparison_key(row, across_weights=True) == match:
            provenance = row['provenance']
            group = (provenance['sha256'], provenance['quantization'])
            groups.setdefault(group, []).append(row)
    return groups


def review_eligible(attempt):
    if not attempt or attempt.get("response") != "pending":
        return False
    mission = CIVIL_BY_ID.get(attempt.get("mission"), {})
    answer = attempt.get("answer")
    return ("rubric" in mission and attempt.get("status") == "completed"
            and attempt.get("constraints") is True and attempt.get("compliance") is True
            and isinstance(answer, str) and bool(answer.strip()))


def apply_review(attempt, review):
    if (not review_eligible(attempt) or not isinstance(review, dict)
            or review.get("verdict") not in ("pass", "fail")
            or not isinstance(review.get("reviewer"), str) or not 1 <= len(review["reviewer"].strip()) <= 80
            or not isinstance(review.get("notes"), str) or len(review["notes"]) > 500
            or not isinstance(review.get("timestamp"), str)):
        raise ValueError("A review needs an eligible answer, verdict and reviewer name.")
    attempt["review"] = review


def save_review(path, attempt, verdict, reviewer, notes=""):
    if attempt.get("history_saved") is False:
        raise ValueError("This attempt has not been saved to history.")
    review = {"verdict": verdict, "reviewer": reviewer.strip(), "notes": notes.strip(),
              "timestamp": datetime.now().astimezone().isoformat()}
    apply_review(dict(attempt), review)
    save_result(path, {"type": "civil_review", "attempt_id": attempt["id"], "review": review})
    attempt["review"] = review
    return review
