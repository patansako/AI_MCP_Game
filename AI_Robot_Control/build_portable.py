"""Build a local Windows x64 preview from existing installations and archives."""

import argparse
import hashlib
from importlib.metadata import distributions
import os
from pathlib import Path
import platform
import shutil
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile


APP = Path(__file__).resolve().parent
APP_FILES = ("app.py", "campaign_ui.py", "civil.py", "local_qwen.py",
             "object_lab.py", "object_mesh.py", "object_view.py", "objects3d.py", "house.py", "design.py",
             "mcp_server.py", "missions.py", "model_settings.py", "robot.py")
PACKAGES = set("""
    annotated-types anyio attrs cffi click colorama cryptography h11 httpcore2 httpx2 idna
    importlib-metadata jsonschema jsonschema-specifications mcp mcp-types opentelemetry-api
    pycparser pydantic pydantic-core pyjwt python-multipart pywin32 referencing rpds-py
    sse-starlette starlette truststore typing-extensions typing-inspection uvicorn zipp
""".split())
RUNNER = "AI_Robot_Control/runtime"
RUNNER_ASSETS = (
    ("llama-b12977-bin-win-cuda-12.4-x64.zip",
     "0a95aeee1a1289fb88b982f40885d9a404a5d924d127c8f8b75e6242a24a9591",
     ("llama-server.exe", "llama-server-impl.dll", "llama-common.dll", "llama.dll",
      "mtmd.dll", "ggml.dll", "ggml-base.dll", "ggml-cpu-x64.dll", "ggml-cuda.dll",
      "libomp.dll", "LICENSE-LLVM-OpenMP")),
    ("cudart-llama-bin-win-cuda-12.4-x64.zip",
     "8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6",
     ("cublas64_12.dll", "cublasLt64_12.dll", "cudart64_12.dll")),
)
CRT_DLLS = ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")


def sha256(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def add_runner_archive(bundle, source, expected, names):
    if sha256(source) != expected:
        raise ValueError(f"SHA256 mismatch for {source.name}")
    with ZipFile(source) as archive:
        for name in names:
            with archive.open(name) as asset, bundle.open(f"{RUNNER}/{name}", "w") as target:
                shutil.copyfileobj(asset, target)


def add_distribution(bundle, dist):
    root = Path(dist.locate_file("")).resolve()
    files = dist.files
    if not files or dist.read_text("direct_url.json"):
        raise ValueError(f"Use a standard wheel installation for {dist.metadata['Name']}")
    for entry in files:
        if entry.parts[0] == ".." or entry.suffix == ".pyc":
            continue
        path = entry.locate()
        if not path.resolve().is_relative_to(root) or path.is_symlink():
            raise ValueError(f"Package file outside site-packages: {entry}")
        if entry.suffix == ".pth" and entry.as_posix() != "pywin32.pth":
            raise ValueError(f"Unexpected startup file: {entry}")
        bundle.write(path, f"python/Lib/site-packages/{entry.as_posix()}")


def add_python(bundle, base):
    for name in ("python.exe", "python3.dll", "python313.dll", "vcruntime140.dll",
                 "vcruntime140_1.dll", "LICENSE.txt"):
        bundle.write(base / name, f"python/{name}")
    omit = {"__pycache__", "site-packages", "ensurepip", "idlelib", "test", "turtledemo", "venv"}
    for name in ("Lib", "DLLs", "tcl/tcl8.6", "tcl/tk8.6", "tcl/tcl8"):
        for folder, directories, files in os.walk(base / name):
            directories[:] = sorted(set(directories) - omit)
            for filename in sorted(files):
                if filename.endswith((".pyc", ".cat")) or filename.startswith("_test"):
                    continue
                path = Path(folder) / filename
                bundle.write(path, f"python/{path.relative_to(base).as_posix()}")
    for name in ("DLLs/_tkinter.pyd", "DLLs/tcl86t.dll", "DLLs/tk86t.dll",
                 "tcl/tcl8.6/init.tcl", "tcl/tk8.6/tk.tcl"):
        bundle.getinfo(f"python/{name}")
    bundle.writestr("python/python313._pth", ".\nDLLs\nLib\n../AI_Robot_Control\nimport site\n")


def build(output, crt):
    if sys.platform != "win32" or platform.machine() != "AMD64" or sys.maxsize <= 2**32:
        raise ValueError("Build with 64-bit Python on Windows x64.")
    if sys.version_info[:2] != (3, 13) or sys.implementation.name != "cpython":
        raise ValueError("Build with CPython 3.13 and Tcl/Tk.")

    base = Path(sys.base_prefix)
    site_paths = [Path(prefix) / "Lib/site-packages" for prefix in dict.fromkeys((sys.prefix, sys.base_prefix))]
    packages = {}
    for dist in distributions(path=site_paths):
        name = dist.metadata["Name"].lower().replace("_", "-")
        if name in PACKAGES:
            packages.setdefault(name, dist)
    missing = PACKAGES - packages.keys()
    if missing:
        raise ValueError(f"Missing build packages: {', '.join(sorted(missing))}")
    sdk = (APP / "requirements.txt").read_text(encoding="utf-8").strip()
    if sdk != f"mcp=={packages['mcp'].version}" or packages["mcp-types"].version != packages["mcp"].version:
        raise ValueError(f"Use the app's installed {sdk} and its matching mcp-types package.")

    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise FileExistsError(f"Choose a new ZIP path: {output.name}")
    manifest = ["Local Windows x64 preview", f"CPython {platform.python_version()} with Tcl/Tk 8.6",
                "", "Installed Python distributions:"]
    with TemporaryDirectory(dir=output.parent) as folder:
        candidate = Path(folder) / output.name
        with ZipFile(candidate, "x", ZIP_DEFLATED, compresslevel=1) as bundle:
            bundle.write(APP / "portable_start.bat", "Start Game.bat")
            bundle.write(APP / "Start 3D Lab.bat", "Start 3D Lab.bat")
            bundle.write(APP / "PORTABLE.md", "README.md")
            bundle.write(APP / "runtime/README.md", "notices/llama-cpp-runtime.md")
            for name in APP_FILES:
                bundle.write(APP / name, f"AI_Robot_Control/{name}")
            add_python(bundle, base)
            for name, dist in sorted(packages.items()):
                add_distribution(bundle, dist)
                manifest.append(f"{name}=={dist.version}")
            manifest += ["", "Verified llama.cpp and CUDA input archives:"]
            for filename, digest, names in RUNNER_ASSETS:
                add_runner_archive(bundle, APP / "runtime/downloads" / filename, digest, names)
                manifest.append(f"{digest}  {filename}")
            manifest += ["", "Visual C++ x64 redistributable files:"]
            for name in CRT_DLLS:
                source = crt / name
                bundle.write(source, f"{RUNNER}/{name}")
                manifest.append(f"{sha256(source)}  {name}")
            bundle.writestr("notices/runtime-manifest.txt", "\n".join(manifest) + "\n")
        candidate.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vc-runtime", type=Path, required=True,
                        help="Visual Studio x64 Microsoft.VC143.CRT redistributable directory")
    parser.add_argument("output", type=Path, help="Path to a new preview ZIP")
    args = parser.parse_args()
    try:
        build(args.output, args.vc_runtime)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Portable build failed: {error}\n")
    print(f"Built {args.output} ({args.output.stat().st_size:,} bytes)")
