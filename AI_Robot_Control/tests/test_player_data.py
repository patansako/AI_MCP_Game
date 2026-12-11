import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from missions import HISTORY, import_legacy_history, load_results, save_result
from model_settings import SETTINGS
from local_qwen import LOG


class PlayerDataTests(unittest.TestCase):
    def test_history_and_runner_log_share_the_private_settings_directory(self):
        self.assertEqual(HISTORY.parent, SETTINGS.parent)
        self.assertEqual(LOG.parent, SETTINGS.parent)

    def test_import_preserves_existing_history_and_never_repeats(self):
        row = {"mission": "move", "language": "JP", "passed": True, "status": "completed"}
        with tempfile.TemporaryDirectory() as folder:
            legacy = Path(folder) / "legacy.jsonl"
            history = Path(folder) / "private" / "history.jsonl"
            save_result(legacy, row)
            original_bytes = legacy.read_bytes()
            import_legacy_history(history, legacy)
            self.assertEqual(load_results(history), ([row], 0))
            save_result(history, dict(row, language="EN"))
            import_legacy_history(history, legacy)
            self.assertEqual(load_results(history), ([row, dict(row, language="EN")], 0))
            self.assertEqual(legacy.read_bytes(), original_bytes)

    def test_first_save_without_a_legacy_file_creates_the_data_directory(self):
        row = {"mission": "move", "language": "EN", "passed": True, "status": "completed"}
        with tempfile.TemporaryDirectory() as folder:
            history = Path(folder) / "private" / "history.jsonl"
            import_legacy_history(history, Path(folder) / "missing.jsonl")
            self.assertFalse(history.exists())
            save_result(history, row)
            self.assertEqual(load_results(history), ([row], 0))

    @unittest.skipUnless(os.name == "nt", "Windows uses no-overwrite rename")
    def test_import_on_windows_does_not_require_filesystem_hard_links(self):
        row = {"mission": "move", "language": "EN", "passed": True, "status": "completed"}
        with tempfile.TemporaryDirectory() as folder:
            legacy, history = (Path(folder) / name for name in ("old.jsonl", "new.jsonl"))
            save_result(legacy, row)
            with patch("missions.os.link", side_effect=OSError("Hard links unsupported")):
                import_legacy_history(history, legacy)
            self.assertEqual(load_results(history), ([row], 0))
