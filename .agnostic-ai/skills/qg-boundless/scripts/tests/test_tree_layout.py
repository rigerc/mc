import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
import json
import tempfile
import unittest
from pathlib import Path

from _common import write_json
import boundless_book as bb
import tree_layout


def book_dir(d, quests, subs=()):
    qp = Path(d)
    write_json(qp / "boundless" / "pack.json", {"pack": {"pack_format": 0}, "boundless": {"enabled": True}})
    q = qp / "data" / "t" / "quests"
    write_json(q / "categories" / "c.json", {"id": "c", "name": "C", "layout": "list"})
    for i, (sid, name) in enumerate(subs):
        write_json(q / "sub-category" / ("%02d-c_%s.json" % (i + 1, sid)), {"id": sid, "category": "c", "name": name, "order": i})
    for i, (qid, deps, sub) in enumerate(quests):
        d = {"id": qid, "category": "c", "dependencies": deps,
             "completion": {"complete": [{"collect": "minecraft:dirt", "count": 1}]}}
        if sub:
            d["sub-category"] = sub
        write_json(q / "c" / ("%03d-%s.json" % ((i + 1) * 10, qid)), d)
    return qp


class TreeLayout(unittest.TestCase):
    def test_spine_bands_labels_origin(self):
        with tempfile.TemporaryDirectory() as d:
            qp = book_dir(d, [("a", [], "one"), ("b", ["a"], "one"), ("c", ["a"], "one"), ("d", ["b"], "two")],
                          subs=[("one", "/oFirst/x"), ("two", "Second")])
            tree_layout.apply(qp)
            book = bb.load_book(qp, include_disabled=True)
        pos = {q: (r["tree_x"], r["tree_y"]) for q, r in book.quests.items()}
        self.assertEqual(pos["a"], (0, 0))
        self.assertEqual(pos["b"], (64, 0))          # spine stays on its parent's row
        self.assertEqual(pos["c"], (64, 48))         # sibling branches to the next free row
        self.assertEqual(pos["d"][0], 128)           # right of its parent
        self.assertGreater(pos["d"][1], pos["c"][1])  # second band below the first
        cat = book.categories["c"]["data"]
        self.assertEqual(cat["layout"], "tree")
        self.assertEqual([s["value"] for s in cat["stickers"]], ["First", "Second"])
        self.assertEqual([q for q, r in book.quests.items() if r["data"].get("tree_origin")], ["a"])

    def test_full_column_spills_and_pushes_dependents(self):
        quests = [("hub", [], None)] + [("k%d" % i, ["hub"], None) for i in range(6)] + [("leaf", ["k5"], None)]
        with tempfile.TemporaryDirectory() as d:
            qp = book_dir(d, quests)
            tree_layout.apply(qp, max_rows=4)
            book = bb.load_book(qp, include_disabled=True)
        xs = {q: r["tree_x"] for q, r in book.quests.items()}
        self.assertEqual(sorted(xs["k%d" % i] for i in range(6)), [64] * 4 + [128] * 2)
        self.assertGreater(xs["leaf"], xs["k5"])
        cells = [(r["tree_x"], r["tree_y"]) for r in book.quests.values()]
        self.assertEqual(len(cells), len(set(cells)))

    def test_keep_and_dry_run(self):
        with tempfile.TemporaryDirectory() as d:
            qp = book_dir(d, [("a", [], None), ("b", ["a"], None)])
            f = next((qp / "data" / "t" / "quests" / "c").glob("*-a.json"))
            data = json.loads(f.read_text())
            data.update(tree_x=500, tree_y=500)
            f.write_text(json.dumps(data))
            before = f.read_text()
            tree_layout.apply(qp, dry_run=True)
            self.assertEqual(f.read_text(), before)
            tree_layout.apply(qp, keep=True)
            book = bb.load_book(qp, include_disabled=True)
        self.assertEqual((book.quests["a"]["tree_x"], book.quests["a"]["tree_y"]), (500, 500))
        self.assertNotEqual(book.quests["b"]["tree_x"], -1)
