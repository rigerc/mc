#!/usr/bin/env python3
"""Summarise a Minecraft/NeoForge log (and the newest crash report) for modpack testing.

usage: scanlog.py <minecraft_dir>

Prints: whether the game reached the main resource load, fatal load problems
(missing dependencies, duplicate mods, loading failures, crashes), and the grouped
ERROR/WARN lines. Exit code 1 if anything fatal was found.
"""
import re
import sys
import time
from collections import Counter
from pathlib import Path

FATAL_PATTERNS = [
    (r"Missing or unsupported mandatory dependencies", "missing dependency"),
    (r"Found duplicate mods|duplicate mod", "duplicate mod"),
    (r"Mod loading has failed|ModLoadingException|Failed to load mod(?![a-z])", "mod loading failure"),
    (r"---- Minecraft Crash Report ----", "crash report"),
    (r"Crash report saved to", "crash report"),
    (r"Incompatible mod set|requires .* (?:or above|version)", "incompatible mod/version"),
]
BOOT_MARKERS = ("Sound engine started", "Created: ", "Reloading ResourceManager", "Narrator")
LINE = re.compile(r"^\[[^\]]*\] \[([^/\]]+)/(WARN|ERROR|FATAL)\] \[([^\]]*)\]: (.*)$")


def norm(msg: str) -> str:
    msg = re.sub(r"0x[0-9a-fA-F]+|\b\d+\b", "#", msg)
    return msg[:140]


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    mc = Path(sys.argv[1])
    log = mc / "logs" / "latest.log"
    if not log.exists():
        print(f"no log at {log}")
        return 1
    text = log.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()

    booted = any(any(m in l for m in BOOT_MARKERS) for l in lines)
    fatal = []
    for l in lines:
        for pat, label in FATAL_PATTERNS:
            if re.search(pat, l):
                fatal.append((label, l.strip()[:200]))
                break

    errors, warns, noise = Counter(), Counter(), 0
    for l in lines:
        m = LINE.match(l)
        if not m:
            if "type=ERROR" in l and "GlDebug" in l:
                noise += 1
            continue
        thread, level, logger, msg = m.groups()
        if "GlDebug" in logger:
            noise += 1
            continue
        key = f"[{logger}] {norm(msg)}"
        (warns if level == "WARN" else errors)[key] += 1

    crash = None
    crashes = sorted((mc / "crash-reports").glob("*.txt"), key=lambda p: p.stat().st_mtime) if (mc / "crash-reports").is_dir() else []
    if crashes:
        newest = crashes[-1]
        if time.time() - newest.stat().st_mtime < 6 * 3600:
            crash = newest

    print(f"scanlog: {log}  ({len(lines)} lines)")
    print(f"  reached resource loading: {'yes' if booted else 'NO'}")
    print(f"  errors: {sum(errors.values())} ({len(errors)} distinct)   warnings: {sum(warns.values())}   GL debug noise: {noise}")
    if crash:
        print(f"  recent crash report: {crash}")
        for l in crash.read_text(encoding="utf-8", errors="replace").splitlines()[:12]:
            if l.startswith("Description:") or l.startswith("java.") or "Exception" in l:
                print("    " + l[:180])
    if fatal:
        print("  FATAL:")
        for label, line in dict.fromkeys(fatal):
            print(f"    [{label}] {line}")
    if errors:
        print("  top errors:")
        for key, n in errors.most_common(12):
            print(f"    {n:>3}x {key}")
    return 1 if (fatal or crash or not booted) else 0


if __name__ == "__main__":
    sys.exit(main())
