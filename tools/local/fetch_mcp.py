#!/usr/bin/env python3
"""Download and verify the mc-mcp bridge mod (watdafawx/mc-mcp) for a pack.

usage: fetch_mcp.py <minecraft_version> <loader> <cache_dir>

Prints the verified mod jar path on stdout. The release has no checksum file, so the jar is
checked against the SHA-256 GitHub records for the release asset; that proves the download
is the file that was uploaded, not that the upload is trustworthy. A missing digest or a
mismatch fails and deletes the file. MCDEV_MCP_TAG pins a release tag (default: latest).
mc-mcp is NeoForge-only. Exit code 1 with a message on stderr when no build applies.
"""
import hashlib
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

REPO = "watdafawx/mc-mcp"
UA = {"User-Agent": "modpack-dev-tooling/1.0"}


def get(url: str, accept: str = "application/octet-stream") -> bytes:
    req = urllib.request.Request(url, headers={**UA, "Accept": accept})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def main() -> int:
    if len(sys.argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    mc, loader, cache = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    if loader != "neoforge":
        print(f"mc-mcp supports NeoForge only; this pack uses {loader or 'an unknown loader'}", file=sys.stderr)
        return 1
    tag = os.environ.get("MCDEV_MCP_TAG")
    api = f"https://api.github.com/repos/{REPO}/releases/" + (f"tags/{tag}" if tag else "latest")
    try:
        rel = json.loads(get(api, "application/vnd.github+json"))
    except Exception as e:  # noqa: BLE001 - report any network problem plainly
        print(f"could not read {api}: {e}", file=sys.stderr)
        return 1
    pat = re.compile(rf"^mcmcp-.+\+neoforge-{re.escape(mc)}\.jar$")
    asset = next((a for a in rel.get("assets", []) if pat.match(a["name"])), None)
    if not asset:
        names = ", ".join(a["name"] for a in rel.get("assets", []))
        print(f"no mc-mcp build for NeoForge {mc} in {rel.get('tag_name')} (assets: {names})", file=sys.stderr)
        return 1
    digest = asset.get("digest") or ""
    if not digest.startswith("sha256:"):
        print(f"{asset['name']} has no sha256 digest on GitHub; refusing to install it unverified", file=sys.stderr)
        return 1
    want = digest.split(":", 1)[1]

    dest = cache / "mcmcp" / rel["tag_name"]
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / asset["name"]

    def sha(p: Path) -> str:
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    if not (path.exists() and sha(path) == want):
        path.write_bytes(get(asset["browser_download_url"]))
        if sha(path) != want:
            path.unlink()
            print(f"checksum mismatch for {asset['name']}; deleted", file=sys.stderr)
            return 1
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
