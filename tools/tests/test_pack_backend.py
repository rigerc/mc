"""Unit tests for tools/pack_backend.py.

    python3 -B -I -m unittest discover -s tools/tests -v
"""
import sys
sys.dont_write_bytecode = True
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import pack_backend  # noqa: E402

PACKWIZ = """name = "Fixture"
version = "1.2.3"
pack-format = "packwiz:1.1.0"
[versions]
minecraft = "1.21.1"
neoforge = "21.1.268"
"""

RIVEN = {
    "format": 1,
    "$schema": "https://example.invalid/project.json",
    "name": "Riven Fixture",
    "id": "riven-fixture",
    "version": "0.1.0",
    "minecraft": "1.21.1",
    "loader": {"type": "neoforge", "version": "21.1.268"},
    "java": {"major": 21},
    "content": [],
}


def make_pack(parent, name, backend):
    pack = Path(parent) / name
    pack.mkdir(parents=True)
    if backend == "packwiz":
        (pack / "pack.toml").write_text(PACKWIZ, encoding="utf-8")
    elif backend == "riven":
        (pack / "riven.json").write_text(json.dumps(RIVEN), encoding="utf-8")
    return pack


class PackBackendTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_packwiz_dir(self):
        pack = make_pack(self.tmp, "alpha", "packwiz")
        meta = pack_backend.read_pack(pack)
        self.assertEqual(meta["backend"], "packwiz")
        self.assertEqual(meta["id"], "alpha")
        self.assertEqual(meta["name"], "Fixture")
        self.assertEqual(meta["version"], "1.2.3")
        self.assertEqual(meta["minecraft"], "1.21.1")
        self.assertEqual(meta["loader"], "neoforge")
        self.assertEqual(meta["loader_version"], "21.1.268")
        self.assertEqual(meta["config_root"], str(pack))
        self.assertEqual(meta["mods_dir"], str(pack / "mods"))

    def test_riven_dir(self):
        pack = make_pack(self.tmp, "beta", "riven")
        meta = pack_backend.read_pack(pack)
        self.assertEqual(meta["backend"], "riven")
        self.assertEqual(meta["name"], "Riven Fixture")
        self.assertEqual(meta["loader"], "neoforge")
        self.assertEqual(meta["loader_version"], "21.1.268")
        self.assertEqual(meta["config_root"], str(pack / "overrides" / "common"))
        self.assertEqual(meta["mods_dir"], str(pack / "local"))
        self.assertIn("dist/", meta["ignored"])

    def test_repo_root_single_pack(self):
        make_pack(self.tmp / "packs", "alpha", "packwiz")
        meta = pack_backend.read_pack(self.tmp)
        self.assertEqual(meta["id"], "alpha")

    def test_repo_root_requires_pack_when_several(self):
        (self.tmp / "packs").mkdir()
        make_pack(self.tmp / "packs", "alpha", "packwiz")
        make_pack(self.tmp / "packs", "beta", "riven")
        with self.assertRaises(pack_backend.PackError):
            pack_backend.read_pack(self.tmp)
        meta = pack_backend.read_pack(self.tmp, pack_id="beta")
        self.assertEqual(meta["backend"], "riven")

    def test_unknown_pack_id(self):
        (self.tmp / "packs").mkdir()
        make_pack(self.tmp / "packs", "alpha", "packwiz")
        with self.assertRaises(pack_backend.PackError):
            pack_backend.read_pack(self.tmp, pack_id="missing")

    def test_both_markers_is_an_error(self):
        pack = make_pack(self.tmp / "packs", "both", "packwiz")
        (pack / "riven.json").write_text(json.dumps(RIVEN), encoding="utf-8")
        with self.assertRaises(pack_backend.PackError):
            pack_backend.read_pack(pack)

    def test_no_marker_is_an_error(self):
        (self.tmp / "packs").mkdir()
        empty = self.tmp / "packs" / "empty"
        empty.mkdir()
        with self.assertRaises(pack_backend.PackError):
            pack_backend.read_pack(empty)

    def test_real_pack_b(self):
        pack_b = ROOT / "packs" / "pack-b"
        if not (pack_b / "pack.toml").is_file():
            self.skipTest("packs/pack-b is missing")
        meta = pack_backend.read_pack(pack_b)
        self.assertEqual(meta["backend"], "packwiz")
        self.assertEqual(meta["minecraft"], "1.21.1")

    def test_main_exit_codes(self):
        import contextlib
        import io
        pack = make_pack(self.tmp, "alpha", "packwiz")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = pack_backend.main([str(pack)])
        self.assertEqual(rc, 0)
        empty = self.tmp / "nothing"
        empty.mkdir()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(pack_backend.main([str(empty)]), 2)


if __name__ == "__main__":
    unittest.main()
