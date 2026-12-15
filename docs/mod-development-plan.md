# Mod development workspace plan

## Goal

Add a standalone script to create a custom NeoForge mod as its own private GitHub repository. The mod must be independently developed and released, with no dependency on this workspace's modpacks or `mcdev` lifecycle.

## Confirmed decisions

Settled during the planning interview; these are requirements, not open questions.

| Decision | Choice |
|---|---|
| Primary goal | Create new mods, independent of any modpack |
| Where each mod lives | Its own repository, so it can be developed and released independently |
| Remote repository | Created by the workflow, **private** from the start |
| Starter content | Cleaned-up MDK copy: example mod renamed, boilerplate removed |
| Release automation | Tag-triggered GitHub Actions build that publishes a GitHub Release |
| Entry point | A separate script, **not** an `mcdev` command |

## Recommended shape

- Put the creation script in this workspace's tooling, but create each generated checkout in a caller-selected local destination as an independent repository. Do not put generated projects in a workspace `mods/` directory or add them to pack discovery.
- Seed projects from [NeoForgeMDKs/MDK-1.21.1-ModDevGradle](https://github.com/NeoForgeMDKs/MDK-1.21.1-ModDevGradle), which is the NeoForge-generated ModDevGradle template for Minecraft 1.21.1. Pin the source revision. Preserve the Gradle wrapper and useful `client`, `server`, `gameTestServer`, and `data` run configurations.
- Clean the starter: replace all example mod identifiers, package names, and display metadata with the new mod's values; remove example implementation and explanatory template boilerplate while keeping required Gradle setup, metadata processing, and useful run configurations.
- Keep Gradle outputs, IDE state, run directories, and local repositories out of source control using project-local ignore rules.
- Use Java 21 and Minecraft 1.21.1 / NeoForge as the initial project baseline from the referenced MDK. These are mod project defaults, independent of any pack's exact runtime setup.

## Work plan

### 1. Define the standalone creation script

- Add a separate script (not a `mcdev` command) that accepts or prompts for the new repository/mod identity and local destination.
- Check prerequisites before creating anything: authenticated GitHub CLI access, Java 21, and network availability. Fail clearly if the destination already exists or `gh` cannot create repositories.
- Create the GitHub repository as **private** and push the initialized local project to it. Allow an owner/organization to be selected or supplied; settle the default during implementation.
- Document script usage and prerequisites in this workspace, while keeping generated project's own README focused on that mod.

### 2. Generate and clean the MDK starter

- Fetch the pinned MDK revision into the requested destination without retaining upstream Git history as the new mod's history.
- Validate mod id format and safely substitute mod id, display name, group/package, version, license, README, metadata templates, and source package paths.
- Remove template-only example classes/resources and boilerplate comments where they no longer help, while preserving required Gradle configuration, wrapper files, licenses/notices, and NeoForge run setups.
- Record the upstream MDK revision in the generated repository so the starter can be traced and refreshed deliberately.
- Initialize a fresh Git history, create the private GitHub remote, and push the initial commit. Avoid overwriting any pre-existing local directory or remote repository.

### 3. Include independent build and release automation

- Add a GitHub Actions workflow to each generated repository. On tags matching the agreed release pattern (suggested: `v*`), check out the source, set up Java 21, run the Gradle wrapper build, and create a GitHub Release containing the built mod jar.
- Grant the workflow only the repository content permission needed to publish releases. Use GitHub's provided token; no user token should be embedded in the generated repository.
- Ensure failed builds do not create a release. Confirm artifact selection is deterministic and excludes sources, dev jars, and unrelated build outputs.
- Keep the wrapper usable locally for `build`, `runClient`, `runServer`, `runGameTestServer`, and `runData`; document these in the mod README.

### 4. Validate the generated repository end to end

- Validate inputs and the MDK substitutions before GitHub repo creation where possible, so avoidable errors do not leave empty remotes.
- Run a Gradle build locally for a generated sample and verify that the expected jar is produced.
- Verify the generated workflow runs on a version tag and publishes that jar as a GitHub Release asset.
- Ensure generated projects and their release workflow do not call packwiz, alter a pack, or require `mcdev`.

## Suggested implementation order

1. Choose script name/interface, default GitHub owner, and required project inputs.
2. Select and pin the upstream MDK revision; define exactly which template examples/comments are removed and what notices remain.
3. Implement safe project generation, identifier replacement, Git init, private remote creation, and initial push.
4. Add the generated project's local usage docs and tag-triggered Java 21 build/Release workflow.
5. Exercise the script with a disposable private repository: generate, inspect, build, tag, and confirm the Release jar.
6. Document how to make a repository public later and how to update the MDK baseline.

## Decisions to settle during implementation

- Script name, exact arguments/prompts, local destination behavior, and whether it is shell-only or requires Python.
- Default GitHub owner/organization and repository naming rules.
- Which MDK commit/tag to pin and how often the template is refreshed.
- Which example files and comments count as removable boilerplate; retain legal notices and required Gradle/configuration behavior.
- Release tag pattern and whether the GitHub Release should be a draft or published immediately (suggested: published after a successful tagged build).
- Whether to add later marketplace publishing as a separate optional feature. It is not part of this plan's initial scope.

## Explicit non-goals

- Creating a workspace-local collection of mods under `mods/`.
- Adding mod creation or install commands to `mcdev`.
- Automatically installing generated mods into `packs/`, editing packwiz metadata, or requiring a modpack to create or release a mod.
- Publishing to Modrinth or CurseForge in the initial workflow.

## Reference

- [NeoForge 1.21.1 ModDevGradle MDK](https://github.com/NeoForgeMDKs/MDK-1.21.1-ModDevGradle) — generated template repository.
- [MDK `build.gradle`](https://raw.githubusercontent.com/NeoForgeMDKs/MDK-1.21.1-ModDevGradle/main/build.gradle) — ModDevGradle plugin, Java 21 toolchain, run configurations, metadata generation, and generated resource setup.
- [MDK `gradle.properties`](https://raw.githubusercontent.com/NeoForgeMDKs/MDK-1.21.1-ModDevGradle/main/gradle.properties) — version and mod identity properties.
- [MDK README](https://github.com/NeoForgeMDKs/MDK-1.21.1-ModDevGradle#readme) — template setup and Mojang mappings note.
