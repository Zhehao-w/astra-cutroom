"""Regression cases for the Phase 6 release review, using synthetic assets only."""
from array import array
import hashlib
import json
from pathlib import Path
import sys
import unittest

import test_render
from test_render import decode, ff


class Stability(unittest.TestCase):
    setUp = test_render.Render.setUp
    cli = test_render.Render.cli
    write = test_render.Render.write
    approve = test_render.Render.approve
    output = test_render.Render.output
    add_source = test_render.Render.add_source

    def validate(self, fails=False):
        self.write(self.draft)
        return self.cli("validate", self.file, fails=fails)

    def test_video_lead_gap(self):
        src = self.root / "原件" / "late.mp4"
        ff("-itsoffset", "0.4", "-f", "lavfi", "-i", "color=black:s=160x90:r=30:d=1.6",
           "-f", "lavfi", "-i", "aevalsrc='0.4*sin(2*PI*860*t)*between(t,0.8,1)':s=48000:d=2",
           "-vf", "drawbox=enable='between(t,0.8,1)':c=white:t=fill", "-c:v", "libx264",
           "-c:a", "aac", src)
        key = self.add_source(src.name)
        for start, speed in [(0, 1), (.2, 1.25), (.5, 1)]:
            clip = dict(id="late", asset=key, start=0, speed=speed, duration=1, **{"in":start})
            self.draft.update(clips=[clip])
            for mode in [(), ("--final",)]:
                out = self.output(*mode)
                video = decode(out, "v")[::320*180*3]
                audio = array("h", decode(out, "a"))
                if sys.byteorder == "big":
                    audio.byteswap()
                flash = next(i for i, x in enumerate(video) if x > 120)/30
                beep = next(i for i, x in enumerate(audio) if abs(x) > 2000)/48000
                self.assertAlmostEqual(flash, (.8-start)/speed, delta=1/30)
                self.assertAlmostEqual(beep, flash, delta=1/30)

    def test_track_bounds(self):
        src = self.root / "原件" / "short.mp4"
        ff("-f", "lavfi", "-i", "testsrc2=s=160x90:r=30:d=1", "-f", "lavfi",
           "-i", "sine=d=3", "-c:v", "libx264", "-c:a", "aac", src)
        key = self.add_source(src.name)
        clip = dict(id="short", asset=key, start=0, duration=3)
        self.draft.update(clips=[clip])
        self.assertIn("video", self.validate(True))
        clip.update(duration=1, **{"in":1.3})
        self.assertIn("video", self.validate(True))
        clip["freeze"] = True
        self.assertIn("video", self.validate(True))
        clip.update(freeze=False, stream="audio")
        self.draft["clips"].append(dict(id="v", asset=self.keys["still"], duration=1, start=0))
        self.output()
        clip.update(stream="video", freeze=True, duration=2, **{"in":.5})
        self.output()

    def test_chinese_bounds(self):
        self.approve()
        title = dict(id="long", start=0, duration=.8, size=.12,
                     text="这段很长的中文字幕应该能够完整显示出来而不会被裁掉")
        self.draft["clips"].append(title)
        for w,h in [(320,180),(180,320)]:
            self.draft.update(width=w,height=h)
            self.assertTrue(any("long" in x and "overflow" in x for x in self.validate()["warnings"]))
            self.cli("render", self.file, fails=True)
        title.update(text="中文\n测试",size=.06)
        self.assertFalse(self.validate()["warnings"])
        self.output()
        # Identical titles in successive batches must each have size measurements.
        self.draft["clips"].extend(dict(title,id=f"sub{i}") for i in range(34))
        self.draft["clips"][-1]["y"] = 1
        warnings = self.validate()["warnings"]
        self.assertEqual(len(warnings), 1)
        self.assertIn("sub33", warnings[0])

    def test_deep_anchors(self):
        self.approve()
        clips = [dict(id=str(i), asset=self.keys["still"], duration=.2,
                      start={"clip":str(i-1),"edge":"end"} if i else 0) for i in range(1200)]
        self.draft.update(clips=clips)
        normal = self.validate()
        clips.reverse()
        reverse = self.validate()
        self.assertEqual(reverse["clips"], normal["clips"][::-1])
        self.assertEqual(reverse["frames"],7200)
        clips[-1]["start"] = {"clip":"1199"}
        self.assertIn("cyclic",self.validate(True))

    def test_locked_title_interval(self):
        self.approve()
        self.draft.update(clips=[
            dict(id="a",asset=self.keys["still"],start=0,duration=8),
            dict(id="b",asset=self.keys["blue"],start={"clip":"a","edge":"end"},duration=2),
            dict(id="sub",text="字幕",start=3,duration=4)])
        self.write(self.draft)
        key = self.cli("render", self.file)["render_id"]
        self.draft["clips"][0]["duration"] = 6
        self.write(self.draft)
        rev = self.cli("revise", key, self.file, "--allow", "a", "--feedback", "shorten")
        self.assertFalse(rev["saved"])
        self.assertTrue(any("sub" in x for x in rev["diff"]["attention"]))
        self.assertTrue(any(lo <= 6 and hi >= 7 for lo,hi in rev["diff"]["review_ranges"]))

    def test_historical_delivery(self):
        self.approve()
        self.write(self.draft)
        key = self.cli("render", self.file, "--final")["render_id"]
        self.cli("screen",key)
        self.write(dict(picture="ok",sound="ok",pacing="ok",warnings="ok"))
        self.cli("verdict",key,"pass",self.file)
        self.draft["clips"][0]["gain"] = 0
        self.write(self.draft)
        rev = self.cli("revise",key,self.file,"--allow","one","--feedback","mute")
        self.assertTrue(rev["saved"])
        self.assertIn("--historical",self.cli("deliver",key,fails=True))
        delivery = self.cli("deliver",key,"--historical")
        self.assertEqual(delivery["historical_against"],rev["timeline"])
        self.assertEqual(self.cli("deliver",key,"--historical"), delivery)
        Path(delivery["file"]).write_bytes(b"truncated")
        self.assertIn(key,self.cli("status","--verify")["damaged_deliveries"])

    def test_private_dependency(self):
        self.approve()
        master = self.root/"portrait.mkv"
        ff("-f","lavfi","-i","color=green:s=160x90:d=3:r=30","-c:v","ffv1",master)
        digest = hashlib.sha256(master.read_bytes()).hexdigest()
        binding = hashlib.sha256(json.dumps([self.keys["red"],digest],separators=(",",":")).encode()).hexdigest()
        self.draft["clips"][0]["portrait"] = binding
        self.write(self.draft)
        key = self.cli("render",self.file,"--portrait",self.root)["timeline"]
        directory = self.root/"pkg"
        package = self.cli("pack",directory)
        self.assertFalse(package["complete"])
        self.assertEqual(package["portrait_dependencies"][key],[binding])
        self.assertFalse(any(directory.rglob("portrait.mkv")))
        original,self.root = self.root,directory
        self.assertEqual(self.cli("status","--verify")["portrait_dependencies"][key],[binding])
        self.cli("produce",key,fails=True)
        self.cli("produce",key,"--portrait",original)

    def test_motion_review(self):
        self.approve()
        clip = dict(id="red", asset=self.keys["red"], start=0, duration=2)
        self.draft.update(clips=[clip])
        for hold in (False, True):
            clip["freeze"] = hold
            self.write(self.draft)
            key = self.cli("render",self.file)["render_id"]
            review = self.cli("screen",key)["screening"]["technical"]
            if hold:
                self.assertEqual(review["freezes"],[])
            elif not any("freezedetect unavailable" in x for x in review["warnings"]):
                self.assertEqual(review["freezes"][0]["clip"], "red")
                self.assertAlmostEqual(review["freezes"][0]["end"],2)

    def test_portrait_clock_and_old_metadata(self):
        src = self.root / "原件" / "offset.mkv"
        ff("-itsoffset","0.4","-f","lavfi","-i","color=black:s=160x90:r=30:d=1.6",
           "-f","lavfi","-i","sine=d=2","-output_ts_offset","2",
           "-c:v","ffv1","-c:a","pcm_s16le",src)
        key = self.add_source(src.name)
        state = self.root / ".cutroom/state.json"
        p = json.loads(state.read_text(encoding="utf8"))
        p["assets"][key].pop("origin",None)
        state.write_text(json.dumps(p),encoding="utf8")
        master = self.root/"portrait.mkv"
        ff("-f","lavfi","-i","color=green:s=160x90:r=30:d=1.6",
           "-vf","drawbox=enable='between(t,0.4,0.6)':c=white:t=fill","-c:v","ffv1",master)
        digest = hashlib.sha256(master.read_bytes()).hexdigest()
        binding = hashlib.sha256(json.dumps([key,digest],separators=(",",":")).encode()).hexdigest()
        clip = dict(id="v",asset=key,start=0,duration=1,portrait=binding)
        self.draft.update(clips=[clip])
        for start in (0,.5):
            clip["in"] = start
            out = self.output("--portrait",self.root)
            red = decode(out,"v")[::320*180*3]
            self.assertEqual(next(i for i,x in enumerate(red) if x>150),round((.8-start)*30))
        # For a missing stream duration, check the packet timeline instead.
        p = json.loads(state.read_text(encoding="utf8"))
        track = p["assets"][key]["tracks"][0]
        track.pop("duration",None)
        state.write_text(json.dumps(p),encoding="utf8")
        clip.update(duration=1.6, **{"in":.4})
        self.validate()
        clip.update(duration=2, **{"in":.4})
        self.assertIn("video track",self.validate(True))
