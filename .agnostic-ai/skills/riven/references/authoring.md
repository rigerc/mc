# Authoring

## Contents
- New and imported packs
- Adding content
- Updating and pinning
- Removing
- Sides and optional groups
- Configs and overrides
- Migrating Minecraft or loader
- Hand-edited fields
- Debugging

## New and imported packs

```bash
riven init --mc 1.21.1 --loader neoforge      # fabric (default), quilt, forge, neoforge; name@version
```

There is no vanilla pack. `name` and `id` come from the folder name, the version starts at `0.1.0`, and `.riven/`, `dist/`, `exports/` are added to `.gitignore`. Commit `overrides/` and `local/`. Fix `id` before `keygen`, because the key is looked up by it.

```bash
riven import mrpack ./pack.mrpack             # path or URL
riven import packwiz ./dir                    # directory, pack.toml, or its URL
```

Import into an empty directory; it refuses an existing `riven.json`. Afterwards check:

- `unmatched` files were left out of the pack.
- URL entries arrive pinned. Unidentified embedded files are copied to `local/`.
- Optional files go to a group `optional`, off by default.
- Sides: when the archive states none, only client-only is trusted and the rest become `both`. Review server-only mods.

## Adding content

```bash
riven search sodium
riven search --kind shader complementary      # mod (default), resourcepack, shader
riven add sodium lithium                      # all or nothing
riven add --pin https://modrinth.com/mod/sodium/version/<version>
riven add --source github --asset 'mymod-neoforge-*.jar' owner/repo
riven add --source url https://host/file.jar
riven add --source local ./local/file.jar
```

- A name that is not an exact slug or id is searched **among mods only**. Add shaders and resource packs by slug.
- A search with a single hit is accepted even if the title differs. Confirm what was added.
- A mistyped local path is treated as a Modrinth query unless `--source local` is given.
- A version or release-tag URL picks that version but does **not** pin it. Add `--pin`.
- Without `--beta`, the newest release is taken. If no release fits, the newest beta or alpha is taken anyway.
- Local files must sit under `local/` or `overrides/`; files from outside the repository are copied into `local/`.
- Data packs are rejected: the game reads them only from a world's `datapacks` folder.
- Adding something already present as a dependency fails. To keep it when its parent goes, set its `reason` to `explicit`.
- The plan's warnings do not stop the save. Read them.
- Set `GITHUB_TOKEN` or `GH_TOKEN` if GitHub rate-limits.

## Updating and pinning

```bash
riven update --dry-run
riven update                                  # every `follow` entry
riven update sodium iris
riven update my-url-mod --url https://host/new.jar
riven pin sodium                              # `unpin` reverses it
riven list --outdated
```

- URL entries do not update by themselves; use `--url` with exactly one id.
- A changed `local/` file makes `build` fail until `riven update <id>`. Pinned entries are skipped, so unpin, update, pin.
- `update` moves a URL, GitHub or local entry to Modrinth when Modrinth hosts the identical file. The note says so.
- GitHub entries follow newer releases that match the stored asset pattern.

## Removing

```bash
riven why fabric-api
riven remove some-mod                         # also drops dependencies only it needed
riven remove some-mod --keep-deps
```

See who requires an entry before removing it: the command proceeds regardless.

## Sides and optional groups

```bash
riven side iris client                        # client | server | both
riven group add shaders --name "Shaders" --description "Shader support"   # add --default to enable by default
riven group set iris shaders                  # `none` takes it out
riven group rm shaders                        # its entries become unconditional
```

Sides come from Modrinth metadata (GitHub, URL and local: from the jar). A `both` dependency inherits the side of the entry that pulled it in.

To make a feature optional, group the mod **and every dependency only it needs**, as shown by `riven list --tree`. A library shared with required content stays ungrouped.

A player's group choices are remembered. Changing `default` later affects new installs only.

## Configs and overrides

`overrides/common/` goes to both sides; `overrides/client/` and `overrides/server/` replace the common file of the same path on their side. A path cannot come from both an override and a content entry, and symlinks fail the build.

```json
"files": {
  "preserve": ["options.txt", "config/xaero/**"],
  "ignore": ["**/*.bak"]
}
```

Globs are relative to the game directory, **without** `overrides/<scope>/`. `*` and `?` stay within one path segment; `**` spans segments.

- Without `preserve`, an update overwrites the player's edits to that file. With it, edited files are kept and untouched files still update.
- `ignore` affects override files only.
- Keep secrets, worlds, caches and machine-specific paths out of `overrides/`.

```bash
riven test                 # plays the client side in a launcher instance
riven test --pull          # copy back changed override files
riven test --pull --new    # also new files in config/, defaultconfigs/, kubejs/, options.txt
```

`test` exists on Riven master/next builds only: the 1.3.2 release CLI has no `test` and cannot launch the game. `test` needs a display and an account added in the launcher. On a headless machine, ask the user to run it, and verify file sets as described in `release.md`. It does not test a server.

## Migrating Minecraft or loader

```bash
git commit -am "before migration"
riven migrate 1.21.4       # no version = latest release
```

`migrate` has no dry run, and without a terminal it applies its default answers (see SKILL.md). If it cancels, `riven.json` is unchanged; report which entries have no version and let the user choose between waiting, removing them, or `--yes`. With `--yes`, those entries **stay at the old version**.

Afterwards: run `check` and the audit, verify every non-Modrinth entry by hand (it only warns about them), review overrides (they are not migrated), and test in game.

`migrate` does nothing when the Minecraft version is unchanged. To change only the loader build, edit `loader.version`, then run `check`.

## Hand-edited fields

No command sets these: `name`, `id`, `authors`, `description`, `icon`, `loader.version`, `java.memory` (`{"min": "2G", "recommended": "6G"}`), `java.jvm_args`, `files.preserve`, `files.ignore`, a group's `name`/`description`/`default`, and an entry's `disabled` (kept in the project, left out of releases) or `reason`.

Keep `$schema` and `format`. Do not edit hashes, sizes, URLs or source versions. Run `riven check` afterwards.

## Debugging

| Symptom | Likely cause and next step |
|---|---|
| `requires X on the server, which is missing` | X is client-side while its parent is `both`. Fix with `riven side X both`. |
| `provides <version>` mismatch | Update or pin the provider to a version in range; `riven why` shows who needs it. |
| `not built for the pack's loader` | Wrong asset or file. Re-add with the right `--asset`. NeoForge accepts Fabric mods only with Sinytra Connector. |
| `mod X is shipped by a, b` | Two entries carry one mod. Remove one. |
| `changed since it was added` | Local file drifted: `riven update <id>`. |
| `already built with different contents` | `riven bump`, then build. |
| Ambiguous GitHub assets | Pass `--asset` with a pattern. |
| Game crashes, `check` clean | Read the crash report path `riven test` prints (`test` is master/next only, not in 1.3.2). Bisect by setting `disabled: true` on half the suspects, keeping dependencies together, then restore. |
