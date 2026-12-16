# AI Robot Control

Windows desktop app for testing AI instruction following through robot movement,
civil plans and 3D object creation. The default local model is Qwen3.5-4B Q4_K_M
with a standalone llama.cpp runner. ChatGPT comparisons use copied prompts and
pasted replies. Local MCP clients can also control the robot and civil plans.

## Run

For a locally built portable preview, extract the full ZIP and double-click
**Start Game.bat**. ZIPs are excluded from this source repository.
See [portable play and data instructions](PORTABLE.md). To run from source,
follow the [developer setup](../README.md#developer-setup-on-windows).

After following the setup instructions in the repository root README, run
these commands from the repository root in PowerShell:

```powershell
cd AI_Robot_Control
.\.venv\Scripts\python.exe app.py
```

Or double-click `run.bat`. The game starts its own hidden `runtime/llama-server.exe`
on `127.0.0.1:8081` and loads the existing Qwen model in the background. The window
remains responsive while the model loads. Do not launch a second copy on the same port.

### Select an installed model and quantization

Use the separate **Model** and **Bits** selectors, then **Load**. **Browse** adds
a local GGUF file to the catalog. The catalog groups named models by GGUF name
and architecture; each bit entry identifies an actual file. Duplicate variants
remain separate. No conversion or automatic download is performed.

Inspection and file fingerprinting happen off the GUI thread. Each explicit
Load and each command rehashes the weights and can take several seconds. This protects
identity even when filesystem timestamps collide; attempt times include the check.
Unsupported, split or oversized-metadata GGUF files show an
error rather than being loaded. Different architectures/templates may not support
the existing tool loop; runner readiness is distinct from observed tool support.
Only the bundled configuration's existing Qwen3.5-4B Q4_K_M weights have been
live-checked. Inference still uses the documented NVIDIA/CUDA profile.

Selection is locked during loading, commands and movement. After choosing a new
model, click Load and then Load mission again for scoring. Stop cancels preparation
and further tool calls; an in-flight response still follows its existing timeout.
`--no-qwen` inspects available files without loading inference automatically.

The last successfully loaded path is saved privately to
`%LOCALAPPDATA%/AI_MCP_Game/selection.json`. If LOCALAPPDATA is absent, the fallback
is `~/.ai_mcp_game/AI_MCP_Game/selection.json`. Only settings retain the absolute
path; result provenance stores a basename, metadata name, weight hash, exact
quantization, settings and capability profile. Do not publish local settings.

### Submit a command

1. Wait for the selected model and quantization to show **ready** above the command field.
2. Type a request, then press **Enter** or **Send**. For example:
   - `What is the robot's position?`
   - `Move three steps right.`
   - `Go to the target, avoiding obstacles, and verify arrival.`
3. Watch the robot and execution log for actual tool calls and Qwen's answer.
4. Use **Stop** to cancel pending movement and prevent further tool calls. An
   in-flight model response may take up to its 90-second timeout to finish; Send
   becomes available when that worker ends. Already completed steps are retained.

One command runs at a time. Robot free play remembers the last successful
local request, actual actions and answer, with text limited to 240 characters
per message. The board tools provide the current position. After a single
successful directional move, `repeat that`, `now again same move` or `もう一度`
replays the same move once through the controller. These shortcuts ask for
clarification if there is no single move to repeat. Reset, manual board edits,
Stop, mission loads and model changes clear this memory. Scored runs, civil
plans and 3D creation never receive this robot context.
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

### 3D Object Lab

Launch **Start 3D Lab.bat** (or `app.py --objects`) to work without a robot board
or MCP server. **Choose model…** selects a GGUF file and the first request loads
it. The standalone lab remembers its successful selection in `object_selection.json`.
On first use it tries the game selection and then the default Qwen file.
Close the other app before loading local AI since both use port 8081. You can
also open **3D Object Lab** in the game to reuse the loaded model.

#### Design mode

The standalone lab starts in **Design**. In the game choose **Design** from
the Prompt menu. Type up to 500 characters in English or Japanese and choose
**Create with local AI**. Inspect **Design**, rotate the preview, then replace
the text to edit that result. Check for **Apply with local AI**. Choose **New
object** to switch subjects. Blank input shows saved results in **History**.

| First request | Follow-up |
|---|---|
| Create a red sports car. | Change only the wheels to blue. |
| Build a red SUV. | Change the roof to black. |
| Create a red sports car. | Remove the roof. |
| 屋根のない青い車を作ってください。 | 屋根を戻して。 |
| 青い家を作ってください。 | 窓を4つにして、玄関のドアの幅を1100mmに変更してください。 |
| Create a wooden chair. | Make only the seat green. |
| 青いデスクランプを作ってください。 | 全体を2倍の大きさにしてください。 |

For new general objects the local model estimates the silhouette and scale,
then proposes groups of shapes and how to join them. The engine combines
the two answers. It fits the estimated width and height when no measurements
are supplied, with up to 18 groups and 64 solids. Repeated legs and wheels
use a single group. A selected design supplies the base for the next edit.
Pasting a reply uses the assembly directly without the preliminary estimate.

For common house and passenger car requests the model edits a compact set
of defaults in one step. The lab fits the geometry including frames, roof
slopes or wheel pairs. The car length and width describe the body. Bumpers
and mirrors can extend beyond it. House size excludes overhangs.
SUVs start taller than sports cars. The roof follows the body paint until
you give it a separate color. If you type only `Change the roof`, the lab
asks what to change and keeps the current object visible.
Opening a car removes the closed cabin, roof and pillars and shows a sloped
windshield, dashboard and two seats. Try `Make only the seats beige.` followed
by `Put the roof back.` Seat color stays in the design when covered.

#### Freeform mode (experimental)

Choose **Freeform** in the Prompt menu to let Qwen select shapes and
connections for any subject, including cars and houses. The prompt has no
complete object examples. Only new outlines use sampling (temperature 0.55)
to allow variation. The next call receives the proposed silhouette. The lab
fits part groups, including repeated legs and wheels, and stores the plan for
edits. Compare **Reply** with **Design** to see the resolved groups.
Try `Build a brass desk lamp with a round base and a green shade.` followed
by `Remove the shade.` The model can still choose poor proportions or omit
features. For fitted cars and houses select **Design**.

Freeform uses the same list of available solids for planning and assembly.
For example, a thin cylinder can represent a circle and a narrow box can
represent a line. Try `Build a red SUV car`. The lab checks for a wheel
group and a separate roof on a closed SUV. It bounds estimated vehicle
proportions during initial fitting unless you supply measurements.
For standard SUV and sports car groups, the lab fits the body and sloping
windows together and sizes the roof to the cabin's upper surface. Empty
window placeholders can become part of the cabin glass. Request separate
windows if you need to edit them individually. Try `Build a blue table with
four wooden legs and a yellow ball on top` to test corner supports and
centered placement. Old history keeps its original geometry. Choose **New
object** for the updated fitting rules.

1. Open **Parts** to see the IDs. Use **Follow up** and enter
   `Make the roof black` or `Make wheels:2 silver` using the IDs shown.
   Numbered copies support individual colors. Dimensions and attachments
   are shared by the group. Changing a parent can move attached parts.
2. Choose **Save object** in Freeform or Design to keep an editable JSON
   file with the current plan, scale and colors. It can include AI descriptions
   of the request. It does not include the full chat or the model weights.
3. Choose **Import** to open that file and type a change directly. Import
   restores the original mode. Use **New object** to leave the edit.

Design checks include connected bounds, duplicate parts and common requested
measurements, components and colors. The local model gets one chance to
correct a rejected assembly. A failed edit retains the previous model.
Inspect **Reply** and **Prompt** for the model responses and inputs. The
model receives text only. Bounds cannot establish actual surface contact
or resemblance. Complex details, visual style and estimates may be wrong.
Colors appear in the preview and history. OBJ and DXF export geometry only.

#### Custom and raw tests

1. In **Custom**, type `Build a house with two windows and a door.` Choose **Create with local AI**.
2. Click **Follow up**, type `Add a chimney and widen the door to 1100 mm.`
   and choose **Apply with local AI**. For an assisted house, replacing the
   text also edits the latest displayed design. A rejected edit keeps the
   previous preview. For other models, click **Follow up** before each edit.
3. Use **New object** to start over. Blank **Custom** shows all saved replies
   in **History**. Select one and choose **Follow up** to resume it.

**Auto-fit houses** detects common English and Japanese house descriptions in
Custom. Qwen updates a default single-storey design in whole millimeters. The
lab calculates the wall gaps, recessed door, framed windows, roof slopes and trim.
It supports up to eight front windows, one optional door, a flat or gable roof,
and an optional chimney. **Checks** shows the resulting parameters. **Reply**
shows the model's actual fields. Assisted designs are unscored. Disable the
checkbox for free-form geometry or use the separate **House** benchmark.

**Custom** accepts up to 500 characters. Judge the match to your words in
**Parts** and the preview. For free-form models the four checks cover the part budget,
ground level, connected bounds and duplicate geometry.

For repeatable tests, the **Prompt** menu offers English and Japanese
instructions for **Tree**, **House** and **Car**. Selecting one fills the text
field only. Editing it switches to **Custom**.

- **Discovery** gives the object name and the common modeling conventions.
  Look for meaningful parts, plausible scale and how the parts fit together.
- **Precision** gives specific measurements. For example, the car needs a
  4200 × 1800 mm body and axles 2600 mm apart. A model can remember all four
  wheels and still turn them the wrong way or leave them floating.

Custom and benchmark tests send one text request without robot tools or scoring rules.
Fresh requests start empty. Follow-ups include the selected design, or the
numbered parts and preceding request for free-form objects. The model can add,
replace or remove parts. The lab validates the complete result and preserves
untouched parts. Large part lists over 3200 serialized characters need a smaller model. The
object request allows 1536 output tokens. A token is a small unit of model
text. Incomplete or invalid replies are unscored. **Stop** discards the pending
attempt when the worker finishes. The robot mission stays separate.

For a manual comparison, choose **Use ChatGPT…**, copy the request to a
fresh chat, paste the reply and choose **Build & check**. The game labels
pasted replies as unverified. Choose a saved reply explicitly in **History**
to review a previous attempt for the same prompt and test. Drag to rotate or select a
fixed view. Check **Parts**, **Reply** and **Prompt** to diagnose mistakes.

Fresh free-form requests ask for up to 18 parts. Each JSON row contains a name, shape,
X, Y, Z, width, depth and height. All lengths use millimeters. X and Y locate
the center of the footprint, Z measures the bottom above ground. The viewer
can show up to 40 parts so you can inspect a budget overrun. Only validated
geometry is rendered. The game never executes the reply as code.

Checks use common English part names and simple geometric rules. Contact means
the boxes enclosing two parts touch or overlap within 1 mm. Exact measurement
checks allow 1 mm of deviation. Alternative names, unusual designs, holes and
curved surfaces can fool these checks. Inspect the actual shape and repeat
trials before drawing conclusions about a model.

**Save DXF** exports R12 3DFACE surfaces by part layer. **Save OBJ** exports
polygon surfaces grouped by part. A mesh is a collection of flat faces that
approximate a surface. Import with one unit per millimeter and Z up. These
are concept meshes with separate, potentially overlapping components.
House openings are gaps between wall pieces. The exports contain no
parametric constraints, materials or solid unions.
Verify scale, placement and topology in your modeling software before reuse.
Import into AutoCAD, Blender or another modeling tool has not been validated.

The game saves prompts, raw replies, model details and checks privately to
`%LOCALAPPDATA%\AI_MCP_Game\object_results.jsonl` next to the robot history.

### English / Japanese robot tutorials

Select **EN** or **JP**, then click a numbered tile to load the board and fill in
the instruction. Read or rephrase it, then press **Send & score** or **Enter**.
**Load mission** restores the board without filling the command field.
**Use prompt** also fills the command field. Loading never starts movement.
Manual edits cancel a prepared test. **Send · free play** runs an unscored command.

Missions 1–5 cover distance, order, detours and conditional movement. Missions
14–17 test stopping short of a target, handling a correction, completing one
clockwise lap and stopping before an obstacle. Missions 6–13 use civil plans.
Green tiles track local model clears across models for the selected language.
The blue tile marks the selection.

#### Make your own test

Select a robot mission with the board layout you want. **Create my own test…**
uses its starting board, ignoring manual edits. Write your instruction and use
the arrows to define the exact route. For example, “Move up once, then right
twice and stop” has route `URR`. Use `STAY` for an instruction that forbids
movement. Board edits always fail. The game checks actions and positions.
It cannot judge the quality of a spoken answer or decide if the route you
entered represents your words correctly.

**Load my test** prepares the round. The current custom test stays in the
mission list until you create another or close the game. The instruction,
expected route and actual movements are saved locally after a scored run.
Only the instruction and normal board information are available to the model.

#### Play via ChatGPT

Open **Play via ChatGPT…** and review the prompt. For a loaded mission it uses
your nonempty command. After scoring it reuses that attempt's wording.
Otherwise it uses the selected mission's instruction. Copy the prompt into
ChatGPT yourself. Paste the route into the game and press **Run & score**.
The game accepts up to 80 letters (U, D, L, R) or STAY. It restores the
mission, animates the route, and stops at the first collision or when you
press **Stop**. No account, credential or remote server is needed in the game.

Use **Retry same prompt** then **Send & score** to try the same instruction
locally. Open **Robot scorecard**, select a row and check **Only this task,
board, instruction and difficulty** to inspect comparable routes. Pasted
plans are unverified and get the board up front. Local AI can call tools
and adjust after every move. The two modes have different information and
timing. Pasted attempts stay outside the verified local model comparisons.

#### How scoring works

The game judges the actual movement trail and board actions, not the model's
claim. For exact instructions, extra steps or a different order fail even when
the robot ends at the goal. A blocked extra step also fails an exact route.
The first mismatch is shown below the instruction. On a miss, green dashes
show the expected path and blue shows actual movement. The detour accepts
any valid route to the goal. Adding/removing
obstacles, changing the target or resetting fails a mission even if reversed.
Manual and external MCP mutations are rejected during scored attempts; reads
remain available. Stop ends the attempt before manual changes become available.

The latest verdict, reason and total elapsed seconds appear below the instruction.
EN/JP totals in the header include all robot controllers. Model errors, stopped and closed runs are
unsuccessful and retain their distinct status. Time includes the local model
availability check, inference and animation. Only your typed command is sent to
Qwen; neither the reference instruction, translation nor expected path is given to it.

History is saved to `mission_results.jsonl` in `%LOCALAPPDATA%\AI_MCP_Game`,
along with the runner log and model selection. It records the timestamp, model
identifier, instruction, tool actions, trail, final state and model answer.
Launching from source imports older history from beside `app.py` when the
new history file is absent. The original file is retained.
Totals are restored on restart. Invalid rows are reported and skipped; write
failures leave the result visible and explicitly marked **history NOT saved**.
The file remains local. Other models running on the GPU can affect timing;
run one game at a time.

These tasks measure instruction following on a small set of boards. Compare
equivalent mission pairs and repeat attempts. Cumulative
language totals can be misleading when the mission mix differs. Historical totals
remain visible, while the Matched line separates exact weight hashes, quantization,
settings, task version, board, instruction, language and difficulty. Failed/error,
stopped and closed attempts remain counted. Legacy records without identity are
excluded from precise comparisons and are not rewritten. The updated scoring
rules use `robot-v2` to keep older scores separate in matched comparisons.

### Civil engineering campaign

Choose challenge **6–13**, select **EN** or **JP**, and click **Load plan**.
After loading a local model, click **Run ×3** for three trials from the same
starting plan, or **Run once** for a single trial. Use **Next challenge** to
advance. Type your own civil instruction and click **Send** to experiment
without adding a benchmark result. Each scored trial restores its initial plan.

The campaign covers road widths and centimetre-to-metre conversion, shoulders
(路肩), side ditches (側溝), box culverts (ボックスカルバート), conditional
drainage choices, corrections, clarification and explanation. The schematic grid
uses whole metres, north is up, and the eastbound road's left is north. The
scenarios assess plan-view instructions. They do not simulate grades, loads or
structural adequacy.

**History, replay & review** shows the initial plan, recorded tool steps, final
outcome and model answer. Automatic checks report geometry, edit compliance and
constraints separately. Gold marks a completed attempt that passed all automatic
checks. Clarification and explanation need a usable answer and a human verdict
based on the displayed rubric. Human reviews append to local history with a
reviewer label and leave the automatic outcome intact.

The history view groups the same mission, language, starting scene, tool access,
inference settings and startup mode by weight hash and bit variant. It shows
attempt counts, interrupted runs and the median and spread of elapsed time.
Preparation includes weight verification. **Stop** ends the active trial and
cancels the remaining repeats. An external MCP client can also run a civil
challenge as a single manually scored attempt.

### Scored external MCP on this PC

Use a local MCP client that supports Streamable HTTP and can send an
`Authorization` header with each tool call. This works without loading local
weights. Choose a challenge and **EN** or **JP**, open **External MCP…**, enter
a model label, and click **Start session**. Use the URL and header value
displayed in the game, then send the displayed prompt to the client.

Wait for the client's tool calls and reply. Paste the reply if you want to keep
it for replay or human review, then click **Finish & score**. The game saves
actual tool actions and board state. The pasted reply is optional for movement
and geometry tasks. Clarification and explanation need a reply and human review.
Use **Stop** to end a run early. The credential expires when the session ends
or after three minutes. Start a new session for each repeat.

The scored URLs use the same loopback port as the ordinary `/mcp` free-play
endpoint. Other writers are blocked during the scored attempt, and an expired
credential cannot control a later board. Keep the credential private.
History identifies the model label as user-declared and records manual
orchestration and unknown inference settings. These results stay outside
the matched comparisons for confirmed model weights and settings.

The local loopback workflow has been tested with the MCP SDK. A live ChatGPT
client and connections from another device still need verification.

The portable CUDA runner is in `runtime/`; weights remain in
`../models/Qwen3.5-4B/Qwen3.5-4B-Q4_K_M.gguf`. Startup uses GPU offload,
a 4096-token context, one prediction at a time and reasoning disabled. Flash
Attention is disabled in this runtime profile. Prompt caching is capped at 256 MiB with four context checkpoints. No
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
and setup notes are recorded in `runtime/README.md`.

The server listens only at **http://127.0.0.1:8765/mcp**. For another port:

```powershell
.\.venv\Scripts\python.exe app.py --port 8767
```

## Environment and installation

Python 3.11+ with Tcl/Tk is required. The dependency file pins MCP SDK 2.1.1.
This code uses its `MCPServer` interface. Create an isolated environment from `AI_Robot_Control`.
Installing the dependency requires network access.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Download the model and runtime separately using the
[root setup guide](../README.md#1-download-the-model). They are excluded from Git.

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
| `model_settings.py` | Bounded GGUF metadata, weight fingerprints and private selection settings |
| `requirements.txt` | Official SDK dependency |
| `run.bat` | Windows startup from the prepared virtual environment |
| `tests/test_robot.py` | State, movement, errors, recovery, cancellation, corners |
| `tests/test_mcp.py` | Tool handlers, annotations, structured results and queue |
| `tests/test_app.py` | Real Tk event loop and loopback HTTP client integration |
| `tests/test_local_qwen.py` | Model tool execution, cancellation, validation and startup reuse |
| `tests/test_model_settings.py` / `tests/test_model_ui.py` | Metadata/settings bounds and model-selection UI |
| `objects3d.py` / `object_lab.py` | Object prompts, reply validation, checks, history and model submission |
| `house.py` | Assisted house parameters, fit checks and detailed geometry |
| `design.py` | Object concepts, part relationships, fitted cars, colors and edits |
| `object_mesh.py` / `object_view.py` | Surface mesh export and rotatable preview |
| `tests/test_object_lab.py` | Empty startup, fresh replies, parsing, checks and exports |
| `.gitignore` | Excludes environments, local settings, histories, exports, weights, binaries and logs |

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

No separate lint or typecheck command is documented. Desktop tests require an
unlocked Windows desktop, access to the Tcl/Tk runtime and local loopback sockets.
Restricted environments may prevent desktop tests from starting.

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
