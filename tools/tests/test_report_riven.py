"""A Riven source reads quests/KubeJS from overrides/common (mc-mh6.16)."""
import sys
sys.dont_write_bytecode = True
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".agnostic-ai/skills/mcdev/scripts"))
import pack_report_builder as prb  # noqa: E402


class RivenConfigRoot(unittest.TestCase):
    def test_config_root(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            (root / "riven.json").write_text(json.dumps({"name": "x", "minecraft": "1.21.1", "content": []}))
            (root / "overrides/common/kubejs/assets").mkdir(parents=True)
            data = prb.detect_source(root)
            self.assertEqual(data["kind"], "riven")
            self.assertEqual(prb.config_root(data), data["root"] / "overrides" / "common")
            layers, _ = prb.find_asset_layers(data)
            self.assertIn(data["root"] / "overrides/common/kubejs/assets", layers)

    def test_non_riven_keeps_root(self):
        data = {"kind": "packwiz", "root": Path("/p")}
        self.assertEqual(prb.config_root(data), Path("/p"))


if __name__ == "__main__":
    unittest.main()
