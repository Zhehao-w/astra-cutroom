"""No network or credentials. Simulate Drive's metadata and materialized files."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_intake
from test_intake import ff


class Cloud(unittest.TestCase):
    cli = test_intake.Intake.cli

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base/"创作"
        self.root.mkdir()
        self.inventory = self.root/"drive.json"
        self.snapshot = self.base/"备份.json"

    def save(self,*items):
        self.inventory.write_text(json.dumps(dict(files=items)),encoding="utf8")

    def test_portrait_requires_working_sface(self):
        with patch.object(sys,"path",[str(test_intake.CLI.parent),*sys.path]):
            import cloud
            import portrait
        checks = {k:{"status":"ok"} for k in ("JPEG","PNG","HEIF","landmarks","segments")}
        args = SimpleNamespace(profile="portrait",models=self.root,smoke=False,remote=False)
        with patch.object(cloud,"missing_modules",return_value={}), \
             patch.object(cloud.media,"doctor",return_value={"missing":[]}), \
             patch.object(portrait,"doctor",return_value={"checks":checks}):
            for status in ("missing","failed","review","ok"):
                checks["matching"] = {"status":status}
                with self.subTest(status=status):
                    self.assertEqual(cloud.check(args,self.root)["ready"],status=="ok")
            args.profile = "photo"
            checks["matching"] = {"status":"missing"}
            self.assertTrue(cloud.check(args,self.root)["ready"])

    def test_video_setup_and_disk_budget(self):
        setup = self.cli("cloud","setup","--smoke")
        self.assertTrue(setup["ready"])
        self.assertGreaterEqual(setup["resources"]["suggested_workers"],1)
        self.assertFalse((self.root/".venv-video").exists())
        a = dict(id="a",name="video.mov",size="750000")
        self.save(a,dict(a,id="b"),dict(a,id="c",size=1100000))
        result = self.cli("cloud","plan","--budget-mib","1","--reserve-mib","0")
        self.assertEqual(result["batches"],[["a"],["b"]])
        self.assertEqual(result["blocked"],["c"])
        self.assertFalse(result["fits_together"])
        low = self.cli("cloud","plan","--reserve-mib","999999999")
        self.assertEqual(low["blocked"],["a","b","c"])
        self.assertFalse(low["batches"])
        self.cli("cloud","plan","--reserve-mib","-1",fails=True)
        self.save(a,a)
        self.cli("cloud","plan",fails=True)
        self.save(dict(a,name="../bad.mov"))
        self.cli("cloud","plan",fails=True)

    def test_same_name_dedup_and_damage(self):
        temp = self.base/"download"
        temp.write_bytes(b"one")
        a = dict(id="a",name="同名.HEIC",size=3)
        md5 = hashlib.md5(b"one",usedforsecurity=False).hexdigest()
        self.save(dict(a,md5=md5),dict(a,id="b"),dict(a,id="c"))
        self.cli("cloud","stage","no",temp,fails=True)
        self.cli("cloud","stage","a",temp,"--reserve-mib","999999999",fails=True)
        first = self.cli("cloud","stage","a",temp)
        self.assertTrue(first["checked_against_inventory"])
        self.assertTrue(self.cli("cloud","stage","c",temp)["reused"])
        temp.write_bytes(b"two")
        self.cli("cloud","stage","a",temp,fails=True)
        self.cli("cloud","stage","c",temp,fails=True)
        second = self.cli("cloud","stage","b",temp)
        self.assertNotEqual(first["path"],second["path"])
        self.assertEqual((self.root/first["path"]).read_bytes(),b"one")
        self.assertEqual(len(self.cli("cloud","plan")["ready"]),3)
        (self.root/second["path"]).write_bytes(b"bad")
        self.assertEqual(self.cli("cloud","plan")["damaged"],["b"])
        self.cli("cloud","stage","b",temp,fails=True)
        self.assertEqual((self.root/second["path"]).read_bytes(),b"bad")
        self.assertEqual(temp.read_bytes(),b"two")

    def test_video_handoff(self):
        download = self.base/"original.mp4"
        ff("-f","lavfi","-i","color=blue:s=160x90:r=10:d=2","-c:v","libx264",download)
        self.save(dict(id="movie",name="旅途.MP4",size=download.stat().st_size))
        self.cli("cloud","stage","movie",download)
        self.cli("init","合成素材测试")
        key, = self.cli("scan",self.root/"media")["assets"]
        note = self.cli("note",key,"蓝色背景","--start","0","--end","1")
        plan = self.root/"plan.json"
        plan.write_text(json.dumps(dict(idea="测试",rhythm="短",sound="无声",
                                       shots=[dict(note=note["id"],reason="开场")])))
        self.cli("propose",plan)
        self.cli("review")
        report = self.cli("cloud","snapshot",self.snapshot)
        self.assertEqual(report["external"]["unmapped"],[])
        self.assertNotIn(str(self.root),self.snapshot.read_text(encoding="utf8"))
        self.cli("cloud","snapshot",self.snapshot,fails=True)
        self.root = self.base/"恢复"
        args = ["cloud","restore",self.snapshot,"--sha256"]
        self.cli(*args,"bad",fails=True)
        self.assertFalse(self.root.exists())
        restored = self.cli(*args,report["sha256"])
        self.assertEqual(restored["fetch"],["movie"])
        self.cli(*args,report["sha256"],fails=True)
        self.assertTrue(self.cli("status","--verify")["needs_rescan"])
        self.cli("cloud","stage","movie",download)
        status = self.cli("status","--verify")
        self.assertNotIn("needs_rescan",status)
        self.assertEqual(status["stage"],"awaiting_confirmation")
        self.assertTrue(status["assets"][key]["paths"][0].startswith(str(self.root)))
        self.assertTrue(self.cli("review")["evidence"])

    @unittest.skipUnless(importlib.util.find_spec("PIL"),"requires Pillow")
    def test_photos_handoff(self):
        from PIL import Image
        download = self.base/"input.png"
        Image.new("RGB",(120,80),(72,101,132)).save(download)
        item = dict(id="photo",name="图.png",size=download.stat().st_size)
        self.save(item)
        path = self.cli("cloud","stage","photo",download)["path"]
        plan = self.root/"photos.json"
        def recipe(name):
            plan.write_text(json.dumps(dict(items=[dict(id="p",source=name,crop=[1,1,41,51])])))
        recipe(str(download))
        self.cli("cloud","snapshot",self.snapshot,"--photos",fails=True)
        recipe(path)
        backup = self.cli("cloud","snapshot",self.snapshot,"--photos")
        self.root = self.base/"恢复"
        self.cli("cloud","restore",self.snapshot,"--sha256",backup["sha256"])
        self.assertEqual(self.cli("cloud","plan")["batches"],[["photo"]])
        self.cli("cloud","stage","photo",download)
        result = self.cli("photos",self.root/"photos.json",self.root/"output")
        self.assertEqual(result["results"]["p"]["output_size"],[40,50])
