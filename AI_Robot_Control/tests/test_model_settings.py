import hashlib
import json
import os
from pathlib import Path
import struct
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from model_settings import inspect_model, fingerprint_model, load_selection, save_selection, file_identity


def gguf(path, **metadata):
    def string(value):
        data = value.encode('utf-8')
        return struct.pack('<Q', len(data)) + data
    data = b'GGUF' + struct.pack('<IQQ', 3, 0, len(metadata))
    for key, value in metadata.items():
        data += string(key)
        data += struct.pack('<I', 4 if isinstance(value, int) else 8)
        data += struct.pack('<I', value) if isinstance(value, int) else string(value)
    path.write_bytes(data)
    return path


class ModelSettingsTests(unittest.TestCase):
    def test_identity_changes_when_content_changes_but_mtime_is_restored(self):
        with tempfile.TemporaryDirectory() as folder:
            path = gguf(Path(folder) / 'file.gguf', **{'general.file_type': 15})
            before = file_identity(path)
            stat = path.stat()
            # Give the filesystem clock a tick; same-tick collisions are tested on the runner.
            time.sleep(.05)
            gguf(path, **{'general.file_type': 7})
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            self.assertNotEqual(file_identity(path), before)

    def test_metadata_not_filename_defines_quantization(self):
        with tempfile.TemporaryDirectory() as folder:
            path = gguf(Path(folder) / 'misleading-Q8.gguf', **{
                'general.name': 'Example', 'general.architecture': 'qwen35',
                'general.file_type': 15, 'tokenizer.chat_template': '{{ tools }}'})
            model = inspect_model(path)
            self.assertEqual(model['name'], 'Example')
            self.assertEqual(model['quantization'], 'Q4_K_M')
            self.assertEqual(model['architecture'], 'qwen35')
            self.assertTrue(model['chat_template'])
            self.assertEqual(model['path'], path.resolve())

    def test_unknown_metadata_and_file_type_are_explicit(self):
        with tempfile.TemporaryDirectory() as folder:
            path = gguf(Path(folder) / 'unknown.gguf', **{'general.file_type': 999})
            info = inspect_model(path)
            self.assertEqual(info['quantization'], 'unknown (type 999)')
            self.assertEqual(info['architecture'], 'unknown')
            self.assertFalse(info['chat_template'])

    def test_rejects_malformed_and_excessive_headers(self):
        bad = [b'nope', b'GGUF' + struct.pack('<IQQ', 9, 0, 0),
               b'GGUF' + struct.pack('<IQQ', 3, 0, 100001),
               b'GGUF' + struct.pack('<IQQQ', 3, 0, 1, 1048577),
               b'GGUF' + struct.pack('<IQQQ', 3, 0, 1, 12)]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'bad.gguf'
            for content in bad:
                with self.subTest(content=content):
                    path.write_bytes(content)
                    with self.assertRaises(ValueError):
                        inspect_model(path)

    def test_split_models_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = gguf(Path(folder) / 'split.gguf', **{'split.count': 2})
            with self.assertRaisesRegex(ValueError, 'split|shard'):
                inspect_model(path)

    def test_array_nesting_byte_budget_and_metadata_types_are_bounded(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'bad.gguf'
            prefix = b'GGUF' + struct.pack('<IQQQ', 3, 0, 1, 1) + b'x'
            cases = [prefix + struct.pack('<I', 99),
                     prefix + struct.pack('<IIQ', 9, 0, 2000001),
                     prefix + struct.pack('<I', 9) + struct.pack('<IQ', 9, 1) * 9]
            for raw in cases:
                path.write_bytes(raw)
                with self.assertRaises(ValueError):
                    inspect_model(path)
            gguf(path, **{'general.name': 7})
            with self.assertRaisesRegex(ValueError, 'general.name'):
                inspect_model(path)
            gguf(path, **{str(i): 'x' * (1024 * 1024) for i in range(17)})
            with self.assertRaisesRegex(ValueError, '16 MiB'):
                inspect_model(path)

    def test_large_tokenizer_array_is_skipped_without_collecting_it(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'vocabulary.gguf'
            key = b'tokenizer.tokens'
            path.write_bytes(b'GGUF' + struct.pack('<IQQQ', 3, 0, 1, len(key)) + key
                             + struct.pack('<IIQ', 9, 0, 100001) + bytes(100001))
            self.assertEqual(inspect_model(path)['quantization'], 'unknown')

    def test_hash_and_cancellation(self):
        with tempfile.TemporaryDirectory() as folder:
            path = gguf(Path(folder) / 'file.gguf')
            event = threading.Event()
            result = fingerprint_model(path, event)
            self.assertEqual(result['sha256'], hashlib.sha256(path.read_bytes()).hexdigest())
            event.set()
            with self.assertRaisesRegex(RuntimeError, 'cancel|stop'):
                fingerprint_model(path, event)

    def test_change_during_hash_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = gguf(Path(folder) / 'file.gguf')
            event = threading.Event()
            modified = False
            def changed():
                nonlocal modified
                if not modified:
                    path.write_bytes(path.read_bytes() + b'changed')
                    modified = True
                return False
            with patch.object(event, 'is_set', side_effect=changed):
                with self.assertRaisesRegex(RuntimeError, 'changed'):
                    fingerprint_model(path, event)

    def test_selection_roundtrip_and_corruption(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Path(folder) / 'data' / 'selection.json'
            model = gguf(Path(folder) / '\u65e5\u672c\u8a9e model.gguf')
            self.assertIsNone(load_selection(settings))
            save_selection(settings, model)
            self.assertEqual(load_selection(settings), model.resolve())
            settings.write_text('{broken', encoding='utf-8')
            with self.assertRaises(ValueError):
                load_selection(settings)
            settings.write_text(json.dumps({'version': 99, 'path': str(model)}))
            with self.assertRaises(ValueError):
                load_selection(settings)

    def test_failed_save_preserves_existing_selection(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Path(folder) / 'selection.json'
            model = gguf(Path(folder) / 'file.gguf')
            save_selection(settings, model)
            before = settings.read_bytes()
            with patch('model_settings.os.replace', side_effect=PermissionError):
                with self.assertRaises(PermissionError):
                    save_selection(settings, model)
            self.assertEqual(settings.read_bytes(), before)
