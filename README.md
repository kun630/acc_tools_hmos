# HarmonyOS Accessibility Audit & Remediation Skill (ArkTS + Cangjie)

This repository contains a ready-to-use Claude Code Skill: **`harmonyos-accessibility-audit`**, located at `.claude/skills/harmonyos-accessibility-audit/`.

## What It Does

- **Languages**: ArkTS (`.ets`) and Cangjie (`.cj`); mixed-language projects are detected automatically.
- **Two modes** (chosen automatically based on whether the user provides an in-app business path):
  - **Static mode**: source semantic scan → semantic contracts → 27 static rules → templated fixes → rescan verification + semantic IR diff.
  - **Hybrid mode**: static scan + `hdc`-driven replay of the business path on a device/emulator, capturing the **component tree** (`uitest dumpLayout`) and **accessibility tree** (`uitest dumpLayout -i`) at every step → 11 runtime rules → fixes → **same-path replay** verification.
- **Semantic modeling and contracts**:
  - **Semantic Contract Model (SCM)**: intent + trigger path + obligations (role/name/name_dynamic/state/focusable/focus_structure/touch_target/description/announce), confirmable/overridable by humans; confirmed business copy feeds rules and fix suggestions. Includes a **contract conformance matrix** (met/unmet/undetermined/waived + conformance rate).
  - **Semantic IR**: language-neutral node model (source spans, accessibility attributes, actions/state mutations, styles, resource resolution, `.id()/.key()` identifiers, navigation targets, inline suppressions, confidence); produces a **before/after semantic IR diff**.
- **Rule library (27 static + 11 dynamic)**:
  - Original 21 static rules: missing names, undescribed/undecorated images, input labels, redundant name phrases, stale dynamic names, weak description names, hard-coded localized text, missing roles, custom toggle state, disabled state, hidden levels, grouping/focus structure, touch target size, contrast, font size;
  - 6 new v2 static rules: Label in Name (visible text vs accessible name), duplicate description, nested clickable controls, custom-drawn/embedded components (Canvas/Web etc.) missing virtual nodes, progress/loading controls without state text, fixed height clipping under large fonts;
  - Original 7 dynamic rules: not exposed, empty name, wrong role, duplicate announcement, small hit target, redundant name phrases, reading order;
  - 4 new v2 dynamic rules: overlapping hit areas, ambiguous same-name controls, description-only name, runtime name missing visible text.
- **Fix and safety controls**: `safe` / `review` / `manual` levels; exact source edits, patches, backups and brace/paren sanity checks; **selective apply by rule/fingerprint** (`--rule` / `--fingerprint`) and **rollback** (`rollback`); complete before/after templates for both ArkTS and Cangjie.
- **Governance**: inline waiver comments (`// a11y-ignore-next-line RULE: reason`), `severity_overrides`, `disabled_rules`, `explain` for single-finding diagnosis, **static page navigation graph** (`main_pages.json` + navigation targets, heuristic unreachable/unregistered analysis).
- **Deliverables**:
  - `report.md` / `report.json`: full report and machine-readable summary (including quantitative metrics: weighted remediation score, resolution rate, contract conformance, semantic changes);
  - `report.html`: zero-dependency, self-contained, filterable dashboard;
  - `report.sarif`: SARIF 2.1.0 for CI / GitHub Code Scanning;
  - `human_confirmation.md`: manual confirmation checklist organized around real business paths (page/current state → trigger path → issue → expected result → check steps → result checkboxes + regression spot-checks for applied fixes);
  - Evidence chain: IR, baseline IR, contracts, conformance matrix, navigation graph, dual-tree snapshots, manifest, patches, backups, rollback log, `verification.json`, `semantic_diff.json`.

## Directory Layout

```
.claude/skills/harmonyos-accessibility-audit/
├── SKILL.md                       # Skill entry point: phases, gates, hard rules, command cheat sheet
├── references/
│   ├── 01-workflow.md             # End-to-end workflow and gates
│   ├── 02-project-profiling.md    # Language/version/SDK detection and API @since compatibility matrix
│   ├── 03-semantic-contract-model.md
│   ├── 04-semantic-ir.md          # Includes v2 fields: identifiers, navigation targets, inline suppressions
│   ├── 05-rule-catalog.md         # Detailed detection logic and boundaries for 27 static + 11 dynamic rules
│   ├── 06-fix-patterns-arkts.md   # ArkTS fix templates (v2 templates appended)
│   ├── 07-fix-patterns-cangjie.md # Cangjie fix templates (v2 templates appended)
│   ├── 08-dynamic-hdc-capture.md  # Business path, hdc commands, dual trees, screen reader detection
│   ├── 09-verification.md         # Verification semantics + semantic diff + metrics
│   ├── 10-report-and-human-confirmation.md
│   ├── 11-troubleshooting.md
│   ├── 12-config-and-examples.md  # Config/contract/path examples + v2 config extensions
│   └── 13-advanced-features.md    # Semantic diff, conformance, navigation graph, selective fix/rollback, HTML/SARIF, explain
├── scripts/
│   ├── a11y_audit.py              # CLI entry point (zero third-party deps, Python 3.8+)
│   └── a11y_engine/               # profile/parser/IR/contracts/rules/dynamic/fixes/pipeline/report/graph/diff/exports
├── assets/                        # Example config, business path, contract override JSON
└── tests/                         # 12 automated tests + ArkTS/Cangjie/advanced sample projects
```

## Quick Start

```bash
SK=.claude/skills/harmonyos-accessibility-audit
PROJ=/path/to/YourHarmonyApp

# 0. Project profile: language, API/compatible versions, SDK/hdc paths, capabilities (version-aware @since)
python3 $SK/scripts/a11y_audit.py profile --project $PROJ

# 1. Static scan (27 rules + contracts + conformance + navigation graph + baseline IR)
python3 $SK/scripts/a11y_audit.py scan --project $PROJ

# 2. Hybrid mode only: capture the baseline to see interactive targets, author business_path.json, then replay and capture dual trees
python3 $SK/scripts/a11y_audit.py capture --project $PROJ --hap <app.hap>
python3 $SK/scripts/a11y_audit.py capture --project $PROJ --path $PROJ/a11y_audit_output/dynamic/business_path.json
python3 $SK/scripts/a11y_audit.py analyze --project $PROJ

# 3. Diagnose and fix
python3 $SK/scripts/a11y_audit.py explain A11Y-NAME-009 --project $PROJ   # evidence/IR/fix params/exact edits for one finding
python3 $SK/scripts/a11y_audit.py fix --project $PROJ                     # generate plan/patches
python3 $SK/scripts/a11y_audit.py fix --project $PROJ --apply             # apply safe fixes
# After user confirmation: apply review items globally or selectively by rule/fingerprint
python3 $SK/scripts/a11y_audit.py fix --project $PROJ --apply --include-review --rule A11Y-NAME-009
python3 $SK/scripts/a11y_audit.py rollback --project $PROJ                # roll back the latest backup if needed

# 4. Verification: static rescan + semantic IR diff; hybrid mode replays the same path; optional --build-cmd
python3 $SK/scripts/a11y_audit.py verify --project $PROJ [--path $PROJ/a11y_audit_output/dynamic/business_path.json] [--build-cmd "..."]

# 5. Deliverables: report.md / report.json / report.html / report.sarif / human_confirmation.md
python3 $SK/scripts/a11y_audit.py report --project $PROJ
```

Run the self-tests:

```bash
python3 .claude/skills/harmonyos-accessibility-audit/tests/test_engine.py
```

## Verified Scope

- **All 12 automated tests pass**:
  - ArkTS sample end-to-end flow (scan → contract override → safe fix → verification → report);
  - Cangjie sample (no-paren child blocks, trailing-block `onClick`, `@Builder`, `if/else` dynamic names, review apply + rescan, build-command verification);
  - Advanced sample (v2 static rules, inline waiver, severity override, disabled rule, navigation graph, contract conformance, semantic diff, selective apply, rollback, explain, HTML/SARIF, metrics);
  - Synthetic dynamic dual trees (original 7 + new 4 runtime rules, screen reader floating-window detection, before/after comparison, screen-reader-inactive notes);
  - Utility tests (tree filtering/flattening/bounds, multiset comparison, stable fingerprint semantics).
- Measured against the local DevEco SDK typings: `accessibilityText/Description/Level/Group/TextHint` are available at API 12; `accessibilityChecked/Selected` `@since 13`; `accessibilityRole` `@since 18`; `accessibilityStateDescription` `@since 23`. The engine therefore falls back to "semantic component (Button/Checkbox/Toggle)" fix strategies for API 12 projects.
- Dynamic capture/replay follows the real `uitest dumpLayout` / `dumpLayout -i` tree formats and device-verified behavior; **real-device capture requires a connected device/emulator** (no device was available in this environment, so the dynamic parts were validated with synthetic dual trees).

## Installing in Another Project

Copy the whole `harmonyos-accessibility-audit/` directory into the target project's `.claude/skills/` or the user's `~/.claude/skills/` and Claude Code will discover it.
