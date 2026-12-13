import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_intake import CLI

sys.path.insert(0,str(CLI.parent))
available = all(importlib.util.find_spec(p) for p in ("PIL","cv2","numpy"))
if available:
    import retouch as r
    import numpy as np
    from PIL import Image
sys.path.pop(0)


@unittest.skipUnless(available, "optional portrait packages")
class Retouch(unittest.TestCase):
    def setUp(self):
        self.base = np.random.default_rng(42).integers(110,200,(160,320,3),dtype=np.uint8)
        self.faces = []
        for key,cx in enumerate((80,240),1):
            pts = np.tile([cx,80],(478,1))
            pts[[10,152,234,454]] = [[cx,20],[cx,140],[cx-54,80],[cx+54,80]]
            pts[[172,397]] = [[cx-40,111],[cx+40,111]]
            for side,eye in zip((-1,1),r.EYES):
                pts[list(eye)] = [cx+side*23,60]
            skin = np.zeros((160,320),np.uint8)
            skin[25:135,cx-47:cx+47] = 255
            skin[53:67,cx-38:cx+38] = 0
            self.faces.append(dict(track=key,points=pts.tolist(),skin=skin,
                                   review=False,box=[cx-54,20,cx+54,140]))

    def test_bypass_and_protection(self):
        original = self.base.copy()
        zero = {key:0 for key in r.profiles.CONTROLS}
        self.assertTrue(np.array_equal(r.process(self.base,self.faces,{1,2},zero),original))
        out = r.process(self.base,self.faces,{1},dict(light=.7,smooth=.6,under_eye=.5))
        change = np.any(out!=original,axis=2)
        self.assertTrue(change.any())
        self.assertFalse(change[self.faces[0]["skin"]==0].any())
        self.assertTrue(np.array_equal(self.base,original))

    def test_geometry_and_isolation(self):
        for key in ("eyes","nose","jaw"):
            plus,minus = [r.process(self.base,self.faces,{2},{key:v}) for v in (1,-1)]
            self.assertFalse(np.array_equal(plus,minus),key)
            self.assertTrue(np.array_equal(plus[:,:180],self.base[:,:180]))
            self.assertTrue(np.array_equal(minus[:20],self.base[:20]))

    def test_uncertain_and_missing(self):
        with self.assertRaises(ValueError):
            r.process(self.base,self.faces,{3},{})
        self.faces[1]["review"] = True
        with self.assertRaises(ValueError):
            r.process(self.base,self.faces,{2},{})
        self.faces[1]["box"] = self.faces[0]["box"]
        with self.assertRaises(ValueError):
            r.process(self.base,self.faces,{1},{"light":.2})

    def test_interior_feather(self):
        mask = self.faces[0]["skin"]
        fade = r.feather(mask,10)
        self.assertEqual(fade[80,32],0)
        self.assertTrue(0<fade[80,33]<fade[80,36]<fade[80,50])
        self.assertEqual(fade[80,50],1)

    def test_plan_and_file_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            photo = root/"test.png"
            exif = Image.Exif()
            exif[315] = "private"
            Image.fromarray(self.base).save(photo,exif=exif)
            before = photo.read_bytes()
            plan = root/"plan.json"
            variants = r.profiles.variants_for({"light":.2},{"smooth":.45})
            plan.write_text(json.dumps({"options":variants}))
            args = SimpleNamespace(photo=photo,models=root,directory=root/"out",face=[1],
                                   compare=True,size=960,look=plan)
            def analyze(src,models,cache,*args,**kwargs):
                cache.mkdir()
                items = []
                for f in self.faces:
                    row = f.copy()
                    row["mask"] = str(f["track"])+".png"
                    Image.fromarray(row.pop("skin")).save(cache/row["mask"])
                    items.append(row)
                (cache/"frames.jsonl").write_text(json.dumps(dict(faces=items,size=[320,160])))
            with patch.object(r.face_analysis,"analyze",analyze):
                result = r.preview(args)
                self.assertEqual(result["variants"],variants)
                self.assertEqual(photo.read_bytes(),before)
                self.assertEqual(len(list(args.directory.glob("*.png"))),4)
                with Image.open(args.directory/"proposed.png") as out:
                    self.assertFalse(out.getexif())
                    self.assertIn("icc_profile",out.info)
                    self.assertTrue(np.array_equal(np.array(out)[:,160:],self.base[:,160:]))
                with self.assertRaises(ValueError):
                    r.preview(args)
            plan.write_text(json.dumps({"options":[dict(label="../escape",controls={})]}))
            with self.assertRaises(ValueError):
                r.load_variants(plan,True)
