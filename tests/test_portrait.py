import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_intake import CLI


class Portrait(unittest.TestCase):
    def check_cli(self, *args):
        return json.loads(subprocess.check_output(
            [sys.executable, CLI, "portrait-doctor", *args]))["checks"]

    def test_offline_default(self):
        result = self.check_cli()
        for kind in ("landmarks", "matching", "segments"):
            self.assertEqual(result[kind]["status"], "not_requested")

    def test_reject_unknown_weights_before_loading(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"face_landmarker.task"
            path.write_bytes(b"broken")
            result = self.check_cli("--models", directory)
            self.assertIn("SHA-256", result["landmarks"]["error"])
            self.assertEqual(result["matching"]["status"], "missing")
            self.assertEqual(result["segments"]["status"], "missing")
            self.assertEqual(list(path.parent.iterdir()), [path])

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "optional photo engine")
    def test_metadata(self):
        result = self.check_cli()
        for fmt in ("JPEG", "PNG"):
            self.assertEqual(result[fmt]["status"], "ok", result[fmt])
