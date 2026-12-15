"""Packwiz/Riven/installed-instance HTML report builder with Questlog, Boundless and KubeJS support.

Dependencies:
    pip install tomli; Python 3.11+ uses tomllib from the standard library.

This module deliberately keeps the project's existing category helpers optional:
if ``.categories`` is importable, its categorization and colour palette are used.
Otherwise a small fallback categorizer is provided.

Public API:
    detect_source(path) -> dict
    read_packwiz(root) -> dict
    read_riven(root) -> dict
    read_installed_instance(root) -> dict
    read_questlog(root) -> dict
    read_boundless(root) -> dict
    read_kubejs(root) -> dict
    build_html(source, output=None) -> str

``source`` may be a Packwiz directory (pack.toml), a Riven project (riven.json),
or an installed Minecraft instance (mods/). Detection is automatic; pass
source_type="packwiz", "riven", or "instance" to override it.

Boundless: Quests books (config/boundless/questpacks) are read with the
qg-boundless skill's loader (found from this file upwards); each category gets
an SVG dependency graph, drawn from its in-game tree_x/tree_y when the category
uses the tree layout and laid out automatically otherwise.
"""
from __future__ import annotations

import base64
import html
import json
import os
import re
import struct
import sys
import zipfile
from collections import Counter
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import Any

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib  # type: ignore

try:
    from .categories import CAT_ORDER, COLORS, categorize, display_name
except ImportError:
    CAT_ORDER = [
        "Adventure", "Technology", "Magic", "World Generation", "Storage",
        "Utility", "Performance", "Library", "Decoration", "Miscellaneous",
    ]
    COLORS = {
        name: color for name, color in zip(
            CAT_ORDER,
            ["#d7a86e", "#6db7d6", "#b28bd8", "#72b88a", "#d4bd65",
             "#8c9fb8", "#6fbea8", "#9b9ba8", "#d68eae", "#858b98"],
        )
    }

    def categorize(filename: str, name: str = "", modid: str = "") -> str:
        value = f"{filename} {name} {modid}".lower()
        rules = [
            ("Performance", ("sodium", "lithium", "ferrite", "spark", "starlight")),
            ("Library", ("lib", "api", "architectury", "cloth-config", "geckolib")),
            ("Technology", ("tech", "create", "mekanism", "thermal", "industrial")),
            ("Magic", ("magic", "ars_", "botania", "occult", "thaum")),
            ("Adventure", ("dungeon", "boss", "adventure", "combat", "weapon")),
            ("World Generation", ("biome", "worldgen", "terrain", "structure")),
            ("Storage", ("storage", "backpack", "drawer", "inventory")),
            ("Decoration", ("decor", "furniture", "building", "chisel")),
            ("Utility", ("map", "waystone", " jei", "recipe", "utility")),
        ]
        for category, needles in rules:
            if any(needle in value for needle in needles):
                return category
        return "Miscellaneous"

    def display_name(filename: str, index_name: str | None = None,
                     jar_name: str | None = None) -> str:
        return index_name or jar_name or re.sub(
            r"[-_. ]+(?:mc)?\d.*$|\.jar$", "", Path(filename).name,
            flags=re.I,
        ).replace("_", " ").replace("-", " ").title()


def _read_toml(path: Path) -> dict:
    try:
        with path.open("rb") as stream:
            return tomllib.load(stream)
    except (OSError, ValueError, tomllib.TOMLDecodeError):
        return {}


def _safe_relative(root: Path, value: str) -> Path | None:
    """Resolve Packwiz paths without allowing traversal outside the pack root."""
    candidate = (root / PurePosixPath(value)).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        return None
    return candidate


def _jar_metadata(path: Path) -> dict:
    """Read Fabric, Quilt, Forge and NeoForge metadata when present."""
    result: dict[str, Any] = {}
    if not path.is_file() or not zipfile.is_zipfile(path):
        return result
    try:
        with zipfile.ZipFile(path) as jar:
            names = set(jar.namelist())
            candidates = (
                ("fabric.mod.json", "fabric"),
                ("quilt.mod.json", "quilt"),
                ("META-INF/mods.toml", "forge"),
                ("META-INF/neoforge.mods.toml", "neoforge"),
            )
            for filename, loader in candidates:
                if filename not in names:
                    continue
                raw = jar.read(filename).decode("utf-8", "replace")
                if filename.endswith(".json"):
                    data = json.loads(raw)
                    if loader == "fabric":
                        result.update({
                            "name": data.get("name"),
                            "modid": data.get("id"),
                            "version": data.get("version"),
                            "description": data.get("description"),
                            "authors": data.get("authors", []),
                        })
                    else:
                        q = data.get("quilt_loader", {})
                        result.update({
                            "name": q.get("metadata", {}).get("name"),
                            "modid": q.get("id"),
                            "version": q.get("version"),
                            "description": q.get("metadata", {}).get("description"),
                            "authors": q.get("metadata", {}).get("contributors", {}),
                        })
                else:
                    # Avoid a hard dependency on a Forge TOML parser. Extract the
                    # first mod block's common scalar fields conservatively.
                    block = re.search(r"\[\[mods\]\](.*?)(?=\n\[\[|\Z)", raw, re.S)
                    if block:
                        text = block.group(1)
                        for key in ("modId", "displayName", "version", "description"):
                            match = re.search(
                                rf'^\s*{key}\s*=\s*"([^"]*)"', text, re.M
                            )
                            if match:
                                result[{
                                    "modId": "modid", "displayName": "name"
                                }.get(key, key)] = match.group(1)
                if result:
                    result["loader"] = loader
                    break
    except (OSError, zipfile.BadZipFile, json.JSONDecodeError):
        pass
    return result


def _guess_modid(filename: str) -> str:
    """Derive a plausible mod id from a jar name when the jar is not downloaded."""
    stem = Path(filename).stem
    stem = re.split(
        r"(?i)[-_](?:neo)?forge|[-_]fabric|[-_]quilt|[-_]v?\d", stem
    )[0]
    return re.sub(r"[^a-z0-9_]+", "_", stem.lower()).strip("_") or Path(filename).stem


def _version_from_filename(filename: str) -> str:
    """Pull a human-readable version out of a jar name ('x-neoforge-1.2.3.jar')."""
    match = re.search(r"(?:^|[-_])v?(\d[^/]*)$", Path(filename).stem)
    return match.group(1) if match else ""


def _packwiz_loader(pack: dict) -> tuple[str, str, str]:
    versions = pack.get("versions") or {}
    mc = str(versions.get("minecraft", "?"))
    for key in ("fabric", "quilt", "forge", "neoforge"):
        if versions.get(key):
            return mc, key.title(), str(versions[key])
    return mc, "Unknown", ""


def read_packwiz(root: Path) -> dict:
    """Read a Packwiz development directory and normalize indexed entries."""
    root = root.resolve()
    pack = _read_toml(root / "pack.toml")
    if not pack:
        raise FileNotFoundError(f"No valid pack.toml found in {root}")

    index_rel = (pack.get("index") or {}).get("file", "index.toml")
    index_path = _safe_relative(root, index_rel)
    if not index_path or not index_path.is_file():
        raise FileNotFoundError(f"Packwiz index not found: {index_rel}")
    index = _read_toml(index_path)

    mods = []
    other_files = []
    seen_files = set()
    for entry in index.get("files", []):
        rel = str(entry.get("file", ""))
        path = _safe_relative(root, rel)
        if not path:
            continue
        meta = {}
        # Only packwiz metafiles carry index "metafile = true"; plain indexed
        # files may also end in .toml (configs), so never guess from the name.
        is_meta = bool(entry.get("metafile")) or rel.lower().endswith(".pw.toml")
        if is_meta:
            meta = _read_toml(path)
            if not meta:
                continue
            filename = str(meta.get("filename") or path.name)
            actual_path = _safe_relative(path.parent, filename)
            # Packwiz filename is relative to the metafile's directory.
            if actual_path is None:
                continue
            name = str(meta.get("name") or Path(filename).stem)
            download = meta.get("download") or {}
            update = meta.get("update") or {}
            optional = meta.get("option") or {}
            modrinth = update.get("modrinth") or {}
            curseforge = update.get("curseforge") or {}
            record = {
                "file": filename,
                "path": str(actual_path),
                "name": name,
                "version": str(
                    (update.get("curseforge") or {}).get("file")
                    or (update.get("modrinth") or {}).get("version")
                    or ""
                ),
                "side": str(meta.get("side") or "both"),
                "enabled": bool(optional.get("default", True)),
                "optional": bool(optional),
                "source": str(
                    "Modrinth" if modrinth
                    else "CurseForge" if curseforge
                    else download.get("url") or "External"
                ),
                "modid": "",
                "description": "",
                "authors": [],
                "category": "",
            }
            jar = _jar_metadata(actual_path)
            record.update({
                "modid": jar.get("modid", ""),
                "description": jar.get("description", ""),
                "authors": jar.get("authors", []),
            })
            # Packwiz stores opaque ids (Modrinth version id, CurseForge file id);
            # the jar name carries the real version string.
            record["version"] = (
                _version_from_filename(filename)
                or record["version"]
                or str(jar.get("version") or "")
            )
            if not record["modid"]:
                record["modid"] = _guess_modid(filename)
        else:
            filename = str(entry.get("alias") or path.name)
            record = {
                "file": filename, "path": str(path),
                "name": Path(filename).stem, "version": "",
                "side": "both", "enabled": True, "optional": False,
                "source": "Packwiz indexed file", "modid": "",
                "description": "", "authors": [], "category": "",
            }
            jar = _jar_metadata(path)
            record.update({
                "name": jar.get("name") or record["name"],
                "version": jar.get("version") or "",
                "modid": jar.get("modid") or "",
                "description": jar.get("description") or "",
                "authors": jar.get("authors") or [],
            })

        key = record["file"].lower()
        if key in seen_files:
            continue
        seen_files.add(key)
        # A mod is a file that lands in mods/ (datapacks, resourcepacks, configs
        # and kubejs files are indexed the same way and must not count as mods).
        is_mod = path.parent.name == "mods" or (
            is_meta and record["file"].lower().endswith(".jar")
        )
        if is_mod:
            record["category"] = categorize(
                record["file"], record["name"], record["modid"]
            )
            mods.append(record)
        else:
            other_files.append(record)

    mc, loader, loader_version = _packwiz_loader(pack)
    return {
        "kind": "packwiz", "root": root, "name": pack.get("name", root.name),
        "version": pack.get("version", ""), "author": pack.get("author", ""),
        "description": pack.get("description", ""), "mc": mc,
        "loader": loader, "loader_version": loader_version,
        "mods": mods, "files": other_files,
    }


def read_riven(root: Path) -> dict:
    """Read a Riven project (riven.json) and normalize its content entries."""
    root = root.resolve()
    data = _load_json(root / "riven.json")
    if not data:
        raise FileNotFoundError(f"No valid riven.json found in {root}")

    loader = data.get("loader") or {}
    mc = str(data.get("minecraft", "?"))
    loader_name = str(loader.get("type") or "Unknown").title()
    loader_version = str(loader.get("version") or "")

    mods = []
    other_files = []
    seen_files = set()
    for entry in data.get("content") or []:
        if entry.get("disabled"):
            continue
        file_info = entry.get("file") or {}
        rel = str(file_info.get("path") or "")
        path = _safe_relative(root, rel)
        if not path or not rel:
            # For Riven the jar may not exist locally; keep the record from metadata.
            path = root / rel if rel else None
        filename = Path(rel).name if rel else str(entry.get("id") or "file")
        source = entry.get("source") or {}
        stype = str(source.get("type") or "")
        source_name = {"modrinth": "Modrinth", "github": "GitHub", "url": "URL", "local": "Local"}.get(stype, stype or "External")
        record = {
            "file": filename,
            "path": str(path) if path else rel,
            "name": str(entry.get("name") or Path(filename).stem),
            "version": str(entry.get("version") or _version_from_filename(filename)),
            "side": str(entry.get("side") or "both"),
            "enabled": not bool(entry.get("disabled")),
            "optional": bool(entry.get("group")),
            "source": source_name,
            "modid": "",
            "description": "",
            "authors": [],
            "category": "",
        }
        if path and path.is_file():
            jar = _jar_metadata(path)
            record.update({
                "modid": jar.get("modid", ""),
                "description": jar.get("description", ""),
                "authors": jar.get("authors", []),
            })
            if not record["version"]:
                record["version"] = str(jar.get("version") or "")
            if not record["name"] or record["name"] == Path(filename).stem:
                record["name"] = jar.get("name") or record["name"]
        if not record["modid"]:
            record["modid"] = _guess_modid(filename)

        key = filename.lower()
        if key in seen_files:
            continue
        seen_files.add(key)
        is_mod = str(entry.get("kind") or "") == "mod" or Path(rel).parent.name == "mods" or filename.lower().endswith(".jar")
        if is_mod:
            record["category"] = categorize(record["file"], record["name"], record["modid"])
            mods.append(record)
        else:
            other_files.append(record)

    return {
        "kind": "riven", "root": root, "name": str(data.get("name", root.name)),
        "version": str(data.get("version", "")), "author": ", ".join(data.get("authors") or []),
        "description": str(data.get("description") or ""), "mc": mc,
        "loader": loader_name, "loader_version": loader_version,
        "mods": mods, "files": other_files,
    }


def read_installed_instance(root: Path) -> dict:
    """Read a normal Minecraft instance with a mods/ directory."""
    root = root.resolve()
    mods_dir = root / "mods"
    if not mods_dir.is_dir():
        raise FileNotFoundError(f"No mods/ directory found in {root}")

    mods = []
    for path in sorted(mods_dir.iterdir(), key=lambda p: p.name.lower()):
        if not path.is_file() or path.suffix.lower() != ".jar":
            continue
        jar = _jar_metadata(path)
        name = jar.get("name") or display_name(path.name)
        mods.append({
            "file": path.name, "path": str(path), "name": name,
            "version": str(jar.get("version") or ""),
            "side": "both", "enabled": True, "optional": False,
            "source": jar.get("loader", "Local JAR"),
            "modid": str(jar.get("modid") or ""),
            "description": str(jar.get("description") or ""),
            "authors": jar.get("authors") or [],
            "category": categorize(path.name, name, str(jar.get("modid") or "")),
        })

    # Read common launcher metadata where available.
    meta = {}
    for candidate in (
        root / "mmc-pack.json", root / "instance.json",
        root / "minecraftinstance.json",
    ):
        if candidate.is_file():
            try:
                meta = json.loads(candidate.read_text(encoding="utf-8"))
                break
            except (OSError, json.JSONDecodeError):
                pass

    mc = str(meta.get("minecraft_version") or meta.get("mc") or "?")
    loader = str(meta.get("loader") or meta.get("modloader") or "Unknown")
    return {
        "kind": "instance", "root": root,
        "name": str(meta.get("name") or root.name),
        "version": "", "author": "", "description": "",
        "mc": mc, "loader": loader, "loader_version": "",
        "mods": mods, "files": [],
    }


def detect_source(path: str | Path, source_type: str = "auto") -> dict:
    root = Path(path).expanduser().resolve()
    if source_type not in {"auto", "packwiz", "riven", "instance"}:
        raise ValueError("source_type must be auto, packwiz, riven, or instance")
    if source_type in {"auto", "packwiz"} and (root / "pack.toml").is_file():
        return read_packwiz(root)
    if source_type == "packwiz":
        raise FileNotFoundError(f"{root} is not a Packwiz directory")
    if source_type in {"auto", "riven"} and (root / "riven.json").is_file():
        return read_riven(root)
    if source_type == "riven":
        raise FileNotFoundError(f"{root} is not a Riven project")
    if source_type in {"auto", "instance"}:
        return read_installed_instance(root)
    raise FileNotFoundError(f"Could not identify source at {root}")


def _json_text(value: Any) -> str:
    """Flatten JSON text components into readable text without losing raw data."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(_json_text(part) for part in value)
    if isinstance(value, dict):
        return str(value.get("text") or value.get("translate") or "") + "".join(
            _json_text(extra) for extra in value.get("extra", [])
        )
    return str(value)


def _load_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _resource_id(path: Path, base: Path) -> str:
    rel = path.relative_to(base).with_suffix("")
    parts = rel.parts
    if len(parts) > 1:
        return f"{parts[0]}:{'/'.join(parts[1:])}"
    return f"questlog:{rel.as_posix()}"


def _norm_chapter(value: Any) -> str:
    """Questlog chapter references may be bare slugs ('create') or namespaced
    ('questlog:create'); chapter files are always keyed questlog:<slug>."""
    text = str(value or "").strip()
    if not text:
        return "questlog:main"
    return text if ":" in text else f"questlog:{text}"


def read_questlog(root: Path) -> dict:
    """Parse Questlog's documented config/questlog/{quests,chapters} JSON."""
    roots = [
        root / "config" / "questlog",
        root / "config" / "questlog" / "data",
    ]
    qbase = next((p / "quests" for p in roots if (p / "quests").is_dir()), None)
    cbase = next((p / "chapters" for p in roots if (p / "chapters").is_dir()), None)
    if qbase is None:
        return {"total": 0, "chapters": [], "quests": []}

    chapters_by_id = {}
    if cbase:
        for path in sorted(cbase.rglob("*.json")):
            data = _load_json(path)
            cid = _resource_id(path, cbase)
            chapters_by_id[cid] = {
                "id": cid, "title": str(data.get("name") or cid),
                "order": int(data.get("order", 0) or 0),
                "hidden": bool(data.get("hidden", False)),
                "icon": data.get("icon"),
                "filename": path.relative_to(cbase).as_posix(),
                "quests": [],
            }

    all_quests = []
    for path in sorted(qbase.rglob("*.json")):
        data = _load_json(path)
        if not data:
            continue
        qid = _resource_id(path, qbase)
        chapter_id = _norm_chapter(data.get("chapter"))
        quest = {
            "id": qid,
            "title": str(data.get("title") or path.stem),
            "description": _json_text(data.get("description")),
            "description_completed": _json_text(data.get("description_completed")),
            "description_failed": _json_text(data.get("description_failed")),
            "requirements": data.get("requirements") or [],
            "objectives": data.get("objectives") or [],
            "failures": data.get("failures") or [],
            "rewards": data.get("rewards") or [],
            "hidden": bool(data.get("hidden", False)),
            "hide_when_completed": bool(data.get("hide_when_completed", False)),
            "include_in_main": bool(data.get("include_in_main", False)),
            "sort_order": int(data.get("sort_order", 0) or 0),
            "icon": data.get("icon"),
            "chapter": chapter_id,
            "filename": path.relative_to(qbase).as_posix(),
        }
        all_quests.append(quest)
        if chapter_id not in chapters_by_id:
            chapters_by_id[chapter_id] = {
                "id": chapter_id,
                "title": "Main" if chapter_id == "questlog:main" else chapter_id,
                "order": 0, "hidden": False, "filename": "",
                "quests": [],
            }
        chapters_by_id[chapter_id]["quests"].append(quest)
        if quest["include_in_main"] and chapter_id != "questlog:main":
            chapters_by_id.setdefault("questlog:main", {
                "id": "questlog:main", "title": "Main", "order": -1,
                "hidden": False, "filename": "", "quests": [],
            })["quests"].append(quest)

    chapters = sorted(
        chapters_by_id.values(),
        key=lambda c: (c["order"], c["title"].casefold()),
    )
    for chapter in chapters:
        chapter["quests"].sort(
            key=lambda q: (q["sort_order"], q["title"].casefold())
        )
    return {"total": len(all_quests), "chapters": chapters, "quests": all_quests}


# Boundless: Quests is parsed by the qg-boundless skill's loader, which mirrors
# the mod's own loading rules (IDs, source-path order, defaults). Looked for in
# $QG_BOUNDLESS_SCRIPTS, then next to this skill (<skills>/qg-boundless/scripts).
# Without it the report still lists the questpack files, but draws no graphs.
def _boundless_script_dirs() -> list[Path]:
    dirs = []
    if os.environ.get("QG_BOUNDLESS_SCRIPTS"):
        dirs.append(Path(os.environ["QG_BOUNDLESS_SCRIPTS"]).expanduser())
    dirs.append(Path(__file__).resolve().parents[2] / "qg-boundless" / "scripts")
    return dirs


_BOUNDLESS_MODULES: tuple | None = None
_TREE_DX = 64  # tree_layout's default column spacing (a node is 32 px)
_GHOST_GAP = 56  # leaves room for the node label


def _boundless_modules() -> tuple | None:
    """(boundless_book, tree_layout, render_book) or None when unavailable."""
    global _BOUNDLESS_MODULES
    if _BOUNDLESS_MODULES is not None:
        return _BOUNDLESS_MODULES or None
    for scripts in _boundless_script_dirs():
        if not (scripts / "boundless_book.py").is_file():
            continue
        if str(scripts) not in sys.path:
            sys.path.insert(0, str(scripts))
        try:
            import boundless_book as bb  # type: ignore
            import render_book as rb  # type: ignore
            import tree_layout as tl  # type: ignore
        except ImportError:
            continue
        _BOUNDLESS_MODULES = (bb, tl, rb)
        return _BOUNDLESS_MODULES
    _BOUNDLESS_MODULES = ()
    return None


def _bq_anchor(qid: str) -> str:
    return "bq-" + "".join(c if c.isalnum() else "-" for c in qid)


def _bq_initials(item_id: Any) -> str:
    """Two letters for a node face from its icon item ('a:smeltery_controller' -> 'SC')."""
    path = str(item_id or "").lstrip("#").split("[", 1)[0].split(":")[-1]
    words = [w for w in re.split(r"[_/\-. ]+", path) if w]
    return "".join(w[0] for w in words[:2]).upper() or "?"


def _bq_stickers(bb: Any, stickers: Any) -> list[tuple[str, int, int]]:
    out = []
    for st in stickers if isinstance(stickers, list) else []:
        if isinstance(st, dict) and str(st.get("type") or "") == "text" and st.get("value"):
            out.append((bb.strip_format(str(st["value"])),
                        bb.as_int(st.get("x"), 0), bb.as_int(st.get("y"), 0)))
    return out


def _bq_category_graph(book: Any, bb: Any, tl: Any, cid: str, recs: list,
                       cat_data: dict) -> dict:
    """Node positions, edges and labels for one category's dependency graph.

    A category with ``"layout": "tree"`` keeps its in-game ``tree_x``/``tree_y``
    (unplaced quests are fitted in by tree_layout); any other category gets
    tree_layout's automatic left-to-right layout. Dependencies on quests in
    other categories, or on missing quests, become ghost nodes on the left.
    """
    is_tree = str(cat_data.get("layout") or "").lower() == "tree"
    placed = [r for r in recs if r["tree_x"] != -1 and r["tree_y"] != -1]
    if is_tree and len(placed) == len(recs):
        pos = {r["id"]: (r["tree_x"], r["tree_y"]) for r in recs}
        labels = _bq_stickers(bb, cat_data.get("stickers"))
        mode = "tree"
        origins = {r["id"] for r in recs if bb.as_bool(r["data"].get("tree_origin"), False)}
    else:
        pos, computed, origin = tl.layout_category(book, cid, keep=is_tree)
        if is_tree:
            labels = _bq_stickers(bb, cat_data.get("stickers"))
            origins = {r["id"] for r in recs if bb.as_bool(r["data"].get("tree_origin"), False)}
        else:
            labels = [(text, x, y) for text, x, y in computed]
            origins = {origin} if origin else set()
        mode = "tree-partial" if is_tree else "auto"

    ids = {r["id"] for r in recs}
    nodes, edges = [], []
    for r in recs:
        x, y = pos[r["id"]]
        nodes.append({
            "id": r["id"], "anchor": _bq_anchor(r["id"]), "x": x, "y": y,
            "title": bb.strip_format(r["name"] or r["id"]),
            "initials": _bq_initials(r["data"].get("icon")), "icon": r["data"].get("icon"),
            "shape": str(r["data"].get("tree_background") or "square").lower(),
            "origin": r["id"] in origins, "optional": r["optional"],
            "entry": not any(d in ids for d in r["deps"]),
            "deps": [d for d in r["deps"] if d in ids],
            "ghost": "",
        })

    # Ghost column for dependencies outside this category, left of everything.
    min_x = min((n["x"] for n in nodes), default=0)
    ghost_x = min_x - 2 * _TREE_DX
    ghosts: dict[str, dict] = {}
    last_y = None
    for r in sorted(recs, key=lambda r: (pos[r["id"]][1], pos[r["id"]][0])):
        for dep in r["deps"]:
            if dep in ids or dep in ghosts:
                continue
            other = book.quests.get(dep)
            y = pos[r["id"]][1]
            if last_y is not None and y < last_y + _GHOST_GAP:
                y = last_y + _GHOST_GAP
            last_y = y
            ghosts[dep] = {
                "id": dep, "anchor": _bq_anchor(dep), "x": ghost_x, "y": y,
                "title": bb.strip_format((other or {}).get("name") or dep),
                "initials": _bq_initials((other or {}).get("data", {}).get("icon")),
                "icon": (other or {}).get("data", {}).get("icon"),
                "shape": "circle", "origin": False, "optional": False,
                "entry": False, "deps": [],
                "ghost": "external" if other else "missing",
                "category": (other or {}).get("category", ""),
            }
    nodes.extend(ghosts.values())
    for r in recs:
        for dep in r["deps"]:
            kind = "incompatible" if dep in r["incompatible"] else (
                "requires" if dep in ids else ghosts[dep]["ghost"])
            edges.append({"from": dep, "to": r["id"], "kind": kind})
    return {"mode": mode, "nodes": nodes, "edges": edges, "labels": labels}


def read_boundless(root: Path) -> dict:
    """Parse Boundless: Quests questpacks under config/boundless/questpacks."""
    empty = {"total": 0, "available": True, "packs": [], "categories": [],
             "problems": [], "status_counts": Counter(), "overview": None}
    questpacks = root / "config" / "boundless" / "questpacks"
    if not questpacks.is_dir():
        return empty
    modules = _boundless_modules()
    if modules is None:
        return {**empty, "available": False}
    bb, tl, rb = modules
    book = bb.load_book(root)
    if not book.quests and not book.categories:
        return {**empty, "packs": book.packs}

    dependents: dict[str, list[str]] = {}
    for rec in book.quests.values():
        for dep in rec["deps"]:
            dependents.setdefault(dep, []).append(rec["id"])

    def ref(qid: str, incompatible: bool = False) -> dict:
        other = book.quests.get(qid)
        return {
            "id": qid, "anchor": _bq_anchor(qid),
            "title": bb.strip_format((other or {}).get("name") or qid),
            "category": (other or {}).get("category", ""),
            "missing": other is None, "incompatible": incompatible,
        }

    def quest(rec: dict) -> dict:
        data = rec["data"]
        desc = data.get("description") if isinstance(data.get("description"), str) else ""
        flags = [label for key, label in (
            ("optional", "Optional"), ("repeatable", "Repeatable"),
            ("auto_complete", "Auto-claim"), ("hidden_under_dep", "Hidden until unlocked"),
            ("lock_after", "Locks after dependency"),
        ) if rec[key]]
        if any(t.get("consumed") for t in rec["targets"]):
            flags.append("Consumes items/XP")
        status = data.get("status")
        return {
            "id": rec["id"], "anchor": _bq_anchor(rec["id"]),
            "title": bb.strip_format(rec["name"] or rec["id"]),
            "title_html": rb.styled(rec["name"] or rec["id"], "inherit"),
            "description_html": rb.styled(desc, "inherit", vanilla=True),
            "icon": data.get("icon"), "source": rec["source"], "pack": rec["pack"],
            "category": rec["category"], "subcategory": rec["subcategory"],
            "type": rec["type"], "flags": flags,
            "status": status.strip().lower() if isinstance(status, str) else "",
            "deps": [ref(d, d in rec["incompatible"]) for d in rec["deps"]],
            "unlocks": [ref(d) for d in sorted(set(dependents.get(rec["id"], [])))],
            # Described at render time, when item names are known.
            "targets": rec["targets"], "reward_data": rec["rewards"],
            "problems": [f"{label}: {msg}" for label, msg in
                         rec["completion_problems"] + rec["reward_problems"]],
            "raw": data,
        }

    by_cat: dict[str, list[dict]] = {}
    for rec in book.quest_list():
        by_cat.setdefault(rec["category"], []).append(rec)
    cat_records = sorted(
        book.categories.values(),
        key=lambda c: (bb.as_int(c["data"].get("order"), 0),
                       str(c["data"].get("name") or c["id"]).casefold()),
    )
    entries = [(c["id"], c) for c in cat_records]
    entries += [(cid, None) for cid in sorted(by_cat) if cid not in book.categories]

    categories = []
    for cid, cat in entries:
        cd = cat["data"] if cat else {}
        recs = by_cat.get(cid, [])

        def sub_key(sid: str) -> tuple:
            sc = (book.subcategories.get(f"{cid}::{sid}")
                  or book.subcategories.get(f"::{sid}"))
            return (bool(sid), sc["sort_key"] if sc else "~" + sid)

        groups: dict[str, list[dict]] = {}
        for rec in recs:
            groups.setdefault(rec["subcategory"], []).append(rec)
        subcategories = []
        for sid in sorted(groups, key=sub_key):
            sc = (book.subcategories.get(f"{cid}::{sid}")
                  or book.subcategories.get(f"::{sid}"))
            name = ((sc or {}).get("data", {}).get("name")
                    or sid.replace("_", " ").replace("-", " ").title())
            subcategories.append({
                "id": sid, "title": bb.strip_format(str(name)) if sid else "",
                "has_file": bool(sc) or not sid,
                "quests": [quest(r) for r in groups[sid]],
            })
        unlock = cd.get("dependency")
        status = cd.get("status")
        categories.append({
            "id": cid, "anchor": _bq_anchor("cat-" + cid),
            "title": bb.strip_format(str(cd.get("name") or cid)),
            "icon": cd.get("icon"), "order": bb.as_int(cd.get("order"), 0),
            "layout": str(cd.get("layout") or "list").lower(),
            "auto_complete": bb.as_bool(cd.get("auto_complete", cd.get("autoComplete")), False),
            "exclude_from_all": bb.as_bool(cd.get("exclude_from_all"), False),
            "status": status.strip().lower() if isinstance(status, str) else "",
            "file": cat["file"].name if cat else "",
            "unlock": ref(str(unlock)) if unlock else None,
            "subcategories": subcategories, "count": len(recs),
            "graph": _bq_category_graph(book, bb, tl, cid, recs, cd) if recs else None,
        })

    # Category-level graph: cross-category quest dependencies and tab unlocks.
    links: Counter = Counter()
    unlocks = set()
    for rec in book.quests.values():
        for dep in rec["deps"]:
            other = book.quests.get(dep)
            if other and other["category"] != rec["category"]:
                links[(other["category"], rec["category"])] += 1
    for cat in categories:
        if cat["unlock"] and not cat["unlock"]["missing"]:
            src = cat["unlock"]["category"]
            if src != cat["id"]:
                unlocks.add((src, cat["id"]))
    overview = None
    if links or unlocks:
        linked = {cid for pair in list(links) + list(unlocks) for cid in pair}
        overview = {
            "categories": [(c["id"], c["anchor"], c["title"], c["count"], c["icon"])
                           for c in categories if c["id"] in linked],
            "standalone": [c["title"] for c in categories if c["id"] not in linked],
            "links": [(a, b, n, (a, b) in unlocks) for (a, b), n in links.items()]
            + [(a, b, 0, True) for a, b in sorted(unlocks) if (a, b) not in links],
        }

    problems = [f"{Path(f).name}: {msg}" for f, msg in book.broken]
    # load_book records (kind, id, first file, later file); the later one wins.
    problems += [f"Duplicate {kind} {ident}: {Path(later).name} replaces {Path(first).name}"
                 for kind, ident, first, later in book.duplicates]
    statuses = Counter(
        rec["data"]["status"].strip().lower() for rec in book.quests.values()
        if isinstance(rec["data"].get("status"), str) and rec["data"]["status"].strip()
    )
    return {
        "total": len(book.quests), "available": True,
        "packs": [{"name": p["name"], "enabled": p["enabled"],
                   "description": p["description"]} for p in book.packs],
        "categories": categories, "problems": problems,
        "status_counts": statuses, "overview": overview,
        "subcategory_total": len(book.subcategories),
    }


def read_kubejs(root: Path) -> dict:
    base = root / "kubejs"
    folders = []
    if base.is_dir():
        for folder in sorted(base.iterdir()):
            if not folder.is_dir() or folder.name in {"data", "assets"}:
                continue
            files = sorted(
                p.relative_to(base).as_posix()
                for p in folder.rglob("*") if p.is_file()
            )
            line_count = 0
            signals = Counter()
            for rel in files:
                try:
                    content = (base / rel).read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                line_count += content.count("\n") + bool(content)
                for signal in (
                    "ServerEvents.recipes", "ServerEvents.tags",
                    "StartupEvents.registry", "ItemEvents", "BlockEvents",
                    "LootJS", "MoreJSEvents",
                ):
                    if signal in content:
                        signals[signal] += content.count(signal)
            folders.append({
                "folder": folder.name, "files": files,
                "lines": line_count, "signals": signals,
            })

    def namespaces(kind: str) -> list[dict]:
        result = []
        directory = base / kind
        if not directory.is_dir():
            return result
        for ns in sorted(directory.iterdir()):
            if not ns.is_dir():
                continue
            files = [p for p in ns.rglob("*") if p.is_file()]
            kinds = Counter(p.suffix.lstrip(".") or "no extension" for p in files)
            result.append({
                "namespace": ns.name, "files": len(files), "kinds": kinds,
            })
        return result

    return {"folders": folders, "data": namespaces("data"),
            "assets": namespaces("assets")}


# ------------------------------------------------------------------ item icons
#
# Icons are read from the game's own assets: item model -> parent chain ->
# textures, in mod jars and the vanilla client jar. Flat items stack their
# layer textures; block items become a shaded isometric cube of their top,
# north and east faces. Every texture and icon is one <symbol> in a hidden
# sprite, referenced with <use>, so each PNG is embedded once.

def _icon_item(value: Any) -> str:
    """Item id of a quest/chapter icon: 'ns:id', 'ns:id[components]' or {"item": ...}."""
    if isinstance(value, dict):
        value = value.get("item") or value.get("id") or ""
    if not isinstance(value, str):
        return ""
    text = re.split(r"[\[{]", value.strip(), maxsplit=1)[0].strip()
    if not text or text.startswith("#"):
        return ""
    return text if ":" in text else f"minecraft:{text}"


def _split_id(ref: str) -> tuple[str, str]:
    ns, _, path = ref.rpartition(":")
    return ns or "minecraft", path


def _png_size(data: bytes) -> tuple[int, int] | None:
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", data[16:24])
    return (width, height) if width and height else None


def _prism_data() -> Path:
    return Path(os.environ.get("PRISM_DATA") or Path.home() / ".local/share/PrismLauncher")


def config_root(data: dict) -> Path:
    """Folder holding the game config/kubejs files: the source root, except a Riven
    project keeps them under overrides/common (client-only files in overrides/client)."""
    root = data["root"]
    if data["kind"] == "riven" and (root / "overrides" / "common").is_dir():
        return root / "overrides" / "common"
    return root


def find_asset_layers(data: dict, extra: list[Path] | None = None, *,
                      mods_dir: Path | None = None,
                      vanilla_jar: Path | None = None) -> tuple[list[Path], str]:
    """Asset sources, highest priority first, and a short description of them.

    Order: ``extra`` (CLI), the pack's kubejs/assets, the mod jars of ``mods_dir``
    or else of the first folder that has any (the source's own mods/, then for a
    Packwiz source the mcdev dev instance and the quest skills' staged instance),
    ``vanilla_jar`` or else the vanilla client jar found in Prism or ~/.minecraft.
    """
    root = data["root"]
    layers: list[Path] = []
    for path in extra or []:
        path = Path(path).expanduser()
        jars = sorted(path.glob("*.jar")) if path.is_dir() else []
        layers += jars or [path]  # a folder of jars, a jar, or an assets folder
    asset_roots = [root]
    if data["kind"] == "riven":  # client overrides win over common
        asset_roots = [root / "overrides" / "client", config_root(data)]
    for base in asset_roots:
        if (base / "kubejs" / "assets").is_dir():
            layers.append(base / "kubejs" / "assets")
    candidates = [Path(mods_dir).expanduser()] if mods_dir else [root / "mods"]
    if data["kind"] == "packwiz" and not mods_dir:
        candidates.append(_prism_data() / "instances" / f"{root.name}-dev" / "minecraft" / "mods")
        candidates += [parent / "quests" / ".work" / root.name / "stage" / "instance" / "mods"
                       for parent in root.parents]
    mods_dir = next((c for c in candidates if c.is_dir() and any(c.glob("*.jar"))), None)
    if mods_dir:
        layers += sorted(mods_dir.glob("*.jar"))
    mc = str(data.get("mc") or "")
    vanilla = Path(vanilla_jar).expanduser() if vanilla_jar else None
    if vanilla and not vanilla.is_file():
        raise FileNotFoundError(f"vanilla jar not found: {vanilla}")
    vanilla = vanilla or next((p for p in (
        _prism_data() / "libraries/com/mojang/minecraft" / mc / f"minecraft-{mc}-client.jar",
        Path.home() / ".minecraft/versions" / mc / f"{mc}.jar",
    ) if mc and p.is_file()), None)
    if vanilla:
        layers.append(vanilla)
    parts = [f"mods from {mods_dir}" if mods_dir else "no mod jars found",
             f"vanilla {mc}" if vanilla else "no vanilla client jar"]
    if extra:
        parts.insert(0, f"{len(extra)} extra source(s)")
    return layers, "; ".join(parts)


class _Assets:
    """Read-only view of assets/ across jars and folders; first layer wins."""

    def __init__(self, layers: list[Path]):
        self._zips: list[zipfile.ZipFile] = []
        self._by_ns: dict[str, list[tuple[Path, Any, set | None]]] = {}
        for layer in layers:
            if layer.is_dir():
                base = layer / "assets" if (layer / "assets").is_dir() else layer
                for ns in sorted(base.iterdir()):
                    if ns.is_dir():
                        self._by_ns.setdefault(ns.name, []).append((base, None, None))
                continue
            try:
                self._add_jar(layer, zipfile.ZipFile(layer), depth=0)
            except (OSError, zipfile.BadZipFile):
                continue

    def _add_jar(self, label: Path, jar: zipfile.ZipFile, depth: int) -> None:
        """Index one jar, then the jars it bundles (NeoForge jar-in-jar)."""
        self._zips.append(jar)
        all_names = jar.namelist()
        names = {n for n in all_names if n.startswith("assets/") and n.endswith((".json", ".png"))}
        for ns in {n.split("/", 2)[1] for n in names if n.count("/") >= 2}:
            self._by_ns.setdefault(ns, []).append((label, jar, names))
        if depth >= 2:
            return
        for name in all_names:
            if not (name.startswith("META-INF/jarjar/") and name.endswith(".jar")):
                continue
            try:
                # A stored (uncompressed) entry is read in place; seeking in a
                # compressed one re-inflates from the start, so load it instead.
                handle = jar.open(name)
                stored = jar.getinfo(name).compress_type == zipfile.ZIP_STORED
                inner = zipfile.ZipFile(handle if stored else BytesIO(handle.read()))
            except (OSError, zipfile.BadZipFile, NotImplementedError):
                continue
            self._add_jar(label, inner, depth + 1)

    def read(self, rel: str) -> bytes | None:
        parts = rel.split("/", 2)
        if len(parts) < 3:
            return None
        for base, jar, names in self._by_ns.get(parts[1], ()):
            try:
                if jar is None:
                    path = base / parts[1] / parts[2]
                    if path.is_file():
                        return path.read_bytes()
                elif rel in names:
                    return jar.read(rel)
            except (OSError, zipfile.BadZipFile, KeyError):
                continue
        return None

    def read_all(self, rel: str) -> list[bytes]:
        """Every layer's copy of ``rel``, highest priority first (lang files merge)."""
        parts = rel.split("/", 2)
        out = []
        for base, jar, names in self._by_ns.get(parts[1], ()) if len(parts) == 3 else ():
            try:
                if jar is None:
                    path = base / parts[1] / parts[2]
                    if path.is_file():
                        out.append(path.read_bytes())
                elif rel in names:
                    out.append(jar.read(rel))
            except (OSError, zipfile.BadZipFile, KeyError):
                continue
        return out

    def close(self) -> None:
        for jar in self._zips:
            jar.close()


# Isometric cube faces as affine maps of a 16x16 texture: top, left (north), right (east).
_CUBE_FACES = (
    ("0.46875 0.234375 -0.46875 0.234375 8 0.5", None),
    ("0.46875 0.234375 0 0.46875 0.5 4.25", "0.5,4.25 8,8 8,15.5 0.5,11.75"),
    ("0.46875 -0.234375 0 0.46875 8 8", "8,8 15.5,4.25 15.5,11.75 8,15.5"),
)
_CUBE_SHADE = (None, ".2", ".42")


class ItemAssets:
    """Item icons and names from game assets.

    ``icon()``/``svg()`` resolve item ids to SVG symbols, collected into one
    hidden sprite; ``name()`` gives the en_us display name from lang files.
    """

    def __init__(self, assets: _Assets | None):
        self.assets = assets
        self._json_cache: dict[str, Any] = {}
        self._tex: dict[str, str | None] = {}
        self._icons: dict[str, str | None] = {}
        self._symbols: list[str] = []
        self._langs: dict[str, dict[str, str]] = {}
        self._names: dict[str, str] = {}

    # -- asset access
    def _json(self, rel: str) -> dict | None:
        if rel not in self._json_cache:
            raw = self.assets.read(rel) if self.assets else None
            try:
                value = json.loads(raw.decode("utf-8-sig")) if raw else None
            except (UnicodeDecodeError, json.JSONDecodeError):
                value = None
            self._json_cache[rel] = value if isinstance(value, dict) else None
        return self._json_cache[rel]

    def _texture(self, ref: str | None) -> str | None:
        if not ref or ref.startswith("#"):
            return None
        if ref not in self._tex:
            ns, path = _split_id(ref)
            raw = self.assets.read(f"assets/{ns}/textures/{path}.png") if self.assets else None
            size = _png_size(raw) if raw else None
            sid = None
            if size:
                sid = f"ict{len(self._tex)}"
                width, height = size
                # Animated textures are vertical strips: the symbol's viewBox shows frame one.
                self._symbols.append(
                    f'<symbol id="{sid}" viewBox="0 0 16 16"><image width="16" '
                    f'height="{16 * height / width:g}" preserveAspectRatio="none" '
                    f'style="image-rendering:pixelated" '
                    f'href="data:image/png;base64,{base64.b64encode(raw).decode("ascii")}"/></symbol>'
                )
            self._tex[ref] = sid
        return self._tex[ref]

    def _symbol(self, body: str) -> str:
        sid = f"ic{len(self._icons)}"
        self._symbols.append(f'<symbol id="{sid}" viewBox="0 0 16 16">{body}</symbol>')
        return sid

    def _flat(self, textures: list[str]) -> str:
        return self._symbol("".join(f'<use href="#{t}" width="16" height="16"/>' for t in textures))

    def _cube(self, faces: tuple) -> str:
        body = []
        for tex, (matrix, poly), shade in zip(faces, _CUBE_FACES, _CUBE_SHADE):
            body.append(f'<use href="#{tex}" width="16" height="16" transform="matrix({matrix})"/>')
            if shade:
                body.append(f'<polygon points="{poly}" fill="#000" opacity="{shade}"/>')
        return self._symbol("".join(body))

    # -- resolution
    def icon(self, value: Any) -> str | None:
        item = _icon_item(value)
        if not item or self.assets is None:
            return None
        if item not in self._icons:
            self._icons[item] = None  # guards recursion; replaced below
            self._icons[item] = self._build(item)
        return self._icons[item]

    def _build(self, item: str) -> str | None:
        ns, path = _split_id(item)
        sid = self._from_model(f"{ns}:item/{path}", depth=0)
        if sid:
            return sid
        flat = self._texture(f"{ns}:item/{path}")
        if flat:
            return self._flat([flat])
        block = self._texture(f"{ns}:block/{path}")
        return self._cube((block,) * 3) if block else None

    def _from_model(self, ref: str, depth: int) -> str | None:
        """Icon for one model ref: layers, else a cube of its elements, else
        its textures; models that only point elsewhere (overrides, a loader's
        "model") are followed."""
        textures: dict[str, str] = {}
        elements = None
        is_block = "/block/" in f"/{_split_id(ref)[1]}"
        redirects: list[str] = []
        for _step in range(16):
            model = self._json(f"assets/{_split_id(ref)[0]}/models/{_split_id(ref)[1]}.json")
            if model is None:
                break
            for key, value in (model.get("textures") or {}).items():
                if isinstance(value, str):
                    textures.setdefault(key, value)
            if elements is None and isinstance(model.get("elements"), list):
                elements = model["elements"]
            for override in model.get("overrides") or []:
                if isinstance(override, dict) and isinstance(override.get("model"), str):
                    redirects.append(override["model"])
                    break
            parent = model.get("parent")
            if not isinstance(parent, str) or not parent.strip():
                target = model.get("model")  # loader models (e.g. computercraft:turtle)
                if isinstance(target, str) and ":" in target and "." not in target:
                    redirects.insert(0, target)
                break
            pns, ppath = _split_id(parent.strip())
            if ppath.startswith("block/"):
                is_block = True
            if ppath.startswith("builtin/"):
                break
            ref = f"{pns}:{ppath}"

        def resolve(value: str | None) -> str | None:
            seen = set()
            while isinstance(value, str) and value.startswith("#"):
                if value in seen:
                    return None
                seen.add(value)
                value = textures.get(value[1:])
            return value

        layers = [self._texture(resolve(textures[k])) for k in
                  ("layer0", "layer1", "layer2", "layer3", "layer4") if k in textures]
        layers = [t for t in layers if t]
        if layers:
            return self._flat(layers)
        if elements:
            faces = self._faces(elements, resolve)
            if all(faces):
                return self._cube(faces)
        if depth < 3:
            for target in redirects:
                sid = self._from_model(target if ":" in target else f"minecraft:{target}", depth + 1)
                if sid:
                    return sid
        particle = self._texture(resolve("#particle"))
        if is_block:
            return self._cube((particle,) * 3) if particle else None
        # Custom item loaders (Tinkers tools, ...) name their parts instead of layerN.
        parts = [t for t in (self._texture(resolve(v)) for k, v in textures.items()
                             if k != "particle") if t]
        return self._flat(parts) if parts else (self._flat([particle]) if particle else None)

    def _faces(self, elements: list, resolve) -> tuple:
        best: tuple[float, dict] | None = None
        for element in elements:
            if not isinstance(element, dict):
                continue
            start, end = element.get("from"), element.get("to")
            try:
                volume = abs((end[0] - start[0]) * (end[1] - start[1]) * (end[2] - start[2]))
            except (TypeError, IndexError, KeyError):
                continue
            faces = element.get("faces") or {}
            if faces and (best is None or volume > best[0]):
                best = (volume, faces)
        faces = best[1] if best else {}
        any_face = [n for n in ("north", "south", "east", "west", "up", "down") if n in faces]

        def face(*names: str) -> str | None:
            for name in names + tuple(any_face):
                entry = faces.get(name)
                if isinstance(entry, dict):
                    tex = self._texture(resolve(entry.get("texture")))
                    if tex:
                        return tex
            return self._texture(resolve("#particle"))

        return (face("up", "down", "north"), face("north", "south", "east", "west"),
                face("east", "west", "south", "north"))

    # -- names
    def _lang(self, ns: str) -> dict[str, str]:
        if ns not in self._langs:
            merged: dict[str, str] = {}
            for raw in self.assets.read_all(f"assets/{ns}/lang/en_us.json") if self.assets else ():
                try:
                    data = json.loads(raw.decode("utf-8-sig"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue
                if isinstance(data, dict):
                    for key, value in data.items():
                        if isinstance(value, str):
                            merged.setdefault(key, value)
            self._langs[ns] = merged
        return self._langs[ns]

    def name(self, value: Any) -> str:
        """English display name of an item or block id, or "" when unknown."""
        item = _icon_item(value)
        if not item or self.assets is None:
            return ""
        if item not in self._names:
            ns, path = _split_id(item)
            lang = self._lang(ns)
            key = path.replace("/", ".")
            text = lang.get(f"item.{ns}.{key}") or lang.get(f"block.{ns}.{key}") or ""
            self._names[item] = re.sub(r"\u00a7.", "", text).strip()
        return self._names[item]

    # -- output
    def svg(self, value: Any, size: int = 20, cls: str = "ico") -> str:
        sid = self.icon(value)
        if not sid:
            return ""
        return (f'<svg class="{cls}" width="{size}" height="{size}" viewBox="0 0 16 16" '
                f'aria-hidden="true"><use href="#{sid}"/></svg>')

    def stats(self) -> tuple[int, int]:
        return sum(1 for v in self._icons.values() if v), len(self._icons)

    def name_stats(self) -> tuple[int, int]:
        return sum(1 for v in self._names.values() if v), len(self._names)

    def sprite(self) -> str:
        if not self._symbols:
            return ""
        return ('<svg class="icon-sprite" aria-hidden="true" width="0" height="0" '
                'style="position:absolute;width:0;height:0;overflow:hidden">'
                + "".join(self._symbols) + "</svg>")


_NO_ASSETS = ItemAssets(None)


class _NameMap:
    """dict-like view for boundless_book's describe_* helpers (names.get(id, id))."""

    def __init__(self, assets: ItemAssets):
        self.assets = assets

    def get(self, key: str, default: Any = None) -> Any:
        return self.assets.name(key) or default


def _id_note(assets: ItemAssets, ids: list) -> str:
    """The ids behind a named entry, shown after the name ("" if none has a name)."""
    ids = [str(i) for i in ids if isinstance(i, str) and i]
    if not ids or not any(assets.name(i) for i in ids):
        return ""
    shown = ids[:3] + (["…"] if len(ids) > 3 else [])
    return f'<small class="tag-id">{_e(" / ".join(shown))}</small>'



def _e(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _unit(count: int, singular: str, plural: str | None = None) -> str:
    return singular if count == 1 else plural or f"{singular}s"


def _quantity(count: int, singular: str, plural: str | None = None) -> str:
    return f"{count} {_unit(count, singular, plural)}"


def _tag(value: str, icon: str = "", note: str = "") -> str:
    return f'<span class="tag">{icon}{_e(value)}{note}</span>'


def _objective_label(value: Any) -> str:
    if isinstance(value, dict):
        display = value.get("display") or value.get("name")
        if isinstance(display, dict):
            display = display.get("name")
        if display:
            return _json_text(display)
        kind = value.get("type") or value.get("objective") or value.get("id")
        detail = value.get("item") or value.get("entity") or value.get("block")
        return " — ".join(str(x) for x in (kind, detail) if x)
    return _json_text(value)


def _entry_item(value: Any) -> Any:
    """Item an objective/reward is about: its "item", else its first sub-entry's."""
    if not isinstance(value, dict):
        return None
    if value.get("item"):
        return value["item"]
    for child in value.get("objectives") or value.get("rewards") or []:
        item = _entry_item(child)
        if item:
            return item
    return None


def _questlog_entry(value: Any, assets: ItemAssets) -> tuple[str, str]:
    """(label, id note) for one Questlog objective/reward/requirement.

    An author's display name wins; otherwise item entries read
    "Obtain 8x Oak Log" / "2x Electron Tube" with the id shown after it.
    """
    if not isinstance(value, dict):
        return _objective_label(value), ""
    item = value.get("item") if isinstance(value.get("item"), str) else None
    name = assets.name(item) if item else ""
    note = _id_note(assets, [item]) if item else ""
    kind = str(value.get("type") or "")
    if value.get("display") or value.get("name"):
        return _objective_label(value), note
    count = value.get("required_amount", value.get("count"))
    count = count if isinstance(count, int) and not isinstance(count, bool) else None
    if name and kind.endswith(":item_obtain"):
        return f"Obtain {f'{count}x ' if count else ''}{name}", note
    if name and kind.endswith(":item"):
        return f"{count or 1}x {name}", note
    if name:
        return f"{kind.split(':')[-1].replace('_', ' ').capitalize()}: {name}", note
    if kind.endswith(":experience") and isinstance(value.get("experience"), (int, float)):
        return f"{value['experience']} {'levels' if value.get('levels') else 'XP'}", ""
    # Objective/reward variants are extensible: keep a compact JSON fallback.
    return (_objective_label(value)
            or json.dumps(value, ensure_ascii=False, sort_keys=True)), note


def _quest_card(q: dict, icons: ItemAssets | None = None) -> str:
    icons = icons or _NO_ASSETS
    groups = []
    for key, label in (
        ("requirements", "Requirements"), ("objectives", "Objectives"),
        ("failures", "Failure conditions"), ("rewards", "Rewards"),
    ):
        values = q.get(key) or []
        if not values:
            continue
        entries = []
        for value in values:
            text, note = _questlog_entry(value, icons)
            entries.append(_tag(text[:180] or "Entry", icons.svg(_entry_item(value), 16), note))
        groups.append(
            f'<div class="quest-group"><strong>{_e(label)} '
            f'<small>({len(values)})</small></strong><div class="tags">'
            + "".join(entries) + "</div></div>"
        )
    flags = []
    if q["hidden"]:
        flags.append(_tag("Hidden"))
    if q["hide_when_completed"]:
        flags.append(_tag("Hide when completed"))
    desc = q.get("description", "")
    return f"""
    <article class="quest-card" id="quest-{_e(q['id'].replace(':', '-').replace('/', '-'))}">
      <div class="quest-title"><h4>{icons.svg(q.get('icon'), 24)}{_e(q['title'])}</h4><span class="muted">{_e(q['id'])}</span></div>
      {f'<p class="description">{_e(desc)}</p>' if desc else ''}
      <div class="tags">{''.join(flags)}</div>
      {''.join(groups)}
      <details><summary>Source details</summary><pre>{_e(json.dumps(q, indent=2, ensure_ascii=False))}</pre></details>
    </article>"""


def _quests_html(quests: dict, icons: ItemAssets | None = None) -> str:
    icons = icons or _NO_ASSETS
    if not quests.get("total"):
        return ""
    sections = []
    for index, chapter in enumerate(quests["chapters"]):
        cards = "".join(_quest_card(q, icons) for q in chapter["quests"])
        sections.append(f"""
        <details class="chapter"{' open' if index == 0 else ''}>
          <summary class="chapter-head"><span class="chapter-title" role="heading" aria-level="3">{icons.svg(chapter.get('icon'), 22)}{_e(chapter['title'])}</span>
            <span class="muted">{_quantity(len(chapter['quests']), 'quest')}</span></summary>
          {f'<p class="muted">Chapter hidden in-game</p>' if chapter['hidden'] else ''}
          {cards or '<p class="muted">No quests in this chapter.</p>'}
        </details>""")
    return f"""
    <section class="section" id="sec-questlog">
      <div class="section-head"><h2>Questlog</h2>
        <span class="muted">{_quantity(quests['total'], 'quest')} · {_quantity(len(quests['chapters']), 'chapter')}</span></div>
      <p class="muted">Quest definitions from config/questlog. Player progress is stored separately and is not included.</p>
      <h3 class="chapter-list-heading">Chapters</h3>
      {''.join(sections)}
    </section>"""


_BQ_SCALE = 1.25  # on-screen pixels per in-game tree pixel
_BQ_HALF = 15     # half a node (nodes are 30 px, the game's are 32)


def _bq_shape(n: dict) -> str:
    x, y, h = n["x"], n["y"], _BQ_HALF
    shape = "circle" if n["ghost"] else n["shape"]
    if shape == "circle":
        return f'<circle class="bq-shape" cx="{x}" cy="{y}" r="{h}"/>'
    if shape == "diamond":
        d = h + 2
        return (f'<polygon class="bq-shape" points="{x},{y - d} {x + d},{y} '
                f'{x},{y + d} {x - d},{y}"/>')
    rx = 6 if shape == "rounded_square" else 2
    return (f'<rect class="bq-shape" x="{x - h}" y="{y - h}" width="{2 * h}" '
            f'height="{2 * h}" rx="{rx}"/>')


def _bq_edge_path(a: dict, b: dict) -> str:
    """Left-to-right edges curve; any other direction is a straight trimmed line."""
    ax, ay, bx, by = a["x"], a["y"], b["x"], b["y"]
    if bx - ax >= 2 * _BQ_HALF + 8:
        sx, ex = ax + _BQ_HALF + 1, bx - _BQ_HALF - 3
        mid = (sx + ex) / 2
        return f"M{sx},{ay} C{mid:.1f},{ay} {mid:.1f},{by} {ex},{by}"
    dx, dy = bx - ax, by - ay
    length = max((dx * dx + dy * dy) ** 0.5, 1)
    ux, uy = dx / length, dy / length
    trim_a, trim_b = _BQ_HALF + 1, _BQ_HALF + 3
    return (f"M{ax + ux * trim_a:.1f},{ay + uy * trim_a:.1f} "
            f"L{bx - ux * trim_b:.1f},{by - uy * trim_b:.1f}")


def _bq_graph_svg(graph: dict, label: str, uid: str, icons: ItemAssets | None = None) -> str:
    icons = icons or _NO_ASSETS
    nodes = {n["id"]: n for n in graph["nodes"]}
    if not nodes:
        return ""
    labels = graph["labels"]
    xs = [n["x"] for n in nodes.values()]
    ys = [n["y"] for n in nodes.values()]
    xs += [x for _, x, _ in labels] + [x + 7 * len(t) for t, x, _ in labels]
    ys += [y - 6 for _, _, y in labels]
    pad_x, pad_y = 44, 30  # node labels are wider than nodes
    min_x, min_y = min(xs) - pad_x, min(ys) - pad_y
    width = max(xs) - min(xs) + 2 * pad_x
    height = max(ys) - min(ys) + 2 * pad_y + 12  # room for the last row's labels
    marker = f"bq-arrow-{uid}"
    parts = [
        f'<defs><marker id="{marker}" viewBox="0 0 8 8" refX="6" refY="4" '
        'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        '<path d="M0,0 L8,4 L0,8 z" class="bq-arrow"/></marker></defs>'
    ]
    for text, x, y in labels:
        parts.append(f'<text class="bq-sticker" x="{x}" y="{y + 4}">{_e(text)}</text>')
    for edge in graph["edges"]:
        a, b = nodes.get(edge["from"]), nodes.get(edge["to"])
        if not a or not b:
            continue
        parts.append(
            f'<path class="bq-e bq-e-{edge["kind"]}" data-from="{_e(edge["from"])}" '
            f'data-to="{_e(edge["to"])}" d="{_bq_edge_path(a, b)}" '
            f'marker-end="url(#{marker})"/>'
        )
    for n in nodes.values():
        classes = ["bq-n"]
        for flag in ("entry", "origin", "optional"):
            if n[flag]:
                classes.append(flag)
        tip = n["title"]
        if n["ghost"] == "external":
            classes.append("ghost")
            tip += f" — in category {n.get('category') or '?'}"
        elif n["ghost"] == "missing":
            classes += ["ghost", "missing"]
            tip += " — missing quest"
        short = n["title"] if len(n["title"]) <= 12 else n["title"][:11].rstrip() + "…"
        sid = icons.icon(n["icon"])
        face = (f'<use class="bq-ico" href="#{sid}" x="{n["x"] - 10}" y="{n["y"] - 10}" width="20" height="20"/>'
                if sid else
                f'<text class="bq-ini" x="{n["x"]}" y="{n["y"] + 3.5}">{_e(n["initials"])}</text>')
        body = (
            f"<title>{_e(tip)}</title>{_bq_shape(n)}{face}"
            f'<text class="bq-nl" x="{n["x"]}" y="{n["y"] + _BQ_HALF + 11}">{_e(short)}</text>'
        )
        attrs = f'class="{" ".join(classes)}" data-q="{_e(n["id"])}" aria-label="{_e(tip)}"'
        if n["ghost"] == "missing":
            parts.append(f'<g {attrs} tabindex="0">{body}</g>')
        else:
            parts.append(f'<a {attrs} href="#{_e(n["anchor"])}">{body}</a>')
    return (
        f'<div class="bq-graph-wrap"><svg class="bq-graph" role="group" '
        f'aria-label="{_e(label)}" width="{width * _BQ_SCALE:.0f}" '
        f'height="{height * _BQ_SCALE:.0f}" viewBox="{min_x} {min_y} {width} {height}">'
        + "".join(parts) + "</svg></div>"
    )


def _bq_overview_svg(overview: dict, icons: ItemAssets | None = None) -> str:
    """Categories as boxes, layered left to right by cross-category dependencies."""
    cats = overview["categories"]
    order = {cid: i for i, (cid, *_rest) in enumerate(cats)}
    icons = icons or _NO_ASSETS
    parents: dict[str, set] = {cid: set() for cid in order}
    for src, dst, _count, _unlock in overview["links"]:
        if src in order and dst in order and src != dst:
            parents[dst].add(src)
    depth: dict[str, int] = {}

    def level(cid: str, active: frozenset = frozenset()) -> int:
        if cid in depth:
            return depth[cid]
        if cid in active:  # cycle: break it
            return 0
        depth[cid] = 1 + max((level(p, active | {cid}) for p in parents[cid]), default=-1)
        return depth[cid]

    for cid in order:
        level(cid)
    box_w, box_h, col_w, row_h = 176, 40, 236, 58
    rows: Counter = Counter()
    pos = {}
    for cid, *_rest in cats:
        col = depth[cid]
        pos[cid] = (col * col_w, rows[col] * row_h)
        rows[col] += 1
    width = (max(depth.values()) + 1) * col_w - (col_w - box_w) + 24
    height = max(rows.values()) * row_h - (row_h - box_h) + 24
    parts = ['<defs><marker id="bq-arrow-overview" viewBox="0 0 8 8" refX="6" refY="4" '
             'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
             '<path d="M0,0 L8,4 L0,8 z" class="bq-arrow"/></marker></defs>']
    for src, dst, count, unlock in overview["links"]:
        if src not in pos or dst not in pos or src == dst:
            continue
        (ax, ay), (bx, by) = pos[src], pos[dst]
        sx, sy = ax + box_w + 12, ay + box_h / 2 + 12
        ex, ey = bx + 9, by + box_h / 2 + 12
        mid = (sx + ex) / 2
        kind = "bq-e-unlock" if unlock else ""
        title = (f"{count} quest {_unit(count, 'dependency', 'dependencies')}" if count else "")
        if unlock:
            title = (title + " · " if title else "") + "unlocks the tab"
        parts.append(f'<path class="bq-e {kind}" d="M{sx},{sy} C{mid},{sy} {mid},{ey} {ex},{ey}" '
                     f'marker-end="url(#bq-arrow-overview)"><title>{_e(title)}</title></path>')
    for cid, anchor, title, count, icon in cats:
        x, y = pos[cid]
        x, y = x + 12, y + 12
        sid = icons.icon(icon)
        text_x = x + (36 if sid else 10)
        short = title if len(title) <= (20 if sid else 24) else title[:(19 if sid else 23)].rstrip() + "…"
        parts.append(
            f'<a class="bq-cat" href="#{_e(anchor)}"><title>{_e(title)}</title>'
            f'<rect x="{x}" y="{y}" width="{box_w}" height="{box_h}" rx="7"/>'
            + (f'<use href="#{sid}" x="{x + 8}" y="{y + 9}" width="22" height="22"/>' if sid else "")
            + f'<text class="bq-cat-name" x="{text_x}" y="{y + 17}">{_e(short)}</text>'
            f'<text class="bq-cat-count" x="{text_x}" y="{y + 31}">{_quantity(count, "quest")}</text></a>'
        )
    return (f'<div class="bq-graph-wrap"><svg class="bq-overview" role="group" '
            f'aria-label="Links between Boundless categories" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}">' + "".join(parts) + "</svg></div>")


def _bq_ref_tag(ref: dict, current_category: str) -> str:
    title = ref["title"]
    if ref["category"] and ref["category"] != current_category:
        title += f" ({ref['category']})"
    if ref["incompatible"]:
        title = "not " + title
    if ref["missing"]:
        return f'<span class="tag missing">{_e(title)} (missing)</span>'
    return f'<a class="tag" href="#{_e(ref["anchor"])}">{_e(title)}</a>'


def _bq_card(q: dict, show_status: bool = True, icons: ItemAssets | None = None) -> str:
    icons = icons or _NO_ASSETS
    flags = [_tag(flag) for flag in q["flags"]]
    if q["status"] and show_status:
        flags.append(f'<span class="tag bq-status">{_e(q["status"])}</span>')
    if q["type"].lower() not in ("collection", ""):
        flags.append(_tag(f"Type: {q['type']}"))
    groups = []
    deps = "".join(_bq_ref_tag(r, q["category"]) for r in q["deps"])
    groups.append(
        f'<div class="quest-group"><strong>Needs <small>({len(q["deps"])})</small></strong>'
        f'<div class="tags">{deps}</div></div>' if deps else
        '<div class="quest-group"><strong>Entry quest</strong> <small>no dependencies</small></div>'
    )
    bb = _boundless_modules()[0]
    names = _NameMap(icons)
    objectives = [
        (bb.describe_target(t, names),
         [bb.strip_components(i)[0] for i in t["ids"]]
         if t["kind"] in ("item", "submit", "observe") else [])
        for t in q["targets"]
    ]
    # describe_rewards lists item rewards first, in order, then the rest.
    reward_ids = [[bb.strip_components(i)[0] for i in r["ids"]] for r in q["reward_data"]["items"]]
    rewards = list(zip(bb.describe_rewards(q["reward_data"], names),
                       reward_ids + [[]] * 1000))
    for values, label, empty in (
        (objectives, "Objectives", "Completes when unlocked"),
        (rewards, "Rewards", "No rewards"),
    ):
        tags = "".join(
            _tag(text[:180], icons.svg(ids[0] if ids else None, 16), _id_note(icons, ids))
            for text, ids in values
        ) or f'<span class="muted">{empty}</span>'
        groups.append(f'<div class="quest-group"><strong>{label} <small>({len(values)})</small>'
                      f'</strong><div class="tags">{tags}</div></div>')
    if q["unlocks"]:
        unlocks = "".join(_bq_ref_tag(r, q["category"]) for r in q["unlocks"])
        groups.append(f'<div class="quest-group"><strong>Unlocks <small>({len(q["unlocks"])})'
                      f'</small></strong><div class="tags">{unlocks}</div></div>')
    warn = ""
    if q["problems"]:
        warn = '<div class="bq-warn">' + "<br>".join(_e(p) for p in q["problems"]) + "</div>"
    icon = f" · icon {q['icon']}" if isinstance(q["icon"], str) else ""
    return f"""
    <article class="quest-card" id="{_e(q['anchor'])}">
      <div class="quest-title"><h4>{icons.svg(q['icon'], 24)}{q['title_html']}</h4><span class="muted">{_e(q['id'])}</span></div>
      {f'<p class="description">{q["description_html"]}</p>' if q['description_html'] else ''}
      <div class="tags">{''.join(flags)}</div>
      {''.join(groups)}{warn}
      <details><summary>Source details</summary><p class="muted">{_e(q['pack'])}/{_e(q['source'])}{_e(icon)}</p>
        <pre>{_e(json.dumps(q['raw'], indent=2, ensure_ascii=False))}</pre></details>
    </article>"""


_BQ_GRAPH_NOTES = {
    "tree": "Quest tree as laid out in game (tree_x / tree_y).",
    "tree-partial": "Quest tree as laid out in game; quests without tree_x / tree_y were placed automatically.",
    "auto": "List layout in game; this dependency graph is laid out automatically, progression left to right.",
}


def _boundless_html(bq: dict, icons: ItemAssets | None = None) -> str:
    icons = icons or _NO_ASSETS
    if not bq["available"]:
        return """
    <section class="section" id="sec-boundless"><div class="section-head"><h2>Boundless Quests</h2></div>
      <p class="muted">config/boundless/questpacks exists, but the qg-boundless skill's loader
      (a qg-boundless/scripts folder next to this skill, or $QG_BOUNDLESS_SCRIPTS) was not found,
      so the book could not be read.</p>
    </section>"""
    if not bq["total"]:
        return ""
    packs = ", ".join(
        p["name"] + ("" if p["enabled"] else " (disabled)") for p in bq["packs"]
    )
    statuses = "".join(
        f'<span class="tag bq-status">{_e(name)} {count}</span>'
        for name, count in sorted(bq["status_counts"].items())
    )
    problems = ""
    if bq["problems"]:
        problems = ('<div class="bq-problems"><strong>Load problems</strong><ul>'
                    + "".join(f"<li>{_e(p)}</li>" for p in bq["problems"]) + "</ul></div>")
    overview = ""
    if bq["overview"]:
        overview = (
            '<h3 class="chapter-list-heading">Category links</h3>'
            '<p class="muted bq-note">An arrow means quests in one category depend on quests '
            'in another; dashed arrows unlock a category tab.</p>'
            + _bq_overview_svg(bq["overview"], icons)
        )
        if bq["overview"]["standalone"]:
            others = bq["overview"]["standalone"]
            overview += (f'<p class="muted bq-note">{_quantity(len(others), "other category", "other categories")} '
                         f'without cross-category links: {_e(", ".join(others))}.</p>')
    legend = (
        '<div class="bq-legend" aria-hidden="true">'
        '<span><i class="lg-entry"></i>Entry quest</span>'
        '<span><i class="lg-origin"></i>Tree origin</span>'
        '<span><i class="lg-optional"></i>Optional</span>'
        '<span><i class="lg-ghost"></i>Other category</span>'
        '<span><i class="lg-missing"></i>Missing quest</span>'
        '<span><b class="lg-incompat"></b>Incompatible</span></div>'
    )
    # One status shared by every quest is shown once, in the section summary.
    show_status = not (len(bq["status_counts"]) == 1
                       and sum(bq["status_counts"].values()) == bq["total"])
    sections = []
    for index, cat in enumerate(bq["categories"]):
        meta = [_tag(f"Order {cat['order']}"),
                _tag("Tree layout" if cat["layout"] == "tree" else f"{cat['layout'].title()} layout")]
        if cat["auto_complete"]:
            meta.append(_tag("Auto-claim"))
        if cat["exclude_from_all"]:
            meta.append(_tag("Not in All tab"))
        if cat["status"]:
            meta.append(f'<span class="tag bq-status">{_e(cat["status"])}</span>')
        meta.append(_tag(cat["file"]) if cat["file"] else
                    '<span class="tag missing">No category file</span>')
        unlock = ""
        if cat["unlock"]:
            unlock = (f'<p class="bq-note">Tab unlocks after claiming '
                      f'{_bq_ref_tag(cat["unlock"], cat["id"])}</p>')
        graph = ""
        if cat["graph"]:
            graph = (f'<p class="muted bq-note">{_BQ_GRAPH_NOTES[cat["graph"]["mode"]]} '
                     'Hover or focus a quest to trace what it needs and unlocks; click to open it.</p>'
                     + _bq_graph_svg(cat["graph"], f"{cat['title']} quest graph", str(index), icons)
                     + legend)
        groups = []
        for sub in cat["subcategories"]:
            if sub["id"]:
                missing = "" if sub["has_file"] else ' <span class="muted">(no sub-category file)</span>'
                groups.append(f'<h4 class="bq-sub">{_e(sub["title"])}{missing}</h4>')
            groups.extend(_bq_card(q, show_status, icons) for q in sub["quests"])
        sections.append(f"""
        <details class="chapter bq-category" id="{_e(cat['anchor'])}"{' open' if index == 0 else ''}>
          <summary class="chapter-head"><span class="chapter-title" role="heading" aria-level="3">{icons.svg(cat['icon'], 22)}{_e(cat['title'])}</span>
            <span class="muted">{_quantity(cat['count'], 'quest')}</span></summary>
          <div class="tags bq-meta">{''.join(meta)}</div>{unlock}
          {graph}
          {''.join(groups) or '<p class="muted">No quests in this category.</p>'}
        </details>""")
    return f"""
    <section class="section" id="sec-boundless">
      <div class="section-head"><h2>Boundless Quests</h2>
        <span class="muted">{_quantity(bq['total'], 'quest')} · {_quantity(len(bq['categories']), 'category', 'categories')} · {_quantity(bq['subcategory_total'], 'sub-category', 'sub-categories')}</span></div>
      <p class="muted">Quest definitions from config/boundless/questpacks ({_e(packs)}). Player progress is stored separately and is not included.</p>
      {f'<div class="tags">{statuses}</div>' if statuses else ''}
      {problems}{overview}
      <h3 class="chapter-list-heading">Categories</h3>
      {''.join(sections)}
    </section>"""


_BOUNDLESS_CSS = """
.bq-meta{margin:10px 0 4px}.bq-note{font-size:12px;margin:8px 0}.bq-sub{margin:18px 0 2px;color:var(--muted);font-size:12px;letter-spacing:.04em;text-transform:uppercase}
.bq-graph-wrap{overflow:auto;max-height:72vh;margin:8px 0 6px;border:1px solid var(--border);border-radius:8px;background:#0d1015}
.bq-graph-wrap svg{display:block}.bq-arrow{fill:#6b7787}
.bq-e{fill:none;stroke:#6b7787;stroke-width:1.6;transition:opacity .15s,stroke .15s}
.bq-e-incompatible,.bq-e-missing{stroke:#e07a73;stroke-dasharray:5 4}.bq-e-external{stroke:#8aa3c2;stroke-dasharray:3 3}.bq-e-unlock{stroke-dasharray:6 4}
.bq-n{cursor:pointer;transition:opacity .15s}.bq-n:focus{outline:none}
.bq-shape{fill:#232b36;stroke:#8c9aab;stroke-width:1.6}
.bq-n.entry .bq-shape{stroke:var(--accent)}.bq-n.optional .bq-shape{fill:#1a1f26;stroke-dasharray:4 3}.bq-n.origin .bq-shape{stroke:#f3d36b;stroke-width:2.6}
.bq-n.ghost .bq-shape{fill:none;stroke:#8aa3c2;stroke-dasharray:3 3}.bq-n.missing .bq-shape{stroke:#e07a73}
.bq-n:hover .bq-shape,.bq-n:focus .bq-shape,.bq-n.cur .bq-shape{fill:#33404f;stroke:var(--focus);stroke-width:2.6}
.ico{display:inline-block;flex:none;vertical-align:middle}.quest-title h4 .ico,.chapter-title .ico{margin:-4px 8px -4px 0}.tag .ico{margin:-3px 5px -3px -2px}.tag-id{margin-left:7px;color:var(--muted);font:11px ui-monospace,SFMono-Regular,Consolas,monospace}
.bq-ico{pointer-events:none}.bq-ini{fill:#dbe3ea;font:700 10px system-ui,sans-serif;text-anchor:middle;pointer-events:none}
.bq-nl{fill:#aab4bf;font:9px system-ui,sans-serif;text-anchor:middle;pointer-events:none}
.bq-sticker{fill:var(--text);font:600 11px system-ui,sans-serif}
svg.tracing .bq-n:not(.lit),svg.tracing .bq-e:not(.lit){opacity:.14}svg.tracing .bq-e.lit:not(.bq-e-incompatible):not(.bq-e-missing){stroke:var(--accent)}
.bq-cat rect{fill:#232b36;stroke:#8c9aab;stroke-width:1.4}.bq-cat:hover rect,.bq-cat:focus rect{stroke:var(--focus);fill:#2c3644}.bq-cat:focus{outline:none}
.bq-cat-name{fill:var(--text);font:600 12px system-ui,sans-serif}.bq-cat-count{fill:var(--muted);font:11px system-ui,sans-serif}
.bq-legend{display:flex;flex-wrap:wrap;gap:4px 14px;color:var(--muted);font-size:12px;margin:0 0 10px}
.bq-legend i{display:inline-block;width:12px;height:12px;margin-right:5px;vertical-align:-2px;border:1.6px solid #8c9aab;border-radius:2px;background:#232b36}
.bq-legend .lg-entry{border-color:var(--accent)}.bq-legend .lg-origin{border:2.4px solid #f3d36b}.bq-legend .lg-optional{border-style:dashed;background:none}
.bq-legend .lg-ghost{border:1.6px dashed #8aa3c2;border-radius:50%;background:none}.bq-legend .lg-missing{border:1.6px dashed #e07a73;border-radius:50%;background:none}
.bq-legend b{display:inline-block;width:18px;margin-right:5px;vertical-align:3px;border-top:2px dashed #e07a73}
a.tag{text-decoration:none}a.tag:hover{border-color:var(--accent);color:var(--text)}.tag.missing{color:var(--danger);border-color:#7a3b3b}
.tag.bq-status{background:#1f2c3a;border-color:#38506a;color:#b9d4ee;text-transform:capitalize}
.bq-problems{border:1px solid #7a3b3b;background:#2a1a1c;border-radius:9px;padding:10px 14px;margin:12px 0}.bq-problems li{color:var(--danger)}
.bq-warn{color:#f3d36b;font-size:12px;margin-top:8px}.quest-card.bq-flash{outline:2px solid var(--accent);outline-offset:4px;border-radius:4px}
"""

_BOUNDLESS_JS = """
(()=>{
 document.querySelectorAll('svg.bq-graph').forEach(svg=>{
  const edges=[...svg.querySelectorAll('.bq-e')],nodes=[...svg.querySelectorAll('.bq-n')];
  const up={},down={};
  edges.forEach(e=>{const f=e.dataset.from,t=e.dataset.to;(down[f]=down[f]||[]).push(t);(up[t]=up[t]||[]).push(f);});
  const walk=(start,map)=>{const seen=new Set([start]),stack=[start];
   while(stack.length){(map[stack.pop()]||[]).forEach(n=>{if(!seen.has(n)){seen.add(n);stack.push(n);}});}return seen;};
  const show=id=>{const before=walk(id,up),after=walk(id,down);svg.classList.add('tracing');
   nodes.forEach(n=>{n.classList.toggle('lit',before.has(n.dataset.q)||after.has(n.dataset.q));n.classList.toggle('cur',n.dataset.q===id);});
   edges.forEach(e=>e.classList.toggle('lit',(before.has(e.dataset.from)&&before.has(e.dataset.to))||(after.has(e.dataset.from)&&after.has(e.dataset.to))));};
  const clear=()=>{svg.classList.remove('tracing');nodes.forEach(n=>n.classList.remove('lit','cur'));edges.forEach(e=>e.classList.remove('lit'));};
  nodes.forEach(n=>{n.addEventListener('mouseenter',()=>show(n.dataset.q));n.addEventListener('focus',()=>show(n.dataset.q));
   n.addEventListener('mouseleave',clear);n.addEventListener('blur',clear);});
 });
 function reveal(){
  const id=decodeURIComponent(location.hash.slice(1));if(!id.startsWith('bq-'))return;
  const el=document.getElementById(id);if(!el)return;
  if(el.tagName==='DETAILS')el.open=true;
  for(let d=el.parentElement&&el.parentElement.closest('details');d;d=d.parentElement&&d.parentElement.closest('details'))d.open=true;
  el.scrollIntoView({block:'start'});
  if(el.classList.contains('quest-card')){el.classList.add('bq-flash');setTimeout(()=>el.classList.remove('bq-flash'),1600);}
 }
 window.addEventListener('hashchange',reveal);
 document.addEventListener('click',e=>{const a=e.target.closest('a[href^="#bq-"]');if(a&&a.getAttribute('href')===location.hash)setTimeout(reveal,0);});
 if(location.hash)reveal();
})();
"""


def _kubejs_html(kubejs: dict) -> str:
    if not (kubejs["folders"] or kubejs["data"] or kubejs["assets"]):
        return ""
    cards = []
    for folder in kubejs["folders"]:
        signals = " ".join(
            _tag(f"{name} ×{count}")
            for name, count in folder["signals"].most_common(8)
        )
        file_list = "".join(f"<li>{_e(name)}</li>" for name in folder["files"][:100])
        if len(folder["files"]) > 100:
            file_list += f"<li>… {len(folder['files']) - 100} more files</li>"
        cards.append(f"""
        <article class="card"><h3>{_e(folder['folder'])}</h3>
          <p class="muted">{_quantity(len(folder['files']), 'file')} · {_quantity(folder['lines'], 'line')}</p>
          <div class="tags">{signals}</div><details><summary>Files</summary><ul>{file_list}</ul></details>
        </article>""")
    for kind in ("data", "assets"):
        for ns in kubejs[kind]:
            kinds = " ".join(_tag(f"{k} ×{v}") for k, v in ns["kinds"].most_common(8))
            cards.append(f"""
            <article class="card"><h3>kubejs/{kind}/{_e(ns['namespace'])}</h3>
              <p class="muted">{_quantity(ns['files'], 'file')}</p><div class="tags">{kinds}</div>
            </article>""")
    return f"""
    <section class="section" id="sec-kubejs"><div class="section-head"><h2>KubeJS</h2></div>
      <div class="grid">{''.join(cards)}</div></section>"""


def build_html(
    source: str | Path,
    output: str | Path | None = None,
    *,
    source_type: str = "auto",
    icons: bool = True,
    asset_paths: list[Path] | None = None,
    mods_dir: Path | None = None,
    vanilla_jar: Path | None = None,
    info: dict | None = None,
) -> str:
    """Build the report and optionally write it to ``output``.

    ``icons`` embeds item icons read from mod jars and the vanilla client jar
    (see find_asset_layers); ``asset_paths`` adds jars, folders of jars or
    assets folders ahead of them. ``info``, when given, receives icon stats.
    """
    data = detect_source(source, source_type)
    root = data["root"]
    cfg = config_root(data)
    quests = read_questlog(cfg)
    boundless = read_boundless(cfg)
    kubejs = read_kubejs(cfg)

    assets = None
    sprite = _NO_ASSETS
    icon_source = "icons off"
    if icons:
        layers, icon_source = find_asset_layers(data, asset_paths, mods_dir=mods_dir,
                                                vanilla_jar=vanilla_jar)
        assets = _Assets(layers)
        sprite = ItemAssets(assets)
    try:
        questlog_html = _quests_html(quests, sprite)
        boundless_html = _boundless_html(boundless, sprite)
    finally:
        if assets:
            assets.close()
    resolved, requested = sprite.stats()
    named, looked_up = sprite.name_stats()
    if info is not None:
        info.update({"icons_resolved": resolved, "icons_requested": requested,
                     "names_resolved": named, "names_requested": looked_up,
                     "icon_source": icon_source})
    mods = data["mods"]

    grouped: dict[str, list[dict]] = {}
    for mod in mods:
        grouped.setdefault(mod["category"], []).append(mod)
    categories = [c for c in CAT_ORDER if c in grouped]
    categories += sorted(c for c in grouped if c not in categories)

    enabled = sum(bool(m["enabled"]) for m in mods)
    disabled = len(mods) - enabled
    state_on_label = "Included by default" if data["kind"] == "packwiz" else "Installed"
    state_off_label = "Off by default" if data["kind"] == "packwiz" else "Not installed"
    has_questlog = bool(quests["total"])
    has_boundless = bool(boundless["total"]) or not boundless["available"]
    quest_stats = "".join(
        f'<span><strong>{count}</strong> {label} {_unit(count, "quest")}</span>'
        for count, label, shown in (
            (quests["total"], "Questlog", has_questlog),
            (boundless["total"], "Boundless", bool(boundless["total"])),
        ) if shown
    ) or '<span><strong>0</strong> quests</span>'
    stats = f"""
      <div class="stats" aria-label="Pack summary">
        <span><strong>{len(mods)}</strong> {_unit(len(mods), 'mod')}</span>
        <span><strong>{enabled}</strong> {state_on_label}</span>
        <span><strong>{disabled}</strong> {state_off_label}</span>
        <span><strong>{len(categories)}</strong> categories</span>
        {quest_stats}
      </div>"""

    filters = ['<button type="button" class="filter active" data-filter="all" aria-pressed="true">All</button>']
    mobile_filter_options = ['<option value="all">All categories</option>']
    toc = ['<a href="#top">Back to top</a>']
    has_kubejs = bool(kubejs["folders"] or kubejs["data"] or kubejs["assets"])
    report_menu_links = ['<a href="#top"><span>Overview</span><small>Pack summary</small></a>',
                         '<a href="#mod-sections"><span>All mods</span><small>Every category</small></a>']
    category_menu_links = []
    mobile_quick_links = ['<a class="mobile-quick-link" href="#top">Top</a>',
                          '<a class="mobile-quick-link" href="#mod-sections">Mods</a>']
    if has_questlog:
        toc.append(f'<a href="#sec-questlog">Questlog ({quests["total"]})</a>')
        report_menu_links.append(f'<a href="#sec-questlog"><span>Questlog</span><small>{_quantity(quests["total"], "quest")}</small></a>')
        mobile_quick_links.append('<a class="mobile-quick-link" href="#sec-questlog">Questlog</a>')
    if has_boundless:
        toc.append(f'<a href="#sec-boundless">Boundless ({boundless["total"]})</a>')
        report_menu_links.append(f'<a href="#sec-boundless"><span>Boundless</span><small>{_quantity(boundless["total"], "quest")}</small></a>')
        mobile_quick_links.append('<a class="mobile-quick-link" href="#sec-boundless">Boundless</a>')
    if has_kubejs:
        toc.append('<a href="#sec-kubejs">KubeJS</a>')
        report_menu_links.append('<a href="#sec-kubejs"><span>KubeJS</span><small>Scripts and data</small></a>')
        mobile_quick_links.append('<a class="mobile-quick-link" href="#sec-kubejs">KubeJS</a>')
    mod_sections = []
    for category in categories:
        items = sorted(grouped[category], key=lambda m: m["name"].casefold())
        filters.append(
            f'<button type="button" class="filter" data-filter="{_e(category)}" aria-pressed="false">{_e(category)} ({len(items)})</button>'
        )
        mobile_filter_options.append(
            f'<option value="{_e(category)}">{_e(category)} ({len(items)})</option>'
        )
        slug = re.sub(r"[^a-z0-9]+", "-", category.lower()).strip("-")
        category_menu_links.append(
            f'<a href="#sec-{slug}"><span>{_e(category)}</span><small>{_quantity(len(items), "mod")}</small></a>'
        )
        cards = []
        for mod in items:
            status_label = (
                ("Included by default" if mod["enabled"] else "Off by default")
                if data["kind"] == "packwiz"
                else ("Installed" if mod["enabled"] else "Not installed")
            )
            tags = [
                _tag(mod["version"]) if mod["version"] else "",
                _tag(f"Runs on {mod['side']}"),
                _tag("Optional") if mod["optional"] else "",
                _tag(mod["source"]) if mod["source"] else "",
            ]
            authors = ", ".join(map(str, mod.get("authors") or []))
            search = " ".join((mod["name"], mod["file"], mod["modid"], authors)).lower()
            cards.append(f"""
            <article class="mod-card" data-cat="{_e(category)}" data-search="{_e(search)}">
              <div class="mod-main">
                <div class="card-head"><h3>{_e(mod['name'])}</h3>
                  <span class="status {'on' if mod['enabled'] else 'off'}">{status_label}</span></div>
                {f'<p class="description">{_e(mod["description"][:240])}</p>' if mod['description'] else ''}
                {f'<p class="mod-authors">{_e(authors)}</p>' if authors else ''}
              </div>
              <div class="mod-meta"><div class="tags">{''.join(tags)}</div>
                <code>{_e(mod['file'])}</code></div>
            </article>""")
        mod_sections.append(f"""
        <section class="section mod-section" id="sec-{slug}" data-section="{_e(category)}">
          <div class="section-head"><h2>{_e(category)}</h2><span class="muted">{_quantity(len(items), 'mod')}</span></div>
          <div class="mod-list">{''.join(cards)}</div>
        </section>""")

    meta = [
        f"<span>Minecraft: <b>{_e(data['mc'])}</b></span>",
        f"<span>Loader: <b>{_e(data['loader'])} {_e(data['loader_version'])}</b></span>",
        f"<span>Source: <b>{_e(data['kind'])}</b></span>",
        f"<span>Folder: <b>{_e(root.name)}</b></span>",
    ]
    if data.get("version"):
        meta.append(f"<span>Pack version: <b>{_e(data['version'])}</b></span>")
    if data.get("author"):
        meta.append(f"<span>Author: <b>{_e(data['author'])}</b></span>")

    mobile_footer = f"""
    <nav class="mobile-footer" aria-label="Quick section navigation">
      <div class="mobile-nav">
        {''.join(mobile_quick_links)}
        <details class="mobile-section-menu">
          <summary aria-label="Open section menu">Menu</summary>
            <div class="mobile-menu-panel">
            <h2>Go to section</h2>
            <section class="mobile-menu-group"><h3>Report</h3>
              <div class="mobile-menu-links">{''.join(report_menu_links)}</div>
            </section>
            <section class="mobile-menu-group"><h3>Mod categories</h3>
              <div class="mobile-menu-links">{''.join(category_menu_links)}</div>
            </section>
          </div>
        </details>
      </div>
    </nav>"""
    mobile_nav_items = len(mobile_quick_links) + 1
    footer_quests = "".join(
        f" · {_quantity(count, label)}" for count, label in (
            (quests["total"], "Questlog quest"), (boundless["total"], "Boundless quest"),
        ) if count
    )

    document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(data['name'])} — Pack Report</title>
<style>
:root{{--bg:#111419;--surface:#1a1f26;--surface-raised:#202731;--border:#343c47;--text:#edf1f4;--muted:#aab4bf;--accent:#a7d6a5;--accent-ink:#17231b;--focus:#c2e6bf;--danger:#ffb1ad;color-scheme:dark}}
*{{box-sizing:border-box}}html{{scroll-behavior:smooth;scroll-padding-top:150px}}body{{margin:0;padding:32px 24px 64px;background:var(--bg);color:var(--text);font:14px/1.55 system-ui,sans-serif}}
.wrap{{max-width:1320px;margin:auto}}header{{padding:26px 0 18px;border-bottom:1px solid var(--border);margin-bottom:20px}}
h1{{font-size:32px;line-height:1.15;letter-spacing:-.025em;margin:0 0 8px}}h2{{font-size:20px;letter-spacing:-.015em;margin:0}}h3{{font-size:15px;line-height:1.35;margin:0}}h4{{font-size:14px;margin:0}}
.intro{{max-width:72ch;margin:0;color:var(--muted)}}
.meta,.tags,.toc,.filters,.stats,.card-head,.section-head,.chapter-head{{display:flex;align-items:center;flex-wrap:wrap;gap:8px}}
.meta{{margin-top:18px;color:var(--muted);gap:6px 20px;font-size:12px}}
.meta b{{color:var(--text);font-weight:600}}.stats{{gap:8px 0;margin:16px 0 22px;padding:12px 0;border-top:1px solid var(--border);border-bottom:1px solid var(--border);color:var(--muted);font-size:12px}}
.stats>span{{padding:0 15px;border-left:1px solid var(--border)}}.stats>span:first-child{{padding-left:0;border-left:0}}.stats strong{{font-size:15px;color:var(--text);font-variant-numeric:tabular-nums;margin-right:3px}}
.toolbar{{position:sticky;top:0;z-index:5;background:var(--bg);padding:10px 0 6px;border-bottom:1px solid var(--border)}}
.search-wrap{{position:relative}}.search-label{{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}}
input{{width:100%;padding:11px 14px;background:var(--surface);border:1px solid var(--border);border-radius:8px;color:var(--text);font:inherit;font-size:15px}}
input::placeholder{{color:#aab4bf}}.filter-label{{margin:8px 0 -4px;color:var(--muted);font-size:12px;font-weight:600}}.mobile-filter-label,.mobile-filter-select{{display:none}}button,a,input,select{{-webkit-tap-highlight-color:transparent}}button:focus-visible,a:focus-visible,input:focus-visible,select:focus-visible,summary:focus-visible{{outline:3px solid var(--focus);outline-offset:3px}}
.toc,.filters{{margin:10px 0;overflow-x:auto;flex-wrap:nowrap;scrollbar-color:#58616e transparent;scrollbar-width:thin;padding:3px 2px 6px}}
.toc a,.filter{{white-space:nowrap;color:#d4dce4;background:var(--surface);border:1px solid var(--border);border-radius:999px;padding:7px 11px;text-decoration:none;font:inherit;font-size:12px;line-height:1.2}}
.toc a:hover,.filter:hover{{background:var(--surface-raised);border-color:#65717f;color:var(--text)}}.toc a[aria-current="location"],.mobile-quick-link[aria-current="location"],.mobile-menu-links a[aria-current="location"]{{border-color:var(--accent);color:var(--accent)}}.filter{{cursor:pointer}}.filter.active{{background:var(--accent);border-color:var(--accent);color:var(--accent-ink);font-weight:700}}
.result-count{{color:var(--muted);font-size:12px;margin:0 0 3px}}.section{{margin:28px 0;scroll-margin-top:145px}}#mod-sections{{scroll-margin-top:145px}}.section-head{{justify-content:space-between;gap:8px;margin-bottom:12px}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:10px}}.card{{padding:14px;min-width:0;border:1px solid var(--border);border-radius:9px;background:var(--surface)}}.card h3{{overflow-wrap:anywhere}}
.mod-list{{border:1px solid var(--border);border-radius:10px;overflow:hidden;background:var(--surface)}}
.mod-card{{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(240px,.9fr);align-items:center;gap:16px;padding:13px 15px;min-width:0}}
.mod-card+.mod-card{{border-top:1px solid var(--border)}}.mod-card:hover{{background:var(--surface-raised)}}.card-head{{justify-content:space-between;align-items:flex-start;gap:12px}}
.mod-main,.mod-meta{{min-width:0}}.mod-meta code{{display:block;margin-top:7px}}.description{{color:var(--muted);font-size:12px;white-space:pre-wrap;overflow-wrap:anywhere;margin:6px 0 0}}
.mod-authors{{color:var(--muted);font-size:12px;margin:5px 0 0}}.tags{{gap:5px}}.tag{{display:inline-block;background:#28313b;border:1px solid #3b4653;color:#d4dde5;padding:4px 8px;border-radius:5px;font-size:12px;overflow-wrap:anywhere}}
.status{{font-size:12px;font-weight:700;white-space:nowrap}}.status.on{{color:#b4e6af}}.status.off{{color:var(--danger)}}
code,pre{{font:12px/1.5 ui-monospace,SFMono-Regular,Consolas,monospace;color:#b8c2cc;overflow-wrap:anywhere}}.chapter{{margin:10px 0;padding:0 14px;border:1px solid var(--border);border-radius:9px;background:var(--surface)}}
.chapter-head{{justify-content:space-between;gap:12px;padding:13px 0;list-style:none;cursor:pointer}}.chapter-head::-webkit-details-marker{{display:none}}.chapter-head::after{{content:'+';font-size:18px;color:var(--muted);margin-left:auto}}.chapter[open]>.chapter-head::after{{content:'−'}}
.chapter[open]>.chapter-head{{border-bottom:1px solid var(--border);margin-bottom:3px}}.chapter-title{{color:var(--text);font-size:15px;font-weight:650;line-height:1.35}}.chapter-list-heading{{margin:18px 0 8px;font-size:15px}}.chapter>p{{font-size:12px}}
.quest-card{{padding:12px 0;border-bottom:1px solid var(--border)}}.quest-card:last-child{{border-bottom:0}}.quest-title{{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap}}
.quest-group{{margin-top:9px}}.quest-group>strong{{font-size:12px}}.quest-group small{{color:var(--muted)}}
details:not(.chapter){{margin-top:9px}}details:not(.chapter)>summary{{cursor:pointer;color:var(--muted);font-size:12px}}pre{{white-space:pre-wrap;max-height:300px;overflow:auto;background:#131820;padding:12px;border-radius:7px}}
ul{{padding-left:20px}}li{{font:12px ui-monospace,SFMono-Regular,Consolas,monospace;color:var(--muted);margin:4px 0}}
.quest-group small,.mobile-menu-links small{{font-size:12px}}.empty-state{{padding:14px;margin:0;color:var(--muted);font-size:13px}}.hidden{{display:none!important}}footer{{color:var(--muted);font-size:12px;margin-top:34px;padding-top:14px;border-top:1px solid var(--border)}}
 .mobile-footer{{display:none}}
@media(max-width:760px){{body{{padding:20px 14px 120px}}header{{padding:18px 0 14px}}h1{{font-size:27px}}.mod-card{{grid-template-columns:1fr;gap:8px}}.mod-meta code{{margin-top:5px}}.stats>span{{padding:0 10px}}html{{scroll-padding-top:190px}}.section,#mod-sections{{scroll-margin-top:190px}}.filter-label,.filters,.toc{{display:none}}.mobile-filter-label{{display:block;margin:10px 0 4px;color:var(--muted);font-size:12px;font-weight:600}}.mobile-filter-select{{display:block;width:100%;min-height:44px;padding:8px 12px;border:1px solid var(--border);border-radius:8px;background:var(--surface);color:var(--text);font:inherit}}.mobile-footer{{display:block;position:fixed;inset:auto 0 0;z-index:20;margin:0;padding:8px max(12px,env(safe-area-inset-right)) calc(8px + env(safe-area-inset-bottom)) max(12px,env(safe-area-inset-left));border-top:1px solid rgba(170,180,191,.22);background:rgba(17,20,25,.88);-webkit-backdrop-filter:blur(18px) saturate(140%);backdrop-filter:blur(18px) saturate(140%)}}.mobile-nav{{display:grid;grid-template-columns:repeat({mobile_nav_items},minmax(0,1fr));align-items:center;gap:3px;max-width:560px;margin:0 auto}}.mobile-quick-link,.mobile-section-menu>summary{{display:flex;align-items:center;justify-content:center;min-height:44px;padding:0 5px;border:1px solid transparent;border-radius:8px;color:#d4dce4;text-decoration:none;text-align:center;white-space:nowrap;font:650 12px/1.2 system-ui,sans-serif}}.mobile-quick-link:hover,.mobile-section-menu>summary:hover,.mobile-section-menu[open]>summary{{background:rgba(255,255,255,.07);color:var(--text)}}.mobile-section-menu{{position:static;margin:0}}.mobile-section-menu>summary{{list-style:none;cursor:pointer}}.mobile-section-menu>summary::-webkit-details-marker{{display:none}}.mobile-menu-panel{{position:absolute;left:12px;right:12px;bottom:calc(100% + 8px);max-height:min(64vh,480px);overflow:auto;padding:14px;border:1px solid var(--border);border-radius:13px;background:var(--surface-raised);-webkit-backdrop-filter:blur(24px) saturate(140%);backdrop-filter:blur(24px) saturate(140%);box-shadow:0 12px 36px rgba(0,0,0,.42)}}.mobile-menu-panel h2{{font-size:15px;margin:0 0 10px}}.mobile-menu-group+.mobile-menu-group{{margin-top:14px;padding-top:12px;border-top:1px solid var(--border)}}.mobile-menu-group h3{{margin:0 0 7px;color:var(--muted);font-size:12px;letter-spacing:.04em;text-transform:uppercase}}.mobile-menu-links{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:5px}}.mobile-menu-links a{{display:flex;align-items:center;justify-content:space-between;gap:8px;min-height:44px;padding:8px 9px;border:1px solid var(--border);border-radius:7px;color:var(--text);text-decoration:none;font-size:12px}}.mobile-menu-links a:hover{{background:var(--surface-raised)}}.mobile-menu-links small{{color:var(--muted);font-size:12px;text-align:right}}}}
@media(max-width:420px){{.mobile-nav{{display:flex;justify-content:space-around;gap:4px}}.mobile-quick-link[href="#top"],.mobile-quick-link[href="#sec-kubejs"]{{display:none}}.mobile-quick-link,.mobile-section-menu{{flex:1;min-width:44px}}}}
@media(max-width:260px){{.mobile-quick-link{{display:none}}.mobile-section-menu{{flex:1}}}}
@media(max-width:480px){{body{{padding:16px 11px 120px}}.stats{{gap:7px 0}}.stats>span{{font-size:12px;padding:0 7px}}.stats strong{{font-size:13px}}.toc a,.filter{{padding:7px 9px}}}}
{_BOUNDLESS_CSS}
@media(prefers-reduced-motion:reduce){{html{{scroll-behavior:auto}}*,*::before,*::after{{scroll-behavior:auto!important;transition:none!important}}}}
</style></head><body>
{mobile_footer}
<main class="wrap" id="top">
<header><h1>{_e(data['name'])}</h1><p class="intro">{_e(data.get('description') or 'Modpack contents, quest books and KubeJS scripts.')}</p>
<div class="meta">{''.join(meta)}</div></header>
{stats}
<div class="toolbar"><div class="search-wrap"><label class="search-label" for="search">Search mods by name, ID, author or filename</label><input id="search" type="search" placeholder="Search mods by name, ID, author or filename…" autocomplete="off"></div>
<p class="filter-label">Filter mods by category</p>
<div class="filters" id="filters" role="group" aria-label="Filter mods by category">{''.join(filters)}</div>
<label class="mobile-filter-label" for="mobile-category-filter">Filter mods by category</label>
<select class="mobile-filter-select" id="mobile-category-filter">{''.join(mobile_filter_options)}</select>
<p class="result-count" id="result-count" aria-live="polite">Showing {len(mods)} mods</p></div>
<nav class="toc" aria-label="Jump to section">{''.join(toc)}</nav>
<div id="mod-sections">{''.join(mod_sections)}</div>
<p class="empty-state hidden" id="empty-results" role="status">No mods match this filter. Try another category or search term.</p>
{questlog_html}
{boundless_html}
{_kubejs_html(kubejs)}
<footer>Generated locally · {_quantity(len(mods), 'mod')}{footer_quests}{f' · {resolved} of {_quantity(requested, "item icon")} ({_e(icon_source)})' if requested else ''}</footer>
{sprite.sprite()}
</main>
<script>
const search=document.getElementById('search');
const buttons=[...document.querySelectorAll('.filter')];
const cards=[...document.querySelectorAll('.mod-card')];
const sections=[...document.querySelectorAll('.mod-section')];
const count=document.getElementById('result-count');
const emptyResults=document.getElementById('empty-results');
const categorySelect=document.getElementById('mobile-category-filter');
let category='all';
function apply(){{
 const q=search.value.trim().toLowerCase();
 let visible=0;
 cards.forEach(card=>{{
  const show=(category==='all'||card.dataset.cat===category)&&(!q||card.dataset.search.includes(q));
  card.classList.toggle('hidden',!show);if(show)visible++;
 }});
 sections.forEach(section=>{{
  const sectionVisible=!!section.querySelector('.mod-card:not(.hidden)');
  section.classList.toggle('hidden',!sectionVisible);
 }});
 emptyResults.classList.toggle('hidden',visible!==0);
 count.textContent=`Showing ${{visible}} of {len(mods)} mods`;
}}
function setCategory(value,scrollToResults=false){{
 category=value;
 buttons.forEach(button=>{{
  const active=button.dataset.filter===value;
  button.classList.toggle('active',active);button.setAttribute('aria-pressed',String(active));
 }});
 categorySelect.value=value;apply();
 if(scrollToResults){{
  const target=sections.find(section=>!section.classList.contains('hidden'));
  if(target){{setCurrentSection(target.id,true);target.scrollIntoView({{block:'start'}});}}
 }}
}}
buttons.forEach(button=>button.addEventListener('click',()=>setCategory(button.dataset.filter,true)));
categorySelect.addEventListener('change',()=>setCategory(categorySelect.value,true));
search.addEventListener('input',apply);
const mobileMenu=document.querySelector('.mobile-section-menu');
document.querySelectorAll('.mobile-footer a[href^="#"]').forEach(link=>link.addEventListener('click',()=>{{
 const target=document.getElementById(link.hash.slice(1));
 const hadFilters=Boolean(search.value)||category!=='all';
 if(hadFilters&&(target?.classList.contains('hidden')||link.hash==='#mod-sections')){{
  const sectionName=link.querySelector('span')?.textContent||link.textContent.trim();
  search.value='';setCategory('all');
  count.textContent=`Filters cleared to show ${{sectionName}}. ${{count.textContent}}`;
 }}
 if(mobileMenu)mobileMenu.open=false;
}}));
document.addEventListener('keydown',event=>{{
 if(event.key==='Escape'&&mobileMenu?.open){{mobileMenu.open=false;mobileMenu.querySelector('summary').focus();}}
}});
const navigationLinks=[...document.querySelectorAll('.toc a[href^="#"],.mobile-footer a[href^="#"]')];
function setCurrentSection(id,isMod=false){{
 navigationLinks.forEach(link=>{{
  const current=link.hash===`#${{id}}`||(isMod&&link.hash==='#mod-sections');
  if(current)link.setAttribute('aria-current','location');
  else link.removeAttribute('aria-current');
 }});
}}
if('IntersectionObserver' in window){{
 const observer=new IntersectionObserver(entries=>{{
  const current=entries.filter(entry=>entry.isIntersecting&&!entry.target.classList.contains('hidden'))
   .sort((a,b)=>a.boundingClientRect.top-b.boundingClientRect.top)[0];
  if(!current)return;
  if(current.target.tagName==='HEADER')setCurrentSection('top');
  else setCurrentSection(current.target.id,current.target.classList.contains('mod-section'));
 }},{{rootMargin:'-15% 0px -65% 0px',threshold:0}});
 document.querySelectorAll('header,.mod-section,#sec-questlog,#sec-boundless,#sec-kubejs').forEach(section=>observer.observe(section));
}}
</script>
<script>{_BOUNDLESS_JS}</script></body></html>"""

    if output is not None:
        Path(output).expanduser().write_text(document, encoding="utf-8")
    return document


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Build a Packwiz/instance HTML report")
    parser.add_argument("source", type=Path, help="Packwiz root or installed instance")
    parser.add_argument("-o", "--output", type=Path, default=Path("pack-report.html"))
    parser.add_argument("--source-type", choices=("auto", "packwiz", "riven", "instance"), default="auto")
    parser.add_argument("--no-icons", action="store_true",
                        help="do not read game assets (no item icons or names; ids only)")
    parser.add_argument("--assets", type=Path, action="append", default=[], metavar="PATH",
                        help="extra icon source ahead of the found ones: a jar, a mods/ folder "
                             "or an assets folder (repeatable)")
    parser.add_argument("--mods-dir", type=Path, metavar="DIR",
                        help="folder of the pack's mod jars for icons and names (default: the "
                             "source's mods/, else the Prism <pack>-dev instance or a staged instance)")
    parser.add_argument("--vanilla-jar", type=Path, metavar="JAR",
                        help="vanilla client jar (default: found in Prism's libraries or ~/.minecraft)")
    args = parser.parse_args()
    stats: dict = {}
    build_html(args.source, args.output, source_type=args.source_type,
               icons=not args.no_icons, asset_paths=args.assets, mods_dir=args.mods_dir,
               vanilla_jar=args.vanilla_jar, info=stats)
    print(f"Wrote {args.output}")
    if stats.get("icons_requested"):
        print(f"Icons: {stats['icons_resolved']}/{stats['icons_requested']} items, "
              f"names: {stats['names_resolved']}/{stats['names_requested']} "
              f"({stats['icon_source']})")
    elif not args.no_icons:
        print(f"Icons: none embedded ({stats.get('icon_source', '')})")
