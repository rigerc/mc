"""Consumers run on an old-format graph (no source/progression/fluids keys) and on a JEI graph."""
import json
import subprocess
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
import tempfile
import unittest
from pathlib import Path

from _common import FIXTURE, SCRIPTS

import graph_model as gm  # noqa: E402
import jei_source as jei  # noqa: E402

OLD_GRAPH = {
    "mods": ["demo"],
    "mod_metadata": {"demo": {"id": "demo", "name": "Demo", "item_count": 2, "recipe_count": 1,
                              "processing_recipe_count": 0, "max_tier": 1, "content_mod": True}},
    "items": {"demo": ["demo:gear", "demo:plate"]},
    "display_names": {"demo:gear": "Gear", "demo:plate": "Plate"},
    "tags": {}, "edges": {"demo:plate": ["demo:gear"]},
    "tiers": {"demo:gear": 0, "demo:plate": 1},
    "craftable": ["demo:plate"],
    "recipes": [{"id": "demo:plate", "type": "minecraft:crafting_shaped", "result_item": "demo:plate",
                 "result_count": 1, "ingredients": [{"kind": "item", "value": "demo:gear"}]}],
    "loot": {}, "obtainable_from_loot": {}, "inputs": {"jars": "x"}, "coverage": {},
}


def run(*args):
    return subprocess.run([sys.executable, "-I", *map(str, args)], capture_output=True, text=True)


class BackCompat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.old = root / "old.json"
        cls.old.write_text(json.dumps(OLD_GRAPH))
        cls.new = root / "new.json"
        cls.new.write_text(json.dumps(gm.assemble_graph(jei.load_model(FIXTURE), [], [])))
        cls.plan = root / "plan"
        (cls.plan / "chapters").mkdir(parents=True)
        (cls.plan / "quests" / "main").mkdir(parents=True)
        (cls.plan / "chapters" / "main.json").write_text(json.dumps(
            {"name": "Main", "icon": {"item": "demo:gear"}, "order": 1}))
        (cls.plan / "quests" / "main" / "plate.json").write_text(json.dumps({
            "title": "Plate", "description": "Make a plate.", "icon": {"item": "demo:plate"},
            "chapter": "main", "sort_order": 10, "prerequisites": [],
            "objectives": [{"type": "questlog:item_obtain", "item": "demo:plate"}],
            "rewards": [{"type": "questlog:experience", "experience": 10}]}))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_consumers_on_old_graph(self):
        for cmd in (["discover.py", "mods", self.old], ["discover.py", "find", self.old, "plate"],
                    ["discover.py", "item", self.old, "demo:plate"],
                    ["palette.py", self.old, "--list"], ["palette.py", self.old, "demo"]):
            p = run(SCRIPTS / cmd[0], *cmd[1:])
            self.assertEqual(p.returncode, 0, (cmd, p.stderr))
        self.assertIn("demo:plate", run(SCRIPTS / "discover.py", "find", self.old, "plate").stdout)
        out = Path(self.tmp.name) / "r.json"
        p = run(SCRIPTS / "validate.py", self.plan, self.old, "-o", out)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        p = run(SCRIPTS / "validate.py", self.plan, self.old, "--check-ids", self.plan / "quests")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        html = Path(self.tmp.name) / "r.html"
        p = run(SCRIPTS / "render_book.py", self.plan, "--graph", self.old, "--no-online-icons", "-o", html)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("jar, partial", html.read_text())

    def test_consumers_on_jei_graph(self):
        iid = next(iter(json.loads(self.new.read_text())["items"].values()))[0]
        for cmd in (["discover.py", "item", self.new, iid], ["palette.py", self.new, "--list"]):
            p = run(SCRIPTS / cmd[0], *cmd[1:])
            self.assertEqual(p.returncode, 0, (cmd, p.stderr))
        html = Path(self.tmp.name) / "n.html"
        p = run(SCRIPTS / "render_book.py", self.plan, "--graph", self.new, "--no-online-icons", "-o", html)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("(jei)", html.read_text())


if __name__ == "__main__":
    unittest.main()
