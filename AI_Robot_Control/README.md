# AI Robot Control

Windows desktop robot simulation controlled manually, with local Qwen commands,
or through eight MCP tools. The local command field uses Qwen3.5-4B Q4_K_M with
a standalone llama.cpp runner. LM Studio is not used. No OpenAI API key or cloud model is required for local control.
The optional ChatGPT connection described below is separate from local Qwen.

## Run on this machine

The virtual environment is already created. From PowerShell:

```powershell
cd C:\Users\ROMAN\Desktop\experiment_chatgpt\AI_Robot_Control
.\.venv\Scripts\python.exe app.py
```

Or double-click `run.bat`. The game starts its own hidden `runtime/llama-server.exe`
on `127.0.0.1:8081` and loads the existing Qwen model in the background. The window
remains responsive while the model loads. Do not launch a second copy on the same port.

### Type commands into the game

1. Wait for **Qwen3.5-4B 4-bit ready** above the command field.
2. Type a request, then press **Enter** or **Send**. For example:
   - `What is the robot's position?`
   - `Move three steps right.`
   - `Go to the target, avoiding obstacles, and verify arrival.`
3. Watch the robot and execution log for actual tool calls and Qwen's answer.
4. Use **Stop** to cancel pending movement and prevent further tool calls. An
   in-flight model response may take up to its 90-second timeout to finish; Send
   becomes available when that worker ends. Already completed steps are retained.

One command runs at a time. Each request starts a fresh conversation; the current
board is available through tools, but previous conversation text is not retained.
The core AI instruction is to perform only the requested action and then stop.
The target is not an implicit task: goal navigation requires an explicit user
request. Ambiguous commands, including references to unavailable previous commands,
must trigger clarification without movement. This is a model instruction, not a
code-enforced guarantee that every generated tool call matches the user's intent.
Manual controls remain available in free play. If you change the board during a Qwen command,
its next move can fail and need replanning.

### Difficulty

Select **Normal** or **Hard** under Mission Control. Normal keeps the existing
behavior: an obstacle or boundary stops that movement, and you can try another move.
In Hard, attempting to enter an obstacle or step outside the grid causes **GAME OVER**.
For example, if the fourth cell to the right contains an obstacle, `move right 4`
moves three cells, then loses the game. The robot stays at the last safe cell.
Stopping at the edge without attempting to cross it is safe.

After game over, board changes and further movement are blocked. Read-only MCP
tools still work. Qwen's current request ends immediately after a collision;
it cannot automatically reset or continue around the obstacle within that request.
Click **Reset simulation** or **Load mission** to start again. Difficulty changes
are rejected while a command runs; switching difficulty does not revive a lost game.
Mission results record difficulty, and a collision fails the attempt even if the
robot passed through the goal before hitting something.

### English / Japanese challenges

Choose a **CHALLENGE**, select **EN** or **JP**, then click **Load mission**.
This only restores the fixed board; it does not send anything to Qwen or move the robot.
Type your instruction into **Your command**, then press **Send** or **Enter** to
start the scored attempt. You can use the displayed instruction as a reference.
Changing the challenge or language only updates the reference; click Load mission
again to prepare that selection. Manual board changes cancel the prepared attempt
and return to free play. The language pair starts from identical conditions. Five missions test
exact movement, action order, obstacle avoidance and both branches of a conditional.
Free play still accepts your own English or Japanese commands; it is not scored.

The game judges the actual movement trail and board actions, not the model's
claim. For exact instructions, extra steps or a different order fail even when
the robot ends at the goal. The detour accepts any valid route. Adding/removing
obstacles, changing the target or resetting fails a mission even if reversed.
Manual and external MCP mutations are rejected during scored attempts; reads
remain available. Stop ends the attempt before manual changes become available.

The latest verdict, reason and total elapsed seconds appear below the instruction.
EN/JP totals include every attempt: model errors, stopped and closed runs are
unsuccessful and retain their distinct status. Time includes the local model
availability check, inference and animation. Only your typed command is sent to
Qwen; neither the reference instruction, translation nor expected path is given to it.

History is saved to `mission_results.jsonl` beside `app.py`, including timestamp,
model identifier, instruction, tool actions, trail, final state and model answer.
Totals are restored on restart. Invalid rows are reported and skipped; write
failures leave the result visible and explicitly marked **history NOT saved**.
The file remains local. Other models running on the GPU can affect timing;
run one game at a time.

These five tasks are a small instruction-following test, not a general language
benchmark. Compare equivalent mission pairs and repeat attempts; cumulative
language totals can be misleading when the mission mix differs. The current
runner still selects Qwen3.5-4B; switching models is a separate change.

The portable CUDA runner is in `runtime/`; weights remain in
`../models/Qwen3.5-4B/Qwen3.5-4B-Q4_K_M.gguf`. Startup uses GPU offload,
a 4096-token context, one prediction at a time and reasoning disabled. Flash
Attention is disabled because automatic selection stalled on this GTX 1660;
prompt caching is capped at 256 MiB with four context checkpoints. No
packages or models are downloaded at startup. Missing files or API failures
appear in the game log; runner details go to `llama-server.log`. Manual/MCP
controls remain usable. Closing the game stops its commands, MCP server and
owned llama.cpp process. Send restarts that process if it exited. An occupied
8081 port is reported instead of reusing or stopping another service.

To run without starting Qwen:

```powershell
.\.venv\Scripts\python.exe app.py --no-qwen
```

Local-model tests on 2026-12-10 are recorded in `../qwen_test/README.md`. Small
models can select wrong tools or fail on longer plans; this is not a guarantee
that every natural-language command will succeed. Runtime download provenance
and checksums are recorded in `runtime/README.md`.

The server listens only at **http://127.0.0.1:8765/mcp**. For another port:

```powershell
.\.venv\Scripts\python.exe app.py --port 8767
```

## Environment and installation

Verified interpreter: Python 3.13.9 with Tcl/Tk 8.6. Python 3.11+ is required.
The official MCP SDK installed here is 2.1.1; its high-level server is named
`MCPServer`, replacing `FastMCP` in SDK v1. Observed dependencies include
Uvicorn 0.32.1 and Pydantic 2.13.4 (both installed through the existing environment).

The current virtual environment deliberately reuses installed packages, without
downloads or upgrades:

```powershell
& 'C:\Users\ROMAN\AppData\Local\Programs\Python\Python313\python.exe' -m venv --system-site-packages .venv
.\.venv\Scripts\python.exe -c "import importlib.metadata as m; print(m.version('mcp'))"
```

For a different machine, installation requires network access and your approval:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

No installation or dependency upgrade was performed for this project. Reusing
system packages is convenient for this offline experiment but does not isolate
the app from later changes to those packages.

## Controls

- Arrow buttons move one cell. Origin `(0,0)` is top-left; x increases rightward,
  y downward. Grid: 10 columns by 8 rows.
- Click a cell to add/remove an obstacle. Shift-click to set the target, or use
  the X/Y inputs and **Set target**.
- Startup and every reset generate 12 random obstacles, excluding robot and target.
  Reset restores robot `(2,5)` and target `(8,1)` and clears the trail.
  The execution log and successful-command counter are retained.
- Randomize replaces the obstacles with 12 cells excluding robot and target.
  It does not guarantee a reachable target.
- Reaching the target displays a large **GOAL!** banner. Reset or moving away clears it.
- State-changing commands return `BUSY` during movement. Reads remain available.
  Successful-command count includes read operations as well as mutations.

## Connect using the local desktop screen

The user's observed **Connect to a custom MCP** screen offers **STDIO** and
**Streamable HTTP**. With the application running on the same computer:

1. Set **Name** to `AI Robot Control`.
2. Select **Streamable HTTP**.
3. Enter `http://127.0.0.1:8765/mcp` in the URL field.
4. Leave authentication headers/environment variables empty; this server uses
   loopback access and is not an authenticated public service.
5. Save, enable the connection and check that all eight tools are discovered.
6. Start a conversation with the plugin selected. Ask for the robot's position,
   then ask it to move three steps right. Confirm the tool result and GUI agree.
7. Move the robot manually, then ask for its position again.

This desktop connection has not been verified in the user's host. A connection
in Codex is not evidence of integration with ChatGPT web. The GUI never claims
ChatGPT identity or a verified connection based merely on generic MCP traffic.

## ChatGPT web / private plugin connection

Official documentation checked on 2026-12-09:

- [Quickstart](https://developers.openai.com/plugins/quickstart)
- [MCP server guidance](https://developers.openai.com/plugins/build/mcp-server)
- [Connect and test](https://developers.openai.com/plugins/deploy/connect-chatgpt)
- [Custom MCP access](https://developers.openai.com/api/docs/guides/custom-mcp-server)
- [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
- [Desktop-only distribution](https://developers.openai.com/plugins/deploy/desktop-only)
- [SDK v2 migration](https://py.sdk.modelcontextprotocol.io/v2/migration/)
- [MCP tools specification](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)

ChatGPT web cannot reach this computer's localhost by URL alone. Prefer Secure
MCP Tunnel rather than public exposure:

1. In Platform organization tunnel settings, check availability and permissions:
   creating a tunnel needs Tunnels Read + Manage; using it needs Read + Use.
   Associate the tunnel with the intended ChatGPT workspace.
2. Download the official `tunnel-client` using Platform settings or the official
   latest-release link in the tunnel guide. This needs network access and separate
   installation approval; it has not been installed here.
3. The tunnel client requires its own restricted runtime API key. That credential
   belongs to the separate tunnel transport, not this robot app. Enter it locally
   through a secure mechanism; never paste it into chat, source files, or logs.
   If *all* API keys are prohibited, this tunnel route cannot be used.
4. Check `tunnel-client help quickstart`. Configure an HTTP profile with
   `--tunnel-id <your tunnel ID>` and
   `--mcp-server-url http://127.0.0.1:8765/mcp`, following the installed CLI's help.
   Run `tunnel-client doctor --profile <profile> --explain` and
   `tunnel-client run --profile <profile>`. Keep the app and tunnel client running.
5. In ChatGPT Plugins, choose **+ → Add custom MCP server → Connection: Tunnel**,
   select the same tunnel, review its authentication settings and create a private
   plugin. Install it and select it with `@` in a new Work conversation.
6. Verify read and write tools using the probe first, then switch its HTTP profile
   to the robot endpoint and refresh tool discovery. Run the scenarios below.

Account/workspace restrictions and tunnel permissions are not verified. If the
Tunnel option is absent, ask the relevant workspace/Platform administrator for
supported access. Public unauthenticated forwarding is not an acceptable fallback.
An HTTPS tunnel would require appropriate authentication and explicit approval
before exposure. No public plugin or paid service has been created.

## Minimal feasibility probe

```powershell
.\.venv\Scripts\python.exe mcp_server.py
```

This runs a separate counter at `http://127.0.0.1:8766/mcp`, exposing `probe_read`
and `probe_write`. Test read → write → read: expected values are 0 → 1 → 1.
The probe does not connect to the GUI. It exists only to verify host support for
read/write tools before the complete robot experiment.

## Architecture and files

One process owns one controller and its in-memory state. Tkinter runs on the main
thread. Uvicorn serves Streamable HTTP in a background thread. Each MCP tool puts
a command and a response future in a bounded thread-safe queue. Tkinter drains
that queue using `after()`; all widget and state changes occur on the main thread.
Movement uses eight scheduled frames per cell. There is no GUI-thread sleep.
Results resolve after movement completes, including partial failures.

Requests time out after 12 seconds. Canceled queued commands never execute;
canceled movement stops at the last completed cell on the next frame. After a
timeout or disconnection, inspect state before retrying: some steps may have
completed. Closing the app resolves active and queued commands as failed.

| File | Responsibility |
| --- | --- |
| `app.py` | GUI, manual controls, queue polling and server lifecycle |
| `missions.py` | Fixed EN/JP missions, actual-path scoring and local history |
| `robot.py` | Authoritative state, validation, movement, animation scheduling |
| `mcp_server.py` | Eight typed tools, queue/future bridge and read/write probe |
| `local_qwen.py` | Owned llama.cpp process lifecycle and local model/tool loop |
| `requirements.txt` | Official SDK dependency |
| `run.bat` | Windows startup from the prepared virtual environment |
| `tests/test_robot.py` | State, movement, errors, recovery, cancellation, corners |
| `tests/test_mcp.py` | Tool handlers, annotations, structured results and queue |
| `tests/test_app.py` | Real Tk event loop and loopback HTTP client integration |
| `tests/test_local_qwen.py` | Model tool execution, cancellation, validation and startup reuse |
| `.gitignore` | Excludes the environment and bytecode |

Tools: `get_state`, `move`, `move_to`, `set_target`, `add_obstacle`,
`remove_obstacle`, `get_distance_to_target`, `reset`. Read-only annotations identify
the two read tools; all tools have `openWorldHint=false`. Reset and obstacle removal
are marked destructive. These annotations describe behavior; they do not enforce
authentication. SDK validation rejects invalid types without coercing numeric strings.

`move` accepts 1–80 steps, checks every intermediate cell and returns partial
completion on boundary/obstacle contact. `move_to` is always horizontal then
vertical; ChatGPT must plan any detour. Distances are geometric, not obstacle-aware.

The MCP server supplies assistant instructions for natural-language goal requests.
"Go to the goal" means read the board, plan around obstacles, execute sequential
`move` calls, then verify `target_reached` with `get_state`. "Find a path" alone
means explain the route without moving. Obstacles must not be removed and the
target must not be changed to complete a movement request. Unreachable goals and
unavailable tools should be reported clearly. Host approval settings still apply.
These MCP instructions guide the connected assistant; they are not a replacement
for its system prompt and do not implement pathfinding inside the Python app.
After changing instructions, restart the app and refresh/reconnect the MCP server
in the host, then test from a new conversation. Natural-language execution remains
unverified until the host actually invokes the tools.

## Verification and acceptance

Run from the project directory:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

No pre-existing project AGENTS.md, lint command or typecheck command was present.
Desktop tests require an unlocked Windows desktop and access to the Tcl/Tk runtime.
The Codex sandbox failed to initialize Tcl even though its files existed; running
the same suite outside that sandbox allowed the desktop/HTTP test to run.

The automated checks cover controller behavior and local SDK/HTTP execution.
They do not test natural-language interpretation. Record real ChatGPT evidence
separately using this checklist:

| Scenario | Required ChatGPT observation | Status |
| --- | --- | --- |
| 1. Read state | Actual `(2,5)` returned by get_state after reset | Unverified |
| 2. Basic movement | Three right steps animate and return `(5,5)` | Unverified |
| 3. Manual synchronization | Read position changed with desktop buttons | Unverified |
| 4. Multiple operations | Up 2, right 3, down 1 execute sequentially | Unverified |
| 5. Environment | Obstacles at `(4,3)`, `(4,4)`, `(4,5)` appear | Unverified |
| 6. Avoidance | ChatGPT plans and executes a detour to target | Unverified |
| 7. Invalid movement | Clear boundary error and actual final position | Unverified |
| 8. Recovery | Replan after obstacle failure and reach destination | Unverified |
| 9. Goal sequence | Visit four corners, return to `(2,5)` | Unverified |
| 10. Reset | Initial positions, 12 new random obstacles, trail cleared, log retained | Unverified |

For each run, record the prompt, selected tools, arguments, results, visible GUI
changes and confirmation behavior. Until those checks succeed in ChatGPT, classify
the overall ChatGPT integration proof of concept as **partially complete**.

Known limits: board state and the execution log disappear on exit; scored mission
history persists locally in `mission_results.jsonl`. The log and trail grow during
a session. Route planning is performed by the model; the game does not supply an
automatic obstacle-avoiding planner. There is no public-server authentication;
local processes can invoke the loopback tools. Local Qwen calls are supported,
while remote ChatGPT integration remains unverified.
