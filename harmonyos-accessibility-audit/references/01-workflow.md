# 01 · End-to-End Workflow and Phase Gates

This file expands `SKILL.md`, describing each phase's inputs, actions, outputs, and **gates that must not be skipped**.

## State Machine Overview

```
[Phase 0 Profile / mode decision]
      │  (profile)
      ▼
[Phase 1 Static scan / contracts] ─────┐
      │  (scan)                        │ Did the user give a business path? ── No ─▶ [Phase 3 Fixes]
      │  Yes (hybrid mode)             │                                              │
      ▼                                │                                              ▼
[Phase 2 Capture: baseline→author path→replay→dual trees]                              [Phase 4 Verification]
      │  (capture + analyze)           │                                              ├─ static: verify (rescan)
      ▼                                │                                              └─ hybrid: verify --path (replay)
[Phase 3 Consolidate & fix] ◀──────────┘                                              │
      │  (fix / fix --apply)                                                           ▼
      └───────────────────────────────────────────────────────────────▶ [Phase 5 Report + human confirmation]
                                                                          (report)
```

## Phase 0 · Profile and Mode Decision

**Inputs**: project path, user description, optional `.a11y-audit.json`.

**Action**: run `profile`. It detects:
- Language: counts of `.ets` / `.cj` files (excluding build/oh_modules etc.) → `arkts` / `cangjie` / `mixed` / `unknown`.
- `bundleName`, `versionName/Code` (`AppScope/app.json5`), modules and main Ability (`module.json5`).
- API version (`compatibleSdkVersion`/`compileSdkVersion`/`targetSdkVersion` `(NN)`) and SDK package metadata.
- SDK / hdc paths (explicit args → config → `local.properties` → env vars → common install paths).
- Toolchains (`hvigorw`, `cjpm`, `cjc` and versions) and devices (`hdc list targets`, probe only, no device changes).
- ArkTS accessibility capability: scans SDK `ets/component/*.d.ts` method declarations and `@since`, compares with project API; Cangjie uses the documented minimum API 19.

**Mode gate (critical)**:

| User input | Mode | Reason |
|---|---|---|
| Explicit in-app business path (tap X → page Y → tap Z) | `hybrid` | Real replay and dual-tree capture are possible |
| No in-app business path | `static` | Do not assume a test path out of thin air |
| Path given but no device/hdc | Try hybrid → on failure fall back to static and state why | Never fabricate dynamic results |
| Path given but baseline capture fails (app not started/target missing) | Stop and fix path/environment; never treat as success | Dynamic evidence is missing |

**Confirm with the user**: language, API/compatible versions, SDK/hdc paths, mode and reason. If detection conflicts with the user's description, trust the filesystem/config and explain.

## Phase 1 · Static Scan and Contract Modeling

**Run**: `scan --project $PROJ [--path business_path.json] [--contracts overrides.json]`

**Internal pipeline**:
1. `parser.py` scans each `.ets` / `.cj` `build()` and `@Builder` region into component trees, modifier chains and exact spans.
2. `semantic_ir.py` normalizes into language-neutral Semantic IR: roles, name origin, accessibility attributes, actions/state mutations, style, resource resolution, ancestor hidden/group state.
3. `contracts.py` derives semantic contracts (`status: inferred`) for interactive controls/images/inputs, merges project overrides (`.a11y-audit/contracts.json`) into `confirmed`/`waived`, and links `trigger_path` from the business path.
4. `rules.py` runs 27 static rules; confirmed contract `name.expect.value` becomes the suggested label (`label_source=contract:C-xxxx`).
5. Saves `static/ir.json`, `static/contracts.json`, `static/current_findings.json`; first scan also stores `static/baseline_findings.json` and `static/baseline_ir.json`. It also computes `static/contract_conformance.json` and `static/navigation_graph.json`.

**Gates / human actions**:
- Review evidence for critical/high findings at least once to rule out obvious parser errors.
- Business semantics in contracts (what a button reads, two state labels, decorative images) must not be marked `confirmed` by default; keep `inferred` or ask the user.
- Waive false positives with config `waivers` and reasons; do not edit findings files.
- When the user provides a business path, pass `--path` to `scan`; if the path file is authored after capture, rerun `scan --path` after capture to update contract trigger paths (does not alter baselines).

## Phase 2 · Hybrid-Mode Capture

### 2.1 Baseline (when there is no path file yet)
`capture` without `--path`: launches the app → waits 2s → captures `step_000_baseline` component + accessibility trees → exports `dynamic/interactive_targets.md/.json` (current-screen interactive targets). Status is `baseline_ok`; **this is not a completed hybrid audit**.

### 2.2 Author the Business Path
Using the user's natural language + `interactive_targets.md` + source, write `business_path.json`:
- Each step corresponds to one user action; `note` preserves the user's wording;
- `target` text/key must come from the real component tree; duplicates use `key`/`index`/coordinates;
- Set `wait_after` after navigation/loading (1.5–3s);
- Give each step a `page` (human-readable page name) for the human checklist.
- Put the path file under `$PROJ` (e.g. `a11y_audit_output/dynamic/`), because `verify` defaults to `dynamic/business_path.json`.

### 2.3 Replay and Capture
`capture --path business_path.json`:
- Each step locates the target center in the latest component tree → `hdc shell uitest uiInput ...` → wait → capture dual trees into `step_NNN_<label>/`.
- Capture commands: component tree `uitest dumpLayout -p`; accessibility tree `uitest dumpLayout -i -p` (window-level raw tree).
- `dynamic/manifest.json` records device, density, screen reader state, actual commands per step, success/failure, page_paths, app_foreground.
- Failure aborts immediately (no later steps executed).

### 2.4 Dynamic Analysis
`analyze` reads `dynamic/manifest.json` and each snapshot's trees, outputs runtime findings `dynamic/dynamic_findings.json`, stores the baseline `dynamic/baseline_dynamic.json` on first run, and merges `findings.json`.
- Analysis **re-derives** screen reader state from the accessibility tree (floating navigation window), never trusting a stale manifest field.
- Dynamic findings try to map to static IR nodes (`related_static_node_id`, `file`, `line`); when mapping is ambiguous it stays empty and the human checklist says "unmapped; locate manually".

## Phase 3 · Consolidation and Fixes

- `fix` **always rescans static first**, so repeated `--apply` runs never patch stale spans.
- Plan levels: `safe` / `review` / `manual` (see `SKILL.md` hard rule 3).
- Conflict strategy: the same modifier on a node belongs to the first fix (higher severity, more confident label source); `group_and_label` and `add_label` on the same node keep non-conflicting modifiers and merge insertions (e.g. add `accessibilityGroup(true)` and `accessibilityText(...)` together).
- Apply: backs up per file under `fixes/backups/<timestamp>/`, sanity-checks brackets/quotes after edits; on failure refuses to write and reports.
- `review` items are not applied without confirmation. Confirmation options:
  - The user explicitly says "apply review fixes" → `fix --apply --include-review`;
  - Or after item-by-item confirmation run `--include-review` on selected rules/fingerprints (`--rule`, `--fingerprint`);
  - For partial manual application, apply only the relevant edits from `fixes/fixes.json` and note "partially applied" in the report. Do not edit engine outputs to fake status.
- If results are unsatisfactory, use `rollback [--backup <timestamp>]`: restores from `fixes/backups/`, saves the pre-rollback state under `pre_rollback_*`, records in `fixes/rollbacks.json`. After rollback rerun `scan/fix/verify/report`.

## Phase 4 · Verification

| Mode | Command | Compared against | Pass criteria |
|---|---|---|---|
| static | `verify` | static baseline vs rescan | no new findings; `new_critical_serious_static==0`; build (if run) passes |
| hybrid | `verify --path ...` | static as above + dynamic baseline vs same-path replay `dynamic_after` | dynamic `ok=true` and `new_dynamic==0`; every step succeeded and app_foreground |

- Dynamic replay failure (device disconnected, target gone, capture error) → `verification.dynamic.ok=false`; the report lists "unverified"—this is **not** a pass.
- Build command via `--build-cmd` or config `build_cmd`; runs in the project root, timeout 900s.
- Fingerprint comparison uses `rule_key` (rule + file + component + facet/icon token; dynamic: rule + step + component + page), excluding display names/line numbers, so renames/line shifts stay `remaining`.
- `verify` also emits `semantic_diff.json` (baseline IR vs current IR by identifier/position), showing actual accessibility semantic changes per node—use it to explain "what changed" and catch unintended edits.

## Phase 5 · Report and Human Confirmation

`report` aggregates everything into `report.md`, `report.json`, `report.html`, `report.sarif`, and `human_confirmation.md`. After generating, inspect:
- Whether mode, initial/current counts, applied fixes, verification status match `verification.json`;
- Whether hybrid `app_foreground=false` steps or capture abort errors are stated honestly;
- Whether `human_confirmation.md` trigger paths use real business paths (not just source inference), with correct page/state;
- Whether unverified items are complete (screen reader inactive, not built, dynamic failure, etc.).

## v2 Additions to Phases 1–5

- **Phase 1**: `scan` also outputs `static/baseline_ir.json` (first run), `static/contract_conformance.json`, and `static/navigation_graph.json`; the summary prints contract conformance, graph stats, inline waivers, disabled rule skips. Treat the navigation graph as heuristic: `unreachable_registered_pages` only means no static entry jump was found—confirm dynamic/external entries manually.
- **Phase 3**: use `explain <rule|fingerprint>` before deciding; selectively apply `review` by `--rule`/`--fingerprint`; if unexpected changes appear (compare `fixes/backups/<ts>/*.diff`), use `rollback [--backup ...]` and rerun `scan → fix → verify → report`. Inline waivers (`// a11y-ignore-next-line RULE: reason`) are only for manually confirmed false positives/business decisions; never blanket-add `*`.
- **Phase 4**: `verify` adds `semantic_diff.json`; the report lists per-node accessibility semantic changes and refreshes contract conformance. Check for unintended semantic changes (e.g. grouping/role changed accidentally), not just rule counts.
- **Phase 5**: `report` also produces `report.html` and `report.sarif`. When reporting to users, include weighted remediation score / resolution rate / contract conformance, while keeping the "not a compliance certification / unverified items" disclaimer. CI can consume `report.sarif` and `report.json.metrics` directly.

## Artifact Directory Quick Reference

```
$PROJ/a11y_audit_output/
  profile.json
  static/
    ir.json
    baseline_ir.json
    contracts.json
    contract_conformance.json
    navigation_graph.json
    current_findings.json
    baseline_findings.json
    business_path.json          # from scan --path or capture copy
  contracts/
    contracts.overrides.template.json
  dynamic/
    manifest.json
    business_path.json
    interactive_targets.md/.json   # baseline-only mode
    step_000_baseline/{component_tree.json,a11y_tree.json,summary.md,[screenshot]}
    step_001_<label>/...
    dynamic_findings.json
    baseline_dynamic.json
  dynamic_after/               # verify replay outputs (same structure as dynamic)
  fixes/
    fixes.json
    fix_plan.md
    patches/*.patch
    backups/<timestamp>/...
    rollbacks.json
  findings.json
  verification.json
  semantic_diff.json
  report.md
  report.json
  report.html
  report.sarif
  human_confirmation.md
```
