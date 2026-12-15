# CLI and format reference

Written against riven 1.3.2 and the Riven master source; `riven test` exists only on master/next builds. Every command takes `--json` (machine-readable stdout, no prompts) and `-h/--help`; if the installed version differs, check `riven <command> --help`.

Global: `--json` prints JSON to stdout and disables prompts (defaults apply). Errors are `{"error": "..."}` with a failing exit code.

## Commands

| Command | Arguments and flags |
|---|---|
| `init` | `--mc`, `--loader name[@version]` |
| `add` | `<query>...`, `--source modrinth\|github\|url\|local`, `--asset`, `--side`, `--group`, `--pin`, `--beta` |
| `search` | `<query>`, `--kind mod\|resourcepack\|shader\|datapack`, `--limit` (10) |
| `remove` | `<id>`, `--keep-deps` |
| `update` | `[id]...`, `--dry-run`, `--url` |
| `pin`, `unpin`, `why` | `<id>` |
| `side` | `<id> client\|server\|both` |
| `group add` | `<id> --name`, `--description`, `--default` |
| `group rm` / `group set` | `<id>` / `<entry> <group\|none>` |
| `list` | `--tree`, `--outdated` |
| `check` | |
| `import` | `mrpack\|packwiz <source>` |
| `migrate` | `[minecraft]`, `--yes` |
| `test` | `--pull`, `--new` (needs `--pull`) — master/next builds only |
| `bump` | `[major\|minor\|patch\|version]` |
| `keygen` | |
| `build` | `--channel` (stable), `--out` (dist), `--unsigned`, `--notes` |
| `publish` | `<channel> <version>`, `--out` |
| `deploy` | `--out`, `--branch` (gh-pages), `--remote` (origin), `--no-push` |
| `export` | `mrpack\|prism\|riven`, `--side client\|server`, `--out` |
| `install` | `[source]`, `--dir`, `--side`, `--channel`, `--groups a,+b,-c`, `--headless`, `--yes` |
| `status` | `--dir` |
| `gc` | `--dir` (repeatable), `--dry-run` |
| `trust list`, `trust reset <url>` | |
| `self-update` | `--check` |

Every pack command finds `riven.json` in the current directory or a parent (`init` and `import` use the current directory).

Notes:

- `search` defaults to `--kind mod`; datapack results can be listed, but `add` rejects data packs (the game reads them only from a world's `datapacks` folder).
- `check` reads the jars, so the first run downloads them into the store.
- `deploy --no-push` commits `dist/` locally only. `dist/` is static hosting: it holds channel pointers, release manifests and override files, and mods are linked, not copied, so it works on any web host. GitHub Pages must be enabled once in the repository settings.
- Package manager and Nix copies of the CLI update there, not through `self-update`.

## Installing

`riven install [source]` accepts a pack URL, a channel pointer URL, `gh:owner/repo` (optionally `#key=ed25519:...`) or a `.riven` file. No source updates the existing install.

| `install` option | Meaning |
| --- | --- |
| `--dir <dir>` | Game folder (default: current directory) |
| `--side client\|server` | Default client |
| `--channel <name>` | Default stable, or the installed one |
| `--groups shaders,+minimap,-music` | Optional groups |
| `--headless` | Never prompt (servers, scripts) |
| `-y, --yes` | Apply without asking |

Source, channel, side and groups are remembered in `<dir>/.riven/`, so a later plain `riven install --dir` reuses them. Files come from a shared store (`~/.local/share/riven/store`), so reinstalls are fast.

## JSON shapes

| Command | Output |
|---|---|
| `add`, `remove`, `update` | `add`, `update` (`from`/`to`), `remove`, `problems`, `stranded`, `notes` |
| `check` | `ok`, `issues`, `problems`, `unreadable` |
| `list` | array of entries; with `--tree`, nested `id`/`requires`; with `--outdated`, `id`/`current`/`latest` |
| `export` | `path`, `linked`, `embedded`, `skipped` |
| `import` | `project`, `overrides`, `url`, `local`, `unmatched` |
| `install` | `updated`, `version`, `installed`, `removed`, `kept`, `groups`, `changes` |
| `status` | `source`, `version`, `latest`, `side`, `groups`, `files`, `signed` |

## Signing and trust

Releases are signed with ed25519. The first install pins the key (trust on first use), for all channels. A link can name the expected key up front: `https://example.com/pack/#key=ed25519:...`. `.riven` files from `export` and `build --unsigned` releases are unsigned (`status` shows `"signed": false`).

`riven trust list` shows pinned keys; `riven trust reset <url>` drops one. On a key refusal, do not reset straight away: confirm with the pack author that the key was changed on purpose, then reset with the URL from the error message.

## riven.json

```json
{
  "$schema": "https://raw.githubusercontent.com/BX-Team/Riven/master/schema/v1/project.json",
  "format": 1,
  "name": "Mini", "id": "mini", "version": "1.0.0", "authors": [],
  "minecraft": "1.21.1",
  "loader": { "type": "neoforge", "version": "21.1.77" },
  "java": { "major": 21 },
  "groups": [{ "id": "shaders", "name": "Shaders", "default": false }],
  "files": { "preserve": ["options.txt"], "ignore": ["**/*.bak"] },
  "content": [{
    "id": "example", "kind": "mod", "name": "Example",
    "source": { "type": "modrinth", "project": "<id>", "version": "<id>" },
    "file": { "path": "mods/example.jar", "size": 1, "hashes": { "sha512": "<128 hex>" }, "url": "https://..." },
    "side": "both", "group": null, "update": "follow", "reason": "explicit", "requires": []
  }]
}
```

- `kind`: `mod`, `resourcepack`, `shaderpack`, `file`.
- `source`: `modrinth` (project, version), `github` (repo, tag, asset pattern), `url` (url), `local` (path).
- `requires` holds entry ids. `disabled: true` is written only when set.
- Invalid: duplicate ids or install paths, unknown group or requirement, missing or malformed hash, missing URL on a non-local source.
- Pack paths are relative POSIX paths with no `..`, `\`, `:` or Windows device names.

## Paths

`riven.json`, `local/`, `overrides/{common,client,server}/`, `.riven/cache/`, `.riven/test/<id>.riven`, `.riven/state.json` in an installed game directory, `dist/{releases,channels,blobs}/`, `exports/`.
