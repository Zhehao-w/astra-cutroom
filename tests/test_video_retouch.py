import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_intake import CLI, ff

available = all(importlib.util.find_spec(p) for p in ("PIL","numpy","cv2"))
if available:
    sys.path.insert(0,str(CLI.parent))
    import numpy as np
    import video_retouch as v
    from portrait_cues import Picks,cues
    sys.path.pop(0)


@unittest.skipUnless(available,"optional portrait packages")
class Video(unittest.TestCase):
    def test_fade_is_local_and_does_not_cross_cuts(self):
        emitted = []
        queue = v.Lookahead(lambda info,img: emitted.append((info,img)))
        def push(t,cut=False,keys=()):
            base = np.zeros((2,4,3),np.uint8)
            edit = base.copy()
            regions = {}
            for key in keys:
                area = np.s_[:,key*2:key*2+2]
                regions[key] = area,np.ones((2,2),bool)
                edit[area] = 120
            queue.push(dict(time=t,cut=cut,fade=[]),base,edit,regions)
        push(0,keys=(0,1))
        push(.04,keys=(1,))
        push(.08,cut=True)
        self.assertEqual(len(emitted),2)
        self.assertEqual(emitted[0][0]["fade"],[0])
        self.assertEqual(emitted[0][1][0,:,0].tolist(),[40,40,120,120])
        self.assertEqual(emitted[1][1][0,:,0].tolist(),[0,0,120,120])
        queue.flush()
        self.assertFalse(emitted[-1][1].any())

    def setUp(self):
        self.frame = np.full((160,320,3),90,np.uint8)
        p = np.full((478,2),80,np.float32)
        p[[234,454,33,263,10,152]] = [(30,80),(130,80),(60,60),(100,60),(80,20),(80,140)]
        mask = np.zeros((160,320),np.uint8)
        mask[40:120,45:115] = 255
        self.face = dict(track=1,box=[30,20,130,140],review=False,status="continued",
                         points=p,skin=mask)
        self.seq = v.Sequence({1},{"light":.7})

    def apply(self,t,faces,cut=False):
        out,states = self.seq.apply(dict(time=t,cut=cut,rejected=0),self.frame,faces)
        return out,states[1]

    def test_pause_reset_and_isolation(self):
        other = dict(self.face,track=2,box=[190,20,290,140],
                     points=self.face["points"]+[160,0],skin=np.roll(self.face["skin"],160,1))
        for i in range(6):
            out,state = self.apply(i*.04,[other,self.face])
            np.testing.assert_array_equal(out[:,160:],self.frame[:,160:])
        self.assertEqual(state,"applied")
        self.assertGreater(out[80,80,0],90)
        out,state = self.apply(.24,[other])
        self.assertEqual(state,"missing")
        np.testing.assert_array_equal(out,self.frame)
        for s in ("reacquired","position_only","ambiguous"):
            self.assertEqual(self.apply(.28,[dict(self.face,status=s)])[1],"review")
        self.assertEqual(self.apply(.32,[self.face])[1],"ramp")
        self.assertEqual(self.apply(.36,[self.face],True)[1],"ramp")
        self.assertEqual(self.seq.history[1][1],.36)
        self.assertEqual(self.apply(.4,[self.face,dict(other,box=self.face["box"])])[1],"overlap")
        self.assertFalse(self.seq.history)
        self.assertEqual(self.apply(.44,[dict(self.face,review=True)])[1],"review")
        self.assertEqual(self.apply(.48,[dict(self.face,points=self.face["points"]*.3)])[1],"geometry")

    def test_motion_and_occlusion(self):
        old = v.stabilize(self.face,None,0)
        pts = self.face["points"]+[3,0]
        pts[1,0] += 2
        mask = np.roll(self.face["skin"],3,1)
        mask[55:65,65:75] = 0
        mask[80,120] = 255
        moved = dict(self.face,points=pts.astype(np.float32),skin=mask)
        _,_,p,m = v.stabilize(moved,old,.033)
        self.assertTrue(83<p[1,0]<85)
        self.assertEqual(p[33,0],63)
        self.assertEqual(m[60,70],0)
        self.assertTrue(0<m[80,120]<255)
        mask[50:120] = 0
        self.assertIsNone(v.stabilize(moved,old,.033))
        self.assertIsNone(v.stabilize(self.face,old,.5))

    def test_selection_keeps_expression(self):
        cue = cues(self.frame,self.face["box"],self.face["points"])
        self.assertTrue(cue["blink_hint"])
        self.assertEqual(cue["center"],[.25,.5])
        picks = Picks()
        for i,review in enumerate([False,True]):
            picks.add(dict(time=i,frame=i,faces=[dict(self.face,review=review,
                                                      cues=dict(cue,sharpness=i+1))]))
        track = picks.tracks[1]
        self.assertEqual(track["blink_frames"],2)
        self.assertEqual(track["best"]["frame"],0)
        self.assertEqual(track["review_frames"],1)

    def test_variable_time(self):
        buf = io.BytesIO()
        clock = v.Clock(buf,10.)
        for t,i in [(1.,0),(1.1,1),(1.33,2)]:
            clock.push(t,np.uint8(i))
        clock.until(.4)
        self.assertEqual(list(buf.getvalue()),[0,1,1,2])
        with self.assertRaises(ValueError):
            clock.push(1.2,np.uint8(3))

    def test_stream_and_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root/"clip.mkv"
            ff("-f","lavfi","-i","color=gray:s=640x320:r=10:d=0.5","-f","lavfi","-i",
               "sine=d=0.5","-c:v","ffv1","-c:a","pcm_s16le",source)
            a = SimpleNamespace(source=source,analysis=root,models=root,look=root/"look.json",
                                directory=root/"preview",face=[1])
            v.profiles.write_look(a.look,{"light":.7})
            index = dict(sha256=v.media.digest(source),frames=5,limit=320,picks={"1":{}})
            (root/"summary.json").write_text(json.dumps(index))
            rows = [dict(time=i/10,frame=i,cut=False,rejected=0,size=[320,160],
                         faces=[dict(track=1,status="continued",review=False,box=self.face["box"])])
                    for i in range(5)]
            (root/"frames.jsonl").write_text("".join(json.dumps(r)+"\n" for r in rows))

            def run(*args,on_frame):
                for row in rows:
                    on_frame(row,self.frame,[self.face])
                return index

            with patch.object(v.face_analysis,"analyze",run):
                result = v.preview(a)
                self.assertEqual(result["preview_frames"],5)
                meta = v.media.probe(a.directory/"preview.mp4")
                self.assertAlmostEqual(meta["duration"],.5,delta=.03)
                self.assertEqual([s["codec_type"] for s in meta["tracks"]],["video","audio"])
                a.directory = root/"full"
                a.master = True
                master = v.preview(a)
                self.assertEqual(master["size"],[640,320])
                self.assertEqual(len(master["portrait"]),64)
                movie = a.directory/"portrait.mkv"
                self.assertEqual(master["bytes"],movie.stat().st_size)
                end = list(v.face_analysis.frames(movie,640))[-1][1]
                self.assertGreater(int(end[160,160,0]),int(end[160,500,0]))
                a.directory = root/"partial"
                a.plan = dict(clips=[dict(asset=index["sha256"],id=str(i),src=i/10,visual=True,
                                         speed=1,length=.1,freeze=False) for i in [0,1,2,4]])
                a.clip = ["1","4"]
                a.limit_mib = 1
                short = v.preview(a)
                self.assertEqual(short["cache_bytes"],master["bytes"]+short["bytes"])
                self.assertEqual(short["layout"]["ranges"],[[1,2],[4,5]])
                self.assertEqual(short["processed_frames"],2)
                self.assertEqual(short["saved_frames"],3)
                self.assertLess(short["bytes"],master["bytes"])
                self.assertEqual(len(list(v.face_analysis.frames(a.directory/"portrait.mkv",640))),2)
                a.directory = root/"over"
                with patch.object(v,"occupied",return_value=1024**2-1):
                    with self.assertRaisesRegex(ValueError,"budget"):
                        v.preview(a)
                self.assertFalse(a.directory.exists())
                self.assertTrue(movie.exists())
                a.directory = root/"mismatch"
                rows[1]["faces"][0]["track"] = 2
                with self.assertRaisesRegex(ValueError,"track mismatch"):
                    v.preview(a)
                self.assertFalse(a.directory.exists())
                source.write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError,"rerun faces"):
                    v.preview(a)

    def test_recovery(self):
        self.apply(0,[self.face])
        bad = dict(self.face,points=self.face["points"]+np.float32([60,0]))
        for i in range(1,9):
            out,state = self.apply(i/60,[bad if i%2 else self.face])
            self.assertIn(state,("unstable","settling"))
            np.testing.assert_array_equal(out,self.frame)
        levels = [int(self.apply(i/60,[self.face])[0][80,80,0]) for i in range(9,26)]
        self.assertEqual(levels,sorted(levels))
        self.assertGreater(levels[-1],levels[0])
        self.assertEqual(self.apply(.44,[dict(self.face,review=True)])[1],"review")
        self.assertEqual(self.apply(.46,[self.face])[1],"settling")
        self.assertEqual(self.apply(.48,[self.face],True)[1],"ramp")

    def test_ranges_and_vfr(self):
        ranges = v.portrait_ranges
        base = dict(asset="x",visual=True,freeze=False,src=.1,speed=2,length=.1)
        plan = dict(clips=[dict(base,id="a"),dict(base,id="b",src=.2),
                           dict(base,id="still",freeze=True,src=.6)])
        layout = ranges.mapping(plan,"x",None,10,8)
        self.assertEqual(layout["ranges"],[[1,4],[6,7]])
        copies,blocks = ranges.selection([0,.1,.32,.6,.7],layout)
        self.assertEqual(copies,{1:2,2:1,3:1})
        self.assertEqual(blocks,[[1,3]])
        with self.assertRaises(ValueError):
            ranges.mapping(plan,"x",["missing"],10,8)
