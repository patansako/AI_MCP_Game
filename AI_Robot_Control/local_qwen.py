"""Local model startup and a bounded tool loop; never accesses Tk widgets."""

import asyncio
from contextlib import suppress
import json
from pathlib import Path
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request

from mcp_server import command_source

API = "http://127.0.0.1:8081"
MODEL_FILE = "Qwen3.5-4B-Q4_K_M.gguf"
BASE = Path(__file__).resolve().parent
SERVER = BASE / "runtime/llama-server.exe"
WEIGHTS = BASE.parent / "models/Qwen3.5-4B" / MODEL_FILE
LOG = BASE / "llama-server.log"


def predict(model, messages, tools):
    request = urllib.request.Request(API + "/v1/chat/completions",
        json.dumps({"model": model, "messages": messages, "tools": tools,
                    "tool_choice": "auto", "parallel_tool_calls": False,
                    "temperature": 0, "max_tokens": 768, "stream": False}).encode(),
        {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        detail = error.read(2048).decode("utf-8", errors="replace")
        raise RuntimeError(f"llama.cpp returned HTTP {error.code}: {detail}") from error


class QwenAgent:
    def __init__(self, server, emit):
        self.server, self.emit = server, emit
        self.cancelled = threading.Event()
        self.model = None
        self.process = None
        self.process_lock = threading.Lock()

    def start(self):
        if not SERVER.is_file():
            raise RuntimeError(f"Missing llama-server: {SERVER}. Manual controls still work.")
        if not WEIGHTS.is_file():
            raise RuntimeError(f"Missing Qwen model: {WEIGHTS}.")
        self.emit("status", "Loading Qwen with llama.cpp...")
        with self.process_lock:
            if self.cancelled.is_set():
                raise RuntimeError("Qwen startup stopped.")
            if self.process is None or self.process.poll() is not None:
                try:
                    connection = socket.create_connection(("127.0.0.1", 8081), timeout=.5)
                except OSError:
                    pass
                else:
                    connection.close()
                    raise RuntimeError("Port 8081 is already in use. Close the other server before starting the game.")
                with LOG.open("ab") as output:
                    self.process = subprocess.Popen([str(SERVER), "--model", str(WEIGHTS),
                        "--alias", "qwen35-game", "--host", "127.0.0.1", "--port", "8081",
                        "--ctx-size", "4096", "--parallel", "1", "--n-gpu-layers", "99",
                        "--flash-attn", "off",  # Auto stalled inference on this GTX 1660.
                        "--cache-ram", "256", "--ctx-checkpoints", "4",
                        "--jinja", "--reasoning", "off", "--no-webui",
                        "--cors-origins", "localhost", "--no-agent"],
                        cwd=SERVER.parent, stdout=output, stderr=subprocess.STDOUT,
                        creationflags=subprocess.CREATE_NO_WINDOW)
            process = self.process
        deadline = time.monotonic() + 180
        try:
            while not self.cancelled.is_set():
                if process.poll() is not None:
                    raise RuntimeError(f"llama-server exit code {process.returncode}; see {LOG}.")
                try:
                    with urllib.request.urlopen(API + "/health", timeout=2) as response:
                        ready = json.load(response).get("status") == "ok"
                    if ready:
                        break
                except (OSError, ValueError):
                    pass
                if time.monotonic() >= deadline:
                    raise RuntimeError(f"Qwen startup exceeded 180 seconds; see {LOG}.")
                self.cancelled.wait(.25)
            if self.cancelled.is_set():
                raise RuntimeError("Qwen startup stopped.")
            self.model = "qwen35-game"
        except Exception:
            self._stop_process()
            raise
        if not self.cancelled.is_set():
            self.emit("ready", "Qwen3.5-4B 4-bit ready (llama.cpp)")

    def close(self):
        self.cancelled.set()
        self._stop_process()

    def _stop_process(self):
        with self.process_lock:
            if self.process is not None:
                if self.process.poll() is None:
                    self.process.terminate()
                    try:
                        self.process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        self.process.kill()
                        self.process.wait(timeout=3)
                self.process = None

    async def run(self, prompt):
        if self.cancelled.is_set():
            return
        available = {tool.name: tool for tool in await self.server.list_tools()}
        tools = [{"type": "function", "function": {"name": tool.name,
                  "description": tool.description, "parameters": tool.input_schema}}
                 for tool in available.values()]
        messages = [{"role": "system", "content": self.server.instructions +
                     "\nYou are the local Qwen controller. Call one tool per turn. "
                     "Keep answers brief. Do not change the board for an unrelated request. /no_think"},
                    {"role": "user", "content": prompt}]
        for _ in range(16):
            response = await asyncio.to_thread(predict, self.model, messages, tools)
            if self.cancelled.is_set():
                return
            choice = response["choices"][0]
            message = choice["message"]
            calls = message.get("tool_calls") or []
            if not calls:
                if choice.get("finish_reason") != "stop":
                    raise RuntimeError("Qwen reached its response limit. Read the current board before retrying.")
                self.emit("answer", message.get("content") or "No answer returned.")
                return
            if len(calls) != 1:
                raise ValueError("Qwen requested multiple tools at once; command stopped. Try a shorter request.")
            call = calls[0]
            name = call["function"]["name"]
            if name not in available:
                raise ValueError(f"Qwen requested an unavailable tool: {name}")
            arguments = json.loads(call["function"]["arguments"])
            if not isinstance(arguments, dict):
                raise ValueError("Qwen tool arguments must be a JSON object.")
            messages.append({key: message[key] for key in
                             ("role", "content", "tool_calls", "reasoning_content") if key in message})
            self.emit("tool", f"{name}({json.dumps(arguments)})")
            token = command_source.set("QWEN")
            try:
                task = asyncio.create_task(self.server.call_tool(name, arguments))
            finally:
                command_source.reset(token)
            try:
                while not task.done():
                    if self.cancelled.is_set():
                        task.cancel()
                        with suppress(asyncio.CancelledError):
                            await task
                        return
                    await asyncio.sleep(.025)
                result = task.result()
            finally:
                if not task.done():
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
            if self.cancelled.is_set():
                return
            payload = dict(result.structured_content or {})
            if payload.get("game_over"):
                self.emit("answer", "Game over: " + payload.get("failure_reason", "Collision.") +
                          " Reset or load a mission to play again.")
                return
            # The full trail grows indefinitely and is unnecessary for board planning.
            payload.pop("trail", None)
            if result.is_error and not payload:
                payload = {"success": False, "message": "Tool rejected arguments; use the declared schema."}
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": json.dumps(payload)})
        raise RuntimeError("Qwen reached the 16-turn limit. Inspect the current board before continuing.")
