# Dual pack backend plan: packwiz and Riven

**Status:** proposed
**Date:** 2026-12-15
**Decision:** support **both** tools — each pack in `packs/<id>/` is either a packwiz pack or a
Riven pack. Never both manifests in one pack.
**Supersedes:** the packwiz-only plan of the same date.

## Why both, and what changed

Riven's CLI on `master` now has `riven test` (`src/cli/test.rs`, pushed 2026-12-14):

- builds the current Riven project, installs it client-side into Riven's own test instance
  `_dev-<project id>` (`~/.local/share/riven/instances/_dev-<id>/minecraft` on Linux), and launches
  the game until it exits; `--json` prints `{instance, code, crash}`;
- `riven test --pull` copies config drift from the test instance back into `overrides/` (`--new` also
  takes files the game created);
- it is **not in a release yet**: latest release is v1.3.2 (2026-11-11); your installed binary is
  1.3.2. Using `test` needs a master/next build, and `riven test` uses Riven's configured account and
  launcher settings (no offline flag, no `--account`, no memory/Java flags).

Riven still cannot replace packwiz for everything: 1.3.2 has no CurseForge export (only `mrpack`,
`prism`, `riven`), and configs live under `overrides/{common,client,server}/`, not at the pack root.
So the target is peer formats, each with its native workflow, sharing the same repo tooling through a
backend contract.

**Native authoring.** A Riven pack is created and maintained with Riven's own CLI: `riven init`,
`riven add`, `riven remove`, `riven update`, `riven pin`/`unpin`, `riven bump`. `riven import packwiz`
is not part of the authoring path — at most it is a read-only comparison or migration audit in a scratch
folder. `mcdev new-pack --format riven` runs `riven init`, and `pack-add` runs `riven add`; no packwiz
scaffolding or import is used to build a repo Riven pack.

## Backend contract

Detection is by marker file in the pack folder; a pack with both markers is an error.

| | **packwiz** (`pack.toml`) | **Riven** (`riven.json`) |
|---|---|---|
| Manifest | `pack.toml`, `index.toml`, `mods/*.pw.toml` | `riven.json` (never hand-edit) |
| Loose files / configs | pack root (`config/`, `kubejs/`, ...) | `overrides/{common,client,server}/` |
| Committed binaries | `mods/*.jar` only if referenced | `local/` |
| Generated / ignored | exports in pack root (`*.zip`, `*.mrpack`) | `dist/`, `exports/`, `.riven/` |
| Add/remove/update | `packwiz modrinth|curseforge add`, `remove`, `update` | `riven add`, `remove`, `update` |
| Refresh / validate | `packwiz refresh` + `mcdev check` | `riven check` (no refresh step) |
| Version bump | edit `version` in `pack.toml`, `packwiz refresh` | `riven bump [to]` |
| Local install into Prism | `packwiz-installer` via local HTTP server | `riven export riven --out` then `riven install <file> --dir <mc dir> --side client` |
| Native launch | n/a (Prism only) | `riven test` (Riven launcher instance `_dev-<id>`) |
| Exports | CurseForge client/server zip, Modrinth `.mrpack` | Modrinth `.mrpack`, Prism zip (no CurseForge) |
| CI | existing 4 workflows | build + update + check jobs; no index refresh, CF jobs skipped |
| Updates | weekly `packwiz update --all` | weekly `riven update`; loader bump needs a spike |

**Config root for tooling.** packwiz: the pack root. Riven: `overrides/common` is the default config
root (and where quest books should live so both sides see them); client/server-only files stay in
`overrides/client` / `overrides/server`. The report builder should read the *installed instance* for
both backends instead of parsing pack roots.

## Backend selection in commands (required)

Every slash command and agent that creates or operates on a pack must establish the backend
explicitly; it must never silently assume one.

1. **Named pack:** read the marker (`pack.toml` or `riven.json`), state the detected backend in the
   response, and use that backend's native commands. If both markers exist, stop and ask the user
   which one is authoritative; do not delete either.
2. **No pack named, several packs:** ask which pack first. Its marker decides the backend; do not ask
   a second backend question unless the user wants to change the pack's format (a migration, not a
   normal edit).
3. **Creating a pack or no marker exists:** ask the user: **"Should this pack use packwiz or Riven?"**
   There is no silent default. Briefly state the trade-off (packwiz: CurseForge + Modrinth exports,
   pack-root configs; Riven: native `riven test`/`--pull`, `overrides/`, Modrinth/Prism exports only)
   and wait for the answer. In non-interactive runs, require an explicit `--format`/argument.
4. **Runtime choice when both apply:** for a Riven pack, `pack-test`/`mcdev` must ask whether to launch
   through the Prism dev instance (keeps the MCP bridge, spark and dev options) or native
   `riven test` (Riven account/settings, no bridge) unless the user already chose. A packwiz pack has
   only the Prism path.
5. **Stay in one format:** never add/update a Riven pack with packwiz commands (or the reverse), and
   never create both manifests. If the user asks for the other tool on an existing pack, say that it
   is a migration and confirm before touching files.
6. **Record the answer** in the command's reply ("Backend: Riven") so follow-up commands and the user
   stay consistent.

Per command:

| Command | When it asks |
|---|---|
| `pack-new` | Always asks packwiz vs Riven, unless `--format`/the user already answered. No default. |
| `pack-add` | If no target pack or a marker is missing/both; otherwise states the detected backend and uses its native add. |
| `pack-audit` | If no pack is named; backend follows the pack, and Riven packs also get `riven check`. |
| `pack-release` | Confirms the detected backend before bump/export; asks if no target or both markers. |
| `pack-test` | Asks runtime for a Riven pack (Prism dev vs native `riven test`); packwiz is Prism-only. |
| `pack-perf`, `pack-docs` | Ask only if no target pack is named; otherwise use the detected backend. |
| `mod-scout`, `pack-auditor` | Include the target backend in the brief; ask if the pack/format is ambiguous. |
| `playtester` | Uses the running instance; if several are possible, ask which one (the bridge exists only on the Prism instance). |

## Work plan

### Phase 0 — Riven spike (no repo changes)

Goal: validate the contract before writing tooling. Use a master/next `riven` build and a throwaway
folder (optionally the same mod set as `packs/pack-new`, 26 mods).

1. Author natively: `riven init --mc 1.21.1 --loader neoforge@<version>`, then `riven add` a mix of
   Modrinth, CurseForge-only (direct file URL) and local-jar entries. Confirm `riven.json` +
   `overrides/{common,client,server}` + `local/` layout, optional groups, sides, `url` sources and
   `unmatched`; run `riven check --json`. Optionally run `riven import packwiz <copy> --json` on a
   scratch copy only to compare what a migration would add; never use it to create the repo pack.
2. `riven check --json`; `riven export riven --out`, `riven export mrpack --side client|server`,
   `riven export prism`; `riven install <file> --dir <scratch> --side client --headless`; `riven status --dir`.
3. `riven test` and `riven test --pull [--new]`: record instance path, account behavior, options/memory
   behavior, and whether unknown jars in `_dev-<id>/minecraft/mods` (mc-mcp, spark, JEI) survive a
   test run. (Riven's installer removes only files it tracks, but confirm.)
4. `riven update --json` and loader bumps: is there a CLI way to bump only the NeoForge version?
   (`riven migrate` is the Minecraft-version command; check its behavior when MC stays the same.)
5. Check `riven.json` loader/id fields and whether `riven init --loader neoforge@<version>` pins the build.

**Acceptance:** a written spike note (in `quests/.work/<pack>/` or the issue) answering the above;
no repo edits; decision on whether the native test instance can host the dev-only bridge mods.

### Phase 1 — Backend helper (0.5 day)

- Add `tools/pack_backend.py` (stdlib only, Python 3.11): given a pack dir (or repo root + `--pack`),
  detect `packwiz` or `riven`, parse name/version/Minecraft/loader/loader version, and print JSON:
  `{id, dir, backend, name, version, minecraft, loader, loader_version, config_root, mods_dir, ignored}`.
  Exit non-zero on a missing or double marker.
- Add unit tests in `tools/tests/` for detection, parsing both manifests, and the double-marker error.
- Skills must stay standalone: they detect `pack.toml`/`riven.json` themselves and never call
  `tools/pack_backend.py`.

**Acceptance:** helper returns correct JSON for `packs/pack-b` (packwiz) and a fixture Riven pack;
tests pass with `python3 -B -I -m unittest discover -s tools/tests`.

### Phase 2 — `mcdev` supports both backends (2–3 days)

File: `.agnostic-ai/skills/mcdev/scripts/mcdev.sh` (+ new `verify_riven.py` if needed).

Generalize the pack-facing pieces:

- `find_root`, pack listing (`cmd_packs`), `require_pack`: accept `packs/*/pack.toml` **or**
  `packs/*/riven.json`; single-pack layout accepts `<root>/riven.json`.
- `pack_get`/`pack_loader`: read `pack.toml` for packwiz, `riven.json` for Riven.
- `new-pack <id> [--format packwiz|riven]` (`--from` copies MC/loader from either backend): with no
  `--format`, **prompt "packwiz or Riven?" and wait**; there is no silent default. In a non-interactive
  run (no TTY, e.g. CI or an agent) `--format` is required and its absence is an error naming both
  options. Riven runs `riven init --mc V --loader neoforge@V`, prints the next `riven add` commands,
  and writes a `.gitignore` for `dist/`, `exports/`, `.riven/`. No packwiz init or import step.
- `status`: print backend and config root; for Riven also `riven status --dir` when installed.
- `up`/`sync`:
  - packwiz + `--via packwiz`: unchanged (local HTTP server + installer).
  - packwiz + `--via riven`: unchanged (scratch import → check → export → install into `<id>-riven`).
  - Riven: `riven export riven --out` → `riven install <file> --dir <MC_DIR> --side client --headless`
    into the Prism `<id>-riven` instance (so the bridge, spark, JEI exporter, dev options, MCP tools
    still work). `--via packwiz` is an error for a Riven pack.
- New `mcdev test [--pull] [--new]` for Riven packs: run `riven test [--pull] [--new]` in the pack
  folder (Riven launcher instance `_dev-<id>`, Riven account/settings, no bridge/options). Error with
  a clear message on packwiz packs (the native test path is Riven-only; import into Riven with
  `mcdev riven-check`/`--via riven` if cross-testing is needed).
- `check`: backend-specific fresh installs: packwiz keeps `verify.py` against `index.toml`; Riven runs
  `riven check --json` plus fresh client/server `riven export riven` + `riven install` into the check
  cache and verifies each side's files/hashes against `riven.json` (new `verify_riven.py`, no pack
  writes).
- `update-test`: add a Riven branch: copy pack to scratch, `riven remove` a mod, `riven add` a known
  Modrinth mod, add/edit a file under `overrides/common/config/`, `riven bump 1.0.0-updatetest`,
  export + install, verify removal/addition/config/version.
- `export-recipes`: for Riven, stage with `riven install` into the dev instance and keep the existing
  bridge/JEI/options injection; `--check` works on the instance.
- `riven-check`: works for both (Riven: `riven check` in the pack; packwiz: existing scratch import).
- `riven-install --dir`: for Riven packs export the project and install; for packwiz keep import →
  export → install.
- `report`: delegate to `tools/reports/pack-report.sh` or make the builder read the backend metadata;
  see phase 4.
- `reset`/`logs`: target the Prism `<id>-riven` instance for Riven packs (native `_dev-<id>` is
  Riven-owned; `mcdev reset` must refuse or explain, not delete outside Prism).

**Acceptance:** all commands above work on `packs/pack-b` (packwiz) and a Riven fixture; `mcdev test`
works on a master-build Riven binary; `mcdev check` and `update-test` pass for both.

### Phase 3 — Quest skills stage both formats (1–2 days)

- Add `scripts/riven_resolve.py` (shared copy in both qg skills): parse `riven.json`, export `.riven`,
  `riven install --side <side> --dir <stage>/instance --headless`, report unresolved/skipped entries,
  write a backend-neutral manifest (same fields `pack_graph.py` consumes: mods with side/optional/
  source/project ids, instance path, stage path).
- `pack_graph.py`: detect `riven.json` alongside `pack.toml`, call the right resolver, put the
  installed instance in `game_roots` (configs live there after install). Keep `packwiz_manifest`
  naming or generalize to `backend_manifest`.
- `validate.py` / `render_book.py` / `ftbq_convert.py`: take a config root for Riven
  (`packs/<id>/overrides/common`) or a `--config-root` flag; document that Riven quest books live in
  `overrides/common/config/...`.
- Update `references/packwiz.md` → add `references/riven.md` (or a backend section) in both skills;
  update `SKILL.md` staging/authoring instructions and examples. Add `riven_resolve.py` (and any new
  shared file) to `tools/skills/sync_shared.py`'s `SHARED` list; edit qg-questlog then run
  `python3 -B -I tools/skills/sync_shared.py`.
- Tests: fixture Riven project manifest parsing; stubbed install test without network if possible;
  existing golden test unchanged (pack-b).

**Acceptance:** `pack_graph.py` on a Riven fixture resolves the stage, produces a graph with
`packwiz`/backend section, and the qg shared-file check passes.

### Phase 4 — Reports and publish site (0.5–1 day)

- `tools/reports/pack-report.sh`: detect backend with `tools/pack_backend.py`.
  - packwiz: unchanged (scratch copy + `packwiz refresh` + installer).
  - Riven: `riven export riven --out` from a scratch copy + `riven install --dir <cache>/install --side client --headless`
    (skipping entries Riven cannot fetch, reporting them).
- `scripts/pack_report_builder.py`: add a Riven metadata reader (or pass metadata from the helper) and
  prefer the installed instance as source for both backends (instance mode already reads
  `config/`, `kubejs/`, mods); keep packwiz pack-root mode working for direct calls.
- `report.json` metadata: read from `pack.toml` or `riven.json`; mod counts from installed/declared
  entries; keep commit/dirty logic.

**Acceptance:** `mcdev report` and `tools/reports/publish.sh` build both a packwiz and a Riven pack;
icons and quest sections render from the installed instance.

### Phase 5 — CI supports both backends (1–2 days)

- `.github/scripts/list-packs.sh`: emit JSON objects `{"path","id","backend"}` (or two arrays).
  Update all four workflow matrices to consume objects.
- `modpack-build.yml`: packwiz jobs unchanged (gated on `backend == packwiz`); add Riven jobs:
  install a pinned Riven CLI release, parse `riven.json` name/version, `riven check --json` (fail on
  issues), export `.mrpack` client/server and Prism zip, upload artifacts. **CurseForge jobs skip
  Riven packs** (Riven has no CF export) — the pack README/release notes must state the available
  distributions per backend.
- `packwiz-refresh.yml`: skip Riven packs (no index).
- `modpack-update.yml`: Riven branch runs `riven update --json` (or dry-run + diff), parses updated
  entries into the PR body, commits `riven.json`; keep existing packwiz branch.
- `packwiz-update-modloader.yml`: Riven branch depends on the phase 0 spike; if there is no loader-only
  command, skip Riven packs and document the manual path (or add a tiny riven-safe updater only if the
  CLI supports it).
- Pin the Riven CLI version for CI and record it; bump separately from local `test` builds.

**Acceptance:** workflow dry runs (act/nektos or push to a test branch) produce artifacts for a
packwiz pack and a Riven pack; CF jobs only run for packwiz.

### Phase 6 — Skills, commands, agents, docs (1–2 days)

Edit `.agnostic-ai/` sources only; run `agnostic-ai sync` at the end.

- `.agnostic-ai/skills/riven/SKILL.md` and references: add `riven test` / `test --pull` / `test --new`,
  test instance path/id, account/settings behavior, master-build requirement (not in 1.3.2), export
  matrix (no CurseForge), and per-pack usage rules (never commit keys, never deploy/publish/gc without
  asking). Remove "the CLI cannot launch".
- `.agnostic-ai/skills/mcdev/SKILL.md`: backend table, detection, `mcdev paths`/`status`, `test` vs
  `up`/`--via riven`, bridge/options limitations of native test, check/update-test behavior.
- `.agnostic-ai/skills/packwiz/SKILL.md`: no change needed (generic standalone); maybe a note that a
  repo may also contain Riven packs if a `riven.json` is present — keep it standalone.
- `.agnostic-ai/skills/qg-*`: staging both backends, config-root rules for Riven.
- Commands: every command gets the **Backend selection in commands (required)** rules: detect the
  marker when a pack is named, state the backend, and **ask "packwiz or Riven?" when no marker decides
  it** — never a silent default. Per command: `pack-new` (always asks, or takes `--format`; Riven uses
  `riven init`, then `riven add`, never packwiz import), `pack-add` (asks if no pack/marker, else routes
  to `packwiz ... add` or `riven add`; for Riven report `url` entries and skip `[option]`/group
  conventions until added; verify with `riven check`), `pack-audit` (asks if no pack; reads both
  manifests, `riven check` for both), `pack-release` (confirms the detected backend before bump/export,
  asks if no pack/both markers; version bump: edit `pack.toml`+`packwiz refresh` or `riven bump`; export
  matrix per backend), `pack-test` (asks the runtime for a Riven pack: Prism dev vs native `riven test`;
  packwiz is Prism-only), `pack-perf`/`pack-docs` (ask only if no target). None of the commands uses
  `riven import` to create or update a repo pack.
- Agents: `mod-scout` (riven search is fine; include the target backend in the brief and emit add
  commands for that backend; **ask packwiz vs Riven if the pack/format is ambiguous**), `pack-auditor`
  (read both manifests; `riven check` output; ask only if no pack is named), `playtester` (Prism dev
  instance either backend; note native `riven test` lacks the bridge; ask which instance if several).
- `.agnostic-ai/AGNOSTIC_AI.md` + `README.md`: dual-format rules, path table, no dual manifests,
  distribution matrix, Riven version pin, per-pack workflow, and the **ask-packwiz-or-Riven rule** for
  agents (state the detected backend, ask when no marker decides it, never assume). Update
  `packs/*/AGENTS.md` validation lines for the pack's backend.
- Run `agnostic-ai sync`; do not edit generated files.

**Acceptance:** `grep` shows every tool/command/agent knows the backend; each pack-facing command and
agent contains the "ask packwiz or Riven when the backend is ambiguous / no silent default" rule (a
grep for the ask rule plus a manual read of every command passes); `agnostic-ai sync` clean.

### Phase 7 — Pilot and verification (1–2 days, network-bound)

- Pick one Riven pack as pilot: create it **natively** with `riven init` + `riven add` (either a small
  new pack, or re-add the 26 `pack-new` mods; user's choice), keeping `packs/pack-b` packwiz. Do not use
  `riven import packwiz` to build the repo pack; if used for comparison, do it in a scratch folder and
  delete it. Do not keep both manifests.
- Run on both packs: `mcdev check`, `mcdev update-test`, `mcdev riven-check`, `mcdev report`,
  `pack_graph.py` staging, `packwiz refresh` (packwiz only), `riven test` (Riven, master build),
  `/pack-audit`, `/pack-test` dry read.
- Run skill tests (`python3 -B -I`), `tools/skills/sync_shared.py --check`, `tools/tests`.
- Verify CI workflows on a branch; check artifacts and PR body.
- Update beads; report `git status`; note local Riven state (`~/.local/share/riven`, `.riven/test`).

**Acceptance:** both packs pass their native checks; no command assumes the wrong format; docs match
verified behavior.

## Command matrix (target)

| Command | packwiz pack | Riven pack |
|---|---|---|
| `mcdev up` | Prism `<id>-dev` + packwiz-installer | Prism `<id>-riven` + `riven export`/`install` (bridge works) |
| `mcdev up --via riven` | Prism `<id>-riven` + Riven import/install | same as `mcdev up` (error-free no-op override) |
| `mcdev sync` | install only (packwiz) | install only (Riven export/install) |
| `mcdev test` | error (use `up`) | `riven test` (`_dev-<id>`, Riven account; no bridge) |
| `mcdev test --pull [--new]` | error | `riven test --pull [--new]` (configs → `overrides/`) |
| `mcdev check` | verify vs `index.toml` | `riven check` + fresh installs verified vs `riven.json` |
| `mcdev update-test` | packwiz mutations | riven mutations (`remove`/`add`/`bump`) |
| `mcdev riven-check` | scratch import + `riven check` | `riven check` in the pack |
| `mcdev riven-install --dir` | import → export → install | export → install |
| `mcdev report` | instance/packwiz source | instance source |

## Verification matrix

| Check | packwiz | Riven |
|---|---|---|
| Detection/helper unit tests | yes | yes |
| `mcdev check` fresh client+server | hashes vs index | `riven check` + hashes vs riven.json |
| `mcdev update-test` | existing | new branch |
| `mcdev report` / publish site | existing | new branch |
| Quest `pack_graph.py` stage + graph | existing | new resolver |
| `riven test` / `--pull` | n/a | master build; document release gap |
| MCP bridge/playtester/spark | Prism dev | Prism `<id>-riven` |
| CI build/update/loader | existing | build + check + update; CF skipped; loader per spike |
| `agnostic-ai sync` + shared-file check | required | required |

## Risks and mitigations

- **Riven `test` is unreleased.** Pin a master commit for local use; keep CI on the latest release
  (1.3.2 is enough for CI). Add a version check in `mcdev test` and a release bump task. Re-check flags
  when a release ships.
- **No CurseForge export for Riven packs.** Document that Riven packs ship Modrinth `.mrpack` + Prism
  zip only; keep CF-only packs on packwiz or revisit when Riven supports it.
- **Two code paths.** Use the backend helper + backend contract tests; avoid copy-pasted version
  parsing in shell/python. Keep skills standalone by design.
- **Config-root confusion.** Enforce `overrides/common/config/...` for shared quest/config files;
  `mcdev status`/`paths` prints the root; validators check the right path.
- **Native test lacks mc-mcp/dev options.** Use Prism path for bridge/options/export-recipes; spike
  whether `_dev-<id>` tolerates injected jars and document.
- **Riven update/loader automation gaps.** Spike `update --json` and loader bump; if missing, skip
  loader automation for Riven packs and document manual steps rather than hand-editing `riven.json`.
- **Riven account/settings.** `riven test` uses Riven's selected account/settings; no offline or
  per-command account. The Prism path keeps `MCDEV_ACCOUNT`/offline/memory.
- **Secrets.** Signing keys stay in Riven's config dir; never commit/copy them. Never run
  `riven deploy`/`publish`/`gc` from agents without explicit user approval.
- **Migration fidelity.** If an existing packwiz pack moves to Riven, rebuild it natively (`riven init`
  + `riven add`) and diff the result against the original (`riven check`, `mcdev check`); use
  `riven import packwiz` only as a scratch audit to spot entries a native re-add would miss. CurseForge
  entries become `url` sources; optional mods become groups; review `unmatched`/`url`/`skipped` and
  validate sides.

## Decisions to settle

1. `mcdev new-pack` format: always prompt "packwiz or Riven?" (recommended, matches the command rule)
   or default to packwiz when interactive? Either way `--format` is required in non-interactive runs.
2. For Riven packs, default `mcdev up`: Prism via Riven install (recommended, keeps bridge/MCP) or
   native `riven test`? (`mcdev test` covers native regardless.)
3. Pilot target: a small new native Riven pack (`riven init` + a few `riven add`) or re-create
   `packs/pack-new`'s 26 mods with `riven add`? Keep `packs/pack-b` packwiz.
4. Accept that Riven packs have no CurseForge zip in CI?
5. Which Riven commit/version to pin locally for `test`, and when to require it.
6. Should quest books for Riven packs be mandated at `overrides/common/config/...`?
7. Should `riven import packwiz` be kept at all (scratch audit only), or avoided entirely?

## Out of scope

- Migrating existing packs wholesale to Riven or packwiz.
- Dual manifests in one pack (`pack.toml` *and* `riven.json`).
- Changing the pack target versions (1.21.1 / NeoForge) or mod lists.
- Remote deploy/publishing or signed releases.
