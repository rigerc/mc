"""Regressions found while writing a real pack's book."""
import json
import subprocess
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
import tempfile
import unittest
from pathlib import Path

from _common import FIXTURE, SCRIPTS, write_jar, write_json

import boundless_book as bb  # noqa: E402
import discover  # noqa: E402
import packwiz_resolve as pwz  # noqa: E402
import validate  # noqa: E402


def reset_messages():
    for bucket in (validate.errors, validate.warnings, validate.notes):
        del bucket[:]


class JeiGraphVanillaRegistries(unittest.TestCase):
    """A JEI-sourced graph still reads minecraft: registry IDs from the vanilla jar."""

    @unittest.skipUnless(FIXTURE.is_dir(), "JEI fixture not found")
    def test_vanilla_ids_with_jei_export(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "mods").mkdir()
            vanilla = write_jar(root / "client.jar", {
                "assets/minecraft/lang/en_us.json": {"entity.minecraft.zombie": "Zombie",
                                                     "advancements.story.mine_stone.title": "Stone Age"},
                "data/minecraft/advancement/story/root.json": {},
                "data/minecraft/advancement/story/mine_stone.json": {
                    "parent": "minecraft:story/root",
                    "display": {"icon": {"id": "minecraft:wooden_pickaxe"},
                                "title": {"translate": "advancements.story.mine_stone.title"},
                                "description": {"translate": "missing.key", "fallback": "Mine Stone"}},
                    "criteria": {"get_stone": {"trigger": "minecraft:inventory_changed", "conditions": {
                        "items": [{"items": "#minecraft:stone_tool_materials"}]}}}},
                "data/minecraft/advancement/recipes/misc/x.json": {"parent": "minecraft:recipes/root"},
                "data/minecraft/dimension_type/overworld.json": {},
            })
            out = root / "work" / "g.json"
            out.parent.mkdir()
            proc = subprocess.run(
                [sys.executable, "-I", str(SCRIPTS / "pack_graph.py"), str(root), "-o", str(out), "--no-context",
                 "--jei-export", str(FIXTURE), "--vanilla-jar", str(vanilla)],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            g = json.loads(out.read_text())
            self.assertEqual(g["source"], "jei")
            b = g["boundless"]
            self.assertTrue(b["vanilla_registries"], proc.stderr)
            self.assertIn("minecraft:story/root", b["registries"]["advancements"])
            self.assertIn("minecraft:zombie", b["registries"]["entities"])
            tree = b["advancement_tree"]
            self.assertNotIn("minecraft:recipes/misc/x", tree)
            self.assertIn("minecraft:recipes/misc/x", b["registries"]["advancements"])
            self.assertEqual(tree["minecraft:story/root"], {"display": False})
            self.assertEqual(tree["minecraft:story/mine_stone"], {
                "parent": "minecraft:story/root", "title": "Stone Age", "description": "Mine Stone",
                "icon": "minecraft:wooden_pickaxe", "triggers": ["inventory_changed"],
                "items": ["#minecraft:stone_tool_materials"]})


class AdvancementRecord(unittest.TestCase):
    """Older (1.20) shapes: icon.item, item lists, tag predicates, frames, hidden."""

    def test_old_format_and_criteria_items(self):
        import pack_graph as pg
        rec = pg.advancement_record({
            "parent": "m:root",
            "display": {"icon": {"item": "m:gear"}, "title": "Gears", "frame": "goal", "hidden": True},
            "criteria": {
                "a": {"trigger": "minecraft:inventory_changed",
                      "conditions": {"items": [{"items": ["m:gear", "m:cog"]}, {"tag": "c:ingots"}]}},
                "b": {"trigger": "m:custom_builtin"}}})
        self.assertEqual(rec, {"parent": "m:root", "title": "Gears", "icon": "m:gear", "frame": "goal",
                               "hidden": True, "triggers": ["inventory_changed", "m:custom_builtin"],
                               "items": ["#c:ingots", "m:cog", "m:gear"]})
        self.assertIsNone(pg.advancement_record([]))


class StyleCodes(unittest.TestCase):
    def setUp(self):
        reset_messages()

    def test_closing_reset_is_not_warned(self):
        validate.check_text("q", "description", "Start with /oCreate/x and a /wWrench/x.")
        self.assertEqual(validate.warnings, [])

    def test_glued_codes_still_warned(self):
        validate.check_text("q", "description", "Pick one and/or the other.")
        self.assertEqual(len(validate.warnings), 1)
        self.assertIn("'/o'", validate.warnings[0])

    def test_reset_without_open_style_is_warned(self):
        validate.check_text("q", "description", "speed in km/x units")
        self.assertEqual(len(validate.warnings), 1)


    def test_closed_lowercase_style_is_not_noted(self):
        validate.check_text("q", "description", "Leave the /wunbored/x stone alone.")
        self.assertEqual(validate.notes, [])

    def test_unclosed_lowercase_style_is_noted(self):
        validate.check_text("q", "description", "Run /boundless reload after editing.")
        self.assertEqual(len(validate.notes), 1)


class SubcategoryFiles(unittest.TestCase):
    def setUp(self):
        reset_messages()

    def book(self, d, files):
        qp = Path(d) / "config" / "boundless" / "questpacks" / "t"
        write_json(qp / "boundless" / "pack.json", {"pack": {"pack_format": 0}, "boundless": {"enabled": True}})
        q = qp / "data" / "t" / "quests"
        write_json(q / "categories" / "c.json", {"id": "c", "name": "C"})
        for i, (fname, sid) in enumerate(files):
            write_json(q / "sub-category" / fname, {"id": sid, "category": "c", "order": i})
            write_json(q / "c" / ("%03d-%s.json" % (i, sid)), {"id": "q_" + sid, "category": "c", "sub-category": sid,
                                                               "completion": {"complete": [{"collect": "minecraft:dirt"}]}})
        return bb.load_book(Path(d), include_disabled=True)

    def test_unpadded_prefixes_warned(self):
        files = [("%d-g%d.json" % (n, n), "g%d" % n) for n in range(1, 12)]
        with tempfile.TemporaryDirectory() as d:
            validate.check_subcategories(self.book(d, files), validate.Inventory(None))
        text = " ".join(validate.warnings)
        self.assertIn("zero-pad", text)
        self.assertIn("file-name order", text)

    def test_padded_prefixes_clean(self):
        files = [("%02d-g%d.json" % (n, n), "g%d" % n) for n in range(1, 12)]
        with tempfile.TemporaryDirectory() as d:
            validate.check_subcategories(self.book(d, files), validate.Inventory(None))
        self.assertEqual([w for w in validate.warnings if "sub-categor" in w], [])


class SideWarnings(unittest.TestCase):
    """A mod entry claiming 'minecraft' (old graphs: Controlify) must not flag vanilla items."""

    def test_vanilla_namespace_never_client_only(self):
        reset_messages()
        with tempfile.TemporaryDirectory() as d:
            qp = Path(d) / "config" / "boundless" / "questpacks" / "t"
            write_json(qp / "boundless" / "pack.json", {"pack": {"pack_format": 0}, "boundless": {"enabled": True}})
            q = qp / "data" / "t" / "quests"
            write_json(q / "categories" / "c.json", {"id": "c", "name": "C"})
            write_json(q / "c" / "010-a.json", {
                "id": "a", "category": "c",
                "completion": {"complete": [{"collect": "minecraft:dirt", "count": 1},
                                            {"collect": "clientmod:widget", "count": 1}]}})
            book = bb.load_book(Path(d), include_disabled=True)
            graph = {"packwiz": {"instance": d}, "mods": [
                {"id": "minecraft", "name": "Controlify", "packwiz": {"side": "client"}},
                {"id": "clientmod", "name": "Client Mod", "packwiz": {"side": "client"}},
            ]}
            validate.check_packwiz(book, graph, Path(d))
        side = [w for w in validate.warnings if "client-only" in w]
        self.assertEqual(len(side), 1, validate.warnings)
        self.assertIn("clientmod", side[0])


class StageFreshness(unittest.TestCase):
    """discover reports when the stage was built from other metafiles."""

    def test_stage_outdated(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "pack"
            (root / "mods").mkdir(parents=True)
            (root / "pack.toml").write_text('name = "t"\n[versions]\nminecraft = "1.21.1"\n')
            (root / "mods" / "a.pw.toml").write_text('name = "A"\nfilename = "a.jar"\n')
            work = Path(d) / "work"
            write_json(work / "stage" / "packwiz_manifest.json", {"signature": pwz.mods_signature(root)})
            self.assertEqual(discover.stage_outdated(work, root), "")
            (root / "mods" / "b.pw.toml").write_text('name = "B"\nfilename = "b.jar"\n')
            self.assertIn("predates", discover.stage_outdated(work, root))
            self.assertEqual(discover.stage_outdated(Path(d) / "nowork", root), "")


if __name__ == "__main__":
    unittest.main()


class JarOnlyItems(unittest.TestCase):
    """Mods newer than the JEI export still contribute item IDs, marked jar_only."""

    def test_missing_namespace_added(self):
        import zipfile
        import graph_model as gm
        import pack_graph as pg
        with tempfile.TemporaryDirectory() as d:
            jar = write_jar(Path(d) / "belt.jar", {
                "assets/belt/models/item/toolbelt.json": {},
                "assets/belt/models/block/ignored.json": {},
                "assets/belt/lang/en_us.json": {"item.belt.toolbelt": "Toolbelt"},
                "assets/minecraft/models/item/stick.json": {},
            })
            covered = write_jar(Path(d) / "covered.jar", {"assets/known/models/item/extra.json": {}})
            model = gm.Model(source="jei", items={"known": ["known:widget"]})
            with zipfile.ZipFile(jar) as a, zipfile.ZipFile(covered) as b:
                added = pg.add_jar_only_items(model, [("belt.jar", a), ("covered.jar", b)])
        self.assertEqual(set(added), {"belt"})
        self.assertEqual(model.items["belt"], ["belt:toolbelt"])
        self.assertEqual(model.items["known"], ["known:widget"])  # covered namespaces untouched
        self.assertEqual(model.display_names["belt:toolbelt"], "Toolbelt")
        self.assertEqual(model.extra["jar_only_items"], ["belt:toolbelt"])

    def test_validator_treats_jar_only_as_unverified(self):
        inv = validate.Inventory({"items": {"belt": ["belt:toolbelt"], "x": ["x:y"]},
                                  "jar_only_items": ["belt:toolbelt"]})
        self.assertIsNone(inv.known("item", "belt:toolbelt"))
        self.assertTrue(inv.known("item", "x:y"))
        self.assertFalse(inv.known("item", "x:nope"))


class TierWindows(unittest.TestCase):
    def test_window_inherits_from_required_chain(self):
        with tempfile.TemporaryDirectory() as d:
            qp = Path(d) / "config" / "boundless" / "questpacks" / "t"
            write_json(qp / "boundless" / "pack.json", {"pack": {"pack_format": 0}, "boundless": {"enabled": True}})
            q = qp / "data" / "t" / "quests"
            write_json(q / "categories" / "c.json", {"id": "c", "name": "C"})
            write_json(q / "c" / "010-a.json", {"id": "a", "category": "c",
                                                "completion": {"complete": [{"collect": "m:late", "count": 1}]}})
            write_json(q / "c" / "020-b.json", {"id": "b", "category": "c", "dependencies": "a",
                                                "completion": {"complete": [{"collect": "m:cheap", "count": 1}]}})
            book = bb.load_book(Path(d), include_disabled=True)
        w = validate.compute_tier_windows(book, {"m:late": 7, "m:cheap": 1})
        self.assertEqual(w["b"], 7)


class RewardProfile(unittest.TestCase):
    def test_materials_profile_turns_share_warning_into_note(self):
        reset_messages()
        with tempfile.TemporaryDirectory() as d:
            qp = Path(d) / "config" / "boundless" / "questpacks" / "t"
            write_json(qp / "boundless" / "pack.json", {"pack": {"pack_format": 0}, "boundless": {"enabled": True}})
            q = qp / "data" / "t" / "quests"
            write_json(q / "categories" / "c.json", {"id": "c", "name": "C", "reward_profile": "materials"})
            for i in range(12):
                write_json(q / "c" / ("%03d-q%d.json" % (i, i)), {
                    "id": "q%d" % i, "category": "c",
                    "completion": {"complete": [{"collect": "m:thing", "count": 1}]},
                    "reward": {"items": [{"item": "m:ingot" if i else "m:drill", "count": 4}]}})
            book = bb.load_book(Path(d), include_disabled=True)
        graph = {"palettes": {"capability": ["m:drill"]}, "items": {"m": ["ingot", "drill", "thing"]}}
        orig = validate.is_capability
        validate.is_capability = lambda it: it == "m:drill"
        try:
            validate.reward_audit(book, validate.Inventory(graph))
        finally:
            validate.is_capability = orig
        self.assertFalse([w for w in validate.warnings if "capability reward share" in w], validate.warnings)
        self.assertTrue([n for n in validate.notes if "reward_profile materials" in n], validate.notes)
