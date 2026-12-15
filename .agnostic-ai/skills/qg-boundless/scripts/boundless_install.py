"""How Boundless: Quests is installed in a packwiz or Riven pack.

`packwiz modrinth add boundless-quests` resolves to a Fabric build (the mod's
version numbers are inconsistent across loaders), so the NeoForge build has to
be added by version ID. This module finds the Boundless metafile, tells a
Fabric build from a NeoForge one, lists other quest mods installed alongside,
and builds the exact add command (looking the version up on Modrinth when
asked to).
"""
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
import json
import re
import urllib.parse
import urllib.request
from pathlib import Path

PROJECT_ID = "Pe7paqrv"
SLUG = "boundless-quests"

# other quest-book mods: two books in one pack confuse players and double rewards
OTHER_QUEST_MODS = (
    (re.compile(r"^questlog\b"), "Questlog"),
    (re.compile(r"^ftb-?quests"), "FTB Quests"),
    (re.compile(r"^heracles\b"), "Heracles"),
    (re.compile(r"^better-?questing"), "Better Questing"),
)


def loader_of(filename):
    """'fabric', 'neoforge', 'forge' or '' from a Boundless jar name such as
    boundless-1.21.1-neo-12.1.jar or boundless-1.21.1-Fabric-11.1.jar."""
    low = (filename or "").lower()
    if re.search(r"(^|[-_.+])neo(forge)?([-_.+]|$)", low):
        return "neoforge"
    if "fabric" in low:
        return "fabric"
    if re.search(r"(^|[-_.+])forge([-_.+]|$)", low):
        return "forge"
    return ""


def _stem(entry):
    meta = str(entry.get("metafile") or "")
    return (meta[: -len(".pw.toml")] if meta.endswith(".pw.toml") else str(entry.get("id") or meta)).lower()


def _is_boundless(entry):
    return (str(entry.get("project_id") or "") == PROJECT_ID or _stem(entry).startswith("boundless")
            or (entry.get("filename") or "").lower().startswith("boundless-"))


def _riven_entries(pack_root):
    """riven.json content entries shaped like parsed metafiles; `metafile` is
    'riven.json:<id>' so messages say where the entry lives."""
    import riven_resolve as rvn
    for m in rvn.load_mods(pack_root):
        if m.get("kind") == "mod" and not m.get("disabled"):
            yield dict(m, metafile="riven.json:%s" % m["id"])


def _backend_entries(pack_root):
    """Mod entries of a packwiz or a Riven pack; (entries, backend)."""
    root = Path(pack_root)
    if (root / "riven.json").is_file():
        return list(_riven_entries(root)), "riven"
    import packwiz_resolve as pwz
    return [pwz.parse_metafile(p, root) for p in pwz._iter_metafiles(root)], "packwiz"


def scan(pack_root):
    """{"boundless": entry or None, "loader": str, "others": [(name, where)], "backend": str}
    for a packwiz pack (.pw.toml metafiles) or a Riven pack (riven.json content)."""
    out = {"boundless": None, "loader": "", "others": [], "backend": ""}
    if not pack_root:
        return out
    entries, out["backend"] = _backend_entries(pack_root)
    for entry in entries:
        if _is_boundless(entry):
            out["boundless"] = entry
            out["loader"] = loader_of(entry.get("filename"))
            continue
        stem = _stem(entry)
        for rx, label in OTHER_QUEST_MODS:
            if rx.search(stem) or rx.search((entry.get("filename") or "").lower()):
                out["others"].append((label, entry["metafile"]))
                break
    return out


def latest_neo_version(mc_version="1.21.1", timeout=8):
    """(version_id, version_number) of the newest NeoForge build on Modrinth, or None."""
    q = urllib.parse.urlencode({"loaders": json.dumps(["neoforge"]),
                                "game_versions": json.dumps([mc_version])})
    req = urllib.request.Request("https://api.modrinth.com/v2/project/%s/version?%s" % (PROJECT_ID, q),
                                 headers={"User-Agent": "qg-boundless-skill"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            versions = json.load(r)
    except Exception:
        return None
    versions = [v for v in versions if "neoforge" in (v.get("loaders") or [])]
    if not versions:
        return None
    versions.sort(key=lambda v: v.get("date_published") or "", reverse=True)
    return versions[0]["id"], versions[0].get("version_number") or ""


def add_command(version_id=None, backend="packwiz"):
    if backend == "riven":
        # riven add takes a Modrinth slug or a version URL (--pin keeps it on `riven update`)
        if version_id:
            return "riven add --pin https://modrinth.com/mod/%s/version/%s" % (SLUG, version_id)
        return "riven add %s" % SLUG
    return "packwiz modrinth add --project-id %s --version-id %s" % (PROJECT_ID, version_id or "<neoforge version id>")


def install_advice(info, mc_version="1.21.1", online=True):
    """Lines describing a missing or wrong Boundless install, with the fix; [] when fine."""
    entry, loader = info.get("boundless"), info.get("loader")
    backend = info.get("backend") or "packwiz"
    if entry and loader in ("neoforge", ""):
        return []
    found = latest_neo_version(mc_version) if online else None
    cmd = add_command(found[0] if found else None, backend)
    lines = []
    if entry:
        lines.append("Boundless metafile %s is a %s build (%s) - this pack is NeoForge"
                     % (entry["metafile"], loader, entry.get("filename")))
        if backend == "riven":
            lines.append("fix: riven remove %s, then %s" % (entry["id"], cmd))
        else:
            lines.append("fix: packwiz remove %s, then %s" % (_stem(entry), cmd))
    else:
        lines.append("Boundless: Quests is not in the pack - add the NeoForge build: %s" % cmd)
    if found:
        lines.append("(newest NeoForge %s build on Modrinth: %s)" % (mc_version, found[1]))
    else:
        lines.append("(look the version ID up: https://modrinth.com/mod/%s/versions?l=neoforge&g=%s%s)"
                     % (SLUG, mc_version, "; plain 'packwiz modrinth add %s' picks the Fabric build" % SLUG
                        if backend == "packwiz" else ""))
        if backend == "riven":
            lines.append("(after `riven add`, check riven.json: the jar name must say neo, not fabric; "
                         "otherwise add the NeoForge version by its URL with --pin)")
    return lines
