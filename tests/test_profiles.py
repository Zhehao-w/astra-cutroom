import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_intake import CLI

sys.path.insert(0,str(CLI.parent))
import profiles
import cutroom
sys.path.pop(0)


class Profiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.vault = self.home/"private"
        self.look = self.home/"look.json"
        profiles.write_look(self.look,{"smooth":.3,"light":.1,"warmth":-.2})
        self.run_cmd("init")
        self.run_cmd("create","甲")
        self.vec = [1.]+[0.]*127

    def run_cmd(self,*args):
        params = ["profile","--vault",str(self.vault),*map(str,args)]
        return cutroom.main(cutroom.parser().parse_args(params))

    def calibrate(self,*args):
        choice = self.run_cmd("plan","甲","--look",self.look,*args)["options"][1]["choice"]
        self.run_cmd("confirm","甲",choice,"--look",self.look,*args)
        return choice

    def test_plan_confirm_override(self):
        with self.assertRaises(ValueError):
            self.run_cmd("show","甲")
        path = self.vault/profiles.FILE
        original = path.read_bytes()
        choices = self.run_cmd("plan","甲","--look",self.look)["options"]
        self.assertEqual(len(choices),3)
        self.assertEqual(path.read_bytes(),original)
        self.assertEqual(choices[0]["controls"]["warmth"],-.12)
        self.calibrate()
        with self.assertRaises(ValueError):
            self.run_cmd("confirm","甲",choices[0]["choice"],"--look",self.look)
        edit = self.home/"edit.json"
        profiles.write_look(edit,{"smooth":.6})
        self.assertEqual(self.run_cmd("show","甲","--look",edit)["controls"]["smooth"],.6)
        self.assertEqual(self.run_cmd("show","甲","--scene","night")["scene"],"default")
        token = self.run_cmd("plan","甲","--look",edit,"--scene","night")["options"][1]["choice"]
        self.run_cmd("confirm","甲",token,"--look",edit,"--scene","night")
        self.assertEqual(self.run_cmd("show","甲")["controls"]["smooth"],.3)
        self.assertEqual(self.run_cmd("show","甲","--scene","night")["controls"]["warmth"],-.2)

    def test_private_export_and_transfer(self):
        self.calibrate("--scene","private_scene")
        with patch.object(profiles,"reference",return_value=dict(vector=self.vec,token="yes")):
            args = ("private.jpg","--models",self.home,"--face","1")
            with self.assertRaises(ValueError):
                self.run_cmd("attach","甲",*args,"--consent","no")
            self.run_cmd("attach","甲",*args,"--consent","yes")
            self.assertEqual(self.run_cmd("match",*args)["name"],"甲")
            dest = self.home/"public.json"
            self.run_cmd("export","甲",dest,"--scene","private_scene")
            self.assertEqual(json.loads(dest.read_text()),json.loads(self.look.read_text()))
            with self.assertRaises(FileExistsError):
                self.run_cmd("export","甲",dest,"--scene","private_scene")
            moved = self.home/"moved"
            shutil.copytree(self.vault,moved)
            self.vault = moved
            self.assertTrue(self.run_cmd("list")[0]["linked"])
            self.run_cmd("detach","甲","--confirm","甲")
            self.assertEqual(self.run_cmd("match",*args)["status"],"unknown")
            self.assertEqual(self.run_cmd("show","甲","--scene","private_scene")["controls"]["light"],.1)
            self.assertEqual(self.run_cmd("check",dest)["controls"],profiles.read_look(self.look))

    def test_delete_and_recreate(self):
        choice = self.run_cmd("plan","甲","--look",self.look)["options"][0]["choice"]
        with self.assertRaises(ValueError):
            self.run_cmd("delete","甲","--confirm","乙")
        self.run_cmd("delete","甲","--confirm","甲")
        self.assertEqual(self.run_cmd("list"),[])
        self.run_cmd("create","甲")
        with self.assertRaises(ValueError):
            self.run_cmd("confirm","甲",choice,"--look",self.look)

    def test_untrusted_look(self):
        for raw in ({"photo":"secret"},{"warmth":True},{"smooth":-1},
                    {"eyes":float("nan")},{"jaw":2},{"light":[0]}):
            self.look.write_text(json.dumps({"format":profiles.FORMAT,"controls":raw}))
            with self.assertRaises(ValueError):
                self.run_cmd("check",self.look)
        with self.assertRaises(ValueError):
            self.run_cmd("check",self.vault/profiles.FILE)

    def test_reference_no_vectors(self):
        ref = dict(vector=self.vec,token="a",size=[20,20],box=[1,2,3,4],rgb=[90,100,110],contrast=25)
        with patch.object(profiles,"reference",side_effect=[ref,dict(ref,rgb=[95,104,109])]):
            out = self.run_cmd("reference","a.jpg","--models",".","--face","1",
                               "--after","b.jpg","--after-face","1")
        self.assertEqual(out["rgb_delta"],[5,4,-1])
        self.assertNotIn("vector",out)
        self.assertFalse(self.run_cmd("list")[0]["linked"])

    def test_ambiguous(self):
        db = {p:{"vector":self.vec} for p in ("甲","乙")}
        self.assertEqual(profiles.identify(db,self.vec),{"status":"ambiguous"})
        self.assertEqual(profiles.identify(db,self.vec[::-1]),{"status":"unknown"})

    def test_project_boundary(self):
        (self.home/".cutroom").mkdir()
        self.vault = self.home/"bad"
        with self.assertRaises(ValueError):
            self.run_cmd("init")
        self.assertFalse(self.vault.exists())

    def test_standalone_variants(self):
        self.vault = self.home/"unused"
        data = self.run_cmd("preview",self.look)
        self.assertEqual(len(data["options"]),3)
        self.assertNotIn("choice",data["options"][0])
        self.assertFalse(self.vault.exists())

    def test_git_boundary(self):
        (self.home/".git").mkdir()
        (self.home/".git"/"HEAD").write_text("ref: refs/heads/main")
        self.vault = self.home/"forbidden"
        with self.assertRaises(ValueError):
            self.run_cmd("init")

    def test_standalone_check(self):
        out = subprocess.check_output([sys.executable,"-S",CLI,"profile","check",self.look])
        self.assertEqual(json.loads(out)["controls"]["smooth"],.3)
