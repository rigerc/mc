"""render_book --summary / --diff text output."""
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
import json
import tempfile
import unittest
from pathlib import Path

from _common import SCRIPTS  # noqa: F401

import boundless_book as bb  # noqa: E402
import build_plan as bp  # noqa: E402
import render_book as rb  # noqa: E402


def book_from(spec):
    d = tempfile.TemporaryDirectory()
    bp.write(bp.build(spec), Path(d.name) / "plan", Path(d.name) / "m.json")
    return bb.load_book(Path(d.name) / "plan", include_disabled=True), d


class Summary(unittest.TestCase):
    def test_lines_keep_ids_with_style_letters(self):
        spec = json.loads(json.dumps(bp.EXAMPLE))
        spec["categories"][0]["quests"][1]["targets"] = [["collect", "#c:ingots/iron", 16]]
        book, tmp = book_from(spec)
        self.addCleanup(tmp.cleanup)
        text = rb.summary_markdown(book)
        self.assertIn("#c:ingots/iron", text)  # '/i' is a style code but must survive in IDs
        self.assertIn("`start_logs` Timber!", text)
        self.assertIn("<- start_welcome", text)
        self.assertIn("auto-claim", text)

    def test_long_alternatives_trimmed(self):
        t = {"kind": "item", "ids": ["a:%d" % i for i in range(9)], "count": 1}
        self.assertTrue(rb._target_text(t, {}).endswith("or 5 more"))


class Diff(unittest.TestCase):
    def test_reports_gating_and_reward_changes(self):
        old_spec = json.loads(json.dumps(bp.EXAMPLE))
        new_spec = json.loads(json.dumps(bp.EXAMPLE))
        logs = new_spec["categories"][0]["quests"][1]
        logs["deps"] = []
        logs["rewards"]["xp"] = 500
        new_spec["categories"][0]["quests"].append({"id": "start_new", "name": "New"})
        old, t1 = book_from(old_spec)
        new, t2 = book_from(new_spec)
        self.addCleanup(t1.cleanup)
        self.addCleanup(t2.cleanup)
        text = rb.diff_markdown(old, new)
        self.assertIn("1 added, 0 removed, 1 changed (1 with gating changes", text)
        self.assertIn("dependencies: start_welcome -> none", text)
        self.assertIn("500 XP", text)
        self.assertIn("`start_new`", text)


if __name__ == "__main__":
    unittest.main()
