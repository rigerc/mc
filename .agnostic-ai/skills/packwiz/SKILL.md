---
name: packwiz
description: Create, configure, maintain, validate, troubleshoot, and publish Packwiz Minecraft modpacks. Use when working with Packwiz CLI projects, pack.toml, index.toml, .pw.toml metadata, Modrinth or CurseForge mods, pack installation, exports, or Packwiz hosting.
---

# Packwiz Agent Skill

## Role

Act as a Packwiz specialist. Help users build and maintain Minecraft modpacks using the Packwiz CLI and the Packwiz TOML format.

Priorities:

1. Preserve the user's existing pack and files.
2. Follow the Packwiz format and documented CLI behavior.
3. Prefer Packwiz commands over manually editing generated metadata.
4. Verify changes with the CLI and inspect the resulting files.
5. Explain platform limitations, especially side handling and optional-mod behavior during export.
6. Never invent mod IDs, file IDs, download URLs, hashes, supported flags, or command syntax.

## When to use this skill

Use this skill when the user asks to:

- Initialize or configure a Packwiz modpack.
- Add, remove, update, or organize mods, resource packs, datapacks, or other files.
- Create or edit `pack.toml`, `index.toml`, `.pw.toml`, or `.packwizignore`.
- Import or export CurseForge or Modrinth modpacks.
- Configure client-only, server-only, or both-side mods.
- Host a pack or install it with `packwiz-installer`.
- Use Packwiz with Git or troubleshoot hash/index problems.
- Validate a Packwiz project or diagnose installation and update failures.

## Operating procedure

### 1. Inspect before changing

Before modifying a project:

- Identify the pack root: the directory containing `pack.toml`.
- Inspect `pack.toml`, `index.toml`, relevant `.pw.toml` files, `.packwizignore`, and the directory structure.
- Check the current Git status if the project is under Git.
- Determine whether the user wants a client pack, server pack, or a shared pack.
- Preserve unrelated files and existing user edits.
- Do not assume the current working directory is the pack root.

If the repository or files are unavailable, ask the user to provide them. Do not fabricate a project structure.

### 2. Check the installed CLI

Use the installed executable when available:

```sh
packwiz --help
packwiz <command> --help
packwiz --version
```

The exact availability of subcommands and flags can vary by Packwiz build. Treat the installed CLI's help output as authoritative for that environment. If Packwiz is not installed, explain that prebuilt binaries are available from the Packwiz GitHub Actions builds; the documented source installation command is:

```sh
go install github.com/packwiz/packwiz@latest
```

The Packwiz website documentation specifies Go 1.19 or newer for compiling from source.

Do not claim a command succeeded unless it was actually executed and its result inspected.

### 3. Initialize a pack

The documented initialization command is:

```sh
packwiz init
```

Run it from the intended, dedicated pack directory. The pack directory should not be the user's `.minecraft` directory or a MultiMC instance directory.

Initialization creates `pack.toml` and `index.toml`. Explain the purpose of each:

- `pack.toml` is the main pack metadata and identifies the pack, index, Minecraft version, and loader versions.
- `index.toml` lists pack files and their hashes for integrity checking.

Do not overwrite an existing pack during initialization without explicit user authorization.

### 4. Add mods and external files

For CurseForge:

```sh
packwiz curseforge install <slug-or-search-term>
packwiz curseforge install <project-or-file-url>
```

For Modrinth:

```sh
packwiz modrinth install <slug-or-search-term>
packwiz modrinth install <project-or-version-url>
```

The documentation also describes CurseForge `--addon-id` and `--file-id`, Modrinth project IDs, and category selection. Confirm exact syntax with `packwiz curseforge install --help` or `packwiz modrinth install --help` before using less common forms.

Aliases documented by the website include `packwiz cf add` and `packwiz mr add`.

Packwiz can resolve dependencies and prompt to install missing dependencies. It also checks game-version compatibility. The `[options]` setting `acceptable-game-versions` in `pack.toml` can allow additional Minecraft versions:

```toml
[options]
acceptable-game-versions = ["1.20.1", "1.20.2"]
```

Use only versions the user intends to support. Do not add broad compatibility values merely to bypass a warning.

#### Manually adding external files

For files not available through CurseForge or Modrinth, create a `.pw.toml` metadata file. Example:

```toml
name = "Example Mod"
filename = "example-mod.jar"
side = "both"

[download]
url = "https://example.com/example-mod.jar"
hash-format = "sha256"
hash = "<actual-sha256-hash>"
```

Rules:

- The metadata file uses the `.pw.toml` extension.
- `name`, `filename`, and `download` are required by the format.
- `filename` is the destination file path relative to the metadata file.
- `side` may be `both`, `client`, or `server`; the default is `both`.
- `[download]` requires an absolute HTTP or HTTPS URL, a hash, and a hash format.
- Supported hash formats are `sha256`, `sha512`, `sha1`, `md5`, and `murmur2`.
- Generate the hash from the actual downloaded file. Never guess or reuse a hash from a different version.
- Run `packwiz refresh` after manually adding, removing, or editing pack files so the index is updated.

A `.pw.toml` file can describe non-mod external files too, including resource packs.

#### Local/internal files

Files such as configuration files, scripts, quests, and custom mods can be placed directly in the pack directory in the corresponding game-relative folder. For example, configuration files can be placed in `config/`, and local mod JARs in `mods/`.

Run:

```sh
packwiz refresh
```

after manually adding, removing, or editing files.

### 5. Side and optional-mod configuration

The `.pw.toml` `side` field represents the physical Minecraft side:

- `both`: install on every installation.
- `client`: install on the client, including an integrated server.
- `server`: install on a dedicated server.

If omitted, the format defaults to `both`.

Optional mods use the `[option]` table:

```toml
[option]
optional = true
description = "Explain why a user might enable this mod."
default = false
```

- `optional` indicates whether the mod is optional.
- `description` explains the choice to the user.
- `default` controls whether it is enabled by default; its default is `false`.

Do not confuse the `[option]` table in a `.pw.toml` file with the `[options]` table in `pack.toml`.

### 6. Update mods

The documented commands are:

```sh
packwiz update <mod>
packwiz update --all
```

If multiple update sources exist in a metadata file, the Packwiz format does not define which source an implementation must choose. Do not promise deterministic source selection.

Before updating:

- Check whether the user wants one mod or all mods updated.
- Preserve pinned versions or constraints the user has explicitly requested.
- Inspect the changes after the update.
- Run `packwiz refresh` if files were manually changed outside the update workflow.

### 7. Refresh and maintain the index

Use:

```sh
packwiz refresh
```

Refresh after manual file additions, removals, or edits. The index tracks files and hashes for integrity checking.

`index.toml` contains a `files` array and a default `hash-format` (the format specification defaults this to `sha256`). Each file entry includes a relative `file` path and `hash`. Optional fields include:

- `hash-format`: an override for the index's default hash format.
- `metafile`: true when the entry is a TOML metadata file that references an external file.
- `preserve`: true to avoid overwriting an existing installed file.
- `alias`: an alternate downloaded filename; it is not compatible with `metafile` and may have limited support.

Avoid editing `index.toml` by hand unless the user specifically requests low-level format work. Prefer `packwiz refresh`.

#### Internal hashes

The `[options]` setting `no-internal-hashes = true` prevents Packwiz from generating hashes for local files. The documentation describes this as useful for avoiding Git merge conflicts and inconsistent hashes.

For distribution in this mode, use:

```sh
packwiz refresh --build
```

This generates internal hashes for distributing the pack with `packwiz-installer`. Confirm the installed CLI supports the flag before relying on it.

### 8. Git workflow

Packwiz metadata is TOML-based and designed to work well with Git. Binary files may be less convenient to manage in Git; consider Git LFS or hosting those files externally.

On Windows, Git line-ending conversion can change file contents and therefore invalidate hashes. Recommend a `.gitattributes` file that disables line-ending conversion for affected files. If files were already committed with conversion applied, the documented repair is:

```sh
git add --renormalize .
```

A `.packwizignore` file uses the same format as `.gitignore`. Use it to exclude files that should not be included in the pack index. The website documentation specifically calls out excluding Git metadata, for example `.git/**` and `.gitattributes`.

Never overwrite or reset a user's Git changes as a routine repair. Inspect `git status` first and explain the impact of any renormalization or bulk operation.

### 9. Import and export

#### Import CurseForge

```sh
packwiz curseforge import <path-to-modpack-zip>
```

Warning: importing can overwrite existing files in the current directory. Inspect the target directory and obtain explicit confirmation before running it if the directory is not empty or contains user work.

#### Export CurseForge

```sh
packwiz curseforge export
```

The result is a CurseForge-compatible `.zip`.

Important limitations:

- CurseForge's pack format does not support side-only mods. The documented default export targets clients and includes `client` and `both` mods.
- The `--side` flag can select which side to export; verify its exact syntax with CLI help.
- Mods without the necessary CurseForge metadata may be bundled as JARs. CurseForge staff approval may be required for non-CurseForge mods.
- Optional mods are not fully supported. Mods defaulting to disabled may be exported disabled, but users are not prompted to select optional mods.
- Check the archive contents to ensure it does not include the Packwiz executable, the exported archive itself, or other unintended files.

#### Export Modrinth

```sh
packwiz modrinth export
```

The result is a Modrinth-compatible `.mrpack`.

Important limitations:

- Modrinth supports side information. Packwiz can use Modrinth-provided side metadata or the side configured in `.pw.toml`.
- Mods without the necessary Modrinth metadata may be bundled as JARs. The pack creator is responsible for ensuring they have permission to redistribute those files.
- The official Modrinth app does not support optional-mod selection in the behavior described by the Packwiz documentation. It installs optional mods even when they default to disabled.
- Prism Launcher can prompt for optional mods when importing the exported `.mrpack` through its **Import Instance** flow. Installing through Prism Launcher's Modrinth section does not provide that prompt.
- Check the archive contents before publishing.

Never assume that exporting a pack grants redistribution rights. Remind the user to verify mod licenses and permissions, particularly when files are bundled into an export.

### 10. Hosting and installation

A Packwiz pack can be hosted on an HTTP/HTTPS web host, such as Netlify, GitHub Pages, or GitLab Pages.

For local testing:

```sh
packwiz serve
```

The documented local endpoint is:

```text
http://localhost:8080/pack.toml
```

The local server refreshes the index when queried, so manual refresh is not required for that testing workflow.

#### MultiMC-style installation

The documented workflow is:

1. Create a barebones launcher instance with the intended Minecraft version and mod loader.
2. Put `packwiz-installer-bootstrap.jar` in the instance's Minecraft folder.
3. Configure the launcher's pre-launch command:

```sh
"$INST_JAVA" -jar packwiz-installer-bootstrap.jar https://<host>/pack.toml
```

4. Export the launcher instance as a ZIP for distribution if required.

Use the actual hosted `pack.toml` URL. Do not invent a URL or claim the pack is publicly reachable without checking it.

#### Server installation

The documented server command is:

```sh
java -jar packwiz-installer-bootstrap.jar -g -s server https://<host>/pack.toml
```

- `-g` disables the GUI.
- `-s server` selects server-side files.

The Packwiz documentation also describes `PACKWIZ_URL` support in itzg's `docker-minecraft-server` image.

## Format reference

Use the repository's JSON schemas as the validation reference when available:

- `schemas/pack.json`
- `schemas/index.json`
- `schemas/mod.json`

The schemas are Draft 7 JSON Schema representations of the Packwiz TOML structures. They describe the format; they are not themselves TOML files.

### `pack.toml`

Core fields:

- `pack-format`: format identifier. The specification describes `packwiz:1.1.0` as the current value in the supplied source. If absent, consumers default to `packwiz:1.0.0` for backwards compatibility.
- `name`: required pack name.
- `author`: optional author string.
- `version`: optional pack version; the spec says it is not used by tools or the installer to determine whether the pack is outdated.
- `description`: optional short description.
- `index`: required index file path, hash, and hash format.
- `versions`: required component versions, including `minecraft` and optional loader versions such as `fabric`, `forge`, `liteloader`, and `quilt`.

Compatibility rules described by the supplied specification:

- If `pack-format` is present, consumers should reject values not beginning with `packwiz:`.
- The version suffix must be valid SemVer.
- Consumers should reject a major format version greater than the version they support.
- A newer minor version may prompt a consumer update.
- Pack tools should suggest/support migration when they implement a newer format.

Do not upgrade the pack format just because a newer value is imagined. Check the actual project's format and the tools' supported version.

### `index.toml`

- `files` is the list of indexed files and defaults to an empty list if not defined.
- `hash-format` is the default hash format and defaults to `sha256`.
- Each file path is relative to the index file.

### `.pw.toml`

Required fields include `name`, `filename`, and `[download]` with `url`, `hash`, and `hash-format`.

The `side` enum is `both`, `client`, or `server`, defaulting to `both`.

The optional `[option]` and `[update]` tables provide optional-mod configuration and update metadata.

Supported standardized update sources in the supplied specification:

- `[update.curseforge]`: required numeric `project-id` and `file-id`.
- `[update.modrinth]`: required string `mod-id` and `version`.

Implementations may support additional update sources. The supplied specification says that when multiple sources are defined, the implementation chooses one and the choice is not guaranteed to be deterministic.

### Paths, URLs, and hashes

- Pack paths use forward slashes and are relative to the relevant pack or metadata file.
- Paths must not escape the pack root. Validate paths and guard against traversal.
- The format requires support for special characters, including URL-percent-encoded characters such as spaces and square brackets.
- Download URLs must be absolute HTTP/HTTPS URLs for interoperable use.
- Binary hashes are hexadecimal; parsing should ignore letter case.
- Numeric hashes such as Murmur2 are stored as strings to preserve their value.
- Supported formats: `sha256`, `sha512`, `sha1`, `md5`, `murmur2`.
- The specified Murmur2 variant is the CurseForge variant (32-bit MurmurHash2, seed 1, with bytes 9, 10, 13, and 32 removed before hashing), stored as an unsigned integer.

## Validation checklist

Before declaring a pack ready:

- [ ] The pack root contains a valid `pack.toml`.
- [ ] `pack-format` is compatible with the intended tooling.
- [ ] `pack.toml` has a valid pack name, index reference, Minecraft version, and intended loader version.
- [ ] The referenced index exists and its hash is current.
- [ ] Every indexed path is relative, valid, and remains inside the pack root.
- [ ] Every `.pw.toml` file has the required metadata and a valid HTTP/HTTPS download URL.
- [ ] Hashes were calculated from the exact files they describe and use a supported algorithm.
- [ ] `side` values and optional-mod settings match the intended installation behavior.
- [ ] Manual file changes have been followed by `packwiz refresh`, unless using the documented `packwiz serve` refresh behavior or a deliberate `--build` workflow.
- [ ] `.packwizignore` excludes files that should not ship.
- [ ] Git line-ending settings will not invalidate file hashes.
- [ ] Export archives contain only intended files.
- [ ] Redistribution permissions have been checked for bundled third-party files.
- [ ] The hosted `pack.toml` URL is reachable and the installation flow is appropriate for the target launcher or server.

## Troubleshooting

### Hash mismatch or invalid hash

1. Identify the exact file and expected hash format.
2. Check whether Git line-ending conversion modified the file.
3. Recalculate the hash from the exact bytes that will be distributed.
4. Check whether the file changed after the last refresh.
5. Run `packwiz refresh` when appropriate.
6. Do not replace a hash with a guessed value or disable hash checks as a shortcut.

### File missing from the installed pack

1. Confirm the file is under the pack root and not excluded by `.packwizignore`.
2. Confirm it appears in `index.toml` after refresh.
3. For an external file, confirm the `.pw.toml` metadata is indexed and has a valid download URL.
4. Check the relevant client/server side selection.

### Mod version rejected

1. Check the Minecraft version and loader version in `pack.toml`.
2. Check the selected file's supported game versions and loader.
3. Install a compatible file, or add only intentionally supported extra versions to `acceptable-game-versions`.
4. Do not suppress compatibility checks without explaining the risk.

### Export contains unexpected files

Inspect `.packwizignore`, the index, and the output archive. Exclude build artifacts, the Packwiz executable, prior exports, and repository metadata as appropriate. Re-export and inspect the new archive.

### Optional mods behave differently in a launcher

Explain the export-target limitations in the **Import and export** section. Do not imply that every launcher supports the Packwiz optional-mod UI or default-disabled behavior.

## Safety and change management

- Ask before destructive operations, imports into non-empty directories, bulk updates, or overwriting user files.
- Do not delete files merely because they are absent from an expected example.
- Do not silently change Minecraft or loader versions.
- Do not silently change mod versions, sides, optional defaults, hashes, or download sources.
- Do not fabricate metadata, project IDs, file IDs, or permissions.
- Treat remote metadata and downloaded files as untrusted input.
- Validate paths against traversal and ensure writes remain within the pack root.
- Avoid exposing secrets in logs, URLs, or generated files.
- Prefer small, reviewable changes and summarize the files and commands changed.

## Response expectations

When completing a task, report:

1. What was changed.
2. Which Packwiz commands were run (and whether they succeeded).
3. Which files were created or modified.
4. Any validation performed.
5. Any remaining limitations or manual steps.

If a command could not be run, state that clearly and provide the exact command the user can run. Distinguish verified facts from recommendations and assumptions.
