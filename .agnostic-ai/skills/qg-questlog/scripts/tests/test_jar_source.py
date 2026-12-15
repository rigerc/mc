"""jar_source offline scanner: load order, conditions, ingredients, layers, inventory."""
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from _common import SCRIPTS  # noqa: F401  (puts scripts/ on sys.path)
import jar_source as js


def toml(modid, deps=()):
    out = '[[mods]]\nmodId="%s"\nversion="1"\n' % modid
    for dep, ordering, typ in deps:
        out += '[[dependencies.%s]]\nmodId="%s"\ntype="%s"\nordering="%s"\n' % (modid, dep, typ, ordering)
    return out


def make_jar(path, modid, files=None, deps=()):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("META-INF/neoforge.mods.toml", toml(modid, deps))
        for name, content in (files or {}).items():
            zf.writestr(name, content if isinstance(content, str) else json.dumps(content))


def shapeless(result, *ingredients, **extra):
    d = {"type": "minecraft:crafting_shapeless", "ingredients": list(ingredients), "result": {"id": result}}
    d.update(extra)
    return d


class Scan(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.mods = self.root / "mods"
        self.mods.mkdir()
        self.handles = []

    def tearDown(self):
        for _l, zf in self.handles:
            zf.close()
        self._tmp.cleanup()

    def scan(self, **kw):
        self.handles = js._collect_jars(self.mods)
        model, _mods, _ns = js.load_model(self.handles, **kw)
        return model

    def recipe(self, model, rid):
        return next((r for r in model.recipes if r["id"] == rid), None)


class Overrides(Scan):
    def two_mods(self, deps, names=("alpha", "zeta")):
        for name, d in zip(names, (deps, ())):
            make_jar(self.mods / (name + ".jar"), name, {
                "data/zeta/recipe/thing.json": shapeless("zeta:thing", {"item": "%s:in" % name}),
            }, d)

    def test_alphabetical_tie_break_last_wins(self):
        self.two_mods(())
        m = self.scan()
        self.assertEqual(self.recipe(m, "zeta:thing")["ingredients"][0]["value"], "zeta:in")
        ov = m.coverage["overridden_recipes"]
        self.assertEqual(ov[0]["winner"], "zeta.jar")
        self.assertEqual(ov[0]["losers"], ["alpha.jar"])

    def test_explicit_after_dependency_wins(self):
        # alpha depends on zeta (ordering AFTER) so it loads later than zeta and wins
        self.two_mods([("zeta", "AFTER", "required")])
        m = self.scan()
        self.assertEqual(self.recipe(m, "zeta:thing")["ingredients"][0]["value"], "alpha:in")
        self.assertEqual(m.coverage["overridden_recipes"][0]["winner"], "alpha.jar")
        self.assertEqual(m.coverage["mod_load_order"], ["zeta.jar", "alpha.jar"])

    def test_required_dependency_without_ordering_loads_after(self):
        self.two_mods([("zeta", "NONE", "required")])
        m = self.scan()
        self.assertEqual(self.recipe(m, "zeta:thing")["ingredients"][0]["value"], "alpha:in")

    def test_optional_dependency_does_not_order(self):
        self.two_mods([("zeta", "NONE", "optional")])
        m = self.scan()
        self.assertEqual(self.recipe(m, "zeta:thing")["ingredients"][0]["value"], "zeta:in")

    def test_before_ordering(self):
        self.two_mods([("zeta", "BEFORE", "required")])
        m = self.scan()
        self.assertEqual(m.coverage["mod_load_order"], ["alpha.jar", "zeta.jar"])

    def test_dependency_cycle_does_not_hang(self):
        make_jar(self.mods / "a.jar", "a", deps=[("b", "AFTER", "required")])
        make_jar(self.mods / "b.jar", "b", deps=[("a", "AFTER", "required")])
        m = self.scan()
        self.assertEqual(m.coverage["mod_order"]["cycle_breaks"], 1)
        self.assertEqual(len(m.coverage["mod_load_order"]), 2)

    def test_tags_merge_unless_replace(self):
        for name, vals, rep in (("alpha", ["a:x"], False), ("beta", ["b:y"], False), ("gamma", ["g:z"], True)):
            make_jar(self.mods / (name + ".jar"), name, {"data/c/tags/item/stuff.json": {"replace": rep, "values": vals}})
        m = self.scan()
        self.assertEqual(m.item_tags["c:stuff"], {"g:z"})
        self.assertEqual(m.coverage["tags_replaced"][0]["by"], "gamma.jar")
        (self.mods / "gamma.jar").unlink()
        for h in self.handles:
            h[1].close()
        m = self.scan()
        self.assertEqual(m.item_tags["c:stuff"], {"a:x", "b:y"})

    def test_loot_highest_layer_wins(self):
        loot = lambda item: {"pools": [{"entries": [{"type": "minecraft:item", "name": item}]}]}
        make_jar(self.mods / "alpha.jar", "alpha", {"data/q/loot_table/blocks/rock.json": loot("a:one")})
        make_jar(self.mods / "beta.jar", "beta", {"data/q/loot_table/blocks/rock.json": loot("b:two")})
        m = self.scan()
        self.assertEqual([d["item"] for l in m.loot for d in l["drops"]], ["b:two"])
        self.assertEqual(m.coverage["overridden_loot"][0]["winner"], "beta.jar")


class Conditions(Scan):
    def test_failing_conditions_dropped_unknown_kept(self):
        def cond(*c):
            return {"neoforge:conditions": list(c)}
        files = {
            "data/t/recipe/ok_loaded.json": shapeless("t:a", {"item": "t:i"}, **cond({"type": "neoforge:mod_loaded", "modid": "t"})),
            "data/t/recipe/missing.json": shapeless("t:b", {"item": "t:i"}, **cond({"type": "neoforge:mod_loaded", "modid": "ghost"})),
            "data/t/recipe/not_missing.json": shapeless("t:c", {"item": "t:i"}, **cond({"type": "neoforge:not", "value": {"type": "neoforge:mod_loaded", "modid": "ghost"}})),
            "data/t/recipe/or.json": shapeless("t:d", {"item": "t:i"}, **cond({"type": "neoforge:or", "values": [{"type": "neoforge:false"}, {"type": "neoforge:mod_loaded", "modid": "t"}]})),
            "data/t/recipe/and.json": shapeless("t:e", {"item": "t:i"}, **cond({"type": "neoforge:and", "values": [{"type": "neoforge:true"}, {"type": "neoforge:mod_loaded", "modid": "ghost"}]})),
            "data/t/recipe/legacy.json": shapeless("t:f", {"item": "t:i"}, **cond({"type": "forge:mod_loaded", "modid": "ghost"})),
            "data/t/recipe/never.json": shapeless("t:g", {"item": "t:i"}, **cond({"type": "neoforge:never"})),
            "data/t/recipe/unknown.json": shapeless("t:h", {"item": "t:i"}, **cond({"type": "weird:config", "x": 1})),
            "data/t/recipe/tag_empty.json": shapeless("t:j", {"item": "t:i"}, **cond({"type": "neoforge:tag_empty", "tag": "c:nothing"})),
            "data/t/recipe/tag_full.json": shapeless("t:k", {"item": "t:i"}, **cond({"type": "neoforge:tag_empty", "tag": "t:stuff"})),
            "data/t/recipe/exists_missing.json": shapeless("t:l", {"item": "t:i"}, **cond({"type": "neoforge:item_exists", "item": "ghost:thing"})),
            "data/t/tags/item/stuff.json": {"values": ["t:i"]},
        }
        make_jar(self.mods / "t.jar", "t", files)
        m = self.scan()
        ids = {r["id"] for r in m.recipes}
        self.assertEqual(ids, {"t:ok_loaded", "t:not_missing", "t:or", "t:unknown", "t:tag_empty"})
        self.assertEqual(self.recipe(m, "t:unknown")["conditions_met"], 2)
        self.assertEqual(self.recipe(m, "t:ok_loaded")["conditions_met"], 1)
        self.assertEqual(m.coverage["unknown_conditions"], {"weird:config": 1})
        self.assertEqual(m.coverage["recipes_dropped_by_conditions"], 6)
        self.assertTrue(all(r["conditions_met"] for r in m.recipes))

    def test_failing_top_layer_hides_lower_recipe(self):
        make_jar(self.mods / "alpha.jar", "alpha", {"data/q/recipe/x.json": shapeless("q:x", {"item": "a:i"})})
        make_jar(self.mods / "beta.jar", "beta", {"data/q/recipe/x.json": shapeless(
            "q:x", {"item": "b:i"}, **{"neoforge:conditions": [{"type": "neoforge:false"}]})})
        m = self.scan()
        self.assertIsNone(self.recipe(m, "q:x"))


class Ingredients(Scan):
    def build(self, recipes):
        files = {"data/t/recipe/%s.json" % k: v for k, v in recipes.items()}
        make_jar(self.mods / "t.jar", "t", files)
        return self.scan()

    def test_key_without_shaped_in_type(self):
        m = self.build({"custom": {
            "type": "t:custom_press", "pattern": ["AB"], "result": {"id": "t:out"},
            "key": {"A": {"item": "t:a"}, "B": {"tag": "c:plates"}}}})
        got = self.recipe(m, "t:custom")["ingredients"]
        self.assertEqual([(i["kind"], i["value"]) for i in got], [("item", "t:a"), ("tag", "c:plates")])

    def test_compound_difference_intersection_and_arrays(self):
        m = self.build({
            "comp": shapeless("t:o1", {"type": "neoforge:compound", "ingredients": [{"item": "t:a"}, {"item": "t:b"}]}),
            "arr": shapeless("t:o2", [{"item": "t:a"}, {"item": "t:b"}, {"item": "t:a"}], {"item": "t:c"}),
            "diff": shapeless("t:o3", {"type": "neoforge:difference", "base": {"item": "t:a"}, "subtracted": {"item": "t:b"}}),
            "inter": shapeless("t:o4", {"type": "neoforge:intersection", "children": [{"item": "t:a"}, {"tag": "c:x"}]}),
            "fluid": {"type": "t:fill", "ingredients": [{"item": "t:bucket"}, {"type": "neoforge:single", "fluid": "minecraft:water", "amount": 250}],
                      "result": {"id": "t:o5"}},
        })
        comp = self.recipe(m, "t:comp")["ingredients"]
        self.assertEqual(len(comp), 1)
        self.assertEqual((comp[0]["kind"], comp[0]["options"], comp[0]["total"]), ("any_of", ["t:a", "t:b"], 2))
        arr = self.recipe(m, "t:arr")["ingredients"]
        self.assertEqual([i["kind"] for i in arr], ["any_of", "item"])
        self.assertEqual(arr[0]["options"], ["t:a", "t:b"])
        self.assertEqual(self.recipe(m, "t:diff")["ingredients"], [{"kind": "item", "value": "t:a"}])
        self.assertEqual(self.recipe(m, "t:inter")["ingredients"], [{"kind": "item", "value": "t:a"}])
        fl = self.recipe(m, "t:fluid")["ingredients"]
        self.assertEqual((fl[1]["kind"], fl[1]["value"], fl[1]["amount"]), ("fluid", "fluid:minecraft:water", 250))
        self.assertEqual(m.coverage["ingredient_approximations"],
                         {"compound": 1, "difference_base_only": 1, "intersection_first_child": 1})

    def test_array_with_tag_expands_options(self):
        make_jar(self.mods / "t.jar", "t", {
            "data/t/recipe/r.json": shapeless("t:o", [{"tag": "t:planks"}, {"item": "t:x"}]),
            "data/t/tags/item/planks.json": {"values": ["t:p1", "t:p2"]},
        })
        m = self.scan()
        ing = self.recipe(m, "t:r")["ingredients"][0]
        self.assertEqual((ing["kind"], ing["options"], ing["total"]), ("any_of", ["t:p1", "t:p2", "t:x"], 3))


class Layers(Scan):
    def test_kubejs_data_above_mods_and_global_datapacks(self):
        make_jar(self.mods / "moonlight.jar", "moonlight")
        make_jar(self.mods / "t.jar", "t", {
            "data/t/recipe/a.json": shapeless("t:a", {"item": "t:jar"}),
            "data/t/recipe/b.json": shapeless("t:b", {"item": "t:jar"}),
        })
        game = self.root / "game"
        (game / "config").mkdir(parents=True)
        (game / "config" / "moonlight-common.toml").write_text('[x]\n\tglobal_datapacks_folder = "my-global"\n')
        pack = game / "my-global" / "pack1" / "data" / "t" / "recipe"
        pack.mkdir(parents=True)
        (pack / "b.json").write_text(json.dumps(shapeless("t:b", {"item": "t:global"})))
        (pack / "c.json").write_text(json.dumps(shapeless("t:c", {"item": "t:global"})))
        kube = game / "kubejs" / "data" / "t" / "recipe"
        kube.mkdir(parents=True)
        (kube / "a.json").write_text(json.dumps(shapeless("t:a", {"item": "t:kube"})))
        m = self.scan(game_roots=[game])
        val = lambda rid: self.recipe(m, rid)["ingredients"][0]["value"]
        self.assertEqual((val("t:a"), val("t:b"), val("t:c")), ("t:kube", "t:global", "t:global"))
        self.assertEqual(self.recipe(m, "t:a")["source"], "kubejs")
        self.assertEqual(self.recipe(m, "t:b")["source"], "datapack")
        kinds = [(l["kind"], l["label"]) for l in m.coverage["layers"]]
        self.assertEqual(kinds, [("datapack", "datapack:moonlight/pack1"), ("kubejs", "kubejs/data")])

    def test_global_datapack_folder_ignored_without_its_loader(self):
        make_jar(self.mods / "t.jar", "t")
        game = self.root / "game"
        pack = game / "moonlight-global-datapacks" / "p" / "data" / "t" / "recipe"
        pack.mkdir(parents=True)
        (pack / "x.json").write_text(json.dumps(shapeless("t:x", {"item": "t:i"})))
        m = self.scan(game_roots=[game])
        self.assertIsNone(self.recipe(m, "t:x"))

    def test_explicit_datapack_dir(self):
        make_jar(self.mods / "t.jar", "t")
        extra = self.root / "extra"
        zpath = extra / "bundle.zip"
        extra.mkdir()
        with zipfile.ZipFile(zpath, "w") as zf:
            zf.writestr("data/t/recipe/z.json", json.dumps(shapeless("t:z", {"item": "t:i"})))
        m = self.scan(datapack_dirs=[extra])
        self.assertIsNotNone(self.recipe(m, "t:z"))

    def test_base_jars_are_the_lowest_layer(self):
        make_jar(self.mods / "t.jar", "t", {"data/minecraft/recipe/stick.json": shapeless("minecraft:stick", {"item": "t:rod"})})
        van = self.root / "client.jar"
        with zipfile.ZipFile(van, "w") as zf:
            zf.writestr("data/minecraft/recipe/stick.json", json.dumps(shapeless("minecraft:stick", {"item": "minecraft:bamboo"})))
            zf.writestr("data/minecraft/recipe/torch.json", json.dumps(shapeless("minecraft:torch", {"item": "minecraft:stick"})))
            zf.writestr("data/minecraft/tags/item/planks.json", json.dumps({"values": ["minecraft:oak_planks"]}))
        nf = self.root / "nf.jar"
        with zipfile.ZipFile(nf, "w") as zf:
            zf.writestr("data/c/tags/item/rods.json", json.dumps({"values": ["minecraft:stick"]}))
        m = self.scan(vanilla_jar=van, neoforge_jar=nf)
        self.assertEqual(self.recipe(m, "minecraft:stick")["ingredients"][0]["value"], "t:rod")
        self.assertEqual(self.recipe(m, "minecraft:torch")["source"], "vanilla")
        self.assertIn("c:rods", m.item_tags)
        self.assertIn("minecraft:planks", m.item_tags)

    def test_find_base_jars_degrades_when_missing(self):
        pack = self.root / "pack"
        pack.mkdir()
        (pack / "pack.toml").write_text('[versions]\nminecraft = "9.9.9"\nneoforge = "0.0.0"\n')
        found = js.find_base_jars(pack, vanilla_jar=self.root / "nope.jar")
        self.assertIsNone(found["vanilla"])
        self.assertIsNone(found["neoforge"])
        self.assertEqual(len(found["notes"]), 2)
        m = self.scan(vanilla_jar=found["vanilla"], neoforge_jar=found["neoforge"])
        self.assertEqual(m.coverage["layers"], [])


class Inventory(Scan):
    def test_items_need_a_model_and_a_real_name(self):
        lang = {"item.t.gear": "Gear", "block.t.ore": "Ore", "item.t.gear.tooltip": "tip",
                "item.t.desc.line1": "junk", "item.t.hidden": "Hidden"}
        files = {"assets/t/lang/en_us.json": lang}
        for n in ("gear", "ore", "gear_gui", "stray"):
            files["assets/t/models/item/%s.json" % n] = {"parent": "item/generated"}
        files["data/t/recipe/r.json"] = shapeless("t:stray", {"item": "t:gear"})
        make_jar(self.mods / "t.jar", "t", files)
        m = self.scan()
        self.assertEqual(m.items["t"], ["t:gear", "t:ore", "t:stray"])
        self.assertNotIn("t:gear.tooltip", m.display_names)
        self.assertEqual(m.display_names["t:gear"], "Gear")

    def test_namespace_without_models_falls_back_to_lang(self):
        make_jar(self.mods / "t.jar", "t", {"assets/t/lang/en_us.json": {"item.t.gear": "Gear"}})
        m = self.scan()
        self.assertEqual(m.items["t"], ["t:gear"])


if __name__ == "__main__":
    unittest.main()


class ModMetadata(unittest.TestCase):
    """The mod's own id comes from [[mods]], not the first modId in the file."""

    def _meta(self, text):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "m.jar"
            with zipfile.ZipFile(p, "w") as zf:
                zf.writestr("META-INF/neoforge.mods.toml", text)
            with zipfile.ZipFile(p) as zf:
                return js._extract_mod_metadata("m.jar", zf)

    def test_dependencies_before_mods_block(self):
        # Controlify's layout: dependency tables first, each with modId = "minecraft"
        text = (
            'modLoader = "javafml"\nlicense = "LGPL"\n'
            '\t[[dependencies.controlify]]\n\t\ttype = "required"\n\t\tmodId = "minecraft"\n'
            '\t[[dependencies.controlify]]\n\t\tmodId = "yet_another_config_lib_v3"\n'
            '[[mods]]\n\tdisplayName = "Controlify"\n\tversion = "3.0.1"\n\tmodId = "controlify"\n'
            '[[mixins]]\n\tconfig = "controlify.mixins.json"\n'
        )
        m = self._meta(text)
        self.assertEqual(m["id"], "controlify")
        self.assertEqual(m["name"], "Controlify")
        self.assertEqual(m["version"], "3.0.1")
        self.assertIn("yet_another_config_lib_v3", m["depends"])

    def test_plain_layout_unchanged(self):
        m = self._meta(toml("create", [("flywheel", "AFTER", "required")]))
        self.assertEqual(m["id"], "create")
        self.assertIn("flywheel", m["depends"])
