"""build_plan.py: spec -> questpack files, ordering, and the overwrite guard."""
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
import json
import tempfile
import unittest
from pathlib import Path

from _common import SCRIPTS  # noqa: F401

import boundless_book as bb  # noqa: E402
import build_plan as bp  # noqa: E402


def spec():
    return json.loads(json.dumps(bp.EXAMPLE))


class Build(unittest.TestCase):
    def test_example_layout(self):
        files = bp.build(spec())
        self.assertIn("boundless/pack.json", files)
        self.assertIn("data/mypack/quests/categories/start.json", files)
        self.assertIn("data/mypack/quests/sub-category/01-start_basics.json", files)
        # quests without a sub-category list first
        self.assertIn("data/mypack/quests/start/010-start_welcome.json", files)
        self.assertIn("data/mypack/quests/start/020-start_logs.json", files)
        q = files["data/mypack/quests/start/020-start_logs.json"]
        self.assertEqual(q["completion"]["complete"], [{"collect": "#minecraft:logs", "count": 32}])
        self.assertEqual(q["reward"], {"items": [{"item": "minecraft:chest", "count": 4}], "exp": "points", "count": 100})
        self.assertEqual(q["status"], "planned")

    def test_targets(self):
        t = lambda x: bp.target(x, "q")  # noqa: E731
        self.assertEqual(t(["collect", ["a:x", "a:y"], 4]), {"collect": "a:x", "acceptedItems": ["a:x", "a:y"], "count": 4})
        self.assertEqual(t(["kill", ["m:a", "m:b"], 3]), {"kill": "m:a", "acceptedMobs": ["m:a", "m:b"], "count": 3})
        self.assertEqual(t(["advancement", "minecraft:story/root"]), {"achieve": "minecraft:story/root"})
        self.assertEqual(t(["check"]), {"check": True})
        self.assertEqual(t(["xp", "levels", 30]), {"xp": "levels", "count": 30})
        self.assertEqual(t(["field", "42", "the answer"]), {"field": "42", "field_text": "the answer"})
        self.assertEqual(t({"observe": "minecraft:bee"}), {"observe": "minecraft:bee"})
        with self.assertRaises(bp.SpecError):
            t(["teleport", "x"])

    def test_sub_order_and_padding(self):
        s = spec()
        cat = s["categories"][0]
        cat["subs"] = [{"id": "s%d" % i} for i in range(12)]
        cat["quests"] = [{"id": "q%d" % i, "sub": "s%d" % (11 - i)} for i in range(12)]
        files = bp.build(s)
        subs = sorted(f for f in files if "/sub-category/" in f)
        self.assertEqual([files[f]["id"] for f in subs], ["s%d" % i for i in range(12)])
        quests = sorted(f for f in files if "/quests/start/" in f)
        self.assertEqual([files[f]["sub-category"] for f in quests], ["s%d" % i for i in range(12)])

    def test_errors(self):
        s = spec()
        s["categories"][0]["quests"][1]["sub"] = "nope"
        with self.assertRaises(bp.SpecError):
            bp.build(s)
        s = spec()
        s["categories"][0]["quests"][1]["id"] = "start_welcome"
        with self.assertRaises(bp.SpecError):
            bp.build(s)

    def test_loads_like_the_mod(self):
        with tempfile.TemporaryDirectory() as d:
            plan = Path(d) / "plan"
            bp.write(bp.build(spec()), plan, Path(d) / "m.json")
            book = bb.load_book(plan, include_disabled=True)
            self.assertEqual(set(book.quests), {"start_welcome", "start_logs"})
            self.assertEqual(set(book.categories), {"start"})


class Guard(unittest.TestCase):
    def test_refuses_after_hand_edit(self):
        with tempfile.TemporaryDirectory() as d:
            plan, man = Path(d) / "plan", Path(d) / "m.json"
            files = bp.build(spec())
            bp.write(files, plan, man)
            bp.write(files, plan, man)  # unchanged: fine
            edited = plan / "data/mypack/quests/start/010-start_welcome.json"
            edited.write_text(edited.read_text().replace("planned", "tested"))
            with self.assertRaises(bp.SpecError):
                bp.write(files, plan, man)
            bp.write(files, plan, man, force=True)
            self.assertIn('"planned"', edited.read_text())

    def test_refuses_foreign_dir(self):
        with tempfile.TemporaryDirectory() as d:
            plan = Path(d) / "plan"
            (plan / "x").mkdir(parents=True)
            (plan / "x" / "a.json").write_text("{}")
            with self.assertRaises(bp.SpecError):
                bp.write(bp.build(spec()), plan, Path(d) / "m.json")

    def test_default_manifest(self):
        m = bp.default_manifest("/r/quests/boundless/mypack")
        self.assertEqual(m, Path("/r/quests/.work/mypack/boundless/build_manifest.json"))


if __name__ == "__main__":
    unittest.main()
