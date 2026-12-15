#!/usr/bin/env python3
"""Stage a Riven pack into a normal game instance so the quest skills can scan it.

A Riven pack holds `riven.json` (pinned content + hashes) and `overrides/` (configs/data) - no
mod jars. `pack_graph.py` needs the jars, so this script:

  1. reads `riven.json` for pack facts and the mod list (stdlib json only);
  2. runs `riven export riven --out <stage>/<id>.riven --json` in the pack;
  3. runs `riven install <file> --dir <stage>/instance --side <side> --headless --json` to
     download and hash-verify every file into a plain game folder;
  4. checks every content entry that applies to the staged side is present in the instance
     (missing ones are `unresolved`);
  5. writes `riven_manifest.json` (with the riven.json / overrides signatures) and prints the
     staged instance directory (last stdout line).

Sides: riven 1.3.2 only installs `client` or `server`. `--side both` (the default) installs the
client side into the instance, which already holds every `both` and `client` entry. Only when
riven.json has `server`-only content entries is the server side installed as well, into a
throw-away sibling dir (`<stage>/server-instance`); just those entries' files are copied into the
instance at the same paths and the sibling is removed (two installs into one dir would make
riven prune the other side's files). The manifest records `side` (requested) and
`install_sides` (what was actually installed). `--side client|server` installs just that side.

Reuse: `--reuse-stage` reuses the staged instance only when the manifest's `signature`
(sha256 of riven.json), `overrides_signature` (overrides/ files), `side` and a clean install
all match the pack now; otherwise the pack is restaged. `mods_signature(root)` is the
graph-freshness signature (callers compare it with the graph's `riven.signature`).

Usage:
    python3 riven_resolve.py <pack-dir | riven.json> [--side both|client|server]
        [--stage DIR] [--riven PATH] [--reuse-stage]

Exit codes: 0 ok, 1 partial (install reported problems but stage exists), 2 setup/usage error.
Nothing from the pack is executed. Downloads and hash verification are Riven's job; this script
only parses JSON and runs fixed argv lists.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

SIDES = ("both", "client", "server")
COPY_IGNORE = (".git", ".questgen", "__pycache__", "dist", "exports", ".riven")


class RivenError(Exception):
    """Setup/usage problem; the message is shown to the user as-is."""


def _need():
    # stdlib only
    return


def find_pack_root(target, search_up=2):
    """Directory holding riven.json for `target` (file, pack dir, or a dir up to
    `search_up` levels below it), else None."""
    p = Path(target).expanduser()
    if p.is_file():
        return p.parent if p.name == "riven.json" else None
    p = p.resolve()
    for cand in [p] + list(p.parents)[:search_up]:
        if (cand / "riven.json").is_file():
            return cand
    return None


def _read_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load_pack(root):
    data = _read_json(Path(root) / "riven.json")
    loader = data.get("loader") or {}
    return {
        "name": str(data.get("name") or Path(root).name),
        "id": str(data.get("id") or Path(root).name),
        "version": str(data.get("version") or ""),
        "authors": data.get("authors") or [],
        "minecraft": str(data.get("minecraft") or ""),
        "loader": str(loader.get("type") or ""),
        "loader_version": str(loader.get("version") or ""),
    }


def load_mods(root):
    """Content entries from riven.json as a manifest list (no downloads)."""
    data = _read_json(Path(root) / "riven.json")
    mods = []
    for entry in data.get("content") or []:
        file_info = entry.get("file") or {}
        source = entry.get("source") or {}
        mods.append({
            "id": str(entry.get("id") or ""),
            "name": str(entry.get("name") or entry.get("id") or ""),
            "filename": Path(str(file_info.get("path") or "")).name,
            "path": str(file_info.get("path") or ""),
            "side": str(entry.get("side") or "both"),
            "kind": str(entry.get("kind") or "mod"),
            "disabled": bool(entry.get("disabled")),
            "group": entry.get("group"),
            "optional": bool(entry.get("group")),
            "source_type": str(source.get("type") or ""),
            "project_id": str(source.get("project") or ""),
            "hashes": file_info.get("hashes") or {},
            "url": file_info.get("url"),
        })
    return mods


def game_dirs(target):
    """Game-folder roots inside a Riven pack that carry its live config: overrides/common first,
    then overrides/client and overrides/server (side-specific files), existing ones only.
    `target` must be the pack dir itself (the one holding riven.json); [] for anything else,
    so instance dirs and packwiz packs are unaffected."""
    p = Path(target).expanduser()
    if not (p.is_dir() and (p / "riven.json").is_file()):
        return []
    return [p / "overrides" / s for s in ("common", "client", "server") if (p / "overrides" / s).is_dir()]


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def mods_signature(root):
    """Graph-freshness signature of a Riven pack: sha256 of riven.json (it pins every
    content entry, the loader and the Minecraft version)."""
    return _sha256_file(Path(root) / "riven.json")


def overrides_signature(root):
    """Hash of the pack's overrides/ files (relative path, size, content). The staged
    instance carries them (configs, KubeJS scripts), so a stage built before an edit is
    outdated. Empty string when there is no overrides/ folder."""
    base = Path(root) / "overrides"
    if not base.is_dir():
        return ""
    h = hashlib.sha256()
    for p in sorted(base.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(base).as_posix().encode())
            h.update(b"\0%d\0" % p.stat().st_size)
            h.update(_sha256_file(p).encode())
    return h.hexdigest()


def default_stage_dir(pack_root, side):
    """Deterministic, outside-the-pack cache location for a staged instance."""
    # Hash the manifest content so a changed pack gets a fresh stage.
    manifest = Path(pack_root) / "riven.json"
    h = _sha256_file(manifest)[:12] if manifest.is_file() else "nopack"
    base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    return base / "questgen" / "stage" / f"{Path(pack_root).name}-{h}-{side}"


def _run(cmd, cwd=None):
    proc = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True)
    return proc


def _riven_cmd(riven_arg):
    return riven_arg or os.environ.get("RIVEN_BIN") or "riven"


def entry_applies(entry, side):
    """Does a content entry get installed for `side` (client|server|both) with no optional
    groups chosen? Disabled and grouped (optional) entries are not installed."""
    if entry.get("disabled") or entry.get("group"):
        return False
    return side == "both" or entry.get("side", "both") in ("both", side)


def missing_entries(mods, instance_dir, side):
    """Content entries that apply to `side` but whose file is not in the instance."""
    out = []
    for m in mods:
        if m.get("path") and entry_applies(m, side) and not (Path(instance_dir) / m["path"]).is_file():
            out.append({"id": m["id"], "filename": m["filename"], "path": m["path"],
                        "reason": "not installed"})
    return out


def _json_or_raw(proc):
    if not proc.stdout.strip():
        return {}
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"raw": proc.stdout[:500]}


def _install(riven_bin, pack_file, target, side):
    target.mkdir(parents=True, exist_ok=True)
    proc = _run([riven_bin, "install", str(pack_file), "--dir", str(target),
                 "--side", side, "--headless", "--json"])
    return proc, _json_or_raw(proc)


def stage_pack(pack_root, side="both", stage=None, riven=None, reuse_stage=False):
    """Stage a Riven pack into a game instance. Returns the manifest dict."""
    if side not in SIDES:
        raise RivenError(f"--side must be one of: {', '.join(SIDES)}")
    pack_root = Path(pack_root).resolve()
    manifest_path = pack_root / "riven.json"
    if not manifest_path.is_file():
        raise RivenError(f"not a Riven pack (no riven.json): {pack_root}")

    stage_dir = Path(stage).expanduser().resolve() if stage else default_stage_dir(pack_root, side)
    instance_dir = stage_dir / "instance"
    manifest_out = stage_dir / "riven_manifest.json"
    pack_file = stage_dir / f"{pack_root.name}.riven"
    signature = mods_signature(pack_root)
    ov_signature = overrides_signature(pack_root)

    if reuse_stage and instance_dir.is_dir() and manifest_out.is_file():
        data = _read_json(manifest_out)
        if (data.get("signature") == signature and data.get("overrides_signature") == ov_signature
                and data.get("side") == side and not data.get("error")):
            data["reused"] = True
            return data
        # outdated stage (riven.json, overrides or side changed): restage below

    riven_bin = _riven_cmd(riven)
    if shutil.which(riven_bin) is None and not Path(riven_bin).is_file():
        raise RivenError(
            f"riven not found ({riven_bin!r}). Install the riven CLI or pass --riven PATH / set RIVEN_BIN."
        )

    stage_dir.mkdir(parents=True, exist_ok=True)
    mods = load_mods(pack_root)
    base = {
        "format": 2,
        "kind": "riven",
        "pack_root": str(pack_root),
        "stage": str(stage_dir),
        "instance": str(instance_dir),
        "side": side,
        "signature": signature,
        "overrides_signature": ov_signature,
        "pack": load_pack(pack_root),
        "mods": mods,
    }

    def fail(message, export_info, install_info, sides):
        # Keep a partial manifest for diagnosis (never reused: it carries `error`).
        partial = dict(base, generated_at=datetime.now(timezone.utc).isoformat(),
                       export=export_info, install=install_info, install_sides=sides,
                       error=message[:1000], unresolved=[])
        manifest_out.write_text(json.dumps(partial, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        raise RivenError(message[:800])

    export = _run([riven_bin, "export", "riven", "--out", str(pack_file), "--json"], cwd=str(pack_root))
    if export.returncode != 0:
        msg = (export.stderr or export.stdout or "").strip()
        raise RivenError(f"riven export failed: {msg[:800]}")
    export_info = _json_or_raw(export)

    # riven install only knows client|server: `both` = the client install (all both+client
    # entries) plus the server-only entries copied over from a server install.
    first = "server" if side == "server" else "client"
    server_only = [m for m in mods if side == "both" and entry_applies(m, "server") and m["side"] == "server"]
    sides = [first]
    proc, install_info = _install(riven_bin, pack_file, instance_dir, first)
    if proc.returncode != 0:
        fail("riven install failed: " + (proc.stderr or proc.stdout or "").strip(), export_info, install_info, sides)
    if server_only:
        sides.append("server")
        sibling = stage_dir / "server-instance"
        shutil.rmtree(sibling, ignore_errors=True)
        sproc, sinfo = _install(riven_bin, pack_file, sibling, "server")
        install_info = {"client": install_info, "server": sinfo}
        try:
            if sproc.returncode != 0:
                fail("riven install (server side) failed: " + (sproc.stderr or sproc.stdout or "").strip(),
                     export_info, install_info, sides)
            for m in server_only:
                src = sibling / m["path"]
                if src.is_file():
                    dst = instance_dir / m["path"]
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
        finally:
            shutil.rmtree(sibling, ignore_errors=True)

    # riven 1.3.2 `install --json` reports updated/version/installed/removed/kept/groups/changes,
    # no per-file failures, so check riven.json against what is on disk.
    unresolved = missing_entries(mods, instance_dir, "client" if side == "both" else side)
    unresolved += [u for u in missing_entries(server_only, instance_dir, "server")]

    manifest = dict(base, generated_at=datetime.now(timezone.utc).isoformat(),
                    export=export_info, install=install_info, install_sides=sides,
                    unresolved=unresolved)
    manifest_out.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def graph_section(manifest):
    """Compact `riven` section for quest_graph.json."""
    return {
        "pack": manifest.get("pack"),
        "stage": manifest.get("stage"),
        "instance": manifest.get("instance"),
        "side": manifest.get("side"),
        "install_sides": manifest.get("install_sides"),
        "signature": manifest.get("signature"),
        "overrides_signature": manifest.get("overrides_signature"),
        "unresolved": manifest.get("unresolved") or [],
    }


def summarize(manifest):
    mods = manifest.get("mods") or []
    installed = 0
    disabled = 0
    for m in mods:
        if m.get("disabled"):
            disabled += 1
        else:
            installed += 1
    out = {"mods": installed}
    if disabled:
        out["disabled"] = disabled
    if manifest.get("unresolved"):
        out["unresolved"] = len(manifest["unresolved"])
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Stage a Riven pack into a scannable game instance")
    ap.add_argument("target", help="pack directory or riven.json")
    ap.add_argument("--side", choices=SIDES, default="both")
    ap.add_argument("--stage", default=None, help="stage directory (default: cache)")
    ap.add_argument("--riven", default=None, help="path to riven binary")
    ap.add_argument("--reuse-stage", action="store_true", help="reuse an existing staged instance")
    args = ap.parse_args(argv)

    root = find_pack_root(args.target, search_up=0)
    if not root:
        print(f"error: not a Riven pack (no riven.json): {args.target}", file=sys.stderr)
        return 2
    try:
        manifest = stage_pack(root, side=args.side, stage=args.stage, riven=args.riven,
                              reuse_stage=args.reuse_stage)
    except RivenError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except Exception as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    summary = summarize(manifest)
    print(
        "staged %r (%s) -> %s"
        % (manifest["pack"]["name"], ", ".join(f"{n} {k}" for k, n in sorted(summary.items())),
           manifest["instance"]),
        file=sys.stderr,
    )
    for u in manifest.get("unresolved") or []:
        print(f"warning: unresolved: {u}", file=sys.stderr)
    # Last line is the instance dir for easy capture.
    print(manifest["instance"])
    return 1 if manifest.get("unresolved") else 0


if __name__ == "__main__":
    raise SystemExit(main())
