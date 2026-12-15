"""How Boundless: Quests is installed in a packwiz pack.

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


def _is_boundless(entry):
    stem = Path(entry["metafile"]).name[: -len(".pw.toml")].lower()
    return (str(entry.get("project_id") or "") == PROJECT_ID or stem.startswith("boundless")
            or (entry.get("filename") or "").lower().startswith("boundless-"))


def scan(pack_root):
    """{"boundless": metafile entry or None, "loader": str, "others": [(name, metafile)]}"""
    import packwiz_resolve as pwz
    out = {"boundless": None, "loader": "", "others": []}
    if not pack_root:
        return out
    for path in pwz._iter_metafiles(pack_root):
        entry = pwz.parse_metafile(path, pack_root)
        if _is_boundless(entry):
            out["boundless"] = entry
            out["loader"] = loader_of(entry.get("filename"))
            continue
        stem = Path(entry["metafile"]).name[: -len(".pw.toml")].lower()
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


def add_command(version_id=None):
    return "packwiz modrinth add --project-id %s --version-id %s" % (PROJECT_ID, version_id or "<neoforge version id>")


def install_advice(info, mc_version="1.21.1", online=True):
    """Lines describing a missing or wrong Boundless install, with the fix; [] when fine."""
    entry, loader = info.get("boundless"), info.get("loader")
    if entry and loader in ("neoforge", ""):
        return []
    found = latest_neo_version(mc_version) if online else None
    cmd = add_command(found[0] if found else None)
    lines = []
    if entry:
        lines.append("Boundless metafile %s is a %s build (%s) - this pack is NeoForge"
                     % (entry["metafile"], loader, entry.get("filename")))
        lines.append("fix: packwiz remove %s, then %s" % (Path(entry["metafile"]).name[: -len(".pw.toml")], cmd))
    else:
        lines.append("Boundless: Quests is not in the pack - add the NeoForge build: %s" % cmd)
    if found:
        lines.append("(newest NeoForge %s build on Modrinth: %s)" % (mc_version, found[1]))
    else:
        lines.append("(look the version ID up: https://modrinth.com/mod/%s/versions?l=neoforge&g=%s; "
                     "plain 'packwiz modrinth add %s' picks the Fabric build)" % (SLUG, mc_version, SLUG))
    return lines
