"""The jar scanner still works as the fallback source: legacy shape, `partial`."""
import json
import subprocess
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
import tempfile
import unittest
import zipfile
from pathlib import Path

from _common import SCRIPTS


class JarSource(unittest.TestCase):
    def test_offline_graph_from_a_tiny_jar(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "mods").mkdir()
            with zipfile.ZipFile(root / "mods" / "demo.jar", "w") as zf:
                zf.writestr("META-INF/neoforge.mods.toml",
                            '[[mods]]\nmodId="demo"\nversion="1.0"\ndisplayName="Demo"\n')
                zf.writestr("assets/demo/lang/en_us.json", json.dumps({"item.demo.gear": "Gear", "item.demo.plate": "Plate"}))
                zf.writestr("data/demo/recipe/plate.json", json.dumps({
                    "type": "minecraft:crafting_shapeless",
                    "ingredients": [{"item": "demo:gear"}],
                    "result": {"id": "demo:plate", "count": 2}}))
            out = root / "g.json"
            proc = subprocess.run([sys.executable, "-I", str(SCRIPTS / "pack_graph.py"), str(root), "-o", str(out),
                                   "--no-context", "--offline"], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            g = json.loads(out.read_text())
            self.assertEqual((g["source"], g["partial"]), ("jar", True))
            self.assertEqual(g["items"]["demo"], ["demo:gear", "demo:plate"])
            self.assertEqual(g["tiers"], {"demo:gear": 0, "demo:plate": 1})
            self.assertEqual(g["edges"], {"demo:plate": ["demo:gear"]})
            self.assertEqual(g["recipes"][0]["ingredients"], [{"kind": "item", "value": "demo:gear"}])
            for absent in ("fluids", "machines", "world_sources", "categories"):
                self.assertNotIn(absent, g)


if __name__ == "__main__":
    unittest.main()
