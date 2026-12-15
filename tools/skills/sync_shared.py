#!/usr/bin/env python3
"""Keep the files shared by the qg-questlog and qg-boundless skills identical.

Each skill must work on its own, so each carries its own copy of the shared
graph code. qg-questlog holds the master copy; this script copies it into
qg-boundless, or with --check only reports drift (exit 1).

    python3 -B -I tools/skills/sync_shared.py           # copy qg-questlog -> qg-boundless
    python3 -B -I tools/skills/sync_shared.py --check   # fail if any copy differs
    python3 -B -I tools/skills/sync_shared.py --from qg-boundless   # the edit was made there
"""
import argparse
import filecmp
import shutil
import sys
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[2] / ".agnostic-ai" / "skills"
PAIR = ("qg-questlog", "qg-boundless")
SHARED = [
    "scripts/discover_common.py",
    "scripts/graph_metrics.py",
    "scripts/graph_model.py",
    "scripts/jar_source.py",
    "scripts/jei_source.py",
    "scripts/pack_graph_common.py",
    "scripts/packwiz_resolve.py",
    "scripts/riven_resolve.py",
    "scripts/palette.py",
    "scripts/zz_recipe_dump.js",
    "scripts/tests/fixtures/jei_export_min/",
]


def files(root, rel):
    """Shared files under root for one SHARED entry, as paths relative to root."""
    path = root / rel
    if rel.endswith("/"):
        return sorted(p.relative_to(root) for p in path.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    return [Path(rel)]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="only report differences; exit 1 if any")
    ap.add_argument("--from", dest="src", choices=PAIR, default=PAIR[0], help="master copy (default qg-questlog)")
    args = ap.parse_args()
    src = SKILLS / args.src
    dst = SKILLS / (PAIR[1] if args.src == PAIR[0] else PAIR[0])

    drift = []
    for rel in SHARED:
        wanted = files(src, rel)
        for f in wanted:
            a, b = src / f, dst / f
            if not a.is_file():
                sys.exit(f"missing in {src.name}: {f}")
            if not b.is_file() or not filecmp.cmp(a, b, shallow=False):
                drift.append(f)
                if not args.check:
                    b.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(a, b)
        if rel.endswith("/"):  # files only the copy has
            extra = set(files(dst, rel)) - set(wanted)
            for f in sorted(extra):
                drift.append(f)
                if not args.check:
                    (dst / f).unlink()

    if not drift:
        print(f"shared files identical ({src.name} = {dst.name})")
        return 0
    verb = "differs" if args.check else "copied"
    for f in drift:
        print(f"{verb}: {f}")
    if args.check:
        print(f"{len(drift)} shared file(s) differ; run tools/skills/sync_shared.py", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
