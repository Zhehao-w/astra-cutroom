from array import array
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import test_intake
from test_intake import CLI, ff

sys.path.insert(0,str(CLI.parent))
import craft
import effects
import toolbox
sys.path.pop(0)


def rms(data):
    samples = array("h",data)
    return math.sqrt(sum(v*v for v in samples)/len(samples))


class Extensions(unittest.TestCase):
    def level(self,hz,**params):
        graph = effects.audio(toolbox.compile_audio(params))
        return rms(subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i",
            f"sine=frequency={hz}:duration=0.5:sample_rate=48000","-af",",".join(graph) or "anull",
            "-f","s16le","-"]))

    def test_lowpass(self):
        self.assertLess(self.level(8000,lowpass=800),self.level(8000)*.04)
        self.assertGreater(self.level(200,lowpass=800),self.level(200)*.95)
        with self.assertRaises(ValueError):
            craft.style({"mix":{"highpass":450,"lowpass":300}})

    def test_bass(self):
        self.assertGreater(self.level(30,bass=8),self.level(30)*1.7)
        self.assertLess(self.level(30,bass=-8),self.level(30)*.65)
        self.assertTrue(all(entry["available"] for entry in toolbox.catalog(True).values()))

    def test_portable_boundary(self):
        for item in [dict(mix={"duck":"other"}),dict(asset="x"),dict(text="secret"),
                     dict(grade=[{"lut":"1"*64}]),dict(mix={"bass":20}),dict(size=0),
                     dict(picture={"filter":"external"}),dict(mix={"lowpass":"12,evil"}),
                     dict(grade=[{"keys":[[0,0],[1,1]]}])]:
            with self.assertRaises(ValueError):
                craft.style(item)
        for item in [dict(grade=[{"temperature":.3}]),
                     dict(fade_out=.4,motion=[[0,0,0],[1,1,1]]),dict(size=.1,color="ff0088")]:
            self.assertEqual(craft.style(item),item)


class Craft(unittest.TestCase):
    cli = test_intake.Intake.cli

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = self.home = Path(tmp.name)
        self.lib = self.home/"积累"
        self.pref = dict(kind="preference",name="音乐",source="模拟反馈",advice="轻音乐")

    def write(self,obj,name="input.json"):
        path = self.home/name
        path.write_text(json.dumps(obj),encoding="utf8")
        return path

    def run_craft(self,*args,**kwargs):
        return self.cli("craft","--library",self.lib,*args,**kwargs)

    def test_precedence_and_undo(self):
        self.run_craft("save",self.write(self.pref),fails=True)
        base = self.run_craft("save",self.write(self.pref),"--confirm")["active"]
        scoped = dict(self.pref,scene="对白",advice="保留原声")
        first = self.run_craft("save",self.write(scoped),"--confirm")["active"]
        scoped["advice"] = "音乐轻一点"
        self.run_craft("save",self.write(scoped),"--confirm",fails=True)
        key = self.run_craft("save",self.write(scoped),"--previous",first,"--confirm")["active"]
        self.run_craft("undo",first,fails=True)
        before = (self.lib/"craft.json").read_bytes()
        self.assertEqual(self.run_craft("resolve")["音乐"]["id"],base)
        self.assertEqual(self.run_craft("resolve","--scene","对白")["音乐"]["id"],key)
        current = self.run_craft("resolve","--scene","对白","--current",self.write({"音乐":"鼓点"}))
        self.assertEqual(current["音乐"],{"advice":"鼓点","scope":"current"})
        self.assertEqual(self.run_craft("resolve","--current",self.write({"音乐":None})),{})
        self.assertEqual((self.lib/"craft.json").read_bytes(),before)
        self.assertEqual(self.run_craft("undo",key)["active"],first)
        self.assertFalse(self.run_craft("show",key)["active"])
        self.run_craft("undo",first)
        self.assertEqual(self.run_craft("resolve","--scene","对白")["音乐"]["id"],base)
        self.assertEqual(len(self.run_craft("search","--history")),3)

    def project(self,name,tone):
        self.root = self.home/name
        src = self.root/"media"
        src.mkdir(parents=True)
        ff("-f","lavfi","-i",f"sine=frequency={tone}:duration=1:sample_rate=48000",src/"test.wav")
        self.cli("init","演练")
        key, = self.cli("scan",src)["assets"]
        note = self.cli("note",key,"合成测试音")
        self.cli("propose",self.write(dict(idea="测试",rhythm="单镜",sound="合成",
                 shots=[dict(note=note["id"],reason="测量")])))
        self.cli("decide","1","approve","模拟")
        return dict(revision=1,fps=24,width=320,height=180,clips=[
            dict(id="sound",start=0,duration=.8,asset=key,gain=.75),
            dict(id="caption",start=0,duration=.8,text="Test")])

    def test_two_projects(self):
        ref = dict(title="隔墙声",basis="idea",origin="sample",context="场景变化",
                   observations=[dict(text="private reference")],technique="高频衰减",avoid="重要对白")
        technique = self.cli("reference","save",self.write(ref),"--library",self.lib)["id"]
        first = self.project("first",6000)
        first["clips"][0].update(mix={"lowpass":900,"bass":2},gain=.5)
        result = self.cli("render",self.write(first))
        desc = dict(kind="preset",name="隔墙",source="private-source",advice="模拟隔墙声")
        key = self.run_craft("capture",self.write(desc),"--timeline",result["timeline"],
                  "--clip","sound","--fields","mix","gain","--technique",technique)["active"]
        card = self.run_craft("show",key)
        self.assertEqual(card["technique"],technique)
        self.assertEqual(card["extensions"],{"lowpass":1,"bass":1})
        self.assertNotIn(first["clips"][0]["asset"],json.dumps(card))
        second = self.project("second",8000)
        second["clips"][0]["mix"] = {"bass":0}
        original = self.write(second,"draft.json")
        out = self.home/"edited.json"
        args = ("apply",key,original,out,"--clip","sound","--override",self.write({"mix":{"lowpass":700}}))
        state = self.root/".cutroom/state.json"
        before = state.read_bytes()
        self.run_craft(*args)
        self.assertEqual(state.read_bytes(),before)
        self.run_craft(*args,fails=True)
        edited = json.loads(out.read_text())
        self.assertEqual(edited["clips"][0]["mix"],{"bass":0,"lowpass":700})
        self.assertEqual(edited["clips"][0]["gain"],.75)
        self.assertEqual(edited["clips"][1],second["clips"][1])
        self.assertEqual(json.loads(original.read_text()),second)
        self.run_craft("undo",key)
        self.run_craft("apply",key,original,self.home/"fail.json","--clip","sound",fails=True)
        self.lib.rename(self.home/"offline")
        def volume(path):
            movie = self.cli("render",path)
            return rms(subprocess.check_output(["ffmpeg","-v","error","-i",movie["file"],
                                                "-map","0:a","-f","s16le","-"]))
        self.assertLess(volume(out),volume(original)*.05)
        self.cli("pack",self.home/"pack")
        packed = (self.home/"pack/.cutroom/state.json").read_text()
        self.assertNotIn("private-source",packed)
        self.assertNotIn("private reference",packed)

    def test_review_and_tools(self):
        catalog = self.cli("tools","--check")
        self.assertIn("craft",catalog["commands"])
        for item in catalog["extensions"].values():
            self.assertTrue(hasattr(Extensions,item["test"].split("::")[-1]))
        draft = self.project("feedback",2000)
        rid = self.cli("render",self.write(draft))["render_id"]
        lesson = dict(self.pref,kind="creative")
        self.run_craft("save",self.write(lesson),"--review",rid,fails=True)
        self.cli("screen",rid)
        self.cli("verdict",rid,"pass",self.write(dict(picture="private note",sound="ok",
                                                     pacing="ok",warnings="checked")))
        key = self.run_craft("save",self.write(lesson),"--review",rid)["active"]
        self.assertIn("review_digest",self.run_craft("show",key))
        self.assertNotIn("private note",(self.lib/"craft.json").read_text())
        tech = dict(self.pref,kind="technical")
        self.run_craft("save",self.write(tech))
        self.assertEqual(len(self.run_craft("search","音乐","--kind","technical")),1)
        self.assertEqual(self.run_craft("resolve"),{})

    def test_caption(self):
        draft = self.project("titles",2000)
        card = dict(self.pref,kind="preset",style={"size":.08,"color":"ff1100"})
        key = self.run_craft("save",self.write(card))["active"]
        out = self.home/"new.json"
        args = ("apply",key,self.write(draft),out,"--clip")
        self.run_craft(*args,"sound",fails=True)
        self.assertFalse(out.exists())
        self.run_craft(*args,"caption")
        self.assertEqual(json.loads(out.read_text())["clips"][1],dict(draft["clips"][1],**card["style"]))
        path = self.lib/"craft.json"
        db = json.loads(path.read_text())
        db["versions"][key]["style"]["size"] = .2
        path.write_text(json.dumps(db))
        self.run_craft("show",key,fails=True)
