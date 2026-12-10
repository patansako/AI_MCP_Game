# Portable llama.cpp runtime

User approved download and testing on 2026-12-10. Source: official
https://github.com/ggml-org/llama.cpp/releases/tag/b12977
(pinned by v1.1.1's nightly-tag.txt).

Windows x64 CUDA 12.4 archives in downloads/:

- llama-b12977-bin-win-cuda-12.4-x64.zip: 375547503 bytes,
  SHA256 0a95aeee1a1289fb88b982f40885d9a404a5d924d127c8f8b75e6242a24a9591
- cudart-llama-bin-win-cuda-12.4-x64.zip: 391443627 bytes,
  SHA256 8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6

Both hashes verified against GitHub release asset digests before extraction.
Extracted llama-server.exe and DLLs without editing them. Archives retained.
No model download, Python package change, driver change or LM Studio removal.
The game binds to 127.0.0.1:8081; no public listener or tunnel is configured.
The original installed LM Studio is independent and is no longer launched by
the game. Close other GPU models to avoid competing for VRAM.
