# pack-a

**Riven** pack, MC 1.21.1, NeoForge 21.1.268. Everything in `base` plus pack-b's full mod set (Create-centered singleplayer), **minus** multiplayer-only mods and Questlog. Built as a variant of pack-b for solo play; treat `packs/base/AGENTS.md` for the shared chassis notes.

## What was excluded from pack-b (and why)

- **Questlog** — user decision: no Questlog. Boundless mod ships (from base) but with **no quest book data** — `config/boundless/questpacks/` is intentionally absent; author a book per-pack if quests are wanted.
- **FTB Chunks / FTB Teams / FTB Library** — claims/team management is multiplayer-only
- **Lootr** — per-player loot instancing has no effect solo
- **Create Aeronautics: Claims** — airship land claims are a server feature

Simple Voice Chat and What Are They Up To remain (inherited from base): multiplayer-flavoured but harmless solo.

## Version pins (deviate from Modrinth-latest, matching proven pack-b builds)

- **Sodium 0.8.13** (+ Sodium Extra 0.9.5, Reese's 2.2.4) — pinned for Iris 1.8.14-beta.1, same as base
- **Create Aeronautics 1.3.3 bundled** (`demX2roU`) — Modrinth's newest *release* is 1.2.1, but CBC, Aeroworks, Deep Seas, Hostile Skies etc. require `simulated`/`aeronautics` 1.3.x
- **AeroEngine 1.3.0** (`eqi1VZul`) — its 1.3.1+ declares an older Aeronautics range
- **Create: Radars 5.0.3** (`q723aMHO`) — newest declares CBC's `cbcatfix` incompatible
- **CreateBetterFps 1.1.5** (`dxmPYimo`) — newest requires Sodium 0.8.14+
- **Create: Sophisticated Air Tank** — URL entry; its legacy `META-INF/mods.toml` is a broken template, but the valid `neoforge.mods.toml` makes it load fine (Riven lists it as "unreadable", a false alarm)

## CurseForge-only entries

26 mods are added as direct forgecdn `url` entries (no Modrinth mirror or index gap): AllTheLeaks, Building Gadgets 2, CCMCP, Chisel Chipped Integration, Aeronautics blast physics, PhysicsKnife, Avionics, Create: Chipped, Rancher, SA Curios Jetpacks, Cupboard, Easy Name Tags, GPU memleak fix, FTB Backups 3, FTB Obsidian, JEI Ores, Leaky, Let it Walk!, Neo Mantle, Neo Tinkers' (+ Tool Evolution), Prone was Pressed, Recipe Essentials, Sophisticated Air Tank, Structure Essentials, Village Reputation & Gossip. If one 403s on update, try `edge.forgecdn.net/files/<id>/<id-last-3>` (mediafilez host is flaky) or download to `local/`.

**Axiom is deliberately absent** (user dropped it): Fabric-only jar that only loads via Sinytra Connector.

## Maintenance

```bash
tools/local/mcdev.sh update-test --pack pack-a   # after any riven add/remove
tools/local/mcdev.sh riven-check --pack pack-a
tools/local/mcdev.sh check --pack pack-a         # full client+server verify
tools/local/mcdev.sh report --pack pack-a        # HTML report (sync first)
```

Note: pack-b's KubeJS scripts, configs, resourcepacks/datapacks and shaderpacks did **not** carry over — this pack is mods-only on top of base. If a KubeJS script pack-b relies on is needed, copy it from `packs/pack-b/kubejs/` into `overrides/common/`.
