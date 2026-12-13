# Exporting, hosting, and installing packwiz packs

## Import (CurseForge)

```sh
packwiz curseforge import <modpack.zip or installed metadata .json>
```

Imports every mod and file into the **current directory**, overwriting existing files. Check that the directory is empty or under version control, get explicit confirmation otherwise, and remember that importing someone else's pack requires permission or a license to redistribute it.

`packwiz curseforge detect` (experimental) finds `.jar` files in the mods folder that exist on CurseForge and replaces them with downloaded-from-CurseForge metadata.

## Export: CurseForge

```sh
packwiz curseforge export [-s <side>] [-o out.zip]
```

- Produces a `.zip` in the pack folder.
- The format has no side-only mods, so a single side is exported; default is `client` (mods with side `client` or `both`). Use `client`, `server` or `both` to match the `side` values in `.pw.toml`; check `packwiz curseforge export --help` if unsure.
- Mods lacking CurseForge metadata (for example installed from Modrinth) are bundled as JARs; CurseForge staff must approve these.
- Optional mods: no prompt is shown. Mods with `default = false` are exported disabled.
- `author` and `version` from `pack.toml` are written into the manifest.

## Export: Modrinth

```sh
packwiz modrinth export [-o out.mrpack] [--restrictDomains=false]
```

- Produces a `.mrpack` in the pack folder. `version` in `pack.toml` is required.
- Side information comes from Modrinth or from the `.pw.toml` `side`. The Modrinth app filters server-side mods; servers can use `mrpack-install` or packwiz-installer.
- Mods lacking Modrinth metadata (for example from CurseForge) are bundled as JARs. The pack creator is responsible for having permission to redistribute them.
- `--restrictDomains` (default true) limits download domains to those Modrinth allows. Do not disable it just to get an export through; explain that Modrinth may reject the pack.
- `description` from `pack.toml` is written into the manifest.
- Optional mods: the Modrinth app installs all of them, even `default = false` ones, without asking. Prism Launcher's **Import Instance** with the `.mrpack` prompts for optional mods; installing through Prism's Modrinth section does not.

## After any export

List the archive (`unzip -l`) and check for the packwiz binary, previous exports, git metadata, and other unintended files. Fix `.packwizignore` and re-export if needed. Exporting does not grant redistribution rights.

## Hosting a pack for packwiz-installer

1. Publish the pack folder (including `pack.toml`, `index.toml`, `*.pw.toml`, and the files referenced by the index) to an HTTP/HTTPS host such as Netlify, GitHub Pages, or GitLab Pages. Run `packwiz refresh` before publishing (or `packwiz refresh --build` when `no-internal-hashes` is on).
2. Test locally first: `packwiz serve` serves `http://localhost:8080/pack.toml` and refreshes the index on each query. `--basic` disables refreshing and serves any file in the directory.
3. Verify the hosted `pack.toml` URL actually responds before telling the user it works. Do not invent the URL.

## Client install (MultiMC, Prism, ATLauncher-style)

1. Create a barebones instance with the right Minecraft version and loader (memory overrides are sensible).
2. Download `packwiz-installer-bootstrap.jar` from https://github.com/packwiz/packwiz-installer-bootstrap/releases into the instance's Minecraft folder (the one holding `options.txt`; called `.minecraft` or `minecraft`).
3. Edit Instance, Settings, Custom commands: enable it and set the pre-launch command:

   ```sh
   "$INST_JAVA" -jar packwiz-installer-bootstrap.jar https://<host>/pack.toml
   ```

4. Export the instance as a `.zip` for distribution; users add it with Add instance, Import from zip, and the installer updates the pack on every launch.

packwiz-installer supports side-only mods and shows a GUI for optional mods.

## Server install

```sh
java -jar packwiz-installer-bootstrap.jar -g -s server https://<host>/pack.toml
```

- `-g` disables the GUI.
- `-s server` installs only mods with side `server` or `both`.
- itzg's `docker-minecraft-server` image supports packwiz through the `PACKWIZ_URL` environment variable pointing to the hosted `pack.toml`.
