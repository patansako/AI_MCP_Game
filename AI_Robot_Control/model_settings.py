"""Bounded local GGUF metadata, weight identity and private player settings."""

import hashlib
import json
import os
from pathlib import Path
import struct
import tempfile

if os.name == 'nt':
    import ctypes
    import msvcrt
    _file_info = ctypes.WinDLL('kernel32', use_last_error=True).GetFileInformationByHandleEx
    _file_info.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
    _file_info.restype = ctypes.c_int


QUANTIZATIONS = {0: 'F32', 1: 'F16', 2: 'Q4_0', 3: 'Q4_1', 7: 'Q8_0',
                 8: 'Q5_0', 9: 'Q5_1', 10: 'Q2_K', 11: 'Q3_K_S',
                 12: 'Q3_K_M', 13: 'Q3_K_L', 14: 'Q4_K_S', 15: 'Q4_K_M',
                 16: 'Q5_K_S', 17: 'Q5_K_M', 18: 'Q6_K'}
INFERENCE_SETTINGS = {"temperature": 0, "context": 4096, "max_tokens": 768,
                      "max_tool_turns": 16, "parallel": 1, "gpu_layers": 99,
                      "flash_attention": "off", "cache_ram": 256,
                      "context_checkpoints": 4, "reasoning": "off",
                      "jinja": True, "webui": False, "agent": False,
                      "cors_origins": "localhost", "weight_verification": "sha256-before-command-v1"}
SETTINGS = Path(os.environ.get('LOCALAPPDATA') or Path.home() / '.ai_mcp_game')
SETTINGS = SETTINGS / 'AI_MCP_Game' / 'selection.json'


def file_identity(path):
    stat = path.stat()
    if os.name == 'nt':
        # Windows stat.ctime is creation time; ChangeTime detects restored mtimes.
        with path.open('rb') as stream:
            basic = ctypes.create_string_buffer(40)
            if not _file_info(msvcrt.get_osfhandle(stream.fileno()), 0, basic, len(basic)):
                raise ctypes.WinError(ctypes.get_last_error())
            changed = struct.unpack_from('<q', basic.raw, 24)[0]
    else:
        changed = stat.st_ctime_ns
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, changed


def inspect_model(path):
    path = Path(path).resolve(strict=True)
    if path.suffix.lower() != '.gguf' or not path.is_file():
        raise ValueError('Select a local GGUF model file.')
    metadata = {}
    with path.open('rb') as stream:
        items = 0

        def read(size):
            if size < 0 or stream.tell() + size > 16 * 1024 * 1024:
                raise ValueError('GGUF metadata exceeds the 16 MiB inspection limit.')
            data = stream.read(size)
            if len(data) != size:
                raise ValueError('Truncated GGUF metadata.')
            return data

        def number(fmt):
            return struct.unpack('<' + fmt, read(struct.calcsize('<' + fmt)))[0]

        def string():
            length = number('Q')
            if length > 1024 * 1024:
                raise ValueError('GGUF string exceeds the 1 MiB limit.')
            try:
                return read(length).decode('utf-8', errors='strict')
            except UnicodeError as error:
                raise ValueError('Invalid UTF-8 in GGUF metadata.') from error

        def value(kind, depth=0):
            nonlocal items
            items += 1
            if items > 2000000 or depth > 8:
                raise ValueError('GGUF metadata has excessive items or nesting.')
            formats = {0: 'B', 1: 'b', 2: 'H', 3: 'h', 4: 'I', 5: 'i',
                       6: 'f', 7: '?', 10: 'Q', 11: 'q', 12: 'd'}
            if kind in formats:
                return number(formats[kind])
            if kind == 8:
                return string()
            if kind == 9:
                element, count = number('I'), number('Q')
                if count > 2000000 - items:
                    raise ValueError('GGUF array exceeds the item limit.')
                for _ in range(count):
                    value(element, depth + 1)
                return None
            raise ValueError(f'Unsupported GGUF metadata type {kind}.')

        if read(4) != b'GGUF' or number('I') not in (2, 3):
            raise ValueError('Unsupported GGUF file or version (expected v2/v3).')
        number('Q')  # Tensor count; tensor data is never loaded here.
        count = number('Q')
        if count > 100000:
            raise ValueError('GGUF metadata entry count exceeds the limit.')
        for _ in range(count):
            key = string()
            item = value(number('I'))
            if key in {'general.name', 'general.architecture', 'general.file_type',
                       'tokenizer.chat_template', 'split.count', 'split.no'}:
                if key in metadata:
                    raise ValueError(f'Duplicate GGUF metadata key: {key}.')
                metadata[key] = item
    if metadata.get('split.count', 1) != 1 or 'split.no' in metadata:
        raise ValueError('Split/sharded GGUF models are not supported by this selector.')
    for key in ('general.name', 'general.architecture', 'tokenizer.chat_template'):
        if key in metadata and not isinstance(metadata[key], str):
            raise ValueError(f'Invalid GGUF metadata field: {key}.')
    kind = metadata.get('general.file_type')
    if kind is not None and type(kind) is not int:
        raise ValueError('Invalid GGUF general.file_type.')
    return {'path': path, 'name': metadata.get('general.name') or path.stem,
            'named': bool(metadata.get('general.name')),
            'architecture': metadata.get('general.architecture') or 'unknown',
            'quantization': QUANTIZATIONS.get(kind, f'unknown (type {kind})' if kind is not None else 'unknown'),
            'chat_template': bool(metadata.get('tokenizer.chat_template')),
            'identity': file_identity(path)}


def fingerprint_model(path, cancelled):
    path = Path(path)
    before = file_identity(path)
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        while True:
            if cancelled.is_set():
                raise RuntimeError('Model preparation stopped (cancelled).')
            block = stream.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
    if file_identity(path) != before:
        raise RuntimeError('Model file changed while hashing; select and load it again.')
    return {'sha256': digest.hexdigest(), 'identity': before}


def load_selection(path):
    path = Path(path)
    if not path.exists():
        return None
    if path.stat().st_size > 65536:
        raise ValueError('Model selection settings are too large.')
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('path'), str):
        raise ValueError('Invalid model selection settings.')
    selected = Path(data['path']).resolve(strict=True)
    if not selected.is_file() or selected.suffix.lower() != '.gguf':
        raise ValueError('Saved model selection is no longer a GGUF file.')
    return selected


def save_selection(path, model_path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix='selection-', suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            json.dump({'version': 1, 'path': str(Path(model_path).resolve(strict=True))}, stream)
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
