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
            theta = np.linspace(-np.pi/2,np.pi/2,21)
            pts[list(r.contour.ARC)] = np.c_[cx+54*np.sin(theta),80+60*np.cos(theta)].round()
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

    def test_reference_free_color_and_rolloff(self):
        original = np.full_like(self.base,[195,161,128])
        original[95:100] = 250
        original[105:110] = 12
        original[112:115] = [180,155,170]
        def apply(**settings):
            return r.process(original,self.faces,{1,2},{},{"1":{"controls":settings}})
        clean = apply(deyellow=1)
        self.assertGreater(clean[80,80,2],145)
        np.testing.assert_array_equal(clean[113,80],original[113,80])
        rosy = apply(rosy=1)
        self.assertGreater(rosy[80,80,0],195)
        self.assertLess(rosy[80,80,1],161)
        for corrected in (clean,rosy):
            change = corrected[80,80].astype(float)-original[80,80]
            self.assertLess(abs(change @ [.299,.587,.114]),1)
        bright = apply(radiance=1)
        self.assertGreater(bright[80,80,0],215)
        self.assertLess(bright[96,80,0],255)
        out = apply(deyellow=.6,rosy=.5,radiance=.5,evenness=.8)
        np.testing.assert_array_equal(out[107],original[107])
        protected = self.faces[0]["skin"]==0
        np.testing.assert_array_equal(out[protected],original[protected])
        for key in ("deyellow","rosy","radiance","evenness"):
            with self.assertRaises(ValueError):
                apply(**{key:1.1})

    def test_evenness_preserves_detail_and_excludes_protected_colors(self):
        original = np.full_like(self.base,[178,152,135])
        original[:,::2] += 6
        original[78:83,78:83,1] -= 18
        def apply():
            return r.process(original,self.faces,{1},{"evenness":1})
        out = apply()
        self.assertGreater(out[80,80,1],original[80,80,1]+4)
        self.assertGreaterEqual(int(out[90,80,0])-out[90,81,0],5)
        protected = self.faces[0]["skin"]==0
        original[protected] = [0,255,0]
        np.testing.assert_array_equal(apply()[~protected],out[~protected])

    def test_per_person_skin_highlights(self):
        original = np.full_like(self.base,235)
        people = {"1":{"shine":.8},"2":{"controls":{"light":0}}}
        out = r.process(original,self.faces,{1,2},{"light":.1},people)
        self.assertLess(out[80,80,0],235)
        self.assertTrue(np.array_equal(out[:,160:],original[:,160:]))
        self.assertTrue(np.array_equal(out[60,80],original[60,80]))

    def test_geometry_and_isolation(self):
        for key in ("eyes","nose","jaw"):
            plus,minus = [r.process(self.base,self.faces,{2},{key:v}) for v in (1,-1)]
            self.assertFalse(np.array_equal(plus,minus),key)
            self.assertTrue(np.array_equal(plus[:,:180],self.base[:,:180]))
            self.assertTrue(np.array_equal(minus[:20],self.base[:20]))

    def contour_field(self, pts, **params):
        return r.contour.field(pts,dict.fromkeys(r.contour.SHAPE,0.) | params,
                               (160,160),108.,np.float32([1,0]),np.float32([0,1]))

    def test_jaw_arc_and_guards(self):
        pts = np.float32(self.faces[0]["points"])
        pts[[61,291]] = [(52,114),(108,114)]
        idx = tuple(pts[list(r.contour.ARC)].astype(int).T[::-1])
        for sign in (1,-1):
            flow = self.contour_field(pts,jaw=sign*.58)
            delta = flow[idx]
            self.assertLess(sign*delta[5,0],-1)
            np.testing.assert_allclose(delta[:,0],-delta[::-1,0],atol=.01)
            self.assertLess(np.linalg.norm(delta[10]),.1)
            self.assertFalse(flow[114,52:109].any())
            self.assertFalse(flow[:, :18].any())
            self.assertFalse(flow[[0,-1]].any())

    def test_lower_face_controls(self):
        pts = np.float32(self.faces[0]["points"])
        idx = tuple(pts[list(r.contour.ARC)].astype(int).T[::-1])
        peaks = []
        for name in ("cheek","jaw_angle","chin_width"):
            dx = self.contour_field(pts,**{name:1})[idx][:10,0]
            peaks.append(np.argmin(dx))
            self.assertLess(dx.min(),-.3)
        self.assertTrue(peaks[0]<peaks[1]<peaks[2],peaks)
        for sign in (-1,1):
            self.assertLess(sign*self.contour_field(pts,chin_length=sign)[140,80,1],-.5)
        strong = self.contour_field(pts,**dict.fromkeys(r.contour.SHAPE,1))
        gy,gx = np.gradient(strong,axis=(0,1))
        self.assertLessEqual(float(np.sqrt((gx*gx+gy*gy).sum(axis=2)).max()),.521)

    def test_pose_and_bad_contours(self):
        pts = np.float32(self.faces[0]["points"])
        pts[1,0] += 22
        flow = self.contour_field(pts,jaw=.6)
        self.assertGreater(abs(flow[122,42,0]),abs(flow[122,118,0]))
        pts[1,0] += 90
        with self.assertRaisesRegex(ValueError,"extreme pose"):
            self.contour_field(pts,jaw=.6)
        pts[152] = pts[148]
        with self.assertRaisesRegex(ValueError,"unreliable"):
            self.contour_field(pts,jaw=.6)
        flow[10,10,0] = np.nan
        with self.assertRaisesRegex(ValueError,"invalid contour"):
            r.contour.checked(flow,pts[list(r.contour.ARC)])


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
            variants = r.profiles.variants_for({"light":.2},{"smooth":.45,"evenness":.5,
                                                "rosy":.5,"deyellow":.4,"radiance":.3})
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
