#!/usr/bin/env python3
"""Compact, read-only discovery for Boundless: Quests authoring.

    discover.py status <pack-or-instance> [--category NAME]
    discover.py mods <quest_graph.json> [modid] [--filter TEXT]
    discover.py find <quest_graph.json> <words...> [--mod NS]
    discover.py item <quest_graph.json> <item_id>
    discover.py items <quest_graph.json> <namespace> [--filter RE] [--all]
    discover.py docs <quest_graph.json> <namespace> [--grep RE] [--page NAME]
    discover.py ids <quest_graph.json> advancements|entities|effects|biomes|dimensions|loot_tables [--ns NS]
    discover.py adv <quest_graph.json> [namespace] [--filter RE] [--all]

Run `status` first: it reports the pack, the existing book and plan, whether
the graph can be reused, and the scan command if it cannot. The other commands
answer questions from the graph without loading it into context.
"""

import argparse
import json
import re
import shlex
import statistics
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import jei_source as jei  # noqa: E402
import pack_graph as pg  # noqa: E402
import packwiz_resolve as pwz  # noqa: E402
import riven_resolve as rvn  # noqa: E402
import boundless_book as bb  # noqa: E402
import boundless_install as binst  # noqa: E402
from validate import is_junk  # noqa: E402
from discover_common import (  # noqa: E402,F401  (shared with the other quest skill)
    short,
    more,
    load_graph,
    locate,
    graph_state,
    locate_riven,
    pack_line,
    stage_section,
    stage_outdated,
    mtime,
    cmd_mods,
    cmd_find,
    _ingredient_has,
    _ingredient_label,
    cmd_item,
)


# ---------------------------------------------------------------- status

def summarize_book(label, target, only_category):
    book = bb.load_book(target, include_disabled=True)
    print("\n%s: %s" % (label, target))
    for p in book.packs:
        print("  questpack %s%s | %s" % (p["name"], "" if p["enabled"] else " (DISABLED)",
                                        p["description"] or "no boundless/pack.json description"))
    print("  %d quests, %d categories, %d sub-categories%s" % (
        len(book.quests), len(book.categories), len(book.subcategories),
        ", %d UNPARSEABLE" % len(book.broken) if book.broken else ""))
    for f, message in book.broken[:5]:
        print("  ! %s: %s" % (f, message))
    for kind, key, _a, _b in book.duplicates[:5]:
        print("  ! duplicate %s id %s" % (kind, key))
    grouped = {cid: [] for cid in book.categories}
    for rec in book.quest_list():
        grouped.setdefault(rec["category"], []).append(rec)
    for cid, members in sorted(grouped.items(), key=lambda kv: (
            bb.as_int((book.categories.get(kv[0]) or {}).get("data", {}).get("order"), 0), kv[0])):
        if only_category and only_category != cid:
            continue
        cat = book.categories.get(cid)
        lengths, status = [], Counter()
        kinds = {"objectives": Counter(), "rewards": Counter()}
        for rec in members:
            lengths.append(len(str(rec["data"].get("description") or "")))
            if rec["data"].get("status"):
                status[str(rec["data"]["status"])] += 1
            for t in rec["targets"]:
                kinds["objectives"][t["kind"]] += 1
            rw = rec["rewards"]
            for key in ("items", "commands", "functions", "loot_tables", "advancements", "toasts"):
                if rw[key]:
                    kinds["rewards"][key] += len(rw[key])
            if bb.has_exp(rw):
                kinds["rewards"]["exp:" + rw["exp_type"]] += 1
        facts = ["%d quests" % len(members)]
        if cat is None:
            facts.append("NO CATEGORY FILE")
        else:
            d = cat["data"]
            facts.append("order %s" % d.get("order", 0))
            facts.append(str(d.get("layout") or "list"))
            if d.get("dependency"):
                facts.append("locked until %s" % d["dependency"])
        subs = sorted({r["subcategory"] for r in members if r["subcategory"]})
        if subs:
            facts.append("sub-categories " + ", ".join(subs))
        if lengths:
            facts.append("median description %d chars" % statistics.median(lengths))
        if status:
            facts.append("status " + " ".join("%s=%d" % kv for kv in sorted(status.items())))
        print("  %s: %s" % (cid, ", ".join(facts)))
        for field, counter in kinds.items():
            if counter:
                print("    %s: %s" % (field, ", ".join("%s x%d" % kv for kv in counter.most_common(6))))
        if only_category:
            for rec in members:
                print("    %s | %s | %s | %s | deps %s" % (
                    rec["source"].rsplit("/", 1)[-1], rec["id"], short(rec["name"], 40),
                    rec["data"].get("status", "-"), ",".join(rec["deps"]) or "-"))


def boundless_config(root):
    # a Riven pack keeps its config in overrides/common (or overrides/client|server)
    cands = [root / "config" / "boundless-common.toml"] + [
        d / "config" / "boundless-common.toml" for d in rvn.game_dirs(root)]
    common = next((c for c in cands if c.is_file()), None)
    if common is None:
        return "no config/boundless-common.toml in the pack (defaults: built-in vanilla questpack ON)"
    text = common.read_text(encoding="utf-8", errors="replace")
    import re
    m = re.search(r"enableBuiltinQuestPack\s*=\s*(true|false)", text)
    on = not (m and m.group(1) == "false")
    where = "config/boundless-common.toml" if common == cands[0] else str(
        common.relative_to(root).as_posix())
    return "%s: built-in vanilla questpack %s" % (where, "ON" if on else "off")


def cmd_status(args):
    root, pack_root, mods_dir, repo = locate(args.target)
    riven_root = None if pack_root else locate_riven(root)
    pack_id = root.name
    work = repo / "quests" / ".work" / pack_id if repo else None
    if args.graph:
        graph_path = Path(args.graph)
    elif work:
        graph_path = work / "boundless" / "quest_graph.json"
    elif pack_root:
        graph_path = pwz.default_stage_dir(pack_root) / "quest_graph.json"
    elif riven_root:
        graph_path = rvn.default_stage_dir(riven_root, "both") / "quest_graph.json"
    else:
        graph_path = pg._default_out(root)
    plan = Path(args.plan) if args.plan else (repo / "quests" / "boundless" / pack_id if repo else None)

    print(pack_line(root, pack_root, riven_root, mods_dir))

    kube = [root / "kubejs", mods_dir.parent / "kubejs"]
    if (pack_root or riven_root) and work:
        kube.append(work / "stage" / "instance" / "kubejs")
    kube = list(dict.fromkeys(kube))
    export_dir = Path(args.jei_export) if args.jei_export else (work / "jei_export" if work else graph_path.parent / "jei_export")
    staged_mods = work / "stage" / "instance" / "mods" if work else None
    jei_state = jei.freshness(export_dir, staged_mods if staged_mods and staged_mods.is_dir() else mods_dir)
    # the staged jars only stand for the pack if the stage was built from the current
    # metafiles; otherwise FRESH/STALE compares the export with an outdated mod set
    stage_note = stage_outdated(work, pack_root, riven_root)
    if stage_note and jei_state["state"] in ("FRESH", "STALE"):
        jei_state["state"] = "UNKNOWN"
        jei_state["reason"] = stage_note + "; rescan (pack_graph.py restages) or run export-recipes --check"
    state, reasons, graph = graph_state(graph_path, pack_root, mods_dir, kube, export_dir, riven_root)
    print("graph: %s | %s%s" % (state.upper(), graph_path,
                              " (%s)" % "; ".join(reasons) if reasons else ""))
    counts = jei_state.get("counts") or {}
    print("jei export: %s | %s%s%s" % (
        jei_state["state"], export_dir,
        " | %s recipes, %s items, %s fluids" % (counts.get("recipes", "?"), counts.get("items", "?"), counts.get("fluids", "?"))
        if counts else "",
        " (%s)" % jei_state["reason"] if jei_state.get("reason") else ""))
    if jei_state["state"] != "FRESH":
        print("  export it (game must be able to start): mcdev export-recipes --pack %s" % pack_id)
    if graph:
        src = graph.get("source") or "jar"
        if src == "jei":
            note = " (JEI export: recipes as the game shows them)"
        elif graph.get("partial"):
            note = " - PARTIAL: jar scan only (no dynamic or KubeJS recipes)"
        else:
            note = " - PARTIAL: old-format jar graph, rescan"
        print("  graph source: %s%s" % (src, note))
        jar_only = graph.get("jar_only_items") or []
        if jar_only:
            spaces = sorted({i.split(":", 1)[0] for i in jar_only})
            print("  jar_only: %d items from %d mods the JEI export predates (IDs real, recipes/tiers unknown): %s"
                  % (len(jar_only), len(spaces), ", ".join(spaces[:12]) + (" ..." if len(spaces) > 12 else "")))
        b = graph.get("boundless")
        if b is None:
            print("  boundless section: MISSING (graph built by another scanner) - rescan")
        else:
            print("  boundless mod: %s" % ((b.get("version") or "found") if b.get("jar")
                                          else "NOT FOUND (%s add boundless-quests)" % ("riven" if riven_root else "packwiz modrinth")))
        unresolved = stage_section(graph).get("unresolved") or []
        if unresolved:
            print("  PARTIAL: not downloaded: %s" % ", ".join(u.get("filename") or u.get("id") or "?" for u in unresolved[:8]))
        if not (graph.get("inputs") or {}).get("vanilla_items"):
            print("  vanilla item IDs: cannot be fully verified (no vanilla lang file scanned)")

    scripts = [p for k in kube for p in (k / "server_scripts").rglob("*.js")]
    dumps = [p for k in kube for p in (k / "dumps").glob("recipes_*.json")]
    from_jei = bool(graph) and graph.get("source") == "jei"
    if scripts and from_jei:
        print("kubejs: %d server scripts; the JEI export already reflects their recipe changes" % len(scripts))
    elif scripts and not dumps:
        print("kubejs: %d server scripts, NO recipe dump: script recipe changes are invisible "
              "(export from JEI: mcdev export-recipes --pack %s)" % (len(scripts), pack_id))
    elif scripts and mtime(scripts) > mtime(dumps):
        print("kubejs: scripts are newer than the recipe dump, which may be out of date")

    print(boundless_config(root))
    if pack_root or riven_root:
        info = binst.scan(pack_root or riven_root)
        mc = (pwz.load_pack(pack_root) if pack_root else rvn.load_pack(riven_root)).get("minecraft") or "1.21.1"
        for line in binst.install_advice(info, mc, online=not args.offline):
            print("BOUNDLESS: " + line)
        for label, meta in info["others"]:
            print("WARNING: %s is installed alongside Boundless (%s) - two quest books in one pack; "
                  "remove it unless both are meant to ship" % (label, meta))
    for label, where in (("live questpacks", root), ("plan", plan)):
        found = bb.find_questpacks(where)[1] if where and where.exists() else "none"
        if found != "none":
            summarize_book(label, where, args.category)
        else:
            print("\n%s: none" % label)

    if state != "fresh":
        cmd = ["python3", str(HERE / "pack_graph.py"), str(root), "-o", str(graph_path)]
        if (pack_root or riven_root) and work:
            cmd += ["--stage", str(work / "stage")]
        used = (graph or {}).get("inputs", {}).get("dump_dir")
        found = used or (str(dumps[0].parent) if dumps else None)
        if found:
            cmd += ["--dump", found]
        vanilla = (graph or {}).get("inputs", {}).get("vanilla_dir")
        if vanilla:
            cmd += ["--vanilla-dir", vanilla]
        side = stage_section(graph).get("side")
        if side and side != "both":
            cmd += ["--side", side]
        if jei.read_meta(export_dir) is not None:
            cmd += ["--jei-export", str(export_dir)]
        if reasons == ["staged jars changed"]:
            cmd.append("--reuse-stage")
        print("\nnext, scan: %s" % " ".join(shlex.quote(c) for c in cmd))
    else:
        print("\nnext: reuse this graph, no scan needed")


# ---------------------------------------------------------------- graph queries

DECOR_RE = re.compile(
    r"(^|_)(cut|polished|layered|small|chiseled|mossy|cracked|smooth|stripped)_"
    r"|_(slab|stairs|wall|pillar|window|window_pane|pane|fence|fence_gate|door|trapdoor|button|"
    r"pressure_plate|carpet|banner|bricks?|tiles?|shingles?|sign|hanging_sign|log|wood|planks|leaves|sapling)$"
    r"|^(waxed|potted)_|spawn_egg$")


def cmd_items(args):
    """A mod's items, tier-sorted, without decorative variants (unless --all)."""
    graph = load_graph(args.graph)
    names = graph.get("display_names") or {}
    tiers = graph.get("progression_tier") or graph.get("tiers") or {}
    hidden = set(graph.get("hidden_items") or [])
    jar_only = set(graph.get("jar_only_items") or [])
    from graph_model import colour_defaults
    ids = (graph.get("items") or {}).get(args.namespace) or []
    if not ids:
        print("no items for namespace %r (see: discover.py mods %s)" % (args.namespace, args.graph))
        return
    keep = colour_defaults(i for v in (graph.get("items") or {}).values() for i in v)
    flt = re.compile(args.filter) if args.filter else None
    rows, skipped = [], 0
    for iid in ids:
        path = iid.split(":", 1)[-1]
        if flt and not flt.search(path):
            continue
        if not args.all and (iid in hidden or DECOR_RE.search(path) or is_junk(iid, keep)):
            skipped += 1
            continue
        t = tiers.get(iid)
        rows.append((t if isinstance(t, int) and t >= 0 else 999, iid))
    rows.sort()
    print("%s: %d item(s)%s | tier: id (name)%s" % (
        args.namespace, len(rows), " (%d decorative/hidden/junk skipped, --all shows them)" % skipped if skipped else "",
        " | jar_only = not in the JEI export" if jar_only & set(ids) else ""))
    line = []
    for t, iid in rows:
        nm = names.get(iid, "")
        tag = " [jar_only]" if iid in jar_only else ""
        line.append("%s: %s%s%s" % ("?" if t == 999 else t, iid.split(":", 1)[1], " (%s)" % nm if nm and args.names else "", tag))
    print("\n".join(line) if args.names else " | ".join(line))


def cmd_ids(args):
    """Registry IDs objectives can name (achieve, kill, effect, biome, dimension, loot tables)."""
    graph = load_graph(args.graph)
    reg = ((graph.get("boundless") or {}).get("registries") or {}).get(args.kind)
    if reg is None:
        print("graph has no boundless.registries.%s - rescan with pack_graph.py" % args.kind)
        return
    out = [r for r in reg if (not args.ns or r.split(":", 1)[0] == args.ns)]
    if args.kind == "advancements" and not args.recipes:
        out = [r for r in out if not r.split(":", 1)[1].startswith("recipes/")]
    if args.filter:
        flt = re.compile(args.filter)
        out = [r for r in out if flt.search(r)]
    if not args.ns:
        by_ns = Counter(r.split(":", 1)[0] for r in out)
        print("%d %s in %d namespaces (pass --ns NS to list):" % (len(out), args.kind, len(by_ns)))
        print(", ".join("%s %d" % (ns, n) for ns, n in by_ns.most_common()))
        return
    print("%d %s in %s%s:" % (len(out), args.kind, args.ns,
                               "" if args.kind != "advancements" or args.recipes else " (recipe unlocks hidden, --recipes shows them)"))
    print("\n".join(out[: args.limit]))
    more(len(out), args.limit)


def _adv_tiers(rec, graph):
    """Tiers of the items an advancement's criteria name (item tags expanded)."""
    tiers = graph.get("progression_tier") or graph.get("tiers") or {}
    tags = graph.get("tags") or {}
    out = []
    for i in rec.get("items") or ():
        ids = tags.get("item:" + i[1:], ()) if i.startswith("#") else (i,)
        found = [tiers[x] for x in ids if x in tiers]
        if found:
            out.append(min(found))  # a tag is met by its easiest member
    return out


def _adv_line(aid, rec, graph):
    bits = [rec.get("title") or aid.split(":", 1)[1]]
    flags = [f for f in (rec.get("frame"), "hidden" if rec.get("hidden") else "",
                         "no display" if rec.get("display") is False else "") if f]
    if flags:
        bits[0] += " [%s]" % ", ".join(flags)
    bits.append(aid)
    ts, via_icon = _adv_tiers(rec, graph), False
    if not ts and rec.get("icon"):
        # custom triggers (Create's *_builtin) name no items: the icon is the step's item
        ts, via_icon = _adv_tiers({"items": [rec["icon"]]}, graph), True
    if ts:
        bits.append("tier %s%s" % (ts[0] if min(ts) == max(ts) else "%d-%d" % (min(ts), max(ts)),
                                    " (icon %s)" % rec["icon"].split(":", 1)[1] if via_icon else ""))
    if rec.get("triggers"):
        bits.append(",".join(rec["triggers"]))
    if rec.get("items"):
        bits.append(" ".join(i.split(":", 1)[1] if i.startswith(aid.split(":", 1)[0] + ":") else i
                             for i in rec["items"][:4]) + (" +%d" % (len(rec["items"]) - 4) if len(rec["items"]) > 4 else ""))
    return " | ".join(bits)


def cmd_adv(args):
    """A mod's advancement tree: its intended order, with the tier of each step's items."""
    graph = load_graph(args.graph)
    tree = (graph.get("boundless") or {}).get("advancement_tree")
    if tree is None:
        print("graph has no boundless.advancement_tree - rescan with pack_graph.py")
        return
    if not args.namespace:
        by_ns = Counter(a.split(":", 1)[0] for a, r in tree.items() if r.get("display") is not False)
        print("%d displayed advancements in %d namespaces (pass a namespace for its tree):"
              % (sum(by_ns.values()), len(by_ns)))
        print(", ".join("%s %d" % kv for kv in by_ns.most_common()))
        return
    ns = args.namespace
    mine = {a: r for a, r in tree.items() if a.split(":", 1)[0] == ns}
    if not mine:
        print("no advancements in namespace %s" % ns)
        return
    children = {}
    for a, r in mine.items():
        children.setdefault(r.get("parent"), []).append(a)
    for kids in children.values():
        kids.sort()
    roots = sorted(a for a, r in mine.items() if r.get("parent") not in mine)
    flt = re.compile(args.filter, re.I) if args.filter else None
    lines, seen, shown = [], set(), {}

    def has_shown(a):
        """Shown unless display-less (and --all is off) with no shown descendant."""
        if a not in shown:
            shown[a] = False  # cycle guard (invalid data, but never loop)
            shown[a] = (args.all or mine[a].get("display") is not False
                        or any(has_shown(c) for c in children.get(a, ())))
        return shown[a]

    def walk(a, depth, chained=False):
        if a in seen:
            return
        seen.add(a)
        r = mine[a]
        if has_shown(a) and (not flt or flt.search(a) or flt.search(r.get("title") or "")):
            lines.append("  " * depth + ("> " if chained else "") + _adv_line(a, r, graph))
        kids = [c for c in children.get(a, ()) if has_shown(c)]
        for c in kids:
            # an only child continues its parent's chain at the same indent
            walk(c, depth if len(kids) == 1 else depth + 1, len(kids) == 1)

    print("%d advancements in %s | title [frame] | id | item tier | triggers | items" % (len(mine), ns))
    print("indent = child of the line above; '> ' = the only next step after the line above")
    for root in roots:
        parent = mine[root].get("parent")
        if parent and has_shown(root):
            pt = (tree.get(parent) or {}).get("title")
            lines.append("(under %s%s)" % (parent, " %r" % pt if pt else ""))
        walk(root, 0)
    print("\n".join(lines[: args.limit]))
    more(len(lines), args.limit)


GUIDE_DIRS = ("patchouli_books/","modonomicon/", "/book/", "oracle_index/books/")
GUIDE_EXT = (".json", ".md", ".mdx", ".txt")
_OTHER_LOCALE = re.compile(r"/(?!en_us/)[a-z]{2,3}_[a-z]{2,3}/")


def _archives(mods_dir, ns, deep=False):
    """(label, ZipFile) for every jar in mods_dir, plus nested jarjar jars whose
    name mentions the namespace (all nested jars with deep=True)."""
    import io
    import zipfile
    variants = {ns.lower(), ns.lower().replace("_", "-"), ns.lower().replace("-", "_")}
    for jar in sorted(Path(mods_dir).glob("*.jar")):
        try:
            zf = zipfile.ZipFile(jar)
        except (OSError, zipfile.BadZipFile):
            continue
        yield jar.name, zf
        for n in zf.namelist():
            if n.startswith("META-INF/jarjar/") and n.endswith(".jar") and (
                    deep or any(v in n.rsplit("/", 1)[-1].lower() for v in variants)):
                try:
                    yield "%s!%s" % (jar.name, n.rsplit("/", 1)[-1]), zipfile.ZipFile(io.BytesIO(zf.read(n)))
                except (OSError, zipfile.BadZipFile, KeyError):
                    continue


def collect_docs(mods_dir, ns, deep=False):
    """{ponder: {scene: [header, text...]}, tooltips: {item: [lines]}, guides: [(path, text)]}."""
    ponder, tooltips, guides = {}, {}, []
    lang_path = "assets/%s/lang/en_us.json" % ns
    for label, zf in _archives(mods_dir, ns, deep):
        names = zf.namelist()
        if lang_path in names:
            try:
                lang = json.loads(zf.read(lang_path))
            except ValueError:
                lang = {}
            for k, v in lang.items() if isinstance(lang, dict) else ():
                if not isinstance(v, str):
                    continue
                if k.startswith(ns + ".ponder.") and not k.startswith(ns + ".ponder.tag."):
                    scene, _, part = k[len(ns) + 8:].rpartition(".")
                    if part == "header" or part.startswith("text_"):
                        ponder.setdefault(scene, []).append((0 if part == "header" else int(part[5:] or 0), v))
                elif "tooltip" in k or k.endswith((".desc", ".description")):
                    bits = k.split(".")
                    if len(bits) >= 3 and bits[0] in ("item", "block") and bits[1] == ns:
                        key = bits[2]
                    elif len(bits) >= 3 and bits[0] == "tooltip" and bits[1] == ns:
                        key = bits[2]
                    else:
                        continue
                    tooltips.setdefault(key, []).append(v)
        for n in names:
            if (n.endswith(GUIDE_EXT) and any(g in n for g in GUIDE_DIRS)
                    and ("/%s/" % ns in n or n.startswith(("assets/%s/" % ns, "data/%s/" % ns)))
                    and not _OTHER_LOCALE.search(n) and "/translated/" not in n):
                try:
                    guides.append((n, zf.read(n).decode("utf-8", "replace")))
                except KeyError:
                    pass
    ponder = {k: [t for _i, t in sorted(v)] for k, v in ponder.items()}
    return {"ponder": ponder, "tooltips": tooltips, "guides": guides}


def _guide_text(path, raw):
    """Readable text of a guide page: markdown as-is, JSON pages' text fields joined."""
    if path.endswith(".json"):
        try:
            data = json.loads(raw)
        except ValueError:
            return ""
        out = []

        def walk(x):
            if isinstance(x, dict):
                for k, v in x.items():
                    if k in ("name", "title", "text", "description", "subtitle") and isinstance(v, str):
                        out.append(v)
                    else:
                        walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)
        walk(data)
        return "\n".join(out)
    return raw


def _front_matter(text):
    """(title, body) for markdown with a '---' front-matter block; ('', text) otherwise."""
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            head, body = text[3:end], text[end + 4:]
            m = re.search(r"(?m)^title:\s*(.+)$", head)
            return (m.group(1).strip().strip('"') if m else ""), body
    return "", text


def cmd_docs(args):
    """What a mod says about itself: Ponder scenes, tooltips, guidebook pages."""
    graph = load_graph(args.graph)
    mods_dir = Path(args.mods) if args.mods else Path(stage_section(graph).get("instance", "")) / "mods"
    if not mods_dir.is_dir():
        print("no mods dir (graph has no staged instance): pass --mods DIR")
        return
    d = collect_docs(mods_dir, args.namespace, args.deep)
    flt = re.compile(args.grep, re.I) if args.grep else None
    if args.page:
        hits = [(p, t) for p, t in d["guides"] if args.page.lower() in p.lower()]
        for p, t in hits[: args.limit]:
            print("== %s\n%s\n" % (p, _guide_text(p, t).strip()))
        if not hits:
            print("no guide page matching %r" % args.page)
        return
    print("%s: %d ponder scene(s), %d item(s) with tooltips, %d guide file(s) | %s" % (
        args.namespace, len(d["ponder"]), len(d["tooltips"]), len(d["guides"]), mods_dir))
    if not any(d.values()):
        print("nothing found; nested jars are searched by name, try --deep")
        return
    if d["ponder"]:
        print("\n## Ponder (hold W over the item in game)")
        for scene, texts in sorted(d["ponder"].items()):
            body = " ".join(texts)
            if flt and not flt.search(scene + " " + body):
                continue
            print("- %s: %s" % (scene, body if (flt or args.full) else short(body, 160)))
    if d["tooltips"]:
        print("\n## Tooltips")
        for item, lines in sorted(d["tooltips"].items()):
            body = " ".join(lines)
            if flt and not flt.search(item + " " + body):
                continue
            print("- %s: %s" % (item, body if (flt or args.full) else short(body, 160)))
    if d["guides"]:
        print("\n## Guide pages (read one: --page NAME)")
        shown = 0
        for p, raw in d["guides"]:
            text = _guide_text(p, raw)
            if flt and not flt.search(p + " " + text):
                continue
            shown += 1
            if shown > args.limit:
                continue
            title, body = _front_matter(text)
            first = next((ln.strip() for ln in body.splitlines() if ln.strip() and not ln.lstrip().startswith(("#", "{", "<", "!"))), "")
            print("- %s: %s%s" % (p.split("/", 2)[-1], (title + " - ") if title else "", short(first, 110)))
        more(shown, args.limit)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("status", help="pack, questpacks, plan and graph state")
    p.add_argument("target", help="pack or instance directory")
    p.add_argument("--graph", help="graph path, if not the default")
    p.add_argument("--plan", help="plan dir, if not quests/boundless/<id>")
    p.add_argument("--offline", action="store_true", help="do not ask Modrinth for the newest NeoForge Boundless build")
    p.add_argument("--category", help="also list this category's quests")
    p.add_argument("--jei-export", help="JEI export dir, if not quests/.work/<id>/jei_export")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("mods", help="one line per mod, or one mod in full")
    p.add_argument("graph")
    p.add_argument("modid", nargs="?")
    p.add_argument("--filter", help="match id, name or description")
    p.add_argument("--all", action="store_true", help="include mods without items")
    p.add_argument("--limit", type=int, default=40)
    p.set_defaults(func=cmd_mods)

    p = sub.add_parser("find", help="search items by ID or display name")
    p.add_argument("graph")
    p.add_argument("words", nargs="+")
    p.add_argument("--mod", help="restrict to one namespace")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_find)

    p = sub.add_parser("item", help="tier, recipes, uses and loot for one item")
    p.add_argument("graph")
    p.add_argument("item_id")
    p.add_argument("--limit", type=int, default=8)
    p.set_defaults(func=cmd_item)

    p = sub.add_parser("items", help="a mod's items, tier-sorted, decorative variants hidden")
    p.add_argument("graph")
    p.add_argument("namespace")
    p.add_argument("--filter", help="regex on the item path")
    p.add_argument("--all", action="store_true", help="include decorative, hidden and junk items")
    p.add_argument("--names", action="store_true", help="one per line with display names")
    p.set_defaults(func=cmd_items)

    p = sub.add_parser("docs", help="Ponder scenes, tooltips and guidebook pages a mod ships")
    p.add_argument("graph")
    p.add_argument("namespace")
    p.add_argument("--grep", help="regex filter; matching entries print in full")
    p.add_argument("--page", help="print guide pages whose path contains this")
    p.add_argument("--full", action="store_true", help="do not shorten entries")
    p.add_argument("--deep", action="store_true", help="open every nested jar, not only those named after the namespace")
    p.add_argument("--mods", help="mods dir, if not the graph's staged instance")
    p.add_argument("--limit", type=int, default=40)
    p.set_defaults(func=cmd_docs)

    p = sub.add_parser("ids", help="advancement / entity / effect / biome / dimension / loot table IDs")
    p.add_argument("graph")
    p.add_argument("kind", choices=("advancements", "entities", "effects", "biomes", "dimensions", "loot_tables"))
    p.add_argument("--ns", help="namespace to list (without it: counts per namespace)")
    p.add_argument("--filter", help="regex on the full ID")
    p.add_argument("--recipes", action="store_true", help="advancements: include recipes/ unlock entries")
    p.add_argument("--limit", type=int, default=200)
    p.set_defaults(func=cmd_ids)

    p = sub.add_parser("adv", help="a mod's advancement tree (intended order) with item tiers")
    p.add_argument("graph")
    p.add_argument("namespace", nargs="?", help="without it: displayed advancements per namespace")
    p.add_argument("--filter", help="regex on the ID or title (tree indentation kept)")
    p.add_argument("--all", action="store_true", help="include advancements without display (technical)")
    p.add_argument("--limit", type=int, default=150)
    p.set_defaults(func=cmd_adv)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
