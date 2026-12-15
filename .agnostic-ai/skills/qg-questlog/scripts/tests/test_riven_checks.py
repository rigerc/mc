"""Riven packs: live Questlog book under overrides/common and side/optional checks (fake `riven` CLI)."""
import subprocess
import sys

from _common import SCRIPTS  # noqa: F401  (puts the scripts dir on sys.path)

import pack_graph_common as pgc
import riven_resolve as rvn
import validate
import test_riven as tr


def reset_messages():
    for bucket in (validate.errors, validate.warnings, validate.notes):
        del bucket[:]


class RivenQuestlog(tr.RivenFixture):
    def setUp(self):
        super().setUp()
        self.content = [tr.entry("alpha"), tr.entry("clientmod", "client"), tr.entry("optmod", group="extras")]
        self.write_pack()
        self.qdir = self.pack / "overrides" / "common" / "config" / "questlog"
        tr.write_json(self.qdir / "chapters" / "main.json", {"name": "Main"})
        tr.write_json(self.qdir / "quests" / "main" / "a.json", {
            "objectives": [{"type": "questlog:item", "item": "clientmod:widget"},
                           {"type": "questlog:item", "item": "optmod:thing"}]})

    def graph(self):
        manifest = self.stage_pack()
        graph = {"riven": rvn.graph_section(manifest),
                 "mods": [{"id": "clientmod", "name": "Client Mod", "jar": "clientmod.jar"},
                          {"id": "optmod", "name": "Opt Mod", "jar": "optmod.jar"}]}
        pgc.annotate_riven(graph, manifest)
        return graph

    def test_find_questlog_dir_in_overrides_common(self):
        self.assertEqual(validate.find_questlog_dir(self.pack), self.qdir)

    def test_check_pack_side_optional_and_stale(self):
        graph = self.graph()
        quests, _, _ = validate.load_book(self.qdir)
        reset_messages()
        validate.check_pack(quests, graph, self.pack)
        warns = " | ".join(validate.warnings)
        self.assertIn("client-only mod Client Mod (clientmod)", warns)
        self.assertIn("optional mod Opt Mod (optmod)", warns)
        self.assertNotIn("mods changed since the graph", warns)
        self.content.append(tr.entry("gamma"))
        self.write_pack()
        reset_messages()
        validate.check_pack(quests, graph, self.pack)
        self.assertTrue(any("mods changed since the graph" in w for w in validate.warnings), validate.warnings)

    def test_render_preview_goes_to_work_dir(self):
        r = subprocess.run([sys.executable, "-B", "-I", str(SCRIPTS / "render_book.py"), str(self.pack)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((self.tmp / "quests" / ".work" / "demo" / "book_preview.html").is_file(), r.stdout)
        self.assertEqual(list(self.pack.rglob("book_preview.html")), [])


if __name__ == "__main__":
    import unittest
    unittest.main()
