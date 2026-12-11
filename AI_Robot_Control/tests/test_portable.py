import hashlib
from importlib.metadata import Distribution
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from build_portable import add_distribution, add_runner_archive


class PortableBuildTests(unittest.TestCase):
    def test_runner_rejects_bad_digest_and_copies_only_allowlisted_files(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "runtime.zip"
            with ZipFile(source, "w") as archive:
                archive.writestr("llama-server.exe", b"runner")
                archive.writestr("other.exe", b"unused executable")
                archive.writestr("mission_results.jsonl", b"private history")
            expected = hashlib.sha256(source.read_bytes()).hexdigest()
            with ZipFile(Path(folder) / "result.zip", "w") as result:
                with self.assertRaisesRegex(ValueError, "SHA256"):
                    add_runner_archive(result, source, "wrong", ("llama-server.exe",))
                add_runner_archive(result, source, expected, ("llama-server.exe",))
                self.assertEqual(result.namelist(), ["AI_Robot_Control/runtime/llama-server.exe"])

    def test_distribution_uses_record_and_skips_external_scripts_and_other_packages(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            site = root / "site-packages"
            info = site / "example-1.dist-info"
            info.mkdir(parents=True)
            (info / "METADATA").write_text("Name: example\nVersion: 1\n", encoding="utf-8")
            (info / "RECORD").write_text(
                "example.py,,\n../script.py,,\nexample-1.dist-info/METADATA,,\n", encoding="utf-8")
            (site / "example.py").write_text("# package", encoding="utf-8")
            (site / "decoy.py").write_text("# unrelated", encoding="utf-8")
            (root / "script.py").write_text("# script", encoding="utf-8")
            with ZipFile(root / "result.zip", "w") as result:
                add_distribution(result, Distribution.at(info))
                self.assertCountEqual(result.namelist(), [
                    "python/Lib/site-packages/example.py",
                    "python/Lib/site-packages/example-1.dist-info/METADATA",
                ])
