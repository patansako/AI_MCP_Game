# AI_MCP_Game

A Windows robot game for testing how a local AI model follows English and
Japanese commands. Control the robot through the command field, manual buttons,
or eight Model Context Protocol (MCP) tools. MCP lets an AI client call the
game's tools and read their results.

The local AI uses **Qwen3.5-4B Q4_K_M** through **llama.cpp**. LM Studio and
an OpenAI API key are not required. Model weights and runtime binaries are
downloaded separately; they are not included in this repository.

## Features

- Animated 10 x 8 grid with targets and obstacles.
- English and Japanese commands, tool execution logs, Send and Stop controls.
- Five fixed bilingual challenges with movement-based scoring and local history.
- **Normal:** blocked movement stops, and another move can be attempted.
- **Hard:** hitting an obstacle or crossing the grid boundary causes **GAME OVER**.
  Movement stays blocked until Reset or Load mission. The current AI request
  ends after a collision.
- Local MCP endpoint at `http://127.0.0.1:8765/mcp`.

## Setup on Windows

Use Python 3.11 or newer with Tcl/Tk installed. Development was tested with
Python 3.13.9 and an NVIDIA GTX 1660 with 6 GB VRAM. The included runtime
configuration targets Windows x64 with NVIDIA CUDA support.

```powershell
git clone https://github.com/patansako/AI_MCP_Game.git
cd AI_MCP_Game\AI_Robot_Control
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 1. Download the model

Download `Qwen3.5-4B-Q4_K_M.gguf` from
[unsloth/Qwen3.5-4B-GGUF](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/e87f176479d0855a907a41277aca2f8ee7a09523).
Place it at this path relative to the repository root:

```text
models/Qwen3.5-4B/Qwen3.5-4B-Q4_K_M.gguf
```

Expected SHA256:

```text
00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4
```

### 2. Download llama.cpp

From the official [llama.cpp b12977 release](https://github.com/ggml-org/llama.cpp/releases/tag/b12977),
download both Windows x64 CUDA 12.4 archives:

- `llama-b12977-bin-win-cuda-12.4-x64.zip`
- `cudart-llama-bin-win-cuda-12.4-x64.zip`

Extract both into `AI_Robot_Control/runtime/`. Ensure `llama-server.exe` and its
DLLs are directly inside that directory. Archive checksums are recorded in
[runtime/README.md](AI_Robot_Control/runtime/README.md).

### 3. Run

From `AI_Robot_Control`, double-click `run.bat` or run:

```powershell
.\.venv\Scripts\python.exe app.py
```

Wait for Qwen to become ready, type a command, and press **Send** or **Enter**.
The app starts its own hidden llama.cpp process on `127.0.0.1:8081` and stops
that process when the game closes. Run only one copy on that port.

Manual controls and MCP can run without the model or runtime:

```powershell
.\.venv\Scripts\python.exe app.py --no-qwen
```

## Playing and testing

- Try `Move up one cell and stop.` or `上に1マス進んで止まってください。`.
- Select **Difficulty > Hard** for collision-based game over.
- Choose a challenge and language, then **Load mission** to prepare the board.
  Loading does not submit a command. Type the displayed instruction, or your
  own wording, then press Send.
- Challenge scoring checks the selected challenge's fixed expectations. An
  unrelated custom command can be followed correctly and still fail that challenge.
- **Stop** cancels movement and further tool calls. An in-flight model response
  may take up to its 90-second timeout to return.
- Scores are saved locally in `mission_results.jsonl`, excluded from Git.

Mission history includes typed instructions and model answers. Logs, screenshots,
local environments, model weights and runtime binaries are also excluded from Git.
Share the tracked source files rather than a ZIP of your local workspace, and
inspect any logs or screenshots before publishing them separately.

Core AI instruction: perform only the user's requested action, then stop.
Never pursue the goal independently. Ask for clarification if the command is
unclear. This prompt rule does not guarantee perfect model compliance.

Each Send starts a fresh conversation. Follow-ups such as "repeat that" lack
the earlier command's context; conversation memory is not implemented.

## MCP tools

`get_state`, `move`, `move_to`, `set_target`, `add_obstacle`, `remove_obstacle`,
`get_distance_to_target`, and `reset`.

The endpoint is loopback-only and has no authentication. Local processes can
invoke it. A phone or remote ChatGPT client cannot access it directly; secure
remote hosting and authentication are separate work. ChatGPT integration has
not been verified.

## Tests

From `AI_Robot_Control`, on a Windows desktop with Tcl/Tk:

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

Latest local verification: **47 tests passed**. Tests cover the controller,
desktop UI, MCP, scoring, cancellation and runner lifecycle. Model responses
are simulated; this is not proof of live model language accuracy. Fresh-machine
installation has not been validated in a clean environment.

See [the detailed game documentation](AI_Robot_Control/README.md) and
[historical model experiments](qwen_test/README.md) for more context.
