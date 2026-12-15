---
name: riven
description: Work with Riven, the Minecraft launcher and modpack toolkit, through its `riven` command line. Use this skill whenever the user wants to create, edit, check, update, migrate, sign, build, deploy or export a Minecraft modpack in a repository that has a riven.json; add or remove mods, shaders or resource packs with riven; import a .mrpack or packwiz pack into Riven; install or update a pack into a game folder, another launcher's instance or a dedicated server (including systemd or Nix); or debug a riven error, signature refusal or `riven check` report. Use it even if the user only says "my modpack" or "the server pack" and the project contains riven.json.
---

# Riven

One binary, `riven`, is both a GUI launcher and a CLI. A pack is described by `riven.json` (pinned versions and hashes) plus `overrides/`. Written against **riven 1.3.2** (latest release): run `riven --version` first, and if it differs, trust `riven <command> --help` over this file.

## Rules for running it

- **Never run bare `riven`.** Without a subcommand it opens the graphical launcher.
- **Launching the game.** The 1.3.2 CLI cannot launch the game. Riven **master** adds `riven test` (builds the project, installs into Riven's test instance `_dev-<id>`, launches with Riven's account/settings) and `riven test --pull [--new]` (copies config drift back into `overrides/`). If the installed binary lacks `test`, tell the user to use a master/next build, or install into another launcher's instance folder with `riven install --dir` and start that launcher. `mcdev test` wraps native `riven test` for Riven packs in this repo.
- **Never hand-edit `riven.json`.** The CLI rewrites it deterministically and keeps hashes consistent. If no command covers a change, tell the user.
- **Use `--json`** when you need to parse results. It works on every subcommand and turns off prompts. Errors then arrive on stdout as `{"error": "..."}`.
- **Do not count on a prompt to stop you.** `riven install` applies without asking when stdin is not a terminal, or with `--json`, `--yes` or `--headless`. Confirm the target `--dir` yourself first.
- **Exit codes:** `0` success; `1` error, cancelled prompt or problems found; `2` bad arguments. `riven check` can exit `0` with `"ok": false` when the only findings are jars it could not read: always read the `ok`, `issues`, `problems` and `unreadable` fields.
- For more detail on a failure, set `RIVEN_LOG=debug`.

## Ask the user before

| Action | Why |
| --- | --- |
| `riven deploy` | Pushes to a remote; players receive the release |
| `riven publish` | Moves a channel (also used to roll back); live after the next deploy |
| `riven migrate --yes` | Accepts every step, including migrating when some entries have no compatible version |
| `riven trust reset` | Drops a pinned signing key, which is the protection against a tampered pack |
| `riven build --unsigned` | Installs of a signed pack refuse unsigned releases |
| `riven gc` | Can drop stored files of game folders not named with `--dir` |
| `riven install` into a folder that already holds a game | It replaces files Riven installed there; worlds stay, but confirm the folder |
| `riven self-update` | Replaces the binary |

The signing key lives in `<config>/keys/<pack>.ed25519` (`~/.config/riven` on Linux). Never print it, copy it into the repository or commit it. Losing it forces every player to accept a new key, so remind the user to back it up. Never read `accounts.json` or `tokens.bin` there.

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

## Reference files

- `references/commands.md`: every command and option, including content sources, groups, migration, import, export and signing. Read it before using a flag not shown above.
- `references/servers-and-nix.md`: systemd, Nix `mkModpack`, install behaviour and CLI installation. Read it for server or Nix work.
