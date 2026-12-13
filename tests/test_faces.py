import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

from test_intake import ff

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import face_analysis as faces
sys.path.pop(0)


class Frames(unittest.TestCase):
    def test_tiles(self):
        self.assertEqual(list(faces.boxes(320,320)), [(0,0,320,320)])
        for w,h in ((960,540),(540,960)):
            windows = list(faces.boxes(w,h))[1:]
            self.assertEqual(windows[0][:2], (0,0))
            self.assertEqual(windows[-1][2:], (w,h))
            self.assertTrue(all(faces.overlap(a,b)>0 for a,b in zip(windows, windows[1:])))

    def test_unverified_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with self.assertRaises(FileNotFoundError):
                faces.analyze(base/"pic.jpg", base, base/"result")
            self.assertFalse((base/"result").exists())


@unittest.skipUnless(importlib.util.find_spec("numpy"), "optional face analysis")
class Tracking(unittest.TestCase):
    def setUp(self):
        import numpy as np
        self.np = np
        self.a = ([1,1,10,10], np.array([1.,0.]))
        self.b = ([20,1,30,10], np.array([0.,1.]))
        self.tracks = faces.Tracks()

    def test_coverage(self):
        a = self.np.array([[255,255],[0,0]],dtype="uint8")
        self.assertEqual(faces.coverage_count([a,a.T]).tolist(), [[2,1],[1,0]])

    def test_order_gap_and_cut(self):
        update = self.tracks.update
        self.assertEqual(update(0,[self.a,self.b]), [(1,"new"),(2,"new")])
        self.assertEqual(update(.05,[self.b,self.a]), [(2,"continued"),(1,"continued")])
        self.assertEqual(update(.1,[]), [])
        self.assertEqual(update(.4,[self.a]), [(1,"reacquired")])
        self.assertEqual(update(1.6,[self.a]), [(3,"new")])
        self.assertEqual(update(1.7,[self.a],True), [(4,"new")])

    def test_position_only_does_not_extend_identity(self):
        update = self.tracks.update
        update(0,[self.a])
        other = (self.a[0], self.b[1])
        self.assertEqual(update(.02,[other]), [(1,"position_only")])
        self.assertEqual(update(.06,[other]), [(2,"new")])

    def test_ambiguous(self):
        self.tracks.update(0,[self.a])
        result = self.tracks.update(.1,[self.a,self.a])
        self.assertEqual(result, [(2,"ambiguous"),(3,"ambiguous")])

    def test_times(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)/"test.mkv"
            ff("-f","lavfi","-i","testsrc2=s=160x90:r=10:d=0.5","-vf",
               "select='not(eq(n,2))'","-fps_mode","vfr","-c:v","ffv1",src)
            self.assertEqual([t for t,_ in faces.frames(src,320)], [0,.1,.3,.4])
