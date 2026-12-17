# 03 · Semantic Contract Model (SCM)

Implementation: `scripts/a11y_engine/contracts.py`; outputs: `static/contracts.json`, `contracts/contracts.overrides.template.json`, `static/contract_conformance.json`.

## 1. Why Contracts Are Needed

The same `Image(...).onClick(...)`:
- In a "play/pause" context, its semantics are a **button** whose name should switch between "Play" and "Pause";
- In a "decorative divider" context, it should not be focused by the screen reader (`accessibilityLevel('no')`).

Component type alone cannot tell what the control *should mean* in the product. The Semantic Contract Model makes **business intent and expected semantics** explicit and independent of ArkTS/Cangjie implementation:

```
intent + trigger path + obligations + evidence + status
```

The rule engine checks whether the IR satisfies each obligation; the fix engine prefers confirmed contract copy; the human confirmation checklist reuses contract trigger paths.

## 2. Contract Structure

```json
{
  "id": "C-0012",
  "source_node_id": "n_0002",
  "language": "arkts",
  "file": "entry/src/main/ets/pages/Index.ets",
  "line": 12,
  "component": "Image",
  "page": "Index",
  "scope": "Index",
  "intent": "Image component \"Play\" (icon: play), state var isPlaying",
  "label_hint": "Play",
  "trigger_path": ["Launch the app into its initial page", "Tap \"Play\""],
  "obligations": [
    {"facet": "role", "required": true, "expect": "button", "status": "inferred", "basis": "..."},
    {"facet": "name", "required": true, "expect": {"type": "literal_or_dynamic", "value": null}, "status": "inferred"},
    {"facet": "name_dynamic", "required": true, "expect": {"vars": ["isPlaying"], "kind": "state_ternary"}, "status": "inferred"},
    {"facet": "state", "required": true, "expect": {"states": ["checked/selected/on", "unchecked/selected/off"]}, "status": "inferred"},
    {"facet": "focusable", "required": true, "expect": true, "status": "inferred"},
    {"facet": "touch_target", "required": true, "expect": {"min_vp": 48}, "status": "inferred"}
  ],
  "source_snapshot": {
    "name": "Play",
    "name_origin": "accessibilityText",
    "accessibility_level": "auto",
    "group": false,
    "role_inferred": "button"
  },
  "status": "inferred",
  "origin": "auto-derived",
  "notes": []
}
```

### 2.1 Obligation Facets

| facet | meaning | `expect` example | related static rules |
|---|---|---|---|
| `role` | interactive role announced by the screen reader | `"button"` / `"textfield"` / `"image"` | `A11Y-ROLE-001`, `A11Y-NAME-003/004` |
| `name` | accessible name requirement | `{"type":"literal","value":"Play"}` / `"name_or_hidden"` | `A11Y-NAME-001/002/003/004/005/007/008` |
| `name_dynamic` | name must change with state | `{"vars":["isPlaying"],"kind":"state_ternary"}` | `A11Y-NAME-006` |
| `state` | checked/on state semantics | `{"states":["on","off"]}` | `A11Y-STATE-001` (+ manual T-STATE-01) |
| `focusable` | must be focusable by the screen reader | `true` | `A11Y-LEVEL-001/002`; `A11Y-STATE-002` also maps here |
| `focus_structure` | grouping / single-focus structure | `"single_group"` | `A11Y-GROUP-002/003/004` |
| `touch_target` | minimum touch size | `{"min_vp": 48}` | `A11Y-SIZE-001` (dynamic `DYN-SIZE-001`) |
| `description` | supplementary description (optional) | `null` / text | no automatic rule (manual) |
| `announce` | proactive announcement for important changes (optional) | `"error"` / `"state_change"` | manual template (not auto-enabled) |

`required` may be `true` (required), `false` (optional/reference), or `"name_or_hidden"` (name or hide; for images).

### 2.2 Status Lifecycle

| status | meaning | participates in rules/fixes |
|---|---|---|
| `inferred` | auto-derived by the engine; business semantics unconfirmed | yes; no confirmed business label, fixes use heuristics or manual |
| `confirmed` | confirmed by human/config (may include explicit `expect.value`) | yes; `name.expect.value` is used directly as the fix label |
| `waived` | human confirmed the obligation is not applicable/acceptable | rules may still fire; shown in report/human confirmation; not treated as an auto-fix target |

> The engine does not silently drop rule hits when a contract is `waived`; the report and checklist show it. To suppress a specific rule hit, use config `waivers` (with a reason).

## 3. Auto-Derivation Rules

`derive_contracts` creates contracts for:
- All `interactive` nodes (click handlers or activatable controls): role / name / focusable / touch_target; when state toggling is detected, also name_dynamic / state; clickable composite containers also get focus_structure;
- Non-interactive `Image` / `SymbolGlyph` / `ImageSpan`: `name` with `name_or_hidden` (name it if meaningful, hide it if decorative) plus a reference `role`;
- Input controls `TextInput/TextArea/Search`: `name`, `role=textfield`.

`label_hint` is the current name, or the icon key/component name for dynamic names; it exists only for human identification. Auto-derivation never decides business copy.

## 4. Human Overrides (Contract Confirmation)

Locations:
1. `.a11y-audit/contracts.json` (recommended, lives with the project);
2. Path configurable via `.a11y-audit.json` `contracts_path`;
3. `scan --contracts <file>` temporarily;
4. Fallback `a11y-contracts.json` in the project root.

Format (`{"overrides": [...]}` or a plain array):

```json
{
  "overrides": [
    {
      "id": "C-0012",
      "status": "confirmed",
      "intent": "Play/pause toggle button",
      "trigger_path": ["Launch the app", "Open Home", "Tap the play/pause button"],
      "obligations": [
        {"facet": "name", "expect": {"type": "literal", "value": "Play/Pause"}, "basis": "Product confirmed"},
        {"facet": "role", "expect": "button"}
      ],
      "notes": ["Icon switches between play and pause with state"]
    },
    {
      "match": {"file": "Index.ets", "component": "Image", "label_hint": "ic_check", "line": 93},
      "status": "confirmed",
      "obligations": [
        {"facet": "name", "expect": {"type": "literal", "value": "Agree to Terms"}}
      ]
    }
  ]
}
```

Matching (`_override_matches`):
- `id` equals contract `id` or `source_node_id` (stable while source structure is unchanged; IDs may shift after adding/removing components, so also writing `match` is safer);
- `match` supports `file` (suffix match), `component`, `page`, `line` (±2), `label_hint` (contract label_hint or IR accessible name);
- Multiple overrides may apply; overrides matching no contract are recorded in `overrides.unmatched_items`—check them in the report (usually a changed line/component or drifted contract id).
- In `obligations`, an existing `facet` is replaced and defaults to `status: confirmed`; new facets are appended.
- Without an explicit `status`, overridden contracts are promoted from `inferred` to `confirmed`.

### 4.1 Writing Name Expectations

`obligations[facet=name].expect`:
- `{"type": "literal", "value": "Agree and continue"}` → `expected_label()` returns the text; fixes for `A11Y-NAME-001/007/003/004` use it directly (`label_source=contract:C-xxxx`), usually raising applicability (actual safety still decided by each rule);
- `{"type": "pattern", "value": "Play|Pause"}` → documentation/human reference only; not used as an automatic label;
- `{"type": "literal_or_dynamic", "value": null}` → unconfirmed; fixes use config/heuristics/manual.
- For `A11Y-NAME-006` (dynamic name), the contract name text does not become a ternary automatically; configure state-to-copy mapping in `.a11y-audit.json` `label_pairs` (`{"isPlaying": {"true": "Pause", "false": "Play"}}`).

### 4.2 Bulk Confirmation Template

`scan` writes `contracts/contracts.overrides.template.json` with override skeletons for the first 50 contracts (`id`, `intent`, `trigger_path`, name placeholder):
1. Copy to `$PROJ/.a11y-audit/contracts.json`;
2. Delete entries you do not want to override;
3. Fill in real business names and `status: "confirmed"`;
4. Rerun `scan`; verify `contracts.json.overrides.applied` and `unmatched`.

## 5. Trigger Path Linking

`trigger_path` comes from:
1. Explicit override `trigger_path`;
2. With `scan --path business_path.json`: match steps by step `page` against node `page_guess` (file/page path), otherwise by step `target.text/key/type` against node name/icon key; when matched, record the cumulative path up to that step (`Launch the app into its initial page → ...`);
3. Otherwise empty; `human_confirmation.md` falls back to source-inferred path: "Launch the app → Open the \"Page\" page (file) → Move screen reader focus to \"name/component\" (around line N)".

So in hybrid mode, after `capture` run:

```bash
python3 $SKILL/scripts/a11y_audit.py scan --project $PROJ --path $PROJ/a11y_audit_output/dynamic/business_path.json
```

Contracts and human checklist items will then use real business trigger paths.

## 6. Relationship to Rules, Fixes, and Report

- Rule findings record `contract_id` and `contract_facet`; `contract_hits` is stored in the static findings model; fix params' `label_source` may show the source contract;
- Fix labeling: `expected_label(contract)` outranks config labels and icon heuristics (`_label_priority`: contract/config = 0);
- Report section 4 summarizes contracts; the end of the human checklist shows unconfirmed contracts and how to confirm them;
- `waivers` (config) differ from contract `waived`: the former marks findings `status=waived` at the rule layer and lists them under "waived items" in the report; the latter is only a contract state and does not suppress rule hits.

## 7. Example: Confirming a Contract for an Unnamed Button

1. `scan` reports `A11Y-NAME-001` (critical) and `A11Y-ROLE-001` (serious), fixed as `manual` + `review`.
2. Contract `C-00xx` shows `label_hint` as `ic_check` or `Image`; humans confirm it is an "Agree to terms" checkbox.
3. Add an override: `name.expect.value = "Agree to user agreement"`, `status = "confirmed"`; add `label_pairs` if it is a custom switch.
4. Rerun `scan`:
   - `A11Y-NAME-001` fix becomes `add_label`, `label="Agree to user agreement"`, `label_source="contract:C-00xx"`;
   - Safety still depends on the rule: image/container cases usually stay `review` (role/grouping involved) and need `fix --apply --include-review` or manual apply.
5. After applying, `verify` rescans: `A11Y-NAME-001` resolves; `A11Y-ROLE-001` remains if no role refactor was done—that is expected: fixing the name is not fixing the role.
6. The human checklist item's expected result includes "focus announces 'Agree to user agreement' + control type, with button role".

## 8. Contract Conformance (v2)

See `13-advanced-features.md` section 2 and `static/contract_conformance.json`. Every scan evaluates each obligation as `met` / `unmet` / `undetermined` / `waived`, often with findings taking precedence; the summary exposes `conformance_rate`, `required_unmet`, `required_undetermined`, `contracts_fully_met`. This is a non-certifying progress indicator, shown alongside (not replacing) rule results and human confirmation.
