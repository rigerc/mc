# pack-new

## Pack profile

- Tech progression for solo play on high-end hardware.
- Minecraft 1.21.1 with NeoForge 21.1.268.
- Includes shader support and Distant Horizons; exact compatibility between NeoPoculus and Distant Horizons still needs an in-game check.
- Uses Boundless: Quests for solo integrated-world play. The mod is client-required and does not support dedicated servers.

## Mod relationships

- Oritech requires Athena, GeckoLib, and Architectury API. Create and Oritech both add machinery with different progression and mechanics.
- Neo Tinkers requires Neo Mantle; both are CurseForge downloads.
- No Man's Land requires Biolith. Mixed Litter is embedded by No Man's Land and is not a separate pack entry.
- NeoPoculus requires Embeddium. EMI provides recipe lookup and integrations for the tech mods.
- JEI (client only) is installed for Boundless: Quests, which soft-depends on it (`jei` 19+, client, ordering AFTER); MezzConfig is JEI's config library. EMI and JEI are both present, so recipe-viewer keybinds overlap; drop EMI if the overlap is unwanted.

## Maintenance

- Run packwiz commands from this directory. After manual pack changes, run `packwiz refresh`.
- Validate with `tools/local/mcdev.sh --pack pack-new check`, `tools/local/mcdev.sh --pack pack-new update-test`, and `tools/local/mcdev.sh --pack pack-new riven-check`.
- Build the local report with `tools/local/mcdev.sh --pack pack-new report`.
- No config files or quest data are present yet. Boundless quest data, if added, belongs under `config/boundless/questpacks/`.
