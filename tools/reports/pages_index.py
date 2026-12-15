#!/usr/bin/env python3
"""Write index.html for the pack-report site: one card per <site>/<pack>/report.json.

    python3 -B -I tools/reports/pages_index.py <site dir> [--repo owner/name]

Reads only the report.json files that pack-report.sh writes; packs whose folder has no
report.json are listed without details. Also writes .nojekyll so Pages serves files as is.
"""
import argparse
import html
import json
from pathlib import Path

CSS = """
:root{color-scheme:dark;--bg:#0f1216;--card:#171c22;--border:#2a323c;--text:#e6e9ee;--muted:#98a3b0;--accent:#7cc4ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 system-ui,sans-serif}
main{max-width:960px;margin:0 auto;padding:40px 20px}h1{margin:0 0 6px;font-size:26px}
p.lead{margin:0 0 28px;color:var(--muted)}.grid{display:grid;gap:16px;grid-template-columns:repeat(auto-fill,minmax(280px,1fr))}
a.card{display:block;padding:18px 20px;border:1px solid var(--border);border-radius:12px;background:var(--card);color:inherit;text-decoration:none}
a.card:hover,a.card:focus{border-color:var(--accent);outline:none}.card h2{margin:0 0 2px;font-size:18px}
.card .id{color:var(--muted);font:12px ui-monospace,monospace}dl{display:grid;grid-template-columns:auto 1fr;gap:2px 12px;margin:12px 0 0;font-size:13px}
dt{color:var(--muted)}dd{margin:0}footer{margin-top:32px;color:var(--muted);font-size:12px}
"""


def card(folder: Path, repo: str) -> str:
    meta = {}
    try:
        meta = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    e = lambda v: html.escape(str(v))  # noqa: E731
    rows = []
    if meta.get("version"):
        rows.append(("Version", meta["version"]))
    if meta.get("minecraft"):
        loader = " ".join(x for x in (meta.get("loader", ""), meta.get("loader_version", "")) if x)
        rows.append(("Game", f"Minecraft {meta['minecraft']}" + (f", {loader}" if loader else "")))
    if meta.get("mods"):
        rows.append(("Mods", meta["mods"]))
    if meta.get("built"):
        rows.append(("Built", meta["built"]))
    commit = meta.get("commit", "")
    dl = "".join(f"<dt>{e(k)}</dt><dd>{e(v)}</dd>" for k, v in rows)
    if commit:
        ref = (f'<a href="https://github.com/{e(repo)}/commit/{e(commit)}">{e(commit[:7])}</a>'
               if repo else e(commit[:7]))
        if meta.get("dirty"):
            ref += " + local changes"
        dl += f"<dt>Commit</dt><dd>{ref}</dd>"
    title = meta.get("name") or folder.name
    return (f'<a class="card" href="{e(folder.name)}/"><h2>{e(title)}</h2>'
            f'<span class="id">{e(folder.name)}</span><dl>{dl}</dl></a>')


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("site", type=Path)
    ap.add_argument("--repo", default="", help="owner/name, for commit links")
    args = ap.parse_args()
    site = args.site
    packs = sorted(d for d in site.iterdir() if d.is_dir() and (d / "index.html").is_file())
    cards = "\n".join(card(d, args.repo) for d in packs) or "<p>No pack reports yet.</p>"
    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Modpack reports</title><style>{CSS}</style></head>
<body><main><h1>Modpack reports</h1>
<p class="lead">Mods, quest books and KubeJS scripts of each pack.</p>
<div class="grid">
{cards}
</div>
<footer>Built locally with tools/reports/publish.sh</footer></main></body></html>
"""
    (site / "index.html").write_text(doc, encoding="utf-8")
    (site / ".nojekyll").write_text("", encoding="utf-8")
    print(f"index: {len(packs)} pack(s)")


if __name__ == "__main__":
    main()
