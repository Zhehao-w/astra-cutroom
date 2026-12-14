import subprocess
import tempfile
from array import array
from pathlib import Path
import sys
import unittest

import test_render

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import grade


class ColorMath(unittest.TestCase):
    def test_neutral_and_skin(self):
        rgb = (.74, .52, .35)
        self.assertEqual(grade.transfer({})(rgb), rgb)
        cold = grade.transfer({"temperature": -1})(rgb)
        safe = grade.transfer({"temperature": -1, "skin": 1})(rgb)
        self.assertLess(abs(safe[0]-rgb[0]), abs(cold[0]-rgb[0]))
        self.assertGreater(grade.transfer({"exposure": 1})((.3,)*3)[0], .4)
        self.assertLess(grade.transfer({"highlights": -.5})((.8,)*3)[1], .8)
        self.assertGreater(grade.transfer({"shadows": .5})((.2,)*3)[1], .2)

    def test_curve_hsl(self):
        layer = grade.normalize({"curves":{"r":[[0,0],[.5,.8],[1,1]]}})
        self.assertEqual(grade.transfer(layer)((.5,)*3), (.8,.5,.5))
        layer = grade.normalize({"hsl":[{"hue":0,"width":25,"shift":120}]})
        self.assertAlmostEqual(grade.transfer(layer)((1.,0.,0.))[1], 1)
        self.assertEqual(grade.transfer(layer)((0.,0.,1.)), (0.,0.,1.))
        for bad in [{"curves":{"rgb":[[0,0],[0,.5]]}},{"lut":"../other"},
                    {"keys":[]},{"gamma":0},{"mask":{"shape":"bad"}}]:
            with self.assertRaises(ValueError):
                grade.normalize(bad)

    def test_precision_before_compositing(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            graph = grade.graph([{"gamma":1.1}, {"contrast":.92}], work, work,
                                "probe", rgb_only=True)
            ramp = array("H", (i*64 for i in range(1024)))
            if sys.byteorder == "big":
                ramp.byteswap()
            raw = subprocess.check_output([
                "ffmpeg", "-v", "error", "-f", "rawvideo", "-video_size", "1024x2",
                "-pixel_format", "gbrp16le", "-i", "-", "-filter_complex",
                "[0:v]"+graph+"[graded]", "-map", "[graded]", "-frames:v", "1",
                "-f", "rawvideo", "-pix_fmt", "gbrp16le", "-"
            ], input=ramp.tobytes()*6, cwd=work)
            self.assertGreater(len(set(array("H", raw[:2048]))), 1000)

    def test_cube_order(self):
        rows = grade.cube({}, 2).decode().splitlines()
        self.assertEqual(len(rows), 9)
        self.assertEqual(list(map(float, rows[2].split())), [1.,0.,0.])
        self.assertEqual(list(map(float, rows[5].split())), [0.,0.,1.])


class Grades(unittest.TestCase):
    setUp = test_render.Render.setUp
    cli = test_render.Render.cli
    approve = test_render.Render.approve
    output = test_render.Render.output
    write = test_render.Render.write

    def test_layers_and_mask(self):
        self.approve()
        self.draft.update(grade=[{"exposure":-2,"mask":{"shape":"box","width":.5},
                                 "keys":[[0,0],[{"beat":1},1]]}],
                          asset_grades={self.keys["red"]:[{"contrast":1}]},
                          scene_grades={"day":[{"gamma":1}]})
        self.draft["clips"][0].update(scene="day",grade=[{"temperature":0}])
        raw = test_render.decode(self.output(), "v")
        def red(frame,x):
            return raw[(frame*320*180+90*320+x)*3]
        self.assertGreater(red(0,160)-red(26,160),70)
        self.assertLess(abs(red(0,10)-red(26,10)),10)
        self.assertGreater(red(14,160),red(26,160))
        self.assertGreater(red(0,160),red(14,160))
        self.assertEqual(len(self.cli("validate", self.file)["clips"][0]["layers"]),4)

    def test_lut_and_alpha(self):
        self.approve()
        self.write({"hsl":[{"hue":0,"width":50,"shift":120}]})
        created = self.cli("lut-create", self.file, "--size","17")
        stored = self.cli("lut-import",created["file"])
        self.draft["clips"][0]["grade"]=[{"lut":stored["lut"]}]
        self.draft["clips"][1].update(start=0,box=[0,0,.5,1],grade=[{"grain":.2,"glow":.1}])
        raw = test_render.decode(self.output("--final"),"v")
        self.assertGreater(raw[1],180)  # green visible through transparent top letterbox
        self.assertGreater(raw[(320*90+80)*3+2],180)
        Path(stored["file"]).write_bytes(b"broken")
        self.assertIn("checksum",self.cli("render",self.file,fails=True))

    def test_color_evidence(self):
        self.write([{"exposure":-2,"keys":[[0,0],[1,1]]}])
        result = self.cli("color",self.keys["red"],"--reference",self.keys["blue"],
                          "--look",self.file,"--time","1")
        self.assertTrue(Path(result["suggested_preset"]).is_file())
        self.assertLess(result["variants"][0]["delta"]["rgb_mean_delta"][0],-.3)
        self.assertLess(abs(result["variants"][1]["remaining_delta"]["rgb_mean_delta"][0]),
                        abs(result["reference_delta"]["rgb_mean_delta"][0]))
        for path in result["original"]["scopes"].values():
            self.assertTrue(Path(path).read_bytes().startswith(b"\x89PNG"))
        self.assertEqual(self.cli("status")["stage"],"awaiting_confirmation")
        self.cli("render",self.file,fails=True)

    def test_bad_lut(self):
        self.file.write_text("LUT_3D_SIZE 2\n0 0 0\n")
        self.assertIn("incomplete",self.cli("lut-import", self.file, fails=True))
        self.write({"exposure":1,"grain":.1})
        self.cli("lut-create",self.file,fails=True)

    def test_change_context(self):
        from color_review import change_check
        clip = dict(first=30,stop=90,fade_in=.2,fade_out=.3)
        for left,right,expected in [(29,30,"cut"),(30,45,"fade-in"),(60,89,"fade-out"),
                                    (48,49,"adjacent"),(40,55,"interval")]:
            self.assertIn(expected,change_check([clip],left,right,30))
        self.assertNotIn("cut",change_check([],29,30,30))

    def test_review_cut(self):
        self.approve()
        self.draft["grade"] = [{"temperature":.3, "mix":.5}]
        self.write(self.draft)
        result = self.cli("render",self.file)
        report = self.cli("color-check",result["render_id"])
        self.assertEqual([row["frame"] for row in report["samples"]], [0,29,30,59])
        self.assertIn([29,30], [w.get("frames") for w in report["warnings"]])
        Path(result["file"]).write_bytes(b"replaced")
        self.assertIn("changed render",self.cli("color-check",result["render_id"],fails=True))

    def test_grade_anchor_and_trial_boundary(self):
        self.draft["grade"] = [{"fade":.3, "keys":[[{"clip":"one","source":.15},0],
                                                   [{"beat":1},1]]}]
        self.write(self.draft)
        self.cli("decide","1","trial","只试剪","--scope","2s","--trial-plan",self.file)
        self.draft["grade"][0]["fade"] = .4
        self.write(self.draft)
        self.assertIn("exact approved", self.cli("render",self.file,fails=True))
        self.draft["grade"][0]["keys"].reverse()
        self.write(self.draft)
        self.assertIn("increasing",self.cli("validate",self.file,fails=True))
