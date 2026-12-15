# Servers, Nix and installation

## Install the CLI only

Release archives are named `riven-cli-<arch>-<os>`:

```bash
curl -L -o riven-cli.tar.gz \
  https://github.com/BX-Team/Riven/releases/latest/download/riven-cli-x86_64-linux.tar.gz
tar -xzf riven-cli.tar.gz && ./riven --version
```

With Nix: `nix run github:BX-Team/Riven#riven-cli`.

## How install behaves

- Only `server` or `both` entries plus `overrides/common` and `overrides/server` reach a server.
- Only files Riven installed are removed; worlds and added mods stay.
- Files marked `preserve` are not overwritten once changed.
- An interrupted install keeps the previous state; run it again.
- An unchanged pack costs one small request, so updating on every start is fine.

## systemd

```ini
[Service]
WorkingDirectory=/srv/mc
ExecStartPre=/usr/local/bin/riven install --headless
ExecStart=/srv/mc/run.sh
```

The first install (with link and `--side server`) must be done before this.

## Nix

```nix
modpack = riven.lib.mkModpack {
  pkgs = nixpkgs.legacyPackages.x86_64-linux;
  src = ./.;                  # pack repository
  side = "server";            # default; or "client"
  groups.velocity = true;     # others keep pack defaults
  exclude = [ "easylogin" ];  # entry ids
};
```

The input is `inputs.riven.url = "github:BX-Team/Riven";`. No `packHash` is needed. `riven.lib.readPack ./.` returns the parsed `riven.json` (`pack.minecraft`, `pack.loader.type`, `pack.loader.version`).

Keep secrets, ports and `server.properties` in the Nix module, not in `overrides/server/`.
