import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_intake import CLI

available = all(importlib.util.find_spec(k) for k in ("PIL","cv2","numpy"))
if available:
    sys.path.insert(0,str(CLI.parent))
    import numpy as np
    from PIL import Image
    import photo_edit as pe
    import photos
    import grade
    sys.path.pop(0)


@unittest.skipUnless(available,"optional photo packages")
class PhotoEdit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root/"原片.png"
        self.img = np.random.default_rng(7).integers(90,165,(70,110,3),dtype=np.uint8)
        Image.fromarray(self.img).save(self.src)
        self.plan = self.root/"plan.json"

    def cli(self,*items,failed=0):
        data = [dict(id=str(i),source=self.src.name,**item) for i,item in enumerate(items)]
        self.plan.write_text(json.dumps(dict(items=data)))
        result = subprocess.run([sys.executable,CLI,"photos",self.plan,self.root/"out"],capture_output=True)
        self.assertEqual(result.returncode,int(bool(failed)),str(result.stderr)+str(result.stdout))
        report = json.loads(result.stdout)
        self.assertEqual(report["failed"],failed,report)
        return list(report["results"].values())

    def test_srgb_legacy_and_reuse(self):
        Image.new("RGB",(110,70),(128,)*3).save(self.src)
        digest = photos.media.digest(self.src)
        item = dict(grade=dict(exposure=1))
        edit = dict(item,edit=dict(review=[[2,3,12,14]]))
        old,new = self.cli(item,edit)
        for result,expected in ((old,184),(new,176)):
            with Image.open(result["file"]) as im:
                self.assertEqual(im.getpixel((0,0))[0],expected)
        folder = Path(new["file"]).parent
        with Image.open(folder/"review-1.png") as im:
            self.assertEqual(im.size,(20,11))
            self.assertEqual(im.getpixel((0,0))[0],128)
        self.assertEqual(self.cli(item,edit)[1]["status"],"reused")
        (folder/"review-1.png").unlink()
        self.assertEqual(self.cli(item,edit)[1]["status"],"created")
        self.assertEqual(photos.media.digest(self.src),digest)

    def test_masks_and_invalidation(self):
        mask = self.root/"mask.png"
        Image.new("L",(110,70),255).save(mask)
        spec = dict(intersect=[dict(png=mask.name),dict(box=[15,10,80,60]),
                               dict(ellipse=[20,20,50,50],invert=True)],feather=3)
        item = dict(edit=dict(layers=[dict(mask=spec,grade=dict(exposure=1))]))
        out, = self.cli(item)
        with Image.open(out["file"]) as im:
            pixels = np.array(im)
        self.assertTrue(np.array_equal(pixels[35,35],self.img[35,35]))
        self.assertTrue(np.array_equal(pixels[:10],self.img[:10]))
        self.assertTrue((pixels[45,60]>self.img[45,60]).all())
        Image.new("L",(110,70),128).save(mask)
        self.assertEqual(self.cli(item)[0]["status"],"created")
        for shape in [dict(linear=[0,0,100,0]),dict(radial=[0,0,45,45]),dict(luma=[15,235]),
                      dict(color=[128,120,100,55]),dict(polygon=[[1,1],[5,1],[5,8]])]:
            self.assertTrue(pe.selection(shape,self.img,self.root).any())

    def test_detail_color_and_repair(self):
        rgb = self.img.copy()
        pe.detail(rgb,dict(luma=.9,chroma=.9))
        self.assertLess(rgb.std(),self.img.std())
        (self.root/"style.cube").write_bytes(grade.cube({},3))
        Image.new("RGB",(110,70),(160,140,115)).save(self.root/"warm.png")
        opts = dict(neutral=[10,10,22,22],reference="warm.png",cube="style.cube",
                    detail=dict(texture=.2,clarity=.1,sharpen=.5,dehaze=.1),
                    layers=[dict(mask=dict(ellipse=[22,15,30,24]),heal=3,opacity=.8)])
        look = dict(hsl=[dict(hue=100,width=40,shift=10)],skin=.6,whites=-.2,
                    curves=dict(rgb=[[0,0],[1,.98]]),split=dict(shadows=[.01,0,-.02]))
        out, = self.cli(dict(edit=opts,grade=look))
        self.assertGreater(out["linear_gains"][0],out["linear_gains"][2])
        self.cli(dict(edit=dict(geometry=dict(corners=[[0,0]]*4))),
                 dict(edit=dict(layers=[dict(mask=dict(box=[0,0,110,70]),heal=1)])),
                 dict(people={"1":dict(shine=.3)}),failed=3)

    def test_protected_portrait_detail(self):
        before = Image.fromarray(self.img)
        painted = Image.new("RGB",before.size)
        edit = dict(protect=dict(box=[10,10,20,20]))
        out = np.asarray(pe.develop(painted,edit,{},self.root,photos.decode,{},before))
        self.assertTrue(np.array_equal(out[10:20,10:20],self.img[10:20,10:20]))
        self.assertFalse(out[:10].any())

    def test_framing(self):
        image = Image.fromarray(self.img)
        turned = pe.geometry(image,dict(rotate=90))
        self.assertTrue(np.array_equal(np.asarray(turned),np.rot90(self.img)))
        for angle in (0,3,89,-30):
            out = pe.geometry(image,dict(rotate=angle,radial=.12,flip="horizontal",
                               corners=[[0,0],[109,2],[105,69],[3,69]],aspect=[1,1],anchor=[0,1]))
            self.assertEqual(out.width,out.height)
            self.assertGreater(out.width,32)
            self.assertGreater(np.asarray(out).min(),0)

    def test_patch_roundtrip_and_binding(self):
        source = self.src.read_bytes()
        spec = dict(mode="prepare",mask=dict(box=[20,12,45,35],feather=3),
                    protect=dict(box=[25,15,29,19]),padding=10)
        item = dict(edit=dict(geometry=dict(flip="horizontal"),review=[]),patch=spec)
        prep, = self.cli(item)
        self.assertEqual(prep["patch"]["box"],[10,2,55,45])
        folder = Path(prep["file"]).parent
        for name in ("input.png","mask.png","selection.png","review-0.png"):
            self.assertTrue((folder/name).is_file())
        with Image.open(folder/"input.png") as im:
            self.assertEqual(im.size,(45,43))
            self.assertFalse(im.getexif())
        reused, = self.cli(item)
        self.assertEqual(reused["patch"],prep["patch"])
        self.assertEqual(reused["status"],"reused")
        binding = prep["patch"]["binding"]
        candidate = self.root/"generated.png"
        Image.new("RGB",(45,43),(255,0,0)).save(candidate)
        apply = dict(spec,mode="apply",candidate=candidate.name,binding=binding)
        job = dict(item,patch=apply)
        output, = self.cli(job)
        with Image.open(output["file"]) as im:
            pixels = np.array(im)
        with Image.open(folder/"mask.png") as im:
            mask = np.zeros(self.img.shape[:2],np.uint8)
            mask[2:45,10:55] = np.asarray(im)
        self.assertEqual(mask[16,26],0)
        self.assertTrue(np.array_equal(pixels[mask==0],self.img[:,::-1][mask==0]))
        self.assertTrue((pixels[mask==255]==[255,0,0]).all())
        self.assertTrue((pixels[mask==85,0]<255).all())
        self.assertTrue((Path(output["file"]).parent/"patch-review.png").is_file())
        self.assertEqual(self.src.read_bytes(),source)
        Image.new("RGB",(45,43),(0,195,0)).save(candidate)
        changed, = self.cli(job)
        self.assertNotEqual(output["file"],changed["file"])
        self.assertNotEqual(output["patch"]["candidate_sha256"],changed["patch"]["candidate_sha256"])
        stale,wrong,lossy,empty = self.cli(dict(job,grade=dict(exposure=.2)),
            dict(job,patch=dict(apply,padding=8)),dict(job,format="jpg"),
            dict(job,patch=dict(spec,mask=dict(box=[0,0,110,70]),protect=dict(box=[0,0,110,70]))),
            failed=4)
        for result in (stale,wrong):
            self.assertIn("binding",result["error"])
        self.assertIn("PNG",lossy["error"])
        self.assertIn("partial",empty["error"])

    def test_patch_expand_and_align(self):
        prep = dict(mode="prepare",expand=[7,3,4,6])
        result, = self.cli(dict(patch=prep))
        spec = dict(prep,mode="apply",binding=result["patch"]["binding"],candidate="patch.png")
        Image.new("RGB",(242,158),(11,22,33)).save(self.root/"patch.png")
        bad,ok,offset = self.cli(dict(patch=spec),dict(patch=dict(spec,resize=True)),
                               dict(patch=dict(spec,resize=True,offset=[1,1])),failed=2)
        self.assertIn("context size",bad["error"])
        self.assertIn("uncovered",offset["error"])
        with Image.open(ok["file"]) as im:
            self.assertEqual(im.size,(121,79))
            self.assertTrue(np.array_equal(np.array(im)[3:73,7:117],self.img))
            self.assertEqual(im.getpixel((0,0)),(11,22,33))

    def test_patch_color_ring_and_reject_implicit(self):
        Image.new("RGB",(110,70),(140,120,100)).save(self.src)
        Image.new("RGB",(110,70),(110,100,90)).save(self.root/"patch.png")
        prep = dict(mode="prepare",mask=dict(box=[20,25,50,50]))
        result, = self.cli(dict(patch=prep))
        spec = dict(prep,mode="apply",binding=result["patch"]["binding"],candidate="patch.png",
                    offset=[1,-1],match=.5,opacity=.8)
        good,_,_,_,_ = self.cli(dict(patch=spec),dict(patch=dict(prep,candidate="patch.png")),
                  dict(patch=dict(spec,binding=None)),dict(patch=dict(prep,mask=dict(box=[0,0,110,70]))),
                  dict(patch=dict(prep,expand=[1,1,1,1])),failed=4)
        with Image.open(good["file"]) as im:
            self.assertEqual(im.getpixel((30,30)),(128,112,96))
            self.assertEqual(im.getpixel((0,0)),(140,120,100))
