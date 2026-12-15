---
name: pack-audit
description: Audit a pack for duplicates, overlapping mods, missing or wrong-side dependencies, outdated or pinned mods and Riven check findings; write an HTML report and file beads issues for what needs fixing.
argument-hint: "[pack id]"
---

Audit the pack named after the command (default: the only pack, else ask). Detect backend by marker (`pack.toml` = packwiz, `riven.json` = Riven).

Read-only until the user approves fixes.

1. Run in parallel where possible:
   - `tools/local/mcdev.sh riven-check` (dependencies, version ranges, incompatibilities, duplicates, wrong loaders, unreadable jars);
   - `tools/local/mcdev.sh check` (fresh client and server installs match the pack manifest; hashes and sides);
   - the `pack-auditor` agent, for overlaps, wrong sides, risky configs, pinned and stale mods, and files that should not ship.
2. `tools/local/mcdev.sh report` and give the user the path of the HTML report.
3. Summarise findings by severity:
   - **broken**: install or check failures, missing dependencies, wrong loader;
   - **risky**: known conflicts, client-only mods marked `both`, duplicates, mods abandoned on this version;
   - **cleanup**: overlaps, unused configs, outdated mods with safe updates.
   Give the evidence (file, command output) for each.
4. Ask which to fix. For each accepted finding create a beads issue (`bd create --type=bug|task --priority=...`) with the evidence and the proposed change. Fix only what the user picks; use the native tool (`packwiz` skill for packwiz, `riven` commands for Riven) and re-run `riven-check`/`update-test` after.
