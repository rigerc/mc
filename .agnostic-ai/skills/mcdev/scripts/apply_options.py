#!/usr/bin/env python3
"""Apply dev defaults to a Minecraft options.txt.

usage: apply_options.py <options.txt> <base-options.txt|-> <layer.txt>...

Each layer is a partial options file ("key:value" lines); later layers win. Only the keys the
layers name are touched in <options.txt>; every other line (keybinds, resource packs, ...)
and the line order stay as they are, and keys that are not there yet are appended.

If <options.txt> does not exist it is created from <base-options.txt> (the options a player
gets from the pack's Default Options config). With no base the file is left alone: Minecraft
needs its own `version:` line, so the defaults apply from the next run, after the game has
written its first options.txt. Prints one line per change; nothing when already up to date.
"""
import re
import sys
from pathlib import Path

LINE = re.compile(r"^([^:\r\n]+):(.*?)(\r?\n)?$", re.S)


def read_layer(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        raw = raw.strip()
        if not raw or raw.startswith("#"):
            continue
        m = LINE.match(raw)
        if not m:
            raise SystemExit(f"{path}: not a key:value line: {raw!r}")
        out[m.group(1)] = m.group(2)
    return out


def main() -> int:
    if len(sys.argv) < 4:
        print(__doc__, file=sys.stderr)
        return 2
    target, base = Path(sys.argv[1]), sys.argv[2]
    wanted: dict[str, str] = {}
    for layer in sys.argv[3:]:
        wanted.update(read_layer(Path(layer)))
    if not wanted:
        return 0

    created = False
    if not target.exists():
        if base == "-" or not Path(base).is_file():
            print("options.txt does not exist yet; defaults apply after the first launch")
            return 0
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(Path(base).read_bytes())
        created = True

    lines = target.read_bytes().decode("utf-8").splitlines(keepends=True)
    eol = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
    seen: set[str] = set()
    changes: list[str] = []
    for i, line in enumerate(lines):
        m = LINE.match(line)
        if not m or m.group(1) not in wanted:
            continue
        key = m.group(1)
        seen.add(key)
        if m.group(2) != wanted[key]:
            changes.append(f"{key}: {m.group(2)} -> {wanted[key]}")
            lines[i] = f"{key}:{wanted[key]}{m.group(3) or eol}"
    for key, val in wanted.items():
        if key not in seen:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += eol
            lines.append(f"{key}:{val}{eol}")
            changes.append(f"{key}: (unset) -> {val}")

    if changes or created:
        target.write_bytes("".join(lines).encode("utf-8"))
    if created:
        print("options.txt created from the pack's Default Options file")
    for c in changes:
        print(c)
    return 0


if __name__ == "__main__":
    sys.exit(main())
