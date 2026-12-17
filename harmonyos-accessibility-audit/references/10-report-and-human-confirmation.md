# 10 · Deliverables: Report and Human Confirmation Checklist

Implementation: `scripts/a11y_engine/report.py` (+ `exports.py`); command: `report`; outputs: `report.md`, `report.json`, `report.html`, `report.sarif`, `human_confirmation.md` (all under `a11y_audit_output/`).

## 1. `report.md` Structure

| Section | Content | Data source |
|---|---|---|
| Header | Project, bundle, language/compatible versions, SDK/hdc, mode and reason, generated time/tool version | `profile.json`, `dynamic/manifest.json` |
| 1 Executive Summary | Initial/current static & dynamic counts and severity distribution, applied fixes, pending review/manual, verification resolved/remaining/new, build result, priority items, quantitative metrics | baseline/current findings, `fixes.json`, `verification.json` |
| 2 Method and Scope | Contract→IR→rules→templates→verification pipeline, scope and limitations (stated honestly) | fixed text + engine counts |
| 3 Project Profile and Version Compatibility | Language, bundle, versions, API/compatible versions, SDK/hdc, devices, toolchains, capability probe (with `@since`), Cangjie API 19 note, modules; 3.1 page navigation graph and static coverage | `profile.json`, `static/navigation_graph.json` |
| 4 Semantic Contract Summary | Contract totals/status, override applied/unmatched, contract table (first 25: id, page/file, component, intent, obligations, status, trigger path); 4.1 contract conformance matrix and unmet obligations | `static/contracts.json`, `static/contract_conformance.json` |
| 5 Static Scan Findings | Current findings table (severity/rule/location/component-name/issue/contract/fix+safety/verification status), evidence/rationale/snippet/fix direction for critical/high, waived items | `static/current_findings.json`, `verification.json` |
| 6 Dynamic Capture and Runtime Findings | Device/bundle/density/path/status/screen reader state; per-step action, business note, page, snapshot dir, foreground, screen reader, result; runtime findings table; dynamic evidence notes | `dynamic/manifest.json`, `dynamic_findings.json` |
| 7 Fix Log | Plan summary (editable/safe/review/manual/applied), last apply backup dir; applied table; pending review patches table; manual items table (with todos); rollback history; patch dir note | `fixes/fixes.json`, `fixes/rollbacks.json` |
| 8 Verification Results | Static counts and resolved/new details; dynamic counts/manifest/notes or failure reason; build result and output tail; 8.1 semantic IR diff details | `verification.json`, `semantic_diff.json` |
| 9 Unverified Items and Next Steps | No verification / dynamic failure / no build / screen reader inactive / static no runtime check / contrast coverage / parser boundaries; next actions | derived rules |
| 10 Deliverables and Human Confirmation Entry | Index of all artifacts | fixed |
| Appendix A | Static + dynamic rule catalog (id, title, default severity, scope, template) | `rules.py` / `dynamic.py` |
| Appendix B | Key command records | manifest/fixes |

**Mode decision**: `hybrid` when `dynamic/manifest.json` exists and `path_plan.steps` is non-empty; otherwise `static`. Baseline-only capture (no path) is reported as static mode with section 6 explaining hybrid was not executed.

**Verification status**: when `verification.json` exists, current static findings get `_display_status` remaining/new; resolved items are absent from current findings and listed in section 8. Without verification, they show as open.

**Credibility notes**:
- "passed=True" in the summary only means no new critical/serious static findings; it is not acceptance of the manual walkthrough. Remaining critical/serious items (mostly manual/review) are listed as priority items.
- Dynamic verification `ok=false`/not executed and no build are all written into section 9 unverified items.

## 2. `report.json` Machine-Readable Fields

```json
{
  "mode": "hybrid",
  "mode_reason": "...",
  "project_root": "...",
  "bundle_name": "...",
  "language": "arkts | cangjie | mixed",
  "api_version": 12,
  "initial": {"static": 26, "static_by_severity": {}, "dynamic": 14, "dynamic_by_severity": {}},
  "current": {"static": 25, "static_by_severity": {}, "dynamic": 4, "dynamic_by_severity": {}},
  "applied_fixes": 1,
  "pending_review": 5,
  "pending_manual": 20,
  "human_confirmation_items": 14,
  "human_confirmation_regressions": 1,
  "human_items": [
    {"id": "HC-001", "severity": "critical", "page": "Home", "source": "dynamic",
     "trigger_path": ["Launch the app into its initial page", "Tap Play on Home"],
     "issues": ["..."], "expected": ["..."], "rules": ["A11Y-DYN-NAME-001"]}
  ],
  "verification": { "summary of verification.json, or null" },
  "metrics": {"weight_rule": "...", "initial_weight": 0, "remaining_weight": 0,
              "weighted_remediation_score": 0, "note": "...", "initial_total": 0,
              "resolved_total": null, "resolution_rate_percent": null},
  "contract_conformance": { "...": "static/contract_conformance.json summary" },
  "navigation_graph": { "...": "static/navigation_graph.json summary" },
  "semantic_diff": { "...": "semantic_diff.json summary when verified, else null" },
  "artifacts": { "report_md": "report.md", "report_html": "report.html", "report_sarif": "report.sarif", "...": "..." }
}
```

## 3. `human_confirmation.md` Generation (Key)

### 3.1 Which Findings Enter the Checklist

1. If `verification.json` exists:
   - Static: fingerprints from `static.remaining + static.new` located in current static findings (still present/new after fixes);
   - If dynamic verification `ok`: fingerprints from `dynamic.remaining + dynamic.new` located in current dynamic findings;
   - If dynamic verification failed/not run: all active findings in current `dynamic/dynamic_findings.json` (possibly initial capture).
2. Without verification: all active static + dynamic non-waived findings.
3. Skip `status=waived`.

### 3.2 Grouping (one item per control/scenario)

- Static grouped by `(file, node_id, component, name)`: multiple rules on one node (e.g. NAME-001 + ROLE-001 + GROUP-002) merge into one item; priority is the highest; `issues`/`expected` are unioned and deduplicated;
- Dynamic grouped by `(step_id, component, bounds_raw, name)`; static and dynamic are not merged (different evidence and localization), but report section 6 attaches dynamic evidence to the same-node static finding;
- Sorted by severity → page → state; IDs `HC-001...`.

### 3.3 Item Fields

```markdown
### HC-004 [High (serious)] Home — Play

- **Page / current state**: Dynamic capture step step_001_home_playing (page: Home; step_id: step_001_home_playing)
  ← static: "Page Index (source file:line, scope=...)"
- **Trigger path**: Launch the app into its initial page → Tap Play on Home
  ← dynamic uses cumulative business path; static prefers contract trigger_path, else source-inferred path
- **Issue(s) / possible problems**:
  - The control toggles state variable isPlaying on tap, but its accessible name is fixed as "Play"...
- **Expected result**:
  - After the state change the announced name changes too: true → "Pause", false → "Play"...
- **Check steps**:
  1. Confirm the screen reader is manually enabled on the device and follow the trigger path to the page/state above.
  2. Swipe with one finger to move focus to the target control and record the actual announced name, role, state and order.
  3. Double-tap to activate (or perform the corresponding action) and confirm the function matches expectations and state announcements update accordingly.
  4. Judge each item against the Expected result above.
- **Evidence**: Runtime accessibility node Image bounds=... id=...; mapped source file:line
- **Verification result**: `[ ] Pass`  `[ ] Fail`  `[ ] Blocked / cannot verify`   Notes: ________________
```

**Trigger path priority**:
1. Dynamic finding: `trigger_path` (accumulated business path steps including `note`/`page`);
2. Static finding: contract `trigger_path` (available after `scan --path` linked a business path);
3. Fallback: `Launch the app → Open the "<page>" page (<file>) → Move screen reader focus to "<name/component>" (around line N)`.

### 3.4 Expected Results per Rule

`report.py` `_expected_for` gives an acceptance-oriented expectation for each rule, e.g.:
- NAME-001 / DYN-NAME-001: focus announces a specific business label (written out when contract/fix has one) and then control type; not an icon file name or just "button";
- NAME-006: true→`{true_label}`, false→`{false_label}` when configured, otherwise "after toggling, the announced name/state information changes";
- ROLE-001 / DYN-ROLE-001: announced as a button (or appropriate interactive role) with a double-tap hint; double-tap runs original logic;
- LEVEL-001/002: reachable by touch exploration and activatable by double-tap;
- GROUP-002: whole card is a single focus stop, merged copy announced, double-tap triggers card click;
- GROUP-004: each interactive control inside the group can be focused and double-tap activated individually;
- SIZE-001 / DYN-SIZE-001: hit area ≥48x48vp (dynamic includes density conversion evidence);
- CONTRAST-001: contrast at least 4.5:1 (3:1 for large text);
- DYN-EXPOSE-001: a corresponding focusable node exists in the accessibility tree;
- DYN-DUP-001: announced only once per swipe traversal;
- DYN-ORDER-001: focus order matches visual order (top-to-bottom, left-to-right);
- v2 rules: NAME-009/DYN-NAME-004 (name includes visible text), NAME-010 (announced once, no duplicate description), ROLE-002 (no parent/child both clickable), CUSTOM-001 (custom content perceivable via virtual node or description), PROGRESS-001 (loading state/completion announced), FONT-002 (fully visible under large fonts), DYN-OVERLAP-001 (no overlapping hit areas), DYN-AMBIGUOUS-001 (same-name controls distinguishable), DYN-NAME-003 (primary name from accessibilityText/display text).

When a node has multiple rules, expected results are merged; testers judge each line.

### 3.5 Environment Notes and Screen Reader

- Hybrid with any snapshot `screen_reader_active=false` → top note: "Screen reader was not actually active during dynamic capture; expected spoken behavior must be confirmed after manually enabling the screen reader; the tool does not change device settings";
- `screen_reader_active=true` → note that `focused` only represents the window/input focus chain and humans should rely on actual audio/focus;
- Static mode → note that trigger paths are source-inferred, no device run; manual walkthrough recommended; providing a business path upgrades to hybrid mode.

### 3.6 Regression Spot-Checks and Contract Confirmation

- **Regression checks**: every applied fix (`applied=true` in `fixes.json`, up to 40) appears as `R-01...` table rows for device screen reader spot-check of "announcement/role/interaction unchanged and correct".
- **Semantic contract confirmation**: lists still-`inferred` contracts (up to 30: id, page, component, intent, inferred label, trigger path, status) and explains how to copy `contracts/contracts.overrides.template.json` to `.a11y-audit/contracts.json`, fill `expect.value`/`status: confirmed`, and rerun the scan.
- **Verification status notes**: static/dynamic resolved/remaining/new counts, build result or failure reason.

## 4. Manual Use and Overrides

- Do not hand-edit `report.md` / `human_confirmation.md` as final deliverables—they are generated. Change config/contracts/source and rerun commands. If ad-hoc notes are required, save them separately as `appendix_manual.md` and mention them in the final reply.
- All paths in reports are output-relative or project-relative; deliver the whole `a11y_audit_output/` directory (including dual-tree JSON) to keep the evidence chain.
- For a condensed external summary, use `report.json` `human_items` and `verification`, but never drop unverified items and limitations.

## 5. Recommended Final Reply Template

```
Accessibility audit and remediation completed for <bundle> (<language>, API <x>):
- Mode: <static/hybrid> (<reason>); SDK: <path>; device: <sn> (hybrid)
- Initial findings: static X (critical a/high b/medium c/low d); dynamic Y (hybrid)
- Applied fixes: N (safe); pending review patches: M; manual/human decisions: K
- Verification: static resolved R / remaining S / new N; dynamic resolved Rd / remaining Sd / new Nd; build <passed/not run/failed>
- Remaining critical/high (3-5 file:line summaries as needed)
- Unverified items: <screen reader inactive / not built / dynamic incomplete>
Deliverables:
- Report: <out>/report.md (plus report.html, report.sarif)
- Human confirmation checklist: <out>/human_confirmation.md (K items; priority: HC-00x page/trigger path/expected)
- Contracts, IR, dual trees, patches, verification are all under <out>/
```

## 6. v2 Deliverable Extensions

`report` always generates:

| File | Content | Audience |
|---|---|---|
| `report.md` | Full Markdown report; v2 adds metrics (weighted score/resolution rate/contract conformance/semantic changes), section 3.1 navigation graph, 4.1 contract conformance matrix, rollback history in section 7, 8.1 semantic IR diff, artifact list with HTML/SARIF | Engineering/review/archive |
| `report.json` | Adds `metrics`, `contract_conformance`, `navigation_graph`, `semantic_diff`, and artifact entries for HTML/SARIF/conformance/navigation/semantic diff | Tools/CI |
| `report.html` | Self-contained dashboard: 8 metric cards; findings table filterable by severity/source/text (inline JS, no external assets); contract conformance pill matrix; page navigation graph fold; semantic changes fold; human item summary | Non-CLI users/reporting |
| `report.sarif` | SARIF 2.1.0: driver with 38 rules (27 static + 11 dynamic); one result per active finding; level mapped to error/warning/note; stable `rule_key` in `partialFingerprints`; static has physical locations, unmapped dynamic uses logicalLocations + properties | GitHub Code Scanning / CI platforms |
| `human_confirmation.md` | Same structure (page/state/trigger path/issue/expected/steps/result checkboxes); items still cover only findings still present + regression spot-checks for applied fixes | Testers/acceptance |

Details for HTML/SARIF are in `13-advanced-features.md` section 6; HTML does not replace per-item checkboxes and device screen reader walkthrough in `human_confirmation.md`.
