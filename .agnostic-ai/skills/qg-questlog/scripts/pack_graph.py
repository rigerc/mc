#!/usr/bin/env python3
"""Quest graph builder for Questlog quest authoring: items, recipes, tags, loot,
recipe graph, tiers and reward palettes - one JSON, zero dependencies.

Pipeline: source -> model -> graph.
  jei_source.py  loads a JEI export made in game (`mcdev
                 export-recipes`): real registry, every recipe JEI shows incl.
                 KubeJS/dynamic ones, loot, JER world sources. Preferred.
  jar_source.py  the offline jar scanner (also vendored mckg-build code). Always
                 runs for mod metadata, the Questlog schema, the mod context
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

JEI export selection: --jei-export DIR, else `<graph out dir>/jei_export` when
it exists, else the jar scan. --offline forces the jar scan. The export is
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

The output's `questlog_schema` section carries the Questlog mod's real
objective/reward schema read from its jar (registered type ids, per-type
field vocabulary, mod version) - or `{"jar": null}` plus a loud warning
when the Questlog mod is not in the pack.

Known limits (reported in the output, never approximated):
  - jar source: KubeJS scripts and dynamic recipes are invisible (`partial`).
  - JEI source: only what JEI displays; a slot's alternatives are capped
    (graph_model.ANY_OF_CAP) and info texts are not exported yet.
"""

import argparse
import json
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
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
    _default_context_out,
    _default_out,
)

# Names other scripts import from here (discover.py); the jar scanner owns them.
jar_signature = js.jar_signature
dump_signature = js.dump_signature
_vanilla_lang_items = js._vanilla_lang_items
extract_questlog_schema = js.extract_questlog_schema
build_palettes = gm.build_palettes
build_graph = gm.build_graph
MAX_TIER = gm.MAX_TIER


def main():
    ap = argparse.ArgumentParser(description="Scan a modpack for quest authoring data")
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
        cand = Path(args.jei_export) if args.jei_export else out_path.parent / "jei_export"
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
            % (out_path.parent / "jei_export"),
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
    data["questlog_schema"] = extract_questlog_schema(mods_dir, data.get("mods"))
    qs = data["questlog_schema"]
    unresolved_names = ""
    if packwiz_manifest:
        data["packwiz"] = pwz.graph_section(packwiz_manifest)
        annotate_packwiz(data, packwiz_manifest)
        unresolved_names = " ".join(u["filename"].lower() for u in (packwiz_manifest.get("unresolved") or []))
    elif riven_manifest:
        data["riven"] = {
            "pack": riven_manifest.get("pack"),
            "stage": riven_manifest.get("stage"),
            "instance": riven_manifest.get("instance"),
            "side": riven_manifest.get("side"),
            "unresolved": riven_manifest.get("unresolved") or [],
        }
        unresolved_names = " ".join(str(u.get("filename") or u.get("id") or "").lower() for u in (riven_manifest.get("unresolved") or []))
    if not qs.get("jar"):
        print(
            "warning: the Questlog mod is not among the scanned mods%s - quest "
            "definitions will not load in this pack"
            % (" (a Questlog jar is listed as unresolved)" if "questlog" in unresolved_names else ""),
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
    if qs.get("jar"):
        print(
            "  questlog mod: %s (v%s) | objective types: %d | reward types: %d"
            % (
                qs["jar"],
                qs.get("version") or "?",
                len(qs["objective_types"]),
                len(qs["reward_types"]),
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
        print(
            "  unresolved tags: %d (the vanilla client jar was not found: pass --vanilla-jar to resolve #minecraft: tags)"
            % len(c["unresolved_tags"])
        )


if __name__ == "__main__":
    main()
