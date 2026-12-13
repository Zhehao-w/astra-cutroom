import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_intake import CLI

sys.path.insert(0,str(CLI.parent))
import bundle
import cutroom
import media
import portrait
import portrait_privacy as privacy
import profiles
import project
sys.path.pop(0)


class Isolation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.look = self.root/"参考.json"
        profiles.write_look(self.look,dict(light=.25,blush=.3))

    def use(self,*args):
        return cutroom.main(cutroom.parser().parse_args(["profile","temporary",*map(str,args)]))

    def test_temporary_pair_and_override(self):
        out = self.root/"out.json"
        override = self.root/"patch.json"
        profiles.write_look(override,dict(light=-.1))
        sample = dict(vector=[1]+[0]*127,token="private",size=[30,40],box=[1,2,3,4],
                      rgb=[12,14,16],contrast=5)
        with patch.object(profiles,"reference",side_effect=[sample,dict(sample,contrast=8)]), \
                patch.object(profiles,"load",side_effect=AssertionError):
            result = self.use("--look",self.look,"--override",override,"--output",out,
                              "--photo","secret.jpg","--face",1,"--models",self.root,
                              "--after","second.jpg","--after-face",2)
        self.assertEqual(result["reference"]["contrast_delta"],3)
        self.assertEqual(set(result["reference"]),{"contrast","rgb","contrast_delta","rgb_delta"})
        self.assertEqual(profiles.read_look(out),dict(light=-.1,blush=.3))
        self.assertEqual(set(json.loads(out.read_text())),{"controls","format"})
        self.assertNotIn("secret",json.dumps(result))
        self.assertFalse(list(self.root.rglob(profiles.FILE)))
        with self.assertRaises(FileExistsError):
            self.use("--look",self.look,"--output",out)

    def test_invalid_import_and_vault(self):
        with self.assertRaises(ValueError):
            cutroom.main(cutroom.parser().parse_args(["profile","--vault",str(self.root),
                                                      "temporary","--look",str(self.look)]))
        for args in [[],["--face",1],["--look",self.look,"--after","x"]]:
            with self.assertRaises(ValueError):
                self.use(*args)
        for raw in ['{"light":0,"light":1}','{"box":[1]}','{"light":true}','{"light":NaN}']:
            self.look.write_text('{"format":"cutroom-look-v1","controls":'+raw+'}')
            with self.assertRaises(ValueError):
                self.use("--look",self.look)

    def test_private_tree_and_stale_bundle(self):
        root = self.root/"media"
        marked = root/"预览"
        nested = marked/"child"
        nested.mkdir(parents=True)
        privacy.mark(marked)
        (nested/"private.jpg").write_bytes(b"secret")
        old = root/"old"
        old.mkdir()
        (old/profiles.FILE).touch()
        (old/"private.png").write_bytes(b"secret")
        public = root/"regular"
        public.mkdir()
        file = public/"a.png"
        file.write_bytes(b"normal")
        key = media.digest(file)
        state = dict(assets={},issues=[],stage="intake",notes=[],renders={})
        store = self.root/".cutroom"
        store.mkdir()
        with patch.object(media,"probe",return_value={"kind":"image"}) as probe:
            project.scan(state,root,store,lambda:None)
            probe.assert_called_once_with(file)
        self.assertEqual(list(state["assets"]),[key])
        with self.assertRaises(ValueError):
            project.scan(state,nested,store,lambda:None)
        packed = bundle.pack(state,store,self.root/"packed",{})
        self.assertTrue(packed["complete"])
        self.assertEqual(len(list((self.root/"packed"/"media").iterdir())),1)
        privacy.mark(public)
        with self.assertRaises(ValueError):
            project.source(state,key)
        second = bundle.pack(state,store,self.root/"blocked",{})
        self.assertFalse(second["complete"])
        self.assertFalse(list((self.root/"blocked"/"media").iterdir()))

    @unittest.skipUnless(importlib.util.find_spec("PIL"),"optional Pillow")
    def test_unicode_io(self):
        sys.path.insert(0,str(CLI.parent))
        try:
            self.assertTrue(all(portrait.photo_io().values()))
        finally:
            sys.path.pop(0)
