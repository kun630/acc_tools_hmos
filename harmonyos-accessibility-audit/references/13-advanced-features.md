# 13 · Advanced Features: Semantic Diff, Contract Conformance, Navigation Graph, Selective Fix & Rollback, HTML/SARIF, explain

This file covers v2 capabilities. Implementation mapping:
`semantic_diff.py`, `contracts.py:evaluate_conformance`, `navigation_graph.py`, `exports.py`, `fixes.py:rollback_fixes`, `rules.py` (inline waivers / severity overrides / disabled rules), `cli.py` (`fix --rule/--fingerprint`, `rollback`, `explain`).

---

## 1. Semantic IR Diff (`semantic_diff.json`)

### 1.1 What problem it solves
Rule counts from `verify` only tell you which rules disappeared/appeared. When a fix changes a control's name, role, level, grouping or dimensions, you need to know **what accessibility semantics actually changed on each node**—especially to confirm patches did not introduce unintended semantic changes.

### 1.2 How it works
- The first `scan` stores the IR as `static/baseline_ir.json` (later scans do not overwrite it);
- `verify` rescans to get the current IR and calls `diff_ir(baseline_ir, current_ir)`, writing `semantic_diff.json`;
- Node matching:
  1. **Identifier match** first: same `file` + `component` and overlapping `.id()`/`.key()` identifiers (`identifier`);
  2. Remaining nodes are paired by **line order** within the same `file` + `component` (`positional`); inserting/removing modifiers usually does not change component declaration order, so line shifts still align;
- Compared fields (`_view`):
  `name`, `name_origin`, `accessibilityText{raw,value,dynamic}`, `accessibilityDescription`,
  `accessibilityLevel`, `accessibilityGroup`, `accessibilityRole`, `accessibilityChecked`,
  `accessibilitySelected`, `virtual_node`, `role_inferred`, `needs_role_declaration`, `click_like`,
  `modifiers` (set), `width`, `height`, `fontSize`, `fontColor`, `opacity`, `identifiers`, `navigation_targets`.
- Output:
  ```json
  {
    "summary": {"before_nodes": 17, "after_nodes": 17, "matched": 17, "changed": 1,
                "a11y_related_changed": 1, "added": 0, "removed": 0, "files_changed": 1},
    "changed": [
      {"after_node_id": "n_0003", "before_node_id": "n_0003", "file": "...Index.ets", "line": 17,
       "component": "Button", "name_before": "Save", "name_after": "Save", "match": "positional",
       "changes": [{"field": "accessibilityDescription", "before": "'Save'", "after": null},
                   {"field": "modifiers", "before": ["accessibilityDescription","accessibilityText","onClick"], "after": ["accessibilityText","onClick"]}],
       "a11y_fields": ["accessibilityDescription"]}
    ],
    "added": [{"node_id": "...", "file": "...", "line": 9, "component": "Button", "name": "..."}],
    "removed": []
  }
  ```
- Report section 8.1 lists changed nodes (first 25), `verification.json.semantic_diff` stores the summary, and the HTML dashboard shows the same.
- **Boundaries**: replacing a component (e.g. Image → Button) shows up as removed + added rather than changed; `@Builder`/conditional nodes match by position and large reorderings may mismatch—cross-check `files` and backup diffs manually. The diff describes semantic field changes only; whether a change is good or bad is decided by rules/verification.

---

## 2. Semantic Contract Conformance Matrix (`static/contract_conformance.json`)

### 2.1 Purpose
After fixes, are the obligations of each contract (role/name/name_dynamic/state/focusable/focus_structure/touch_target/description/announce) actually satisfied? The conformance matrix reports per-contract, per-obligation status with evidence, so you do not rely solely on rule hit counts.

### 2.2 Status rules
- First, if an active static finding hits that node's `contract_facet` → **`unmet`** (lists `finding_rules`);
- Otherwise derive from the IR:
  | facet | met when | unmet when | other |
  |---|---|---|---|
  | role | no role declaration needed (semantic component or proper role attr) | `needs_role_declaration=true` | — |
  | name | non-empty non-weak name; inputs have accessibilityText/TextHint; `name_or_hidden` named or hidden | conditions not met | optional obligation → met |
  | name_dynamic | accessibilityText or display text is a dynamic expression | name static while state toggles | — |
  | state | native Toggle/Checkbox/Radio or checked/selected attr | STATE-001 finding present | custom control without attrs → `undetermined` (needs runtime) |
  | focusable | node accessible & interactive | hidden interactive node | — |
  | focus_structure | accessibilityGroup(true) or no composite focus requirement | GROUP-004 etc. finding | clickable container ungrouped → `undetermined` |
  | touch_target | responseRegion or explicit width/height both ≥ threshold | SIZE-001 finding | no explicit dimensions → `undetermined` (see dynamic SIZE-001) |
  | description / announce | — | findings not automatic | generally `undetermined` (manual/runtime) |
- Contract `status=waived` → all obligations `waived`.
- Summary (`summary`):
  `contracts`, `contracts_fully_met`, `obligations`, `met`, `unmet`, `undetermined`, `waived`,
  `required`, `required_unmet`, `required_undetermined`,
  `conformance_rate = met / (met+unmet+undetermined)` (percent, 1 decimal; excludes waived).
- Note: `undetermined` is not a failure—it means static analysis cannot prove it and dynamic/human confirmation is needed. Reports and HTML show it separately. `conformance_rate` is not a compliance certification.

### 2.3 How to use it
- Updated on every `scan` / `fix` (which rescans internally) / `verify`;
- Focus on `required_unmet` (explicitly unmet required obligations) and `required_undetermined` (needs manual confirmation);
- If a contract expectation is outdated (e.g. the product no longer needs name_dynamic), update the `contracts.json` override or set the contract `waived`.

---

## 3. Static Page Navigation Graph (`static/navigation_graph.json`)

### 3.1 Data sources
- `main_pages.json` (`{"src": ["pages/Index", ...]}`) → registered routes mapped to source files (by path/`page_guess`);
- IR node `navigation_targets`, extracted from click handlers/args:
  - `router.pushUrl / replaceUrl`, `NavPathStack.pushPath / pushPathByName / pushDestination / ...` with `url/name: 'pages/xxx'`;
  - any `pages/...` string literal;
  - normalized by stripping leading `/`, query, and `.ets/.cj` suffix.
- Node `.id()` / `.key()` are also extracted into `identifiers` for runtime node mapping and semantic diff anchors.

### 3.2 Graph structure and metrics
```json
{
  "entry_guess": "pages/Index",
  "heuristic": true,
  "pages": [{"page": "Index", "route": "pages/Index", "file": ".../Index.ets", "registered": true,
             "reachable": true, "is_entry": true, "incoming": 0, "outgoing": 2}],
  "edges": [{"from": "pages/Index", "to": "pages/Settings", "file": ".../Index.ets", "line": 47,
             "node_id": "n_...", "component": "Button", "name": "Next", "trigger": "() => {...}"}],
  "unreachable_registered_pages": ["pages/Orphan"],
  "unregistered_targets": [],
  "summary": {"pages": 3, "registered": 3, "with_source_file": 3, "edges": 2,
              "reachable": 2, "unreachable_registered": 1, "unregistered_targets": 0}
}
```
- Entry guess: pages whose names start with index/home/launch/entry/main first, otherwise the first page with source;
- Reachability: BFS from entry along `edges`;
- **Heuristic boundaries**: dynamically built routes (`${}` targets are ignored), conditional jumps, server/push jumps, system pages, cross-module routes, and Navigation `NavPathStack` names that cannot be mapped to page files may leave results incomplete. `unreachable_registered_pages` only means "no static navigation from entry was found"—confirm manually whether an external/dynamic entry exists; do not delete as dead code.
- Report section 3.1 shows the summary and edges; HTML shows it in the "Page navigation graph and static coverage" fold.

---

## 4. Selective Fix and Rollback

### 4.1 Apply by rule / fingerprint
```bash
# Apply only one rule (repeatable --rule)
python3 $SKILL/scripts/a11y_audit.py fix --project $PROJ --apply --include-review --rule A11Y-NAME-009
# Apply only one finding (fingerprint from explain or fixes.json)
python3 $SKILL/scripts/a11y_audit.py fix --project $PROJ --apply --fingerprint 'A11Y-NAME-010|file|Button||#0'
# Both flags are repeatable; the --include-review safety gate still applies (review items are skipped without it)
```
- `fix` still rescans and regenerates the full plan first; filters only affect the **apply** stage.
- Useful for reviewing categories incrementally: apply safe copy fixes first, then review role/grouping fixes separately.

### 4.2 Rollback
```bash
python3 $SKILL/scripts/a11y_audit.py rollback --project $PROJ            # roll back the latest apply backup
python3 $SKILL/scripts/a11y_audit.py rollback --project $PROJ --backup 20261218T003521_08
```
- Backups under `fixes/backups/<timestamp>/` hold the complete pre-change files (relative paths preserved) and `.diff` files;
- `rollback` restores non-`.diff` files only; before restoring it saves the **current** files under `fixes/backups/pre_rollback_<timestamp>/` so nothing is lost;
- Each rollback is appended to `fixes/rollbacks.json` (shown in report section 7);
- After rollback, `fixes.json` / `verification.json` are stale; rerun `scan → fix → verify → report` or the report will not match the source.

### 4.3 Inline waiver comments
Place on the component line or the line above:
```ets
// a11y-ignore-next-line A11Y-NAME-002: decorative background image manually confirmed
Image($r('app.media.bg')).width(20).height(20)

// a11y-ignore A11Y-NAME-008 localized copy delivered by server  (applies to this line or the next)
```
- Supports a rule ID or `*` (all rules on that component line); the reason follows the rule ID separated by `:`/`-`/`—`;
- Parsed into IR `suppressions`; the rule engine marks generated findings `status=waived`, `waiver.by="inline"`. They remain in `findings.json` for traceability but are excluded from verification and human confirmation;
- The line number is the **comment line**: `a11y-ignore-next-line` matches findings whose component start line is comment line + 1; `a11y-ignore` matches the comment line and the next line. For multi-line components the finding line is the component declaration's start line, so put the comment directly above/on the declaration;
- Inline waivers do not waive dynamic rules (dynamic findings have no source line); fix the code or explain manually in the report.

### 4.4 Severity overrides and disabled rules (config)
```json
{
  "severity_overrides": {"A11Y-NAME-009": "serious", "A11Y-FONT-001": "minor"},
  "disabled_rules": ["A11Y-NAME-008"]
}
```
- `severity_overrides` replaces the default severity when generating findings and affects ordering, metric weights, report/HTML/SARIF;
- `disabled_rules` prevents findings for those rules (`stats.skipped_by_disabled_rules` counts skips; `stats.disabled_rules` lists them). The rules still appear in the report appendix catalog but produce no findings;
- Disabling rules is a team policy decision; state the reason in the report/PR. Per-item `waivers` are preferable whenever possible for traceability.

---

## 5. `explain` Diagnostic Command

```bash
python3 $SKILL/scripts/a11y_audit.py explain A11Y-NAME-009 --project $PROJ
python3 $SKILL/scripts/a11y_audit.py explain 'A11Y-NAME-009|entry/src/main/ets/pages/Index.ets|Button||name#0' --project $PROJ
python3 $SKILL/scripts/a11y_audit.py explain Play --project $PROJ --limit 5   # substring across rule/file/message
```
Output: rule and severity, fingerprint, location/component/name, issue, rationale, component path, evidence, trigger path (contract/dynamic), runtime node, contract and facet, source snippet, fix candidate (type/safety/template/summary/params), exact edits from the fix plan (if `fix` has been run), key IR node fields (role/needs_role/name/level/group/accessibilityText/identifiers/navigation), and relevant template documents.

Ideal for confirming "why it fires, what will change, which characters are edited" before fixing. If you want exact edits, run a dry-run `fix` first, then `explain`.

---

## 6. HTML Dashboard and SARIF

`report` now always generates:
- `report.html`: self-contained (no CDN, no external JS dependencies) with metric cards, a filterable findings table (severity/source/text search), contract conformance pills (met/unmet/undetermined), navigation graph, semantic changes, and human item summary. Complex interaction (per-item manual ticking) stays in `human_confirmation.md`.
- `report.sarif`: SARIF 2.1.0 for GitHub Code Scanning / CI:
  - `runs[0].tool.driver.rules` includes all 38 rule definitions (27 static + 11 dynamic);
  - One `results` entry per active finding: `ruleId`, `level` (critical/serious→error, moderate→warning, minor→note), `message` with fix suggestion;
  - Static findings have `physicalLocation` (`uri` project-relative, `startLine`) and `logicalLocations`; dynamic findings mapped to source have a physical location, otherwise `logicalLocations` (step/page/component) and `properties`;
  - `partialFingerprints["harmonyosA11yRuleKey/v1"]` uses the stable `rule_key`; `properties` carries severity/source/contract/fixSafety, etc.;
  - `runs[0].properties` records project/bundle/language/apiVersion/generatedAt.
- Note: SARIF `level` is a coarse mapping; the original 4-level severity is preserved in `properties.severity`; waived findings are not written to SARIF.
- Both are generated by `report` with no extra flags; `report.json.artifacts` records the filenames.

---

## 7. Quantitative Metrics (`report.json.metrics`)

```json
{
  "weight_rule": "critical=10, serious=5, moderate=2, minor=1",
  "initial_weight": 55, "remaining_weight": 54,
  "weighted_remediation_score": 2,
  "note": "Weighted remediation score is for comparison across runs/versions only; it is not a compliance certification. Human confirmation and unverified items still apply.",
  "initial_total": 11, "resolved_total": 1, "resolution_rate_percent": 9.1
}
```
Calculation:
- Initial weight = sum of severity weights over baseline static + baseline dynamic active findings; current weight = sum over current static (rescan) + current dynamic (post-verification `dynamic_after` if present, otherwise initial) active findings;
- `weighted_remediation_score = max(0, round(100 * (1 - current_weight / initial_weight)))`; 100 if initial weight is 0;
- When `verification.json` exists: `resolution_rate_percent = resolved_total / initial_total * 100` (resolved_total = static resolved + dynamic resolved if dynamic succeeded);
- Projects with many serious issues where only 1 is fixed score low; critical issues weigh heavily. This score does **not** replace `new_critical_serious==0`, a passing build, or human confirmation; report section 1 also shows contract conformance and semantic change counts.

---

## 8. Dynamic Mapping Enhancements

- `_static_match` now prefers identifiers: runtime node `key` ↔ IR `identifiers.key` (+10), runtime `id`/`accessibilityId` ↔ IR `identifiers.id` (+8); when an identifier matches, component types may differ (e.g. Image replaced by Button still maps to the source node with the same `.id('next_btn')`).
- New runtime rules (full detection in `05-rule-catalog.md` section 2 / section 6):
  `A11Y-DYN-OVERLAP-001` (overlapping hit areas), `A11Y-DYN-AMBIGUOUS-001` (same-name controls without distinguishing descriptions), `A11Y-DYN-NAME-003` (description only), `A11Y-DYN-NAME-004` (announced name missing visible text).
- Dynamic stable `rule_key` remains `dyn|rule|step_id|component|page`; the new rules use the same before/after comparison.

---

## 9. Integration with the Main Workflow (Recommended Order)

```bash
profile → scan → [capture → analyze → scan --path] → explain (pick items)
  → fix (plan) → fix --apply (safe)
  → [user confirms review] → fix --apply --include-review [--rule ... / --fingerprint ...]
  → [if unsatisfied: rollback --backup ...] → verify [--path ...] [--build-cmd ...] → report
```
- `report` reflects conformance, navigation, semantic diff, metrics and rollbacks in `report.md` / `report.json` / `report.html` / `report.sarif`;
- After any rollback or further fix, rerun `verify` + `report`.
