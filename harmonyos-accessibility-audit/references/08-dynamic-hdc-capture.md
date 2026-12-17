# 08 · Hybrid Mode: Business Path, hdc Capture, Dynamic Analysis

Implementation: `scripts/a11y_engine/dynamic.py`; commands: `capture` / `analyze`.

## 1. Prerequisites

- `profile` found `hdc` and `hdc list targets` is non-empty (physical SN or emulator `127.0.0.1:<port>`, emulators may need `hdc tconn 127.0.0.1:<port>`).
- App installed (or `--hap <path>` for `hdc install -r`), and `bundleName` / main Ability determinable (`AppScope/app.json5`, `module.json5`; or `bundle`/`ability` in `.a11y-audit.json`).
- The user provided an in-app business path; without a path `capture` only captures the baseline and exports interactive targets (`status=baseline_ok`), **not a completed hybrid audit**.

## 2. Two Tree Channels (Important)

| Tree | Command | Content |
|---|---|---|
| Component tree | `hdc shell uitest dumpLayout -p <remote>` | Merged-window, filtered visible UI component hierarchy (type/text/key/bounds/clickable etc.) |
| Accessibility tree | `hdc shell uitest dumpLayout -i -p <remote>` | Window-level raw node tree (`-i`) with `accessibilityId`, `hierarchy`, `pagePath`, `bundleName`, `abilityName`, `hint`, `description`, `visible`, `focused`, `checked`, `selected`, `clickable`, etc., including invisible nodes |

After capture, files are pulled with `hdc file recv` into `dynamic/step_NNN_<label>/` and removed from the device with `hdc shell rm -f`.

**Screen reader state detection (device-verified)**:
- When the screen reader is actually on, the `dumpLayout -i` tree contains an extra floating navigation window `com.huawei.hms.floatingnavigation` (bottom-center, ~26–27 nodes). When the switch is off, even if `ps` shows `com.huawei.hmos.screenreader:accessibility`, there is **no** such window.
- The engine decides `screen_reader_active` by whether an accessibility tree contains `com.huawei.hms.floatingnavigation` (or a bundle containing floatingnavigation); analysis recomputes from the tree files and does not trust stale manifest values.
- Screen reader being on does not change the app's own component/accessibility trees; the engine filters by `bundleName`, so the floating bar does not affect app analysis.
- **`focused` reflects only the window/input focus chain, not screen reader accessibility focus** (device-verified: moving real screen reader focus does not change node `focused`; `uitest uiInput` cannot drive the screen reader gesture engine either). Focus position and spoken order cannot be derived from trees; they belong in the manual checklist.
- The tool **never** enables/disables the screen reader or changes any device accessibility settings.

## 3. Business Path JSON (`business_path.json`)

```json
{
  "name": "Music playback and settings walkthrough",
  "description": "User said: on Home tap Play, then tap Settings at top right to enter Settings, then turn on Notifications",
  "steps": [
    {
      "action": "click",
      "target": {"text": "Play"},
      "note": "Tap the Play button on Home",
      "page": "Home",
      "label": "home_playing",
      "expect": "Button switches to Pause state",
      "wait_after": 1.5
    },
    {
      "action": "click",
      "target": {"text": "Settings", "type": "Button"},
      "note": "Tap Settings at top right to enter the Settings page",
      "page": "Settings",
      "wait_after": 2.0
    },
    {
      "action": "click",
      "target": {"key": "notification_switch"},
      "note": "Tap the Notifications switch to turn it on",
      "page": "Settings",
      "expect": "Switch turns on and announces the on state",
      "wait_after": 1.0
    },
    {
      "action": "wait",
      "seconds": 0.5,
      "note": "Wait for settings page animation/state to settle",
      "page": "Settings"
    }
  ]
}
```

### 3.1 Step Fields

| Field | Required | Meaning |
|---|---|---|
| `action` | Yes | `click` / `double_click` / `long_click` / `input` / `swipe` / `fling` / `back` / `home` / `wait` / `snapshot` |
| `target` | For interactions | See 3.2 priority; `x/y` may be direct coordinates |
| `note` | Recommended | User wording or business meaning; used in `trigger_path` and the human checklist |
| `page` | Recommended | Page name after the action (checklist grouping, report step table); also makes a wait step capture a snapshot |
| `label` | Optional | Snapshot folder label; defaults to `page` or `action_target text` |
| `expect` | Optional | Expected change, recorded in manifest for human confirmation |
| `wait_after` | Optional | Seconds after the action (click has ~0.8s built in + 0.6s before capture; page transitions should set 2–3s) |
| `duration` | Optional | `long_click` duration ms (default 1500) |
| `text` | For `input` | Text to type (defaults to target.text) |
| `direction` / `from` / `to` / `speed` / `step_length` | For swipes | `swipe`/`fling` direction (up/down/left/right) or start/end coordinates; screen size inferred from component bounds |
| `seconds` | For `wait` | Wait seconds |

### 3.2 `target` Lookup Priority (latest component tree)

1. `{"x": 120, "y": 340}` — direct coordinates, no node lookup;
2. `{"key": "home_play_btn"}` — exact component `key`;
3. `{"accessibilityId": "123"}` — accessibility node id (component tree usually has `accessibilityId`);
4. `{"text": "Play"}` — exact `text`, then substring; clickable nodes preferred; if `type` is also given, candidates are filtered by type;
5. `{"hint": "Search"}` — exact `hint`;
6. `{"type": "Button", "index": 0}` — control type + index (0-based).

**Authoring rules**:
- Target text must come from `interactive_targets.md` / captured component tree (never nonexistent copy);
- Duplicate texts on one page (multiple "Play") → use `key`/`accessibilityId`/`type+index`/coordinates;
- Off-screen `List` items: `swipe`/`fling` first, then locate;
- Place the path file at `a11y_audit_output/dynamic/business_path.json` (capture copies it there; `verify` defaults to it).

### 3.3 Baseline-Only Capture to Author the Path

```bash
# 1) Launch app, capture initial dual trees, export interactive_targets.md/.json
python3 $SKILL/scripts/a11y_audit.py capture --project $PROJ --hap <hap>
# 2) Inspect interactive_targets.md and write business_path.json
# 3) Replay and capture every step
python3 $SKILL/scripts/a11y_audit.py capture --project $PROJ --path <business_path.json>
```

## 4. Execution Details and Outputs

- Launch: `hdc shell aa start -a <ability> -b <bundle>` (`--no-launch` skips; `--hap` installs first; `--wait` seconds after launch, default 2.0).
- Input commands (`uitest uiInput`):
  - tap: `click x y`; double tap: `doubleClick x y`; long press: `longClick x y duration`
  - input: tap target first, then `inputText <text>`
  - swipe: `swipe x1 y1 x2 y2 speed`; fling: `fling x1 y1 x2 y2 stepLen speed`
  - back: `keyEvent 2`; home: `keyEvent 1`
- Capture timing: every successful step except pure `wait` (without `page`/`label`) captures dual trees into `step_NNN_<label>/`; `wait_after` + 0.6s lets UI settle; any step failure aborts immediately (`manifest.status=failed` + `error` + failing step).
- Screenshots: `--screenshots` additionally runs `snapshot_display` to save `*_screenshot.png` (failure does not block).
- Density: parsed from `hdc shell hidumper -s DisplayManagerService -a -a` (dpi/160); fallback `.a11y-audit.json` `density`, then default 3.0 with `density_assumed=true`.
- Outputs:
  ```
  dynamic/
    manifest.json              # device/density/bundle/ability/hap/launch/path_plan/steps/status/error
    business_path.json         # path copy
    interactive_targets.md/.json   # baseline-only export
    step_000_baseline/{component_tree.json,a11y_tree.json,summary.md}
    step_001_<label>/...
    dynamic_findings.json      # analyze output
    baseline_dynamic.json      # stored on first analyze, used by verify
  ```
- Per-step manifest: `action`, `note`, `page`, `expect`, `success`, `execution.commands` (actual hdc commands), `execution.detail/resolved_target`, `snapshot` (dir, tree paths, page_paths, app_foreground, screen_reader, node counts, screen_size), `error`/`warning`.

### 4.1 Capture Gates and Failures

| Symptom | Meaning | Action |
|---|---|---|
| `capture` failed: `Target not found in current component tree` | Path target does not match actual controls | Inspect `summary.md` targets from previous step; fix target or add waits/swipes; rerun |
| A step has no `snapshot` | The step was a pure `wait` | Add `page` or `label` (or `snapshot`) to capture that state |
| `snapshot.app_foreground=false` | Target bundle window missing in accessibility tree: app exited, launcher/lock screen, wrong bundle | Verify bundleName, permission/system dialogs, launch args; rerun—do not treat as page evidence |
| Baseline captured launcher/lock screen | App failed to launch | Check `launch.output`, `module.json5` mainElement/skills; reinstall with `--hap` |
| `screen_reader_active=false` | Screen reader not actually enabled during capture (no floating navigation window) | Base semantic tree analysis still valid; note in report/checklist that spoken behavior needs manual verification; never auto-enable screen reader |
| Device disconnected / hdc error | Environment issue | Reconnect/restart hdc and rerun; `verify` dynamic part records failure and is not a pass |

## 5. Dynamic Rules (Summary; details in `05-rule-catalog.md`)

During analysis:
1. Filter target-app windows by manifest bundle (both trees; fallback to full tree with snapshot `*_filtered_by_bundle=false` if none match);
2. Run 11 dynamic rules per snapshot: `A11Y-DYN-EXPOSE-001`, `A11Y-DYN-NAME-001`, `A11Y-DYN-NAME-003`, `A11Y-DYN-NAME-004`, `A11Y-DYN-ROLE-001`, `A11Y-DYN-DUP-001`, `A11Y-DYN-SIZE-001`, `A11Y-DYN-ORDER-001`, `A11Y-DYN-OVERLAP-001`, `A11Y-DYN-AMBIGUOUS-001`, `A11Y-DYN-NAME-002`;
3. Match runtime nodes to static IR nodes (identifier, type, name/text, page scoring, threshold ≥4) and attach `related_static_node_id`, `file`, `line`;
4. Compute `trigger_path` per finding by accumulating step `note`/`page`/`action+target.text` from "Launch the app into its initial page";
5. Produce notes: screen reader state, `focused` limitation, density assumption;
6. Generate stable `rule_key` (`dyn|rule|step_id|component|page`) and unique `fingerprint` (`#index`).

**Important**: dynamic rules report "facts seen in the runtime tree + semantic judgment". For example, `dumpLayout` `type` is the rendered system type; a wrapped Button may show as Row and trigger `DYN-ROLE-001`. If humans confirm it actually has button semantics (source already Button/correct role), document it as an acceptable difference/waiver rather than blindly wrapping another Button.

## 6. Analysis Output and Verification

```bash
python3 $SKILL/scripts/a11y_audit.py analyze --project $PROJ
# Verification replay is done by verify:
python3 $SKILL/scripts/a11y_audit.py verify --project $PROJ --path $PROJ/a11y_audit_output/dynamic/business_path.json
```

`verify` recaptures with the **same path** into `dynamic_after/`, analyzes, and compares to the dynamic baseline; see `09-verification.md`.

## 7. v2: Identifier Mapping and New Runtime Rules

### 7.1 Runtime → source mapping enhancements
`analyze` prefers `.id()` / `.key()` when mapping runtime nodes to static IR:
- runtime `key` == IR `identifiers.key` → +10;
- runtime `id` or `accessibilityId` == IR `identifiers.id` → +8;
- identifier matches allow different component types (e.g. Image replaced by Button still maps to the source node with `.id('next_btn')`);
- otherwise type/name/text/page scoring applies (type match, exact text +5, contains +2, page match +3, threshold ≥4).

Recommendation: give key interactive controls stable `.id('...')` for before/after runtime mapping and semantic-diff anchoring.

### 7.2 New runtime rules (4, total 11)
See `05-rule-catalog.md` section 2:
- `A11Y-DYN-OVERLAP-001`: clickable nodes in one snapshot with pairwise IoU > 0.2;
- `A11Y-DYN-AMBIGUOUS-001`: ≥2 non-overlapping clickable controls with the same name and no per-control distinct description;
- `A11Y-DYN-NAME-003`: clickable node with empty `text` but non-empty `description`;
- `A11Y-DYN-NAME-004`: clickable node with non-empty `originalText` not contained in announced `text`.

Implementation notes:
- Rules are reported only in `analyze` (`fix` never generates source edits for dynamic findings); mapped findings carry `related_static_node_id`/`file`/`line`;
- `DYN-OVERLAP-001` caps at 12 pairs per step, `DYN-AMBIGUOUS-001` at 8 names per step to avoid list-page noise spikes;
- Their `rule_key` remains `dyn|rule|step_id|component|page`; multiple same-kind issues in one snapshot use `#index` in `fingerprint`, while `verify` compares multiset counts by `rule_key`;
- Runtime `text` may already equal visible text on some system versions (when no accessibilityText overrides, `originalText == text`, so NAME-004 does not fire); if field semantics differ from expectations, trust manual device confirmation and waive.
