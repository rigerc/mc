# Releasing and installing

## Contents
- Signing key
- Staged release
- Fresh clone or CI
- Rollback
- Checking what each side gets
- Player and server installs
- Exports

## Signing key

```bash
riven keygen       # creates it once; prints the public key
```

| OS | Path |
|---|---|
| Linux | `~/.config/riven/keys/<pack-id>.ed25519` |
| macOS | `~/Library/Application Support/Riven/keys/<pack-id>.ed25519` |
| Windows | `%APPDATA%\Riven\keys\<pack-id>.ed25519` |

The user should back it up. A new key is not a replacement: installs that pinned the old one refuse updates. If it is missing on this machine, restore it instead of running `keygen`.

## Staged release

```bash
riven check --json && python <skill-dir>/scripts/pack_audit.py .
riven bump patch                                   # major | minor | patch | 2.4.0
riven build --channel testing --notes "What players will notice."
riven deploy                                       # pushes; needs approval
riven install gh:owner/repo --channel testing --dir /tmp/try --headless
# after approval:
riven publish stable 1.2.3
riven deploy
```

- `bump` keywords need `MAJOR.MINOR.PATCH`. Versions and channels may use letters, digits, `. - _ +`.
- Pass `--notes` on the first build of a version. Rebuilding with different notes counts as changed content.
- `--unsigned` is for local experiments only. Do not move a signed pack to unsigned.
- `deploy` needs a git repository, commits `dist/` to `gh-pages` without touching the working tree, keeps previously published files, and refuses to rewrite published releases or blobs. `--no-push` stops before pushing.
- First deployment: the user enables GitHub Pages for the branch root.
- Give players a link that carries the key: `gh:owner/repo#key=ed25519:…`. Without it, the first install trusts whatever key is served.

## Fresh clone or CI

`dist/` is ignored by git, so a new checkout has no earlier releases. Building there drops older release notes and cannot detect a reused version until deploy. Restore it first:

```bash
git fetch origin gh-pages:refs/remotes/origin/gh-pages
riven deploy --no-push        # with dist/ empty: fetches published files back, commits nothing
```

In CI, write the key from a secret to the path above with mode 600, and never echo it. Then `check`, `bump` or verify the version, `build`, `deploy`.

## Rollback

```bash
riven publish stable 1.2.2
riven deploy
```

Both need approval. Use the machine holding the key. Fix forward afterwards with a new version number.

## Checking what each side gets

This verifies downloads and file layout without a display. It does not boot the game.

```bash
riven export riven                                      # exports/<id>-<version>.riven
riven install exports/<id>-<version>.riven --side server --dir /tmp/srv --headless
riven install exports/<id>-<version>.riven --side client --dir /tmp/cli --groups +shaders,-minimap --headless
```

Use new temporary directories. A `--groups` list that starts with `-` must be written `--groups=-minimap`. To test the server itself, install the matching server loader into that directory and boot it; that is the only proof a dedicated server works.

## Player and server installs

```bash
riven install gh:owner/repo --side server --dir /srv/mc --headless
riven install --dir /srv/mc --headless       # later updates reuse source, side and groups
riven status --dir /srv/mc
```

- `source`: pack URL, channel pointer URL, `gh:owner/repo`, or a `.riven` file.
- Riven removes only files it installed. Files the user added stay. Managed files are overwritten unless preserved.
- Without `--headless` or `--yes`, a terminal asks first; with no terminal it applies anyway.
- `riven gc --dry-run --dir /srv/mc` before `gc`, listing every `install` directory.
- `riven trust list`; `riven trust reset <url>` only after the new key is confirmed with the pack author through another channel.

## Exports

```bash
riven export mrpack                 # both sides
riven export prism                  # client unless --side server
riven export riven --out ./x.riven
```

- `.mrpack` links files only from `cdn.modrinth.com`, `github.com`, `raw.githubusercontent.com`, `gitlab.com`. Everything else is embedded in the archive.
- Prism exports embed all files and include only default-on groups.
- Embedding redistributes files: ask the user to check that the licences allow it.
- A file that cannot be fetched is left out and the command still succeeds. Read `skipped` (`--json`).
