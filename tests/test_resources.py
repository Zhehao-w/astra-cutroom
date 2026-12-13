import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import test_intake
from test_intake import CLI,ff

sys.path.insert(0,str(CLI.parent))
import cutroom
import resources
sys.path.pop(0)


class Resources(unittest.TestCase):
    cli = test_intake.Intake.cli

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.lib = self.root/"素材库"
        self.file = self.root/"data.json"
        self.audio = self.root/"effect.wav"
        ff("-f","lavfi","-i","sine=duration=1",self.audio)
        self.info = dict(title="过场",role="sound",origin="test generator",license="example",
                         terms="retrieve separately",credit="demo",usage="edit",portable=False,tags=["转场","Pop"])
        self.cli("init","一个测试")

    def write(self,obj):
        self.file.write_text(json.dumps(obj),encoding="utf8")
        return self.file

    def resource(self,op,*args,**opts):
        return self.cli("resource",op,"--library",self.lib,*args,**opts)

    def add(self,src=None,**changes):
        return self.resource("add",src or self.audio,"--info",self.write({**self.info,**changes}))["id"]

    def test_reuse_pack_and_restore(self):
        key = self.add()
        self.assertEqual(self.add(),key)
        self.assertIn(key,self.resource("search","转场 pop","--role","sound","--verify"))
        self.assertFalse(self.resource("search","转场","--role","music"))
        self.resource("use",key[:10])
        src = self.root/"source"
        src.mkdir()
        self.assertIn(key,self.cli("scan",src)["assets"])
        self.assertEqual(self.cli("resource","credits")[key],self.info)
        bundle = self.root/"bundle"
        report = self.cli("pack",bundle)
        self.assertIn(key,report["excluded"])
        self.assertFalse(list((bundle/"media").iterdir()))
        self.assertNotIn(str(self.root),(bundle/".cutroom/state.json").read_text())
        self.root = bundle
        self.assertTrue(self.cli("status","--verify")["needs_rescan"])
        self.resource("use",key)
        self.assertNotIn("needs_rescan",self.cli("status","--verify"))
        self.audio.write_bytes(b"damaged")
        self.assertFalse(self.resource("search","--verify")[key]["available"])
        self.resource("use",key,fails=True)

    def test_new_project_and_moved_source(self):
        key = self.add()
        self.resource("use",key)
        first = self.root
        self.root = first/"second"
        self.cli("init","独立项目")
        self.resource("use",key)
        self.assertEqual(self.cli("resource","credits")[key],self.info)
        moved = first/"new.wav"
        self.audio.rename(moved)
        self.assertTrue(self.cli("status","--verify")["needs_rescan"])
        self.assertEqual(self.add(moved),key)
        self.resource("use",key)
        self.assertNotIn("needs_rescan",self.cli("status","--verify"))
        self.root = first
        self.assertTrue(self.cli("status","--verify")["needs_rescan"])
        self.resource("use",key)
        self.assertNotIn("needs_rescan",self.cli("status","--verify"))

    def test_rescan_keeps_terms_after_detach(self):
        key = self.add()
        self.resource("use",key)
        self.cli("resource","detach",key)
        self.cli("scan",self.root)
        self.assertFalse(self.cli("resource","credits")[key]["portable"])

    def test_reference_and_conflicts(self):
        key = self.add(usage="reference")
        self.assertEqual(Path(self.resource("locate",key)["file"]),self.audio.resolve())
        self.assertIn("reference",self.resource("use",key,fails=True))
        self.resource("add",self.audio,"--info",self.write(self.info),fails=True)
        self.assertEqual(self.cli("resource","credits"),{})
        self.resource("add",self.audio,"--info",self.write(dict(self.info,role="video")),fails=True)
        self.resource("add",self.audio,"--info",self.write(dict(self.info,portable=1)),fails=True)
        self.resource("add",self.audio,"--info",self.write(dict(self.info,origin="https://x.invalid/?key=secret")),fails=True)

    def test_fetch_and_failures(self):
        url = "https://example.invalid/sample.wav?key=secret"
        info = self.write(dict(self.info,origin="https://example.invalid/sound"))
        def fetch():
            args = cutroom.parser().parse_args(["resource","fetch",url,"--library",str(self.lib),"--info",str(info)])
            return cutroom.main(args)
        data = self.audio.read_bytes()
        with patch.object(resources,"build_opener") as conn:
            for status,length,success in [(302,1,False),(200,resources.LIMIT+1,False),
                                          (200,len(data)+1,False),(200,len(data),True)]:
                response = io.BytesIO(data)
                response.status = status
                response.getheader = lambda name:str(length)
                conn.return_value.open.return_value = response
                if success:
                    key = fetch()["id"]
                else:
                    with self.assertRaises(ValueError):
                        fetch()
                    self.assertFalse(list(self.lib.glob("*.wav")))
        self.assertNotIn("secret",(self.lib/resources.INDEX).read_text())
        self.assertEqual((self.lib/(key+".wav")).read_bytes(),data)
        self.cli("scan",self.lib,fails=True)
        self.resource("use",key)
        with self.assertRaises(ValueError):
            resources.download("http://example.invalid/sample.wav",self.root)

    @unittest.skipUnless(shutil.which("fc-match"),"fontconfig fixture")
    def test_font_and_audio_render(self):
        font = Path(subprocess.check_output(["fc-match","-f","%{file}","DejaVu Sans"]).decode())
        if font.suffix.lower() not in resources.FONTS:
            self.skipTest("no test font")
        audio = self.add()
        self.resource("use",audio)
        note = self.cli("note",audio,"试听")
        draft = dict(idea="标题",rhythm="静止",sound="音效",shots=[dict(note=note["id"],reason="开场")])
        self.cli("propose",self.write(draft))
        self.cli("decide","1","approve","测试")
        key = self.add(font,role="font",title="标题",portable=True)
        self.resource("use",key)
        self.assertIsNone(self.cli("status")["active"])
        self.cli("note",key,"标题字体")
        self.cli("propose",self.write(draft))
        self.cli("decide","2","approve","测试")
        edit = dict(width=320,height=180,fps=24,revision=2,clips=[
            dict(id="t",text="Test",font=key,duration=.5,start=0),
            dict(id="a",asset=audio,duration=.5,start=0)])
        result = self.cli("render",self.write(edit))
        self.assertTrue(Path(result["file"]).is_file())
        edit["clips"][0]["font"] = audio
        self.cli("validate",self.write(edit),fails=True)
        packed = self.cli("pack",self.root/"bundle")
        self.assertIn("media/"+key+font.suffix.lower(),packed["files"])
        timeline, = json.loads((self.root/".cutroom/state.json").read_text())["timelines"]
        self.cli("resource","detach",key)
        self.assertNotIn(key,self.cli("resource","credits"))
        self.assertIn(key,self.cli("resource","credits","--timeline",timeline))
        self.assertTrue(font.is_file())
