"""Model + graph tests on the hand-written v1 JEI export in fixtures/jei_export_min.

    python3 -B -I -m unittest discover -s <skill>/scripts/tests -v
"""
import hashlib
import json
import subprocess
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
import tempfile
import unittest
from pathlib import Path

from _common import FIXTURE, SCRIPTS

import graph_metrics  # noqa: E402
import graph_model as gm  # noqa: E402
import jei_source as jei  # noqa: E402


def recipe(graph, rid, category=None):
    hits = [r for r in graph["recipes"] if r["id"] == rid and (category is None or r["category"] == category)]
    assert len(hits) == 1, (rid, len(hits))
    return hits[0]


class FixtureGraph(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = jei.load_model(FIXTURE)
        cls.g = gm.assemble_graph(cls.model, [], [])
        cls.tiers = cls.g["tiers"]

    # ---- shape
    def test_legacy_keys_and_source(self):
        for key in ("mods", "mod_metadata", "items", "display_names", "tags", "edges", "tiers", "craftable",
                    "unresolved_ingredient_recipes", "palettes", "recipes", "loot", "obtainable_from_loot", "coverage"):
            self.assertIn(key, self.g)
        for key in ("fluids", "machines", "world_sources", "categories", "info"):
            self.assertIn(key, self.g)
        self.assertEqual(self.g["source"], "jei")
        self.assertNotIn("partial", self.g)
        json.dumps(self.g)  # serializable

    def test_inventory_is_registry_and_fluids_are_not_items(self):
        self.assertIn("minecraft:oak_planks", self.g["items"]["minecraft"])
        self.assertNotIn("fluid", self.g["items"])
        self.assertIn("fluid:minecraft:water", self.g["fluids"])
        self.assertNotIn("fluid:minecraft:flowing_water", self.g["fluids"])
        self.assertEqual(self.g["display_names"]["minecraft:oak_planks"], "Oak Planks")
        self.assertIn("minecraft:unobtainium_block", self.g["hidden_items"])

    # ---- categories
    def test_category_classification(self):
        cats = self.g["categories"]
        self.assertEqual(cats["minecraft:anvil"]["kind"], "display")
        self.assertEqual(cats["minecraft:tag_recipes/item"]["kind"], "display")
        self.assertEqual(cats["jei:information"]["kind"], "display")
        self.assertEqual(cats["jeresources:worldgen"]["kind"], "world")
        self.assertEqual(cats["create:mixing"]["kind"], "production")
        self.assertEqual(self.g["coverage"]["unclassified_categories"], ["somemod:widget_press"])
        self.assertEqual(cats["somemod:widget_press"]["kind"], "production")

    def test_display_categories_are_not_production(self):
        self.assertFalse([r for r in self.g["recipes"] if r["category"] in ("minecraft:anvil", "jei:information")])
        self.assertNotIn("minecraft:enchanted_book", self.g["craftable"])
        self.assertNotIn("minecraft:enchanted_book", self.tiers)
        self.assertEqual(self.g["info"]["items"], ["minecraft:book"])
        self.assertEqual(self.g["coverage"]["display_recipes_skipped"], 1 + 1 + 99)

    # ---- tags, tiers, OR semantics
    def test_tag_ingredient(self):
        r = recipe(self.g, "minecraft:oak_planks")
        self.assertEqual(r["ingredients"], [{"kind": "tag", "value": "minecraft:logs", "count": 1}])
        self.assertEqual(self.model.item_tags["minecraft:logs"], {"minecraft:oak_log"})
        self.assertEqual(self.g["tags"]["item:c:ingots"], ["create:brass_ingot", "minecraft:gold_ingot", "minecraft:iron_ingot"])

    def test_tiers_chain(self):
        t = self.tiers
        self.assertEqual((t["minecraft:oak_log"], t["minecraft:oak_planks"], t["minecraft:stick"]), (0, 1, 2))
        self.assertEqual(t["minecraft:crafting_table"], 2)

    def test_any_of_is_or_not_and(self):
        r = recipe(self.g, "minecraft:chest")
        ing = r["ingredients"][0]
        self.assertEqual(ing["kind"], "any_of")
        self.assertEqual(len(ing["options"]), 3)
        # birch/spruce planks are tier 0, oak planks tier 1: OR = min -> chest 1 (AND would be 2)
        self.assertEqual(self.tiers["minecraft:chest"], 1)
        self.assertEqual(set(self.g["edges"]["minecraft:chest"]),
                         {"minecraft:birch_planks", "minecraft:oak_planks", "minecraft:spruce_planks"})

    def test_any_of_cap(self):
        ing = recipe(self.g, "minecraft:barrel")["ingredients"][0]
        self.assertEqual((len(ing["options"]), ing["total"]), (gm.ANY_OF_CAP, 40))
        self.assertEqual(self.g["coverage"]["any_of_capped"], 1)
        self.assertEqual(self.tiers["minecraft:barrel"], 1)

    # ---- Create
    def test_mixing_heat_fluid_machines(self):
        r = recipe(self.g, "create:mixing/brass_ingot")
        self.assertEqual(r["outputs"], [{"kind": "item", "value": "create:brass_ingot", "count": 2}])
        self.assertEqual(r["fluids_in"], [{"id": "fluid:minecraft:water", "amount": 250}])
        self.assertEqual(r["extra_machines"], ["create:blaze_burner"])
        self.assertEqual(r["machines"], ["create:mechanical_mixer", "create:basin", "create:blaze_burner"])
        self.assertEqual(self.g["machines"]["create:basin"], ["create:mixing"])
        self.assertEqual(self.g["machines"]["create:blaze_burner"], ["create:mixing"])
        self.assertEqual(self.tiers["create:brass_ingot"], 1)
        # a CATALYST slot is a required, unconsumed ingredient
        cake = recipe(self.g, "create:mixing/cake_base")
        self.assertIn({"kind": "item", "value": "create:blaze_cake", "count": 1, "catalyst": True}, cake["ingredients"])
        self.assertEqual(cake["fluids_in"], [{"id": "fluid:minecraft:lava", "amount": 100}])

    def test_sequenced_assembly(self):
        r = recipe(self.g, "create:sequenced_assembly/precision_mechanism")
        self.assertEqual(r["machines"], [])
        self.assertEqual(sorted(self.g["edges"]["create:precision_mechanism"]), ["create:andesite_alloy", "create:cogwheel"])
        self.assertEqual(self.tiers["create:precision_mechanism"], 1)

    def test_mechanical_crafting(self):
        r = recipe(self.g, "createnuclear:mechanical_crafting/reactor_controller")
        self.assertEqual(len(r["ingredients"]), 7)
        self.assertEqual(r["machines"], ["create:mechanical_crafter"])
        self.assertEqual(r["result_item"], "createnuclear:reactor_controller")
        self.assertEqual(self.tiers["createnuclear:reactor_controller"], 2)

    def test_duplicate_category_is_merged(self):
        stick = recipe(self.g, "minecraft:stick", "minecraft:crafting")
        self.assertEqual(stick["also_via"], ["create:automatic_shaped"])
        self.assertEqual([r for r in self.g["recipes"] if r["id"] == "minecraft:stick"], [stick])
        self.assertEqual(recipe(self.g, "create:automatic/iron_sword")["category"], "create:automatic_shaped")
        self.assertEqual(self.g["coverage"]["merged_duplicate_recipes"], {"create:automatic_shaped": 1})

    # ---- Tinkers: melting -> casting through a fluid node
    def test_fluid_chain(self):
        melt = recipe(self.g, "tconstruct:melting#0")
        self.assertTrue(melt["synthetic_id"])
        self.assertEqual(melt["outputs"], [{"kind": "fluid", "value": "fluid:tconstruct:molten_iron", "amount": 90}])
        self.assertEqual(self.g["edges"]["fluid:tconstruct:molten_iron"], ["minecraft:iron_ingot"])
        self.assertEqual(self.tiers["fluid:tconstruct:molten_iron"], 1)
        self.assertNotIn("fluid:tconstruct:molten_iron", self.g["craftable"])  # items only

    def test_casting_needs_cast_and_molten_metal(self):
        cast = recipe(self.g, "tconstruct:casting_table#0")
        self.assertEqual(cast["result_item"], "tconstruct:pick_head")
        self.assertEqual(len(cast["outputs"]), 1)  # component variants collapse
        self.assertIn({"kind": "item", "value": "tconstruct:pick_head_cast", "count": 1, "catalyst": True, "slot": "cast"},
                      cast["ingredients"])
        self.assertIn({"kind": "fluid", "value": "fluid:tconstruct:molten_iron", "amount": 90, "slot": "fluid"},
                      cast["ingredients"])
        self.assertEqual(cast["slots"], [["O", "item", "tconstruct:pick_head", 1],
                                         ["C", "item", "tconstruct:pick_head_cast", 1],
                                         ["I", "fluid", "fluid:tconstruct:molten_iron", 90]])
        self.assertEqual(cast["machines"], ["tconstruct:seared_table"])
        self.assertEqual(cast["extra_machines"] if "extra_machines" in cast else [], [])  # faucet fluid is not a machine
        # cast (base) + molten iron (tier 1) -> pick_head 2; its cast needs the head + molten gold -> 3
        self.assertEqual(self.tiers["tconstruct:pick_head"], 2)
        self.assertEqual(self.tiers["tconstruct:pick_head_cast"], 3)

    # ---- world + loot
    def test_world_sources(self):
        ws = self.g["world_sources"]
        self.assertEqual(ws["minecraft:iron_ore"], [{"category": "jeresources:worldgen"}])
        self.assertIn("minecraft:raw_iron", ws)
        self.assertEqual(ws["minecraft:rotten_flesh"], [{"category": "jeresources:mob", "source": "minecraft:zombie_spawn_egg"}])
        self.assertEqual(self.tiers["minecraft:iron_ore"], 0)
        self.assertNotIn("minecraft:rotten_flesh", self.model.seeds)
        self.assertFalse([r for r in self.g["recipes"] if r["category"].startswith("jeresources")])

    def test_loot_ignores_block_self_drops(self):
        o = self.g["obtainable_from_loot"]
        self.assertNotIn("minecraft:stone", o)
        self.assertNotIn("minecraft:oak_planks", o)
        self.assertEqual(o["minecraft:cobblestone"], ["minecraft:blocks/stone", "minecraft:chests/simple_dungeon"])
        self.assertEqual(o["minecraft:rotten_flesh"], ["minecraft:entities/zombie"])
        # nested table + tag members: zombie -> zombie_extra -> iron_nugget, #c:ingots/iron
        self.assertIn("minecraft:entities/zombie", o["minecraft:iron_nugget"])
        self.assertIn("minecraft:entities/zombie", o["minecraft:iron_ingot"])
        stone = next(l for l in self.g["loot"] if l["id"] == "minecraft:blocks/stone")
        self.assertEqual(stone["category"], "block")
        self.assertIn({"item": "minecraft:stone", "self_drop": True}, stone["drops"])

    def test_unclassified_category_still_craftable(self):
        self.assertIn("somemod:widget", self.g["craftable"])

    def test_metrics_helpers(self):
        m = graph_metrics.compute(self.g)
        self.assertEqual(m["categories"]["unclassified_categories"], ["somemod:widget_press"])
        self.assertEqual(m["categories"]["recipes_per_category"]["minecraft:crafting"], 7)
        self.assertGreater(m["unknown_tier_watchlist"]["total_unknown"], 0)
        self.assertIn("graph: source=jei", graph_metrics.render_text(m))


class Freshness(unittest.TestCase):
    def test_signature_definition_and_ignored_jars(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "b.jar").write_bytes(b"123")
            (d / "a.jar").write_bytes(b"12")
            expected = hashlib.sha256(b"a.jar:2\nb.jar:3").hexdigest()
            self.assertEqual(jei.export_jar_signature(d), expected)
            for name in ("spark-1.10-neoforge.jar", "mcmcp-1.0.jar", "questgen-export-0.1.jar"):
                (d / name).write_bytes(b"zzzz")
            self.assertEqual(jei.export_jar_signature(d), expected)

    def test_fresh_stale_missing(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(jei.freshness(FIXTURE, d)["state"], "FRESH")  # fixture signs an empty mods dir
            (Path(d) / "new.jar").write_bytes(b"x")
            st = jei.freshness(FIXTURE, d)
            self.assertEqual(st["state"], "STALE")
            self.assertIn("jars changed", st["reason"])
            self.assertEqual(jei.freshness(Path(d) / "nope", d)["state"], "MISSING")


class Cli(unittest.TestCase):
    def run_graph(self, *extra, with_default_export=False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "mods").mkdir()
        out = root / "work" / "quest_graph.json"
        out.parent.mkdir()
        if with_default_export:
            import shutil
            shutil.copytree(FIXTURE, out.parent / "jei_export")
        proc = subprocess.run(
            [sys.executable, "-I", str(SCRIPTS / "pack_graph.py"), str(root), "-o", str(out), "--no-context", *extra],
            capture_output=True, text=True,
        )
        return proc, out

    def test_explicit_export(self):
        proc, out = self.run_graph("--jei-export", str(FIXTURE))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        g = json.loads(out.read_text())
        self.assertEqual(g["source"], "jei")
        self.assertTrue(g["jei_export"]["fresh"])
        self.assertEqual(g["jei_export"]["jar_signature"], g["jei_export"]["current_jar_signature"])
        self.assertTrue(g["inputs"]["vanilla_items"])
        self.assertNotIn("STALE", proc.stderr)

    def test_default_export_next_to_graph_and_offline_flag(self):
        proc, out = self.run_graph(with_default_export=True)
        self.assertEqual(json.loads(out.read_text())["source"], "jei", proc.stderr)
        proc, out = self.run_graph("--offline", with_default_export=True)
        g = json.loads(out.read_text())
        self.assertEqual(g["source"], "jar")
        self.assertTrue(g["partial"])
        self.assertNotIn("jei_export", g)

    def test_missing_export_warns_and_falls_back(self):
        proc, out = self.run_graph()
        g = json.loads(out.read_text())
        self.assertEqual((g["source"], g["partial"]), ("jar", True))
        self.assertIn("PARTIAL", proc.stderr)

    def test_stale_export_warns_loudly(self):
        proc, out = self.run_graph("--jei-export", str(FIXTURE), "--side", "both")
        self.assertEqual(proc.returncode, 0)
        # make the mods dir differ from what the fixture signed
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "mods").mkdir()
        import zipfile
        with zipfile.ZipFile(root / "mods" / "x.jar", "w") as zf:
            zf.writestr("note.txt", "x")
        proc = subprocess.run(
            [sys.executable, "-I", str(SCRIPTS / "pack_graph.py"), str(root), "-o", str(root / "g.json"),
             "--no-context", "--jei-export", str(FIXTURE)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("STALE", proc.stderr)
        self.assertFalse(json.loads((root / "g.json").read_text())["jei_export"]["fresh"])

    def test_consumers_run_on_jei_graph(self):
        proc, out = self.run_graph("--jei-export", str(FIXTURE))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for argv in (
            ["discover.py", "item", str(out), "tconstruct:pick_head"],
            ["discover.py", "find", str(out), "pick", "head"],
            ["discover.py", "mods", str(out), "--all"],
            ["palette.py", str(out), "--list"],
            ["palette.py", str(out), "minecraft"],
        ):
            p = subprocess.run([sys.executable, "-I", str(SCRIPTS / argv[0]), *argv[1:]], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, (argv, p.stderr))
        item = subprocess.run([sys.executable, "-I", str(SCRIPTS / "discover.py"), "item", str(out), "tconstruct:pick_head"],
                              capture_output=True, text=True).stdout
        self.assertIn("pick_head_cast", item)
        self.assertIn("[catalyst]", item)


if __name__ == "__main__":
    unittest.main()
