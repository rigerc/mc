"""Mod-context helpers shared by the quest skills' pack_graph.py (qg-questlog, qg-boundless).

Kept byte-identical in both skills.
"""

import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
from pathlib import Path


def _is_junk_mod(entry: dict) -> bool:
    mid = str(entry.get("id") or "")
    jar = str(entry.get("jar") or "")
    if entry.get("junk_jar"):
        return True
    return bool(jar) and (mid == jar or mid.lower().endswith(".jar"))

def _is_library_like(entry: dict) -> bool:
    """Conservative heuristic for non-content support mods."""
    hay = " ".join(
        str(entry.get(k) or "")
        for k in ("id", "name", "jar")
    ).lower()
    tokens = ("lib", "library", "api", "core", "common", "framework", "mixin", "connector", "compat")
    return any(tok in hay for tok in tokens)

def classify_mod_context_scope(entry: dict) -> str:
    """Return the narrowest scope this mod belongs to: questline|content|relevant|all."""
    if entry.get("content_mod") or int(entry.get("item_count") or 0) > 0:
        if entry.get("questline_worthy"):
            return "questline"
        return "content"
    if _is_junk_mod(entry):
        return "all"
    has_desc = bool(str(entry.get("description") or "").strip())
    if has_desc and not _is_library_like(entry):
        return "relevant"
    return "all"

def render_mod_context(data: dict, scope: str = "content") -> str:
    """Render a compact agent-readable Markdown summary of scanned mods."""
    scope = (scope or "content").lower()
    if scope not in ("questline", "content", "relevant", "all"):
        scope = "content"
    mod_metadata = data.get("mod_metadata") or {}
    items = data.get("items") or {}
    # Build entries from mod_metadata; fall back to mods list.
    entries = []
    seen = set()
    for mid, m in sorted(mod_metadata.items(), key=lambda kv: (str(kv[1].get("name") or kv[0]).lower(), kv[0])):
        seen.add(mid)
        entries.append(m)
    # include mods list entries not present in mod_metadata (rare)
    for m in data.get("mods") or []:
        mid = (m.get("id") or "").strip()
        if not mid or mid in seen:
            continue
        seen.add(mid)
        entries.append(m)

    def in_scope(entry: dict) -> bool:
        level = classify_mod_context_scope(entry)
        if scope == "all":
            return True
        if scope == "relevant":
            return level in ("questline", "content", "relevant")
        if scope == "content":
            return level in ("questline", "content")
        return level == "questline"  # questline scope

    scoped = [m for m in entries if in_scope(m)]
    hidden = [m for m in entries if not in_scope(m)]
    junk_hidden = [m for m in hidden if _is_junk_mod(m)]
    other_hidden = [m for m in hidden if not _is_junk_mod(m)]

    extra_namespaces = sorted(
        ns for ns in items.keys()
        if ns not in seen and ns not in ("minecraft",) and len(items.get(ns) or []) > 0
    )

    lines = []
    lines.append("# Mod context")
    lines.append("")
    total = len(entries)
    with_desc = sum(1 for m in entries if (m.get("description") or "").strip())
    content_total = sum(1 for m in entries if classify_mod_context_scope(m) in ("questline", "content"))
    questline_total = sum(1 for m in entries if classify_mod_context_scope(m) == "questline")
    lines.append(
        "Scanned %d mods (%d with descriptions, %d with questable items, %d questline-worthy). Showing %d mods (scope: %s)."
        % (total, with_desc, content_total, questline_total, len(scoped), scope)
    )
    lines.append("")
    pw_section = data.get("packwiz") or {}
    if pw_section.get("unresolved"):
        lines.append(
            "**Partial scan:** %d packwiz mod(s) could not be downloaded and are missing below: %s."
            % (len(pw_section["unresolved"]), ", ".join(u["filename"] for u in pw_section["unresolved"]))
        )
        lines.append("")
    lines.append("Use this to understand what each mod adds before writing chapter intros, quest descriptions, and reward palettes.")
    if scope != "all":
        lines.append("Non-questable/support mods are collapsed below to reduce noise; use `--context-scope all` for full metadata.")
    lines.append("")

    def render_entry(m: dict):
        mid = str(m.get("id") or m.get("jar") or "unknown")
        name = str(m.get("name") or mid)
        ver = str(m.get("version") or "").strip()
        desc = str(m.get("description") or "").strip()
        authors = m.get("authors") or []
        if isinstance(authors, str):
            authors = [authors]
        homepage = str(m.get("homepage") or "").strip()
        sources = str(m.get("sources") or "").strip()
        issues = str(m.get("issues") or "").strip()
        depends = m.get("depends") or []
        if isinstance(depends, str):
            depends = [depends]
        item_count = m.get("item_count")
        jar = str(m.get("jar") or "").strip()

        heading = "## %s (`%s`)" % (name, mid) if name != mid else "## `%s`" % mid
        lines.append(heading)
        lines.append("")
        facts = []
        if ver:
            facts.append("- Version: %s" % ver)
        if item_count:
            facts.append("- Items in pack: %s" % item_count)
        elif mid in items:
            facts.append("- Items in pack: %s" % len(items[mid]))
        rc = m.get("recipe_count")
        if rc is not None:
            prc = int(m.get("processing_recipe_count") or 0)
            mt = m.get("max_tier")
            ql = str(m.get("questline_complexity") or "")
            bits = ["%d recipes" % int(rc)]
            if prc:
                bits.append("%d processing" % prc)
            if isinstance(mt, int) and mt >= 0:
                bits.append("max tier %d" % mt)
            label = " (%s)" % ql if ql else ""
            facts.append("- Recipe profile: %s%s" % (", ".join(bits), label))
        if authors:
            facts.append("- Authors: %s" % ", ".join(str(a) for a in authors[:8]))
        if homepage:
            facts.append("- Homepage: %s" % homepage)
        if sources:
            facts.append("- Sources: %s" % sources)
        if issues:
            facts.append("- Issues: %s" % issues)
        if depends:
            deps = ", ".join(str(d) for d in depends[:12])
            if len(depends) > 12:
                deps += ", ..."
            facts.append("- Depends: %s" % deps)
        pwz_info = m.get("packwiz") or m.get("riven")
        if pwz_info:
            bits = ["side %s" % pwz_info.get("side", "both"), "source %s" % pwz_info.get("source", "?")]
            if pwz_info.get("optional"):
                bits.append("OPTIONAL (players may disable it - don't hard-require its items)")
            facts.append("- %s: %s" % ("Packwiz" if m.get("packwiz") else "Riven", ", ".join(bits)))
        if jar:
            facts.append("- Jar: `%s`" % jar)
        if facts:
            lines.extend(facts)
            lines.append("")
        if desc:
            lines.append(desc)
            lines.append("")
        elif scope == "all":
            lines.append("_No description metadata found in jar._")
            lines.append("")

    for m in scoped:
        render_entry(m)

    if other_hidden:
        if scope == "questline":
            lines.append("## Other installed mods (not questline-worthy / no direct questable items)")
            lines.append("")
            lines.append("Collapsed to reduce noise (no/low-complexity recipes, libraries/integrations/client/support mods, or no detectable item namespace).")
        else:
            lines.append("## Other installed mods (no direct questable items)")
            lines.append("")
            lines.append("Collapsed to reduce noise (libraries/integrations/client/support mods, or no detectable item namespace).")
        lines.append("")
        for m in other_hidden:
            mid = str(m.get("id") or m.get("jar") or "unknown")
            name = str(m.get("name") or mid)
            desc = str(m.get("description") or "").strip()
            reason = ""
            if m.get("content_mod"):
                ql = str(m.get("questline_complexity") or "")
                rc = int(m.get("recipe_count") or 0)
                prc = int(m.get("processing_recipe_count") or 0)
                mt = m.get("max_tier")
                parts = [ql or "simple", "%d recipes" % rc]
                if prc:
                    parts.append("%d processing" % prc)
                if isinstance(mt, int) and mt >= 0:
                    parts.append("max tier %d" % mt)
                reason = "; ".join(parts)
            elif _is_junk_mod(m):
                reason = "junk jar"
            elif not m.get("description"):
                reason = "no description/items"
            else:
                reason = "no questable items"
            if desc:
                desc = " ".join(desc.split())
                if len(desc) > 120:
                    desc = desc[:117].rstrip() + "..."
                lines.append("- **%s** (`%s`) [%s]: %s" % (name, mid, reason, desc))
            else:
                lines.append("- **%s** (`%s`) [%s]" % (name, mid, reason))
        lines.append("")

    if junk_hidden:
        lines.append("## Omitted library/junk jar entries")
        lines.append("")
        lines.append("Skipped %d jar-name/nested library entries with no useful quest context." % len(junk_hidden))
        lines.append("")

    if extra_namespaces:
        lines.append("## Other item namespaces")
        lines.append("")
        lines.append("These namespaces appear in scanned items but have no mod jar metadata entry:")
        lines.append("")
        for ns in extra_namespaces:
            lines.append("- `%s` (%d items)" % (ns, len(items.get(ns) or [])))
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"

def annotate_packwiz(data: dict, manifest: dict) -> None:
    """Attach packwiz side/optional/source to each scanned mod, joined on the
    jar filename (`mods[].jar` == the metafile's resolved `filename`)."""
    by_file = {m["filename"]: m for m in manifest["mods"] if m.get("filename")}
    tag_keys = ("side", "optional", "source", "project_id")
    entries = list(data.get("mods") or []) + list((data.get("mod_metadata") or {}).values())
    for e in entries:
        m = by_file.get(e.get("jar"))
        if m:
            e["packwiz"] = {k: m[k] for k in tag_keys}

def annotate_riven(data: dict, manifest: dict) -> None:
    """Riven counterpart of annotate_packwiz: attach side/optional/group/source to each
    scanned mod under `riven`, joined on the jar filename. Grouped entries are optional
    (players pick the group), but riven does not stage them, so they only show up here
    when a graph is built with their group installed."""
    by_file = {m["filename"]: m for m in manifest["mods"] if m.get("filename")}
    entries = list(data.get("mods") or []) + list((data.get("mod_metadata") or {}).values())
    for e in entries:
        m = by_file.get(e.get("jar"))
        if m:
            e["riven"] = {"side": m.get("side", "both"), "optional": bool(m.get("optional")),
                          "group": m.get("group"), "source": m.get("source_type"),
                          "project_id": m.get("project_id")}

def _default_context_out(graph_out: Path) -> Path:
    """Default mod-context path next to the graph output."""
    name = graph_out.name
    if name.endswith(".json"):
        name = name[: -len(".json")] + ".mods.md"
    else:
        name = name + ".mods.md"
    return graph_out.with_name(name)

def _default_out(root: Path) -> Path:
    """Default output path: next to the pack, not in the caller's CWD."""
    if root.name == "mods":
        return root.parent / "quest_graph.json"
    return root / "quest_graph.json"
