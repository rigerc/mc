"""Tests for the mcdev Riven verifier and its glob rules (no riven binary needed)."""
import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".agnostic-ai/skills/mcdev/scripts/verify_riven.py"

spec = importlib.util.spec_from_file_location("verify_riven", SCRIPT)
verify_riven = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify_riven)


def sha512(data: bytes) -> str:
    return hashlib.sha512(data).hexdigest()


def write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def run(pack: Path, install: Path, side: str, *args):
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), str(pack), str(install), side, *args],
        capture_output=True, text=True,
    )


class GlobTests(unittest.TestCase):
    def test_riven_glob_semantics(self):
        cases = [
            ("options.txt", "options.txt", True),
            ("options.txt", "config/options.txt", False),
            ("config/xaero/**", "config/xaero/minimap/a.txt", True),
            ("config/xaero/**", "config/xaero", True),
            ("config/xaero/**", "config/xaerominimap.txt", False),
            ("**/*.bak", "a.bak", True),
            ("**/*.bak", "config/deep/a.bak", True),
            ("*.bak", "config/a.bak", False),
            ("config/*-client.toml", "config/create-client.toml", True),
            ("config/*-client.toml", "config/sub/create-client.toml", False),
            ("kubejs/?.js", "kubejs/a.js", True),
            ("kubejs/?.js", "kubejs/ab.js", False),
        ]
        for pattern, path, want in cases:
            with self.subTest(pattern=pattern, path=path):
                self.assertIs(verify_riven.glob_matches(pattern, path), want)


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.pack, self.inst = base / "pack", base / "install"
        self.mod = b"mod-bytes"
        self.conf = b"config\n"
        write(self.inst / "mods/a.jar", self.mod)
        write(self.inst / "config/common.txt", self.conf)
        write(self.pack / "overrides/common/config/common.txt", self.conf)
        self.pack.mkdir(exist_ok=True)
        self.project = {
            "format": 1, "name": "t", "id": "t", "version": "1.0.0",
            "minecraft": "1.21.1", "loader": {"type": "neoforge", "version": "21.1.1"},
            "java": {"major": 21}, "groups": [], "files": {"preserve": [], "ignore": []},
            "content": [{
                "id": "a", "kind": "mod", "name": "A",
                "source": {"type": "modrinth", "project": "p", "version": "v"},
                "file": {"path": "mods/a.jar", "size": len(self.mod),
                         "hashes": {"sha512": sha512(self.mod)}},
                "side": "both", "update": "follow", "reason": "explicit",
            }],
        }
        self.save()

    def save(self):
        (self.pack / "riven.json").write_text(json.dumps(self.project), encoding="utf-8")

    def test_passes_for_a_matching_install(self):
        r = run(self.pack, self.inst, "client")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_hash_mismatch_fails(self):
        write(self.inst / "mods/a.jar", b"changed")
        r = run(self.pack, self.inst, "client")
        self.assertEqual(r.returncode, 1)
        self.assertIn("HASH        mods/a.jar", r.stdout)

    def test_preserve_glob_skips_the_hash(self):
        self.project["files"]["preserve"] = ["config/*.txt"]
        self.save()
        write(self.inst / "config/common.txt", b"player edit\n")
        r = run(self.pack, self.inst, "client")
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_ignore_glob_drops_an_override(self):
        self.project["files"]["ignore"] = ["config/**"]
        self.save()
        (self.inst / "config/common.txt").unlink()
        r = run(self.pack, self.inst, "client")
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_optional_group_is_off_by_default(self):
        self.project["groups"] = [{"id": "extra", "name": "Extra"}]
        self.project["content"][0]["group"] = "extra"
        self.save()
        (self.inst / "mods/a.jar").unlink()
        self.assertEqual(run(self.pack, self.inst, "client").returncode, 0)
        r = run(self.pack, self.inst, "client", "--groups", "extra")
        self.assertEqual(r.returncode, 1)
        self.assertIn("MISSING", r.stdout)

    def test_default_group_is_on(self):
        self.project["groups"] = [{"id": "extra", "name": "Extra", "default": True}]
        self.project["content"][0]["group"] = "extra"
        self.save()
        self.assertEqual(run(self.pack, self.inst, "client").returncode, 0)

    def test_other_side_files_are_wrong(self):
        self.project["content"][0]["side"] = "server"
        self.save()
        r = run(self.pack, self.inst, "client")
        self.assertEqual(r.returncode, 1)
        self.assertIn("WRONG SIDE  mods/a.jar", r.stdout)

    def test_disabled_entry_is_not_expected(self):
        self.project["content"][0]["disabled"] = True
        self.save()
        (self.inst / "mods/a.jar").unlink()
        self.assertEqual(run(self.pack, self.inst, "client").returncode, 0)

    def test_server_override_goes_to_the_server_side(self):
        write(self.pack / "overrides/server/config/server.txt", b"server\n")
        write(self.inst / "config/server.txt", b"server\n")
        self.assertEqual(run(self.pack, self.inst, "server").returncode, 0)
        r = run(self.pack, self.inst, "client")
        self.assertEqual(r.returncode, 1)
        self.assertIn("WRONG SIDE  config/server.txt", r.stdout)

    def test_disabled_suffix_counts_as_present(self):
        (self.inst / "mods/a.jar").rename(self.inst / "mods/a.jar.disabled")
        self.assertEqual(run(self.pack, self.inst, "client").returncode, 0)


if __name__ == "__main__":
    unittest.main()
