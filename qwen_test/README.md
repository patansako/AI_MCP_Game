# Qwen3.5-4B 4-bit local game test

**Current game: standalone llama.cpp, without LM Studio.** The initial results
below describe the earlier LM Studio experiment; see the standalone section at
the end for current runtime validation. Existing model weights are reused.

Tested on 2026-12-10 using the existing LM Studio 0.4.3+2 installation and
its selected CUDA 12 llama.cpp runtime 2.3.0. No software dependencies were
installed or upgraded. Game source files were not changed.

## Model and settings

- Source: https://huggingface.co/unsloth/Qwen3.5-4B-GGUF
- Revision: `e87f176479d0855a907a41277aca2f8ee7a09523`
- File: `Qwen3.5-4B-Q4_K_M.gguf`, 2,740,937,888 bytes.
- Verified SHA256: `00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4`
- Workspace location: `models/Qwen3.5-4B/` relative to the workspace root.
- LM Studio registration uses a hard link, without a second copy of the weights.
- Full GPU offload, 4096-token context, one prediction at a time, temperature 0.
- API listens only on `127.0.0.1:1234`; no cloud model, API key, or tunnel is used.
- Hardware: user-reported 16 GB RAM; nvidia-smi identified GTX 1660, 6144 MiB VRAM.

## Observed results

| One-run scenario | Result | Total time |
| --- | --- | --- |
| Move three steps right and verify position | Passed: (2,5) -> (5,5) | 14.445 s |
| Reach (5,5), avoiding obstacle (3,5) | Passed: down 1, right 3, up 1, verify | 25.096 s |
| Target unreachable; robot surrounded | Passed: read state, explain blockage, no movement | 16.118 s |

Full model responses, tool arguments, actual tool results, token counts, timings,
and initial/final states are in `results.json`. These tests expose only `get_state`
and `move` from the real MCP server. They execute its handlers and game controller
in an isolated headless fixture; they do not drive a visible game window or test
the complete eight-tool interface. The host advances animation callbacks without
real-time delays, so timings are not visible GUI animation timings.

GPU samples: 3889 MiB used after loading; 3899 MiB, 99% utilization, 45 C and
51.28 W during generation. These are samples of whole-GPU activity, not measured
peaks or model-only allocations. System RAM peak and CPU utilization were not
measured. This experiment establishes basic feasibility, not broad reliability.

The existing project suite also passed: 16 tests, including Tk/HTTP integration.
An initial discovery command from the workspace root found zero tests; the
documented command below was then run from the correct project directory.

## Repeat

Start `AI_Robot_Control/run.bat` and wait for Qwen ready. From a second terminal
at the workspace root (leave the game idle), run:

```powershell
& '.\AI_Robot_Control\.venv\Scripts\python.exe' '.\qwen_test\run_test.py'
```

The test exits nonzero if a scenario fails and replaces `results.json` with the
new run. It does not modify an existing game session. The test checks completion,
actual position, successful calls, and read/verify sequencing; it does not grade
every sentence in the model's answer.

Close the game to release its model process and GPU memory afterward.

To run the existing project tests, first change into `AI_Robot_Control`:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

No lint/typecheck command was listed in the existing README or a project AGENTS.md.
The inherited `ELECTRON_RUN_AS_NODE=1` environment variable prevented desktop
startup; it was removed only in the launch process, without changing system settings.

## Integrated game command field

The app was subsequently updated to start/reuse Qwen and accept commands inside
its window. Double-click `AI_Robot_Control/run.bat` from the workspace, wait for
Qwen ready, and type into Command. Enter/Send executes; Stop cancels further tools.

The final documented suite passed 23 tests. `feature-tests.log` contains the output.
`check_visible_game.py` tested actual model loading and command submission through
the GUI with all eight game tools available. The robot avoided obstacle (3,5) and
reached (5,5), then Qwen verified completion. Startup from an unloaded model took
6.426 seconds; the total test took 46.160 seconds. Full evidence is saved in
`visible-game-results.json`. A final run using `--simulate-idle-unload` unloaded
Qwen after startup, then Send reloaded it and completed the same detour in
45.649 seconds total. That final run replaces the earlier result file.
`command-field.png` is a window-only capture from the final test.

This adds game source changes after the original isolated experiment above. It
does not add dependencies, cloud inference, downloads at startup, or API keys.

## Bilingual mission mode (2026-12-10)

Five fixed missions now offer paired EN/JP prompts, graded from actual paths
and actions. Run `check_missions.py` with the existing game interpreter to
exercise the real UI/local model. Validation attempts append to
`mission-live-results.jsonl`, separate from the user's game history.

One live pass with Qwen3.5-4B Q4_K_M (`qwen35-game`, existing 4096 context,
temperature 0, 768 output-token limit per turn) produced:

| Mission | EN | JP | EN seconds | JP seconds |
| --- | --- | --- | --- | --- |
| First steps | PASS | PASS | 12.667 | 7.977 |
| Follow the order | PASS | PASS | 11.998 | 16.943 |
| Find a way around | PASS | PASS | 33.153 | 30.591 |
| If the way is blocked | PASS | PASS | 8.067 | 9.439 |
| If the way is clear | PASS | PASS | 8.148 | 10.928 |

Each attempt restored its fixed board. Time includes runner availability checks,
model responses and animation. This is one observation per language/task, not
repeated trials or evidence of broad Japanese/English understanding. Targets
also provide spatial cues; harder tasks are needed before drawing conclusions
about conditional reasoning.

The final documented unittest command passed **33 tests in 10.472 seconds**;
output is in `mission-feature-tests.log`. The initial sandbox run could not load
Tcl/Tk; desktop-capable execution passed. HTTP tests logged Windows Proactor
connection-reset/resource-cleanup warnings despite passing assertions; these
remain in the log and were not suppressed or fixed in this feature.
No lint/typecheck command is documented.

Review caught interrupted-history cases. Regression tests failed before fixes
and passed afterward: incomplete final JSON no longer swallows the next result,
and truncated Japanese UTF-8 no longer discards valid rows. Stopped/error/closed
verdicts and unwritable history are also covered by tests. The independent
reviewer's follow-up passed all seven mission tests with no further findings.

The live harness's screenshot failed. A separate window-only capture succeeded
on retry and was visually inspected: `bilingual-missions.png` shows the Japanese
prompt, selectors, scoreboard, free-play field and log fitting the 1100x950
window on the 1920x1080 display. Other screen sizes/scaling and physical Japanese
IME composition were not tested.

## Standalone llama.cpp replacement (2026-12-10)

The game no longer starts or connects to LM Studio. The approved official
portable b12977 Windows CUDA 12.4 runtime lives in `AI_Robot_Control/runtime/`;
archive sources, sizes and verified published SHA-256 digests are recorded in
its README. The existing Q4_K_M model file is reused. API is now loopback-only
`127.0.0.1:8081`; the hidden process is owned and stopped by the game.

Default Flash Attention stalled even a short plain-chat request on this GTX
1660. Disabling CUDA graphs alone did not resolve the timeout. Disabling Flash
Attention with graphs at their normal default passed real game tool execution.
The final flags disable Flash Attention and reasoning, use 4096 context/one
slot, and cap prompt caching at 256 MiB/four context checkpoints. No system
environment variables, NVIDIA drivers or Python packages were changed.

Live GUI checks:

- English obstacle detour, with forced runner termination before Send: PASS.
  Startup 3.310 seconds; total 27.981 seconds, including runner restart.
- Japanese obstacle detour using final cache limits: PASS. Startup 3.743
  seconds; total 26.732 seconds. Qwen called tools and confirmed arrival at
  (5,5) in Japanese. Closing the game stopped the runner in both tests.
- `visible-game-results.json` and `command-field.png` contain the latest
  Japanese run, replacing earlier captures. Run
  `check_visible_game.py --language JP` or
  `check_visible_game.py --simulate-runner-exit` for these tests. They open a
  temporary game, submit a command, then close it; they intentionally move.

Runner lifecycle tests cover missing files, occupied port, process reuse,
early exit, cancellation during startup and cleanup. Review found that
KeyboardInterrupt bypassed the normal window-close handler; `main()` now closes
the runner in `finally`, pinned by a regression test observed red before fix.
Current full-suite results are in `llama-feature-tests.log`.
Final documented discovery run: **38 tests passed in 10.032 seconds**.

LM Studio remains installed independently; the game neither launches nor uses
it. Forced termination of the entire Python process (without running cleanup)
was not tested. The full ten-mission bilingual matrix above remains historical
LM Studio evidence; this replacement was live-tested with the two detours.
