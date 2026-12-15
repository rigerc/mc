# Authoring against a packwiz pack

A packwiz pack (a directory with `pack.toml`) ships **metadata, not jars**:
`pack.toml`, `index.toml`, `mods/*.pw.toml`, plus loose files (`config/`,
`kubejs/`, ...). the scanner needs the jars, so
`scripts/pack_graph.py <pack>` stages the pack into a real instance first
(`scripts/packwiz_resolve.py`). Everything else (`validate.py`, `render_book.py`,
`ftbq_convert.py`) already finds `config/questlog` / `config/ftbquests` at the
pack root, because a packwiz pack root *is* a game directory.

## Requirements

- Python 3.11+ (stdlib `tomllib`).
- Java on PATH and the **packwiz CLI** (`go install github.com/packwiz/packwiz@latest`;
  `--packwiz PATH` if it is not on PATH or `~/go/bin`).
- `packwiz-installer-bootstrap.jar`: pass `--installer-jar PATH`, set
  `QG_PACKWIZ_BOOTSTRAP` (old name `QUESTGEN_PACKWIZ_BOOTSTRAP` still works), or add `--fetch-installer` once to download the
  pinned release into `~/.cache/questgen/` (the fetched/cached bootstrap is
  sha256-checked; a user-supplied `--installer-jar` is not).
- Network (Modrinth CDN, CurseForge API via the installer).

## Commands

Export first: the JEI export is the preferred recipe source (it needs the real
game, so ask the user before the second command):

```bash
mcdev export-recipes --pack <id> --check   # fresh (0) / stale (1) / missing (3), no launch
mcdev export-recipes --pack <id>           # launches the game; writes quests/.work/<id>/jei_export/
```

`pack_graph.py` uses `quests/.work/<id>/jei_export` automatically when it
exists (`--jei-export DIR` for another path). `--offline` (or no export:
CI, non-NeoForge pack, no game) falls back to the jar scan below, which marks
the graph `partial` (no KubeJS/dynamic recipes, fluids, machines, world
sources or progression gates). The staging below happens either way, because
the export is checked against the staged mod jars.

```bash
S=<skill>/scripts   # this skill's scripts folder
python3 $S/pack_graph.py <pack> -o quests/.work/<id>/quest_graph.json \
  --stage quests/.work/<id>/stage                       # stage + scan (side both)
python3 $S/pack_graph.py <pack> -o quests/.work/<id>/quest_graph.json \
  --stage quests/.work/<id>/stage --reuse-stage         # rescan, no downloads
python3 $S/pack_graph.py <pack> --offline -o quests/.work/<id>/quest_graph.json \
  --stage quests/.work/<id>/stage --reuse-stage          # jar-scan fallback (partial)
python3 $S/packwiz_resolve.py <pack> --stage quests/.work/<id>/stage  # stage only
python3 $S/validate.py <pack> quests/.work/<id>/quest_graph.json
```

Add `--side client` to scan only what a player installs, `--fetch-installer`
the first time if the bootstrap jar is missing. Always pass the
`-o`/`--stage` paths above (see SKILL.md "Where things live"), so nothing
lands in `~/.cache`.

`pack_graph.py` prints the stage and graph paths. Defaults when `--stage`/`-o`
are omitted (avoid them):

| What | Where |
|------|-------|
| Stage | `~/.cache/questgen/stage/<pack>-<hash>/` (**outside the pack**) |
| Staged instance | `<stage>/instance/` (jars + config + kubejs) |
| Graph + `.mods.md` | `<stage>/quest_graph.json` |
| Manifest | `<stage>/packwiz_manifest.json` |
| Installer log | `<stage>/installer.log` |

Never write the graph (tens of MB) into the pack: the next `packwiz refresh`
would index and ship it. `pack_graph.py` warns if `-o` points inside the pack.
KubeJS recipe dumps come from a game run, so put them in
`<stage>/instance/kubejs/dumps` and pass `--dump`.

## What staging does (and why)

1. Parses `pack.toml` and **globs `mods/**/*.pw.toml`**. `index.toml` is not
   trusted: in git checkouts it is often empty or stale.
2. Copies the pack to `<stage>/pack/` and runs `packwiz refresh` **there**. The
   user's pack is never modified.
3. Runs `packwiz-installer-bootstrap -g -s <side>` against the copy. The
   installer downloads and hash-verifies jars and resolves CurseForge entries
   (`[download] mode = "metadata:curseforge"`, no URL) itself.
4. **CurseForge-blocked mods:** some authors disable third-party downloads and
   the installer aborts the entire run on one. We drop that metafile from the
   scratch copy and retry, then report it as `unresolved` (with its CurseForge
   URL). The graph is then **partial**: that mod's items/recipes are missing,
   `validate.py` warns, and the `.mods.md` sidecar carries a banner. Download
   the jar by hand into `<stage>/instance/mods/` and rerun with
   `--reuse-stage` to include it. The resolver checks it against the hash in
   its `.pw.toml` before treating it as resolved.
5. `[option] optional` tables are stripped in the scratch copy so default-off
   optional mods are scanned too; they stay flagged `optional` in the graph.
6. `shaderpacks/` and `resourcepacks/` are pruned from the stage.

## Side and optional semantics for quest design

- `side` comes from each `.pw.toml` (`both` default). The graph carries it per
  mod (`mods[].packwiz`, shown as `Packwiz:` in the `.mods.md`).
- Default scan side is `both`. Use `--side client` to see only what a player
  installs.
- Don't make a quest require or reward items from an `optional` mod, or from a
  `client`-/`server`-only mod: `validate.py` warns on each.
- `validate.py` also warns when the pack's mod set changed since the graph was
  built (signature over `pack.toml` identity + every metafile; independent of
  `index.toml`): rerun `pack_graph.py`.

## After writing quests

Quest files are loose files in `<pack>/config/questlog/`, so the packwiz index
is now stale. Hand the user:

```bash
cd <pack> && packwiz refresh     # updates index.toml and pack.toml's index hash
```

Don't hand-edit `index.toml`/`pack.toml`, and don't run `refresh` or commit
unless the user asks. Players only get the new quests after the pack is
re-hosted / pulled (`packwiz serve` for local testing); `/ql reload` reloads
only what is on disk.
