#!/usr/bin/env python3
"""Quest graph builder for Boundless: Quests authoring: items, recipes, tags, loot,
recipe graph, tiers and reward palettes - one JSON, zero dependencies.

Pipeline: source -> model -> graph.
  jei_source.py  loads a JEI export made in game (`mcdev
                 export-recipes`): real registry, every recipe JEI shows incl.
                 KubeJS/dynamic ones, loot, JER world sources. Preferred.
  jar_source.py  the offline jar scanner (also vendored mckg-build code). Always
                 runs for mod metadata, the Boundless registry IDs, the mod context
                 sidecar and tag fallback; supplies recipes/items/loot only with
                 --offline or when no export exists, and then marks the graph
                 `partial: true`.
  graph_model.py the source-neutral Model and everything computed on it
                 (edges, tiers, palettes, mod stats, category table).
This file is the CLI and orchestrator. See graph_model.py for the node-id and
recipe-record conventions and the output schema notes in the skill docs.

Usage:
    python3 pack_graph.py <mods-folder-or-instance-dir-or-packwiz-pack> [-o out.json]
                          [--jei-export DIR | --offline]
                          [--dump <kubejs/dumps>] [--vanilla-dir <mcmeta-data>]
                          [--no-loot]

JEI export selection: --jei-export DIR, else `<graph out dir>/jei_export` (or,
for a graph in `.../boundless/`, the pack's `.work/<pack>/jei_export`) when it
exists, else the jar scan. --offline forces the jar scan. The export is
compared with the current mods (`jar_signature`); a STALE export is still used,
with a loud warning - rerun `mcdev export-recipes --pack <id>`.

The target may be a `mods/` directory, an instance root containing one, or a
packwiz pack (a directory with `pack.toml`): the pack is staged into an
instance first by packwiz_resolve.py (Java + the packwiz CLI required) and the
graph is written to the stage dir, never into the pack.
`--dump` points at a KubeJS recipe dump (jar source only) and is authoritative
over JAR recipes. Vanilla data is NOT downloaded in jar mode - pass
--vanilla-dir (an unpacked mcmeta data directory) to include vanilla tags,
recipes and loot; a JEI export already has them.

The output's `boundless` section records the Boundless: Quests jar and
version (or `{"jar": null}` plus a loud warning when the mod is not in the
pack) and the entity / effect / biome / dimension / advancement / loot-table
IDs found in the mod jars (and the vanilla client jar), which the validator
uses to check `kill`, `effect`, `biome`, `dimension`, `achieve` targets and
loot-table rewards, plus `advancement_tree`: every advancement outside
`recipes/` with its parent, title, icon, frame, triggers and the items its
criteria name (`discover.py adv` prints one mod's tree with item tiers).

The modules other than this file are shared verbatim with the qg-questlog skill
(graph_model, graph_metrics, jar_source, jei_source, packwiz_resolve, palette);
only this file, discover.py, validate.py and render_book.py are Boundless's.
Re-copy them from qg-questlog when that skill's graph builder changes.

Known limits (reported in the output, never approximated):
  - jar source: KubeJS scripts and dynamic recipes are invisible (`partial`).
  - JEI source: only what JEI displays; a slot's alternatives are capped
    (graph_model.ANY_OF_CAP) and info texts are not exported yet.
"""

import argparse
import json
import re
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import graph_model as gm  # noqa: E402
import jar_source as js  # noqa: E402
import jei_source as jei  # noqa: E402
from pack_graph_common import (  # noqa: E402,F401  (shared with the other quest skill)
    _is_junk_mod,
    _is_library_like,
    classify_mod_context_scope,
    render_mod_context,
    annotate_packwiz,
    annotate_riven,
    _default_context_out,
    _default_out,
)

# Names other scripts import from here (discover.py); the jar scanner owns them.
jar_signature = js.jar_signature
dump_signature = js.dump_signature
_vanilla_lang_items = js._vanilla_lang_items
build_palettes = gm.build_palettes
build_graph = gm.build_graph
MAX_TIER = gm.MAX_TIER


ADV_ITEM_KEYS = ("items", "item", "blocks", "block")
ADV_MAX_ITEMS = 16


def _adv_text(value):
    """(text, lang key) of an advancement title/description text component."""
    if isinstance(value, str):
        return value, None
    if isinstance(value, list):
        parts = [_adv_text(v) for v in value]
        return "".join(t for t, _k in parts if t), next((k for _t, k in parts if k), None)
    if isinstance(value, dict):
        if isinstance(value.get("translate"), str):
            fb = value.get("fallback")
            return (fb if isinstance(fb, str) else ""), value["translate"]
        if isinstance(value.get("text"), str):
            return value["text"], None
    return "", None


def _adv_items(node, out, depth=0):
    """Item / block / tag IDs named anywhere in a criterion's conditions."""
    if depth > 8 or len(out) >= ADV_MAX_ITEMS:
        return
    if isinstance(node, list):
        for v in node:
            _adv_items(v, out, depth + 1)
        return
    if not isinstance(node, dict):
        return
    for key, v in node.items():
        if key in ADV_ITEM_KEYS:
            vals = v if isinstance(v, list) else [v]
            for s in vals:
                if isinstance(s, str) and ":" in s and len(out) < ADV_MAX_ITEMS:
                    out.add(s)
                elif isinstance(s, (dict, list)):
                    _adv_items(s, out, depth + 1)
        elif key == "tag" and isinstance(v, str) and ":" in v and len(out) < ADV_MAX_ITEMS:
            out.add("#" + v.lstrip("#"))
        elif isinstance(v, (dict, list)):
            _adv_items(v, out, depth + 1)


def advancement_record(data):
    """Tree facts of one advancement JSON: parent, display (title, description,
    icon, frame, hidden), criterion triggers and the items they name. Titles that
    are lang keys are kept in `title_key` until resolve_advancement_text().
    Advancements without `display` never show in the advancement screen
    (`display: false`). None when the JSON is not an object."""
    if not isinstance(data, dict):
        return None
    rec = {}
    if isinstance(data.get("parent"), str) and data["parent"]:
        rec["parent"] = data["parent"]
    disp = data.get("display")
    if isinstance(disp, dict):
        for field in ("title", "description"):
            text, key = _adv_text(disp.get(field))
            if text:
                rec[field] = text
            if key:
                rec[field + "_key"] = key
        icon = disp.get("icon")
        if isinstance(icon, dict):
            icon = icon.get("id") or icon.get("item")
        if isinstance(icon, str) and icon:
            rec["icon"] = icon
        if disp.get("frame") in ("goal", "challenge"):
            rec["frame"] = disp["frame"]
        if disp.get("hidden") is True:
            rec["hidden"] = True
    else:
        rec["display"] = False
    triggers, items = set(), set()
    crit = data.get("criteria")
    for c in (crit.values() if isinstance(crit, dict) else ()):
        if isinstance(c, dict):
            if isinstance(c.get("trigger"), str):
                t = c["trigger"]
                triggers.add(t[len("minecraft:"):] if t.startswith("minecraft:") else t)
            _adv_items(c.get("conditions"), items)
    if triggers:
        rec["triggers"] = sorted(triggers)
    if items:
        rec["items"] = sorted(items)
    return rec


def resolve_advancement_text(records, lang):
    """Replace `title_key`/`description_key` with the en_us text (or the component's
    fallback, else the key itself) in every record."""
    for rec in records.values():
        for field in ("title", "description"):
            key = rec.pop(field + "_key", None)
            if key:
                rec[field] = lang.get(key) or rec.get(field) or key


def _registry_ids_from_jar(zf, out, adv=None):
    """Collect non-item registry IDs a Boundless objective can name.

    entity / effect / biome IDs come from en_us lang keys (`entity.<ns>.<id>`,
    `effect.<ns>.<id>`, `biome.<ns>.<id>`); biomes also from
    `data/<ns>/worldgen/biome/`, dimensions from `data/<ns>/dimension/`,
    advancements from `data/<ns>/advancement(s)/`, loot tables from
    `data/<ns>/loot_table(s)/`.

    With `adv` ({"records": {}, "lang": {}}), also parses every advancement
    outside `recipes/` into adv["records"] (advancement_record; the first jar to
    define an ID wins, so call mods before vanilla) and keeps the en_us lang
    entries whose key mentions an advancement in adv["lang"].
    """
    try:
        names = zf.namelist()
    except Exception:
        return
    for n in names:
        if n.startswith("assets/") and "/lang/" in n and n.rsplit("/", 1)[-1].startswith("en_us") and n.endswith(".json"):
            try:
                lang = json.loads(zf.read(n))
            except Exception:
                continue
            _registry_ids_from_lang(lang, out)
            if adv is not None and isinstance(lang, dict):
                for k, v in lang.items():
                    if isinstance(v, str) and "advancement" in k.lower():
                        adv["lang"].setdefault(k, v)
            continue
        if not (n.startswith("data/") and n.endswith(".json")):
            continue
        parts = n.split("/")
        if len(parts) < 4:
            continue
        ns, kind, rest = parts[1], parts[2], "/".join(parts[3:])[: -len(".json")]
        if kind in ("advancement", "advancements"):
            aid = "%s:%s" % (ns, rest)
            out["advancements"].add(aid)
            if adv is not None and not rest.startswith("recipes/") and aid not in adv["records"]:
                try:
                    rec = advancement_record(json.loads(zf.read(n)))
                except Exception:
                    rec = None
                if rec is not None:
                    adv["records"][aid] = rec
        elif kind == "dimension":
            out["dimensions"].add("%s:%s" % (ns, rest))
        elif kind == "worldgen" and len(parts) >= 5 and parts[3] == "biome":
            out["biomes"].add("%s:%s" % (ns, "/".join(parts[4:])[: -len(".json")]))
        elif kind in ("loot_table", "loot_tables"):
            out["loot_tables"].add("%s:%s" % (ns, rest))


def _registry_ids_from_lang(lang, out):
    for key in lang if isinstance(lang, dict) else ():
        bits = key.split(".")
        if len(bits) != 3:
            continue
        kind, ns, path = bits
        if kind == "entity":
            out["entities"].add("%s:%s" % (ns, path))
        elif kind == "effect":
            out["effects"].add("%s:%s" % (ns, path))
        elif kind == "biome":
            out["biomes"].add("%s:%s" % (ns, path))


def jar_only_items(jars, covered_namespaces):
    """namespace -> {item id: display name} for namespaces the JEI export does not
    cover at all (mods added after the export). Items are top-level item models
    (`assets/<ns>/models/item/<id>.json`) plus `item.<ns>.<id>` lang keys; block
    lang keys count only when the block has an item model."""
    lang = js._lang_items(jars)
    out = {}
    for _label, zf in jars:
        try:
            names = zf.namelist()
        except Exception:
            continue
        models = {}
        for n in names:
            parts = n.split("/")
            if (len(parts) == 5 and parts[0] == "assets" and parts[2] == "models" and parts[3] == "item"
                    and n.endswith(".json")):
                models.setdefault(parts[1], set()).add(parts[4][: -len(".json")])
        for ns, ids in models.items():
            if ns in covered_namespaces or ns in ("minecraft", "c", "neoforge"):
                continue
            bucket = out.setdefault(ns, {})
            for i in ids:
                full = "%s:%s" % (ns, i)
                bucket[full] = lang.get(ns, {}).get(full, "")
    return {ns: v for ns, v in out.items() if v}


def add_jar_only_items(model, jars):
    """Merge jar_only_items into a JEI model; records them in graph['jar_only_items']."""
    covered = {ns for ns, ids in (model.items or {}).items() if ids}
    added = jar_only_items(jars, covered)
    if not added:
        return {}
    flat = []
    for ns, ids in added.items():
        model.items[ns] = sorted(set(model.items.get(ns) or []) | set(ids))
        for i, name in ids.items():
            if name and i not in model.display_names:
                model.display_names[i] = name
        flat.extend(ids)
    model.extra["jar_only_items"] = sorted(flat)
    return added


def extract_boundless_info(mods_dir, mods_meta=None, vanilla_dir=None, vanilla_jar=None) -> dict:
    """Boundless: Quests presence + the registry IDs its objectives use.

    Returns {"jar": None, ...} when no Boundless jar is in the pack, else
      {jar, version, builtin_quests (IDs of the mod's own vanilla questpack),
       levelup_loaded, vanilla_registries, registries, advancement_tree}
    where `registries` maps entities/effects/biomes/dimensions/advancements/
    loot_tables to sorted ID lists (mod jars, plus vanilla when --vanilla-dir
    holds the vanilla lang file and data). `vanilla_registries` says whether
    `minecraft:` IDs are covered. `advancement_tree` maps every advancement
    outside `recipes/` to its advancement_record() (parent, title, description,
    icon, frame, hidden, display, triggers, items): each mod's intended order.
    """
    reg = {k: set() for k in ("entities", "effects", "biomes", "dimensions", "advancements", "loot_tables")}
    adv = {"records": {}, "lang": {}}
    jar_path, version, builtin = None, "", []
    mod_ids = set()
    for m in mods_meta or []:
        if isinstance(m, dict) and m.get("id"):
            mod_ids.add(str(m["id"]))
            if m.get("id") == "boundless":
                version = m.get("version") or ""
                if m.get("jar"):
                    jar_path = Path(mods_dir) / str(m["jar"])
    for label, zf in js._collect_jars(Path(mods_dir)):
        try:
            _registry_ids_from_jar(zf, reg, adv)
            if jar_path is None or not jar_path.is_file():
                names = zf.namelist()
                if any(n.startswith("net/revilodev/boundless/") for n in names[:4000]):
                    jar_path = Path(mods_dir) / label
            if jar_path is not None and label == jar_path.name:
                for n in zf.namelist():
                    if not (n.startswith("data/boundless/quests/") and n.endswith(".json")):
                        continue
                    if "/categories/" in n or "/sub-category/" in n:
                        continue
                    try:
                        q = json.loads(zf.read(n))
                    except Exception:
                        continue
                    if isinstance(q, dict):
                        qid = q.get("id") or n.rsplit("/", 1)[-1][: -len(".json")]
                        builtin.append(str(qid))
        finally:
            try:
                zf.close()
            except Exception:
                pass
    vanilla = False
    if vanilla_jar and Path(vanilla_jar).is_file():
        # the vanilla client jar carries en_us.json and the data/ registries
        try:
            with zipfile.ZipFile(vanilla_jar) as vzf:
                before = sum(len(v) for v in reg.values())
                _registry_ids_from_jar(vzf, reg, adv)
                vanilla = sum(len(v) for v in reg.values()) > before
        except (OSError, zipfile.BadZipFile):
            pass
    if vanilla_dir and not vanilla:
        vd = Path(vanilla_dir)
        lang = vd / "assets" / "minecraft" / "lang" / "en_us.json"
        if lang.is_file():
            try:
                vlang = json.loads(lang.read_text(encoding="utf-8"))
                _registry_ids_from_lang(vlang, reg)
                vanilla = True
                for k, v in (vlang.items() if isinstance(vlang, dict) else ()):
                    if isinstance(v, str) and "advancement" in k.lower():
                        adv["lang"].setdefault(k, v)
            except Exception:
                pass
        data = vd / "data" / "minecraft"
        for kind, key in (("advancement", "advancements"), ("dimension", "dimensions"),
                          ("worldgen/biome", "biomes"), ("loot_table", "loot_tables")):
            base = data / kind
            if base.is_dir():
                for f in base.rglob("*.json"):
                    rid = "minecraft:" + f.relative_to(base).with_suffix("").as_posix()
                    reg[key].add(rid)
                    if (key == "advancements" and not rid.startswith("minecraft:recipes/")
                            and rid not in adv["records"]):
                        try:
                            rec = advancement_record(json.loads(f.read_text(encoding="utf-8")))
                        except Exception:
                            rec = None
                        if rec is not None:
                            adv["records"][rid] = rec
    # dimensions every game has (they are hardcoded, not data files)
    reg["dimensions"].update({"minecraft:overworld", "minecraft:the_nether", "minecraft:the_end"})
    if jar_path is not None and jar_path.is_file() and not version:
        mv = re.search(r"-(\d[\w.-]*)\.jar$", jar_path.name)
        version = mv.group(1) if mv else ""
    resolve_advancement_text(adv["records"], adv["lang"])
    return {
        "jar": jar_path.name if jar_path is not None and jar_path.is_file() else None,
        "version": version,
        "builtin_quests": sorted(set(builtin)),
        "levelup_loaded": "levelup" in mod_ids,
        "vanilla_registries": vanilla,
        "registries": {k: sorted(v) for k, v in reg.items()},
        "advancement_tree": {k: adv["records"][k] for k in sorted(adv["records"])},
    }


def _default_jei_export(graph_out: Path) -> Path:
    """The JEI export for a graph: next to it, or (graph in `.work/<pack>/boundless/`)
    in the pack's work dir where `mcdev export-recipes` puts it."""
    here = graph_out.parent / "jei_export"
    up = graph_out.parent.parent / "jei_export"
    if graph_out.parent.name == "boundless" and (jei.read_meta(up) is not None or jei.read_meta(here) is None):
        return up
    return here


def main():
    ap = argparse.ArgumentParser(description="Scan a modpack for Boundless: Quests authoring data")
    ap.add_argument("target", help="mods folder or instance directory")
    ap.add_argument(
        "-o",
        "--out",
        default=None,
        help="output JSON path (default: <target>/quest_graph.json, or the "
        "mods folder's parent when the target is a mods/ directory)",
    )
    ap.add_argument(
        "--dump", default=None, help="KubeJS dumps/ directory (authoritative recipes)"
    )
    ap.add_argument(
        "--vanilla-dir", default=None, help="unpacked vanilla mcmeta data dir"
    )
    ap.add_argument("--no-loot", action="store_true", help="skip loot table extraction (jar source)")
    ap.add_argument(
        "--vanilla-jar", default=None,
        help="jar source: vanilla client jar as the lowest data layer (default: the pack's "
        "minecraft version in ~/.local/share/PrismLauncher/libraries; skipped when missing)",
    )
    ap.add_argument(
        "--neoforge-jar", default=None,
        help="jar source: NeoForge universal jar as a base layer (default: the pack's neoforge "
        "version in the Prism libraries; skipped when missing)",
    )
    ap.add_argument(
        "--datapack-dir", action="append", default=[], metavar="DIR",
        help="jar source: extra folder of datapacks (or one datapack) to layer above the mods; "
        "repeatable. kubejs/data and datapack folders a loader mod reads (Moonlight) are found automatically.",
    )
    src = ap.add_mutually_exclusive_group()
    src.add_argument(
        "--jei-export",
        default=None,
        metavar="DIR",
        help="JEI export directory (made by `mcdev export-recipes`). "
        "Default: <graph out dir>/jei_export when it exists.",
    )
    src.add_argument(
        "--offline",
        action="store_true",
        help="ignore any JEI export and build from the jars only (partial graph)",
    )
    ap.add_argument(
        "--context-out",
        default=None,
        help="mod context Markdown path (default: <graph>.mods.md next to the graph). Use '-' to disable.",
    )
    ap.add_argument(
        "--context-scope",
        choices=["questline", "content", "relevant", "all"],
        default="content",
        help="which mods to render as full sections in the context sidecar: content (mods with questable items, default), questline (content mods with non-trivial progression/recipes), relevant (content + described non-library mods), or all",
    )
    ap.add_argument(
        "--no-context",
        action="store_true",
        help="do not write the mod context Markdown sidecar",
    )
    pw = ap.add_argument_group(
        "pack sources (packwiz / riven)",
        "a target containing pack.toml (packwiz) or riven.json (Riven) is staged into an "
        "instance first (needs the pack's tool; see references/packwiz.md or references/riven.md)",
    )
    pw.add_argument("--side", choices=["both", "client", "server"], default="both",
                    help="which side's mods to install and scan (default: both)")
    pw.add_argument("--stage", default=None,
                    help="stage dir (default: a cache dir outside the pack)")
    pw.add_argument("--installer-jar", default=None, help="packwiz: path to packwiz-installer-bootstrap.jar")
    pw.add_argument("--fetch-installer", action="store_true",
                    help="packwiz: download the pinned installer bootstrap jar if it is missing")
    pw.add_argument("--packwiz", default=None, help="packwiz: path to the packwiz CLI")
    pw.add_argument("--riven", default=None, help="riven: path to the riven binary")
    pw.add_argument("--reuse-stage", action="store_true",
                    help="skip downloads and rescan the existing stage")
    args = ap.parse_args()

    root = Path(args.target)
    packwiz_manifest = None
    pack_root = None
    riven_manifest = None
    riven_root = None
    stage_dir = None
    if root.is_dir() or root.name in ("pack.toml", "riven.json"):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import packwiz_resolve as pwz
        import riven_resolve as rvn

        pack_root = pwz.find_pack_root(root, search_up=0)
        if not pack_root:
            riven_root = rvn.find_pack_root(root, search_up=0)
        if pack_root and riven_root:
            print("error: target has both pack.toml and riven.json; a pack is one backend or the other", file=sys.stderr)
            sys.exit(2)
    if pack_root:
        try:
            packwiz_manifest = pwz.stage_pack(
                pack_root, args.side, args.stage, args.installer_jar,
                args.fetch_installer, args.packwiz, args.reuse_stage,
            )
        except pwz.PackwizError as e:
            print("error: %s" % e, file=sys.stderr)
            sys.exit(2)
        stage_dir = Path(packwiz_manifest["stage"])
        print(
            "packwiz pack %r staged at %s (%s)"
            % (
                packwiz_manifest["pack"]["name"],
                packwiz_manifest["instance"],
                ", ".join("%d %s" % (n, k) for k, n in sorted(pwz.summarize(packwiz_manifest).items())),
            ),
            file=sys.stderr,
        )
        for u in packwiz_manifest["unresolved"]:
            print("warning: mod %s was not downloaded (%s) - its recipes/items are "
                  "missing from this graph; download it manually from %s"
                  % (u["filename"], u["reason"], u["url"]), file=sys.stderr)
        mods_dir = Path(packwiz_manifest["instance"]) / "mods"
        game_roots = [pack_root, Path(packwiz_manifest["instance"])]
    elif riven_root:
        try:
            riven_manifest = rvn.stage_pack(
                riven_root, args.side, args.stage, args.riven, args.reuse_stage,
            )
        except rvn.RivenError as e:
            print("error: %s" % e, file=sys.stderr)
            sys.exit(2)
        stage_dir = Path(riven_manifest["stage"])
        print(
            "riven pack %r staged at %s (%s)"
            % (
                riven_manifest["pack"]["name"],
                riven_manifest["instance"],
                ", ".join("%d %s" % (n, k) for k, n in sorted(rvn.summarize(riven_manifest).items())),
            ),
            file=sys.stderr,
        )
        for u in riven_manifest.get("unresolved") or []:
            name = u.get("filename") or u.get("id") or u.get("reason") or "entry"
            print("warning: unresolved entry %s - its recipes/items may be missing from this graph"
                  % name, file=sys.stderr)
        mods_dir = Path(riven_manifest["instance"]) / "mods"
        game_roots = [riven_root, Path(riven_manifest["instance"])]
    else:
        game_roots = [root, root / "minecraft", root / ".minecraft"]
        for cand in (root, root / "minecraft", root / ".minecraft"):
            if (cand / "mods").is_dir():
                mods_dir = cand / "mods"
                break
        else:
            mods_dir = root

    if not list(mods_dir.glob("*.jar")):
        print(
            "warning: no .jar files found in %r - check the target path" % mods_dir,
            file=sys.stderr,
        )

    if args.out:
        out_path = Path(args.out)
    elif stage_dir:
        # never inside the pack: the next `packwiz refresh` would index and ship it
        out_path = stage_dir / "quest_graph.json"
    else:
        out_path = _default_out(root)
    src_pack = pack_root or riven_root
    if src_pack and src_pack in out_path.resolve().parents:
        print(
            "warning: %s is inside the pack source - the pack tool may index/ship it; "
            "add it to ignore rules or write it elsewhere" % out_path,
            file=sys.stderr,
        )
    # ---- choose the source
    export_dir = None
    if not args.offline:
        cand = Path(args.jei_export) if args.jei_export else _default_jei_export(out_path)
        if jei.read_meta(cand) is not None:
            export_dir = cand
        elif args.jei_export:
            print("error: %s is not a JEI export (no meta.json/categories.json)" % cand, file=sys.stderr)
            sys.exit(2)
    jei_state = jei.freshness(export_dir, mods_dir) if export_dir else None
    if jei_state and jei_state["state"] == "STALE":
        print(
            "WARNING: the JEI export at %s is STALE (%s). Using it anyway; results may not "
            "match the current mods. Re-export: mcdev export-recipes --pack <id>"
            % (export_dir, jei_state.get("reason")),
            file=sys.stderr,
        )
    if not export_dir and not args.offline:
        print(
            "warning: no JEI export at %s - building the PARTIAL jar-scan graph (KubeJS/dynamic "
            "recipes and vanilla data are missing). Run: mcdev export-recipes --pack <id>"
            % _default_jei_export(out_path),
            file=sys.stderr,
        )

    # Loud warning (jar scan only; a JEI export already shows KubeJS changes): a jar-only scan
    # can't see script-added/removed recipes. Surface a dump if one exists.
    if not args.dump and not export_dir:
        kjs_roots = [c / "kubejs" for c in game_roots]
        dumps = [
            k / "dumps"
            for k in kjs_roots
            if (k / "dumps").is_dir() and any((k / "dumps").glob("recipes_*.json"))
        ]
        scripts = [
            k / "server_scripts"
            for k in kjs_roots
            if (k / "server_scripts").is_dir()
            and any((k / "server_scripts").rglob("*.js"))
        ]
        if dumps:
            print(
                "warning: KubeJS recipe dump found at %s - pass --dump %s to make "
                "the recipe graph authoritative" % (dumps[0], dumps[0]),
                file=sys.stderr,
            )
        elif scripts:
            print(
                "warning: KubeJS scripts found in %s but no --dump given - "
                "script-added/removed recipes are NOT reflected in this graph. "
                "Install the skill's zz_recipe_dump.js into server_scripts/, "
                "launch the game once, then rerun with --dump %s"
                % (scripts[0], (scripts[0].parent / "dumps")),
                file=sys.stderr,
            )

    jars = js._collect_jars(mods_dir)
    base_jars = {}
    try:
        dump_dir = Path(args.dump) if args.dump else None
        vanilla_dir = Path(args.vanilla_dir) if args.vanilla_dir else None
        if export_dir:
            mods, mod_namespaces = js.scan_jar_metadata(jars)
            jar_item_tags, jar_tags_map = js.load_tags(jars, vanilla_dir)
            jar_tags_out = {
                "%s:%s" % (registry, fid): sorted(v) for (registry, fid), v in jar_tags_map.items()
            }
            model = jei.load_model(export_dir, jar_tags_out, jar_item_tags)
            added = add_jar_only_items(model, jars)
            if added:
                print("note: %d item(s) from %d mod namespace(s) missing from the JEI export added from the "
                      "jars as jar_only (no recipes or tiers): %s" % (
                          sum(len(v) for v in added.values()), len(added), ", ".join(sorted(added))),
                      file=sys.stderr)
            # the boundless section still needs vanilla registry IDs from the client jar
            base = js.find_base_jars(pack_root or riven_root, args.vanilla_jar, args.neoforge_jar)
            base_jars = {"vanilla": base["vanilla"], "neoforge": base["neoforge"]}
        else:
            base = js.find_base_jars(pack_root or riven_root, args.vanilla_jar, args.neoforge_jar)
            for note in base["notes"]:
                print("warning: %s" % note, file=sys.stderr)
            base_jars = {"vanilla": base["vanilla"], "neoforge": base["neoforge"]}
            model, mods, mod_namespaces = js.load_model(
                jars, dump_dir, vanilla_dir, include_loot=not args.no_loot,
                vanilla_jar=base["vanilla"], neoforge_jar=base["neoforge"],
                game_roots=game_roots, datapack_dirs=args.datapack_dir,
            )
    finally:
        for _label, zf in jars:
            try:
                zf.close()
            except Exception:
                pass
    data = gm.assemble_graph(model, mods, mod_namespaces)
    if export_dir:
        data["jei_export"] = {
            "path": str(Path(export_dir).resolve()),
            "signature": jei_state.get("signature"),
            "jar_signature": jei_state.get("jar_signature"),
            "current_jar_signature": jei_state.get("current_jar_signature"),
            "fresh": jei_state["state"] == "FRESH",
            "state": jei_state["state"],
            "counts": jei_state.get("counts"),
        }
    data["boundless"] = extract_boundless_info(
        mods_dir, data.get("mods"), vanilla_dir, base_jars.get("vanilla")
    )
    bq = data["boundless"]
    if packwiz_manifest:
        data["packwiz"] = pwz.graph_section(packwiz_manifest)
        annotate_packwiz(data, packwiz_manifest)
        unresolved_names = " ".join(u["filename"].lower() for u in (packwiz_manifest.get("unresolved") or []))
    elif riven_manifest:
        data["riven"] = rvn.graph_section(riven_manifest)
        annotate_riven(data, riven_manifest)
        unresolved_names = " ".join(str(u.get("filename") or u.get("id") or "").lower() for u in (riven_manifest.get("unresolved") or []))
    else:
        unresolved_names = ""
    if not bq.get("jar"):
        print(
            "warning: the Boundless: Quests mod is not among the scanned mods%s - "
            "questpacks will not load in this pack (packwiz modrinth add boundless-quests)"
            % (" (a Boundless jar is listed as unresolved)" if "boundless" in unresolved_names else ""),
            file=sys.stderr,
        )
    data["inputs"] = {
        "jars": jar_signature(mods_dir),
        "dump_dir": str(Path(args.dump).resolve()) if args.dump else None,
        "dumps": dump_signature(args.dump) if args.dump else "",
        "vanilla_dir": str(Path(args.vanilla_dir).resolve()) if args.vanilla_dir else None,
        "vanilla_items": data["source"] == "jei" or bool(_vanilla_lang_items(args.vanilla_dir))
        or bool(base_jars.get("vanilla")),
        "base_jars": {k: str(v) for k, v in base_jars.items() if v},
    }
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))

    context_path = None
    if not args.no_context and args.context_out != "-":
        context_path = Path(args.context_out) if args.context_out else _default_context_out(out_path)
        context_path.write_text(render_mod_context(data, scope=args.context_scope), encoding="utf-8")

    c = data["coverage"]
    print("pack graph -> %s" % out_path)
    if context_path:
        all_mods = data.get("mods") or []
        desc_mods = sum(1 for m in all_mods if (m.get("description") or "").strip())
        content_mods = sum(1 for m in all_mods if m.get("content_mod"))
        print(
            "  mod context -> %s (scope=%s, %d mods total, %d content, %d with descriptions)"
            % (context_path, args.context_scope, len(all_mods), content_mods, desc_mods)
        )
    if bq.get("jar"):
        r = bq.get("registries") or {}
        print(
            "  boundless mod: %s (v%s) | entities %d, effects %d, biomes %d, advancements %d (%d in trees)%s"
            % (
                bq["jar"],
                bq.get("version") or "?",
                len(r.get("entities", [])),
                len(r.get("effects", [])),
                len(r.get("biomes", [])),
                len(r.get("advancements", [])),
                len(bq.get("advancement_tree") or {}),
                "" if bq.get("vanilla_registries") else " (no vanilla IDs: pass --vanilla-dir or --vanilla-jar)",
            )
        )
    print(
        "  mods: %d | items: %d | recipes: %d (%s) | edges: %d | palettes: %d"
        % (
            len(data["mods"]),
            sum(len(v) for v in data["items"].values()),
            c["recipes_total"],
            c["recipes_by_source"],
            len(data["edges"]),
            len(data["palettes"]),
        )
    )
    print(
        "  source: %s%s | null-result recipes: %d | bad json files: %d | loot tables: %d"
        % (data["source"], " (PARTIAL)" if data.get("partial") else "", c["null_result"],
           c["bad_json_files"], c["loot_tables"])
    )
    if data["source"] == "jei":
        print(
            "  jei export: %s | fluids: %d | machines: %d | world-source items: %d | categories: %d (%s)"
            % (data["jei_export"]["state"], len(data["fluids"]), len(data["machines"]),
               len(data["world_sources"]), len(data["categories"]), c["categories_by_kind"])
        )
        if c["unclassified_categories"]:
            print("  unclassified categories (default production): %s"
                  % ", ".join(c["unclassified_categories"]))
    if c["unresolved_tags"] and data["source"] != "jei":
        hint = ""
        if not base_jars.get("vanilla"):
            hint = " (the vanilla client jar was not found: pass --vanilla-jar to resolve #minecraft: tags)"
        print("  unresolved tags: %d%s" % (len(c["unresolved_tags"]), hint))


if __name__ == "__main__":
    main()
