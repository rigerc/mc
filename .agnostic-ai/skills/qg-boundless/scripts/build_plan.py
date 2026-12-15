#!/usr/bin/env python3
"""Build a Boundless plan dir (a questpack root) from one compact JSON spec.

    build_plan.py SPEC.json PLAN_DIR [--status planned] [--force] [--manifest PATH]
    build_plan.py --example                      # print a small spec to start from

Writing ~150 quests as individual files by hand is slow and error-prone; the
spec keeps a whole book in one place and this script does the mechanical part:
numbered quest files (010-, 020-, ... in list order: quests without a
sub-category first, then per sub-category), zero-padded per-category
sub-category files (01-<category>_<sub>.json), boundless/pack.json, canonical
objective and reward JSON, and a "status" key on every file.

Spec (JSON):

    {
      "namespace": "mypack",                  # data/<ns>/quests
      "description": "Pack B quest book",     # boundless/pack.json
      "status": "planned",                    # default status (CLI --status overrides)
      "categories": [
        {"id": "create", "name": "/oCreate/x", "icon": "create:cogwheel", "order": 10,
         "auto_complete": false, "layout": "list",          # any other category key passes through
         "subs": [{"id": "power", "name": "Rotation", "icon": "create:water_wheel"}],
         "quests": [
           {"id": "cr_alloy", "name": "Andesite Alloy", "icon": "create:andesite_alloy",
            "sub": "power", "deps": [], "optional": false,
            "targets": [["collect", "create:andesite_alloy", 16],
                        ["collect", ["create:shaft", "create:cogwheel"], 8],   # list = acceptedItems
                        ["achieve", "create:andesite_alloy"],
                        {"kill": "minecraft:zombie", "count": 5}],             # dicts pass through
            "rewards": {"items": [["create:shaft", 16]], "xp": 150},          # + commands, lootTables ...
            "description": "..."}                                             # other quest keys pass through
         ]}
      ]
    }

Target kinds: collect, submit, kill (count), achieve, effect, observe, biome,
dimension, check (button text), xp (["xp", "points"|"levels", N]),
levelup_level (N), field (["field", answer, hint]).

Re-running overwrites the plan dir. A manifest (sha256 of every file written)
is kept outside the plan dir; if any plan file changed since the last build
(hand edits, in-game edits copied back, a status bump), the build refuses
until you fold the change into the spec or pass --force. The
manifest defaults to quests/.work/<id>/boundless/build_manifest.json.
"""
import argparse
import hashlib
import json
import shutil
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boundless_book as bb  # noqa: E402

COUNTED = ("collect", "submit", "kill")
SINGLE = ("achieve", "effect", "observe", "biome", "dimension")
QUEST_KEYS_HANDLED = {"id", "name", "icon", "sub", "deps", "targets", "rewards", "description",
                      "optional", "status"}

EXAMPLE = {
    "namespace": "mypack",
    "description": "My pack quest book",
    "status": "planned",
    "categories": [{
        "id": "start", "name": "Getting Started", "icon": "minecraft:compass", "order": 0,
        "auto_complete": True,
        "subs": [{"id": "basics", "name": "Basics", "icon": "minecraft:oak_log"}],
        "quests": [
            {"id": "start_welcome", "name": "Welcome", "icon": "minecraft:writable_book",
             "targets": [["check", "Let's go"]], "rewards": {"items": [["minecraft:bread", 16]], "xp": 50},
             "description": "Press /wClaim/x to collect rewards."},
            {"id": "start_logs", "name": "Timber!", "icon": "minecraft:oak_log", "sub": "basics",
             "deps": ["start_welcome"], "targets": [["collect", "#minecraft:logs", 32]],
             "rewards": {"items": [["minecraft:chest", 4]], "xp": 100},
             "description": "Collect logs of any kind."},
        ],
    }],
}


class SpecError(ValueError):
    pass


def target(t, where):
    """Spec target -> canonical Boundless completion target."""
    if isinstance(t, dict):
        return dict(t)
    if not isinstance(t, (list, tuple)) or not t:
        raise SpecError("%s: target %r must be a list like [\"collect\", id, count] or a dict" % (where, t))
    kind, args = t[0], list(t[1:])
    if kind in COUNTED:
        if not args:
            raise SpecError("%s: %s needs an id" % (where, kind))
        ids, count = args[0], (args[1] if len(args) > 1 else 1)
        key = "kill" if kind == "kill" else kind
        alt = "acceptedMobs" if kind == "kill" else "acceptedItems"
        if isinstance(ids, list):
            return {key: ids[0], alt: list(ids), "count": int(count)}
        return {key: ids, "count": int(count)}
    if kind in SINGLE or kind == "advancement":
        return {"achieve" if kind == "advancement" else kind: args[0]}
    if kind == "check":
        return {"check": args[0] if args else True}
    if kind == "xp":
        return {"xp": args[0], "count": int(args[1])}
    if kind == "levelup_level":
        return {"levelup_level": int(args[0])}
    if kind == "field":
        out = {"field": args[0]}
        if len(args) > 1:
            out["field_text"] = args[1]
        return out
    raise SpecError("%s: unknown target kind %r" % (where, kind))


def reward(r, where):
    if not r:
        return {}
    if not isinstance(r, dict):
        raise SpecError("%s: rewards must be an object" % where)
    out = {}
    items = []
    for it in r.get("items") or []:
        if isinstance(it, dict):
            items.append(dict(it))
        elif isinstance(it, (list, tuple)) and len(it) in (1, 2):
            items.append({"item": it[0], "count": int(it[1]) if len(it) > 1 else 1})
        else:
            raise SpecError("%s: reward item %r must be [id, count] or a dict" % (where, it))
    if items:
        out["items"] = items
    if r.get("xp"):
        out["exp"] = "points"
        out["count"] = int(r["xp"])
    elif r.get("levels"):
        out["exp"] = "levels"
        out["count"] = int(r["levels"])
    for k, v in r.items():
        if k not in ("items", "xp", "levels"):
            out[k] = v
    return out


def build(spec, status=None):
    """spec -> {relative path: JSON-able dict}. Raises SpecError on bad input."""
    ns = spec.get("namespace")
    if not ns:
        raise SpecError("spec needs a namespace")
    default_status = status or spec.get("status") or "planned"
    if default_status not in bb.STATUS_VALUES:
        raise SpecError("status %r is not one of %s" % (default_status, ", ".join(bb.STATUS_VALUES)))
    files = {"boundless/pack.json": {"pack": {"pack_format": 0, "description": spec.get("description", "")},
                                     "boundless": {"enabled": True}}}
    q_root = "data/%s/quests" % ns
    seen = set()
    for c in spec.get("categories") or []:
        cid = c.get("id")
        if not cid:
            raise SpecError("category without id")
        cat = {k: v for k, v in c.items() if k not in ("subs", "quests")}
        cat.setdefault("name", cid)
        cat.setdefault("layout", "list")
        cat.setdefault("status", default_status)
        files["%s/categories/%s.json" % (q_root, cid)] = cat
        subs = c.get("subs") or []
        sub_order = {None: -1}
        for i, s in enumerate(subs):
            sid = s.get("id")
            if not sid:
                raise SpecError("category %s: sub-category without id" % cid)
            sub_order[sid] = i
            sd = {"id": sid, "category": cid, "name": s.get("name", sid), "icon": s.get("icon", c.get("icon", "")),
                  "order": i, "default_open": s.get("default_open", True), "status": s.get("status", default_status)}
            files["%s/sub-category/%02d-%s_%s.json" % (q_root, i + 1, cid, sid)] = sd
        quests = list(c.get("quests") or [])
        for qd in quests:
            if qd.get("sub") not in sub_order:
                raise SpecError("quest %s: sub-category %r is not declared in category %s"
                                % (qd.get("id"), qd.get("sub"), cid))
        quests.sort(key=lambda qd: sub_order[qd.get("sub")])  # stable: spec order within a group
        for i, qd in enumerate(quests):
            qid = qd.get("id")
            if not qid:
                raise SpecError("category %s: quest without id" % cid)
            if qid in seen:
                raise SpecError("duplicate quest id %s" % qid)
            seen.add(qid)
            where = "quest %s" % qid
            d = {"id": qid, "name": qd.get("name", qid), "icon": qd.get("icon", "boundless:quest_book"),
                 "description": qd.get("description", ""), "category": cid}
            if qd.get("sub"):
                d["sub-category"] = qd["sub"]
            d["dependencies"] = list(qd.get("deps") or [])
            d["optional"] = bool(qd.get("optional", False))
            for k, v in qd.items():
                if k not in QUEST_KEYS_HANDLED:
                    d[k] = v
            d["completion"] = {"complete": [target(t, where) for t in qd.get("targets") or []]}
            d["reward"] = reward(qd.get("rewards"), where)
            d["status"] = qd.get("status", default_status)
            files["%s/%s/%03d-%s.json" % (q_root, cid, (i + 1) * 10, qid)] = d
    return files


def dump(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def default_manifest(plan_dir):
    plan_dir = Path(plan_dir).resolve()
    # quests/boundless/<id> -> quests/.work/<id>/boundless/build_manifest.json
    if plan_dir.parent.name == "boundless" and plan_dir.parent.parent.name == "quests":
        return plan_dir.parent.parent / ".work" / plan_dir.name / "boundless" / "build_manifest.json"
    return plan_dir.parent / (".%s.build_manifest.json" % plan_dir.name)


def changed_since_build(plan_dir, manifest):
    """Plan files that differ from what the last build wrote (or were added)."""
    plan_dir = Path(plan_dir)
    if not plan_dir.is_dir():
        return []
    try:
        recorded = json.loads(Path(manifest).read_text(encoding="utf-8")).get("files", {})
    except (OSError, ValueError):
        recorded = None
    current = {str(p.relative_to(plan_dir)): sha(p.read_text(encoding="utf-8"))
               for p in sorted(plan_dir.rglob("*.json"))}
    if recorded is None:
        return sorted(current) if current else []  # never built here: everything is foreign
    return sorted(rel for rel, h in current.items() if recorded.get(rel) != h)


def write(files, plan_dir, manifest, force=False):
    plan_dir = Path(plan_dir)
    changed = changed_since_build(plan_dir, manifest)
    if changed and not force:
        raise SpecError("%d plan file(s) changed since the last build (or the dir was not built by this "
                        "script), e.g. %s - fold the changes into the spec or pass --force"
                        % (len(changed), ", ".join(changed[:5])))
    if plan_dir.exists():
        shutil.rmtree(plan_dir)
    hashes = {}
    for rel, data in sorted(files.items()):
        p = plan_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        text = dump(data)
        p.write_text(text, encoding="utf-8")
        hashes[rel] = sha(text)
    manifest = Path(manifest)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(dump({"plan_dir": str(plan_dir.resolve()), "files": hashes}), encoding="utf-8")
    return hashes


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("spec", nargs="?", help="plan spec JSON")
    ap.add_argument("plan_dir", nargs="?", help="plan dir to (re)write, e.g. quests/boundless/<id>")
    ap.add_argument("--status", choices=bb.STATUS_VALUES, help="status for files without their own")
    ap.add_argument("--force", action="store_true", help="overwrite plan files changed since the last build")
    ap.add_argument("--manifest", help="build manifest path (default: quests/.work/<id>/boundless/build_manifest.json)")
    ap.add_argument("--example", action="store_true", help="print an example spec and exit")
    args = ap.parse_args(argv)
    if args.example:
        print(dump(EXAMPLE), end="")
        return 0
    if not args.spec or not args.plan_dir:
        ap.error("SPEC and PLAN_DIR are required")
    try:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
        files = build(spec, args.status)
        manifest = Path(args.manifest) if args.manifest else default_manifest(args.plan_dir)
        write(files, args.plan_dir, manifest, args.force)
    except (OSError, ValueError) as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
    n = {k: sum(1 for f in files if ("/%s/" % k) in f) for k in ("categories", "sub-category")}
    print("wrote %d categories, %d sub-categories, %d quests -> %s (manifest %s)" % (
        n["categories"], n["sub-category"], len(files) - 1 - n["categories"] - n["sub-category"],
        args.plan_dir, manifest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
