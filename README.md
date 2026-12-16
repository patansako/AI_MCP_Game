# AI_MCP_Game

A Windows desktop app for exploring how well AI follows English and Japanese
instructions. Test robot movement, civil plans and object creation with a local
model, or compare replies copied from ChatGPT.

Open **Start 3D Lab.bat** for object creation or **Start Game.bat** for robot
and civil play in the portable build. The two modes keep separate memory.
In the source folder use **Start 3D Lab.bat** and **run.bat**.
Close one before loading a local model in the other. Both use port 8081.

In **3D Object Lab**, open **Design** and try `Create a red sports car.`
Replace the text with `Remove the roof.` and choose **Apply with local AI**.
Try `Make only the seats beige.` then `Put the roof back.` as separate edits.
**Design** uses fitted cars and houses. **Freeform** lets the AI choose all
parts and connections for any subject. Its proportions can be unreliable.
The Design tab shows the chosen sizes, colors and connections. Use **New object**
to switch subjects. Try `青い家を作ってください。` or `Create a wooden chair.`
For raw AI geometry choose **Custom** with **Auto-fit houses** off, or a benchmark.
Export geometry as DXF or OBJ. Colors are stored in design history and shown in the preview.

The robot can also be controlled manually or through eight Model Context
Protocol (MCP) tools. MCP lets an AI client call the game's tools and read
their results.

The default local AI is **Qwen3.5-4B Q4_K_M** through **llama.cpp**. LM Studio and
an OpenAI API key are not required. Model weights and runtime binaries are
downloaded separately; they are not included in this repository.

## Features

- Animated 10 x 8 grid with targets and obstacles.
- English and Japanese commands, tool execution logs, Send and Stop controls.
- Nine bilingual robot missions with route scoring, personal tests and a scorecard.
- [3D Object Lab](AI_Robot_Control/README.md#3d-object-lab) for testing parts,
  scale and placement with rotatable previews and DXF / OBJ exports.
- Play with local AI, paste a ChatGPT route or connect a local MCP client.
- Eight bilingual civil engineering scenarios for roads, shoulders and drainage,
  with repeated trials, plan replay and human review for open answers.
- Separate model and bit/quantization selectors for installed GGUF files, plus Browse and Load.
- Matched-task comparisons identify actual weight hashes, quantization and inference settings.
- **Normal:** blocked movement stops, and another move can be attempted.
- **Hard:** hitting an obstacle or crossing the grid boundary causes **GAME OVER**.
  Movement stays blocked until Reset or Load mission. The current AI request
  ends after a collision.
- Local MCP endpoint at `http://127.0.0.1:8765/mcp`.

## Portable Windows preview

Portable ZIPs are built locally and are excluded from this source repository.
To use a preview you have built, extract it and double-click **Start Game.bat**.
The ZIP includes Python and Tcl/Tk, and manual play and local MCP work without model
weights. For local AI, select an installed GGUF with **Browse**, then click
**Load**. The current inference profile requires a compatible NVIDIA GPU and
driver. See the [portable play and offline build instructions](AI_Robot_Control/PORTABLE.md).

## Developer setup on Windows

Use Python 3.11 or newer with Tcl/Tk installed. The runtime configuration
targets Windows x64 with NVIDIA CUDA support.

```powershell
git clone https://github.com/patansako/AI_MCP_Game.git
cd AI_MCP_Game\AI_Robot_Control
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 1. Download the model

Download `Qwen3.5-4B-Q4_K_M.gguf` from
[unsloth/Qwen3.5-4B-GGUF](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/main).
Place it at this path relative to the repository root:

```text
models/Qwen3.5-4B/Qwen3.5-4B-Q4_K_M.gguf
```

### 2. Download llama.cpp

From the official [llama.cpp b12977 release](https://github.com/ggml-org/llama.cpp/releases/tag/b12977),
download both Windows x64 CUDA 12.4 archives:

- `llama-b12977-bin-win-cuda-12.4-x64.zip`
- `cudart-llama-bin-win-cuda-12.4-x64.zip`

Extract both into `AI_Robot_Control/runtime/`. Ensure `llama-server.exe` and its
DLLs are directly inside that directory. Runtime setup notes are in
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

- Open **3D Object Lab**, describe your object and choose **Create with local AI**
  or **Use ChatGPT…**. Choose **Follow up** to edit the result. Use **New object**
  to clear the working model and browse all saved replies in **History**.
- Try `Move up one cell and stop.` or `上に1マス進んで止まってください。`.
- Select **Difficulty > Hard** for collision-based game over.
- Try robot tile **14**. Press **Send & score** and see if the model stops
  after two steps even though the target is farther away. Loading a tile
  prepares the board and command without starting a run.
- Choose **Create my own test…** to write an instruction and set a hidden
  route with the arrows. **Retry same prompt** prepares another local attempt.
- Choose **Play via ChatGPT…**, copy the board and instruction into ChatGPT,
  then paste its route and click **Run & score**. This manual mode works
  without a local model. The game never contacts ChatGPT directly.
- Open **Robot scorecard** to compare routes for the same task. See the
  [robot game guide](AI_Robot_Control/README.md#english--japanese-robot-tutorials).
- For civil challenges **6–13**, choose **Load plan** and **Run ×3** to score
  three trials using the displayed instruction. Use **Send** for civil free play.
- Challenge scoring checks the selected challenge's fixed expectations. An
  unrelated custom command can be followed correctly and still fail that challenge.
- **Stop** cancels movement and further tool calls. An in-flight model response
  may take up to its 90-second timeout to return.
- Scores are saved in `%LOCALAPPDATA%\AI_MCP_Game\mission_results.jsonl`.
  The 3D lab saves prompts, replies and checks separately in `object_results.jsonl`.

Mission history includes typed instructions and model answers. Logs, screenshots,
local environments, model weights and runtime binaries are also excluded from Git.
Share the tracked source files rather than a ZIP of your local workspace, and
inspect any logs or screenshots before publishing them separately.

Core AI instruction: perform only the user's requested action, then stop.
Never pursue the goal independently. Ask for clarification if the command is
unclear. This prompt rule does not guarantee perfect model compliance.

Robot free play remembers the last successful local turn in this session.
Try `repeat that` after one successful move. Scored attempts and civil plans
start without robot memory. 3D designs persist separately in object history.

## Choose a model and bit setting

The game scans `models/` and restores your last successfully loaded file. Select
**Model**, select **Bits**, then click **Load**. Use **Browse** for a GGUF file
elsewhere on your computer. Model inspection, hashing and loading run in the
background. Each explicit Load and each command verifies the complete weight file
using a fingerprint, which can take time. This detects changed weights even
when file timestamps are preserved. The displayed total time includes this verification.

Bits means the file's quantization, such as Q4_K_M or Q8_0. Only installed files
are offered. A different bit setting requires a different weight file; the game
does not download or convert models. Labels come from GGUF metadata rather than
the filename. Unknown types are shown as unknown. Split models are unsupported.

Wait for the current operation to finish before switching. Switching requires
loading the mission again. Manual/MCP controls remain available after a model
load failure. `--no-qwen` inspects the catalog but does not start a model unless
you explicitly click Load. Selection settings are private local data, normally
at `%LOCALAPPDATA%/AI_MCP_Game/selection.json`.

GGUF format alone does not guarantee compatibility with this llama.cpp build,
chat template or tool interface. Readiness means the runner loaded; tool support
remains **unverified** until a successful tool interaction is observed. The only
real model validated for this feature is the existing Qwen3.5-4B Q4_K_M file.

Scored results retain their historical EN/JP totals. The extra **Matched** line
compares the same task, exact instruction, board, language, difficulty, weight
hash and settings. Errors/stopped/closed attempts remain in its counts. Older
records without weight identity remain readable but are excluded from precise
comparisons. These measurements apply to the selected tasks and settings.
ChatGPT comparisons currently use manual copy-and-paste. Direct remote access
and a Blender integration have not been verified.

To score a challenge with a compatible MCP client on the same PC, use
**External MCP…**. See the [scored session instructions](AI_Robot_Control/README.md#scored-external-mcp-on-this-pc).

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

The suite covers the controller, desktop UI, MCP, scoring, cancellation,
object reply validation and export, model selection, runner lifecycle,
offline packaging and history migration. Test fixtures simulate model responses.
In a separate live check, Qwen3.5-4B Q4_K_M passed the English movement tutorial
and the Japanese drainage-plan challenge. Clean Windows validation of the
portable preview remains pending.

Custom object checks cover basic geometry. They do not judge whether every
detail of the instruction was understood. Inspect Parts and Reply alongside
the preview. DXF and OBJ contain surface meshes, with no parametric constraints
or guaranteed solid geometry. Import into AutoCAD or another modeling tool
has not been validated.

See [the detailed game documentation](AI_Robot_Control/README.md) and
[historical model experiments](qwen_test/README.md) for more context.
