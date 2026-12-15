"""Riven pack staging, signatures, side handling and discover status, with a fake `riven` CLI.

No network: the fake executable "exports" a copy of riven.json and "installs" by writing a
small jar per content entry (like riven 1.3.2 it accepts only --side client|server and
prunes the mods it does not install).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from _common import SCRIPTS  # noqa: F401  (puts the scripts dir on sys.path)

import jar_source as js
import riven_resolve as rvn

FAKE_RIVEN = r'''#!/usr/bin/env python3
import json, os, sys, zipfile
from pathlib import Path
args = sys.argv[1:]
with open(os.environ["FAKE_RIVEN_LOG"], "a") as fh:
    fh.write(" ".join(args) + "\n")
def opt(name):
    return args[args.index(name) + 1] if name in args else None
if args[0] == "export":
    out = Path(opt("--out"))
    out.write_text(Path("riven.json").read_text())
    print(json.dumps({"path": str(out), "linked": 1, "embedded": 0, "skipped": []}))
elif args[0] == "install":
    side = opt("--side")
    if side not in ("client", "server"):
        sys.stderr.write("error: invalid value %r for '--side <SIDE>'\n" % side)
        sys.exit(2)
    pack = json.loads(Path(args[1]).read_text())
    dest = Path(opt("--dir"))
    skip = set(filter(None, os.environ.get("FAKE_RIVEN_SKIP", "").split(",")))
    keep = set()
    for e in pack["content"]:
        if e["id"] in skip or e.get("group") or e.get("side", "both") not in ("both", side):
            continue
        p = dest / e["file"]["path"]
        p.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(p, "w") as zf:
            zf.writestr("META-INF/neoforge.mods.toml", 'modLoader="javafml"\nloaderVersion="[1,)"\nlicense="MIT"\n[[mods]]\nmodId="%s"\nversion="1.0"\n' % e["id"].replace("-", "_"))
        keep.add(p.resolve())
    for old in (dest / "mods").glob("*.jar"):
        if old.resolve() not in keep:
            old.unlink()
    (dest / "config").mkdir(exist_ok=True)
    print(json.dumps({"updated": True, "version": pack["version"], "installed": len(keep), "removed": 0, "kept": [], "groups": {}, "changes": None}))
else:
    sys.exit(2)
'''


def write_json(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def write_jar(path, files):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)


def entry(mod_id, side="both", group=None):
    return {"id": mod_id, "kind": "mod", "name": mod_id.title(), "side": side, "group": group,
            "source": {"type": "modrinth", "project": "p", "version": "v"},
            "file": {"path": "mods/%s.jar" % mod_id, "size": 1, "hashes": {"sha1": "0"}, "url": "https://x/%s.jar" % mod_id}}


class RivenFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="qg-riven-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fake = self.tmp / "riven"
        self.fake.write_text(FAKE_RIVEN)
        self.fake.chmod(0o755)
        self.log = self.tmp / "riven.log"
        os.environ["FAKE_RIVEN_LOG"] = str(self.log)
        self.addCleanup(os.environ.pop, "FAKE_RIVEN_LOG", None)
        self.addCleanup(os.environ.pop, "FAKE_RIVEN_SKIP", None)
        self.pack = self.tmp / "packs" / "demo"
        self.content = [entry("alpha"), entry("beta", "client"), entry("opt", group="extras")]
        self.write_pack()
        (self.pack / "overrides" / "common" / "config").mkdir(parents=True)
        (self.pack / "overrides" / "common" / "config" / "a.toml").write_text("x=1\n")
        self.stage = self.tmp / "quests" / ".work" / "demo" / "stage"

    def write_pack(self):
        write_json(self.pack / "riven.json", {
            "format": 1, "name": "demo", "id": "demo", "version": "0.1.0", "minecraft": "1.21.1",
            "loader": {"type": "neoforge", "version": "21.1.1"}, "content": self.content})

    def stage_pack(self, side="both", reuse=False):
        return rvn.stage_pack(self.pack, side, self.stage, str(self.fake), reuse)

    def calls(self):
        return self.log.read_text().splitlines() if self.log.is_file() else []


class StagePackTests(RivenFixture):
    def test_both_without_server_only_installs_client_once(self):
        m = self.stage_pack()
        self.assertEqual(m["side"], "both")
        self.assertEqual(m["install_sides"], ["client"])
        self.assertEqual([c.split()[0] for c in self.calls()], ["export", "install"])
        self.assertIn("--side client", self.calls()[1])
        mods = sorted(p.name for p in (self.stage / "instance" / "mods").glob("*.jar"))
        self.assertEqual(mods, ["alpha.jar", "beta.jar"])  # optional group is not installed
        self.assertEqual(m["unresolved"], [])
        self.assertTrue(m["signature"] and m["overrides_signature"])

    def test_both_with_server_only_copies_just_those_files(self):
        self.content.append(entry("srv", "server"))
        self.write_pack()
        m = self.stage_pack()
        self.assertEqual(m["install_sides"], ["client", "server"])
        sides = [c.split("--side ")[1].split()[0] for c in self.calls() if c.startswith("install")]
        self.assertEqual(sides, ["client", "server"])
        mods = sorted(p.name for p in (self.stage / "instance" / "mods").glob("*.jar"))
        self.assertEqual(mods, ["alpha.jar", "beta.jar", "srv.jar"])
        self.assertFalse((self.stage / "server-instance").exists())
        self.assertEqual(m["unresolved"], [])

    def test_explicit_server_side(self):
        m = self.stage_pack("server")
        self.assertEqual(m["install_sides"], ["server"])
        mods = sorted(p.name for p in (self.stage / "instance" / "mods").glob("*.jar"))
        self.assertEqual(mods, ["alpha.jar"])

    def test_missing_entries_are_reported_unresolved(self):
        os.environ["FAKE_RIVEN_SKIP"] = "beta"
        m = self.stage_pack()
        self.assertEqual([u["id"] for u in m["unresolved"]], ["beta"])
        self.assertEqual(rvn.graph_section(m)["unresolved"], m["unresolved"])
        self.assertEqual(rvn.summarize(m)["unresolved"], 1)

    def test_install_failure_keeps_partial_manifest_that_is_not_reused(self):
        bad = self.tmp / "bad"
        bad.write_text("#!/bin/sh\nif [ \"$1\" = export ]; then echo '{}'; exit 0; fi\necho boom >&2; exit 1\n")
        bad.chmod(0o755)
        with self.assertRaises(rvn.RivenError):
            rvn.stage_pack(self.pack, "both", self.stage, str(bad), False)
        self.assertIn("error", json.loads((self.stage / "riven_manifest.json").read_text()))
        m = self.stage_pack(reuse=True)  # restages with the good fake
        self.assertNotIn("reused", m)


class ReuseTests(RivenFixture):
    def test_reuse_when_unchanged(self):
        self.stage_pack()
        n = len(self.calls())
        m = self.stage_pack(reuse=True)
        self.assertTrue(m["reused"])
        self.assertEqual(len(self.calls()), n)

    def test_restage_when_riven_json_changed(self):
        sig = self.stage_pack()["signature"]
        self.content.append(entry("gamma"))
        self.write_pack()
        m = self.stage_pack(reuse=True)
        self.assertNotIn("reused", m)
        self.assertNotEqual(m["signature"], sig)
        self.assertEqual(m["signature"], rvn.mods_signature(self.pack))
        self.assertTrue((self.stage / "instance" / "mods" / "gamma.jar").is_file())

    def test_restage_when_overrides_or_side_changed(self):
        self.stage_pack()
        (self.pack / "overrides" / "common" / "config" / "a.toml").write_text("x=2\n")
        self.assertNotIn("reused", self.stage_pack(reuse=True))
        self.assertTrue(self.stage_pack(reuse=True)["reused"])
        self.assertNotIn("reused", self.stage_pack("client", reuse=True))

    def test_old_manifest_without_signature_is_not_reused(self):
        self.stage_pack()
        path = self.stage / "riven_manifest.json"
        data = json.loads(path.read_text())
        del data["signature"]
        path.write_text(json.dumps(data))
        self.assertNotIn("reused", self.stage_pack(reuse=True))


class BaseJarTests(RivenFixture):
    def test_riven_json_versions_find_base_jars(self):
        libs = self.tmp / "libs"
        v = libs / "com/mojang/minecraft/1.21.1/minecraft-1.21.1-client.jar"
        n = libs / "net/neoforged/neoforge/21.1.1/neoforge-21.1.1-universal.jar"
        for p in (v, n):
            write_jar(p, {"x": "y"})
        old = js.PRISM_LIBRARIES
        js.PRISM_LIBRARIES = libs
        self.addCleanup(setattr, js, "PRISM_LIBRARIES", old)
        self.assertEqual(js._pack_versions(self.pack), {"minecraft": "1.21.1", "neoforge": "21.1.1"})
        base = js.find_base_jars(self.pack)
        self.assertEqual((base["vanilla"], base["neoforge"]), (v, n))
        self.assertEqual(base["notes"], [])


class GraphAndStatusTests(RivenFixture):
    """pack_graph.py + discover.py status on a Riven pack, as subprocesses (the repo layout
    packs/<id> + quests/.work/<id> is what makes status find the work dir)."""

    def run_py(self, script, *args):
        env = dict(os.environ, HOME=str(self.tmp / "home"), XDG_CACHE_HOME=str(self.tmp / "cache"))
        return subprocess.run([sys.executable, "-B", "-I", str(SCRIPTS / script), *args],
                              capture_output=True, text=True, env=env)

    def graph_path(self):
        sub = "boundless" if SCRIPTS.parent.name == "qg-boundless" else ""
        return self.stage.parent / sub / "quest_graph.json"

    def scan(self, *extra):
        out = self.graph_path()
        out.parent.mkdir(parents=True, exist_ok=True)
        return self.run_py("pack_graph.py", str(self.pack), "-o", str(out), "--stage", str(self.stage),
                           "--riven", str(self.fake), *extra)

    def status(self):
        extra = ["--offline"] if SCRIPTS.parent.name == "qg-boundless" else []
        return self.run_py("discover.py", "status", str(self.pack), *extra)

    def test_graph_has_riven_section_and_status_tracks_freshness(self):
        r = self.scan()
        self.assertEqual(r.returncode, 0, r.stderr)
        graph = json.loads(self.graph_path().read_text())
        self.assertEqual(graph["riven"]["signature"], rvn.mods_signature(self.pack))
        self.assertEqual(graph["riven"]["side"], "both")
        self.assertEqual(graph["riven"]["unresolved"], [])
        self.assertIn("alpha", {m["id"] for m in graph["mods"]})

        s = self.status()
        self.assertEqual(s.returncode, 0, s.stderr)
        self.assertIn("| riven | 3 content entries", s.stdout)
        self.assertIn("graph: FRESH", s.stdout)

        self.content.append(entry("gamma"))
        self.write_pack()
        s = self.status().stdout
        self.assertIn("graph: STALE", s)
        self.assertIn("pack mod set changed", s)
        scan = [ln for ln in s.splitlines() if ln.startswith("next, scan") or "next, scan:" in ln][0]
        self.assertIn("--stage %s" % self.stage, scan)

    def test_scan_command_carries_side_over(self):
        self.assertEqual(self.scan("--side", "client").returncode, 0)
        self.content.append(entry("gamma"))
        self.write_pack()
        scan = [ln for ln in self.status().stdout.splitlines() if "next, scan:" in ln][0]
        self.assertIn("--side client", scan)
        self.assertIn("--stage", scan)


if __name__ == "__main__":
    unittest.main()
