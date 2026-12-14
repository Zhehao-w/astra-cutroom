import array
import importlib.util
from pathlib import Path
import tempfile
import unittest

import test_intake
from test_intake import ff
import test_render


class FX(unittest.TestCase):
    cli = test_intake.Intake.cli
    setUp = test_render.Render.setUp
    approve = test_render.Render.approve
    output = test_render.Render.output
    write = test_render.Render.write

    def test_moving_matte(self):
        self.approve()
        a, b = self.draft["clips"]
        b.update(start=0, picture=dict(matte=dict(shape="ellipse", width=.36, height=.6,
                                                 motion=[[0,.25,.5],[.5,.5,.5],[1,.75,.5]])))
        data = test_render.decode(self.output(), "v")
        for frame, blue, red in [(0,80,240), (15,160,80), (29,240,80)]:
            for x, channel in [(blue,2),(red,0)]:
                self.assertGreater(data[((frame*180+90)*320+x)*3+channel], 180)

    def test_grade_and_layers(self):
        self.approve()
        a, b = self.draft["clips"]
        a.update(start=.5, grade=[dict(saturation=0, mask=dict(shape="box", width=.35,
                  motion=[[0,.25,.5],[1,.75,.5]]))])
        b.update(start=.5, box=[0,0,.2,.2], motion=[[0,.1,.1],[1,.9,.1]],
                 picture=dict(opacity=.9, key=dict(color="00ff00")))
        data = test_render.decode(self.output(), "v")
        for t, x, y in [(15,80,32), (44,240,288)]:
            center = ((t*180+90)*320+x)*3
            self.assertLess(abs(data[center]-data[center+1]), 20)
            self.assertGreater(data[((t*180+18)*320+y)*3+2], 150)

    def test_repair_mix(self):
        self.approve()
        a, b = self.draft["clips"]
        a.update(picture=dict(tilt=1,crop=.1,stabilize=True,denoise=2,sharpen=.4),
                 mix=dict(highpass=90,denoise=6,presence=2,compress=2,center="keep",echo=.1,pan=-1))
        self.draft.update(loudness=-17)
        self.draft["clips"].append(dict(id="bed",asset=self.keys["music"],start=0,duration=2,
                                        mix=dict(duck="one",pan=1)))
        path = self.output()
        audio = array.array("h", test_render.decode(path, "a"))
        self.assertGreater(len(audio), 95000)
        self.assertGreater(max(audio), 100)
        self.assertEqual(len(test_render.decode(path, "v")), 60*180*320*3)

    def test_dry_and_duck(self):
        self.approve()
        a, b = self.draft["clips"]
        a.update(mix=dict(pan=-1))
        self.draft["clips"].append(dict(id="bed",asset=self.keys["music"],start=0,duration=2,
                                        mix=dict(duck="one",pan=1)))
        import subprocess
        def stereo():
            return array.array("h", subprocess.check_output(["ffmpeg","-v","error","-i",self.output(),
                                                             "-f","s16le","-"]))
        wet = stereo()
        del self.draft["clips"][-1]["mix"]["duck"]
        dry = stereo()
        def energy(data, pos):
            return sum(abs(x) for x in data[pos+1:pos+9600:2])
        self.assertLess(energy(wet,48000), .65*energy(dry,48000))
        self.assertGreater(energy(wet,168000), .85*energy(dry,168000))

    def test_cover(self):
        # Horizontal motion is timed in output seconds, even on a sped-up clip.
        src = self.root/"原件"/"pan.mkv"
        ff("-f","lavfi","-i","color=red:s=320x80:r=30:d=2",
           "-vf","drawbox=x=160:y=0:w=160:h=80:c=blue:t=fill","-c:v","ffv1",src)
        key = test_render.Render.add_source(self,src.name)
        a = dict(id="pan",asset=key,start=0,duration=1,speed=2,
                 picture={"cover":[[0,0,.5],[1,1,.5]]})
        self.draft.update(width=80,height=80,clips=[a])
        for option in ((),("--final",)):
            rgb = test_render.decode(self.output(*option),"v")
            for frame,channel in [(0,0),(11,0),(20,2),(29,2)]:
                self.assertGreater(rgb[((frame*80+40)*80+40)*3+channel],200)
        a.update(picture={"cover":[1,0]},grade=[{"saturation":1}])
        rgb = test_render.decode(self.output(),"v")
        for i in (0,79,80*79,80*80-1):
            self.assertGreater(rgb[i*3+2],200)
        a.update(asset=self.keys["still"],speed=1,picture={"cover":[[0,0,0],[1,1,1]]})
        self.write(self.draft)
        self.cli("validate",self.file,fails=True)

    def test_invalid(self):
        a, b = self.draft["clips"]
        for patch in [dict(picture={"cover":[-1,.5]}), dict(picture={"cover":[1]}),
                      dict(picture={"cover":[[1,.2,0],[0,.5,1]]}),
                      dict(motion=[[0,0,1],[0,1,1]]), dict(mix={"duck":"two"}),
                      dict(picture={"key":{"color":"x;null"}}), dict(mix={"pan":2}),
                      dict(picture={"matte":{"shape":"box","width":1,"motion":[]}})]:
            self.write({**self.draft, "clips":[{**a,**patch},b]})
            self.cli("validate", self.file, fails=True)


@unittest.skipUnless(importlib.util.find_spec("numpy"), "optional signal analysis")
class Signals(unittest.TestCase):
    cli = test_intake.Intake.cli

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root/"src"
        self.src.mkdir()
        self.cli("init","analysis")

    def test_sync(self):
        ff("-f","lavfi","-i","anoisesrc=seed=42:d=3",self.src/"ref.wav")
        ff("-i",self.src/"ref.wav","-af","adelay=235:all=1",self.src/"late.wav")
        ff("-f","lavfi","-i","anoisesrc=seed=11:d=3",self.src/"other.wav")
        ids = {Path(v["paths"][0]).stem:k for k,v in self.cli("scan",self.src)["assets"].items()}
        for a,b,field in [("ref","late","target_in"), ("late","ref","reference_in")]:
            r = self.cli("sync",ids[a],ids[b])
            self.assertEqual(r["status"], "candidate", r)
            self.assertAlmostEqual(r[field], .235, places=4)
            self.assertEqual(r["residual_seconds"], [0,0])
        self.assertEqual(self.cli("sync",ids["ref"],ids["other"])["status"], "uncertain")

    def test_cameras(self):
        ff("-f","lavfi","-i","anoisesrc=seed=77:d=4:r=48000","-af",
           "volume='if(between(t,0.1,0.4)+between(t,3.4,3.8),0.8,0)':eval=frame",
           self.src/"recorder.wav")
        for i,delay in enumerate([125,375]):
            ff("-f","lavfi","-i","testsrc2=s=160x90:r=24:d=5","-i",self.src/"recorder.wav",
               "-af",f"adelay={delay}:all=1","-c:a","aac",self.src/f"cam{i}.mp4")
        ids = {Path(v["paths"][0]).stem:k for k,v in self.cli("scan",self.src)["assets"].items()}
        for i,delay in enumerate([.125,.375]):
            r = self.cli("sync",ids["recorder"],ids[f"cam{i}"])
            self.assertEqual(r["status"], "candidate", r)
            self.assertAlmostEqual(r["target_in"],delay,places=3)
            self.assertTrue(all(abs(x)<.001 for x in r["residual_seconds"]))

    def test_ambiguous(self):
        ff("-f","lavfi","-i","sine=frequency=440:duration=2",self.src/"tone.wav")
        ff("-i",self.src/"tone.wav","-af","volume=0.5",self.src/"quiet.wav")
        a,b = self.cli("scan",self.src)["assets"]
        self.assertEqual(self.cli("sync",a,b)["status"], "uncertain")

    def test_track(self):
        ff("-f","lavfi","-i","color=black:s=160x160:r=10:d=1",
           "-f","lavfi","-i","color=0x242424:s=20x20:r=10:d=1",
           "-filter_complex","overlay=x=10+10*(n-1):y=60:enable='not(between(t,0.29,0.41))'",
           "-c:v","ffv1",self.src/"moving.mkv")
        k, = self.cli("scan",self.src)["assets"]
        r = self.cli("track",k,"--duration","1","--rate","10","--box",".025",".3375",".2",".2")
        self.assertEqual(r["lost"], [.3,.4], r)
        self.assertAlmostEqual(r["motion"][-1][1],110/160,places=2)

class DSP(unittest.TestCase):
    def test_latency(self):
        import subprocess
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
        try:
            import effects
        finally:
            sys.path.pop(0)
        for fx in [dict(denoise=6), dict(dialogue=2), dict(denoise=6, center="voice")]:
            graph = ",".join(["aformat=channel_layouts=stereo", *effects.audio(fx)])
            data = array.array("f", subprocess.check_output([
                "ffmpeg","-v","error","-f","lavfi","-i",
                "aevalsrc='if(eq(n,4800)+eq(n,47520),0.8,0)':s=48000:d=1",
                "-af",graph,"-f","f32le","-ac","1","-"]))
            for pos in (4800,47520):
                self.assertGreater(data[pos], .05)
                self.assertEqual(data[pos], max(data[pos-100:pos+100]))

    def test_background(self):
        import subprocess
        raw = subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i",
              "color=blue:s=160x90:d=1:r=10,format=yuva444p,drawbox=x=10:y=10:w=30:h=30:"
              "t=fill:c=white:enable='gte(t,0.5)',backgroundkey=threshold=1:similarity=0.1:blend=0.04,alphaextract",
              "-f","rawvideo","-"])
        self.assertLess(raw[20*160+20],10)
        self.assertGreater(raw[9*160*90+20*160+20],240)
        self.assertLess(raw[9*160*90+20*160+100],10)
