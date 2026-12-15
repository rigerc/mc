"""Progression tiers: machine / heat / dimension gates on top of craft depth."""
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
import unittest

import _common  # noqa: F401  (puts scripts/ on sys.path)

import graph_model as gm  # noqa: E402
import jei_source as jei  # noqa: E402


def rec(out, ings, cat, extra=()):
    return {
        "id": out + "#" + cat,
        "result_item": out,
        "outputs": [{"kind": "item", "value": out}],
        "ingredients": [{"kind": "item", "value": i} for i in ings],
        "category": cat,
        "extra_machines": list(extra),
    }


def cats(**kw):
    return {uid: {"machines": ms, "machines_total": len(ms)} for uid, ms in kw.items()}


def run(recipes, categories, seeds=("t:ore",), world=None, loot=None):
    edges, tiers, craftable, _ = gm.build_graph(recipes, {}, seeds)
    prog, gate = gm.build_progression(
        recipes, {}, seeds, categories, tiers, world or {}, loot or {}
    )
    return tiers, prog, gate


class MachineGate(unittest.TestCase):
    def setUp(self):
        self.cats = cats(press=["t:press"], other=["t:press", "t:big_press"], craft=["minecraft:crafting_table"])
        self.base = [
            rec("t:plate_stock", ["t:ore"], "craft"),
            rec("t:press", ["t:plate_stock", "t:plate_stock"], "craft"),
        ]

    def test_machine_gates_the_product(self):
        recipes = self.base + [rec("t:plate", ["t:ore"], "press")]
        tiers, prog, gate = run(recipes, self.cats)
        self.assertEqual(tiers["t:plate"], 1)
        self.assertGreaterEqual(prog["t:plate"], prog["t:press"])
        self.assertEqual(gate["t:plate"]["machine"], "t:press")

    def test_baseline_machine_never_gates(self):
        _, prog, gate = run(self.base, self.cats)
        self.assertEqual(prog["t:plate_stock"], 1)
        self.assertNotIn("t:plate_stock", gate)

    def test_or_over_machines_takes_the_cheapest(self):
        recipes = self.base + [
            rec("t:big_press", ["t:press"] * 3 + ["t:plate_stock"], "craft"),
            rec("t:plate", ["t:ore"], "other"),
        ]
        _, prog, gate = run(recipes, self.cats)
        self.assertEqual(gate["t:plate"]["machine"], "t:press")
        self.assertLess(prog["t:press"], prog["t:big_press"])
        self.assertEqual(prog["t:plate"], max(1, prog["t:press"]))

    def test_or_over_recipes_takes_the_cheapest(self):
        recipes = self.base + [rec("t:plate", ["t:ore"], "press"), rec("t:plate", ["t:ore"], "craft")]
        _, prog, _ = run(recipes, self.cats)
        self.assertEqual(prog["t:plate"], 1)

    def test_unobtainable_machine_does_not_gate(self):
        recipes = [rec("t:plate", ["t:ore"], "ghost")]
        _, prog, gate = run(recipes, cats(ghost=["t:never_craftable"]))
        self.assertEqual(prog["t:plate"], 1)
        self.assertNotIn("t:plate", gate)

    def test_cycle_safety(self):
        # the press is only craftable on the press; the plate needs the press
        recipes = [
            rec("t:press", ["t:ore"], "press"),
            rec("t:plate", ["t:ore"], "press"),
        ]
        tiers, prog, gate = run(recipes, cats(press=["t:press"]))
        self.assertEqual(prog["t:press"], tiers["t:press"])  # self-gating ignored
        self.assertIn("t:plate", prog)  # fell through, no hang

    def test_two_machine_cycle_falls_back_to_craft_depth(self):
        recipes = [
            rec("t:a", ["t:ore"], "mb"),
            rec("t:b", ["t:ore"], "ma"),
        ]
        tiers, prog, gate = run(recipes, cats(ma=["t:a"], mb=["t:b"]))
        for k in ("t:a", "t:b"):
            self.assertEqual(prog[k], tiers[k])
            self.assertTrue(gate[k].get("cycle"))


class HeatGate(unittest.TestCase):
    def test_heat_is_and_requirement(self):
        c = cats(mix=["t:basin"], craft=["minecraft:crafting_table"])
        recipes = [
            rec("t:basin", ["t:ore"], "craft"),
            rec("t:burner_core", ["t:ore"] * 2, "craft"),
            rec("t:burner_shell", ["t:burner_core"], "craft"),
            rec("t:burner", ["t:burner_shell"], "craft"),
            rec("t:alloy", ["t:ore"], "mix", extra=["t:burner"]),
        ]
        tiers, prog, gate = run(recipes, c)
        self.assertGreaterEqual(prog["t:alloy"], prog["t:burner"])
        self.assertEqual(gate["t:alloy"]["heat"], "heated")
        self.assertEqual(gate["t:alloy"]["heat_machine"], "t:burner")


class DimensionBand(unittest.TestCase):
    def test_nether_only_sources_start_at_the_floor(self):
        loot = {"t:rod": ["minecraft:entities/blaze"], "t:gem": ["minecraft:chests/nether_bridge"]}
        recipes = [rec("t:tool", ["t:rod"], "craft")]
        _, prog, gate = run(recipes, cats(craft=["minecraft:crafting_table"]), loot=loot)
        self.assertEqual(prog["t:rod"], gm.NETHER_FLOOR)
        self.assertEqual(gate["t:rod"]["dimension"], "nether")
        self.assertEqual(prog["t:tool"], gm.NETHER_FLOOR + 1)

    def test_end_band_is_higher(self):
        loot = {"t:shard": ["minecraft:chests/end_city_treasure"]}
        _, prog, _ = run([], {}, loot=loot)
        self.assertEqual(prog["t:shard"], gm.END_FLOOR)
        self.assertGreater(gm.END_FLOOR, gm.NETHER_FLOOR)

    def test_any_overworld_source_keeps_it_at_zero(self):
        loot = {"t:x": ["minecraft:entities/blaze", "minecraft:chests/village/village_toolsmith"]}
        floors = gm.dimension_floors({}, loot)
        self.assertNotIn("t:x", floors)

    def test_biomes_decide(self):
        ws = {"t:o": [{"category": "jei_ores:ore", "biomes": ["minecraft:nether_wastes", "minecraft:soul_sand_valley"]}],
              "t:p": [{"category": "jei_ores:ore", "biomes": ["minecraft:nether_wastes", "minecraft:plains"]}]}
        floors = gm.dimension_floors(ws, {})
        self.assertEqual(floors["t:o"][1], "nether")
        self.assertNotIn("t:p", floors)


class ColourFamilies(unittest.TestCase):
    def test_default_variant_is_kept(self):
        ids = ["create:white_sail", "create:black_sail", "create:red_sail", "minecraft:red_sandstone", "minecraft:white_dye", "minecraft:orange_dye"]
        keep = gm.colour_defaults(ids)
        self.assertEqual(keep, {"create:white_sail", "minecraft:red_sandstone", "minecraft:white_dye"})

    def test_compound_colour_is_not_split(self):
        self.assertEqual(gm.colour_split("x:light_blue_wool"), ("light_blue", "wool"))

    def test_palette_capability_uses_machines(self):
        pal = gm.build_palettes({"t": ["t:widget", "t:white_sail", "t:black_sail"]}, {}, machines={"t:widget"})
        self.assertIn("t:widget", pal["t"]["capability"])
        flat = [i for v in pal["t"].values() for i in v]
        self.assertIn("t:white_sail", flat)
        self.assertNotIn("t:black_sail", flat)




if __name__ == "__main__":
    unittest.main()
