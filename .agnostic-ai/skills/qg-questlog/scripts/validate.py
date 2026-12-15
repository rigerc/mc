#!/usr/bin/env python3
"""Validator + mechanical reward audit for Questlog quest books.

Used by the qg-questlog skill (workflow step 7). Checks quest and
chapter JSON structurally, then audits item rewards mechanically: related
namespace, tier vs. depth window, junk blacklist, inventory existence, and the
capability/material interleave share per chapter (with notes for small or
single-category samples).

When the quest graph carries a `questlog_schema` section (extracted from the
Questlog mod's jar by pack_graph.py), book objective/reward types are
cross-checked against the types the mod actually registers, and field keys
are checked against the mod's field vocabulary; a graph whose schema says
the Questlog mod is absent is an error.

Usage:
    python3 validate.py <instance-or-minecraft-or-config-dir> [quest_graph.json]
                        [-o report.json]
    python3 validate.py <instance-or-minecraft-or-config-dir> <quest_graph.json>
                        --check-ids <quest.json-or-dir>

A directory that directly contains `quests/` and/or `chapters/` is accepted as
a questlog root, so a draft plan dir (quests/questlog/<pack>/, same real Questlog
JSON layout as a live book) validates with exactly the same structure, schema
and reward checks - no separate plan schema. The optional `status` key used for
plan progress only warns when it holds an unknown value.

Reachability follows the game's AND semantics: top-level prerequisites are all
required, `or`/`and`/`not` groups recurse, `quest_complete` needs its target,
and every other leaf objective is assumed satisfiable. `not` is treated as
satisfiable because absence-based gating cannot be proven unsatisfiable
statically. Prerequisite cycles are reported with their path.

The tier window is the highest recipe tier reachable from a quest's own
objective items, or inherited from its prerequisite quests when those carry no
tier (None when unknown). A reward whose known tier is at least
`TIER_WINDOW_SLACK` (default 4) above that window is flagged when the graph has
enough recipe detail to rank the quest objectives. Loot-only, craftable-but-
unranked, and opaque custom-recipe outputs are not treated as unobtainable or
out of progression.

Exit code 0 = no errors (warnings allowed), 1 = errors found, 2 = usage error
(no questlog/ directory found). Without a quest graph, inventory/tier/interleave
checks degrade to warnings.
"""

import json
import re
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import graph_model as _gm  # noqa: E402  (colour families, shared with the palettes)

# objective/reward types registered by Questlog (QuestObjectiveRegistry /
# QuestRewardRegistry), with their required definition fields.
OBJ_FIELDS = {
    "block_mine": ("block",),
    "block_place": ("block",),
    "block_interact": ("block",),
    "entity_breed": ("entity",),
    "entity_death": ("entity",),
    "entity_kill": ("entity",),
    "entity_tame": ("entity",),
    "entity_approach": ("entity",),
    "item_craft": ("item",),
    "item_drop": ("item",),
    "item_equip": ("item",),
    "item_obtain": ("item",),
    "item_use": ("item",),
    "stat": ("stat",),
    "trample": ("block",),
    "enchant": (),
    "effect_added": ("effect",),
    "visit_biome": ("biome",),
    "visit_dimension": ("dimension",),
    "visit_position": (),
    "visit_structure": ("structure",),
    "quest_complete": ("quest",),
    "read": (),
    "advancement": ("advancement",),
    "unobtainable": (),
    "origin": ("origin",),
    "and": (),
    "or": (),
    "not": (),
}
REWARD_FIELDS = {
    "item": ("item",),
    "command": ("command",),
    "experience": ("experience",),
    "loot_table": ("loot_table",),
    "choice": (),
    "random": (),
}
_KNOWN_OBJECTIVES = {"questlog:" + k: v for k, v in OBJ_FIELDS.items()}
_KNOWN_REWARDS = {"questlog:" + k: v for k, v in REWARD_FIELDS.items()}

# Plan-progress values allowed in the optional `status` key of a quest/chapter
# file (draft plan dirs): planned -> written -> validated -> tested.
STATUS_VALUES = ("planned", "written", "validated", "tested")

# A reward tier this far above the reachable tier window is worth checking:
# some slack is normal (a lucky find, a mod's tiering being approximate), a
# large jump usually means an out-of-progression reward.
TIER_WINDOW_SLACK = 4

# Objective/logic groups deeper than this are rejected rather than recursed
# into forever (JSON itself cannot be cyclic, but a hand-written book can nest).
MAX_OBJECTIVE_DEPTH = 8

JUNK_PATTERNS = (
    "music_disc",
    "spawn_egg",
    "_statue",
    "_banner",
    "_trophy",
    "terrarium",
    "floating_",
    "miniature",
    "_logo",
    "_gui",
    "_in_hand",
    "_icon",
    "_placeholder",
    "command_block",
    "_xmas",
    "_christmas",
    "_halloween",
    "_easter",
    "_valentine",
    "_birthday",
    "_anniversary",
    "_spooky",
    "april_fools",
    "debug",
    "test_",
    "unknown_",
    "_variant",
)
# Two-token colours first: a compound colour name (`light_blue`, `light_gray`)
# is matched as a unit before the single-token colours, so `light`/`blue` are
# never mistaken for independent colour words. Only a single-token base colour
# prefix marks a generic dye variant; compound colour names are kept.
COLOURS = (
    "light_blue",
    "light_gray",
    "white",
    "orange",
    "magenta",
    "yellow",
    "lime",
    "pink",
    "gray",
    "cyan",
    "purple",
    "blue",
    "brown",
    "green",
    "red",
    "black",
)
_JUNK_TOKEN_PATTERNS = tuple(
    tuple(t for t in p.strip("_").split("_") if t) for p in JUNK_PATTERNS
)
_COLOUR_TOKEN_PATTERNS = tuple((c, tuple(c.split("_"))) for c in COLOURS)

CAPABILITY = (
    "machine",
    "engine",
    "controller",
    "mechanism",
    "reactor",
    "generator",
    "altar",
    "pedestal",
    "catalyst",
    "spellbook",
    "grimoire",
    "codex",
    "sword",
    "pickaxe",
    "axe",
    "bow",
    "crossbow",
    "hammer",
    "staff",
    "wand",
    "scythe",
    "spear",
    "trident",
    "shield",
    "helmet",
    "chestplate",
    "leggings",
    "boots",
    "backpack",
    "jetpack",
    "totem",
    "relic",
    "amulet",
    "ring",
    "charm",
    "talisman",
    "processor",
    "monitor",
    "grid",
    "drive",
    "crafter",
    "autocrafter",
    "manager",
    "upgrade",
    "drill",
    "press",
    # Functional items common in Create addons, storage, and computer mods.
    "computer",
    "turtle",
    "modem",
    "speaker",
    "terminal",
    "control",
    "gun",
    "seat",
    "fan",
    "wheel",
    "propeller",
    "sail",
    "burner",
    "clutch",
    "battery",
    "gearbox",
    "display",
    "vault",
    "silo",
    "motor",
    "thruster",
    "wing",
    "submarine",
    "pressurizer",
    "floater",
    "winch",
    "connector",
    "wrench",
    "anvil",
    "station",
    "hatch",
    "pump",
    "sprinkler",
    "mattock",
    "excavator",
    "barrel",
    "chest",
)

errors, warnings, notes = [], [], []


def err(quest, msg):
    errors.append("%s: %s" % (quest, msg))


def warn(quest, msg):
    warnings.append("%s: %s" % (quest, msg))


def note(quest, msg):
    notes.append("%s: %s" % (quest, msg))


def norm_type(t, prefix="questlog:"):
    t = str(t)
    return t if ":" in t else prefix + t


def chapter_id(q):
    if not isinstance(q, dict):
        return "questlog:main"
    ch = q.get("chapter", "questlog:main")
    if not isinstance(ch, str) or not ch:
        return "questlog:main"
    return ch if ":" in ch else "questlog:" + ch


def _has_token_sequence(tokens, sequence):
    """True when `sequence` appears contiguously in `tokens`."""
    n = len(sequence)
    if not n or n > len(tokens):
        return False
    return any(tokens[i : i + n] == list(sequence) for i in range(len(tokens) - n + 1))


def _tokens(short):
    return [t for t in re.split(r"[^a-z0-9]+", short.lower()) if t]


def is_junk(item_id, colour_keep=None):
    """Junk blacklist. A base-colour prefix marks a generic dye variant, except
    the DEFAULT variant of its family (create:white_sail, minecraft:white_dye):
    `colour_keep` is graph_model.colour_defaults(inventory); without a graph
    the white variant is the default."""
    short = str(item_id).split(":", 1)[-1]
    if "." in short:
        return True
    tokens = _tokens(short)
    if not tokens:
        return False
    if any(_has_token_sequence(tokens, p) for p in _JUNK_TOKEN_PATTERNS):
        return True
    for _name, colour_tokens in _COLOUR_TOKEN_PATTERNS:
        if tokens[: len(colour_tokens)] == list(colour_tokens):
            # Compound colour names are consumed before the single-token
            # colours below; only a base colour marks a generic variant.
            if len(colour_tokens) != 1:
                return False
            if colour_keep is not None:
                return item_id not in colour_keep
            return colour_tokens[0] != "white"
    return False


def _as_list(value):
    return value if isinstance(value, list) else []


def _sort_order(q):
    """sort_order for sorting/duplicate checks, ignoring malformed values."""
    if not isinstance(q, dict):
        return 0
    value = q.get("sort_order", q.get("order", 0))
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _prereqs(q):
    if not isinstance(q, dict):
        return []
    return _as_list(q.get("prerequisites", q.get("requirements", [])))


def _objective_children(o):
    """[(key, index, child), ...] for an and/or objective's children."""
    out = []
    if not isinstance(o, dict):
        return out
    for key in ("objectives", "children"):
        for i, child in enumerate(_as_list(o.get(key))):
            out.append((key, i, child))
    return out


def _walk_goal_children(node):
    """Children of a prerequisite/objective node, regardless of logic type."""
    out = [c for _key, _i, c in _objective_children(node)]
    child = node.get("objective") if isinstance(node, dict) else None
    if isinstance(child, dict):
        out.append(child)
    return out


def _quest_id_of(node):
    if not isinstance(node, dict):
        return None
    if norm_type(node.get("type", "")).split(":", 1)[-1] != "quest_complete":
        return None
    target = node.get("quest")
    return target if isinstance(target, str) else None


def quest_prereq_refs(q, known):
    """Known quest IDs referenced by quest_complete anywhere in prerequisites."""
    out, stack = [], list(_prereqs(q))
    seen = 0
    while stack and seen < 4096:  # pathological books must not hang validation
        seen += 1
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        target = _quest_id_of(node)
        if target in known:
            out.append(target)
        stack.extend(_walk_goal_children(node))
    return out


def _goal_satisfied(node, reachable, depth=0):
    """AND/OR/NOT satisfiability of one prerequisite under the current set."""
    if not isinstance(node, dict):
        return False
    if depth > 64:
        return True
    base = norm_type(node.get("type", "")).split(":", 1)[-1]
    if base == "quest_complete":
        return node.get("quest") in reachable
    if base == "or":
        children = _walk_goal_children(node)
        return any(_goal_satisfied(c, reachable, depth + 1) for c in children)
    if base == "and":
        children = _walk_goal_children(node)
        return all(_goal_satisfied(c, reachable, depth + 1) for c in children)
    if base == "not":
        # Absence-based gating cannot be proven unsatisfiable statically.
        return True
    # Every other leaf objective is something the player can do.
    return True


def compute_reachability(quests):
    """Fixed point under AND semantics: a quest unlocks when all prereqs do."""
    reachable = set()
    changed = True
    while changed:
        changed = False
        for qid, q in quests.items():
            if qid in reachable or not isinstance(q, dict):
                continue
            if all(_goal_satisfied(p, reachable) for p in _prereqs(q)):
                reachable.add(qid)
                changed = True
    return reachable


def _find_cycle(start, refs, allowed, finished):
    """One cycle path from `start` (iterative DFS), or None."""
    path, position = [start], {start: 0}
    stack = [(start, iter(refs.get(start, [])))]
    while stack:
        node, children = stack[-1]
        advanced = False
        for target in children:
            if target not in allowed:
                continue
            if target in position:
                return path[position[target] :] + [target]
            if target in finished:
                continue
            position[target] = len(path)
            path.append(target)
            stack.append((target, iter(refs.get(target, []))))
            advanced = True
            break
        if not advanced:
            stack.pop()
            position.pop(node, None)
            finished.add(node)
    return None


def find_prereq_cycles(quests, dead):
    """Cycle paths among unreachable quests (one per cyclic region, deduped)."""
    known = set(quests)
    refs = {
        qid: [r for r in quest_prereq_refs(quests[qid], known) if r in dead]
        for qid in dead
    }
    finished, cycles, seen_cycles = set(), [], set()
    for qid in sorted(dead):
        if qid in finished:
            continue
        cycle = _find_cycle(qid, refs, dead, finished)
        if cycle:
            key = frozenset(cycle)
            if key not in seen_cycles:
                seen_cycles.add(key)
                cycles.append(cycle)
    return cycles


def compute_depths(quests):
    """Longest quest_complete prerequisite chain, cycle-safe (fixed point)."""
    known = set(quests)
    refs = {
        qid: quest_prereq_refs(q, known)
        for qid, q in quests.items()
        if isinstance(q, dict)
    }
    depth = {qid: 0 for qid in quests}
    # A DAG settles in at most len(quests) passes; the cap keeps a cycle from
    # growing forever while still giving its members a stable depth.
    for _ in range(len(quests) + 1):
        changed = False
        for qid, parents in refs.items():
            if not parents:
                continue
            candidate = 1 + max((depth.get(p, 0) for p in parents), default=0)
            if candidate > depth[qid]:
                depth[qid] = candidate
                changed = True
        if not changed:
            break
    return depth


def compute_tier_windows(quests, tiers):
    """Per quest: own objective-item tier max, else inherited from prereqs."""
    known = set(quests)
    refs = {
        qid: quest_prereq_refs(q, known)
        for qid, q in quests.items()
        if isinstance(q, dict)
    }
    windows = {}
    for qid, q in quests.items():
        ids = []
        collect_item_ids(q.get("objectives") if isinstance(q, dict) else [], ids)
        own = [
            tiers[i]
            for i in ids
            if isinstance(tiers.get(i), (int, float))
            and not isinstance(tiers.get(i), bool)
        ]
        windows[qid] = max(own) if own else None
    # Inherit only where there is no own window; a cycle simply never inherits.
    for _ in range(len(quests) + 1):
        changed = False
        for qid, parents in refs.items():
            if windows.get(qid) is not None:
                continue
            inherited = [
                windows[p]
                for p in parents
                if isinstance(windows.get(p), (int, float))
                and not isinstance(windows.get(p), bool)
            ]
            if inherited:
                windows[qid] = max(inherited)
                changed = True
        if not changed:
            break
    return windows


def _item_id(value):
    """Item ID from either a plain string or an {"id": ...} item object."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict) and isinstance(value.get("id"), str):
        return value["id"]
    return None


def _gate_note(g):
    """' [gate: ...]' text from a graph progression_gate entry, else ''."""
    if not isinstance(g, dict) or not g:
        return ""
    bits = []
    if g.get("machine"):
        bits.append("machine %s (tier %s)" % (g["machine"], g.get("machine_tier")))
    if g.get("heat"):
        bits.append("%s via %s (tier %s)" % (g["heat"], g.get("heat_machine"), g.get("heat_tier")))
    if g.get("dimension"):
        bits.append("%s only (floor %s)" % (g["dimension"], g.get("dimension_floor")))
    if g.get("cycle"):
        bits.append("machine/recipe cycle, craft depth used")
    return " [gate: %s]" % "; ".join(bits) if bits else ""


def is_capability(item_id, machines=()):
    """Capability = a JEI machine/catalyst (graph `machines` keys) or a
    tool/controller/etc. by name."""
    if item_id in machines:
        return True
    short = item_id.split(":", 1)[-1].lower()
    return any(re.search(r"(?:^|_)%s(?:_|$)" % re.escape(m), short) for m in CAPABILITY)


def find_questlog_dir(target):
    """Resolve a questlog root: a dir holding quests/ and/or chapters/.

    Accepts an instance dir, a minecraft/config dir, a questlog dir, or a draft
    plan dir laid out the same way (quests/questlog/<pack>/).
    """
    p = Path(target)
    # a Riven pack keeps the live book under overrides/{common,client,server}/config
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import riven_resolve as rvn

        riven_cfgs = [d / "config" for d in rvn.game_dirs(p)]
    except Exception:  # pragma: no cover
        riven_cfgs = []
    for cand in (
        p,
        p / "config",
        p / "minecraft" / "config",
        p / ".minecraft" / "config",
        *riven_cfgs,
    ):
        if (cand / "questlog").is_dir():
            return cand / "questlog"
    if p.is_dir() and ((p / "quests").is_dir() or (p / "chapters").is_dir()):
        return p
    return None


def load_book(qdir):
    quests, chapters, broken = {}, {}, []
    for f in sorted((qdir / "quests").rglob("*.json")):
        qid = "questlog:" + f.relative_to(qdir / "quests").with_suffix("").as_posix()
        try:
            quests[qid] = json.loads(f.read_text(encoding="utf-8"))
        except Exception as e:
            broken.append("%s: JSON parse error: %s" % (qid, e))
    for f in sorted((qdir / "chapters").glob("*.json")):
        try:
            chapters["questlog:" + f.stem] = json.loads(f.read_text(encoding="utf-8"))
        except Exception as e:
            broken.append("chapter questlog:%s: JSON parse error: %s" % (f.stem, e))
    return quests, chapters, broken


def mod_registry(schema, kind):
    """Normalized type ids the pack's Questlog mod registers ("" when unknown)."""
    if not schema:
        return set()
    return {norm_type(t) for t in (schema.get(kind + "_types") or [])}


def schema_vocabulary(schema, kind):
    """Allowed field keys per the mod jar's schema (empty set when unknown)."""
    if not schema:
        return set()
    allowed = set(schema.get(kind + "_common") or [])
    for v in (schema.get(kind + "_fields") or {}).values():
        allowed.update(v)
    return allowed


def check_chapters(chapters):
    """Structure checks for chapter files (they are not part of quest loops)."""
    defaults, by_order = [], {}
    for cid, c in chapters.items():
        if not isinstance(c, dict):
            err(cid, "chapter file is not a JSON object")
            continue
        name = c.get("name")
        if not isinstance(name, str) or not name.strip():
            err(cid, "missing or empty name")
        icon = c.get("icon")
        if not (
            (isinstance(icon, str) and icon.strip())
            or (
                isinstance(icon, dict)
                and isinstance(icon.get("item") or icon.get("texture"), str)
                and (icon.get("item") or icon.get("texture")).strip()
            )
        ):
            err(cid, "missing icon (item-ID string or {item|texture} object)")
        order = c.get("order")
        if order is not None and (
            not isinstance(order, int) or isinstance(order, bool)
        ):
            err(cid, "order must be an integer")
        elif isinstance(order, int):
            by_order.setdefault(order, []).append(cid)
        if c.get("default_chapter") is True:
            defaults.append(cid)
    if len(defaults) > 1:
        err(
            "(book)",
            "more than one default_chapter chapter: %s" % ", ".join(defaults),
        )
    for order, ids in sorted(by_order.items()):
        if len(ids) > 1:
            warn(
                "(book)",
                "chapters %s share order %d - tab order is ambiguous"
                % (", ".join(ids), order),
            )


def check_structure(quests, chapters, schema=None):
    check_chapters(chapters)
    for qid, q in quests.items():
        if not isinstance(q, dict):
            err(qid, "quest file is not a JSON object")
            continue
        if not isinstance(q.get("title"), str) or not q["title"].strip():
            err(qid, "missing or empty title")
        d = q.get("description")
        if isinstance(d, list):
            if any(isinstance(x, str) for x in d):
                err(
                    qid,
                    "description is an array containing plain strings - Questlog "
                    "cannot parse this and the quest loads as 'Broken Quest'; "
                    "use a plain string or JSON text components",
                )
            elif not d:
                err(qid, "description array is empty")
        elif not isinstance(d, str):
            err(qid, "missing description")
        icon = q.get("icon")
        if icon is not None and not (
            isinstance(icon, str)
            or (isinstance(icon, dict) and ("item" in icon or "texture" in icon))
        ):
            err(qid, "icon must be an item-ID string or {item|texture} object")
        so = q.get("sort_order", q.get("order"))
        if so is not None and not isinstance(so, int):
            err(qid, "sort_order must be an integer")
        ch = q.get("chapter", "questlog:main")
        ch_id = chapter_id(q)
        if ch_id not in chapters:
            err(qid, "chapter %r has no chapter file" % ch)

        prereqs = q.get("prerequisites", q.get("requirements", []))
        if not isinstance(prereqs, list):
            err(qid, "prerequisites must be a list")
            prereqs = []
        for i, r in enumerate(prereqs):
            label = "prerequisite[%d]" % i
            if not isinstance(r, dict):
                err(qid, "%s is not an object: %r" % (label, r))
                continue
            check_objective(qid, r, label, quests, schema)

        objs = q.get("objectives", [])
        if not isinstance(objs, list):
            err(qid, "objectives must be a list")
            objs = []
        if not objs:
            warn(qid, "no objectives - completes instantly (OK only for lore quests)")
        for i, o in enumerate(objs):
            check_objective(qid, o, "[%d]" % i, quests, schema)
        failures = q.get("failures", [])
        if not isinstance(failures, list):
            err(qid, "failures must be a list")
            failures = []
        for i, f in enumerate(failures):
            check_objective(qid, f, "failure[%d]" % i, quests, schema)
        rewards = q.get("rewards", [])
        if not isinstance(rewards, list):
            err(qid, "rewards must be a list")
            rewards = []
        for i, r in enumerate(rewards):
            check_reward(qid, r, "[%d]" % i, schema)

    # Optional plan-progress key (`status`: planned/written/validated/tested).
    # The game ignores it; an unrecognised value is a warning, never an error.
    for obj_id, obj in list(quests.items()) + list(chapters.items()):
        s = obj.get("status") if isinstance(obj, dict) else None
        if s is not None and (
            not isinstance(s, str) or s.strip().lower() not in STATUS_VALUES
        ):
            warn(
                obj_id,
                "unknown status %r (expected one of %s)"
                % (s, ", ".join(STATUS_VALUES)),
            )

    # per-chapter sort_order duplicates
    by_ch = {}
    for qid, q in quests.items():
        by_ch.setdefault(chapter_id(q) if isinstance(q, dict) else "questlog:main", []).append(qid)
    for ch, members in by_ch.items():
        orders = [_sort_order(quests[m]) for m in members]
        orders = [o for o in orders if o is not None]
        if len(orders) != len(set(orders)):
            warn(ch, "duplicate sort_order values in chapter")

    # Book-level reachability. A quest is an entry if all of its prerequisites
    # are already satisfied (top-level prerequisites are an AND). Follow the
    # fixed point across quest_complete chains under AND/OR/NOT semantics.
    # Chapters are organizational, so only quests that can never trigger are
    # errors; a chapter entered through another chapter's chain is legitimate.
    reachable = compute_reachability(quests)
    dead = set(quests) - reachable
    if dead:
        cycles = find_prereq_cycles(quests, dead)
        in_cycle = {qid for cycle in cycles for qid in cycle[:-1]}
        for cycle in cycles:
            err(
                "(book)",
                "prerequisite cycle: %s (these quests can never trigger)"
                % " -> ".join(cycle),
            )
        dependent = dead - in_cycle
        if dependent:
            err(
                "(book)",
                "unreachable quests (depend on a quest that can never trigger): %s"
                % ", ".join(sorted(dependent)),
            )


def check_objective(qid, o, label, quests, schema=None, depth=0):
    if depth > MAX_OBJECTIVE_DEPTH:
        err(
            qid,
            "objective %s nests deeper than %d levels"
            % (label, MAX_OBJECTIVE_DEPTH),
        )
        return
    if not isinstance(o, dict) or "type" not in o:
        err(qid, "objective %s without type" % label)
        return
    t = norm_type(o["type"])
    base = t.split(":", 1)[1]
    registered = mod_registry(schema, "objective")
    if t not in _KNOWN_OBJECTIVES:
        if registered and t in registered:
            pass  # registered by the pack's Questlog even if this table is older
        else:
            err(qid, "objective %s has unknown type %r" % (label, t))
            return
    elif registered and t not in registered:
        warn(
            qid,
            "objective %s type %r is not registered by the pack's Questlog "
            "%s - typo or mod-version mismatch?"
            % (label, t, (schema or {}).get("version") or "(unknown version)"),
        )
    for field in _KNOWN_OBJECTIVES.get(t, ()):
        if not o.get(field):
            err(qid, "objective %s (%s) missing field %r" % (label, base, field))
    if base == "quest_complete":
        target = o.get("quest")
        if target and target not in quests:
            err(qid, "objective %s references unknown quest %r" % (label, target))
    if base in ("and", "or"):
        children = _objective_children(o)
        if not children:
            err(qid, "objective %s (%s) has empty objectives list" % (label, base))
        for key, i, child in children:
            check_objective(
                qid,
                child,
                "%s.%s[%d]" % (label, key, i),
                quests,
                schema,
                depth + 1,
            )
    if base == "not":
        child = o.get("objective")
        if not isinstance(child, dict):
            err(qid, "objective %s (not) missing child objective" % label)
        else:
            check_objective(
                qid, child, "%s.objective" % label, quests, schema, depth + 1
            )
    allowed = schema_vocabulary(schema, "objective")
    if allowed:
        for k in o:
            if k != "type" and k not in allowed:
                warn(
                    qid,
                    "objective %s (%s) field %r is not in Questlog %s's schema"
                    % (label, base, k, (schema or {}).get("version") or "jar"),
                )


def check_reward(qid, r, label, schema=None):
    if not isinstance(r, dict) or "type" not in r:
        err(qid, "reward %s without type" % label)
        return
    t = norm_type(r["type"])
    base = t.split(":", 1)[1]
    registered = mod_registry(schema, "reward")
    if t not in _KNOWN_REWARDS:
        if registered and t in registered:
            pass  # registered by the pack's Questlog even if this table is older
        else:
            err(qid, "reward %s has unknown type %r" % (label, t))
            return
    elif registered and t not in registered:
        warn(
            qid,
            "reward %s type %r is not registered by the pack's Questlog %s "
            "- typo or mod-version mismatch?"
            % (label, t, (schema or {}).get("version") or "(unknown version)"),
        )
    for field in _KNOWN_REWARDS.get(t, ()):
        if not r.get(field):
            err(qid, "reward %s (%s) missing field %r" % (label, base, field))
    allowed = schema_vocabulary(schema, "reward")
    if allowed:
        for k in r:
            if k != "type" and k not in allowed:
                warn(
                    qid,
                    "reward %s (%s) field %r is not in Questlog %s's schema"
                    % (label, base, k, (schema or {}).get("version") or "jar"),
                )
    if base == "random":
        entries = r.get("entries")
        if not isinstance(entries, list):
            entries = []
        if not entries:
            err(qid, "reward %s (random) has no entries" % label)
        for j, e in enumerate(entries):
            if not isinstance(e, dict) or "reward" not in e:
                err(
                    qid,
                    "random entry %d of reward %s lacks a reward object" % (j, label),
                )
            elif (
                not isinstance(e.get("weight", 1), (int, float))
                or e.get("weight", 1) < 0
            ):
                err(qid, "random entry %d of reward %s has invalid weight" % (j, label))
        empty = r.get("empty_weight", 0)
        if isinstance(empty, (int, float)) and empty > 0:
            heaviest = max(
                (
                    e.get("weight", 1)
                    for e in entries
                    if isinstance(e, dict)
                    and isinstance(e.get("weight", 1), (int, float))
                ),
                default=0,
            )
            if empty >= heaviest:
                warn(
                    qid,
                    "random reward %s: empty_weight >= heaviest entry - "
                    "nothing may be the most likely outcome" % label,
                )
    if base == "choice" and not isinstance(r.get("choices"), list):
        err(qid, "reward %s (choice) has no choices" % label)


def check_pack(quests, graph, target):
    """Pack-aware checks for a packwiz or Riven pack; only runs when the graph carries a
    `packwiz` or `riven` section."""
    pw, backend = None, ""
    if isinstance(graph, dict):
        for name in ("packwiz", "riven"):
            if isinstance(graph.get(name), dict) and graph[name]:
                pw, backend = graph[name], name
                break
    if not pw:
        return
    unresolved = pw.get("unresolved") or []
    if unresolved:
        warn(
            "(pack)",
            "graph is partial: %d mod(s) could not be downloaded (%s) - item "
            "existence/tier checks for their namespaces may false-positive"
            % (len(unresolved), ", ".join(str(u.get("filename") or u.get("id")) for u in unresolved)),
        )
    # staleness: has the pack's mod set changed since the graph was built?
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        if backend == "riven":
            import riven_resolve as rvn

            root = rvn.find_pack_root(target, search_up=6)
            current = rvn.mods_signature(root) if root else None
        else:
            import packwiz_resolve as pwz

            root = pwz.find_pack_root(target)
            current = pwz.mods_signature(root) if root else None
        if root and pw.get("signature") and current != pw["signature"]:
            warn(
                "(pack)",
                "the pack's mods changed since the graph was built "
                "(staged %s) - rerun pack_graph.py" % pw.get("staged_at", "?"),
            )
        mc = (pw.get("pack") or {}).get("minecraft")
        ql_mc = ((graph.get("questlog_schema") or {}).get("minecraft_version") or "")
        if mc and ql_mc and mc != ql_mc:
            warn("(pack)", "pack targets Minecraft %s but the Questlog schema reports %s" % (mc, ql_mc))
    except Exception as e:  # never let a stale-check problem block validation
        warn("(pack)", "staleness check skipped: %s" % e)

    # namespace -> (side, optional) via the annotated mod entries
    ns_info = {}
    for m in _as_list(graph.get("mods")):
        if not isinstance(m, dict):
            continue
        info = m.get("packwiz") if isinstance(m.get("packwiz"), dict) else m.get("riven")
        # older graphs recorded jars whose mods.toml lists dependencies first
        # (Controlify) as mod id 'minecraft': never let a mod claim the game's namespaces
        if isinstance(info, dict) and m.get("id") and str(m["id"]).lower() not in ("minecraft", "neoforge", "c"):
            ns_info[str(m["id"]).lower()] = (m.get("name") or m["id"], info)
    for qid, q in quests.items():
        ids = []
        collect_item_ids(q, ids)
        for ns in sorted({i.split(":", 1)[0].lower() for i in ids}):
            hit = ns_info.get(ns)
            if not hit:
                continue
            name, info = hit
            if info.get("optional"):
                warn(
                    qid,
                    "uses items from optional mod %s (%s) - players who disable it "
                    "cannot complete or claim this" % (name, ns),
                )
            if info.get("side") == "client":
                warn(qid, "uses items from client-only mod %s (%s) - not present on a dedicated server" % (name, ns))
            elif info.get("side") == "server":
                warn(qid, "uses items from server-only mod %s (%s) - not present on clients" % (name, ns))


check_packwiz = check_pack  # old name, kept for callers


def default_chapter_id(chapters):
    """ID of the chapter flagged default_chapter (None when not marked)."""
    for cid, c in chapters.items():
        if isinstance(c, dict) and c.get("default_chapter"):
            return cid
    return None


def vanilla_coverage(items):
    """'full' | 'partial' coverage of vanilla item IDs in a graph inventory.

    pack_graph.py only includes vanilla items it can reach from mod recipes
    or loot unless --vanilla-dir was passed, so a missing common ID doesn't
    mean the ID is wrong. A handful of sentinels that exist in every game
    tell the two cases apart.
    """
    if not items:
        return "partial"
    sentinels = (
        "minecraft:torch",
        "minecraft:oak_log",
        "minecraft:iron_pickaxe",
        "minecraft:campfire",
        "minecraft:apple",
    )
    return "full" if all(s in items for s in sentinels) else "partial"


def iter_item_rewards(reward, label, depth=0):
    """Yield (item_id, label) for every item reward nested in a reward tree.

    Handles `questlog:item` (string or `{"id": ...}` object), `choice`
    (`choices` or `rewards`) and `random` (`entries[].reward` /
    `entries[].rewards`). Labels carry the nesting path for audit messages.
    """
    if not isinstance(reward, dict) or depth > 16:
        return
    base = norm_type(reward.get("type", "questlog:item")).split(":", 1)[-1]
    if base == "item":
        item_id = _item_id(reward.get("item"))
        if item_id:
            yield item_id, label
    elif base == "choice":
        for key in ("choices", "rewards"):
            children = reward.get(key)
            if not isinstance(children, list):
                continue
            for j, child in enumerate(children):
                yield from iter_item_rewards(
                    child, "%s.%s[%d]" % (label, key, j), depth + 1
                )
    elif base == "random":
        entries = reward.get("entries")
        if not isinstance(entries, list):
            return
        for j, entry in enumerate(entries):
            if not isinstance(entry, dict):
                continue
            child = entry.get("reward")
            if isinstance(child, dict):
                yield from iter_item_rewards(
                    child, "%s.entries[%d].reward" % (label, j), depth + 1
                )
            children = entry.get("rewards")
            if isinstance(children, list):
                for k, child in enumerate(children):
                    yield from iter_item_rewards(
                        child,
                        "%s.entries[%d].rewards[%d]" % (label, j, k),
                        depth + 1,
                    )


def reward_audit(quests, graph, default_chapter=None):
    noted = {}  # one-shot notes (vanilla coverage) shared across quests
    items = set()
    graph_items = graph.get("items")
    if isinstance(graph_items, dict):
        for _ns, lst in graph_items.items():
            items.update(_as_list(lst))
    # progression_tier (craft depth raised by machine/heat/dimension gates) when
    # the graph has it; plain craft depth (`tiers`) otherwise.
    tiers = graph.get("tiers") if isinstance(graph.get("tiers"), dict) else {}
    if isinstance(graph.get("progression_tier"), dict) and graph["progression_tier"]:
        tiers = graph["progression_tier"]
    prog_gate = (
        graph.get("progression_gate")
        if isinstance(graph.get("progression_gate"), dict)
        else {}
    )
    machines = (
        set(graph["machines"]) if isinstance(graph.get("machines"), dict) else set()
    )
    colour_keep = _gm.colour_defaults(items)
    palettes = graph.get("palettes") if isinstance(graph.get("palettes"), dict) else {}
    mod_metadata = (
        graph.get("mod_metadata")
        if isinstance(graph.get("mod_metadata"), dict)
        else {}
    )
    craftable = set(_as_list(graph.get("craftable")))
    recipe_outputs = set()
    recipe_outputs_with_items = set()
    for recipe in _as_list(graph.get("recipes")):
        if not isinstance(recipe, dict):
            continue
        result = recipe.get("result_item")
        if not isinstance(result, str):
            continue
        recipe_outputs.add(result)
        ingredients = _as_list(recipe.get("ingredients"))
        if any(
            isinstance(ingredient, dict)
            and ingredient.get("kind") == "item"
            and isinstance(ingredient.get("value"), str)
            for ingredient in ingredients
        ):
            recipe_outputs_with_items.add(result)
    opaque_recipe_outputs = recipe_outputs - recipe_outputs_with_items
    loot = (
        graph.get("obtainable_from_loot")
        if isinstance(graph.get("obtainable_from_loot"), dict)
        else {}
    )
    world = (
        graph.get("world_sources")
        if isinstance(graph.get("world_sources"), dict)
        else {}
    )
    windows = compute_tier_windows(quests, tiers)
    depths = compute_depths(quests)

    def audit_key(kv):
        q = kv[1]
        chapter = q.get("chapter", "") if isinstance(q, dict) else ""
        return (str(chapter), _sort_order(q))

    for qid, q in sorted(quests.items(), key=audit_key):
        if not isinstance(q, dict):
            continue
        obj_ns = set()
        objective_items = []
        collect_item_ids(q.get("objectives"), objective_items)
        for item_id in objective_items:
            obj_ns.add(item_id.split(":", 1)[0])
        related_namespaces = set(obj_ns)
        if obj_ns:
            # Vanilla items and namespaces shipped alongside a content mod are
            # common, intentional support rewards for addon quests. Checking
            # only the objective's namespace mislabels these as unrelated.
            related_namespaces.add("minecraft")
            for objective_namespace in obj_ns:
                metadata = mod_metadata.get(objective_namespace)
                if isinstance(metadata, dict):
                    related_namespaces.update(
                        ns
                        for ns in _as_list(
                            metadata.get("item_namespaces")
                        ) + _as_list(metadata.get("depends"))
                        if isinstance(ns, str)
                    )
        for it in dict.fromkeys(objective_items):
            if (items and not it.startswith("#") and it not in items
                    and not (it.startswith("minecraft:") and vanilla_coverage(items) == "partial")):
                warn(qid, "objective item %r not found in scanned inventory%s" % (
                    it, " (a fluid, not an item?)" if it.startswith("fluid:") else ""))
        window = windows.get(qid)
        depth = depths.get(qid, 0)
        for i, reward in enumerate(_as_list(q.get("rewards"))):
            for it, label in iter_item_rewards(reward, "[%d]" % i):
                ns = it.split(":", 1)[0]
                if items and it not in items:
                    if ns == "minecraft" and vanilla_coverage(items) == "partial":
                        if not noted.get("vanilla"):
                            noted["vanilla"] = True
                            warn(
                                "(graph)",
                                "vanilla coverage incomplete (graph built without "
                                "--vanilla-dir) - minecraft: reward IDs are not "
                                "verified against the inventory",
                            )
                    else:
                        warn(
                            qid,
                            "reward %s item %r not found in scanned inventory"
                            % (label, it),
                        )
                if is_junk(it, colour_keep):
                    warn(
                        qid,
                        "reward %s item %r matches the junk blacklist" % (label, it),
                    )
                if related_namespaces and ns not in related_namespaces:
                    warn(
                        qid,
                        "reward %s item %r namespace %s is not a related content "
                        "namespace for objective namespaces %s"
                        % (label, it, ns, sorted(obj_ns)),
                    )
                if tiers:
                    t = tiers.get(it)
                    if t is None:
                        # The graph can know that an item has a recipe while
                        # lacking enough ingredient data to assign a tier
                        # (e.g. dynamic mod recipes). Don't call such a reward
                        # unobtainable; reserve this warning for items with no
                        # scanned recipe/craftable/loot source at all.
                        loot_sources = loot.get(it) or world.get(it)
                        if loot_sources or it in craftable or it in recipe_outputs:
                            pass  # known source, but tier is not rankable
                        elif ns == "minecraft" and vanilla_coverage(items) == "partial":
                            pass  # vanilla data not scanned - tier unknown, not suspicious
                        else:
                            warn(
                                qid,
                                "reward %s item %r has no recipe-graph tier and no "
                                "loot source - how does the player obtain it?"
                                % (label, it),
                            )
                    elif (
                        isinstance(t, (int, float))
                        and not isinstance(t, bool)
                        and isinstance(window, (int, float))
                        and not isinstance(window, bool)
                        and t >= window + TIER_WINDOW_SLACK
                        and not (
                            objective_items
                            and all(
                                item_id in opaque_recipe_outputs
                                for item_id in objective_items
                            )
                        )
                    ):
                        warn(
                            qid,
                            "reward %s item %r tier %s is above the reachable tier "
                            "window %s (depth %d, slack %d)%s"
                            % (label, it, t, window, depth, TIER_WINDOW_SLACK,
                               _gate_note(prog_gate.get(it))),
                        )

    # Interleave share per chapter (capability vs. non-capability item rewards).
    # Treat a small sample or a single-category chapter as a note: themed books
    # (food, ammo, upgrades) can reasonably lean heavily toward one category.
    # Only mixed chapters with enough data get an actionable balance warning.
    if palettes:
        by_ch = {}
        for qid, q in quests.items():
            by_ch.setdefault(
                chapter_id(q) if isinstance(q, dict) else "questlog:main", []
            ).append(qid)
        for ch, members in by_ch.items():
            if ch == default_chapter:
                continue
            caps, total, non_vanilla = 0, 0, 0
            for m in members:
                q = quests[m]
                if not isinstance(q, dict):
                    continue
                for r in _as_list(q.get("rewards")):
                    if not isinstance(r, dict):
                        continue
                    if norm_type(r.get("type", "")) == "questlog:item":
                        item_id = _item_id(r.get("item"))
                        if not item_id:
                            continue
                        total += 1
                        caps += 1 if is_capability(item_id, machines) else 0
                        if not item_id.startswith("minecraft:"):
                            non_vanilla += 1
            if total >= 10 and non_vanilla:
                share = caps / total
                if caps == 0 or caps == total:
                    note(
                        ch,
                        "capability reward share %.0f%% over %d item rewards; "
                        "single-category chapters may have a valid theme-specific "
                        "mix" % (share * 100, total),
                    )
                elif abs(share - 0.41) > 0.25:
                    warn(
                        ch,
                        "capability reward share %.0f%% over %d item rewards "
                        "(target ~40%%, warned outside 16-66%%: mostly materials, ~1 capability item per 2-3 rewards)"
                        % (share * 100, total),
                    )
            elif total >= 4 and non_vanilla:
                note(
                    ch,
                    "capability reward mix has only %d item rewards; sample is "
                    "too small for a reliable ratio audit" % total,
                )


def collect_item_ids(node, out):
    """Recursively gather every item ID under an `item` key.

    Accepts both the plain `"item": "ns:id"` form and the item-object form
    `"item": {"id": "ns:id", "components": ...}` used for enchanted rewards.
    """
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "item":
                item_id = _item_id(v)
                if item_id and ":" in item_id and not item_id.startswith("#"):
                    out.append(item_id)
                if isinstance(v, dict):
                    collect_item_ids(v, out)
            else:
                collect_item_ids(v, out)
    elif isinstance(node, list):
        for x in node:
            collect_item_ids(x, out)


def check_ids(paths, graph):
    """Draft-time item-ID check: only verifies IDs against the inventory.

    Returns exit code: 1 if any ID is unknown, 3 if none is unknown but some
    could not be verified, else 0.
    """
    items = set()
    if not isinstance(graph, dict):
        print(
            "error: quest_graph.json could not be loaded - cannot check IDs "
            "against the pack inventory",
            file=sys.stderr,
        )
        return 2
    for _ns, lst in (graph.get("items") or {}).items():
        items.update(_as_list(lst))
    colour_keep = _gm.colour_defaults(items)
    partial_vanilla = vanilla_coverage(items) == "partial"
    if partial_vanilla:
        print(
            "note: vanilla coverage incomplete - minecraft: IDs missing from the "
            "graph are reported as UNVERIFIED (rescan with a --vanilla-dir that "
            "holds assets/minecraft/lang/en_us.json to check them)"
        )
    files = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            files.extend(sorted(p.rglob("*.json")))
        else:
            files.append(p)
    bad = 0
    unverified = 0
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception as e:
            print("ERROR %s: JSON parse error: %s" % (f, e))
            bad += 1
            continue
        ids = []
        collect_item_ids(data, ids)
        for i in sorted(set(ids)):
            if i not in items:
                if partial_vanilla and i.startswith("minecraft:"):
                    print("UNVERIFIED %s: item %r" % (f, i))
                    unverified += 1
                    continue
                print("ERROR %s: item %r not in pack inventory" % (f, i))
                bad += 1
            elif is_junk(i, colour_keep):
                print("WARN  %s: item %r matches the junk blacklist" % (f, i))
    print(
        "check-ids: %d file(s), %d unknown ID(s), %d unverified ID(s), "
        "%d inventory items" % (len(files), bad, unverified, len(items))
    )
    return 1 if bad else 3 if unverified else 0


def main():
    import argparse

    ap = argparse.ArgumentParser(
        description="Validate a Questlog quest book or a draft plan dir"
    )
    ap.add_argument(
        "target",
        help="instance, minecraft dir, config dir containing questlog/, or a plan "
        "dir holding chapters/ + quests/ (e.g. quests/questlog/<pack>/)",
    )
    ap.add_argument(
        "graph",
        nargs="?",
        default=None,
        help="quest_graph.json from pack_graph.py (enables reward audit)",
    )
    ap.add_argument("-o", "--out", default=None, help="write full report JSON here")
    ap.add_argument(
        "--check-ids",
        nargs="+",
        default=None,
        metavar="FILE_OR_DIR",
        help="draft-time check: verify item IDs in the given quest JSON "
        "file(s)/folder against the graph inventory, then exit (skips the "
        "full book validation)",
    )
    args = ap.parse_args()

    # `--check-ids` needs no book, so accept `validate.py <graph> --check-ids ...`
    if args.check_ids and not args.graph and Path(args.target).is_file():
        args.graph = args.target

    graph = None
    if args.graph:
        try:
            with open(args.graph, encoding="utf-8") as fh:
                graph = json.load(fh)
            if not isinstance(graph, dict):
                warn("(graph)", "%s is not a JSON object" % args.graph)
                graph = None
        except Exception as e:
            warn("(graph)", "could not load %s: %s" % (args.graph, e))
    elif args.check_ids:
        print(
            "error: --check-ids needs a quest_graph.json (positional argument 2)",
            file=sys.stderr,
        )
        return 2

    if args.check_ids:
        return check_ids(args.check_ids, graph)

    qdir = find_questlog_dir(args.target)
    if not qdir:
        print(
            "error: no questlog/ directory found under %r" % args.target,
            file=sys.stderr,
        )
        return 2

    quests, chapters, parse_broken = load_book(qdir)
    print("book: %s | quests: %d | chapters: %d" % (qdir, len(quests), len(chapters)))
    for b in parse_broken:
        err("(parse)", b)

    if graph is None:
        warn(
            "(graph)",
            "no quest_graph.json given - reward inventory/tier checks skipped",
        )
    schema = None
    if graph is not None:
        schema = graph.get("questlog_schema")
        if schema is None:
            warn(
                "(schema)",
                "graph has no questlog_schema (older pack_graph run?) - rerun "
                "pack_graph.py to enable mod-schema checks",
            )
        elif not schema.get("jar"):
            err(
                "(schema)",
                "Questlog mod not found among the scanned mods - quest "
                "definitions will not load in this pack",
            )
        else:
            print(
                "questlog mod: %s (v%s) | %d objective types, %d reward types "
                "read from the mod jar"
                % (
                    schema.get("jar"),
                    schema.get("version") or "?",
                    len(schema.get("objective_types") or []),
                    len(schema.get("reward_types") or []),
                )
            )
    if graph is not None:
        reward_audit(quests, graph, default_chapter=default_chapter_id(chapters))
        check_pack(quests, graph, args.target)

    check_structure(quests, chapters, schema)

    for w in warnings:
        print("WARN  " + w)
    for n in notes:
        print("NOTE  " + n)
    for e in errors:
        print("ERROR " + e)
    print(
        "result: %d error(s), %d warning(s), %d note(s)"
        % (len(errors), len(warnings), len(notes))
    )

    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(
                {"errors": errors, "warnings": warnings, "notes": notes},
                fh,
                indent=2,
            )
        print("report -> %s" % args.out)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
