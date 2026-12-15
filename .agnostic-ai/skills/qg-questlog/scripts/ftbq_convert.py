#!/usr/bin/env python3
"""Convert an FTB Quests (1.21.x, SNBT) quest book into Questlog JSON.

Reads `config/ftbquests/quests/` (chapters/*.snbt, lang/<locale>.snbt,
reward_tables/*.snbt, chapter_groups.snbt) and writes a Questlog book:
`<out>/chapters/<chapter>.json` and `<out>/quests/<chapter>/<quest>.json`.

Mapping (FTB -> Questlog):

- chapter            -> chapter file; FTB chapter groups become tab order
                        (ungrouped first, then each group in FTB's order).
- quest dependencies -> `questlog:quest_complete` prerequisites; a quest with
                        `dependency_requirement: one_completed`/`one_started`
                        gets a single `questlog:or` prerequisite instead.
- item task          -> `questlog:item_obtain` (`item_craft` when
                        `only_from_crafting`), task `count` -> required_amount.
                        Task item components are dropped (FTB matches by item
                        id by default); `ftbquests:missing_item` is unwrapped.
- advancement task   -> `questlog:advancement` (criterion-level tracking is
                        lost: the whole advancement must be granted).
- checkmark task     -> `questlog:read`.
- xp / xp_levels     -> `questlog:experience` (`levels: true` for levels).
- item reward        -> `questlog:item` (components kept, ItemStack codec form).
- random / choice    -> `questlog:random` / `questlog:choice` built from the
                        referenced reward table; rewards whose table is missing
                        are dropped and reported.
- loot reward        -> dropped and reported (no Questlog equivalent of FTB
                        loot crates; use an override).
- text               -> quest subtitle + description lines; `**bold**` and
                        `&` colour codes become section-sign codes; lines that
                        are JSON text components make the description a JSON
                        component array.
- layout (x/y)       -> `sort_order`: topological order within a chapter,
                        ties broken by FTB canvas position.

Untitled FTB quests take their title from the first task (task title, item
display name from the quest graph, or advancement title from the mod jars),
mirroring how FTB Quests names them.

An overrides JSON (`--overrides`) layers hand-written polish on top of the
mechanical conversion, keyed by FTB ids so it survives re-runs:

    {
      "chapters": { "<chapter slug>": { "name": "...", "icon": {...}, ... } },
      "add_quests": { "<chapter>/<file>": { full Questlog quest JSON } },
      "quests": {
        "<FTB quest id>": {
          "title": "...", "description": "...", "icon": {...},
          "objectives": [...],        # replace
          "rewards": [...],           # replace
          "rewards_add": [...],       # append
          "lead": "...",              # paragraph placed above the description
          "file": "new_file_name",    # rename output file (and quest id)
          "...": any other Questlog quest field (set verbatim)
        }
      }
    }

Usage:
    python3 ftbq_convert.py <instance|minecraft|config|ftbquests/quests dir>
        -o <out config/questlog dir> [--graph quest_graph.json]
        [--mods-dir <mods>] [--skip-chapter <filename> ...] [--skip-invisible]
        [--main-chapter <filename>] [--overrides overrides.json]
        [--fill-descriptions] [--report report.md] [--mapping mapping.json]
        [--clean]

Stdlib only. Exit code 0 on success, 2 on usage errors.
"""

import argparse
import json
import re
import shutil
import sys
sys.dont_write_bytecode = True  # keep skill folders free of __pycache__
import zipfile
from collections import defaultdict
from pathlib import Path

# --------------------------------------------------------------------------
# SNBT parsing
# --------------------------------------------------------------------------

_NUM_RE = re.compile(r"(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)([bBsSlLfFdD]?)")
_KEY_RE = re.compile(r"[^:\s{}\[\],]+")
_BARE_RE = re.compile(r"[^\s,\]\}]+")
_ARRAY_PREFIX_RE = re.compile(r"([BIL]);")


class SnbtError(ValueError):
    pass


class _SnbtParser:
    def __init__(self, text, source=""):
        self.t = text
        self.i = 0
        self.n = len(text)
        self.source = source

    def fail(self, msg):
        line = self.t.count("\n", 0, self.i) + 1
        raise SnbtError(f"{self.source}:{line}: {msg}")

    def ws(self):
        while self.i < self.n and self.t[self.i] in " \t\r\n,":
            self.i += 1

    def value(self):
        self.ws()
        if self.i >= self.n:
            self.fail("unexpected end of input")
        c = self.t[self.i]
        if c == "{":
            return self.compound()
        if c == "[":
            return self.array()
        if c in "\"'":
            return self.string()
        return self.bare()

    def compound(self):
        self.i += 1
        out = {}
        while True:
            self.ws()
            if self.i >= self.n:
                self.fail("unterminated compound")
            if self.t[self.i] == "}":
                self.i += 1
                return out
            if self.t[self.i] in "\"'":
                key = self.string()
            else:
                m = _KEY_RE.match(self.t, self.i)
                if not m:
                    self.fail("expected key")
                key = m.group()
                self.i = m.end()
            self.ws()
            if self.i >= self.n or self.t[self.i] != ":":
                self.fail(f"expected ':' after key {key!r}")
            self.i += 1
            out[key] = self.value()

    def array(self):
        self.i += 1
        self.ws()
        m = _ARRAY_PREFIX_RE.match(self.t, self.i)
        if m:
            self.i = m.end()
        out = []
        while True:
            self.ws()
            if self.i >= self.n:
                self.fail("unterminated list")
            if self.t[self.i] == "]":
                self.i += 1
                return out
            out.append(self.value())

    def string(self):
        quote = self.t[self.i]
        self.i += 1
        buf = []
        while True:
            if self.i >= self.n:
                self.fail("unterminated string")
            c = self.t[self.i]
            if c == "\\":
                nxt = self.t[self.i + 1]
                buf.append({"n": "\n", "t": "\t"}.get(nxt, nxt))
                self.i += 2
                continue
            if c == quote:
                self.i += 1
                return "".join(buf)
            buf.append(c)
            self.i += 1

    def bare(self):
        m = _BARE_RE.match(self.t, self.i)
        if not m:
            self.fail("expected value")
        self.i = m.end()
        tok = m.group()
        if tok == "true":
            return True
        if tok == "false":
            return False
        nm = _NUM_RE.fullmatch(tok)
        if nm:
            num, suffix = nm.groups()
            if suffix in ("f", "F", "d", "D") or "." in num or "e" in num.lower():
                return float(num)
            return int(num)
        return tok


def load_snbt(path):
    p = Path(path)
    return _SnbtParser(p.read_text(encoding="utf-8"), str(p)).value()


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def find_ftbq_dir(target):
    t = Path(target).expanduser()
    for cand in (
        t,
        t / "quests",
        t / "ftbquests" / "quests",
        t / "config" / "ftbquests" / "quests",
        t / "minecraft" / "config" / "ftbquests" / "quests",
        t / ".minecraft" / "config" / "ftbquests" / "quests",
    ):
        if (cand / "chapters").is_dir():
            return cand
    return None


def find_mods_dir(ftbq_dir):
    # <mc>/config/ftbquests/quests -> <mc>/mods
    mc = ftbq_dir.parent.parent.parent
    mods = mc / "mods"
    if (mc / "pack.toml").is_file() and not any(mods.glob("*.jar")):
        # packwiz pack: <pack>/mods only holds .pw.toml metadata. Use the jars
        # staged by pack_graph.py / packwiz_resolve.py if present.
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import packwiz_resolve as pwz

            staged = pwz.default_stage_dir(mc) / "instance" / "mods"
        except Exception:
            staged = None
        if staged and staged.is_dir():
            return staged
        print(
            "warning: %s is a packwiz pack with no jars; run pack_graph.py on it "
            "first (or pass --mods-dir) so advancement titles can be resolved" % mc,
            file=sys.stderr,
        )
        return None
    return mods if mods.is_dir() else None


def slugify(text, fallback="quest"):
    text = re.sub(r"§.", "", text or "")
    text = re.sub(r"&[0-9a-fk-or]", "", text)
    s = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    s = re.sub(r"_+", "_", s)
    return (s[:48].rstrip("_")) or fallback


def chapter_slug(filename):
    # FTB appends `_<16 hex>` to disambiguate duplicate chapter names.
    return re.sub(r"_[0-9a-f]{16}$", "", filename)


def strip_codes(text):
    return re.sub(r"&[0-9a-fk-or]|§.|\*\*", "", text or "")


_FMT_TOKEN = re.compile(r"\*\*|&([0-9a-fk-or])")


def ftb_to_section(text):
    """Translate FTB markup (`**bold**`, `&x` codes) into section-sign codes.

    Bold is closed with a reset, so the active colour is re-applied after it.
    """
    out = []
    pos = 0
    color = None
    bold = False
    for m in _FMT_TOKEN.finditer(text):
        out.append(text[pos:m.start()])
        pos = m.end()
        if m.group(0) == "**":
            if not bold:
                out.append("§l")
                bold = True
            else:
                out.append("§r" + (f"§{color}" if color else ""))
                bold = False
        else:
            code = m.group(1)
            if code in "0123456789abcdef":
                color = code
                out.append(f"§{code}" + ("§l" if bold else ""))
            elif code == "r":
                color = None
                bold = False
                out.append("§r")
            else:
                out.append(f"§{code}")
    out.append(text[pos:])
    s = "".join(out)
    if bold or color:
        s += "§r"
    return s


def looks_like_json_component(line):
    s = line.strip()
    if not ((s.startswith("{") and s.endswith("}")) or (s.startswith("[") and s.endswith("]"))):
        return None
    try:
        return json.loads(s)
    except ValueError:
        return None


def build_description(lines):
    """Return a Questlog description (string, or JSON component array)."""
    lines = [l for l in lines if l is not None]
    while lines and not lines[-1].strip():
        lines.pop()
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return ""
    parsed = [looks_like_json_component(l) for l in lines]
    if not any(p is not None for p in parsed):
        return "\n".join(ftb_to_section(l) for l in lines)
    # Questlog rejects component arrays containing bare strings (the quest
    # loads as "Broken Quest"), so every element is a {"text": ...} object.
    comp = [{"text": ""}]
    for idx, (line, p) in enumerate(zip(lines, parsed)):
        if idx:
            comp.append({"text": "\n"})
        if p is None:
            comp.append({"text": ftb_to_section(line)})
        else:
            for part in p if isinstance(p, list) else [p]:
                comp.append({"text": part} if isinstance(part, str) else part)
    return comp


def prepend_lead(lead, description):
    """Put a hand-written lead paragraph above an existing description."""
    if not description:
        return lead
    if isinstance(description, list):
        return [{"text": lead + "\n\n"}] + description
    return f"{lead}\n\n{description}"


def as_lines(value):
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v) for v in value]
    return [str(value)]


# --------------------------------------------------------------------------
# Name resolution (items via graph, advancements via mod jars)
# --------------------------------------------------------------------------


class Names:
    def __init__(self, graph, mods_dir):
        self.display = graph.get("display_names", {}) if graph else {}
        self.known_items = set()
        if graph:
            for ids in graph.get("items", {}).values():
                self.known_items.update(ids)
        self.namespaces = {i.split(":", 1)[0] for i in self.known_items}
        self.mods_dir = mods_dir
        self._adv_cache = {}
        self._jar_index = None

    def item(self, item_id):
        name = self.display.get(item_id)
        if name:
            return name
        path = item_id.split(":", 1)[-1]
        return " ".join(w.capitalize() for w in path.replace("/", " ").split("_"))

    def item_exists(self, item_id):
        if not self.known_items:
            return None
        return item_id in self.known_items

    def _index_jars(self):
        self._jar_index = {}
        if not self.mods_dir:
            return
        for jar in sorted(self.mods_dir.glob("*.jar")):
            try:
                with zipfile.ZipFile(jar) as z:
                    names = set(z.namelist())
            except (zipfile.BadZipFile, OSError):
                continue
            for n in names:
                m = re.match(r"data/([^/]+)/advancements?/(.+)\.json$", n)
                if m:
                    self._jar_index.setdefault(f"{m.group(1)}:{m.group(2)}", (jar, n))

    def advancement(self, adv_id):
        if adv_id in self._adv_cache:
            return self._adv_cache[adv_id]
        if self._jar_index is None:
            self._index_jars()
        title = None
        hit = self._jar_index.get(adv_id)
        if hit:
            jar, entry = hit
            try:
                with zipfile.ZipFile(jar) as z:
                    data = json.loads(z.read(entry))
                    t = (data.get("display") or {}).get("title")
                    key = t.get("translate") if isinstance(t, dict) else None
                    if isinstance(t, str):
                        title = t
                    elif key:
                        ns = adv_id.split(":", 1)[0]
                        for lang in (f"assets/{ns}/lang/en_us.json",):
                            if lang in z.namelist():
                                title = json.loads(z.read(lang)).get(key)
                        if not title:
                            for n in z.namelist():
                                if n.endswith("/lang/en_us.json"):
                                    title = json.loads(z.read(n)).get(key) or title
                    elif isinstance(t, dict):
                        title = t.get("text")
            except (KeyError, ValueError, OSError, zipfile.BadZipFile):
                title = None
        if not title:
            path = adv_id.split(":", 1)[-1].rsplit("/", 1)[-1]
            title = " ".join(w.capitalize() for w in path.split("_"))
        self._adv_cache[adv_id] = title
        return title


# --------------------------------------------------------------------------
# Description filling (--fill-descriptions)
# --------------------------------------------------------------------------

RECIPE_VERBS = {
    "minecraft:crafting_shaped": "Crafted from",
    "minecraft:crafting_shapeless": "Crafted from",
    "create:mechanical_crafting": "Built on Mechanical Crafters from",
    "create:sequenced_assembly": "Made by Sequenced Assembly, starting from",
    "create:pressing": "Pressed in a Mechanical Press from",
    "create:mixing": "Mixed in a Basin under a Mechanical Mixer from",
    "create:compacting": "Compacted in a Basin under a Mechanical Press from",
    "create:cutting": "Cut with a Mechanical Saw from",
    "create:milling": "Ground in a Millstone from",
    "create:crushing": "Crushed with Crushing Wheels from",
    "create:deploying": "Made with a Deployer from",
    "create:item_application": "Made by using one item on another:",
    "create:filling": "Filled by a Spout from",
    "create:haunting": "Haunted by an Encased Fan blowing through soul fire, from",
    "create:splashing": "Washed by an Encased Fan blowing through water, from",
    "minecraft:smelting": "Smelted from",
    "minecraft:blasting": "Blasted from",
    "minecraft:smoking": "Smoked from",
    "minecraft:campfire_cooking": "Cooked on a campfire from",
    "minecraft:stonecutting": "Cut in a Stonecutter from",
    "minecraft:smithing_transform": "Upgraded at a Smithing Table from",
}
RECIPE_PREFERENCE = list(RECIPE_VERBS)

_TIP_KEY_RES = (
    "item.{ns}.{p}.tooltip.summary",
    "block.{ns}.{p}.tooltip.summary",
)
_EXTRA_TIP_RE = r"^(?:item|block|tooltip)\.{ns}\.{p}(?:\.tooltip(?:[._]?\d+)?|\.desc(?:ription)?(?:_\d+)?|\.line\.\d+|\.lore\d*|\.\d+)$"


class LangIndex:
    """Merged en_us lang of every mod jar (tooltips, Ponder scene text)."""

    def __init__(self, mods_dir, locale="en_us"):
        self.lang = {}
        if not mods_dir:
            return
        for jar in sorted(Path(mods_dir).glob("*.jar")):
            try:
                with zipfile.ZipFile(jar) as z:
                    for n in z.namelist():
                        if n.endswith(f"/lang/{locale}.json") and n.startswith("assets/"):
                            try:
                                data = json.loads(z.read(n).decode("utf-8", "replace"))
                            except ValueError:
                                continue
                            if isinstance(data, dict):
                                for k, v in data.items():
                                    if isinstance(v, str):
                                        self.lang.setdefault(k, v)
            except (zipfile.BadZipFile, OSError):
                continue
        self._by_prefix = defaultdict(list)
        for k in self.lang:
            parts = k.split(".")
            if len(parts) >= 3:
                self._by_prefix[".".join(parts[:3])].append(k)

    def keys_with_prefix(self, prefix):
        parts = prefix.split(".")
        return [k for k in self._by_prefix.get(".".join(parts[:3]), []) if k.startswith(prefix)]

    def summary(self, item_id):
        ns, p = item_id.split(":", 1)
        for pat in _TIP_KEY_RES:
            v = self.lang.get(pat.format(ns=ns, p=p))
            if v:
                return v
        rx = re.compile(_EXTRA_TIP_RE.format(ns=re.escape(ns), p=re.escape(p)))
        lines = []
        for prefix in (f"item.{ns}.{p}", f"block.{ns}.{p}", f"tooltip.{ns}.{p}"):
            for k in sorted(self.keys_with_prefix(prefix), key=_natural_key):
                if rx.match(k):
                    v = self.lang[k]
                    if "%" in v or not re.search(r"[A-Za-z]", v):
                        continue
                    lines.append(v.strip())
        return " ".join(lines[:4]) if lines else None

    def ponder(self, item_id):
        ns, p = item_id.split(":", 1)
        header = self.lang.get(f"{ns}.ponder.{p}.header")
        if not header:
            return None, []
        texts = []
        i = 1
        while f"{ns}.ponder.{p}.text_{i}" in self.lang:
            texts.append(self.lang[f"{ns}.ponder.{p}.text_{i}"])
            i += 1
        return header, texts


def _canonical_type(t):
    t = t or ""
    if t.endswith(("shaped", "_shaped_recipe")):
        return "minecraft:crafting_shaped"
    if t.endswith("shapeless"):
        return "minecraft:crafting_shapeless"
    return t


def _natural_key(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def highlight_create(text):
    """Create-style tooltips mark highlights with _underscores_."""
    text = text.replace("\n", " ")
    return re.sub(r"_([^_]+)_", lambda m: f"§6{m.group(1)}§r", text)


class DescriptionFiller:
    def __init__(self, graph, lang, names):
        self.lang = lang
        self.names = names
        self.recipes = defaultdict(list)
        self.tags = {}
        if graph:
            for r in graph.get("recipes", []):
                if r.get("result_item"):
                    self.recipes[r["result_item"]].append(r)
            for k, v in graph.get("tags", {}).items():
                if k.startswith("item:"):
                    self.tags[k[5:]] = v

    def best_recipe(self, item_id):
        ns = item_id.split(":", 1)[0]
        cands = [r for r in self.recipes.get(item_id, []) if r.get("conditions_met", 1)]
        if not cands:
            return None

        def score(r):
            rid = r.get("id", "")
            same_ns = rid.split(":", 1)[0] == ns
            junk = any(w in rid for w in ("conversion", "manual_only", "compat", "uncraft", "recycl", "dye", "reset"))
            t = _canonical_type(r.get("type"))
            pref = RECIPE_PREFERENCE.index(t) if t in RECIPE_PREFERENCE else len(RECIPE_PREFERENCE)
            # single-ingredient crafting recipes are usually conversions (variant swaps, un-crafting)
            single = t.startswith("minecraft:crafting") and len(r.get("ingredients", [])) < 2
            return (junk, single, not same_ns, pref, rid)

        return min(cands, key=score)

    def ingredient_name(self, ing, item_ns):
        if ing.get("kind") == "tag":
            members = self.tags.get(ing["value"], [])
            members = [m for m in members if not m.startswith("#")]
            pick = next((m for m in members if m.startswith(item_ns + ":")), None) or \
                next((m for m in members if m.startswith("minecraft:")), None) or \
                (members[0] if members else None)
            if pick:
                name = strip_codes(self.names.item(pick))
                return name if len(members) == 1 else f"any {name}"
            path = ing["value"].split(":", 1)[-1].split("/")
            return "any " + " ".join(reversed(path)).replace("_", " ")
        return strip_codes(self.names.item(ing["value"]))

    def recipe_line(self, item_id):
        r = self.best_recipe(item_id)
        if not r:
            return None
        ns = item_id.split(":", 1)[0]
        names = []
        for ing in r.get("ingredients", []):
            n = self.ingredient_name(ing, ns)
            if n not in names:
                names.append(n)
        verb = RECIPE_VERBS.get(_canonical_type(r.get("type")))
        if not verb:
            kind = r.get("type", "").split(":", 1)[-1].replace("_", " ")
            verb = f"Made via {kind} from"
        if not names:
            short = re.sub(r"(,| from| starting from|:)$", "", verb.rstrip())
            return f"§7{short} (see JEI for the recipe).§r"
        listed = names[:5]
        tail = ", ".join(listed[:-1]) + (" and " if len(listed) > 1 else "") + listed[-1]
        if len(names) > 5:
            tail += " and more"
        return f"§7{verb} {tail}.§r"

    def describe(self, objectives):
        items = [o["item"] for o in objectives if isinstance(o.get("item"), str) and not o["item"].startswith("#")]
        if not items:
            return ""
        paras = []
        first = items[0]
        summary = self.names.display.get(first + ".tooltip.summary") or (self.lang.summary(first) if self.lang else None)
        if summary:
            paras.append(highlight_create(summary))
        header, texts = self.lang.ponder(first) if self.lang else (None, [])
        if header:
            body = "\n".join(f"• {highlight_create(t)}" for t in texts[:3])
            paras.append(f"§9{header}§r" + (f"\n{body}" if body else ""))
            paras.append("§8Hover the item in JEI and hold §7[W]§8 to watch the full Ponder scene.§r")
        rec = self.recipe_line(first)
        if rec:
            paras.append(rec)
        if len(items) > 1:
            others = [strip_codes(self.names.item(i)) for i in items[1:4]]
            more = " and more" if len(items) > 4 else ""
            paras.append(f"Also collect: {', '.join(others)}{more}.")
        return "\n\n".join(paras)


# --------------------------------------------------------------------------
# Conversion
# --------------------------------------------------------------------------


ICON_FALLBACKS = {
    "ftblibrary:icons/camera": "minecraft:spyglass",
    "ftblibrary:icons/friends_group": "minecraft:player_head",
    "ftblibrary:icons/player": "minecraft:player_head",
}


class Converter:
    def __init__(self, ftbq_dir, names, locale="en_us", report=None, filler=None):
        self.dir = ftbq_dir
        self.filler = filler
        self.names = names
        self.report = report if report is not None else defaultdict(list)
        lang_path = ftbq_dir / "lang" / f"{locale}.snbt"
        self.lang = load_snbt(lang_path) if lang_path.exists() else {}
        self.tables = {}
        for f in sorted((ftbq_dir / "reward_tables").glob("*.snbt")):
            t = load_snbt(f)
            self.tables[str(t.get("id", "")).upper()] = t
        groups_path = ftbq_dir / "chapter_groups.snbt"
        groups = load_snbt(groups_path).get("chapter_groups", []) if groups_path.exists() else []
        self.group_index = {g["id"]: i + 1 for i, g in enumerate(groups)}
        self.chapters = [load_snbt(f) for f in sorted((ftbq_dir / "chapters").glob("*.snbt"))]

    def note(self, kind, msg):
        self.report[kind].append(msg)

    def tr(self, kind, obj_id, field):
        return self.lang.get(f"{kind}.{obj_id}.{field}")

    # -- items -------------------------------------------------------------

    def unwrap_item(self, item):
        """Return (item_id, components, count) for an FTB item value."""
        if isinstance(item, str):
            return item, {}, 1
        item_id = item.get("id", "minecraft:air")
        comps = dict(item.get("components") or {})
        count = item.get("count", 1)
        if item_id == "ftbquests:missing_item" and "ftbquests:missing_item" in comps:
            item_id = comps.pop("ftbquests:missing_item")
            if isinstance(item_id, dict):
                inner = item_id
                item_id = inner.get("id", "minecraft:air")
                comps = dict(inner.get("components") or {})
        return item_id, comps, count

    def check_item(self, item_id, where):
        ok = self.names.item_exists(item_id)
        if ok is False:
            self.note("missing_items", f"{where}: `{item_id}` is not in the pack inventory")
        return ok is not False

    @staticmethod
    def clean_components(comps):
        out = {}
        for k, v in comps.items():
            if k == "minecraft:custom_name" and isinstance(v, str):
                try:
                    parsed = json.loads(v)
                    v = parsed
                except ValueError:
                    pass
            out[k] = v
        return out

    # -- tasks ---------------------------------------------------------------

    def convert_task(self, task, where):
        ttype = task.get("type")
        title = self.tr("task", task["id"], "title")
        name = strip_codes(title) if title else None
        if ttype == "item":
            item_id, _comps, _ = self.unwrap_item(task["item"])
            self.check_item(item_id, where)
            obj = {
                "type": "questlog:item_craft" if task.get("only_from_crafting") else "questlog:item_obtain",
                "item": item_id,
            }
            count = int(task.get("count", 1))
            if count != 1:
                obj["required_amount"] = count
            if name:
                obj["name"] = name
            return obj, (name or self.names.item(item_id)), item_id
        if ttype == "advancement":
            adv = task["advancement"]
            obj = {"type": "questlog:advancement", "advancement": adv}
            adv_title = self.names.advancement(adv)
            obj["name"] = name or f"Advancement: {adv_title}"
            if task.get("criterion"):
                self.note("approximations", f"{where}: advancement criterion `{task['criterion']}` dropped (whole advancement required)")
            return obj, (name or adv_title), None
        if ttype == "checkmark":
            obj = {"type": "questlog:read", "name": name or "Read this quest"}
            return obj, name, None
        if ttype in ("kill",):
            obj = {"type": "questlog:entity_kill", "entity": task.get("entity", "minecraft:zombie")}
            if int(task.get("value", 1)) != 1:
                obj["required_amount"] = int(task.get("value", 1))
            return obj, name, None
        if ttype == "dimension":
            obj = {"type": "questlog:visit_dimension", "dimension": task.get("dimension")}
            return obj, name, None
        if ttype == "biome":
            obj = {"type": "questlog:visit_biome", "biome": task.get("biome")}
            return obj, name, None
        if ttype == "structure":
            obj = {"type": "questlog:visit_structure", "structure": task.get("structure")}
            return obj, name, None
        if ttype == "stat":
            obj = {"type": "questlog:stat", "stat": task.get("stat"), "required_amount": int(task.get("value", 1))}
            return obj, name, None
        self.note("unsupported", f"{where}: task type `{ttype}` has no Questlog equivalent (dropped)")
        return None, name, None

    # -- rewards -----------------------------------------------------------

    def item_reward(self, item, count, where):
        item_id, comps, icount = self.unwrap_item(item)
        if not self.check_item(item_id, where):
            return None
        count = int(count if count is not None else icount or 1)
        comps = self.clean_components(comps)
        rew = {"type": "questlog:item"}
        if comps:
            rew["item"] = {"id": item_id, "components": comps}
        else:
            rew["item"] = item_id
        if count != 1:
            rew["count"] = count
        return rew

    def table_reward(self, table_entry, where):
        if "item" in table_entry:
            return self.item_reward(table_entry["item"], table_entry.get("count"), where)
        rtype = table_entry.get("type")
        if rtype in ("xp", "xp_levels"):
            return self.convert_reward(table_entry, where)
        self.note("unsupported", f"{where}: reward-table entry `{rtype}` dropped")
        return None

    def convert_reward(self, rew, where):
        rtype = rew.get("type", "item")
        if rtype == "item":
            return self.item_reward(rew["item"], rew.get("count"), where)
        if rtype == "xp":
            return {"type": "questlog:experience", "experience": int(rew.get("xp", 0))}
        if rtype == "xp_levels":
            return {"type": "questlog:experience", "experience": int(rew.get("xp_levels", 0)), "levels": True}
        if rtype == "command":
            cmd = rew.get("command", "")
            if not cmd.startswith("/"):
                cmd = "/" + cmd
            cmd = cmd.replace("{p}", "@s")
            return {"type": "questlog:command", "command": cmd, "permission_level": int(rew.get("permission_level", 2))}
        if rtype in ("random", "choice"):
            tid = str(rew.get("table_id", "")).upper()
            table = self.tables.get(tid) if tid else None
            if not table:
                self.note("broken_rewards", f"{where}: `{rtype}` reward references no reward table (FTB showed it empty); dropped")
                return None
            entries = []
            for e in table.get("rewards", []):
                r = self.table_reward(e, where)
                if r:
                    entries.append((float(e.get("weight", 1.0)), r))
            if not entries:
                return None
            if rtype == "choice":
                return {"type": "questlog:choice", "pick_count": 1, "choices": [r for _, r in entries]}
            return {
                "type": "questlog:random",
                "roll_count": int(table.get("loot_size", 1) or 1),
                "empty_weight": int(table.get("empty_weight", 0) or 0),
                "entries": [{"weight": w, "reward": r} for w, r in entries],
            }
        if rtype == "loot":
            self.note("broken_rewards", f"{where}: `loot` crate reward has no Questlog equivalent; dropped")
            return None
        self.note("unsupported", f"{where}: reward type `{rtype}` dropped")
        return None

    # -- ordering ----------------------------------------------------------

    @staticmethod
    def order_quests(quests):
        by_id = {q["id"]: q for q in quests}
        deps = {q["id"]: [d for d in q.get("dependencies", []) if d in by_id] for q in quests}
        depth = {}

        def dep_depth(qid, stack=()):
            if qid in depth:
                return depth[qid]
            if qid in stack:
                return 0
            ds = deps[qid]
            d = 0 if not ds else 1 + max(dep_depth(x, stack + (qid,)) for x in ds)
            depth[qid] = d
            return d

        for q in quests:
            dep_depth(q["id"])
        return sorted(quests, key=lambda q: (depth[q["id"]], float(q.get("y", 0)), float(q.get("x", 0))))

    # -- main ------------------------------------------------------------------

    def run(self, skip=(), skip_invisible=False, main_chapter=None, overrides=None):
        overrides = overrides or {}
        ch_over = overrides.get("chapters", {})
        q_over = overrides.get("quests", {})

        chapters_out = {}
        quests_out = {}
        mapping = {}
        ftb_to_qid = {}
        quest_chapter = {}

        kept = []
        for ch in self.chapters:
            fn = ch["filename"]
            if fn in skip or (skip_invisible and ch.get("always_invisible")):
                self.note("skipped_chapters", f"`{fn}` ({strip_codes(self.tr('chapter', ch['id'], 'title') or fn)}, {len(ch.get('quests', []))} quests)")
                continue
            kept.append(ch)

        # first pass: ids and file names
        for ch in kept:
            fn = ch["filename"]
            cslug = "main" if fn == main_chapter else chapter_slug(fn)
            used = set()
            for q in self.order_quests(ch.get("quests", [])):
                title = self.quest_title(q)
                ov = q_over.get(q["id"], {})
                base = ov.get("file") or slugify(ov.get("title") or title)
                name = base
                i = 2
                while name in used:
                    name = f"{base}_{i}"
                    i += 1
                used.add(name)
                ftb_to_qid[q["id"]] = f"questlog:{cslug}/{name}"
                quest_chapter[q["id"]] = cslug

        all_ftb_ids = {q["id"] for ch in self.chapters for q in ch.get("quests", [])}

        for ch in kept:
            fn = ch["filename"]
            cslug = "main" if fn == main_chapter else chapter_slug(fn)
            gi = self.group_index.get(ch.get("group") or "", 0)
            name = strip_codes(self.tr("chapter", ch["id"], "title") or cslug.replace("_", " ").title())
            icon = self.icon_for(ch.get("icon"), fallback=None)
            ordered = self.order_quests(ch.get("quests", []))
            if not icon and ordered:
                icon = self.quest_icon(ordered[0])
            chapter = {
                "name": name,
                "icon": icon or {"item": "minecraft:book"},
                "order": gi * 100 + int(ch.get("order_index", 0)) * 10,
            }
            if cslug == "main":
                chapter["default_chapter"] = True
            chapter.update(ch_over.get(cslug, {}))
            chapters_out[cslug] = chapter

            for rank, q in enumerate(ordered):
                qid = ftb_to_qid[q["id"]]
                where = f"{qid} [{q['id']}]"
                quest = self.convert_quest(q, cslug, rank, where, ftb_to_qid, all_ftb_ids)
                ov = dict(q_over.get(q["id"], {}))
                ov.pop("file", None)
                add = ov.pop("rewards_add", None)
                lead = ov.pop("lead", None)
                quest.update(ov)
                if add:
                    quest["rewards"] = list(quest.get("rewards", [])) + add
                if not quest.get("description") and self.filler:
                    filled = self.filler.describe(quest.get("objectives", []))
                    if filled:
                        quest["description"] = filled
                        self.note("filled_descriptions", f"{qid} [{q['id']}]")
                if lead:
                    quest["description"] = prepend_lead(lead, quest.get("description"))
                if not quest.get("description"):
                    self.note("empty_descriptions", f"{qid} [{q['id']}]")
                if not quest.get("rewards"):
                    self.note("no_rewards", f"{qid} [{q['id']}]")
                quests_out[qid] = quest
                mapping[q["id"]] = qid

        for rel, quest in overrides.get("add_quests", {}).items():
            qid = f"questlog:{rel}"
            if qid in quests_out:
                self.note("warnings", f"add_quests entry `{rel}` collides with a converted quest; skipped")
                continue
            if quest.get("chapter") not in chapters_out:
                self.note("warnings", f"add_quests entry `{rel}` names unknown chapter `{quest.get('chapter')}`; skipped")
                continue
            quests_out[qid] = quest
            self.note("added_quests", f"{qid}")

        unknown = set(q_over) - set(mapping)
        for k in sorted(unknown):
            self.note("warnings", f"override for unknown/skipped FTB quest `{k}` ignored")
        return chapters_out, quests_out, mapping

    def quest_title(self, q):
        t = self.tr("quest", q["id"], "title")
        if t:
            return strip_codes(t)
        for task in q.get("tasks", []):
            tt = self.tr("task", task["id"], "title")
            if tt:
                return strip_codes(tt)
            if task.get("type") == "item":
                item_id, _, _ = self.unwrap_item(task["item"])
                return self.names.item(item_id)
            if task.get("type") == "advancement":
                return self.names.advancement(task["advancement"])
        return "Untitled Quest"

    def icon_for(self, icon, fallback):
        if not icon:
            return fallback
        item_id, comps, _ = self.unwrap_item(icon)
        if item_id == "ftbquests:custom_icon":
            tex = comps.get("ftbquests:icon", "")
            if tex in ICON_FALLBACKS:
                return {"item": ICON_FALLBACKS[tex]}
            return fallback
        return {"item": item_id}

    def quest_icon(self, q):
        icon = self.icon_for(q.get("icon"), None)
        if icon:
            return icon
        if q.get("ftbquestsentityvis_icon", {}).get("entity") == "minecraft:player":
            return {"item": "minecraft:player_head"}
        for task in q.get("tasks", []):
            if task.get("type") == "item":
                return {"item": self.unwrap_item(task.get("icon") or task["item"])[0]}
        return {"item": "minecraft:book"}

    def convert_quest(self, q, cslug, rank, where, ftb_to_qid, all_ftb_ids):
        title = self.quest_title(q)
        subtitle = self.tr("quest", q["id"], "quest_subtitle")
        desc_lines = as_lines(self.tr("quest", q["id"], "quest_desc"))
        lines = []
        if subtitle:
            lines.extend(as_lines(subtitle))
            if desc_lines:
                lines.append("")
        lines.extend(desc_lines)
        description = build_description(lines)

        objectives = []
        for task in q.get("tasks", []):
            obj, _, _ = self.convert_task(task, where)
            if obj:
                objectives.append(obj)
        if not objectives:
            self.note("warnings", f"{where}: no convertible tasks; quest would complete instantly")

        prereqs = []
        for d in q.get("dependencies", []):
            target = ftb_to_qid.get(d)
            if not target:
                why = "skipped chapter" if d in all_ftb_ids else "unknown quest"
                self.note("dropped_dependencies", f"{where}: dependency `{d}` ({why}) dropped")
                continue
            prereqs.append({"type": "questlog:quest_complete", "quest": target})
        req = q.get("dependency_requirement", "all_completed")
        if req in ("one_completed", "one_started") and len(prereqs) > 1:
            prereqs = [{"type": "questlog:or", "name": "Complete any one of the previous quests", "objectives": prereqs}]
            if req == "one_started":
                self.note("approximations", f"{where}: `one_started` dependency treated as one completed")

        rewards = []
        for r in q.get("rewards", []):
            conv = self.convert_reward(r, where)
            if conv:
                rewards.append(conv)

        quest = {
            "title": title,
            "description": description,
            "icon": self.quest_icon(q),
            "chapter": cslug,
            "sort_order": (rank + 1) * 10,
        }
        if prereqs:
            quest["prerequisites"] = prereqs
        quest["objectives"] = objectives
        quest["rewards"] = rewards
        if q.get("hide") or q.get("invisible"):
            quest["hidden"] = True
        if q.get("optional"):
            self.note("approximations", f"{where}: FTB `optional` flag has no Questlog equivalent")
        return quest


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------


def write_book(out_dir, chapters, quests, clean=False):
    out = Path(out_dir)
    if clean:
        for sub in ("chapters", "quests"):
            if (out / sub).exists():
                shutil.rmtree(out / sub)
    (out / "chapters").mkdir(parents=True, exist_ok=True)
    (out / "quests").mkdir(parents=True, exist_ok=True)
    for cslug, ch in chapters.items():
        (out / "chapters" / f"{cslug}.json").write_text(json.dumps(ch, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for qid, q in quests.items():
        rel = qid.split(":", 1)[1]
        p = out / "quests" / f"{rel}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(q, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


REPORT_TITLES = {
    "skipped_chapters": "Skipped chapters",
    "missing_items": "Items not in the pack inventory",
    "broken_rewards": "Rewards dropped (broken in FTB or no equivalent)",
    "dropped_dependencies": "Dependencies dropped",
    "approximations": "Approximations",
    "added_quests": "Quests added by overrides",
    "filled_descriptions": "Descriptions generated from mod tooltips / Ponder / recipes",
    "empty_descriptions": "Quests still without a description",
    "no_rewards": "Quests without rewards",
    "unsupported": "Unsupported FTB features",
    "warnings": "Warnings",
}


def render_report(report, chapters, quests, source):
    lines = ["# FTB Quests → Questlog conversion report", "", f"Source: `{source}`", ""]
    lines.append(f"Converted **{len(quests)} quests** in **{len(chapters)} chapters**.")
    lines.append("")
    lines.append("| Chapter | Quests | Tab order |")
    lines.append("|---|---|---|")
    counts = defaultdict(int)
    for q in quests.values():
        counts[q["chapter"]] += 1
    for cslug, ch in sorted(chapters.items(), key=lambda kv: kv[1].get("order", 0)):
        lines.append(f"| {ch['name']} (`{cslug}`) | {counts[cslug]} | {ch.get('order', 0)} |")
    for kind, title in REPORT_TITLES.items():
        items = report.get(kind)
        if not items:
            continue
        lines += ["", f"## {title} ({len(items)})", ""]
        lines += [f"- {i}" for i in items]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("source", help="instance, minecraft, config, or ftbquests/quests directory")
    ap.add_argument("-o", "--out", required=True, help="output questlog directory (contains chapters/ and quests/)")
    ap.add_argument("--graph", help="quest_graph.json from pack_graph.py (display names, item existence)")
    ap.add_argument("--mods-dir", help="mods folder for advancement titles (default: derived from source)")
    ap.add_argument("--locale", default="en_us")
    ap.add_argument("--skip-chapter", action="append", default=[], help="FTB chapter filename to skip (repeatable)")
    ap.add_argument("--skip-invisible", action="store_true", help="skip chapters marked always_invisible")
    ap.add_argument("--main-chapter", help="FTB chapter filename to convert as questlog:main (default chapter)")
    ap.add_argument("--overrides", help="overrides JSON layered over the conversion")
    ap.add_argument("--report", help="write a markdown conversion report here")
    ap.add_argument("--mapping", help="write FTB quest id -> Questlog quest id mapping JSON here")
    ap.add_argument("--fill-descriptions", action="store_true",
                    help="generate descriptions for text-less quests from mod tooltips, Ponder text and recipes (needs --graph)")
    ap.add_argument("--clean", action="store_true", help="remove existing chapters/ and quests/ in the output first")
    args = ap.parse_args(argv)

    ftbq = find_ftbq_dir(args.source)
    if not ftbq:
        print(f"error: no FTB Quests book (chapters/ dir) found under {args.source}", file=sys.stderr)
        return 2
    graph = None
    if args.graph:
        graph = json.loads(Path(args.graph).read_text(encoding="utf-8"))
    mods_dir = Path(args.mods_dir) if args.mods_dir else find_mods_dir(ftbq)
    names = Names(graph, mods_dir)
    overrides = json.loads(Path(args.overrides).read_text(encoding="utf-8")) if args.overrides else None

    filler = None
    if args.fill_descriptions:
        filler = DescriptionFiller(graph, LangIndex(mods_dir, args.locale), names)
    conv = Converter(ftbq, names, locale=args.locale, filler=filler)
    chapters, quests, mapping = conv.run(
        skip=set(args.skip_chapter),
        skip_invisible=args.skip_invisible,
        main_chapter=args.main_chapter,
        overrides=overrides,
    )
    write_book(args.out, chapters, quests, clean=args.clean)
    report_md = render_report(conv.report, chapters, quests, ftbq)
    if args.report:
        Path(args.report).write_text(report_md, encoding="utf-8")
    if args.mapping:
        Path(args.mapping).write_text(json.dumps(mapping, indent=2) + "\n", encoding="utf-8")
    print(f"converted {len(quests)} quests in {len(chapters)} chapters -> {args.out}")
    for kind, title in REPORT_TITLES.items():
        if conv.report.get(kind):
            print(f"  {title}: {len(conv.report[kind])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
