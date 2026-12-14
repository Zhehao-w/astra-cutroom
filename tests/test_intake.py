"""Run with python -m unittest discover -s tests from the repository root."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / "scripts/cutroom.py"


def ff(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *args], check=True)


class Intake(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = self.root / "候选 素材"
        self.src.mkdir()
        self.movie = self.src / "动作.mkv"
        ff("-f", "lavfi", "-i", "color=c=blue:s=160x90:r=10:d=3",
           "-f", "lavfi", "-i", "anullsrc=d=3", "-vf",
           "drawbox=enable='between(t,1,1.3)':color=white:w=100:h=80:t=fill",
           "-c:v", "ffv1", "-c:a", "pcm_s16le", self.movie)
        self.cli("init", "给我一个短片方案")
        self.key, = self.cli("scan", self.src)["assets"]
        self.state = self.root / ".cutroom/state.json"

    def cli(self, *args, fails=False):
        r = subprocess.run([sys.executable, CLI, "-p", self.root, *args],
                           capture_output=True)
        if fails:
            self.assertEqual(r.returncode, 1)
            return json.loads(r.stderr)["error"]
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def draft(self):
        n = self.cli("note", self.key, "蓝底突然闪白", "--start", "1", "--end", "1.3")
        f = self.root / "plan.json"
        f.write_text(json.dumps(dict(idea="先静后动", rhythm="闪白时停顿", sound="留白",
                                     shots=[dict(note=n["id"], reason="短动作转折")])))
        return f

    def test_gate(self):
        f = self.draft()
        self.cli("propose", f)
        evidence = self.cli("review")["evidence"][0]
        self.assertTrue(Path(evidence["media"]["file"]).is_file())
        self.assertEqual(self.cli("status")["stage"], "awaiting_confirmation")
        self.cli("decide", "1", "revise", "保留现场感")
        self.cli("propose", f)
        self.cli("decide", "1", "approve", "过期", fails=True)
        self.cli("decide", "2", "trial", "试剪", fails=True)
        self.cli("decide", "2", "trial", "试剪开头", "--scope", "开头")
        self.assertEqual(self.cli("status")["stage"], "trial_only")
        self.cli("decide", "2", "approve", "同意第二版")
        self.assertEqual(self.cli("status")["stage"], "approved")
        self.cli("propose", f)
        self.assertEqual(self.cli("status")["stage"], "awaiting_confirmation")

    def test_damage_and_resume(self):
        args = ("sheet", self.key[:10], "--count", "2")
        path = Path(self.cli(*args)["file"])
        self.assertTrue(self.cli(*args)["reused"])
        path.write_bytes(b"broken")
        self.assertFalse(self.cli(*args)["reused"])
        state = json.loads(self.state.read_bytes())
        task, = state["tasks"].values()
        task["status"] = "running"
        self.state.write_text(json.dumps(state))
        self.assertTrue(self.cli("status")["retry"])
        self.assertFalse(self.cli(*args)["reused"])
        self.assertFalse(self.cli("status")["retry"])
        self.assertFalse(self.cli("clean", "--limit-mib", "0")["applied"])
        self.assertTrue(path.exists())
        self.cli("clean", "--limit-mib", "0", "--apply")
        self.assertFalse(path.exists())
        self.assertTrue(self.movie.exists())
        self.assertTrue(self.state.exists())

    def test_relocate_replace(self):
        f = self.draft()
        self.cli("propose", f)
        new_root = self.src.rename(self.root / "moved")
        self.assertTrue(self.cli("status", "--verify")["needs_rescan"])
        self.assertEqual(self.cli("scan", new_root)["stage"], "awaiting_confirmation")
        ff("-f", "lavfi", "-i", "color=red:d=1", new_root / self.movie.name)
        self.cli("decide", "1", "approve", "同意", fails=True)
        result = self.cli("scan", new_root)
        self.assertNotIn(self.key, result["assets"])
        self.assertIsNone(self.cli("status")["active"])
        self.assertEqual(self.cli("search"), [])
        self.cli("propose", f, fails=True)

    def test_index(self):
        shutil.copy(self.movie, self.src / "重复.mkv")
        (self.src / "坏文件.mov").write_bytes(b"broken")
        scan = self.cli("scan", self.src)
        self.assertEqual(len(scan["issues"]), 1)
        self.assertEqual(len(scan["assets"][self.key]["paths"]), 2)
        self.cli("note", self.key, "无效", "--end", "55", fails=True)
        self.draft()
        self.assertEqual(self.cli("search", "闪白")[0]["start"], 1)
        self.assertLess(float(self.cli("audio", self.key)["analysis_copy_db"]["max_volume"]), -80)
        self.assertFalse(self.cli("search", "对白"))

    def test_still_audio(self):
        ff("-f", "lavfi", "-i", "color=green", "-frames:v", "1", self.src / "图.png")
        ff("-f", "lavfi", "-i", "sine=duration=1", self.src / "音.wav")
        assets = self.cli("scan", self.src)["assets"]
        by_kind = {a["kind"]: k for k, a in assets.items()}
        self.assertEqual(self.cli("sheet", by_kind["image"])["requested_seconds"], [0])
        self.cli("audio", by_kind["image"], fails=True)
        self.cli("sheet", by_kind["audio"], fails=True)
        f = self.root / "words.json"
        f.write_text(json.dumps([dict(start=0, end=0.6, text="测试中文")]))
        self.cli("transcript", by_kind["audio"], f)
        self.assertEqual(self.cli("search", "中文")[0]["kind"], "transcript")
        self.assertFalse(self.cli("doctor")["missing"])

    def test_partial_scan_and_missing_source(self):
        self.cli("propose", self.draft())
        state = json.loads(self.state.read_bytes())
        state.update(stage="scanning", before_scan="awaiting_confirmation",
                     scan_target=str(self.src), scanned=state["assets"])
        self.state.write_text(json.dumps(state))
        self.assertIn("resume_scan", self.cli("status"))
        self.cli("decide", "1", "approve", "同意", fails=True)
        self.assertEqual(self.cli("scan", self.src)["stage"], "awaiting_confirmation")
        self.movie.unlink()
        self.cli("decide", "1", "approve", "同意", fails=True)
        self.assertEqual(self.cli("scan", self.src)["stage"], "intake")

    def test_silence_and_mock_asr(self):
        # Test the adapter without downloading an engine or weights.
        from unittest.mock import patch
        sys.path.insert(0, str(CLI.parent))
        self.addCleanup(sys.path.pop, 0)
        import cutroom
        model = self.root / "fixture.bin"
        model.write_bytes(b"fixture")
        self.assertEqual(self.cli("transcribe", self.key, "--model", model)["segments"], [])
        ff("-f", "lavfi", "-i", "sine=duration=2", self.src / "tone.wav")
        assets = self.cli("scan", self.src)["assets"]
        tone = next(k for k, a in assets.items() if a["kind"] == "audio")
        self.cli("audio", tone, "--start", "0.5")
        args = cutroom.parser().parse_args(["-p", str(self.root), "transcribe", tone,
                                            "--model", str(model), "--start", "0.5"])
        def fake(*argv, **kwargs):
            Path(str(argv[-1]) + ".json").write_text(json.dumps({"transcription": [
                {"offsets": {"from": 100, "to": 600}, "text": "测试"}]}))
        import media
        original = media.run
        def intercept(*argv, **kwargs):
            if argv[0] == sys.executable:
                return fake(*argv, **kwargs)
            return original(*argv, **kwargs)
        with patch("shutil.which", return_value=sys.executable), patch("media.run", intercept):
            self.assertEqual(cutroom.main(args)["segments"][0]["start"], 0.6)
            self.assertTrue(cutroom.main(args)["reused"])
        self.assertEqual(len(self.cli("search", "测试")), 1)

    def test_last_frame_and_failed_task(self):
        frame = self.cli("sheet", self.key, "--start", "2.99", "--count", "1")
        self.assertTrue(Path(frame["file"]).is_file())
        self.cli("sheet", self.key, "--count", "0", fails=True)
        self.assertEqual(self.cli("status")["retry"][0]["count"], 0)

    def test_incomplete_proposal(self):
        self.cli("init", "不能覆盖", fails=True)
        f = self.draft()
        data = json.loads(f.read_bytes())
        data["shots"][0]["note"] = "不存在"
        f.write_text(json.dumps(data))
        self.cli("propose", f, fails=True)
        self.assertEqual(self.cli("status")["stage"], "analysis")
        self.cli("decide", "1", "approve", "没有方案", fails=True)

    def test_doctor_smoke(self):
        info = self.cli("doctor","--smoke")
        self.assertEqual(info["smoke"]["libx264"]["status"],"ok")
        for key in ("h264_nvenc","h264_videotoolbox"):
            self.assertIn(info["smoke"][key]["status"],("ok","failed","unavailable"))
