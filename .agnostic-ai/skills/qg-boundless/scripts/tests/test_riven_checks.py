"""Riven packs get the same live-book lookup and mod checks as packwiz packs (fake `riven` CLI)."""
import json
import subprocess
import sys
import unittest

from _common import SCRIPTS  # noqa: F401  (puts the scripts dir on sys.path)

import boundless_book as bb
import boundless_install as binst
import pack_graph_common as pgc
import riven_resolve as rvn
import validate
import test_riven as tr


def reset_messages():
    for bucket in (validate.errors, validate.warnings, validate.notes):
        del bucket[:]


def entry_at(mod_id, path, **kw):
    e = tr.entry(mod_id, **kw)
    e["file"]["path"] = path
    return e


class RivenChecks(tr.RivenFixture):
    def setUp(self):
        super().setUp()
        self.content = [
            entry_at("boundless-quests", "mods/boundless-1.21.1-Fabric-11.1.jar", side="client"),
            entry_at("clientmod", "mods/clientmod.jar", side="client"),
            entry_at("optmod", "mods/optmod.jar", group="extras"),
            entry_at("questlog", "mods/questlog-1.0.jar"),
        ]
        self.content[0]["source"]["project"] = binst.PROJECT_ID
        self.write_pack()
        self.qp = self.pack / "overrides" / "common" / "config" / "boundless" / "questpacks" / "t"
        tr.write_json(self.qp / "boundless" / "pack.json", {"pack": {"pack_format": 0}, "boundless": {"enabled": True}})
        q = self.qp / "data" / "t" / "quests"
        tr.write_json(q / "categories" / "c.json", {"id": "c", "name": "C"})
        tr.write_json(q / "c" / "010-a.json", {
            "id": "a", "category": "c",
            "completion": {"complete": [{"collect": "clientmod:widget", "count": 1},
                                        {"collect": "optmod:thing", "count": 1}]}})

    def graph(self):
        manifest = self.stage_pack()
        graph = {"riven": rvn.graph_section(manifest), "boundless": {"jar": "boundless-1.21.1-Fabric-11.1.jar"},
                 "mods": [{"id": "boundless", "name": "Boundless", "jar": "boundless-1.21.1-Fabric-11.1.jar"},
                          {"id": "clientmod", "name": "Client Mod", "jar": "clientmod.jar"},
                          {"id": "optmod", "name": "Opt Mod", "jar": "optmod.jar"}]}
        pgc.annotate_riven(graph, manifest)
        return graph

    def test_annotate_riven_tags_side_and_optional(self):
        by_id = {m["id"]: m.get("riven") for m in self.graph()["mods"]}
        self.assertEqual(by_id["boundless"]["side"], "client")
        self.assertEqual(by_id["clientmod"]["side"], "client")
        self.assertTrue(by_id["optmod"]["optional"])
        self.assertEqual(by_id["optmod"]["group"], "extras")

    def test_validate_reports_what_the_packwiz_path_does(self):
        graph = self.graph()
        book = bb.load_book(self.pack, include_disabled=True)
        reset_messages()
        validate.check_pack(book, graph, self.pack)
        errors, warnings = " | ".join(validate.errors), " | ".join(validate.warnings)
        self.assertIn("Boundless is the fabric build", errors)
        self.assertIn("riven add --pin", errors)
        self.assertIn("is not a NeoForge build", errors)
        self.assertIn("Boundless is side=client", errors)
        self.assertIn("(pack)", errors)
        self.assertIn("client-only mod Client Mod (clientmod)", warnings)
        self.assertIn("optional mod Opt Mod (optmod)", warnings)
        self.assertIn("Questlog is installed alongside Boundless", warnings)
        self.assertNotIn("mods changed since the graph", warnings)

    def test_optional_boundless_and_stale_graph(self):
        graph = self.graph()
        graph["mods"][0]["riven"]["optional"] = True
        self.content.append(entry_at("gamma", "mods/gamma.jar"))
        self.write_pack()
        reset_messages()
        validate.check_pack(bb.load_book(self.pack, include_disabled=True), graph, self.pack)
        self.assertTrue(any("Boundless is an optional mod" in e for e in validate.errors), validate.errors)
        self.assertTrue(any("mods changed since the graph" in w for w in validate.warnings), validate.warnings)

    def test_install_scan_and_advice_for_riven(self):
        info = binst.scan(self.pack)
        self.assertEqual((info["backend"], info["loader"]), ("riven", "fabric"))
        self.assertEqual([o[0] for o in info["others"]], ["Questlog"])
        lines = "\n".join(binst.install_advice(info, online=False))
        self.assertIn("fabric build", lines)
        self.assertIn("riven remove boundless-quests", lines)
        self.assertIn("riven add", lines)
        self.assertNotIn("packwiz remove", lines)
        self.content[0]["file"]["path"] = "mods/boundless-1.21.1-neo-12.1.jar"
        self.write_pack()
        self.assertEqual(binst.install_advice(binst.scan(self.pack), online=False), [])
        self.content.pop(0)
        self.write_pack()
        self.assertIn("riven add boundless-quests", "\n".join(binst.install_advice(binst.scan(self.pack), online=False)))

    def run_py(self, script, *args):
        return subprocess.run([sys.executable, "-B", "-I", str(SCRIPTS / script), *args],
                              capture_output=True, text=True)

    def test_book_under_overrides_common_is_found_everywhere(self):
        packs, kind = bb.find_questpacks(self.pack)
        self.assertEqual((kind, [p.name for p in packs]), ("instance", ["t"]))
        self.assertEqual(validate.game_dir_of(self.pack, "instance"), self.pack / "overrides" / "common")
        # side-specific overrides are searched too, common wins on a clash
        other = self.pack / "overrides" / "client" / "config" / "boundless" / "questpacks" / "c2"
        tr.write_json(other / "boundless" / "pack.json", {"pack": {"pack_format": 0}})
        (other / "data" / "c2" / "quests").mkdir(parents=True)
        self.assertEqual([p.name for p in bb.find_questpacks(self.pack)[0]], ["c2", "t"])

        (self.pack / "overrides" / "common" / "config" / "boundless-common.toml").write_text(
            "[UI]\nenableBuiltinQuestPack = false\n")
        s = self.run_py("discover.py", "status", str(self.pack), "--offline").stdout
        self.assertIn("overrides/common/config/boundless-common.toml: built-in vanilla questpack off", s)
        self.assertRegex(s, r"live questpacks: .*demo")
        self.assertNotIn("live questpacks: none", s)
        self.assertIn("BOUNDLESS: Boundless metafile riven.json:boundless-quests is a fabric build", s)

        v = self.run_py("validate.py", str(self.pack))
        self.assertIn("questpack: t | ", v.stdout)
        self.assertIn("loaded: 1 quests", v.stdout)

    def test_render_preview_never_lands_in_the_riven_pack(self):
        r = self.run_py("render_book.py", str(self.pack))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        want = self.tmp / "quests" / ".work" / "demo" / "boundless" / "book_preview.html"
        self.assertTrue(want.is_file(), r.stdout)
        self.assertEqual(list(self.pack.rglob("book_preview.html")), [])


if __name__ == "__main__":
    unittest.main()
