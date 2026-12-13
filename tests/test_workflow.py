import json
from pathlib import Path
import unittest

import test_render


class Workflow(unittest.TestCase):
    setUp = test_render.Render.setUp
    cli = test_render.Render.cli
    approve = test_render.Render.approve
    write = test_render.Render.write

    def render(self, *options):
        self.write(self.draft)
        return self.cli("render", self.file, *options)["render_id"]

    def test_resume_revision_delivery(self):
        self.approve()
        self.write({"temperature":0.1})
        lut = self.cli("lut-create", self.file, "--size", "17")["lut"]
        self.draft.update(beats=[9.2], clips=[
            dict(id="open",asset=self.keys["red"],start=0,duration=1),
            dict(id="middle",asset=self.keys["still"],start={"clip":"open","edge":"end"},
                 duration=8,zoom=1.15,grade=[{"lut":lut}]),
            dict(id="tail",asset=self.keys["blue"],start={"clip":"middle","edge":"end"},duration=2),
            dict(id="sound",asset=self.keys["music"],start={"clip":"tail"},duration=2),
            dict(id="lock",text="停顿",start={"beat":0},duration=.5)])
        preview = self.render()
        self.assertEqual(self.cli("status")["workflow"]["next"],"screen")
        self.assertEqual(self.cli("locate",preview,"--at","4")["matches"][0]["id"],"middle")
        self.assertEqual(self.cli("locate",preview,"--query","blue")["matches"][0]["id"],"tail")
        result = self.cli("screen", preview)
        self.assertTrue(result["screening"]["technical"]["silence"])
        self.assertTrue((Path(result["evidence"])/"listen.wav").is_file())
        self.write(dict(picture="切点正常",sound="保留首尾",pacing="中段拖长",warnings="中间有意留白",
                        findings=[dict(at=4,issue="中段太长",action="缩短两秒")]))
        self.cli("verdict",preview,"revise",self.file)
        status = self.cli("status","--verify")
        self.assertEqual(status["workflow"]["reviews"]["decision"],"revise")
        args = ("revise",preview,self.file,"--allow","middle","--feedback","中间缩短两秒")
        self.draft["clips"][1]["duration"] = 6
        self.draft["clips"][2]["gain"] = .3
        self.write(self.draft)
        self.assertIn("protected",self.cli(*args,fails=True))
        self.draft["clips"][2].pop("gain")
        self.write(self.draft)
        self.assertFalse(self.cli(*args)["saved"])
        self.draft["clips"][-1]["start"] = {"clip":"tail","offset":.2}
        self.write(self.draft)
        revision = self.cli(*args,"--allow","lock","--resolution","标题随尾镜移动")
        self.assertEqual(revision["diff"]["frame_delta"],-60)
        self.assertIn({"id":"tail","frames":-60},revision["diff"]["moved"])
        digest = self.cli("status")["workflow"]["changes"]["timeline"]
        final = self.cli("produce",digest,"--final")["render_id"]
        self.cli("deliver",final,fails=True)
        check = self.cli("screen",final)
        self.assertAlmostEqual(check["screening"]["technical"]["duration"],9)
        self.write(dict(picture="尾镜蓝底",sound="首尾提示音",pacing="中段六秒",
                        warnings="尾镜颜色变化刻意，静音保留"))
        self.cli("verdict",final,"pass",self.file)
        self.assertEqual(self.cli("status")["workflow"]["next"],"deliver")
        master = self.cli("deliver",final)
        self.assertEqual(self.cli("status")["workflow"]["next"],"delivered")
        self.assertEqual(master["timeline"],digest)
        self.assertEqual(self.cli("deliver",final),master)
        self.cli("deliver",preview,fails=True)
        dest = self.root/"打包"
        bundle = self.cli("pack",dest)
        self.assertTrue(bundle["complete"])
        self.assertIn(".cutroom/luts/"+lut+".cube",bundle["files"])
        self.assertNotIn(str(self.root), (dest/".cutroom/state.json").read_text(encoding="utf8"))
        self.cli("pack",dest,fails=True)
        (self.root/"原件").rename(self.root/"unavailable")
        self.root = dest.rename(self.root/"移动后的工程")
        self.assertNotIn("needs_rescan", self.cli("status","--verify"))
        restored = self.cli("produce",digest)
        self.assertEqual(restored["frames"],270)
        self.assertNotIn("needs_rescan", self.cli("status","--verify"))

    def test_archive_exclusions_and_damage(self):
        self.approve()
        self.render()
        self.write({self.keys["blue"]:"需从授权库重新获取"})
        (self.root/"原件"/"red.mkv").write_bytes(b"damaged")
        bundle = self.cli("pack",self.root/"partial","--exclude",self.file)
        self.assertFalse(bundle["complete"])
        self.assertEqual(len(bundle["missing"]),1)
        self.assertEqual(len(list((self.root/"partial/media").iterdir())),2)

    def test_review_integrity(self):
        self.approve()
        final = self.render("--final")
        self.write(dict(picture="测试",sound="测试",pacing="测试",warnings="测试"))
        self.cli("verdict",final,"pass",self.file,fails=True)
        result = self.cli("screen",final,"--at","0.5")
        self.cli("verdict",final,"revise",self.file,fails=True)
        self.cli("verdict",final,"pass",self.file)
        self.cli("screen",final,"--at","1.5")
        self.cli("deliver",final,fails=True)
        Path(result["file"]).write_bytes(b"changed")
        self.cli("verdict",final,"pass",self.file,fails=True)

    def test_black_and_silence(self):
        self.approve()
        self.draft["clips"][0].update(start=.5,gain=0)
        result = self.cli("screen", self.render())["screening"]["technical"]
        self.assertTrue(result["black"])
        self.assertTrue(result["silence"])
        self.assertAlmostEqual(result["black"][0][1],.5,places=1)
