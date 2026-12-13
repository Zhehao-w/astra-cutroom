import json
from pathlib import Path
import tempfile
import unittest
import wave

import test_intake
from test_intake import ff


class Reference(unittest.TestCase):
    cli = test_intake.Intake.cli

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = self.root = Path(tmp.name)
        self.lib = self.home/"参考库"
        self.src = self.home/"reference.mkv"
        self.card = dict(title="提前入声",basis="media",origin="private-source",tags=["音桥","J-cut"],
                         context="观众还没看到声源",technique="提前引入下一镜环境声",
                         avoid="已有重要对白",parameters={"lead":.1},
                         observations=[dict(start=.8,end=1.2,text="private-evidence")])

    def file(self,data):
        p = self.home/"doc.json"
        p.write_text(json.dumps(data),encoding="utf8")
        return p

    def sample(self):
        ff("-f","lavfi","-i","color=red:s=160x90:d=1:r=10",
           "-f","lavfi","-i","color=blue:s=160x90:d=1:r=10",
           "-itsoffset","0.9","-f","lavfi","-i","sine=d=0.5",
           "-filter_complex","[0:v][1:v]concat=n=2:v=1:a=0[v]",
           "-map","[v]","-map","2:a","-c:v","ffv1","-c:a","pcm_s16le",self.src)

    def ref(self,op,*args,**kwargs):
        return self.cli("reference",op,"--library",self.lib,*args,**kwargs)

    def test_range_and_lead(self):
        self.sample()
        for i,start in enumerate([0,.3]):
            folder = self.home/str(i)
            report = self.cli("reference","analyze",self.src,folder,"--count","2",
                              "--start",str(start),"--end","1.7")
            self.assertEqual(report["cut_hints"],[1.0])
            self.assertAlmostEqual(report["attack_hints"][0],.9,delta=.021)
            self.assertAlmostEqual(report["sync_hints"][0]["audio_minus_cut"],-.1,delta=.021)
            self.assertAlmostEqual(sum(report["spans"]),1.7-start)
            self.assertTrue((folder/"sheet.jpg").is_file())
            with wave.open(str(folder/"listen.wav")) as audio:
                self.assertAlmostEqual(audio.getnframes()/audio.getframerate(),1.7-start,places=3)
            self.cli("reference","analyze",self.src,folder,fails=True)
        self.card["observations"][0]["start"] = .1
        self.ref("save",self.file(self.card),"--analysis",folder,fails=True)
        self.assertFalse(self.lib.exists())

    def test_audio_and_silent_picture(self):
        for name,source,file in [("tone.wav","sine=d=0.5","listen.wav"),
                                 ("scene.mkv","color=green:d=0.5","sheet.jpg")]:
            src = self.home/name
            ff("-f","lavfi","-i",source,src)
            folder = self.home/src.stem
            report = self.cli("reference","analyze",src,folder,"--count","2")
            self.assertTrue((folder/file).is_file())
            self.assertEqual("sheet" in report,file=="sheet.jpg")
            self.assertEqual("attack_hints" in report,file=="listen.wav")

    def test_still_and_evidence_isolation(self):
        src = self.home/"still.png"
        ff("-f","lavfi","-i","testsrc2=s=160x90","-frames:v","1",src)
        target = self.home/"media"
        folder = target/"contact"
        report = self.cli("reference","analyze",src,folder)
        self.assertEqual(report["kind"],"image")
        self.assertEqual(report["sheet"]["requested_seconds"],[0])
        self.cli("init","check")
        self.assertFalse(self.cli("scan",target)["assets"])
        self.card["observations"] = [dict(start=0,end=0,text="构图")]
        self.assertFalse(self.ref("save",self.file(self.card),"--analysis",folder)["reused"])

    def test_card_version_and_integrity(self):
        card = dict(self.card,basis="idea",observations=[dict(text="听觉铺垫")])
        first = self.ref("save",self.file(card))
        self.assertTrue(self.ref("save",self.file(card))["reused"])
        updated = self.ref("save",self.file(dict(card,avoid="现场安静时")))
        self.assertNotEqual(first["id"],updated["id"])
        self.assertEqual(len(self.ref("search","音桥 j-CUT")),2)
        self.assertEqual(self.ref("show",first["id"][:12])["avoid"],card["avoid"])
        self.ref("save",self.file(dict(card,basis="link")),fails=True)
        self.ref("save",self.file(dict(card,basis="link",origin="https://x.invalid/?key=secret")),fails=True)
        page = self.ref("save",self.file(dict(card,basis="link",origin="https://example.org/clip")))
        self.assertEqual(self.ref("show",page["id"])["basis"],"link")
        index = self.lib/"techniques.json"
        db = json.loads(index.read_text())
        db[first["id"]]["title"] = "changed"
        index.write_text(json.dumps(db))
        self.assertIn("damaged",self.ref("search",fails=True))

    def test_two_projects_and_archive(self):
        self.sample()
        folder = self.home/"evidence"
        report = self.cli("reference","analyze",self.src,folder,"--count","2")
        card = self.ref("save",self.file(self.card),"--analysis",folder)["id"]
        self.assertEqual(self.ref("show",card)["source_sha256"],report["sha256"])
        for i in range(2):
            self.root = self.home/f"project{i}"
            src = self.home/f"source{i}"
            src.mkdir()
            ff("-f","lavfi","-i",f"sine=frequency={300+i}:duration=1",src/"audio.wav")
            self.cli("init","test")
            key, = self.cli("scan",src)["assets"]
            note = self.cli("note",key,"风声")["id"]
            draft = dict(idea="开头",rhythm="渐入",sound="环境声",shots=[dict(note=note,reason="转换")])
            use = dict(id=card[:12],note="stale",adapt=f"提前{i+1}拍",reason="呼应原声")
            draft["techniques"] = [use]
            self.cli("propose",self.file(draft),"--library",self.lib,fails=True)
            use["note"] = note
            self.cli("propose",self.file(draft),fails=True)
            plan = self.cli("propose",self.file(draft),"--library",self.lib)
            self.assertEqual(plan["sources"],[key])
            self.assertEqual(plan["draft"]["techniques"][0]["id"],card)
            self.assertEqual(self.cli("status")["stage"],"awaiting_confirmation")
            out = self.home/f"pack{i}"
            self.cli("pack",out)
            self.assertEqual(len(list((out/"media").iterdir())),1)
            raw = (out/".cutroom/state.json").read_text()
            for secret in ("private-source","private-evidence",report["sha256"],str(self.lib)):
                self.assertNotIn(secret,raw)
