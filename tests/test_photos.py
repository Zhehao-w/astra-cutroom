import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_intake import CLI

available = importlib.util.find_spec("PIL") is not None
if available:
    sys.path.insert(0,str(CLI.parent))
    from PIL import Image
    import photos
    sys.path.pop(0)


@unittest.skipUnless(available,"optional Pillow")
class Photos(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root/"原片.png"
        self.args = SimpleNamespace(plan=self.root/"plan.json",directory=self.root/"out",models=None)
        exif = Image.Exif()
        exif[274] = 6
        exif[315] = "private"
        img = Image.new("RGB",(80,64),(80,100,135))
        img.putpixel((0,0),(255,0,0))
        img.save(self.src,exif=exif,icc_profile=photos.SRGB.tobytes())
        self.item = dict(id="one",source=self.src.name)

    def run_plan(self,*items,**defaults):
        self.args.plan.write_text(json.dumps(dict(defaults=defaults,items=items)))
        return photos.batch(self.args)["results"]

    def test_orientation_metadata_and_reuse(self):
        original = self.src.read_bytes()
        run = self.run_plan(self.item)["one"]
        out = Path(run["file"])
        with Image.open(out) as im:
            self.assertEqual(im.size,(64,80))
            self.assertEqual(im.getpixel((63,0)),(255,0,0))
            self.assertFalse(im.getexif())
            self.assertIn("icc_profile",im.info)
        self.assertEqual(self.run_plan(self.item)["one"]["status"],"reused")
        out.write_bytes(b"corrupted")
        retry = self.run_plan(self.item)["one"]
        self.assertEqual(retry["status"],"created")
        self.assertNotEqual(out,Path(retry["file"]))
        self.assertEqual(out.read_bytes(),b"corrupted")
        self.assertEqual(original,self.src.read_bytes())

    def test_batch_override_and_retry(self):
        two = dict(self.item,id="two",grade={"exposure":0},crop=[0,0,40,60])
        missing = dict(id="missing",source="later.png")
        style = dict(grade=dict(exposure=.6))
        result = self.run_plan(self.item,missing,two,**style)
        self.assertEqual(result["missing"]["status"],"failed")
        with Image.open(result["one"]["file"]) as a, Image.open(result["two"]["file"]) as b:
            self.assertGreater(a.getpixel((5,5))[0],b.getpixel((5,5))[0])
            self.assertEqual(b.size,(40,60))
        (self.root/"later.png").write_bytes(self.src.read_bytes())
        two["format"] = "jpg"
        again = self.run_plan(self.item,missing,two,**style)
        self.assertEqual([i["status"] for i in again.values()],["reused","created","created"])
        self.assertTrue(Path(result["two"]["file"]).exists())

    def test_alpha_bit_depth_and_binding(self):
        Image.new("RGBA",(32,32),(10,8,7,31)).save(self.root/"a.png")
        Image.new("I;16",(32,32)).save(self.root/"deep.png")
        a = dict(id="a",source="a.png")
        items = [a,dict(a,id="loss",format="jpg"),dict(id="deep",source="deep.png"),
                 dict(self.item,faces=[1],size=960,boxes={"1":[0,0,40,40]},sha256="wrong",controls=dict(light=.5)),
                 dict(self.item,id="bad",crop=[0,0,81,81])]
        result = self.run_plan(*items)
        self.assertEqual(sum(r["status"]=="failed" for r in result.values()),4)
        self.assertIn("source changed",result["one"]["error"])
        with Image.open(result["a"]["file"]) as im:
            self.assertEqual(im.getpixel((0,0))[3],31)
        with self.assertRaises(ValueError):
            self.run_plan(a,a)

    def test_partial_cli_and_no_face_default(self):
        items = [self.item,dict(id="missing",source="bad")]
        self.args.plan.write_text(json.dumps(dict(defaults=dict(controls={"jaw":.5}),items=items)))
        result = subprocess.run([sys.executable,CLI,"photos",self.args.plan,self.args.directory],
                                capture_output=True)
        self.assertEqual(result.returncode,1)
        report = json.loads(result.stdout)
        self.assertEqual(report["failed"],1)
        self.assertEqual(report["results"]["one"]["faces"],[])
        self.assertTrue(Path(report["report"]).is_file())

    @unittest.skipUnless(importlib.util.find_spec("pillow_heif"),"optional HEIF")
    def test_heic_and_gain_map_policy(self):
        result = self.run_plan(dict(self.item,format="heic"))["one"]
        with Image.open(result["file"]) as im:
            self.assertEqual(im.size,(64,80))
            self.assertFalse(im.getexif())
        with Image.open(self.src) as src:
            src.info["aux"] = {"aux:hdrgainmap":[1]}
            with patch.object(Image,"open",return_value=src):
                with self.assertRaisesRegex(ValueError,"gain map"):
                    photos.decode(self.src,False)

    @unittest.skipUnless(importlib.util.find_spec("cv2") and importlib.util.find_spec("numpy"),
                         "optional portrait packages")
    def test_mapping_from_preview_and_wrong_subject(self):
        sys.path.insert(0,str(CLI.parent))
        try:
            import numpy as np
            import face_analysis
            import retouch
        finally:
            sys.path.pop(0)
        box = [20,10,90,95]
        def analysis(*args,on_frame,**kwargs):
            on_frame(dict(size=[160,120]),None,
                     [dict(track=1,box=box,points=np.full((478,2),30,np.float32),
                           skin=np.ones((120,160),np.uint8)*255)])
        self.args.models = self.root
        Image.new("RGB",(640,480)).save(self.src)
        item = dict(self.item,faces=[1],sha256=photos.media.digest(self.src),size=320,
                    boxes={"1":box},controls=dict(light=.5))
        with patch.object(face_analysis,"analyze",analysis), patch.object(retouch,"process",
                side_effect=lambda image,*args:image) as render:
            self.assertEqual(self.run_plan(item)["one"]["status"],"created")
            mapped = render.call_args.args[1][0]
            self.assertEqual(mapped["box"],[80,40,360,380])
            self.assertEqual(mapped["skin"].shape,(480,640))
            self.assertEqual(mapped["points"][0,0],121.5)
            item["boxes"] = {"1":[100,10,158,95]}
            self.assertIn("location changed",self.run_plan(item)["one"]["error"])
            render.assert_called_once()
