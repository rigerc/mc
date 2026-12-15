#!/usr/bin/env python3
"""Stage a packwiz pack into a normal game instance so the quest skills can scan it.

A packwiz pack holds `pack.toml`, `index.toml`, `mods/*.pw.toml` metadata and
loose files - no mod jars. `pack_graph.py` needs the jars, so this script:

  1. parses the pack (stdlib `tomllib`, Python 3.11+) into a manifest of mods
     with their side / optional flag / source / project ids;
  2. copies the pack to a scratch dir and runs `packwiz refresh` THERE (the
     committed index may be empty or stale; the user's pack is never touched);
  3. runs `packwiz-installer-bootstrap` (Java) against the scratch copy to
     download and hash-verify every jar - it resolves CurseForge metadata files
     (which carry no URL) itself, so the scanner never needs an API key;
  4. retries without any mod CurseForge refuses to serve to third parties
     (the installer aborts the whole run on one) and reports those as
     unresolved instead of failing;
  5. prunes assets the scanner does not need and writes `packwiz_manifest.json`.

Usage:
    python3 packwiz_resolve.py <pack-dir | pack.toml> [--side both|client|server]
        [--stage DIR] [--installer-jar PATH] [--fetch-installer] [--packwiz PATH]

The LAST line of stdout is the staged instance directory (capture it with
`tail -1`). Exit codes: 0 ok, 1 partial (some mods unresolved; stage usable),
2 usage/setup error (missing java/packwiz/installer, not a packwiz pack, ...).

Nothing from the pack is executed. Downloads and hash verification are the
installer's job; this script only parses TOML and runs fixed argv lists.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

try:
    import tomllib
except ImportError:  # pragma: no cover - Python < 3.11
    tomllib = None

BOOTSTRAP_URL = (
    "https://github.com/packwiz/packwiz-installer-bootstrap/releases/download/"
    "v0.0.3/packwiz-installer-bootstrap.jar"
)
# sha256 of the pinned v0.0.3 asset (checked 2026-12-13). The bootstrap is run
# with `java -jar`, so a fetched copy is verified before it is used.
BOOTSTRAP_SHA256 = "a8fbb24dc604278e97f4688e82d3d91a318b98efc08d5dbfcbcbcab6443d116c"
BOOTSTRAP_NAME = "packwiz-installer-bootstrap.jar"
SIDES = ("both", "client", "server")
MAX_BLOCKED_RETRIES = 25
# Dropped from the staged instance: the scanner only reads data, never assets.
PRUNE_DIRS = ("shaderpacks", "resourcepacks")
COPY_IGNORE = (".git", ".questgen", "__pycache__")

# "Please go to <url> and save this file to <dir>/mods/<filename>"
_BLOCKED_GO = re.compile(r"Please go to (\S+) and save this file to (.+)$")


class PackwizError(Exception):
    """Setup/usage problem; the message is shown to the user as-is."""


# --------------------------------------------------------------------------
# Locating and parsing a pack
# --------------------------------------------------------------------------


def _env_bootstrap():
    """Bootstrap jar path from QG_PACKWIZ_BOOTSTRAP (QUESTGEN_PACKWIZ_BOOTSTRAP still read)."""
    return os.environ.get("QG_PACKWIZ_BOOTSTRAP") or os.environ.get("QUESTGEN_PACKWIZ_BOOTSTRAP")


def _need_tomllib():
    if tomllib is None:
        raise PackwizError("packwiz support needs Python 3.11+ (stdlib tomllib)")


def find_pack_root(target, search_up=2):
    """Directory holding pack.toml for `target` (file, pack dir, or a dir up to
    `search_up` levels below it, e.g. <pack>/config), else None."""
    p = Path(target).expanduser()
    if p.is_file():
        return p.parent if p.name == "pack.toml" else None
    p = p.resolve()
    for cand in [p] + list(p.parents)[:search_up]:
        if (cand / "pack.toml").is_file():
            return cand
    return None


def _read_toml(path):
    _need_tomllib()
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def load_pack(root):
    """Pack facts from pack.toml (name, versions, index hash as committed)."""
    data = _read_toml(Path(root) / "pack.toml")
    versions = data.get("versions") or {}
    index = data.get("index") or {}
    return {
        "name": str(data.get("name") or Path(root).name),
        "version": str(data.get("version") or ""),
        "author": str(data.get("author") or ""),
        "pack_format": str(data.get("pack-format") or "packwiz:1.0.0"),
        "minecraft": str(versions.get("minecraft") or ""),
        "loaders": {k: str(v) for k, v in versions.items() if k != "minecraft"},
        "index_hash": str(index.get("hash") or ""),
    }


def safe_rel_path(value):
    """True when `value` is a relative path that cannot leave its base dir."""
    if not isinstance(value, str) or not value or "\\" in value or "\x00" in value:
        return False
    pp = PurePosixPath(value)
    return not pp.is_absolute() and ".." not in pp.parts


def _iter_metafiles(root):
    root = Path(root)
    for p in sorted(root.rglob("*.pw.toml")):
        rel = p.relative_to(root)
        if any(part.startswith(".") or part in COPY_IGNORE for part in rel.parts[:-1]):
            continue
        yield p


def parse_metafile(path, root):
    """One `.pw.toml` -> manifest entry. Never raises on bad content."""
    rel = Path(path).relative_to(root).as_posix()
    entry = {
        "metafile": rel,
        "name": Path(path).name[: -len(".pw.toml")],
        "filename": "",
        "dest": "",
        "side": "both",
        "optional": False,
        "optional_default": False,
        "source": "unknown",
        "project_id": None,
        "file_id": None,
        "problems": [],
    }
    try:
        d = _read_toml(path)
    except Exception as e:  # malformed TOML in an untrusted pack
        entry["problems"].append("unparseable: %s" % e)
        return entry
    entry["name"] = str(d.get("name") or entry["name"])
    entry["filename"] = str(d.get("filename") or "")
    side = str(d.get("side") or "both").lower()
    entry["side"] = side if side in SIDES else "both"
    opt = d.get("option") or {}
    if isinstance(opt, dict):
        entry["optional"] = bool(opt.get("optional", False))
        entry["optional_default"] = bool(opt.get("default", False))
    dl = d.get("download") or {}
    entry["hash_format"] = str(dl.get("hash-format") or "").lower()
    entry["hash"] = str(dl.get("hash") or "")
    upd = d.get("update") or {}
    mode = str(dl.get("mode") or "")
    if mode == "metadata:curseforge" or "curseforge" in upd:
        entry["source"] = "curseforge"
    elif "modrinth" in upd:
        entry["source"] = "modrinth"
    elif dl.get("url"):
        entry["source"] = "url"
    cf = upd.get("curseforge") if isinstance(upd, dict) else None
    mr = upd.get("modrinth") if isinstance(upd, dict) else None
    if isinstance(cf, dict):
        entry["project_id"] = cf.get("project-id")
        entry["file_id"] = cf.get("file-id")
    elif isinstance(mr, dict):
        entry["project_id"] = mr.get("mod-id")
        entry["file_id"] = mr.get("version")
    if not safe_rel_path(entry["filename"]):
        entry["problems"].append("unsafe or missing filename %r" % entry["filename"])
        return entry
    parent = PurePosixPath(rel).parent
    entry["dest"] = (parent / entry["filename"]).as_posix()
    if not safe_rel_path(entry["dest"]):
        entry["problems"].append("destination escapes the pack: %r" % entry["dest"])
        entry["dest"] = ""
    return entry


def build_mod_manifest(root):
    """Manifest entries for every metafile plus jars committed in the pack."""
    root = Path(root)
    mods = [parse_metafile(p, root) for p in _iter_metafiles(root)]
    mods_dir = root / "mods"
    if mods_dir.is_dir():
        for jar in sorted(mods_dir.glob("*.jar")):
            if jar.is_file():
                mods.append(
                    {
                        "metafile": None,
                        "name": jar.stem,
                        "filename": jar.name,
                        "dest": "mods/" + jar.name,
                        "side": "both",
                        "optional": False,
                        "optional_default": False,
                        "source": "local",
                        "project_id": None,
                        "file_id": None,
                        "problems": [],
                    }
                )
    return mods


def mods_signature(root):
    """Hash of everything that decides which jars the pack contains: the pack
    identity plus every metafile's bytes and every committed jar's size/name.
    Independent of index.toml, which can be empty or stale in a git checkout."""
    root = Path(root)
    h = hashlib.sha256()
    pack = load_pack(root)
    for k in ("name", "minecraft"):
        h.update(pack[k].encode())
    h.update(json.dumps(pack["loaders"], sort_keys=True).encode())
    for p in _iter_metafiles(root):
        h.update(p.relative_to(root).as_posix().encode())
        h.update(p.read_bytes())
    mods_dir = root / "mods"
    if mods_dir.is_dir():
        for jar in sorted(mods_dir.glob("*.jar")):
            h.update(("%s:%d" % (jar.name, jar.stat().st_size)).encode())
    return h.hexdigest()


# --------------------------------------------------------------------------
# Tools and locations
# --------------------------------------------------------------------------


def cache_root():
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "questgen"


def default_stage_dir(pack_root):
    """Outside the pack, so `packwiz refresh` can never index it."""
    pack_root = Path(pack_root).resolve()
    tag = hashlib.sha1(str(pack_root).encode()).hexdigest()[:8]
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", pack_root.name) or "pack"
    return cache_root() / "stage" / ("%s-%s" % (name, tag))


def _find_tool(name, explicit=None):
    if explicit:
        p = Path(explicit).expanduser()
        if not p.is_file():
            raise PackwizError("%s not found at %s" % (name, p))
        return str(p)
    found = shutil.which(name)
    if not found and name == "packwiz":
        cand = Path(os.environ.get("GOBIN") or Path.home() / "go" / "bin") / "packwiz"
        found = str(cand) if cand.is_file() else None
    return found


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def find_installer(explicit=None, fetch=False):
    cache_jar = cache_root() / BOOTSTRAP_NAME
    explicit_path = Path(explicit).expanduser() if explicit else None
    if explicit_path and explicit_path.is_file():
        return str(explicit_path)  # user-supplied: never digest-checked
    env_path = (
        Path(_env_bootstrap()).expanduser()
        if _env_bootstrap()
        else None
    )
    if env_path and env_path.is_file():
        return str(env_path)  # user-supplied too
    if explicit:
        raise PackwizError("installer jar not found at %s" % explicit)

    # Both the cached jar and a fresh download are ours to verify.
    if cache_jar.is_file():
        actual = _sha256_file(cache_jar)
        if actual != BOOTSTRAP_SHA256:
            raise PackwizError(
                "cached %s failed its sha256 check (expected %s, got %s). "
                "Delete %s and rerun, or pass --installer-jar PATH."
                % (BOOTSTRAP_NAME, BOOTSTRAP_SHA256, actual, cache_jar)
            )
        return str(cache_jar)

    if not fetch:
        raise PackwizError(
            "packwiz-installer-bootstrap.jar not found. Download it from the "
            "packwiz-installer-bootstrap GitHub releases, pass --installer-jar PATH "
            "(or set QG_PACKWIZ_BOOTSTRAP), or rerun with --fetch-installer "
            "to download the pinned release (%s) into %s" % (BOOTSTRAP_URL, cache_root())
        )
    cache_jar.parent.mkdir(parents=True, exist_ok=True)
    print("downloading %s" % BOOTSTRAP_URL, file=sys.stderr)
    req = urllib.request.Request(BOOTSTRAP_URL, headers={"User-Agent": "questgen"})
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 - pinned https URL
        data = resp.read(20 * 1024 * 1024)
    actual = _sha256_bytes(data)
    tmp = cache_jar.with_suffix(".part")
    if actual != BOOTSTRAP_SHA256:
        tmp.unlink(missing_ok=True)
        raise PackwizError(
            "downloaded %s failed its sha256 check (expected %s, got %s) - "
            "the download was discarded; pass --installer-jar PATH to use a "
            "jar you supplied yourself." % (BOOTSTRAP_NAME, BOOTSTRAP_SHA256, actual)
        )
    tmp.write_bytes(data)
    tmp.replace(cache_jar)
    return str(cache_jar)


def _run(argv, cwd, log_path=None, timeout=3600):
    proc = subprocess.run(  # noqa: S603 - fixed argv, never a shell
        argv, cwd=str(cwd), capture_output=True, text=True, errors="replace", timeout=timeout
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    if log_path:
        Path(log_path).write_text(out, encoding="utf-8")
    return proc.returncode, out


# --------------------------------------------------------------------------
# Scratch copy, blocked-mod handling
# --------------------------------------------------------------------------


def _copy_pack(src, dst):
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, symlinks=True, ignore=shutil.ignore_patterns(*COPY_IGNORE))


_OPTION_BLOCK = re.compile(r"(?ms)^\[option\]\s*\n.*?(?=^\[|\Z)")


def _force_optional_on(scratch, mods):
    """In the scratch copy only: drop `[option]` tables so optional mods install
    (the headless installer would otherwise skip default-off optional mods, and
    the scanner must see every mod a player could enable)."""
    for m in mods:
        if m["optional"] and m["metafile"]:
            f = scratch / m["metafile"]
            try:
                f.write_text(_OPTION_BLOCK.sub("", f.read_text(encoding="utf-8")), encoding="utf-8")
            except OSError:
                pass


def parse_blocked(log):
    """[(filename, url), ...] for mods CurseForge won't serve to third parties."""
    out, seen = [], set()
    for line in log.splitlines():
        m = _BLOCKED_GO.search(line.strip())
        if not m:
            continue
        url, target = m.group(1), m.group(2).strip()
        fname = target.replace("\\", "/").rsplit("/", 1)[-1]
        if fname and fname not in seen:
            seen.add(fname)
            out.append((fname, url))
    return out


def _drop_metafile(scratch, mods, filename):
    for m in mods:
        if m["filename"] == filename and m["metafile"]:
            (scratch / m["metafile"]).unlink(missing_ok=True)
            return m
    return None


# --------------------------------------------------------------------------
# Staging
# --------------------------------------------------------------------------


def stage_pack(pack_root, side="both", stage=None, installer_jar=None,
               fetch_installer=False, packwiz_bin=None, reuse=False, say=None):
    """Stage a packwiz pack. Returns the manifest dict (see module docstring).
    `reuse=True` skips the download step and rescans an existing stage."""
    say = say or (lambda msg: print(msg, file=sys.stderr))
    if side not in SIDES:
        raise PackwizError("--side must be one of %s" % ", ".join(SIDES))
    pack_root = Path(pack_root).resolve()
    pack = load_pack(pack_root)
    fmt = pack["pack_format"]
    if not fmt.startswith("packwiz:"):
        raise PackwizError("unsupported pack-format %r" % fmt)
    if fmt.split(":", 1)[1].split(".")[0] != "1":
        say("warning: pack-format %s is newer than the supported packwiz:1.x" % fmt)

    stage_dir = Path(stage).expanduser().resolve() if stage else default_stage_dir(pack_root)
    if pack_root in (stage_dir, *stage_dir.parents):
        raise PackwizError("stage dir must be outside the pack (got %s)" % stage_dir)
    instance = stage_dir / "instance"
    scratch = stage_dir / "pack"
    manifest_path = stage_dir / "packwiz_manifest.json"

    mods = build_mod_manifest(pack_root)
    for m in mods:
        for prob in m["problems"]:
            say("warning: %s: %s" % (m["metafile"] or m["filename"], prob))
    manifest = {
        "pack": pack,
        "pack_root": str(pack_root),
        "side": side,
        "signature": mods_signature(pack_root),
        "staged_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "stage": str(stage_dir),
        "instance": str(instance),
        "mods": mods,
        "unresolved": [],
    }

    if reuse:
        if not instance.is_dir():
            raise PackwizError("--reuse-stage: nothing staged at %s" % instance)
        prev = _load_json(manifest_path)
        if prev:
            manifest["unresolved"] = prev.get("unresolved", [])
        say("reusing existing stage %s" % stage_dir)
    else:
        java = _find_tool("java")
        if not java:
            raise PackwizError("Java not found on PATH (needed to run packwiz-installer)")
        packwiz = _find_tool("packwiz", packwiz_bin)
        if not packwiz:
            raise PackwizError(
                "packwiz CLI not found. Install: go install github.com/packwiz/packwiz@latest "
                "(or pass --packwiz PATH)"
            )
        jar = find_installer(installer_jar, fetch_installer)
        stage_dir.mkdir(parents=True, exist_ok=True)
        instance.mkdir(parents=True, exist_ok=True)

        _copy_pack(pack_root, scratch)
        _force_optional_on(scratch, mods)
        manifest["unresolved"] = _install(
            java, packwiz, jar, scratch, instance, stage_dir, side, mods, say
        )

    _finalize(manifest, instance, side)
    manifest_path.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


def _install(java, packwiz, jar, scratch, instance, stage_dir, side, mods, say):
    unresolved = []
    log_path = stage_dir / "installer.log"
    for attempt in range(MAX_BLOCKED_RETRIES + 1):
        say("packwiz refresh (scratch copy)%s" % (" - retry %d" % attempt if attempt else ""))
        rc, out = _run([packwiz, "refresh"], scratch)
        if rc != 0:
            raise PackwizError("`packwiz refresh` failed on the scratch copy:\n%s" % out[-1500:])
        say("running packwiz-installer (side=%s); this downloads every mod" % side)
        argv = [java, "-jar", jar, "-g", "-s", side, (scratch / "pack.toml").resolve().as_uri()]
        rc, out = _run(argv, instance, log_path)
        if rc == 0:
            return unresolved
        blocked = parse_blocked(out)
        dropped = False
        for fname, url in blocked:
            m = _drop_metafile(scratch, mods, fname)
            if m:
                dropped = True
                unresolved.append(
                    {"filename": fname, "name": m["name"], "reason": "curseforge-blocked", "url": url}
                )
                say("unresolved (CurseForge blocks third-party download): %s -> %s" % (fname, url))
        if not dropped:
            tail = "\n".join(out.strip().splitlines()[-12:])
            raise PackwizError(
                "packwiz-installer failed (log: %s)\n%s" % (log_path, tail)
            )
    raise PackwizError("gave up after %d blocked-mod retries (log: %s)" % (MAX_BLOCKED_RETRIES, log_path))


def _matches_expected_hash(path, mod):
    """Verify a manually staged jar against its packwiz metafile hash."""
    hash_format = mod.get("hash_format")
    expected = mod.get("hash")
    if not hash_format or not expected:
        return False
    try:
        digest = hashlib.new(hash_format)
    except (TypeError, ValueError):
        return False
    try:
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(block)
    except OSError:
        return False
    return digest.hexdigest().lower() == str(expected).lower()


def _finalize(manifest, instance, side):
    for d in PRUNE_DIRS:
        shutil.rmtree(instance / d, ignore_errors=True)
    blocked = {u["filename"] for u in manifest["unresolved"]}
    manually_resolved = set()
    for m in manifest["mods"]:
        if m["filename"] not in blocked or not m.get("dest"):
            continue
        jar = instance / m["dest"]
        if jar.is_file() and _matches_expected_hash(jar, m):
            manually_resolved.add(m["filename"])
    if manually_resolved:
        manifest["unresolved"] = [
            u for u in manifest["unresolved"]
            if u.get("filename") not in manually_resolved
        ]
        blocked.difference_update(manually_resolved)
    for m in manifest["mods"]:
        if m["problems"] or not m["dest"]:
            m["status"] = "invalid"
        elif m["dest"].split("/", 1)[0] in PRUNE_DIRS:
            m["status"] = "pruned-asset"
        elif m["side"] not in ("both", side) and side != "both":
            m["status"] = "skipped-side"
        elif m["filename"] in blocked:
            m["status"] = "unresolved"
        elif (instance / m["dest"]).is_file():
            m["status"] = "resolved"
        else:
            m["status"] = "missing"


def _load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def summarize(manifest):
    counts = {}
    for m in manifest["mods"]:
        counts[m["status"]] = counts.get(m["status"], 0) + 1
    return counts


def graph_section(manifest):
    """Compact `packwiz` section for quest_graph.json."""
    return {
        "pack": manifest["pack"],
        "side": manifest["side"],
        "signature": manifest["signature"],
        "staged_at": manifest["staged_at"],
        "instance": manifest["instance"],
        "mods": [
            {
                k: m[k]
                for k in ("name", "filename", "side", "optional", "source", "project_id", "status")
            }
            for m in manifest["mods"]
        ],
        "unresolved": manifest["unresolved"],
        "partial": any(m["status"] in ("unresolved", "missing", "invalid") for m in manifest["mods"]),
    }


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Stage a packwiz pack into an instance (jars + config) for the quest scanner"
    )
    ap.add_argument("target", help="pack directory or pack.toml")
    ap.add_argument("--side", choices=SIDES, default="both", help="which side's mods to install (default: both)")
    ap.add_argument("--stage", default=None, help="stage dir (default: ~/.cache/questgen/stage/<pack>-<hash>, outside the pack)")
    ap.add_argument("--installer-jar", default=None, help="path to packwiz-installer-bootstrap.jar")
    ap.add_argument("--fetch-installer", action="store_true", help="download the pinned bootstrap jar into the cache (~/.cache/questgen) if missing")
    ap.add_argument("--packwiz", default=None, help="path to the packwiz CLI (default: PATH, then ~/go/bin)")
    ap.add_argument("--reuse-stage", action="store_true", help="skip downloads; rescan the existing stage")
    args = ap.parse_args(argv)

    root = find_pack_root(args.target, search_up=0)
    if not root:
        print("error: no pack.toml at %r - not a packwiz pack" % args.target, file=sys.stderr)
        return 2
    try:
        manifest = stage_pack(
            root, args.side, args.stage, args.installer_jar,
            args.fetch_installer, args.packwiz, args.reuse_stage,
        )
    except PackwizError as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
    counts = summarize(manifest)
    print(
        "pack %s (MC %s, %s) | mods: %s"
        % (
            manifest["pack"]["name"],
            manifest["pack"]["minecraft"] or "?",
            ", ".join("%s %s" % kv for kv in manifest["pack"]["loaders"].items()) or "no loader",
            ", ".join("%d %s" % (n, s) for s, n in sorted(counts.items())) or "none",
        ),
        file=sys.stderr,
    )
    print(manifest["instance"])
    partial = any(s in counts for s in ("unresolved", "missing", "invalid"))
    return 1 if partial else 0


if __name__ == "__main__":
    sys.exit(main())
