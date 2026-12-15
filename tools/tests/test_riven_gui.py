"""Tests for mcdev's Riven app instances: riven_gui.py, and gui-add / gui-update end to end.

    python3 -B -I -m unittest discover -s tools/tests -p 'test_riven_gui.py' -v

The end-to-end tests need the riven CLI (skipped without it) and use a scratch Riven data folder
(MCDEV_RIVEN_DATA), so they never touch the real Riven app's instances.
"""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / ".agnostic-ai/skills/mcdev/scripts"
HELPER = SCRIPTS / "riven_gui.py"
MCDEV = SCRIPTS / "mcdev.sh"

spec = importlib.util.spec_from_file_location("riven_gui", HELPER)
riven_gui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(riven_gui)


def helper(*args):
    return subprocess.run([sys.executable, "-I", str(HELPER), *map(str, args)],
                          capture_output=True, text=True)


def kv(text):
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


INSTANCE_ARGS = ["--name", "Fixture", "--mc", "1.21.1", "--loader-type", "neoforge",
                 "--loader-version", "21.1.268"]


class InstanceJson(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.path = self.tmp / "inst" / "instance.json"

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_create_matches_riven_shape(self):
        r = helper("instance", self.path, *INSTANCE_ARGS)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "created")
        data = json.loads(self.path.read_text())
        self.assertEqual(data["format"], 1)  # Riven skips instance.json without it
        self.assertEqual(data["$schema"], riven_gui.SCHEMA)
        self.assertEqual(data["name"], "Fixture")
        self.assertEqual(data["loader"], {"type": "neoforge", "version": "21.1.268"})
        self.assertEqual(data["overrides"], {})
        self.assertNotIn("own_mods", data)

    def test_create_own_mods(self):
        helper("instance", self.path, *INSTANCE_ARGS, "--own-mods")
        self.assertIs(json.loads(self.path.read_text())["own_mods"], True)

    def test_existing_unchanged(self):
        helper("instance", self.path, *INSTANCE_ARGS)
        r = helper("instance", self.path, *INSTANCE_ARGS)
        self.assertEqual(r.stdout.strip(), "unchanged")

    def test_sync_keeps_player_fields(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({
            "format": 1, "name": "Renamed in app", "minecraft": "1.21.1",
            "loader": {"type": "neoforge", "version": "21.1.200"},
            "overrides": {"memory": {"max": 4096}}, "own_mods": True,
            "last_played": "2026-12-15T20:42:18Z", "play_seconds": 20}))
        r = helper("instance", self.path, *INSTANCE_ARGS)
        self.assertEqual(r.stdout.strip(), "synced")
        data = json.loads(self.path.read_text())
        self.assertEqual(data["loader"]["version"], "21.1.268")
        self.assertEqual(data["name"], "Renamed in app")
        self.assertEqual(data["overrides"], {"memory": {"max": 4096}})
        self.assertEqual(data["play_seconds"], 20)
        self.assertIs(data["own_mods"], True)

    def test_refuses_unknown_format(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"name": "x", "minecraft": "1.21.1"}))
        r = helper("instance", self.path, *INSTANCE_ARGS)
        self.assertEqual(r.returncode, 2)


class State(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.game = self.tmp / "game"
        self.file = self.tmp / "packs" / "mcdev-fx.riven"
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(b"release v1")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def install_state(self, source, data):
        etag = "sha256:" + hashlib.sha256(data).hexdigest()
        d = self.game / ".riven"
        d.mkdir(parents=True, exist_ok=True)
        (d / "state.json").write_text(json.dumps({
            "format": 1, "source": str(source), "side": "client", "version": "0.1.0",
            "etag": etag, "files": {"config/a.txt": {}}}))

    def test_not_installed(self):
        s = kv(helper("state", self.game, self.file).stdout)
        self.assertEqual((s["installed"], s["pending"]), ("0", "0"))

    def test_up_to_date(self):
        self.install_state(self.file, b"release v1")
        s = kv(helper("state", self.game, self.file).stdout)
        self.assertEqual((s["installed"], s["same_source"], s["pending"], s["files"]), ("1", "1", "0", "1"))

    def test_changed_file_is_pending(self):
        self.install_state(self.file, b"release v1")
        self.file.write_bytes(b"release v2, same version")
        s = kv(helper("state", self.game, self.file).stdout)
        self.assertEqual(s["pending"], "1")

    def test_other_source_is_never_pending(self):
        self.install_state(self.tmp / "elsewhere.riven", b"other")
        s = kv(helper("state", self.game, self.file).stdout)
        self.assertEqual((s["same_source"], s["pending"]), ("0", "0"))

    def test_symlinked_path_counts_as_same(self):
        link = self.tmp / "link"
        link.symlink_to(self.file.parent)
        self.install_state(link / self.file.name, b"release v1")
        s = kv(helper("state", self.game, self.file).stdout)
        self.assertEqual(s["same_source"], "1")


class Running(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, pid):
        (self.tmp / "running.json").write_text(json.dumps({"pid": pid, "started": "2026-12-15T00:00:00Z"}))

    def test_none(self):
        self.assertEqual(helper("running", self.tmp).returncode, 1)

    def test_live_pid(self):
        self.write(os.getpid())
        r = helper("running", self.tmp)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, str(os.getpid())))

    def test_dead_pid(self):
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        self.write(p.pid)
        self.assertEqual(helper("running", self.tmp).returncode, 1)


@unittest.skipUnless(shutil.which("riven") and shutil.which("bash"), "needs the riven CLI")
class EndToEnd(unittest.TestCase):
    """gui-add / gui-update on an empty Riven fixture pack, with a scratch Riven data folder."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.root = cls.tmp / "root"
        cls.pack = cls.root / "packs" / "fx"
        cls.pack.mkdir(parents=True)
        r = subprocess.run(["riven", "init", "--mc", "1.21.1", "--loader", "neoforge@21.1.268", "--json"],
                           cwd=cls.pack, capture_output=True, text=True)
        if r.returncode != 0:
            raise unittest.SkipTest(f"riven init failed: {r.stderr.strip()}")
        cls.data = cls.tmp / "data"
        cls.env = dict(os.environ, MCDEV_ROOT=str(cls.root), MCDEV_HOME=str(cls.tmp / "home"),
                       MCDEV_RIVEN_DATA=str(cls.data), MCDEV_LOCAL_ENV=os.devnull)
        cls.env.pop("MCDEV_PACK", None)
        cls.env.pop("MCDEV_GUI_INSTANCE", None)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def setUp(self):
        shutil.rmtree(self.data, ignore_errors=True)
        cfg = self.pack / "overrides" / "common" / "config"
        shutil.rmtree(self.pack / "overrides", ignore_errors=True)
        cfg.mkdir(parents=True)
        (cfg / "a.txt").write_text("one\n")

    def mcdev(self, *args):
        return subprocess.run(["bash", str(MCDEV), *args], cwd=self.root, env=self.env,
                              capture_output=True, text=True)

    @property
    def game(self):
        return self.data / "instances" / "fx" / "minecraft"

    def test_add_then_update_flow(self):
        r = self.mcdev("gui-add")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        inst = self.data / "instances" / "fx"
        self.assertEqual(json.loads((inst / "instance.json").read_text())["format"], 1)
        self.assertEqual((self.game / "config" / "a.txt").read_text(), "one\n")
        state = json.loads((self.game / ".riven" / "state.json").read_text())
        self.assertEqual(os.path.realpath(state["source"]),
                         os.path.realpath(self.data / "packs" / "mcdev-fx.riven"))
        self.assertEqual([p.name for p in self.data.iterdir() if p.name.startswith(".mcdev-new-")], [])
        self.assertEqual(sorted(p.name for p in (self.data / "packs").iterdir()), ["mcdev-fx.riven"])

        r = self.mcdev("gui-add")
        self.assertEqual(r.returncode, 1)
        self.assertIn("gui-update", r.stderr)

        r = self.mcdev("gui-update")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("up to date", r.stdout)

        # A change at the same pack version: ready for the next Play, not installed yet.
        cfg = self.pack / "overrides" / "common" / "config"
        (cfg / "a.txt").unlink()
        (cfg / "b.txt").write_text("two\n")
        r = self.mcdev("gui-update")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("next time you press Play", r.stdout)
        self.assertTrue((self.game / "config" / "a.txt").exists())
        self.assertIn("update ready", self.mcdev("status").stdout)

        # --now refuses while the game runs, then installs and removes the stale file.
        running = inst / "running.json"
        running.write_text(json.dumps({"pid": os.getpid(), "started": "2026-12-15T00:00:00Z"}))
        r = self.mcdev("gui-update", "--now")
        self.assertEqual(r.returncode, 1)
        self.assertIn("running", r.stderr)
        running.unlink()
        r = self.mcdev("gui-update", "--now")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((self.game / "config" / "a.txt").exists())
        self.assertEqual((self.game / "config" / "b.txt").read_text(), "two\n")
        self.assertIn("up to date", self.mcdev("gui-update").stdout)

    def test_refuses_foreign_instances(self):
        other = self.data / "instances" / "fx"
        (other / "minecraft").mkdir(parents=True)
        (other / "instance.json").write_text(json.dumps({"format": 1, "name": "x", "minecraft": "1.21.1"}))
        r = self.mcdev("gui-add")
        self.assertEqual(r.returncode, 1)
        self.assertIn("already exists", r.stderr)
        r = self.mcdev("gui-update")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no pack installed", r.stderr)

    def test_rejects_test_instance_ids(self):
        for bad in ("_dev-fx", "Fx", "a/b"):
            r = self.mcdev("gui-add", "--instance", bad)
            self.assertEqual(r.returncode, 1, bad)
            self.assertIn("invalid Riven instance id", r.stderr)
        self.assertFalse((self.data / "instances").exists())

    def test_custom_id_and_name(self):
        r = self.mcdev("gui-add", "--instance", "fx-play", "--name", "FX (local)", "--own-mods")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads((self.data / "instances" / "fx-play" / "instance.json").read_text())
        self.assertEqual((data["name"], data.get("own_mods")), ("FX (local)", True))


if __name__ == "__main__":
    unittest.main()
