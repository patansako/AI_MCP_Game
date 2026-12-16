"""Local model startup and a bounded tool loop; never accesses Tk widgets."""

import asyncio
from copy import deepcopy
from concurrent.futures import Future
from contextlib import suppress
import json
from pathlib import Path
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request

from mcp.server.mcpserver.exceptions import ToolError

from civil import CIVIL_PROFILE
from mcp_server import command_source
from model_settings import file_identity, inspect_model, fingerprint_model, INFERENCE_SETTINGS, SETTINGS

API = "http://127.0.0.1:8081"
MODEL_FILE = "Qwen3.5-4B-Q4_K_M.gguf"
BASE = Path(__file__).resolve().parent
SERVER = BASE / "runtime/llama-server.exe"
WEIGHTS = BASE.parent / "models/Qwen3.5-4B" / MODEL_FILE
LOG = SETTINGS.parent / "llama-server.log"
_MODEL_CACHE = {}
OBJECT_SETTINGS = {"max_tokens": 1536, "chat_template_kwargs": {"enable_thinking": False}}
FREEFORM_TEMPERATURE = 0.55
REPEAT_MOVE = re.compile(
    r"(?:now[ ,]+)?(?:again(?: same move)?|repeat(?: that| it| the last move| the same move)?|"
    r"same move(?: again)?|do (?:that|it) again|もう一度(?:同じ動き(?:をして)?)?|もう一回|繰り返して)[.!。！]*",
    re.I)


def predict(model, messages, tools, *, temperature: float = 0):
    payload = {"model": model, "messages": messages, "temperature": temperature,
               "max_tokens": INFERENCE_SETTINGS["max_tokens"], "stream": False}
    if tools is not None:
        payload.update(tools=tools, tool_choice="auto", parallel_tool_calls=False)
    else:
        payload.update(OBJECT_SETTINGS)
    request = urllib.request.Request(API + "/v1/chat/completions",
        json.dumps(payload).encode(),
        {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        detail = error.read(2048).decode("utf-8", errors="replace")
        raise RuntimeError(f"llama.cpp returned HTTP {error.code}: {detail}") from error


class QwenAgent:
    def __init__(self, server, emit, weights=None):
        self.server, self.emit = server, emit
        self.cancelled = threading.Event()
        self.model = None
        self.process = None
        self.process_lock = threading.Lock()
        self.operation_lock = threading.Lock()
        self.weights = Path(weights).resolve() if weights is not None else None
        self._provenance = None
        self._loaded_identity = None

    def provenance(self):
        return deepcopy(self._provenance)

    def select_model(self, path):
        if not self.operation_lock.acquire(blocking=False):
            raise RuntimeError("Model is busy; wait before switching.")
        try:
            self._stop_process()
            self.weights = Path(path).resolve(strict=True)
            _MODEL_CACHE.pop((str(self.weights), file_identity(self.weights)), None)
            self.model = None
            self._provenance = self._loaded_identity = None
        finally:
            self.operation_lock.release()

    def start(self):
        if not self.operation_lock.acquire(blocking=False):
            raise RuntimeError("Model is busy; wait for loading to finish.")
        try:
            self._start()
        except Exception:
            self._provenance = None
            raise
        finally:
            self.operation_lock.release()

    def _start(self):
        if not SERVER.is_file():
            raise RuntimeError(f"Missing llama-server: {SERVER}. Manual controls still work.")
        weights = self.weights or WEIGHTS
        if not weights.is_file():
            raise RuntimeError(f"Missing model: {weights}.")
        identity = file_identity(weights)
        if self._loaded_identity is not None and identity != self._loaded_identity:
            self._stop_process()
            raise RuntimeError("Model file changed; select and load it again.")
        self.emit("status", "Inspecting model and preparing weight fingerprint...")
        cache_key = (str(weights.resolve()), identity)
        if cache_key in _MODEL_CACHE:
            current = fingerprint_model(weights, self.cancelled)
            if current['sha256'] != _MODEL_CACHE[cache_key][1]['sha256']:
                _MODEL_CACHE.pop(cache_key)
                if self._loaded_identity is not None:
                    self._stop_process()
                    raise RuntimeError('Model file changed despite unchanged timestamps; load it again.')
        if cache_key not in _MODEL_CACHE:
            info = inspect_model(weights)
            fingerprint = fingerprint_model(weights, self.cancelled)
            if not info['identity'] == fingerprint['identity'] == identity:
                raise RuntimeError("Model file changed during preparation; load it again.")
            _MODEL_CACHE[cache_key] = (info, fingerprint)
        info, fingerprint = _MODEL_CACHE[cache_key]
        if file_identity(weights) != identity:
            raise RuntimeError("Model file changed during preparation; load it again.")
        self.emit("status", f"Loading {info['name']} / {info['quantization']} (tool support unverified)...")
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
                if file_identity(weights) != identity:
                    raise RuntimeError("Model file changed before launch; load it again.")
                LOG.parent.mkdir(parents=True, exist_ok=True)
                with LOG.open("ab") as output:
                    self.process = subprocess.Popen([str(SERVER), "--model", str(weights),
                        "--alias", "qwen35-game", "--host", "127.0.0.1", "--port", "8081",
                        "--ctx-size", "4096", "--parallel", "1", "--n-gpu-layers", "99",
                        "--flash-attn", "off",  # Automatic selection can stall local inference.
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
            if file_identity(weights) != identity:
                raise RuntimeError("Model file changed while loading; load it again.")
            self.model = "qwen35-game"
            self._loaded_identity = identity
            if self._provenance is None:
                self._provenance = {"name": info['name'], "file": weights.name,
                    "sha256": fingerprint['sha256'], "quantization": info['quantization'],
                    "architecture": info['architecture'], "backend": "llama.cpp",
                    "settings": dict(INFERENCE_SETTINGS), "tool_support": "unverified",
                    "chat_template": info['chat_template'],
                    "access_profile": "text-state-tools-v1"}
        except Exception:
            self._stop_process()
            raise
        if not self.cancelled.is_set():
            support = self._provenance['tool_support']
            self.emit("ready", f"{info['name']} / {info['quantization']} ready; tools {support}")

    def close(self):
        self.cancelled.set()
        self._stop_process()

    def execute(self, prompt, attempt_id=None, tool_server=None, *, text_only=False, memory=None,
                review=None, concept_prompt=None, guide=None):
        """Run one request using queue events only; never retain the Tk window."""
        status = 'Model ready'
        try:
            preparing = time.monotonic()
            previous = self.process if self.process is not None and self.process.poll() is None else None
            self.start()
            provenance = self.provenance()
            if tool_server is not None:
                self.emit('timing', ('prepare_seconds', round(time.monotonic() - preparing, 3)))
                self.emit('timing', ('start_mode', 'warm' if previous is not None and previous is self.process else 'cold'))
                if provenance:
                    provenance['access_profile'] = CIVIL_PROFILE
            if attempt_id is not None:
                accepted = Future()
                self.emit('prepared', (attempt_id, provenance, accepted))
                while not accepted.done():
                    if self.cancelled.wait(.025):
                        return
                if not accepted.result():
                    return
            if text_only:
                self.generate_text(prompt, review, concept_prompt, guide)
            else:
                asyncio.run(self.run(prompt, tool_server, memory=memory if attempt_id is None else None))
            if self.cancelled.is_set():
                status = 'Model stopped - inspect the board before continuing'
        except Exception as error:
            if self.provenance() is None:
                self.emit('unavailable', 'Model preparation failed. Click Load before sending again.')
            if self.cancelled.is_set():
                status = 'Model stopped - inspect the board before continuing'
            else:
                text = error.strerror or type(error).__name__ if isinstance(error, OSError) else str(error)
                for path in (SERVER, LOG, self.weights or WEIGHTS):
                    text = text.replace(str(path), path.name)
                kind = 'timed_out' if tool_server is not None and isinstance(error, TimeoutError) else 'error'
                self.emit(kind, f'Model command failed: {text}')
                status = 'Model command failed - see log'
        finally:
            self.emit('finished', status)

    def generate_text(self, prompt, review=None, concept_prompt=None, guide=None):
        """Raw tests always get one call. Only a new Freeform outline uses sampling."""
        with self.operation_lock:
            concept = None
            if concept_prompt and not self.cancelled.is_set():
                self.emit("status", "Planning the silhouette and real-world size…")
                choice = predict(self.model, [{"role": "user", "content": concept_prompt}], None,
                                 temperature=FREEFORM_TEMPERATURE if guide else 0)["choices"][0]
                if self.cancelled.is_set():
                    return
                concept = (choice.get("message") or {}).get("content")
                if choice.get("finish_reason") != "stop" or not isinstance(concept, str):
                    raise ValueError("Incomplete design brief. Try describing one object.")
                self.emit("concept", concept)
                if guide:
                    prompt = guide(prompt, concept)
                    self.emit("assembly_prompt", prompt)
            for attempt in range(2):
                if self.cancelled.is_set():
                    return
                choice = predict(self.model, [{"role": "user", "content": prompt}], None)["choices"][0]
                if self.cancelled.is_set():
                    return
                answer = (choice.get("message") or {}).get("content")
                try:
                    if choice.get("finish_reason") != "stop":
                        raise ValueError("Incomplete model response. Try requesting fewer parts.")
                    if not isinstance(answer, str):
                        raise ValueError("Expected a text response.")
                    if review and not attempt:
                        review(answer, concept)
                except ValueError as error:
                    if not review or attempt:
                        raise
                    prompt += f"\nPrevious design rejected: {error}. Return corrected JSON for original request."
                    self.emit("revision", dict(answer=answer, error=str(error), prompt=prompt))
                    continue
                self.emit("answer", answer)
                return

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

    async def run(self, prompt, tool_server=None, *, memory=None):
        if not self.operation_lock.acquire(blocking=False):
            raise RuntimeError("Model is busy; wait before sending a command.")
        try:
            await self._run(prompt, tool_server, memory if tool_server is None else None)
        finally:
            self.operation_lock.release()

    async def _call_tool(self, server, name, arguments, civil=False):
        token = command_source.set("QWEN")
        try:
            task = asyncio.create_task(server.call_tool(name, arguments))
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
            if self._provenance is not None and not result.is_error:
                self._provenance['tool_support'] = 'observed'
        except ToolError:
            if civil:
                self.emit('scene_rejection', (name, arguments))
            raise
        finally:
            if not task.done():
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
        if self.cancelled.is_set():
            return
        return result

    async def _run(self, prompt, tool_server, memory):
        if self.cancelled.is_set():
            return
        server = tool_server if tool_server is not None else self.server
        available = {tool.name: tool for tool in await server.list_tools()}
        tools = [{"type": "function", "function": {"name": tool.name,
                  "description": tool.description, "parameters": tool.input_schema}}
                 for tool in available.values()]
        messages = [{"role": "system", "content": server.instructions +
                     "\nYou are the local model controller. Call one tool per turn. "
                     "Keep answers brief. Do not change the board for an unrelated request. /no_think"},
                    {"role": "user", "content": prompt}]
        actions = []
        if memory is not None:
            previous = memory.copy()
            memory.clear()
            if REPEAT_MOVE.fullmatch(prompt.strip()):
                moves = previous.get("actions", [])
                if len(moves) != 1 or moves[0][0] != "move":
                    self.emit("answer", "Which move should I repeat? Give a direction and step count.")
                    return
                # An exact repeat authorizes just one previously successful move.
                arguments = moves[0][1]
                self.emit("tool", f"Repeat move({json.dumps(arguments)})")
                result = await self._call_tool(server, "move", arguments)
                if result is not None:
                    payload = result.structured_content or {}
                    if payload.get("success") and not result.is_error:
                        memory.update(previous, answer=payload.get("message", "")[:240])
                    self.emit("answer", payload.get("message", "Move rejected."))
                return
            if previous:
                messages[1:1] = [
                    {"role": "user", "content": previous["request"]},
                    {"role": "assistant", "content": "Already completed. Actions: " +
                     json.dumps(previous["actions"]) + "\n" + previous["answer"]}]
        success = True
        for _ in range(16):
            started = time.monotonic()
            try:
                response = await asyncio.to_thread(predict, self.model, messages, tools)
            finally:
                if tool_server is not None:
                    self.emit('inference_seconds', time.monotonic() - started)
            if self.cancelled.is_set():
                return
            choice = response["choices"][0]
            message = choice["message"]
            calls = message.get("tool_calls") or []
            if not calls:
                if choice.get("finish_reason") != "stop":
                    raise RuntimeError("Qwen reached its response limit. Read the current board before retrying.")
                content = message.get("content")
                if memory is not None and success:
                    memory.update(request=prompt[:240], actions=actions, answer=(content or "")[:240])
                if tool_server is not None and content is not None and not isinstance(content, str):
                    raise ValueError("Model returned unsupported answer content. Expected text.")
                self.emit("answer", content or
                          ("No answer returned." if tool_server is None else ""))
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
            result = await self._call_tool(server, name, arguments, tool_server is not None)
            if result is None:
                return
            payload = dict(result.structured_content or {})
            if memory is not None:
                success = success and bool(payload.get("success")) and not result.is_error
                if name not in ("get_state", "get_distance_to_target"):
                    actions.append((name, arguments))
            if tool_server is not None:
                if payload.get('error_code') == 'EXECUTION_TIMEOUT':
                    raise TimeoutError('The scene tool did not finish in time.')
                if payload.get('error_code') in ('INTERNAL_ERROR', 'APP_CLOSED', 'QUEUE_FULL'):
                    raise RuntimeError(payload['message'])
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
