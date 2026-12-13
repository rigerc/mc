---
name: packwiz
description: Create, configure, maintain, validate, troubleshoot, and publish Packwiz Minecraft modpacks. Use when working with the packwiz CLI, pack.toml, index.toml, .pw.toml mod metadata, .packwizignore, Modrinth/CurseForge/GitHub mod installs, packwiz-installer, .mrpack or CurseForge exports, or hosting a pack.
---

# Packwiz

Packwiz is a CLI that manages a Minecraft modpack as git-friendly TOML metadata instead of JAR files. A pack is `pack.toml` (pack identity and versions), `index.toml` (every file and its hash), and `*.pw.toml` files (one per external mod or file, with download URL, hash, side, and update source).

## Priorities

1. Preserve the user's existing pack and files.
2. Prefer packwiz commands over hand-editing generated metadata (`index.toml`, hashes, `[update.*]` ids).
3. Verify with the CLI and inspect the resulting files; never claim a command succeeded unless you ran it and read the result.
4. Never invent mod slugs, project/file/version ids, URLs, hashes, flags, or command syntax.
5. Explain side handling and optional-mod limitations when exporting.

## Workflow

### 1. Inspect before changing

- Find the pack root (the directory with `pack.toml`); do not assume the cwd is it. Other directories can be targeted with `--pack-file path/to/pack.toml`.
- Read `pack.toml`, `index.toml`, `.packwizignore`, the relevant `*.pw.toml`, and `git status` if under git.
- Establish whether the target is a client pack, a server pack, or shared, and where it will be distributed (packwiz-installer, `.mrpack`, CurseForge zip).
- If no pack exists and the user supplied none, ask. Do not fabricate a structure.

### 2. Check the installed CLI

```sh
packwiz --help
packwiz <command> --help
```

`packwiz --version` is not a flag. The installed help is authoritative: the available commands and flags vary by build and the website docs lag behind (for example the docs show `install`, which is only an alias of `add`). Use `go install github.com/packwiz/packwiz@latest` (Go 1.19+) or prebuilt GitHub Actions artifacts if it is missing.

Global flags worth knowing: `--pack-file`, `--meta-folder`, `--meta-folder-base`, `--cache`, and `-y/--yes`. `-y` accepts every prompt with its default, which can pick the wrong search result or install dependencies unasked. Use it only when the target is unambiguous (exact slug, URL, or id).

### 3. Make changes with the CLI, then refresh

Run `packwiz refresh` after any manual file add, removal, or edit. Skip it after packwiz commands that already refresh. Inspect `git diff` / the touched files afterwards.

## Command reference (verified against `packwiz --help`)

| Task | Command |
| --- | --- |
| New pack | `packwiz init` (interactive) or non-interactively `packwiz init --name N --author A --version V --mc-version 1.20.1 --modloader fabric --fabric-version X -y` |
| Rebuild index | `packwiz refresh` (`--build` only matters with `no-internal-hashes`) |
| Add from CurseForge | `packwiz curseforge add <url\|slug\|search>` or `--addon-id N --file-id N`; `--category`, `--game` |
| Add from Modrinth | `packwiz modrinth add <url\|slug\|search>` or `--project-id`, `--version-id`, `--version-filename` |
| Add from GitHub | `packwiz github add <url\|slug>` with `--branch`, `--regex` |
| Add direct URL | `packwiz url add <name> <url>` (`--meta-name`, `--force`) |
| Update | `packwiz update <name>` or `packwiz update --all` |
| Pin / unpin | `packwiz pin <name>` / `packwiz unpin <name>` |
| Remove | `packwiz remove <name>` |
| List | `packwiz list` (`--side client\|server`, `-v` for versions) |
| Acceptable MC versions | `packwiz settings acceptable-versions` (`--add` / `--remove`, comma separated) |
| Migrate versions | `packwiz migrate minecraft <version>`, `packwiz migrate loader <version\|latest\|recommended>` |
| Change hash algorithm | `packwiz rehash <hash-format>` |
| Local test server | `packwiz serve` (`-p` port, default 8080; refreshes the index per request) |
| Detect CF jars | `packwiz curseforge detect` (experimental) |
| Import CF pack | `packwiz curseforge import <zip>` |
| Export | `packwiz curseforge export` / `packwiz modrinth export` (see below) |

`update`, `pin`, `unpin`, and `remove` take the metadata file name without `.pw.toml` (usually the project slug, e.g. `flamingo`), not the display name; `packwiz list` shows display names, so check `mods/` when they differ.

Aliases: `curseforge` = `cf` = `curse`, `modrinth` = `mr`, `github` = `gh`; `add` = `install` = `get`; `update` = `upgrade`; `remove` = `delete` = `uninstall` = `rm`; `pin` = `hold`; `serve` = `server`.

`init` loader flags: `--fabric-version/--fabric-latest`, `--forge-…`, `--neoforge-…`, `--quilt-…`, `--liteloader-…`, `--purpur-…`; also `-l/--latest` (newest Minecraft), `-s/--snapshot`, `--index-file`, and `-r/--reinit` (recreates an existing `pack.toml`).

Do not run `init --reinit`, `curseforge import`, `migrate`, `rehash`, or `update --all` without telling the user what they change. See Safety.

### Adding mods

Prefer an exact slug, URL, or id over a search term. If a search is needed, run without `-y` or check the result. Packwiz resolves dependencies (prompting) and rejects files built for other Minecraft versions; additional accepted versions go in `pack.toml`:

```toml
[options]
acceptable-game-versions = ["1.20", "1.20.1"]
```

Add only versions the user intends to support. Use `packwiz settings acceptable-versions --add` instead of hand-editing where convenient.

Metadata file placement follows the category (`mods/`, `resourcepacks/`, ...). Datapacks need `datapack-folder` set first (see `references/format.md`).

### Local and external files

- Configs, scripts, quests, and custom mod JARs go directly in the pack in their game-relative folder (`config/`, `mods/`, ...), then `packwiz refresh`. Large binaries are awkward in git (use Git LFS, or host externally and reference with a `.pw.toml`).
- Files from non-supported sites: prefer `packwiz url add`. A manual `.pw.toml` needs the real hash of the real file, computed from the downloaded bytes (`sha256sum file`). Never guess or reuse a hash from another version. Then `packwiz refresh`. Format details are in `references/format.md`.
- Exclude things that must not ship (git metadata, the packwiz binary, previous exports) with `.packwizignore` (gitignore syntax), typically `.git/**` and `.gitattributes`.

### Sides and optional mods

`side` in a `.pw.toml` is `both` (default), `client` (client and integrated server), or `server` (dedicated server). Optional mods use a `[option]` table (`optional`, `description`, `default`). Do not confuse `[option]` in a `.pw.toml` with `[options]` in `pack.toml`. Sides and optional flags are edited in the `.pw.toml` by hand; run `packwiz refresh` afterwards.

### Updating

Check whether the user wants one mod or all, and whether any are pinned on purpose (`packwiz pin`). Inspect the diff after updating. A `.pw.toml` may list several `[update.*]` sources; which one is used is implementation-defined, so do not promise deterministic selection.

### Git

- On Windows, line-ending conversion changes bytes and invalidates hashes. Add a `.gitattributes` disabling conversion; for already committed files run `git add --renormalize .` only after reviewing `git status` and telling the user.
- `no-internal-hashes = true` in `[options]` stops hashing local files to avoid merge conflicts; use `packwiz refresh --build` to produce hashes before distributing with packwiz-installer.
- `index.toml` and the `[index]` hash in `pack.toml` change on every refresh; expect them in diffs and in merge conflicts. Resolve conflicts by re-running `packwiz refresh`, not by hand-merging hashes.

## Export and distribution

Read `references/distribution.md` before exporting, hosting, or setting up installation. Key points:

- **CurseForge** (`packwiz curseforge export`, `-s/--side`, default `client`; `-o` output): no side-only mods, so one side per export; non-CurseForge mods are bundled as JARs and need CurseForge staff approval; optional mods are not prompted, default-disabled ones come out disabled.
- **Modrinth** (`packwiz modrinth export`, `-o`, `--restrictDomains` default true): supports sides; non-Modrinth mods are bundled as JARs (the creator is responsible for redistribution rights); `version` in `pack.toml` is required; the Modrinth app installs optional mods regardless of default, Prism's *Import Instance* prompts for them.
- Always list the resulting archive and check it for the packwiz binary, earlier exports, and other unintended files.
- **Hosting**: any HTTP/HTTPS host (Netlify, GitHub/GitLab Pages). Test locally with `packwiz serve` then `http://localhost:8080/pack.toml`. Clients use `packwiz-installer-bootstrap.jar` as a launcher pre-launch command, servers use `-g -s server`.

## Validation checklist

- [ ] `pack.toml` has `name`, an `[index]` table with a current hash, and `[versions]` with `minecraft` and the intended loader.
- [ ] `packwiz refresh` leaves no diff (index is current).
- [ ] Every indexed path is relative, uses `/`, and stays inside the pack root.
- [ ] Every `.pw.toml` has `name`, `filename`, and `[download]` with an http(s) `url`, `hash`, and `hash-format`, and the hash matches the real file.
- [ ] `side` and `[option]` values match the intended behaviour; `pack.toml` `version` is set if exporting to Modrinth.
- [ ] `.packwizignore` excludes repo metadata and build artifacts; git line endings cannot alter hashed files.
- [ ] `packwiz serve` (or the hosted `pack.toml` URL) is reachable and the install flow matches the target launcher or server.
- [ ] Export archives contain only intended files, and redistribution permission exists for bundled third-party JARs.

## Troubleshooting

- **Hash mismatch / invalid hash**: identify the file and hash format; check for git line-ending conversion; recompute from the exact bytes distributed; check it changed after the last refresh; then `packwiz refresh`. Never substitute a guessed hash or skip verification.
- **File missing after install**: is it under the pack root, not matched by `.packwizignore`, present in `index.toml` after refresh, and valid for the installing side (`-s server`/client)? For external files, is the `.pw.toml` indexed with `metafile = true` and a reachable URL?
- **Mod version rejected**: compare `[versions]` in `pack.toml` with the file's Minecraft version and loader. Install a compatible file, or add only intentionally supported versions to `acceptable-game-versions`. Explain the risk of widening it.
- **Unexpected files in export**: check `.packwizignore`, `index.toml`, and the archive listing, then re-export and re-inspect.
- **Optional mods behave differently**: explain the target launcher's limits (see `references/distribution.md`); do not imply every launcher supports the packwiz optional UI.
- **A command or flag in these docs is missing**: the build is older or newer; use `--help` output.

## Safety

- Ask before destructive or bulk operations: `init --reinit`, `curseforge import` into a non-empty directory (it overwrites files), `update --all`, `migrate`, `rehash`, `remove`, `git add --renormalize`.
- Do not silently change Minecraft or loader versions, mod versions, sides, optional defaults, hashes, or download sources.
- Do not fabricate metadata, ids, or permissions. Treat remote metadata and downloaded files as untrusted; keep writes inside the pack root and guard against path traversal.
- Do not commit, push, or reset the user's git state unless asked.
- Exporting does not grant redistribution rights; remind the user to check licenses for bundled files.

## Reporting

When done, state: what changed, which packwiz commands ran and whether they succeeded, which files were created or modified, what validation was performed, and remaining limitations or manual steps. If a command could not be run, say so and give the exact command. Separate verified facts from assumptions.
