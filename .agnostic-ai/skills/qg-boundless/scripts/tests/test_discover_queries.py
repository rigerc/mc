"""discover.py items / ids on a tiny graph."""
import subprocess
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
import tempfile
import unittest
from pathlib import Path

from _common import SCRIPTS, write_json

GRAPH = {
    "items": {"m": ["m:gear", "m:oak_gear_slab", "m:hidden_thing", "m:new_widget"]},
    "display_names": {"m:gear": "Gear"},
    "progression_tier": {"m:gear": 2},
    "hidden_items": ["m:hidden_thing"],
    "jar_only_items": ["m:new_widget"],
    "boundless": {"registries": {
        "advancements": ["m:root", "m:recipes/misc/gear", "other:root"],
        "entities": ["m:robot", "minecraft:zombie"]},
        "advancement_tree": {
            "m:root": {"title": "Welcome", "parent": "minecraft:story/root", "icon": "m:gear"},
            "m:gear": {"parent": "m:root", "title": "Gears", "items": ["m:gear"], "triggers": ["inventory_changed"]},
            "m:next": {"parent": "m:gear", "title": "Next", "triggers": ["m:next_builtin"]},
            "m:side": {"parent": "m:gear", "title": "Side", "frame": "goal"},
            "m:tech": {"parent": "m:root", "display": False},
            "minecraft:story/root": {"title": "Minecraft"}}},
}


def run(*argv):
    with tempfile.TemporaryDirectory() as d:
        g = write_json(Path(d) / "g.json", GRAPH)
        proc = subprocess.run([sys.executable, "-B", "-I", str(SCRIPTS / "discover.py"), argv[0], str(g), *argv[1:]],
                              capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


class Queries(unittest.TestCase):
    def test_items_hides_decor_and_hidden(self):
        out = run("items", "m")
        self.assertIn("2: gear", out)
        self.assertIn("new_widget [jar_only]", out)
        self.assertNotIn("oak_gear_slab", out)
        self.assertNotIn("hidden_thing", out)
        self.assertIn("oak_gear_slab", run("items", "m", "--all"))
        self.assertIn("(Gear)", run("items", "m", "--names"))

    def test_ids(self):
        out = run("ids", "advancements", "--ns", "m")
        self.assertIn("m:root", out)
        self.assertNotIn("recipes/", out)
        self.assertIn("m:recipes/misc/gear", run("ids", "advancements", "--ns", "m", "--recipes"))
        self.assertIn("minecraft 1", run("ids", "entities"))

    def test_adv_tree(self):
        self.assertIn("m 4", run("adv"))  # display-less m:tech not counted
        lines = run("adv", "m").splitlines()
        body = lines[lines.index(next(l for l in lines if l.startswith("(under"))):]
        self.assertEqual(body[0], "(under minecraft:story/root 'Minecraft')")
        self.assertTrue(body[1].startswith("Welcome | m:root | tier 2 (icon gear)"), body)
        self.assertTrue(body[2].startswith("> Gears | m:gear | tier 2 | inventory_changed"), body)
        self.assertEqual(body[3], "  Next | m:next | m:next_builtin")
        self.assertEqual(body[4], "  Side [goal] | m:side")
        self.assertNotIn("m:tech", "\n".join(body))
        self.assertIn("m:tech", run("adv", "m", "--all"))
        filtered = run("adv", "m", "--filter", "side")
        self.assertIn("Side", filtered)
        self.assertNotIn("Gears", filtered)


if __name__ == "__main__":
    unittest.main()


class Docs(unittest.TestCase):
    def test_collect_docs(self):
        import io
        import zipfile
        import discover
        from _common import write_jar
        with tempfile.TemporaryDirectory() as d:
            inner = io.BytesIO()
            with zipfile.ZipFile(inner, "w") as zf:
                zf.writestr("assets/sky/lang/en_us.json", __import__("json").dumps({
                    "sky.ponder.balloon.header": "Building Balloons",
                    "sky.ponder.balloon.text_2": "Then add a burner",
                    "sky.ponder.balloon.text_1": "Enclose a volume",
                    "sky.ponder.tag.sky": "tag, skipped",
                    "item.sky.burner.tooltip.summary": "Makes hot air",
                    "item.sky.burner": "Burner"}))
            with zipfile.ZipFile(Path(d) / "bundle.jar", "w") as zf:
                zf.writestr("META-INF/jarjar/dev.x.sky-neoforge-1.0.jar", inner.getvalue())
            write_jar(Path(d) / "guide.jar", {
                "assets/oracle_index/books/sky/content/burner.mdx": "---\ntitle: Burner\n---\n\nThe burner heats air.\n",
                "assets/oracle_index/books/sky/translated/de_de/content/burner.mdx": "---\ntitle: Brenner\n---\n",
                "data/sky/patchouli_books/guide/de_de/entries/a.json": "{}",
            })
            docs = discover.collect_docs(Path(d), "sky")
        self.assertEqual(docs["ponder"]["balloon"], ["Building Balloons", "Enclose a volume", "Then add a burner"])
        self.assertEqual(docs["tooltips"]["burner"], ["Makes hot air"])
        self.assertEqual([p for p, _t in docs["guides"]], ["assets/oracle_index/books/sky/content/burner.mdx"])
        self.assertEqual(discover._front_matter(docs["guides"][0][1])[0], "Burner")
