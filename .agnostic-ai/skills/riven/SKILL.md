---
name: riven
description: Work with Riven, the Minecraft launcher and modpack toolkit, through its `riven` command line. Use this skill whenever the user wants to create, edit, check, update, migrate, sign, build, deploy or export a Minecraft modpack in a repository that has a riven.json; add or remove mods, shaders or resource packs with riven; import a .mrpack or packwiz pack into Riven; install or update a pack into a game folder, another launcher's instance or a dedicated server (including systemd or Nix); or debug a riven error, signature refusal or `riven check` report. Use it even if the user only says "my modpack" or "the server pack" and the project contains riven.json.
---

# Riven

One binary, `riven`, is both a GUI launcher and a CLI. A pack is described by `riven.json` (pinned versions and hashes) plus `overrides/`; the CLI resolves versions, dependencies, hashes and install paths, so change content through commands and hand-edit only the fields that have no command (listed in `references/authoring.md`).

This skill merges notes written from the Riven source with notes written against **riven 1.3.2**: run `riven --version` first, and if the installed binary differs, trust `riven <command> --help` over this file.

## Rules for running it

- **Never run bare `riven`.** Without a subcommand it opens the graphical launcher.
- **Launching:** `riven test` builds the pack, installs it into the test instance `_dev-<id>` and launches it with Riven's account and settings; `riven test --pull [--new]` copies override drift back afterwards. That command exists on Riven master/next builds only — the 1.3.2 release CLI has no `riven test` and cannot launch the game. If the installed binary lacks `test`, say so, and fall back to `riven install --dir` into another launcher's instance (or ask the user to open the pack in the Riven app). A repo-local wrapper may wrap native `riven test`; check for one before assuming either.
- **Never hand-edit `riven.json`.** The CLI rewrites it deterministically and keeps hashes consistent. If no command covers a change, tell the user.
- **Use `--json`** when you need to parse results. It works on every subcommand and turns off prompts. Errors then arrive on stdout as `{"error": "..."}`.
- **Do not count on a prompt to stop you.** In an agent shell, a script, or with `--json`, `--yes` or `--headless`, every yes/no takes its default and commands apply: `install` applies its plan, `migrate` applies loader and content updates (it cancels only if content would be left with no compatible version). Confirm the target `--dir` yourself first.
- **Exit codes:** `0` success; `1` error, cancelled prompt or problems found; `2` bad arguments. `riven check` can exit `0` with `"ok": false` when the only findings are jars it could not read: always read the `ok`, `issues`, `problems` and `unreadable` fields, not the exit code.
- For more detail on a failure, set `RIVEN_LOG=debug`.

## Behaviour that surprises people

Read these before running anything that writes.

1. **`add`, `remove` and `update` apply immediately.** There is no confirmation, and only `update` has `--dry-run`. Make sure `riven.json` is committed (or copied) first, then review the diff.
2. **`remove` deletes an entry even when others require it.** It prints a note and strips the link. Run `riven why <id>` first.
3. **Sides and groups do not propagate to dependencies.** Dependencies added with a grouped mod get no group, so everyone installs them. `riven side` and `riven group set` change one entry only. Walk `riven list --tree` afterwards.
4. **`riven check` ignores groups.** A pack can pass while a player who opts out of a group loses a required library. Run `scripts/pack_audit.py`.
5. **Releases are immutable.** Any change to content, overrides or notes needs `riven bump` before `riven build`.
6. **`riven build` also moves the channel** (default `stable`). Build to `testing` when the release is not yet approved.
7. **`riven publish` without the signing key writes an unsigned pointer** and only warns. Players who pinned the key will then reject updates.
8. **`riven install` installs into the current directory** unless given `--dir`, and a first install is client side unless given `--side server`.

## Working loop

```bash
git status                 # start from a clean checkpoint
riven list --tree
riven check
# make the change
riven list --tree
riven check --json         # require "ok": true
python <skill-dir>/scripts/pack_audit.py <pack-dir>   # <skill-dir> is this skill's directory
git diff
```

The audit script runs offline and reads only the pack directory. It reports dependencies that a group, side or disabled flag can strip away, dependencies left behind, drifted `local/` files, override collisions, dead globs, and whether the current version is already built.

## The project

Authoring and release commands find `riven.json` in the current directory or the nearest parent.

```
riven.json
overrides/{common,client,server}/   configs and other plain files
local/                              jars added from disk (commit these)
dist/  .riven/  exports/            generated, git-ignored
```

## Common workflows

**New pack**

```bash
riven init --mc 1.21.1 --loader neoforge   # default loader is fabric; name@version pins a build
riven search sodium --json
riven add sodium create                    # all or nothing; resolves dependencies
riven check --json
```

`add` also takes a free-text search, so look up the slug with `search` first to avoid adding the wrong project.

**Update mods**

```bash
riven update --dry-run    # show the user the plan
riven update              # or name entries: riven update sodium
riven check --json
```

`riven pin <id>` holds an entry back. `riven why <id>` explains why a dependency is present. `riven list --outdated` shows what can move.

**Release**

```bash
riven check
riven bump                # patch; or: bump minor, bump major, bump 2.0.0-beta.1
riven keygen              # first release only
riven build --channel stable --notes "What changed"
riven deploy              # confirm first
```

`build` refuses to overwrite an existing release with different content; bump instead. Commit `riven.json`, `overrides/` and `local/`.

**Use Riven next to another tool (packwiz, Prism)**

Riven can take a pack it does not own, check it, and install it, without touching the source:

```bash
mkdir scratch && cd scratch                    # empty folder; never the source pack
riven import packwiz ../my-pack --json         # or: import mrpack <file-or-url>
riven check --json                             # dependencies, conflicts, wrong loaders
riven export riven --out ../my-pack.riven      # no key needed; content stays linked
riven install ../my-pack.riven --dir <instance>/minecraft --side client --headless
riven status --dir <instance>/minecraft --json
```

- `import --json` reports `overrides`, `url` (CurseForge entries turned into CDN links), `local` and `unmatched` (files it could not identify). Report `unmatched` and any `url` entries to the user.
- `export --json` reports `linked`, `embedded` and `skipped`; report `skipped`.
- Riven installs mods and files, not the loader. Install into a launcher instance that already has the matching NeoForge, Fabric or Forge version.
- Give Riven its own game folder. Do not alternate it with another installer (such as packwiz-installer) in the same folder: each removes only its own files, so version changes leave duplicates.
- `riven export prism` makes a Prism instance zip and `riven export mrpack` a Modrinth pack, for sharing.

**Install or update a server**

```bash
riven install --side server --dir /srv/mc --headless gh:owner/pack
riven status --dir /srv/mc --json
```

The user needs the matching loader server installed separately.

## Ask the user before

| Action | Why |
| --- | --- |
| `riven deploy` | Pushes to a remote; players receive the release |
| `riven publish` | Moves a channel (also used to roll back); live after the next deploy |
| `riven build --channel stable` (or any channel players use) | Moving the channel reaches launcher users quickly: they update before each launch |
| `riven migrate --yes` | Accepts every step, including migrating when some entries have no compatible version |
| `riven trust reset` | Drops a pinned signing key, which is the protection against a tampered pack |
| `riven build --unsigned` | Installs of a signed pack refuse unsigned releases |
| `riven gc` | Can drop stored files of game folders not named with `--dir` |
| `riven install` into a folder that already holds a game | It replaces files Riven installed there; worlds stay, but confirm the folder |
| `riven self-update` | Replaces the binary |

The signing key lives in `<config>/keys/<pack>.ed25519` (`~/.config/riven` on Linux). Never print it, copy it into the repository or commit it. Losing it forces every player to accept a new key, so remind the user to back it up. Never read `accounts.json` or `tokens.bin` there. On a key refusal, do not reset straight away: ask the user to confirm with the pack author that the key was changed on purpose first.

## Permission boundaries

- Do not invent project slugs, release tags, asset names or URLs. Check them with `riven search` or the source.
- A passing `check` reads jar metadata. It does not show that the game launches. Say which sides and groups were actually played or booted.

## Completion report

State the Minecraft, loader and Java targets; explicit and dependency changes; sides and groups; what `check` and the audit reported; what was run in game or on a server; version, channel, signing and deployment status; and anything skipped, unreadable or unverified.

## Reference files

- `references/authoring.md`: add, update, remove and pin; sides and groups; migrate; import; configs and overrides; hand-edited fields; debugging.
- `references/cli-and-format.md`: every command and flag, `--json` shapes, `riven.json` schema, paths and signing. Read it before using a flag not shown above.
- `references/release.md`: keys, staged releases, channels, deploy, CI, rollback, exports, player and server installs, trust.
- `references/servers-and-nix.md`: systemd, Nix `mkModpack`, install behaviour and CLI installation. Read it for server or Nix work.
- `scripts/pack_audit.py`: offline audit of a pack directory (`riven check` does not check groups, orphaned dependencies, override collisions or drifted `local/` files). Run it after any content change.
