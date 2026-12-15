#!/usr/bin/env python3
"""Stage a Riven pack into a normal game instance so the quest skills can scan it.

A Riven pack holds `riven.json` (pinned content + hashes) and `overrides/` (configs/data) - no
mod jars. `pack_graph.py` needs the jars, so this script:

  1. reads `riven.json` for pack facts and the mod list (stdlib json only);
  2. runs `riven export riven --out <stage>/<id>.riven --json` in the pack;
  3. runs `riven install <file> --dir <stage>/instance --side <side> --headless --json` to
     download and hash-verify every file into a plain game folder;
  4. writes `riven_manifest.json` and prints the staged instance directory (last stdout line).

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
            "hashes": file_info.get("hashes") or {},
            "url": file_info.get("url"),
        })
    return mods


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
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

    if reuse_stage and instance_dir.is_dir() and manifest_out.is_file():
        data = _read_json(manifest_out)
        data["reused"] = True
        return data

    riven_bin = _riven_cmd(riven)
    if shutil.which(riven_bin) is None and not Path(riven_bin).is_file():
        raise RivenError(
            f"riven not found ({riven_bin!r}). Install the riven CLI or pass --riven PATH / set RIVEN_BIN."
        )

    stage_dir.mkdir(parents=True, exist_ok=True)
    # Export
    export = _run([riven_bin, "export", "riven", "--out", str(pack_file), "--json"], cwd=str(pack_root))
    if export.returncode != 0:
        msg = (export.stderr or export.stdout or "").strip()
        raise RivenError(f"riven export failed: {msg[:800]}")
    try:
        export_info = json.loads(export.stdout) if export.stdout.strip() else {}
    except json.JSONDecodeError:
        export_info = {"raw": export.stdout[:500]}

    # Install (fresh dir so removed files don't linger)
    if instance_dir.exists():
        # keep it incremental? riven install handles updates; but reuse_stage covers that.
        pass
    instance_dir.mkdir(parents=True, exist_ok=True)
    install = _run([riven_bin, "install", str(pack_file), "--dir", str(instance_dir),
                    "--side", side, "--headless", "--json"])
    install_info = {}
    if install.stdout.strip():
        try:
            install_info = json.loads(install.stdout)
        except json.JSONDecodeError:
            install_info = {"raw": install.stdout[:500]}
    if install.returncode != 0:
        msg = (install.stderr or install.stdout or "").strip()
        # Keep a partial manifest for diagnosis.
        partial = {
            "format": 1,
            "kind": "riven",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "pack_root": str(pack_root),
            "stage": str(stage_dir),
            "instance": str(instance_dir),
            "side": side,
            "pack": load_pack(pack_root),
            "mods": load_mods(pack_root),
            "export": export_info,
            "install": install_info,
            "error": msg[:1000],
            "unresolved": [],
        }
        manifest_out.write_text(json.dumps(partial, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        raise RivenError(f"riven install failed: {msg[:800]}")

    unresolved = []
    # riven install json doesn't list per-file failures the same way; surface what we can.
    for k in ("problems", "errors", "unresolved"):
        for item in (install_info.get(k) or []):
            if isinstance(item, dict):
                unresolved.append(item)
            else:
                unresolved.append({"reason": str(item)})

    manifest = {
        "format": 1,
        "kind": "riven",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "pack_root": str(pack_root),
        "stage": str(stage_dir),
        "instance": str(instance_dir),
        "side": side,
        "pack": load_pack(pack_root),
        "mods": load_mods(pack_root),
        "export": export_info,
        "install": install_info,
        "unresolved": unresolved,
    }
    manifest_out.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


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
