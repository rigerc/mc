# Riven command reference (riven 1.3.2)

Every command takes `--json` (machine-readable stdout, no prompts) and `-h/--help`. If the installed version differs from 1.3.2, check `riven <command> --help`.

## Contents
Authoring, Content, Releases, Installing and maintenance, Import and export, Signing

## Authoring

| Command | Notes |
| --- | --- |
| `riven init [--mc <ver>] [--loader <name[@ver]>]` | Defaults: latest Minecraft release, loader `fabric`. Loader examples: `neoforge`, `fabric@0.16.10`. Id and name come from the folder. |
| `riven check` | Dependencies, version ranges, incompatibilities, duplicates, wrong loaders. JSON: `ok`, `issues`, `problems`, `unreadable`. Reads the jars, so the first run downloads them into the store. |
| `riven bump [major\|minor\|patch\|<version>]` | Default `patch`. |
| `riven migrate [<mc>] [-y\|--yes]` | No version means latest release. |

`migrate` moves the loader, Java and Modrinth entries. GitHub, URL and local entries are kept as is, so check them by hand. It lists entries with no compatible version and asks before continuing (default no). Unpin an entry to let it move. Run `riven check` afterwards.

There is no `riven test` in 1.3.2: the CLI cannot launch the game. Use the Riven app, or `riven install --dir` into another launcher's instance.

## Content

`riven search <query> [--kind mod|resourcepack|shader|datapack] [--limit n]` (defaults `mod`, 10). Searches Modrinth for content that fits the pack's version and loader.

`riven add <query>...` accepts a Modrinth slug, id, search or page URL; a GitHub repo or release URL; a direct file URL (the way to add CurseForge-only mods); or a local path (copied into `local/` if outside the repository). Several at once are fine; it is all or nothing.

| `add` option | Meaning |
| --- | --- |
| `--source modrinth\|github\|url\|local` | Otherwise guessed |
| `--asset <pattern>` | GitHub asset name, `*` for the version: `mymod-neoforge-*.jar`. Single query only. |
| `--side client\|server\|both` | Otherwise from platform or jar |
| `--group <id>` | Put in an optional group |
| `--pin` | Hold on update |
| `--beta` | Allow beta and alpha |

Other commands:

- `riven remove <id> [--keep-deps]`: also removes dependencies only it needed.
- `riven update [ids...] [--dry-run]`: all `follow` entries by default. `riven update <id> --url <new-url>` repoints a URL entry.
- `riven pin <id>`, `riven unpin <id>`
- `riven side <id> client|server|both`
- `riven list [--tree|--outdated]`, `riven why <id>`
- `riven group add <id> --name <text> [--description <text>] [--default]` (`--default`: on unless the user opts out)
- `riven group set <entry> <group|none>`, `riven group rm <group>` (its entries become unconditional)

## Releases

| Command | Options |
| --- | --- |
| `riven keygen` | Creates or shows the pack key |
| `riven build` | `--channel` (stable), `--out` (dist), `--unsigned`, `--notes <text>` (shown to players when they update) |
| `riven publish <channel> <version>` | `--out` (dist). Points a channel at a release already built; also how to roll back. |
| `riven deploy` | `--branch` (gh-pages), `--remote` (origin), `--out` (dist), `--no-push` (commit locally only) |

`dist/` is static and works on any web host. It holds channel pointers, release manifests and override files; mods are linked, not copied. GitHub Pages must be enabled once in repository settings. `deploy` keeps releases that exist only on the branch and refuses to change published ones.

## Installing and maintenance

`riven install [source]` accepts a pack URL, a channel pointer URL, `gh:owner/repo` (optionally `#key=ed25519:...`) or a `.riven` file. No source updates the existing install.

| `install` option | Meaning |
| --- | --- |
| `--dir <dir>` | Game folder (default: current directory) |
| `--side client\|server` | Default client |
| `--channel <name>` | Default stable, or the installed one |
| `--groups shaders,+minimap,-music` | Optional groups |
| `--headless` | Never prompt (servers, scripts) |
| `-y, --yes` | Apply without asking |

Source, channel, side and groups are remembered in `<dir>/.riven/`. JSON output: `updated`, `version`, `installed`, `removed`, `kept`, `groups`, `changes`. Files come from a shared store (`~/.local/share/riven/store`), so reinstalls are fast.

- `riven status [--dir <dir>]`: JSON `source`, `version`, `latest`, `side`, `groups`, `files`, `signed`.
- `riven trust list`, `riven trust reset <url>`
- `riven gc [--dry-run] [--dir <game-folder>]...` (name every folder installed outside the launcher, or its files go)
- `riven self-update [--check]` (package manager and Nix copies update there)

## Import and export

Import into an empty folder:

```bash
riven import mrpack <file-or-url>
riven import packwiz <folder|pack.toml|url>
riven check
```

CurseForge entries from packwiz become CDN links (`url` source), optional mods go into the `optional` group, and unidentified embedded files stay in `local/`. JSON output lists `overrides`, `url`, `local` and `unmatched`: report `unmatched` and the `url` entries to the user.

`riven export mrpack|prism|riven [--side client|server] [--out <file>]` (default `exports/<id>-<version>.<ext>`; Prism defaults to client). `riven` is a `.riven` archive: the release manifest plus its own files, content linked. Exports need no signing key. JSON output: `path`, `linked`, `embedded`, `skipped`.

## Signing

Releases are signed with ed25519. The first install pins the key (trust on first use), for all channels. A link can name the expected key up front: `https://example.com/pack/#key=ed25519:...`. `.riven` files from `export` and `build --unsigned` releases are unsigned (`status` shows `"signed": false`).

On a key refusal, do not reset straight away. Ask the user to confirm with the pack author that the key was changed on purpose, then run `riven trust reset` with the URL from the error message.
