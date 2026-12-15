#!/usr/bin/env python3
"""Lay out Boundless categories as quest trees.

    tree_layout.py PLAN_DIR [--category ID ...] [--dx 64] [--dy 48]
                   [--no-labels] [--keep] [--dry-run]

Sets `"layout": "tree"` on each chosen category (default: all) and gives every
quest in it `tree_x`/`tree_y`, editing the files in place. How the 12.1 tree
view works (read from `QuestTreeWidget`): a quest node is 32 px, centred on
(tree_x, tree_y); connectors are drawn from `dependencies`; the view opens
centred on the category's `tree_origin` quest; sub-categories are not shown.

Layout:
* Progression runs left to right: a quest sits one column right of every
  quest it depends on inside the same category. A band's column holds at
  most `--max-rows` quests (default 4); further siblings spill into the next
  column, and their dependents move right with them.
* Each sub-category becomes a horizontal band, in sub-category file order
  (quests without one first), stacked top to bottom, so the groups the list
  showed stay visible. With labels on (default), the category gets a text
  sticker naming each band; `--no-labels` leaves `stickers` alone.
* Inside a band a quest takes the row of the quest it depends on when that
  row is free, so spines are straight lines; branches go to the nearest free
  row.
* The first entry quest (no dependency in the category) is the `tree_origin`.

`--keep` leaves quests that already have both coordinates where they are and
places only the rest (in free cells). The sub-category files are kept: the
All tab still lists quests, and switching a category back to `"layout":
"list"` restores the grouped list.
"""
import argparse
import json
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boundless_book as bb  # noqa: E402

LABEL_GAP = 24   # extra space between bands, room for the band label
LABEL_RISE = 30  # label baseline above the band's first row centre


def _depths(quests, ids):
    """Longest dependency chain inside the category for each quest."""
    memo, active = {}, set()

    def depth(qid):
        if qid in memo:
            return memo[qid]
        if qid in active:  # cycle: validate.py reports it; break it here
            return 0
        active.add(qid)
        deps = [d for d in quests[qid]["deps"] if d in ids]
        memo[qid] = 1 + max((depth(d) for d in deps), default=-1)
        active.discard(qid)
        return memo[qid]

    for qid in ids:
        depth(qid)
    return memo


def layout_category(book, cid, dx=64, dy=48, keep=False, max_rows=4):
    """{quest_id: (x, y)}, [(label, x, y)], origin id for one category."""
    recs = sorted((r for r in book.quests.values() if r["category"] == cid), key=lambda r: r["sort_key"])
    if not recs:
        return {}, [], None
    quests = {r["id"]: r for r in recs}
    ids = set(quests)
    depth = _depths(quests, ids)
    subs = sorted((s for s in book.subcategories.values() if s["category"] in (cid, "")),
                  key=lambda s: s["sort_key"])
    band_order = [""] + [s["id"] for s in subs]
    names = {s["id"]: bb.strip_format(str(s["data"].get("name") or s["id"])) for s in subs}
    bands = {}
    for r in recs:
        sub = r["subcategory"] if r["subcategory"] in band_order else ""
        bands.setdefault(sub, []).append(r)

    pos, labels = {}, []
    cols = {}  # quest id -> placed column (after overflow), across bands
    fixed = {}
    if keep:
        fixed = {r["id"]: (r["tree_x"], r["tree_y"]) for r in recs if r["tree_x"] != -1 and r["tree_y"] != -1}
    taken = set(fixed.values())
    pos.update(fixed)
    top = 0
    for sub in band_order:
        members = bands.get(sub)
        if not members:
            continue
        rows = {}  # quest id -> row inside the band
        used = set()  # (column, row)
        for r in sorted(members, key=lambda r: (depth[r["id"]], r["sort_key"])):
            if r["id"] in fixed:
                continue
            # right of every placed parent; a full column spills siblings to the next one
            col = 1 + max((cols[d] for d in r["deps"] if d in cols), default=-1)
            while sum(1 for c, _r in used if c == col) >= max_rows:
                col += 1
            parents = [rows[d] for d in r["deps"] if d in rows]
            want = min(parents) if parents else 0
            row = next(c for c in sorted(range(0, want + len(members) + 1), key=lambda c: (abs(c - want), c))
                       if (col, c) not in used and (col * dx, top + c * dy) not in taken)
            cols[r["id"]] = col
            used.add((col, row))
            rows[r["id"]] = row
            pos[r["id"]] = (col * dx, top + row * dy)
        for r in members:
            if r["id"] in fixed:
                cols[r["id"]] = fixed[r["id"]][0] // dx
        placed = [pos[r["id"]] for r in members]
        if sub:
            left = min(x for x, _ in placed)
            labels.append((names.get(sub, sub), left - 16, min(y for _, y in placed) - LABEL_RISE))
        top = max(y for _, y in placed) + dy + LABEL_GAP
    entries = [r for r in recs if not any(d in ids for d in r["deps"])]
    origin = (entries or recs)[0]["id"]
    return pos, labels, origin


def _dump(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def apply(plan_dir, categories=None, dx=64, dy=48, labels=True, keep=False, dry_run=False, max_rows=4):
    book = bb.load_book(Path(plan_dir), include_disabled=True)
    chosen = categories or sorted(book.categories, key=lambda c: (
        bb.as_int(book.categories[c]["data"].get("order"), 0), c))
    report = []
    writes = {}
    for cid in chosen:
        if cid not in book.categories:
            raise SystemExit("no category %r in %s" % (cid, plan_dir))
        pos, lab, origin = layout_category(book, cid, dx, dy, keep, max_rows)
        cat = book.categories[cid]
        cdata = dict(cat["data"])
        cdata["layout"] = "tree"
        if labels:
            cdata["stickers"] = [{"type": "text", "value": t, "x": x, "y": y, "scale": 1.0} for t, x, y in lab]
        writes[cat["file"]] = cdata
        for qid, (x, y) in pos.items():
            rec = book.quests[qid]
            d = dict(rec["data"])
            d["tree_x"], d["tree_y"] = x, y
            if qid == origin:
                d["tree_origin"] = True
            else:
                d.pop("tree_origin", None)
            writes[rec["file"]] = d
        if pos:
            xs, ys = [p[0] for p in pos.values()], [p[1] for p in pos.values()]
            report.append("%-10s %3d quests | %d columns, %d px wide x %d px tall | %d band labels | origin %s"
                          % (cid, len(pos), max(xs) // dx + 1, max(xs) - min(xs) + 32,
                             max(ys) - min(ys) + 32, len(lab) if labels else 0, origin))
    if not dry_run:
        for f, data in writes.items():
            text = _dump(data)
            if Path(f).read_text(encoding="utf-8") != text:
                Path(f).write_text(text, encoding="utf-8")
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("plan_dir")
    ap.add_argument("--category", action="append", help="category id (repeat); default: every category")
    ap.add_argument("--dx", type=int, default=64, help="column spacing in px (node is 32)")
    ap.add_argument("--dy", type=int, default=48, help="row spacing in px")
    ap.add_argument("--max-rows", type=int, default=4,
                    help="rows per column inside one band before siblings spill right")
    ap.add_argument("--no-labels", action="store_true", help="do not write sub-category label stickers")
    ap.add_argument("--keep", action="store_true", help="keep quests that already have tree_x/tree_y")
    ap.add_argument("--dry-run", action="store_true", help="report the layout, write nothing")
    a = ap.parse_args(argv)
    for line in apply(a.plan_dir, a.category, a.dx, a.dy, not a.no_labels, a.keep, a.dry_run, a.max_rows):
        print(line)
    if a.dry_run:
        print("(dry run: nothing written)")


if __name__ == "__main__":
    main()
