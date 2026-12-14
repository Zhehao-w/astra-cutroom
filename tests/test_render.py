import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import test_intake
from test_intake import ff


def decode(file, stream):
    args = ["-pix_fmt", "rgb24", "-f", "rawvideo"] if stream == "v" else [
        "-ac", "1", "-ar", "48000", "-f", "s16le"]
    return subprocess.check_output(["ffmpeg", "-v", "error", "-i", file, *args, "-"])


class Render(unittest.TestCase):
    cli = test_intake.Intake.cli

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        src = self.root / "原件"
        src.mkdir()
        ff("-f", "lavfi", "-i", "color=red:s=160x90:d=3:r=30", "-f", "lavfi",
           "-i", "sine=frequency=440:duration=3", "-c:v", "ffv1", src/"red.mkv")
        ff("-f", "lavfi", "-i", "color=blue:s=160x90:d=3:r=24", src/"blue.mp4")
        ff("-f", "lavfi", "-i", "testsrc2=s=160x90", "-frames:v", "1", src/"still.png")
        ff("-f", "lavfi", "-i", "sine=frequency=880:duration=3", src/"music.wav")
        self.cli("init", "测试")
        self.keys = {}
        for key, value in self.cli("scan", src)["assets"].items():
            name = Path(value["paths"][0]).stem
            self.keys[name] = key
            note = self.cli("note", key, name)
        self.file = self.root / "edit.json"
        self.write(dict(idea="测试", rhythm="连贯", sound="音乐", shots=[
            dict(note=note["id"], reason="test")]))
        self.cli("propose", self.file)
        self.draft = dict(width=320, height=180, fps=30, revision=1, beats=[0, 1],
                          clips=[dict(id="one", asset=self.keys["red"], start=0, duration=1),
                                 dict(id="two", asset=self.keys["blue"], duration=1,
                                      start={"clip":"one", "edge":"end"})])
        self.write(self.draft)

    def write(self, d):
        self.file.write_text(json.dumps(d), encoding="utf-8")

    def approve(self):
        self.cli("decide", "1", "approve", "测试批准")

    def output(self, *args):
        self.write(self.draft)
        return Path(self.cli("render", self.file, *args)["file"])

    def test_gate(self):
        self.cli("render", self.file, fails=True)
        self.cli("decide", "1", "trial", "试剪", "--scope", "两秒", "--trial-plan", self.file)
        self.cli("render", self.file, "--final", fails=True)
        self.assertTrue(self.output().is_file())
        self.draft["clips"][0]["duration"] = .5
        self.write(self.draft)
        self.cli("render", self.file, fails=True)
        self.assertEqual(len(self.cli("status")["renders"]), 1)

    def test_mixed(self):
        self.approve()
        self.draft["clips"].extend([
            dict(id="pip", asset=self.keys["still"], start=.3, duration=.4,
                 box=[.5,0,.5,.5], zoom=1.2),
            dict(id="music", asset=self.keys["music"], start=0, duration=2, gain=.3),
            dict(id="sub", text="中文测试 100% ' : ,", start={"beat":1}, duration=.5)])
        for out in (self.output(), self.output("--final")):
            raw = decode(out,"v")
            size = 320*180*3
            self.assertEqual(len(raw), 60*size)
            self.assertGreater(raw[29*size], 180)
            self.assertGreater(raw[30*size+2], 180)
            self.assertGreater(max(raw[32*size:33*size:3]), 180)
            self.assertGreater(max(raw[15*size+480+1:15*size+960:3]), 100)
            self.assertGreater(len(decode(out,"a")), 95000*2)

    def test_images(self):
        self.approve()
        self.draft.update(width=1280, height=720, clips=[
            dict(id="a",asset=self.keys["still"],start=0,duration=1,zoom=1.3),
            dict(id="b",asset=self.keys["music"],start=0,duration=1)])
        for out, width in [(self.output(),960),(self.output("--final"),1280)]:
            raw = decode(out,"v")
            size = width*width*9//16*3
            self.assertEqual(len(raw), 30*size)
            self.assertNotEqual(raw[:size],raw[-size:])

    def test_time(self):
        self.approve()
        clips = self.draft["clips"]
        clips[0].update(speed=2, duration=1.25)
        clips[1].update(start={"clip":"one","edge":"end","offset":-.25},fade_in=.25)
        clips.append(dict(id="title",text="同步",start={"clip":"one","source":1.5},duration=.2))
        clips.append(dict(id="hold",asset=self.keys["red"],freeze=True,start=2,duration=.3))
        raw = decode(self.output(),"v")
        size = 320*180*3
        self.assertGreater(raw[63*size],180)
        self.assertTrue(30 < raw[34*size+2] < 230)
        self.assertEqual(self.cli("validate", self.file)["clips"][2]["sample"],36000)
        clips[0]["start"]={"clip":"two"}
        self.write(self.draft)
        self.assertIn("cyclic",self.cli("validate",self.file,fails=True))
        clips[0]["start"]={"clip":"missing"}
        self.write(self.draft)
        self.assertIn("missing",self.cli("validate",self.file,fails=True))

    def add_source(self, filename):
        """Rescan and make a new, independent test approval."""
        assets = self.cli("scan", self.root / "原件")["assets"]
        key = next(k for k, a in assets.items() if Path(a["paths"][0]).name == filename)
        note = self.cli("note", key, "calibration")
        self.write(dict(idea="校验", rhythm="同步", sound="对齐", shots=[
            dict(note=note["id"], reason="reference")]))
        self.draft["revision"] = self.cli("propose", self.file)["revision"]
        self.cli("decide", str(self.draft["revision"]), "approve", "仅合成测试")
        return key

    def test_hlg_rotation(self):
        # Bright half on the left should become the top half on rotation.
        src = self.root / "原件" / "hlg.mp4"
        ff("-f", "lavfi", "-i", "color=black:s=160x90:r=60:d=1",
           "-vf", "drawbox=x=0:y=0:w=80:h=90:c=white:t=fill,format=yuv420p10le,setparams=color_primaries=bt2020:color_trc=arib-std-b67:colorspace=bt2020nc",
           "-c:v", "libx264", "-color_primaries", "bt2020", "-color_trc", "arib-std-b67",
           "-colorspace", "bt2020nc", self.root/"base.mp4")
        ff("-display_rotation:v:0", "-90", "-i", self.root/"base.mp4", "-c", "copy", src)
        info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-of", "json",
                                                  "-show_streams", src]))["streams"][0]
        self.assertEqual(info["color_transfer"], "arib-std-b67")
        self.assertEqual(info["side_data_list"][0]["rotation"], -90)
        key = self.add_source(src.name)
        self.draft["clips"][0]["asset"] = key
        out = self.output("--final")
        raw = decode(out, "v")
        meta = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-of", "json",
                                                   "-show_streams", out]))["streams"][0]
        self.assertEqual(meta["color_transfer"], "bt709")
        self.assertEqual(meta["color_primaries"], "bt709")
        self.assertEqual(meta["color_space"], "bt709")
        self.assertGreater(raw[(320*30+160)*3], 170)
        self.assertLess(raw[(320*150+160)*3], 20)
        self.assertLess(raw[(320*30+80)*3], 20)
        self.assertGreater(raw[-1], 180)

    def test_sync(self):
        from array import array
        import sys
        src = self.root / "原件" / "sync.mkv"
        markers = [0.4, 2, 3.6]
        expr = "+".join(f"between(t,{t},{t+.15})" for t in markers)
        ff("-f", "lavfi", "-i", "color=black:s=160x90:r=60:d=4",
           "-f", "lavfi", "-i", f"aevalsrc='0.4*sin(2*PI*860*t)*({expr})':s=48000:d=4",
           "-vf", f"drawbox=enable='{expr}':c=white:t=fill", "-c:v", "ffv1", "-c:a", "pcm_s16le",src)
        key = self.add_source(src.name)
        self.draft.update(fps="30000/1001", clips=[
            dict(id="sync",asset=key,start=0,duration=3.2,speed=1.25),
            dict(id="beat",start={"beat":1},text="测试",duration=.3),
            dict(id="sub",start={"clip":"sync","source":2},text="对齐",duration=.2),
            dict(id="next",start=3,asset=self.keys["blue"],duration=.35,fade_in=.2)])
        for out in (self.output(), self.output("--final")):
            pixels = decode(out,"v")
            samples = array("h",decode(out,"a"))
            if sys.byteorder == "big":
                samples.byteswap()
            for t in markers:
                target = t/1.25
                video = next(i for i in range(round(target*30)-2, round(target*30)+3)
                             if pixels[320*180*3*i] > 150) * 1001/30000
                audio = next(i for i in range(int((target-.12)*48000), int((target+.12)*48000))
                             if abs(samples[i]) > 2000)/48000
                self.assertLessEqual(abs(video-target),1001/30000)
                self.assertLessEqual(abs(audio-video),1001/30000, (target,video,audio))

    def test_two_second_revision(self):
        self.approve()
        self.draft.update(beats=[9], clips=[
            dict(id="mid", asset=self.keys["still"], duration=8, start=0),
            dict(id="tail",asset=self.keys["red"],start={"clip":"mid","edge":"end"},duration=2),
            dict(id="voice", text="尾声",start={"clip":"tail","source":.3},duration=.5),
            dict(id="locked", text="标题",start={"beat":0},duration=.5)])
        self.write(self.draft)
        before = self.cli("validate", self.file)["clips"]
        self.draft["clips"][0]["duration"]=6
        self.write(self.draft)
        after = self.cli("validate", self.file)["clips"]
        self.assertEqual([b["first"]-a["first"] for b,a in zip(before,after)], [0,60,60,0])
        self.assertEqual(before[1]["asset"],after[1]["asset"])
        self.assertTrue(self.cli("validate", self.file)["warnings"])

    def test_restore_and_changed_source(self):
        self.approve()
        self.draft["clips"][0].update(brightness=.1,contrast=.9,saturation=.7)
        self.output()
        record = next(iter(self.cli("status")["renders"].values()))
        self.assertEqual(self.cli("timeline",record["spec"]["timeline"]),self.draft)
        (self.root/"原件"/"red.mkv").write_bytes(b"changed")
        self.assertIn("changed source",self.cli("render",self.file,"--final",fails=True))

    def test_bad_ranges(self):
        self.approve()
        for changes in ({"duration":10},{"speed":0},{"box":[.8,0,.5,1]},
                        {"start":{"beat":9}},{"unknown_effect":True}):
            self.write(dict(self.draft, clips=[dict(self.draft["clips"][0], **changes)]))
            self.cli("render",self.file,fails=True)
        self.assertFalse(self.cli("status")["renders"])

    def test_portrait_binding(self):
        import hashlib
        self.approve()
        movie = self.root/"portrait.mkv"
        ff("-f","lavfi","-i","color=green:s=160x90:d=3:r=30","-c:v","ffv1",movie)
        digest = hashlib.sha256(movie.read_bytes()).hexdigest()
        binding = hashlib.sha256(json.dumps([self.keys["red"],digest],separators=(",",":")).encode()).hexdigest()
        self.draft["clips"][0].update(portrait=binding,**{"in":.5})
        self.write(self.draft)
        self.cli("render",self.file,fails=True)
        retry = self.cli("status")["workflow"]["retry_render"]
        self.assertEqual(retry["portraits"],[binding])
        result = self.cli("produce",retry["timeline"],"--portrait",self.root)
        final = self.cli("produce",result["timeline"],"--portrait",self.root,"--final")
        for r in [result,final]:
            frame = decode(r["file"],"v")
            self.assertGreater(frame[1],100)
            self.assertGreater(frame[-1],220)
            self.assertGreater(max(decode(r["file"],"a")),10)
        self.draft["clips"][0]["asset"] = self.keys["blue"]
        self.write(self.draft)
        self.cli("render",self.file,"--portrait",self.root,fails=True)
        movie.write_bytes(b"changed")
        self.cli("produce",result["timeline"],"--portrait",self.root,fails=True)

    def test_delayed_audio_and_long_rate(self):
        from array import array
        import sys
        src = self.root/"原件"/"delay.mkv"
        ff("-f","lavfi","-i","color=black:s=64x64:r=30:d=125",
           "-itsoffset","0.4","-f","lavfi","-i",
           "aevalsrc='0.4*sin(2*PI*500*t)*lt(mod(t,62),0.15)':s=48000:d=124.6",
           "-vf","drawbox=enable='gte(t,0.4)*lt(mod(t-0.4,62),0.15)':c=white:t=fill",
           "-c:v","ffv1","-c:a","pcm_s16le",src)
        key = self.add_source(src.name)
        evidence = self.cli("audio",key,"--end","1")
        samples = array("h",decode(evidence["file"],"a"))
        if sys.byteorder=="big":
            samples.byteswap()
        self.assertAlmostEqual(next(i for i,x in enumerate(samples) if abs(x)>2000)/48000,.4,delta=.003)
        self.draft.update(width=64,height=64,fps="30000/1001",
                          clips=[dict(id="long",asset=key,start=0,duration=125)])
        movie = self.output("--final")
        video = decode(movie,"v")[::64*64*3]
        samples = array("h",decode(movie,"a"))
        if sys.byteorder=="big":
            samples.byteswap()
        for t in (.4,62.4,124.4):
            flash = next(i for i in range(int((t-.2)*30),int((t+.2)*30)) if video[i]>150)*1001/30000
            beep = next(i for i in range(int((t-.4)*48000),int((t+.15)*48000))
                        if abs(samples[i])>2000)/48000
            self.assertAlmostEqual(beep,t,delta=.003)
            self.assertAlmostEqual(beep,flash,delta=1001/30000)

    def test_packed_portrait(self):
        import hashlib
        self.approve()
        movie = self.root/"portrait.mkv"
        ff("-f","lavfi","-i","color=green:s=160x90:d=0.5:r=30",
           "-f","lavfi","-i","color=yellow:s=160x90:d=0.5:r=30",
           "-filter_complex","[0:v][1:v]concat=n=2:v=1:a=0","-c:v","ffv1",movie)
        layout = dict(fps=30.,total=90,ranges=[[15,30],[60,75]])
        digest = hashlib.sha256(movie.read_bytes()).hexdigest()
        source = self.keys["red"]
        binding = hashlib.sha256(json.dumps([source,digest,layout],sort_keys=True,
                                             separators=(",",":")).encode()).hexdigest()
        summary = self.root/"summary.json"
        summary.write_text(json.dumps(dict(layout=layout)))
        self.draft["clips"] = [dict(id=str(i),asset=source,start=i*.5,duration=.5,**{"in":at})
                               for i,at in enumerate([2,.5])]
        original = self.output()
        for clip in self.draft["clips"]:
            clip["portrait"] = binding
        result = self.output("--portrait",self.root)
        self.assertEqual(decode(original,"a"),decode(result,"a"))
        rgb = decode(result,"v")[::320*180*3]
        self.assertEqual(len(rgb),30)
        self.assertTrue(all(x>200 for x in rgb[:15]))
        self.assertTrue(all(x<30 for x in rgb[15:]))
        self.draft["clips"][0]["in"] = 1.
        self.write(self.draft)
        self.assertIn("outside portrait",self.cli("render",self.file,"--portrait",self.root,fails=True))
        layout["ranges"][0][1] = 60
        summary.write_text(json.dumps(dict(layout=layout)))
        self.cli("render",self.file,"--portrait",self.root,fails=True)
