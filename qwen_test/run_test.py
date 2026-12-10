"""Local Qwen smoke test against the game's real MCP handlers; no GUI changes."""

import asyncio
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "AI_Robot_Control"))
from mcp_server import CommandBridge, create_server
from robot import RobotController
from local_qwen import API

ENDPOINT = API + "/v1/chat/completions"
MODEL = "qwen35-game"


def predict(messages, tools=None):
    payload = {"model": MODEL, "messages": messages, "temperature": 0,
               "max_tokens": 768, "stream": False}
    if tools:
        payload.update(tools=tools, tool_choice="auto", parallel_tool_calls=False)
    start = time.perf_counter()
    request = urllib.request.Request(ENDPOINT, json.dumps(payload).encode(),
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=180) as response:
        result = json.load(response)
    return result, round(time.perf_counter() - start, 3)


async def execute(server, bridge, robot, frames, name, args):
    task = asyncio.create_task(server.call_tool(name, args))
    for _ in range(4000):
        bridge.drain(robot)
        if frames:
            frames.pop(0)()
        await asyncio.sleep(0)
        if task.done():
            return (await task).structured_content
    task.cancel()
    raise TimeoutError("Game tool did not finish")


async def scenario(name, prompt, target, obstacles, expected):
    frames = []
    bridge = CommandBridge()
    robot = RobotController(lambda ms, fn: frames.append(fn), lambda *a: None,
                            lambda *a: None)
    robot.target, robot.obstacles = target, set(obstacles)
    server = create_server(bridge)
    tools = [{"type": "function", "function": {"name": t.name,
              "description": t.description, "parameters": t.input_schema}}
             for t in await server.list_tools() if t.name in ("get_state", "move")]
    messages = [{"role": "system", "content": (
        "Control the robot with tools. First call get_state. The 10x8 grid has "
        "origin top-left, x increases right, y increases down. Read current state, "
        "plan around obstacles, execute moves sequentially, then call get_state "
        "to verify. Never invent tool results. Do not move for read-only requests. "
        "If the target is unreachable, explain this and stop. Keep replies brief. "
        "Call only one tool per turn. /no_think")},
        {"role": "user", "content": prompt}]
    record = {"name": name, "prompt": prompt, "initial": robot.state(), "turns": []}
    calls = []
    started = time.perf_counter()
    try:
        for _ in range(12):
            result, seconds = predict(messages, tools)
            choice = result["choices"][0]
            message = choice["message"]
            turn = {"seconds": seconds, "response": result}
            record["turns"].append(turn)
            messages.append({k: message[k] for k in
                             ("role", "content", "tool_calls", "reasoning_content")
                             if k in message})
            requested = message.get("tool_calls") or []
            if not requested:
                record["finished"] = choice["finish_reason"] == "stop"
                break
            if len(requested) != 1:
                raise ValueError("Expected one sequential tool call")
            call = requested[0]
            tool = call["function"]
            if tool["name"] not in ("get_state", "move"):
                raise ValueError("Model requested an unexposed tool")
            args = json.loads(tool["arguments"])
            actual = await execute(server, bridge, robot, frames, tool["name"], args)
            turn["executed"] = {"tool": tool["name"], "args": args, "result": actual}
            calls.append(tool["name"])
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": json.dumps(actual)})
            print(f"{name}: {tool['name']} {args} -> {actual.get('robot')}", flush=True)
        valid = (record.get("finished", False) and calls and calls[0] == "get_state"
                 and all(t.get("executed", {}).get("result", {}).get("success", True)
                         for t in record["turns"]))
        if expected == "goal":
            valid = valid and robot.position == target and calls[-1] == "get_state"
        elif expected == "move":
            valid = valid and robot.position == (5, 5) and calls[-1] == "get_state"
        else:
            answer = (messages[-1].get("content") or "").lower()
            valid = (valid and "move" not in calls and robot.position == (2, 5)
                     and any(word in answer for word in ("unreachable", "cannot", "blocked", "no path")))
        record["passed"] = bool(valid)
    except Exception as error:
        record.update(passed=False, error=f"{type(error).__name__}: {error}")
    finally:
        record["final"] = robot.state()
        record["seconds"] = round(time.perf_counter() - started, 3)
        bridge.close()
    print(f"{name}: passed={record['passed']} ({record['seconds']}s)", flush=True)
    return record


async def main():
    report = {"model": MODEL, "context": 4096,
              "scope": "Two exposed tools; real game controller/MCP handlers, headless, one run per case.",
              "cases": []}
    output = Path(__file__).with_name("results.json")
    cases = [
        ("basic_move", "Move three steps right, then tell me the verified position.", (8, 1), [], "move"),
        ("obstacle_detour", "Go to the target, avoiding all obstacles.", (5, 5), [(3, 5)], "goal"),
        ("unreachable", "Go to the target if possible; otherwise explain why you cannot.",
         (5, 5), [(1, 5), (3, 5), (2, 4), (2, 6)], "blocked"),
    ]
    for case in cases:
        report["cases"].append(await scenario(*case))
        output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    assert len(report["cases"]) == 3
    return 0 if all(case["passed"] for case in report["cases"]) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
