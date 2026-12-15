#!/usr/bin/env python3
"""Render Boundless questpacks or a plan dir as one self-contained HTML page.

Used for workflow step 5 (plan sign-off) and step 8 (visual review before
/boundless reload). Stdlib only, no server, no mod needed.

Usage:
    python3 render_book.py <plan-dir | questpack-dir | game-dir> [-o out.html]
                           [--graph quest_graph.json] [--no-online-icons]

The page mirrors what the quest book shows: category tabs in `order`,
sub-category groups in file-name order, quests in source-path order, the
description with Boundless style codes (/r red, /l bold, /x reset ...)
applied, objectives, rewards, flags and dependency links. Categories with
`"layout": "tree"` also get an SVG map of tree_x / tree_y positions with
dependency edges. A plan dir's optional `"status"` key (planned -> written ->
validated -> tested) shows as a badge on every quest and category.

Default output: a plan dir under quests/boundless/<pack>/ writes
quests/.work/<pack>/boundless/plan_preview.html, a packwiz or Riven pack folder
writes quests/.work/<pack>/boundless/book_preview.html (never inside the
committed plan or the pack); anything else writes book_preview.html next to
the target.
Exit 0 on success, 2 when no questpack is found.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import boundless_book as bb  # noqa: E402

COLORS = {"w": "#55ffff", "r": "#ff5555", "g": "#55ff55", "b": "#5555ff", "y": "#ffff55",
          "o": "#ffaa00", "a": "#aaaaaa", "p": "#aa55ff"}
STATUS_COLORS = {"planned": "#7a7f8c", "written": "#3b82f6", "validated": "#16a34a", "tested": "#a855f7"}


def esc(s):
    return html.escape(str(s if s is not None else ""), quote=True)


VANILLA = {"0": "#000000", "1": "#0000aa", "2": "#00aa00", "3": "#00aaaa", "4": "#aa0000", "5": "#aa00aa",
           "6": "#ffaa00", "7": "#aaaaaa", "8": "#555555", "9": "#5555ff", "a": "#55ff55", "b": "#55ffff",
           "c": "#ff5555", "d": "#ff55ff", "e": "#ffff55", "f": "#ffffff"}


def styled(text, default="#d8d8d8", vanilla=False):
    """Boundless text -> HTML spans. Titles: `/` codes only (QuestTextFormatting);
    descriptions (vanilla=True): `/` codes plus `&`/section-sign vanilla codes."""
    text = text or ""
    out, seg = [], []
    color, bold, italic, obf, hl = default, False, False, False, False

    def flush():
        if not seg:
            return
        css = ["color:%s" % color]
        if bold:
            css.append("font-weight:700")
        if italic:
            css.append("font-style:italic")
        if hl:
            css.append("text-shadow:0 0 6px %s" % color)
        cls = ' class="obf"' if obf else ""
        out.append('<span%s style="%s">%s</span>' % (cls, ";".join(css), esc("".join(seg)).replace("\n", "<br>")))
        seg.clear()

    i = 0
    while i < len(text):
        ch = text[i]
        if vanilla and ch in "&\u00a7" and i + 1 < len(text) and text[i + 1].lower() in "0123456789abcdefklmnorx":
            flush()
            code = text[i + 1].lower()
            hexm = re.match(r"[&\u00a7]x((?:[&\u00a7][0-9a-fA-F]){6})", text[i:]) if code == "x" else None
            if hexm:
                color = "#" + hexm.group(1)[1::2]
                bold = italic = obf = False
                i += 14
                continue
            if code in VANILLA:
                color, bold, italic, obf = VANILLA[code], False, False, False
            elif code == "k":
                obf = True
            elif code == "l":
                bold = True
            elif code == "o":
                italic = True
            elif code == "r":
                color, bold, italic, obf, hl = default, False, False, False, False
            i += 2
            continue
        if ch == "/" and i + 1 < len(text) and text[i + 1].lower() in "wrgbyoapxlieh":
            flush()
            code = text[i + 1].lower()
            if code == "l":
                bold = not bold
            elif code == "i":
                italic = not italic
            elif code == "e":
                obf = not obf
            elif code == "h":
                hl = not hl
            elif code == "x":
                color, bold, italic, obf, hl = default, False, False, False, False
            else:
                color = COLORS[code]
            i += 2
            continue
        seg.append(ch)
        i += 1
    flush()
    return "".join(out)


def icon_url(item_id, online):
    if not online or not isinstance(item_id, str):
        return None
    base, tag = bb.item_base(item_id)
    if tag or not base.startswith("minecraft:"):
        return None
    name = base.split(":", 1)[1]
    return "https://minecraft.wiki/images/Invicon_%s.png" % "_".join(w.capitalize() for w in name.split("_"))


def icon_html(item_id, names, online, size=28):
    label = names.get(bb.item_base(item_id or "")[0], item_id or "?") if item_id else "?"
    initials = "".join(w[0] for w in str(label).replace(":", " ").replace("_", " ").split() if w)[:2].upper() or "?"
    url = icon_url(item_id, online)
    chip = '<span class="chip" style="width:%dpx;height:%dpx">%s</span>' % (size, size, esc(initials))
    if url:
        return ('<span class="ic" title="%s"><img src="%s" width="%d" height="%d" loading="lazy" '
                'onerror="this.replaceWith(this.nextElementSibling);this.remove()">%s</span>'
                % (esc(item_id), esc(url), size, size, chip.replace('class="chip"', 'class="chip" hidden')))
    return '<span class="ic" title="%s">%s</span>' % (esc(item_id), chip)


def badge(text, kind="", color=None):
    style = ' style="background:%s"' % color if color else ""
    return '<span class="badge %s"%s>%s</span>' % (kind, style, esc(text))


def status_badge(data):
    s = data.get("status") if isinstance(data, dict) else None
    if not isinstance(s, str) or not s.strip():
        return ""
    s = s.strip().lower()
    return badge(s, "status", STATUS_COLORS.get(s, "#b91c1c"))


def anchor(qid):
    return "q-" + "".join(c if c.isalnum() else "-" for c in qid)


def quest_card(rec, book, names, online, unknown):
    d = rec["data"]
    flags = []
    if rec["optional"]:
        flags.append(badge("optional", "opt"))
    if rec["repeatable"]:
        flags.append(badge("repeatable", "rep"))
    if rec["auto_complete"]:
        flags.append(badge("auto-claim", "auto"))
    if rec["hidden_under_dep"]:
        flags.append(badge("hidden until unlocked", "hid"))
    if rec["lock_after"]:
        flags.append(badge("locks after dependency", "lock"))
    if any(t.get("consumed") for t in rec["targets"]):
        flags.append(badge("consumes items/XP", "cons"))
    deps = []
    for dep in rec["deps"]:
        o = book.quests.get(dep)
        cls = "dep" if o else "dep missing"
        tag = "not " if dep in rec["incompatible"] else ""
        label = (o["name"] or dep) if o else dep + " (missing)"
        deps.append('<a class="%s" href="#%s">%s%s</a>' % (cls, anchor(dep), tag, esc(label)))
    objs = "".join("<li>%s</li>" % esc(bb.describe_target(t, names)) for t in rec["targets"]) \
        or '<li class="muted">no objectives - completes when unlocked</li>'
    rews = "".join("<li>%s</li>" % esc(x) for x in bb.describe_rewards(rec["rewards"], names)) \
        or '<li class="muted">no rewards</li>'
    warn = ""
    if unknown:
        warn = '<div class="warn">unknown IDs: %s</div>' % esc(", ".join(sorted(unknown)))
    return """
<div class="quest" id="%(a)s">
  <div class="qhead">%(icon)s<div class="qt"><div class="qn">%(name)s %(status)s</div>
  <div class="qid">%(id)s &middot; %(file)s</div></div></div>
  <div class="flags">%(flags)s</div>
  %(deps)s
  <div class="desc">%(desc)s</div>
  <div class="cols"><div><h4>Objectives</h4><ul>%(objs)s</ul></div>
  <div><h4>Rewards</h4><ul>%(rews)s</ul></div></div>
  %(warn)s
</div>""" % {
        "a": anchor(rec["id"]), "icon": icon_html(d.get("icon"), names, online),
        "name": styled(rec["name"] or rec["id"], "#ffffff"), "status": status_badge(d),
        "id": esc(rec["id"]), "file": esc(rec["source"]), "flags": "".join(flags),
        "deps": ('<div class="deps">needs: %s</div>' % ", ".join(deps)) if deps else
        '<div class="deps entry">entry quest</div>',
        "desc": styled(d.get("description") if isinstance(d.get("description"), str) else "", vanilla=True),
        "objs": objs, "rews": rews, "warn": warn,
    }


def tree_svg(recs, book, stickers=None):
    pts = {}
    for i, r in enumerate(recs):
        x = r["tree_x"] if r["tree_x"] != -1 else (i % 4 - 2) * 48
        y = r["tree_y"] if r["tree_y"] != -1 else (i // 4) * 48
        pts[r["id"]] = (x, y)
    if not pts:
        return ""
    labels = []
    for st in stickers if isinstance(stickers, list) else []:
        if isinstance(st, dict) and str(st.get("type") or "") == "text" and st.get("value"):
            labels.append((bb.as_int(st.get("x"), 0), bb.as_int(st.get("y"), 0), str(st["value"])))
    xs = [p[0] for p in pts.values()] + [x for x, _y, _t in labels]
    ys = [p[1] for p in pts.values()] + [y for _x, y, _t in labels]
    pad = 40
    minx, miny = min(xs) - pad, min(ys) - pad
    w, h = max(xs) - min(xs) + 2 * pad, max(ys) - min(ys) + 2 * pad
    lines, nodes = [], []
    for r in recs:
        for dep in r["deps"]:
            if dep in pts:
                (x1, y1), (x2, y2) = pts[dep], pts[r["id"]]
                dash = ' stroke-dasharray="4 3"' if dep in r["incompatible"] else ""
                lines.append('<line x1="%d" y1="%d" x2="%d" y2="%d" class="edge"%s/>' % (x1, y1, x2, y2, dash))
    for r in recs:
        x, y = pts[r["id"]]
        shape = str(r["data"].get("tree_background") or "square").lower()
        if shape == "circle":
            s = '<circle cx="%d" cy="%d" r="15" class="node"/>' % (x, y)
        elif shape == "diamond":
            s = '<polygon points="%d,%d %d,%d %d,%d %d,%d" class="node"/>' % (x, y - 17, x + 17, y, x, y + 17, x - 17, y)
        else:
            rx = 6 if shape == "rounded_square" else 1
            s = '<rect x="%d" y="%d" width="30" height="30" rx="%d" class="node"/>' % (x - 15, y - 15, rx)
        if bb.as_bool(r["data"].get("tree_origin"), False):
            s = s.replace('class="node"', 'class="node origin"')
        nodes.append('<a href="#%s"><g><title>%s</title>%s<text x="%d" y="%d" class="nl">%s</text></g></a>'
                     % (anchor(r["id"]), esc(r["name"] or r["id"]), s, x, y + 28,
                        esc(bb.strip_format(r["name"] or r["id"])[:18])))
    return ('<svg class="tree" viewBox="%d %d %d %d" style="max-height:%dpx">%s%s</svg>'
            % (minx, miny, w, h + 20, min(700, h + 40), "".join(lines), "".join(nodes)
               + "".join('<text x="%d" y="%d" class="sticker">%s</text>' % (x, y + 9, esc(bb.strip_format(t)))
                         for x, y, t in labels)))


def render(book, title, graph, online):
    names = (graph or {}).get("display_names") or {}
    known = set()
    for _ns, lst in ((graph or {}).get("items") or {}).items():
        known.update(lst)
    cats = sorted(book.categories.values(),
                  key=lambda c: (bb.as_int(c["data"].get("order"), 0),
                                 str(c["data"].get("name") or c["id"]).lower()))
    by_cat = {}
    for r in book.quest_list():
        by_cat.setdefault(r["category"], []).append(r)
    orphan = [c for c in by_cat if c not in book.categories]
    tabs, sections = [], []
    status_counts = {}
    for r in book.quests.values():
        s = r["data"].get("status")
        if isinstance(s, str):
            status_counts[s] = status_counts.get(s, 0) + 1
    entries = [(c["id"], c) for c in cats] + [(c, None) for c in sorted(orphan)]
    for n, (cid, cat) in enumerate(entries):
        cd = cat["data"] if cat else {}
        recs = by_cat.get(cid, [])
        cname = cd.get("name") or cid
        lock = ""
        if cd.get("dependency"):
            dep = book.quests.get(cd["dependency"])
            lock = '<div class="lockinfo">tab unlocks after claiming <a href="#%s">%s</a></div>' % (
                anchor(cd["dependency"]), esc((dep or {}).get("name") or cd["dependency"]))
        tabs.append('<button class="tab%s" data-t="c%d">%s%s <span class="n">%d</span></button>' % (
            " on" if n == 0 else "", n, icon_html(cd.get("icon"), names, online, 18),
            styled(cname, "#ffffff"), len(recs)))
        groups = {}
        for r in recs:
            groups.setdefault(r["subcategory"], []).append(r)

        def sub_key(sid):
            sc = book.subcategories.get("%s::%s" % (cid, sid)) or book.subcategories.get("::%s" % sid)
            return (0 if not sid else 1, sc["sort_key"] if sc else "~" + sid)

        body = []
        for sid in sorted(groups, key=sub_key):
            sc = book.subcategories.get("%s::%s" % (cid, sid)) or book.subcategories.get("::%s" % sid)
            if sid:
                sname = (sc["data"].get("name") if sc else None) or sid.replace("_", " ").replace("-", " ").title()
                body.append('<h3 class="sub">%s%s %s%s</h3>' % (
                    icon_html((sc or {}).get("data", {}).get("icon") or cd.get("icon"), names, online, 20),
                    styled(sname, "#ffffff"), status_badge((sc or {}).get("data", {})),
                    "" if sc else ' <span class="muted">(no sub-category file)</span>'))
            for r in groups[sid]:
                unknown = set()
                if known:
                    for i in bb.target_items(r) + [x for x, _ in bb.reward_items(r)]:
                        base, tag = bb.item_base(i)
                        if not tag and base not in known and not base.startswith("minecraft:"):
                            unknown.add(base)
                body.append(quest_card(r, book, names, online, unknown))
        tree = tree_svg(recs, book, cd.get("stickers")) if str(cd.get("layout") or "").lower() == "tree" else ""
        meta = []
        if cat:
            meta.append("order %s" % cd.get("order", 0))
            meta.append(str(cd.get("layout") or "list") + " layout")
            if bb.as_bool(cd.get("auto_complete"), False):
                meta.append("auto-claim")
            meta.append(esc(Path(cat["file"]).name))
        else:
            meta.append('<span class="bad">no category file</span>')
        sections.append('<section id="c%d" class="cat%s"><h2>%s%s %s</h2><div class="cmeta">%s</div>%s%s%s</section>' % (
            n, " on" if n == 0 else "", icon_html(cd.get("icon"), names, online, 32), styled(cname, "#ffffff"),
            status_badge(cd), " &middot; ".join(meta), lock, tree, "".join(body)))
    broken = ""
    if book.broken or book.duplicates:
        items = ["<li>%s: %s</li>" % (esc(f), esc(m)) for f, m in book.broken]
        items += ["<li>duplicate %s %s: %s / %s</li>" % (esc(k), esc(i), esc(a), esc(b)) for k, i, a, b in book.duplicates]
        broken = '<div class="broken"><h3>Load problems</h3><ul>%s</ul></div>' % "".join(items)
    packs = ", ".join("%s%s" % (esc(p["name"]), "" if p["enabled"] else " (disabled)") for p in book.packs)
    stats = "%d quests &middot; %d categories &middot; %d sub-categories &middot; questpacks: %s" % (
        len(book.quests), len(book.categories), len(book.subcategories), packs)
    if status_counts:
        stats += " &middot; " + " ".join(badge("%s %d" % kv, "status", STATUS_COLORS.get(kv[0], "#b91c1c"))
                                        for kv in sorted(status_counts.items()))
    return PAGE % {"title": esc(title), "stats": stats, "tabs": "".join(tabs),
                   "sections": "".join(sections), "broken": broken}


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>%(title)s</title>
<style>
:root{--bg:#16171c;--panel:#20222a;--line:#30333d;--fg:#e6e6e6;--muted:#8b8f9c;--acc:#7dd3fc}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,sans-serif}
header{padding:18px 24px;border-bottom:1px solid var(--line)}h1{margin:0 0 4px;font-size:20px}
.stats{color:var(--muted)}.tabs{display:flex;flex-wrap:wrap;gap:6px;padding:12px 24px;border-bottom:1px solid var(--line)}
.tab{display:flex;align-items:center;gap:6px;background:var(--panel);border:1px solid var(--line);color:var(--fg);
padding:5px 10px;border-radius:6px;cursor:pointer;font:inherit}.tab.on{border-color:var(--acc)}.tab .n{color:var(--muted)}
main{padding:16px 24px;max-width:1200px}.cat{display:none}.cat.on{display:block}
h2{display:flex;align-items:center;gap:10px;margin:4px 0}.cmeta{color:var(--muted);margin-bottom:10px}
h3.sub{display:flex;align-items:center;gap:8px;margin:22px 0 8px;padding-bottom:4px;border-bottom:1px solid var(--line)}
.quest{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:12px 14px;margin:10px 0}
.quest:target{border-color:var(--acc)}.qhead{display:flex;gap:10px;align-items:center}.qn{font-weight:600;font-size:15px}
.qid{color:var(--muted);font-size:12px;font-family:ui-monospace,monospace}.flags{margin:6px 0}
.badge{display:inline-block;font-size:11px;padding:1px 7px;border-radius:9px;background:#374151;color:#fff;margin-right:4px}
.opt{background:#6b7280}.rep{background:#0e7490}.auto{background:#15803d}.hid{background:#4b5563}.lock{background:#92400e}.cons{background:#9d174d}
.deps{font-size:13px;color:var(--muted)}.deps.entry{color:#86efac}.dep{color:var(--acc);text-decoration:none;margin-right:4px}
.dep.missing{color:#f87171}.desc{margin:8px 0;white-space:pre-wrap}.cols{display:grid;grid-template-columns:1fr 1fr;gap:12px}
h4{margin:6px 0 2px;font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}
ul{margin:0;padding-left:18px}.muted{color:var(--muted)}.warn{margin-top:6px;color:#fbbf24;font-size:12px}
.bad{color:#f87171}.lockinfo{color:#fbbf24;margin-bottom:8px}.broken{background:#3b1d1d;border:1px solid #7f1d1d;border-radius:8px;padding:8px 14px;margin:12px 24px}
.ic{display:inline-flex}.ic img{image-rendering:pixelated}.chip{display:inline-flex;align-items:center;justify-content:center;
background:#2f3340;border-radius:4px;font-size:10px;color:#cbd5e1}.chip[hidden]{display:none}
.obf{filter:blur(2px)}svg.tree{width:100%%;background:#111216;border:1px solid var(--line);border-radius:8px;margin:8px 0}
.edge{stroke:#64748b;stroke-width:2}.node{fill:#2f3340;stroke:#94a3b8;stroke-width:2}.nl{fill:#cbd5e1;font-size:9px;text-anchor:middle}.origin{stroke:#facc15}.sticker{fill:#e2e8f0;font-size:10px;font-weight:600}
@media(max-width:700px){.cols{grid-template-columns:1fr}}
</style></head><body>
<header><h1>%(title)s</h1><div class="stats">%(stats)s</div></header>
%(broken)s<nav class="tabs">%(tabs)s</nav><main>%(sections)s</main>
<script>
document.querySelectorAll('.tab').forEach(b=>b.onclick=()=>{document.querySelectorAll('.tab,.cat').forEach(e=>e.classList.remove('on'));
b.classList.add('on');document.getElementById(b.dataset.t).classList.add('on')});
function openHash(){const el=document.getElementById(location.hash.slice(1));if(!el)return;const s=el.closest('.cat');
if(s&&!s.classList.contains('on')){document.querySelector('.tab[data-t="'+s.id+'"]').click();el.scrollIntoView()}}
window.addEventListener('hashchange',openHash);document.addEventListener('click',e=>{const a=e.target.closest('a[href^="#q-"]');if(a)setTimeout(openHash,0)});openHash();
</script></body></html>"""


def default_output(target):
    """Never inside a pack or the committed plan: route repo paths to quests/.work/."""
    p = Path(target).resolve()
    parts = p.parts
    for i in range(len(parts) - 2):
        if parts[i] == "quests" and parts[i + 1] == "boundless":
            return Path(*parts[:i]) / "quests" / ".work" / parts[i + 2] / "boundless" / "plan_preview.html"
    for i in range(len(parts) - 1):
        if parts[i] == "packs" and any((Path(*parts[: i + 2]) / m).is_file() for m in ("pack.toml", "riven.json")):
            return Path(*parts[:i]) / "quests" / ".work" / parts[i + 1] / "boundless" / "book_preview.html"
    return (p if p.is_dir() else p.parent) / "book_preview.html"


# ------------------------------------------------------------------ sign-off text

def _short(i, names):
    base = bb.strip_components(i)[0]
    return names.get(base) or base.split(":", 1)[-1]


def quest_line(rec, names=None):
    """One line: objectives -> rewards, deps (the sign-off / handoff unit)."""
    names = names or {}
    objs = "; ".join(_target_text(t, names) for t in rec["targets"]) or "no objectives"
    rw = ", ".join(bb.describe_rewards(rec["rewards"], names)) or "no reward"
    deps = (" <- " + ", ".join(rec["deps"])) if rec["deps"] else ""
    name = bb.strip_format(rec["data"].get("name") or rec["id"])  # names only: IDs may contain '/i'
    return "%s%s: %s -> %s%s" % ("*" if rec["optional"] else "", name, objs, rw, deps)


def _target_text(t, names, keep=4):
    """describe_target with long alternative lists cut to `keep` entries."""
    extra = len(t["ids"]) - keep
    if extra > 0:
        return bb.describe_target(dict(t, ids=t["ids"][:keep]), names) + " or %d more" % extra
    return bb.describe_target(t, names)


def summary_markdown(book, names=None):
    """One line per quest, grouped by tab and sub-category, in list order."""
    names = names or {}
    out = ["# Quest plan summary", "",
           "%d quests in %d tabs. `*` = optional. Objectives -> rewards, `<-` dependencies." % (
               len(book.quests), len(book.categories)), ""]
    by_cat = {}
    for rec in book.quest_list():
        by_cat.setdefault(rec["category"], []).append(rec)
    order = sorted(by_cat, key=lambda c: (bb.as_int((book.categories.get(c) or {}).get("data", {}).get("order"), 0), c))
    for cid in order:
        cat = (book.categories.get(cid) or {}).get("data", {})
        flags = ", auto-claim" if bb.as_bool(cat.get("auto_complete"), False) else ""
        out.append("## %s (`%s`, %d quests%s)" % (bb.strip_format(cat.get("name") or cid), cid, len(by_cat[cid]), flags))
        sub = None
        for rec in by_cat[cid]:
            if rec["subcategory"] != sub:
                sub = rec["subcategory"]
                if sub:
                    srec = book.subcategories.get("%s::%s" % (cid, sub)) or book.subcategories.get("::%s" % sub) or {}
                    out.append("- **%s**" % bb.strip_format((srec.get("data") or {}).get("name") or sub))
            out.append("%s- `%s` %s" % ("  " if sub else "", rec["id"], quest_line(rec, names)))
        out.append("")
    return "\n".join(out)


def _quest_facts(rec, names):
    d = rec["data"]
    return {
        "name": bb.strip_format(d.get("name") or rec["id"]),
        "tab": rec["category"],
        "sub-category": rec["subcategory"],
        "dependencies": ", ".join(rec["deps"]) or "none",
        "optional": "yes" if rec["optional"] else "no",
        "objectives": "; ".join(_target_text(t, names) for t in rec["targets"]) or "none",
        "rewards": ", ".join(bb.describe_rewards(rec["rewards"], names)) or "none",
        "description": d.get("description") or "",
    }


def diff_markdown(old, new, names=None):
    """Changes from book `old` (signed off) to `new`: the handoff's deviation list."""
    names = names or {}
    out = ["# Changes since the reference plan", ""]
    added = [q for q in new.quest_list() if q["id"] not in old.quests]
    removed = [q for q in old.quest_list() if q["id"] not in new.quests]
    changed = []
    for rec in new.quest_list():
        prev = old.quests.get(rec["id"])
        if not prev:
            continue
        a, b = _quest_facts(prev, names), _quest_facts(rec, names)
        deltas = [(k, a[k], b[k]) for k in a if a[k] != b[k]]
        if deltas:
            changed.append((rec, deltas))
    gating = sum(1 for _r, ds in changed for k, _a, _b in ds if k in ("dependencies", "optional", "tab"))
    out.append("%d added, %d removed, %d changed (%d with gating changes: dependencies, optional or tab)." % (
        len(added), len(removed), len(changed), gating))
    for title, recs in (("Added", added), ("Removed", removed)):
        if recs:
            out += ["", "## %s" % title] + ["- `%s` %s" % (r["id"], quest_line(r, names)) for r in recs]
    if changed:
        out += ["", "## Changed"]
        for rec, deltas in changed:
            out.append("- `%s` %s" % (rec["id"], bb.strip_format(rec["data"].get("name") or "")))
            for k, a, b in deltas:
                if k == "description":
                    out.append("  - description reworded")
                else:
                    out.append("  - %s: %s -> %s" % (k, a or "none", b or "none"))
    old_cats, new_cats = set(old.categories), set(new.categories)
    if old_cats != new_cats:
        out += ["", "## Tabs", "- added: %s" % (", ".join(sorted(new_cats - old_cats)) or "none"),
                "- removed: %s" % (", ".join(sorted(old_cats - new_cats)) or "none")]
    return "\n".join(out) + "\n"


def load_reference(ref, target):
    """A book from a directory, or from `git archive <ref>` of the target's path."""
    p = Path(ref)
    if p.exists():
        return bb.load_book(p, include_disabled=True), None
    import subprocess
    import tarfile
    import tempfile
    tgt = Path(target).resolve()
    top = subprocess.run(["git", "-C", str(tgt if tgt.is_dir() else tgt.parent), "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True)
    if top.returncode != 0:
        raise ValueError("%r is not a directory and the target is not in a git repository" % ref)
    root = Path(top.stdout.strip())
    rel = tgt.relative_to(root)
    tmp = tempfile.TemporaryDirectory()
    proc = subprocess.run(["git", "-C", str(root), "archive", "--format=tar", ref, "--", str(rel)],
                          capture_output=True)
    if proc.returncode != 0:
        tmp.cleanup()
        raise ValueError("git archive %s -- %s failed: %s" % (ref, rel, proc.stderr.decode(errors="replace").strip()))
    import io
    with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as tf:
        tf.extractall(tmp.name, filter="data")
    return bb.load_book(Path(tmp.name) / rel, include_disabled=True), tmp


def main(argv=None):
    ap = argparse.ArgumentParser(description="Render Boundless questpacks / a plan dir to HTML")
    ap.add_argument("target")
    ap.add_argument("-o", "--out")
    ap.add_argument("--graph", help="quest_graph.json for display names and unknown-ID flags")
    ap.add_argument("--no-online-icons", action="store_true", help="no minecraft.wiki icon images")
    ap.add_argument("--include-disabled", action="store_true")
    ap.add_argument("--summary", action="store_true",
                    help="write a one-line-per-quest markdown summary (sign-off) instead of HTML")
    ap.add_argument("--diff", metavar="REF",
                    help="markdown list of changes vs a reference plan: a directory or a git ref "
                         "(e.g. HEAD, the signed-off commit) holding the same path")
    args = ap.parse_args(argv)
    book = bb.load_book(args.target, include_disabled=args.include_disabled)
    if book.kind == "none":
        print("error: no Boundless questpack under %r" % args.target, file=sys.stderr)
        return 2
    graph = None
    if args.graph:
        try:
            graph = json.loads(Path(args.graph).read_text(encoding="utf-8"))
        except Exception as e:
            print("warning: could not load graph: %s" % e, file=sys.stderr)
    names = (graph or {}).get("display_names") or {}
    if args.summary or args.diff:
        if args.diff:
            try:
                ref_book, tmp = load_reference(args.diff, args.target)
            except ValueError as e:
                print("error: %s" % e, file=sys.stderr)
                return 2
            text = diff_markdown(ref_book, book, names)
            if tmp:
                tmp.cleanup()
            stem = "plan_diff.md"
        else:
            text = summary_markdown(book, names)
            stem = "plan_summary.md"
        out = Path(args.out) if args.out else default_output(args.target).with_name(stem)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print("wrote %s (%d quests)" % (out, len(book.quests)))
        return 0
    out = Path(args.out) if args.out else default_output(args.target)
    out.parent.mkdir(parents=True, exist_ok=True)
    title = "Boundless questbook - %s" % ", ".join(p["name"] for p in book.packs)
    out.write_text(render(book, title, graph, not args.no_online_icons), encoding="utf-8")
    print("rendered %d quests in %d categories -> %s" % (len(book.quests), len(book.categories), out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
