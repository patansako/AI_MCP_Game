# AI MCP Game for Windows x64

Extract the entire ZIP to a local folder. Double-click **Start Game.bat** for
robot and civil play or **Start 3D Lab.bat** for standalone object creation.
The two modes have separate memory. Load local AI in one app at a time because
both use port 8081. Robot free play remembers one successful turn. Try
`repeat that` after a single move. Reset clears this memory.
Python and Tcl/Tk are included. You can move the game folder after extraction.
You can play the robot manually or connect a local MCP client immediately,
including on a PC without model weights.

For AI commands, use **Browse** to select a local GGUF file, choose **Model**
and **Bits**, then click **Load**. You can also put weights in the extracted
folder's `models` directory. No model or package downloads run at startup.
Local inference uses llama.cpp b12977 with NVIDIA CUDA 12.4 and needs a
compatible NVIDIA GPU and driver. The Windows x64 preview was built for the
game's existing Qwen3.5-4B Q4_K_M profile. A different model's tool support
has to be tested independently.

Choose challenges **1–5** or **14–17** for robot tests, or **6–13** for civil plans.
Select **EN** or **JP**. For civil plans, click **Load plan**, then **Run once**
or **Run ×3** after loading a model. Open **History, replay & review** to see
your attempts.
Use **Robot scorecard** to review robot attempts.

In **3D Object Lab**, use **Choose model…** to select your GGUF if needed.
In **Design**, try `Create a red sports car.` Choose **Create with local AI**
or **Use ChatGPT…** to paste a reply. Check the Design tab, then replace the
instruction with `Remove the roof.` Look for **Apply with local AI**.
Try `Make only the seats beige.` then `Put the roof back.` as separate edits.
**Design** fits cars and houses using built-in geometry rules. Select
**Freeform** for experimental AI-selected shapes and connections on any object.
For raw geometry choose **Custom** with **Auto-fit houses** disabled, or use
a benchmark. **New object** clears the preview and shows all
saved replies in **History** for later editing. Save DXF or
OBJ for surface geometry in millimeters with Z up. The lab saves prompts,
replies and test results in `object_results.jsonl` in the same data folder.

Personal data lives in `%LOCALAPPDATA%\AI_MCP_Game` (fallback
`~/.ai_mcp_game/AI_MCP_Game`). The folder contains `selection.json`,
`object_selection.json`, `mission_results.jsonl` and `llama-server.log` after use. Source installations
import the old `mission_results.jsonl` beside `app.py` on first launch when the
new history is absent. To move older scores to another PC before collecting new
ones, copy the old history file into that PC's data folder. Keep local history,
logs and model selection private.

This ZIP is a local preview. Component versions and runtime checksums are in
`notices/runtime-manifest.txt`, with notices supplied by the local Python
installation, installed wheels and llama.cpp archive alongside those components.
Allow about 850 MB for the ZIP and 1.5 GB for the extracted game, plus any models.
Public release needs a clean Windows check and complete redistribution notices.

## Build a local preview

From the repository root in PowerShell, use the existing CPython 3.13 x64
environment with Tcl/Tk and the game's installed packages. Keep the two pinned
ZIPs from the [runtime notes](runtime/README.md) under
`AI_Robot_Control/runtime/downloads/`. Pass the Visual Studio x64 redistributable
directory containing `msvcp140.dll`, `vcruntime140.dll` and `vcruntime140_1.dll`.

```powershell
$vcRuntime = '<Visual Studio VC\Redist\MSVC\version\x64\Microsoft.VC143.CRT>'
.\AI_Robot_Control\.venv\Scripts\python.exe -B AI_Robot_Control/build_portable.py `
    --vc-runtime $vcRuntime dist/AI_MCP_Game-Portable-Windows-x64-Preview.zip
```

Use a new output path for each build. The game's Python package versions and
native runtime checksums are listed in the ZIP manifest.
