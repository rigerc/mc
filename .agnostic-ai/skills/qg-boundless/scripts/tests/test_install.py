import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
import tempfile
import unittest
from pathlib import Path

import _common  # noqa: F401  (puts scripts/ on sys.path)
import boundless_install as binst

META = '''name = "%s"
filename = "%s"
side = "both"

[download]
url = "https://cdn.modrinth.com/x/%s"
hash-format = "sha512"
hash = "00"

[update]
[update.modrinth]
mod-id = "%s"
version = "v1"
'''


def pack(d, metas):
    root = Path(d)
    (root / "pack.toml").write_text('name = "t"\n[versions]\nminecraft = "1.21.1"\nneoforge = "21.1.1"\n')
    (root / "mods").mkdir()
    for stem, (name, filename, pid) in metas.items():
        (root / "mods" / (stem + ".pw.toml")).write_text(META % (name, filename, filename, pid))
    return root


class Install(unittest.TestCase):
    def test_loader_of(self):
        self.assertEqual(binst.loader_of("boundless-1.21.1-neo-12.1.jar"), "neoforge")
        self.assertEqual(binst.loader_of("boundless-1.21.1-Fabric-11.1.jar"), "fabric")
        self.assertEqual(binst.loader_of("boundless-1.21.1-forge-3.jar"), "forge")

    def test_fabric_build_and_other_books(self):
        with tempfile.TemporaryDirectory() as d:
            root = pack(d, {"boundless-quests": ("Boundless: Quests", "boundless-1.21.1-Fabric-11.1.jar", binst.PROJECT_ID),
                            "questlog": ("Questlog", "questlog-neoforge-1.21.1-3.6.0.jar", "ufQYCY6N"),
                            "ftb-quests-forge": ("FTB Quests", "ftb-quests-neoforge-2101.1.0.jar", "x")})
            info = binst.scan(root)
            self.assertEqual(info["loader"], "fabric")
            self.assertEqual([l for l, _m in info["others"]], ["FTB Quests", "Questlog"])
            advice = binst.install_advice(info, online=False)
            self.assertIn("fabric build", advice[0])
            self.assertIn("--project-id %s --version-id" % binst.PROJECT_ID, advice[1])

    def test_neo_build_needs_no_advice(self):
        with tempfile.TemporaryDirectory() as d:
            root = pack(d, {"boundless-quests": ("Boundless: Quests", "boundless-1.21.1-neo-12.1.jar", binst.PROJECT_ID)})
            info = binst.scan(root)
            self.assertEqual(binst.install_advice(info, online=False), [])
            self.assertEqual(info["others"], [])

    def test_missing(self):
        with tempfile.TemporaryDirectory() as d:
            info = binst.scan(pack(d, {}))
            self.assertIn("not in the pack", binst.install_advice(info, online=False)[0])


class CommonConfig(unittest.TestCase):
    def run_check(self, text):
        import validate
        ne, nw = len(validate.errors), len(validate.warnings)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "boundless-common.toml"
            p.write_text(text)
            validate.check_common_config(p)
        return validate.errors[ne:] + validate.warnings[nw:]

    def test_good_and_bad_keys(self):
        text = " ".join(self.run_check(
            'disabledQuestPacks = []\n[UI]\nenableBuiltinQuestPack = false\n'
            'questTextScale = 1\nspawnWithQuestBook = true\n'
            '[Gameplay]\ndisableQuestBook = "no"\n[Stuff]\nx = 1\n'))
        self.assertIn("spawnWithQuestBook belongs in [Gameplay]", text)
        self.assertIn("disableQuestBook should be bool", text)
        self.assertIn("unknown section [Stuff]", text)
        self.assertNotIn("enableBuiltinQuestPack", text)
        self.assertNotIn("questTextScale", text)
