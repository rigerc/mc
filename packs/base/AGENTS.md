# base

Lean **baseline** pack: the common starting point every future modpack in this repo is built on. Backend: **Riven** (`riven.json`; never hand-edit it). MC 1.21.1, NeoForge 21.1.268. Derived from pack-b's proven list, deliberately trimmed to ~66 entries — themes (Create, tech, magic, quests beyond Boundless, big worldgen) belong in the derived packs, not here.

## Play loop

None of its own: vanilla-plus performance, QoL, worldgen variety, and the visual set (Iris + Distant Horizons). Keep changes baseline-neutral; gameplay-changing mods (Large Ore Deposits is the one approved exception) need a deliberate decision.

## Key constraints

- **Sodium is pinned at 0.8.13** because the current Iris 1.21.1 NeoForge build (1.8.14-beta.1) declares that exact version. `sodium-extra` (0.9.5) and `reeses-sodium-options` (2.2.4) are also pinned — newer releases require Sodium 0.8.15. Unpin all three together, only when Iris ships a build for a newer Sodium.
- **Iris is a beta channel build** — it was added with `--beta`; a plain `riven update` will not move it off the pinned 0.8.13-compatible line without re-adding with `--beta`.
- **Quest: Boundless only** (client-required, server-unsupported). No Questlog by user decision. No quest *book* ships — no `config/boundless/questpacks/` data in either pack; books are per-pack content.
- CurseForge-only mods from pack-b (Leaky, AllTheLeaks, fix GPU memory leak, Toast Control, Easy Name Tags) are intentionally absent; ModernFix covers the leak-fixing.

## Areas (each was one beads batch under epic mc-dmt)

- Performance/fixes: lithium, ferrite-core, modernfix, packet-fixer, clumps; client: sodium, sodium-extra, reeses-sodium-options, immediatelyfast, optileaves, cubes-without-borders, entityculling, iris
- Libs: searchables, balm, cloth-config, mezzconfig, bookshelf-lib, prickle, collective, supermartijn642s-{core,config}-lib, forgeendertech, txnilib, coroutil, yungs-api, midnightlib — only what a listed mod needs; don't pre-add libs for mods a derived pack might bring
- QoL client: appleskin, mouse-tweaks, betterf3, durability-tooltip, controlling, jei (+jer, jep), jade, extreme_sound_muffler, enchantment-descriptions, polymorph, ok-zoomer, freecam, natures-compass, explorers-compass, better-advancements, hide-experimental-warning, default-options, measurements, what-are-they-up-to, controlify (+yacl dep), chunky (pregeneration, both)
- QoL gameplay: kleeslabs, trash-cans, trade-cycling, despawn-tweaks, torchmaster, stack-refill
- Worldgen (mostly server-side): biolith, lithostitched, natures-spirit, sparsestructures, structory, biome-spawn-point, large-ore-deposits, yungs-better-{strongholds,dungeons,mineshafts}
- Visual client: distanthorizons, lambdynamiclights, not-enough-animations, fallingleavesforge, entity-model-features + entitytexturefeatures, travelers-titles, blur-plus, bad-wither-no-cookie, simple-voice-chat (both)
- Quest: boundless-quests

## Maintenance

```bash
tools/local/mcdev.sh update-test --pack base   # after every batch of riven add/remove
tools/local/mcdev.sh riven-check --pack base
tools/local/mcdev.sh check --pack base          # full export + client/server verify
tools/local/mcdev.sh report --pack base         # HTML report (needs sync first)
```

Mod changes run from `packs/base/` with native `riven add/remove/update/pin`; set `side` deliberately (worldgen = server, visuals/JEI ecosystem = client, everything else both). DH-on-shaderpacks only works with DH-compatible shaderpacks; shaderpacks stay per-user, never shipped.
