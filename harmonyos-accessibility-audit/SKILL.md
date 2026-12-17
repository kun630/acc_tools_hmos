---
name: harmonyos-accessibility-audit
description: "HarmonyOS accessibility audit and remediation Skill supporting ArkTS (.ets) and Cangjie (.cj) projects. Finds and fixes screen reader / accessibility issues: missing accessible names, missing button roles, stale dynamic labels, Label-in-Name mismatches, nested clickable controls, custom-drawn/Canvas/Web components without virtual nodes, progress/loading controls without state text, accessibilityLevel over-hiding, incorrect grouping/focus structure, small or overlapping touch targets, ambiguous same-name controls, low contrast, small fonts, large-font clipping, hard-coded localized text, and more. Chooses static mode automatically (source semantic scan + semantic contracts + fixes + rescan verification + semantic IR diff) or hybrid mode (static scan + hdc-driven replay of an in-app business path on a device/emulator with component-tree and accessibility-tree capture + runtime analysis + fixes + same-path replay verification) based on whether the user provides a business path. Delivers report.md / report.html / report.sarif / human_confirmation.md, and supports selective fix by rule, rollback, a contract conformance matrix, a page navigation graph, and the explain command. Use when the user asks for a HarmonyOS accessibility audit, accessibility walkthrough, screen reader adaptation, accessibility fixes, or whether buttons/images/inputs/grouping are annotated correctly."
---

# HarmonyOS Accessibility Audit & Remediation Skill (ArkTS + Cangjie)

## Purpose

Run an **evidence-driven accessibility audit, templated remediation, and before/after verification** on HarmonyOS projects, and deliver:

1. `report.md` / `report.json` / `report.html` / `report.sarif` — full audit and remediation report (plus a filterable dashboard and CI-ready SARIF);
2. `human_confirmation.md` — **manual confirmation checklist** for testers (organized by real business page/trigger path: page & current state → trigger path → possible issue → expected result → check steps → result checkboxes).

Every conclusion must come from the IR / contracts / dual-tree evidence produced by this Skill's engine; **never fabricate business copy, device capture results, or screen reader behavior**.

---

## Hard Rules (Must Follow)

1. **Mode is decided by the business path, never guessed**:
   - The user **provided an in-app business execution path** (e.g. "launch, tap Settings, then tap Play") → **hybrid mode** (static scan + dynamic capture).
   - The user **did not provide** such a path → **static mode** (static scan, fixes, rescan verification only). Do not push for a path just to enable hybrid mode; note in the report that providing a business path upgrades to hybrid mode.
   - Hybrid mode requires `hdc`, an available device/emulator, and a runnable app package. If any is missing: **honestly fall back to static mode** and record why the dynamic part was not executed. Never fabricate dynamic results.
2. **Never invent business semantics**: business labels, on/off state labels, and whether an image is decorative are business decisions. Prefer: contract `expect.value` → `.a11y-audit.json` `labels` / `label_pairs` / `explicit_labels` → high-confidence icon heuristics (`review` suggestions only). If none exist, keep the item `manual` and list it for human confirmation; never write TODO/placeholder words into source.
3. **Fix safety levels**:
   - `safe`: mechanical, semantics-preserving, auto-applied by `fix --apply` (e.g. interactive control `accessibilityLevel('no')` → `yes`, adding `accessibilityText` from config/contract).
   - `review`: changes roles/grouping/visuals/layout or relies on heuristics; exact patches are generated but only applied when the user confirms or explicitly requests `fix --apply --include-review`.
   - `manual`: needs business refactoring or copy; never auto-edited, must appear in the report and human confirmation checklist.
   - Every apply backs up files to `a11y_audit_output/fixes/backups/<timestamp>/`; do not bypass the CLI to make large manual edits.
4. **Never change device accessibility settings automatically**: screen reader state is detected and recorded only. Per device-verified behavior, the screen reader counts as actually enabled only when the floating navigation window `com.huawei.hms.floatingnavigation` appears in the `dumpLayout -i` accessibility tree; a `screenreader` process in `ps` does not count.
5. **Never treat static/base semantic trees as spoken-output verification**: the `focused` field of `dumpLayout -i` reflects only the window/input focus chain, **not screen reader accessibility focus**. Spoken content, focus movement and gesture activation must go into the manual confirmation checklist for a human with the screen reader manually enabled.
6. **Verification is part of completion**: run `verify` after fixes. In hybrid mode `verify` must replay the **same business path** and recapture both trees. If dynamic verification fails or did not capture the app window, never write "passed"; list it as unverified.
7. **Build check after code changes**: if the project has a usable build/lint command, run it in `verify` via `--build-cmd` or config `build_cmd`; if it cannot run, explicitly state "compile check not executed".
8. **Be honest about low confidence and parser boundaries**: the parser is a tolerant lightweight structural scanner (not a compiler front end). Conditional rendering, cross-component wrappers, third-party internals, and theme/resource colors may be missed or low-confidence; supplement per `references/05-rule-catalog.md` and human confirmation rather than claiming absolute conclusions.

---

## Tooling and Directory

The Skill ships a **zero-third-party-dependency, Python 3.8+ standard-library** engine:

```
<skill_dir>/
  SKILL.md
  scripts/a11y_audit.py            # single CLI entry point
  scripts/a11y_engine/             # engine modules (parser/IR/contracts/rules/dynamic/fixes/pipeline/report/graph/diff/exports)
  references/                      # contract model, IR, rule catalog, ArkTS/Cangjie fix templates, dynamic capture, verification, troubleshooting
  assets/                          # example config, business path, contract override
  tests/                           # automated tests and ArkTS/Cangjie/advanced sample projects
```

Below, `$SKILL` is this Skill's directory and `$PROJ` is the target HarmonyOS project root (contains `AppScope/`, `build-profile.json5`). The default output directory is `$PROJ/a11y_audit_output` (override with `--out`).

**Read the relevant reference before acting**:
- Project profile / version compatibility: `references/02-project-profiling.md`
- Semantic Contract Model: `references/03-semantic-contract-model.md`
- Semantic IR: `references/04-semantic-ir.md`
- Rule catalog and detection details: `references/05-rule-catalog.md`
- ArkTS fix templates: `references/06-fix-patterns-arkts.md`
- Cangjie fix templates: `references/07-fix-patterns-cangjie.md`
- Hybrid mode / hdc / business path format: `references/08-dynamic-hdc-capture.md`
- Verification semantics: `references/09-verification.md`
- Report and human confirmation: `references/10-report-and-human-confirmation.md`
- Config / examples: `references/12-config-and-examples.md`
- Troubleshooting: `references/11-troubleshooting.md`
- End-to-end workflow and gates: `references/01-workflow.md`
- **Advanced features** (semantic diff, contract conformance, navigation graph, selective fix/rollback, inline waivers, HTML/SARIF, explain, metrics): `references/13-advanced-features.md`

---

## Phase 0: Gather Inputs and Decide the Mode

Extract from the user request (auto-detect first; do not repeatedly ask for what can be detected):

| Input | Handling |
|---|---|
| Project path `$PROJ` | Use what the user gave; otherwise current directory, searching upward for `AppScope/` / `build-profile.json5` |
| Language | `profile` auto-detects `arkts` / `cangjie` / `mixed`; if it conflicts with the user's description, trust project files and explain |
| Compatible/compile API version | Read from `build-profile.json5` (`compatibleSdkVersion`/`compileSdkVersion`/`targetSdkVersion`) and SDK metadata |
| HarmonyOS SDK / hdc path | Auto-detect; only ask if detection fails and the user knows the path, or let them set `sdk_path`/`hdc_path` in `.a11y-audit.json` |
| Mode | In-app business path provided → `hybrid`; otherwise `static` (hard rule 1) |
| Business path | Required for hybrid; capture the baseline first and read `dynamic/interactive_targets.md` before authoring the path JSON |
| Business copy / state pairs | If the user's words/config give button labels, on/off copy, or which images are decorative, write them into config or contract overrides; never guess |

Run:

```bash
python3 "$SKILL/scripts/a11y_audit.py" profile --project "$PROJ"
```

Read the output — **language, API/compatible versions, SDK path, hdc path, devices, capability probe** — and confirm them with the user (and in the report). If the SDK is not found but static scanning is possible, continue statically and note that fix templates rely on documented API assumptions that need SDK verification; hybrid mode requires hdc.

---

## Phase 1: Static Scan and Semantic Modeling

```bash
python3 "$SKILL/scripts/a11y_audit.py" scan --project "$PROJ" \
  [--path "$PROJ/.../business_path.json"] [--contracts "$PROJ/.a11y-audit/contracts.json"]
```

Outputs (default `$PROJ/a11y_audit_output/`):
- `static/ir.json` — Semantic IR (language-neutral semantic nodes + source spans + identifiers/navigation targets/inline suppressions + confidence); the first scan also stores `static/baseline_ir.json` for the semantic diff
- `static/contracts.json`, `contracts/contracts.overrides.template.json` — Semantic Contract Model
- `static/contract_conformance.json` — contract conformance matrix (met/unmet/undetermined/waived + conformance rate)
- `static/navigation_graph.json` — static page navigation graph (main_pages + navigation targets, unreachable pages, unregistered targets; heuristic)
- `static/current_findings.json`, `static/baseline_findings.json` — static rule findings and baseline
- `findings.json` — combined view

The scan summary prints severity distribution, contract conformance, navigation graph stats, inline waiver count, and disabled rules with skipped-hit counts.

**After scanning, you must (not just run scripts)**:
1. Read the CLI summary and key findings' `snippet`, `evidence`, `path`; confirm the parser did not obviously miss things (conditional rendering, `@Builder`, custom components). For low-confidence items or clear false positives, use `.a11y-audit.json` `waivers` (with reasons) or contract overrides — do not delete rule results to beautify the report.
2. Review `static/contracts.json`: at minimum confirm `intent`, `status`, and `obligations` for every critical/serious interactive control contract. If the user supplied business copy/behavior, write `.a11y-audit/contracts.json` (examples in `assets/contracts.override.example.json` and `references/03-semantic-contract-model.md`) and rescan so rules and fix suggestions use confirmed expected names.
3. Do not guess uncertain business semantics (is an icon "Back" or "Close"? does toggle true mean "On" or "Paused"?); keep them `inferred` and leave them for human confirmation.
4. If the user gave a business path and you are in hybrid mode: use `scan --path` to link contracts to trigger paths (you may rerun `scan --path` after capture).
5. If you are in static mode but the user actually provided a business path / the app is runnable: switch to hybrid per hard rule 1; do not stop at static.

---

## Phase 2 (Hybrid Mode Only): Build/Install → Baseline → Replay Business Path → Capture Dual Trees

### 2.1 Compile the user's natural-language business path into `business_path.json`

If no path file exists yet, capture the baseline only (no `--path`):

```bash
python3 "$SKILL/scripts/a11y_audit.py" capture --project "$PROJ" [--device <SN>] [--hap <hap path>]
```

It launches the app, captures the initial dual trees, and exports:
- `a11y_audit_output/dynamic/interactive_targets.md` / `.json` — interactive targets on the current page (text/key/type/center);
- `dynamic/manifest.json`, `dynamic/step_000_baseline/{component_tree,a11y_tree}.json`, `summary.md`.

Using those + the user's path + source, write `business_path.json` (full fields in `references/08-dynamic-hdc-capture.md` and `assets/business_path.example.json`):
- Each step: `action` (`click`/`double_click`/`long_click`/`input`/`swipe`/`fling`/`back`/`home`/`wait`/`snapshot`), `target` (prefer `key`/`accessibilityId` > `text` > `hint` > `type+index` > `x/y`), `note` (matching the user's own step), `page` (page name for human confirmation and page checks), `expect` (optional expected change), `label` (snapshot folder label), `wait_after` (seconds).
- Target text must come from real component-tree text; never invent it. After each click/navigation a dual-tree capture happens automatically; no extra `snapshot` step is needed unless you want an extra capture in the same state.
- Self-check after authoring: the first step must be findable in the baseline `interactive_targets.md`; page transitions need enough `wait_after` (e.g. 2s).

### 2.2 Execute Path Capture

```bash
python3 "$SKILL/scripts/a11y_audit.py" capture --project "$PROJ" \
  --path "$PROJ/a11y_audit_output/dynamic/business_path.json" \
  [--device <SN>] [--hap <hap>] [--no-launch] [--screenshots] [--wait 2.0]
```

- Device connection: `hdc list targets` must be non-empty; emulators `127.0.0.1:<port>` need `hdc tconn`. `--hap` runs `hdc install -r` first. Bundle/ability come from `AppScope/app.json5` and `module.json5`; configure `bundle`/`ability` in `.a11y-audit.json` if that fails.
- The script executes `uitest uiInput` step by step and after each step captures:
  - `component_tree.json`: `hdc shell uitest dumpLayout -p ...` (merged, filtered visible component tree)
  - `a11y_tree.json`: `hdc shell uitest dumpLayout -i -p ...` (window-level raw node tree with accessibility semantics)
  - `summary.md`, optional screenshots; `manifest.json` records actual hdc commands, success/failure, page paths, screen reader state, screen density.
- **Gates**:
  - If `capture` fails (target not found, capture failure, app exited, etc.): fix targets/waits in `business_path.json` or resolve device issues and rerun. Do not skip a failed step and analyze later states.
  - If a step in `manifest.json` has `app_foreground=false` or captured the launcher/lock screen: the app was not in the foreground or bundle/ability is wrong; resolve it (reinstall, explicit launch, verify bundleName) and rerun.
  - If `status=baseline_ok`: no path was passed, so only the baseline was captured; do not treat it as a completed hybrid audit.

### 2.3 Analyze Runtime Dual Trees

```bash
python3 "$SKILL/scripts/a11y_audit.py" analyze --project "$PROJ"
```

Outputs `dynamic/dynamic_findings.json` (first run also stores `dynamic/baseline_dynamic.json`) and merges `findings.json`. Dynamic rules are in `references/05-rule-catalog.md` part 2; key ones:
- Clickable in component tree but not exposed in accessibility tree (`A11Y-DYN-EXPOSE-001`)
- Runtime clickable node with empty name (`A11Y-DYN-NAME-001`)
- Runtime clickable node still typed Image/Text/Container (`A11Y-DYN-ROLE-001`)
- Duplicate announcement in overlapping/contained areas (`A11Y-DYN-DUP-001`)
- Runtime clickable target < 48vp (`A11Y-DYN-SIZE-001`, converted by density; lower confidence if density unknown)
- Name contains type words/instructions (`A11Y-DYN-NAME-002`), traversal order clearly mismatched with visual order (`A11Y-DYN-ORDER-001`), overlapping hit areas (`A11Y-DYN-OVERLAP-001`), ambiguous same-name controls (`A11Y-DYN-AMBIGUOUS-001`), description-only name (`A11Y-DYN-NAME-003`), runtime name missing visible text (`A11Y-DYN-NAME-004`).

**Screen reader state**: `analyze` re-derives whether the screen reader is active from the accessibility tree and writes it to `notes`. Without the floating navigation window, dynamic findings remain valid (base semantic tree), but "spoken behavior" must be verified manually with the screen reader enabled. `focused` does not represent accessibility focus; do not use it to judge focus order.

---

## Phase 3: Consolidation and Fixes

1. Combine static + dynamic findings: static rules locate source and templates; dynamic rules add real-device evidence; dynamic evidence for the same node is attached to the static finding as `dynamic_evidence`.
2. Generate the fix plan (`fix` always rescans first so line numbers/spans match current source):

```bash
# Generate plan and patches (no source changes)
python3 "$SKILL/scripts/a11y_audit.py" fix --project "$PROJ"

# Apply safe fixes (mechanical, low risk; required)
python3 "$SKILL/scripts/a11y_audit.py" fix --project "$PROJ" --apply

# Only after user confirmation: apply review-level exact edits
python3 "$SKILL/scripts/a11y_audit.py" fix --project "$PROJ" --apply --include-review

# Selective apply by rule/fingerprint (repeatable), with review gate as above
python3 "$SKILL/scripts/a11y_audit.py" fix --project "$PROJ" --apply --include-review --rule A11Y-NAME-009
```

- Read `fixes/fix_plan.md`, `fixes/fixes.json`, and `fixes/patches/*.patch`; use `explain <rule id|fingerprint|substring>` to inspect one finding's evidence, IR node, fix params and exact edits.
- Apply `safe` first. Review `review` items patch by patch (`strategy`, `label`, `new_hex`, `true_label/false_label`, etc.); confirm with `AskUserQuestion` or in conversation before applying; report backup and diff paths afterward.
- If the applied result is unsatisfactory, `rollback [--backup <timestamp>]` restores from `fixes/backups/` (current state saved under `pre_rollback_*`, logged in `fixes/rollbacks.json`); after rollback rerun `scan/fix/verify/report`.
- `manual` items (missing business label with no config, group/interactive conflicts needing restructuring, etc.) must not be auto-edited; list them in the report and human confirmation checklist. If the user supplies copy now, write it into `.a11y-audit.json` (`labels`/`label_pairs`/`explicit_labels`) or contract overrides, then rerun `scan` + `fix`.
- Never modify unrelated code or formatting. The fix engine sanity-checks braces/quotes before writing; if sanity fails it refuses and reports.
- Fix templates and code examples must follow `references/06-fix-patterns-arkts.md` / `references/07-fix-patterns-cangjie.md`, especially the high-risk refactors: **missing role**, **custom switch state**, **composite card grouping**.
- Inline waivers: `// a11y-ignore-next-line A11Y-NAME-002: reason`; config supports `severity_overrides` and `disabled_rules` (explain policy-level disabling in the reply/report; prefer per-item waivers).

---

## Phase 4: Verification

```bash
# Static project
python3 "$SKILL/scripts/a11y_audit.py" verify --project "$PROJ" [--build-cmd "<build or check command>"]

# Hybrid mode: replay the same business path and recapture both trees (defaults to dynamic/business_path.json)
python3 "$SKILL/scripts/a11y_audit.py" verify --project "$PROJ" \
  --path "$PROJ/a11y_audit_output/dynamic/business_path.json" [--build-cmd "..."] [--screenshots]
```

- Static verification: rescan and compare against the baseline by stable `rule_key` multiset, outputting resolved/remaining/new; renames and line shifts are not misreported as "resolved + new". It also writes `semantic_diff.json`: matching baseline and current IR nodes by identifiers/position and recording actual accessibility-semantic field changes (name/level/group/role/dimensions/color/navigation, etc.) — explain to the user "what semantics changed" and check for unintended changes.
- Dynamic verification: replay the same path → capture into `dynamic_after/` → compare against the dynamic baseline. Dynamic failures (device, path, capture) are recorded as errors in `verification.json` and **must not be rewritten as passed**.
- Build check: strongly recommended when a command is available (project build, `hvigorw assembleHap`, or at least a syntax/lint check). Non-zero exit must be written into the report and stated in the final reply.
- `--strict` for CI: exits non-zero on new critical/serious static findings, build failure, dynamic verification failure, or new dynamic findings.
- If critical/serious or new items remain: inspect whether patches introduced new issues (use `fixes/backups/<ts>/*.diff` or backup files to revert), fix and repeat Phase 3–4; do not silently ignore.

Pass criteria (must be distinguished in the report):
- Static: `new_static == 0` and `new_critical_serious_static == 0`; `remaining` items shown honestly (including manual items).
- Dynamic (hybrid): `dynamic.ok == true` and `new_dynamic == 0`; every replay step succeeded and `app_foreground == true`.
- Build (if executed): `build.ok == true`.

---

## Phase 5: Generate Deliverables and Report Back

```bash
python3 "$SKILL/scripts/a11y_audit.py" report --project "$PROJ"
```

Generates:
- `report.md` — executive summary (including quantitative metrics: weighted remediation score, resolution rate, contract conformance, semantic changes), method and limitations, project profile/version compatibility, page navigation graph, semantic contract summary and conformance matrix, static findings (evidence/rationale/fix), dynamic capture and findings, fix log (including rollback history), verification results (including semantic IR diff), unverified items, rule appendix;
- `human_confirmation.md` — **final manual confirmation checklist**: grouped by page/scenario, each item has `Page/current state`, `Trigger path`, `Issue`, `Expected result`, `Check steps`, `Evidence`, `Verification result checkboxes`; plus regression spot-checks for auto-applied fixes and a semantic contract confirmation table;
- `report.json` — machine-readable summary (mode, initial/current counts, applied fixes, human items, verification summary, metrics, contract_conformance, navigation_graph, semantic_diff, artifact index);
- `report.html` — self-contained filterable dashboard (metric cards, findings table filtered by severity/source/text, contract conformance pills, navigation graph, semantic changes, human item summary);
- `report.sarif` — SARIF 2.1.0 for CI / GitHub Code Scanning (38 rule definitions, stable rule_key partialFingerprints);
- all evidence under `a11y_audit_output/` (IR, contracts, dual trees, manifest, patches, backups, verification).

**The final reply must include (concise but verifiable)**:
1. Project profile conclusion: language, compatible/API version, SDK/hdc paths (and impact if missing), mode rationale;
2. Audit counts: initial static/dynamic counts and severity distribution, auto-applied fixes, remaining critical/serious items;
3. Verification results: static resolved/remaining/new, whether dynamic completed and its results, whether build ran/passed;
4. Unverified items and human confirmation entry: point explicitly to `report.md` and `human_confirmation.md`, and summarize the top 3–5 priority manual items (page + trigger path + expected result);
5. If hybrid mode degraded due to environment failure: state which step failed and that conclusions cover only static/captured data.

Do not claim "runtime spoken-output verification is complete" unless a human actually enabled the screen reader on a device and completed the manual walkthrough; automated dynamic capture only proves semantic-tree evidence.

---

## Command Cheat Sheet

| Purpose | Command |
|---|---|
| Project profile | `python3 $SKILL/scripts/a11y_audit.py profile --project $PROJ` |
| Static scan | `... scan --project $PROJ [--path business_path.json]` |
| Baseline + interactive targets only | `... capture --project $PROJ [--device SN] [--hap app.hap]` |
| Capture dual trees along a business path | `... capture --project $PROJ --path business_path.json` |
| Dynamic analysis | `... analyze --project $PROJ` |
| Generate fix plan | `... fix --project $PROJ` |
| Apply safe fixes | `... fix --project $PROJ --apply` |
| Apply review fixes (after confirmation) | `... fix --project $PROJ --apply --include-review` |
| Selective apply by rule/fingerprint | `... fix --project $PROJ --apply [--include-review] --rule A11Y-NAME-009 [--fingerprint <fp>]` |
| Explain a finding | `... explain A11Y-NAME-009 --project $PROJ` (or fingerprint/substring) |
| Roll back fix backup | `... rollback --project $PROJ [--backup <timestamp or path>]` |
| Verify (static/hybrid) | `... verify --project $PROJ [--path business_path.json] [--build-cmd "..."] [--strict]` |
| Generate report/human checklist/HTML/SARIF | `... report --project $PROJ` |
| Run self-tests | `python3 $SKILL/tests/test_engine.py` (12 tests) |

## Configuration Entry (project root `.a11y-audit.json`, optional)

```json
{
  "sdk_path": "/path/to/sdk",
  "hdc_path": "/path/to/hdc",
  "device": "<SN or 127.0.0.1:5555>",
  "bundle": "com.example.app",
  "ability": "EntryAbility",
  "density": 3.0,
  "min_touch_target_vp": 48,
  "labels": {"play": "Play", "pause": "Pause"},
  "label_pairs": {"isPlaying": {"true": "Pause", "false": "Play"}},
  "explicit_labels": {"entry/src/main/ets/pages/Index.ets:93": "Agree to Terms"},
  "waivers": [{"rule": "A11Y-NAME-008", "file": "Index.ets", "line": 12, "reason": "Copy is delivered localized by the server; manually confirmed"}],
  "severity_overrides": {"A11Y-NAME-009": "serious"},
  "disabled_rules": [],
  "contracts_path": ".a11y-audit/contracts.json",
  "build_cmd": "hvigorw assembleHap --mode module -p product=default --no-daemon"
}
```

Inline source waivers: `// a11y-ignore-next-line A11Y-NAME-002: decorative image manually confirmed` (see `references/13-advanced-features.md`). Field semantics, examples, and troubleshooting are in `references/12-config-and-examples.md` and `references/11-troubleshooting.md`.
