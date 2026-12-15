"""Golden checks of the qg-questlog graph builder on this repo's real pack-b JEI export.

Repo-level (not part of the skill): needs quests/.work/pack-b/jei_export, made with
`tools/local/mcdev.sh export-recipes`; skipped when it is missing. The graph is built
from the export without the jar scan (about 15 s per class).

    python3 -B -I -m unittest discover -s tools/tests -v
"""
import sys
sys.dont_write_bytecode = True
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".agnostic-ai" / "skills" / "qg-questlog" / "scripts"))

import graph_metrics  # noqa: E402
import graph_model as gm  # noqa: E402
import jei_source as jei  # noqa: E402

EXPORT = ROOT / "quests" / ".work" / "pack-b" / "jei_export"


@unittest.skipUnless(EXPORT and (EXPORT / "meta.json").is_file(), "no pack-b JEI export (quests/.work/pack-b/jei_export)")
class PackBGolden(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = jei.load_model(EXPORT)
        cls.g = gm.assemble_graph(cls.model, [], [])
        cls.inv = {i for ids in cls.g["items"].values() for i in ids}
        cls.by_out = {}
        for r in cls.g["recipes"]:
            for o in r["outputs"]:
                cls.by_out.setdefault(o["value"], []).append(r)

    def ingredient_values(self, r):
        vals = set()
        for i in r["ingredients"]:
            vals.add(i["value"])
            vals.update(i.get("options") or ())
        return vals

    def test_belt_connector_from_rubber_sheet(self):
        recs = self.by_out["create:belt_connector"]
        self.assertTrue(any("rubberworks:rubber_sheet" in self.ingredient_values(r) for r in recs))
        self.assertIn("rubberworks:rubber_sheet", self.g["edges"]["create:belt_connector"])
        self.assertIn("create:belt_connector", self.g["tiers"])

    def test_reactor_controller_has_ingredients_and_mechanical_crafter(self):
        self.assertIn("createnuclear:reactor_controller", self.inv)
        recs = [r for r in self.by_out["createnuclear:reactor_controller"] if r["category"] == "create:mechanical_crafting"]
        self.assertTrue(recs)
        self.assertGreaterEqual(len(recs[0]["ingredients"]), 10)
        self.assertIn("create:mechanical_crafter", recs[0]["machines"])

    def test_registry_has_no_biomesoplenty_tracks(self):
        # the jar scan invented these from lang keys; the registry has none
        self.assertEqual([i for i in self.inv if i.startswith("railways:track_biomesoplenty_")], [])

    def test_mechanical_press_has_a_tier(self):
        self.assertIsInstance(self.g["tiers"].get("create:mechanical_press"), int)

    def test_diesel_bucket_reachable(self):
        bucket = "createdieselgenerators:diesel_bucket"
        self.assertIn(bucket, self.inv)
        self.assertIn(bucket, self.g["craftable"])
        self.assertIsInstance(self.g["tiers"].get(bucket), int)

    def test_tinkers_pick_head_casting_needs_cast_and_molten_metal(self):
        recs = [r for r in self.by_out["tconstruct:pick_head"] if r["category"] == "tconstruct:casting_table"
                and any(i.get("catalyst") for i in r["ingredients"])]
        self.assertTrue(recs)
        r = recs[0]
        self.assertTrue(any(i.get("catalyst") and "pick_head" in i["value"] for i in r["ingredients"]))
        self.assertTrue(any(
            (i["kind"] == "fluid" and "molten" in i["value"])
            or (i["kind"] == "any_of" and any("molten" in o for o in i["options"]))
            for i in r["ingredients"]))
        self.assertIn("tconstruct:seared_table", r["machines"])
        self.assertIn("tconstruct:pick_head", self.g["tiers"])

    def test_bulk_blasting_of_raw_iron(self):
        recs = [r for r in self.g["recipes"] if r["category"] == "create:fan_blasting"
                and any("raw_iron" in v for v in self.ingredient_values(r))]
        self.assertTrue(recs)
        self.assertIn("minecraft:iron_ingot", {o["value"] for r in recs for o in r["outputs"]})

    def test_display_only_categories_excluded(self):
        cats = {r["category"] for r in self.g["recipes"]}
        for uid in ("minecraft:anvil", "minecraft:grindstone", "jei:information", "minecraft:tag_recipes/item",
                    "tconstruct:modifiers", "jeresources:mob", "justenoughbreeding:breeding"):
            self.assertNotIn(uid, cats)
        self.assertEqual(self.g["categories"]["jeresources:worldgen"]["kind"], "world")
        self.assertIn("minecraft:iron_ore", self.g["world_sources"])

    def test_metrics_report(self):
        m = graph_metrics.compute(self.g)
        self.assertGreater(m["categories"]["recipes_per_category"]["minecraft:crafting"], 5000)



@unittest.skipUnless(EXPORT and (EXPORT / "meta.json").is_file(), "no pack-b JEI export")
class PackBProgression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.g = gm.assemble_graph(jei.load_model(EXPORT), [], [])
        cls.p = cls.g["progression_tier"]
        cls.t = cls.g["tiers"]

    def test_progression_never_below_craft_depth(self):
        low = [k for k, v in self.t.items() if self.p.get(k, 99) < v]
        self.assertEqual(low, [])

    def test_press_progression(self):
        self.assertGreaterEqual(self.p["create:mechanical_press"], self.t["create:mechanical_press"])

    def test_heated_recipes_wait_for_the_burner(self):
        burner = self.p["create:blaze_burner"]
        self.assertGreaterEqual(self.p["create:brass_ingot"], burner)
        heated = [k for k, g in self.g["progression_gate"].items() if g.get("heat_machine") == "create:blaze_burner"]
        self.assertTrue(heated)
        for k in heated:
            self.assertGreaterEqual(self.p[k], burner, k)

    def test_reactor_controller_needs_mechanical_crafter(self):
        self.assertGreaterEqual(
            self.p["createnuclear:reactor_controller"], self.p["create:mechanical_crafter"]
        )

    def test_blaze_rod_is_nether_banded(self):
        self.assertGreaterEqual(self.p["minecraft:blaze_rod"], gm.NETHER_FLOOR)

    def test_crafting_table_is_not_gated_by_a_station(self):
        self.assertNotIn("machine", self.g["progression_gate"].get("minecraft:crafting_table", {}))

if __name__ == "__main__":
    unittest.main()
