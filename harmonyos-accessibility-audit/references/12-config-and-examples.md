# 12 · Configuration, Contract Overrides, and Business Path Examples

Fields here map 1:1 to the engine (`profile.py:load_config/build_profile`, `contracts.py:load_overrides`, `dynamic.py:capture/analyze`, `pipeline.py:run_verify`, `fixes.py:plan_fixes`, `rules.py`). Copy the JSON files under `assets/` into the target project and adjust.

## 1. Project Config File `.a11y-audit.json`

Location: `$PROJ/.a11y-audit.json` (also `$PROJ/a11y-audit.config.json`; or `--config <file>`).

```json
{
  "sdk_path": "/Applications/DevEco-Studio.app/Contents/sdk",
  "hdc_path": "/Applications/DevEco-Studio.app/Contents/sdk/default/openharmony/toolchains/hdc",
  "device": "127.0.0.1:5555",
  "bundle": "com.example.a11ydemo",
  "ability": "EntryAbility",
  "density": 3.0,
  "min_touch_target_vp": 48,

  "labels": {
    "play": "Play",
    "pause": "Pause",
    "ic_check": "Agree to user agreement",
    "Search entry": "Search"
  },
  "label_pairs": {
    "isPlaying": {"true": "Pause", "false": "Play"},
    "expanded": {"true_label": "Collapse", "false_label": "Expand"}
  },
  "explicit_labels": {
    "entry/src/main/ets/pages/Index.ets:93": "Agree to user agreement",
    "entry/src/main/ets/pages/Index.ets:Image:ic_check": "Agree to user agreement"
  },

  "contracts_path": ".a11y-audit/contracts.json",
  "severity_overrides": {"A11Y-NAME-009": "serious"},
  "disabled_rules": [],
  "waivers": [
    {"rule": "A11Y-NAME-008", "file": "Index.ets", "line": 12,
     "reason": "Copy is delivered localized by the server; manually confirmed", "by": "a11y-review"},
    {"rule": "A11Y-SIZE-001", "file": "IconButton.ets", "node_id": "n_0012",
     "reason": "Parent container enlarges the hit area via responseRegion; verified on device"}
  ],

  "build_cmd": "hvigorw assembleHap --mode module -p product=default -p buildMode=debug --no-daemon",
  "mode": "auto"
}
```

### 1.1 Field Reference

| Field | Used by | Meaning |
|---|---|---|
| `sdk_path` / `hdc_path` | `profile` | Override auto-detection (above env vars/common paths, below CLI `--sdk/--hdc`) |
| `device` | `capture` / `verify` | hdc target SN or `127.0.0.1:<port>`; defaults to first `hdc list targets` |
| `bundle` / `ability` | `capture`/`analyze`/`verify` | Override `AppScope/app.json5` / `module.json5` inference (when installed package name differs from source config) |
| `density` | `capture` | Screen density (px/vp); device `hidumper` first, then this value, then 3.0 with `density_assumed=true` |
| `min_touch_target_vp` | rules/contracts | Touch target threshold, default 48; report section 4 shows the actual threshold |
| `labels` | `fix` label suggestions | Key matches icon token (`icon_hint.icon_key` or its tokens split on non-alphanumerics) or current name lowercase; value is business copy. **Config labels count as high confidence**, used for `safe` (non-image) suggestions |
| `label_pairs` | `A11Y-NAME-006` | State variable → two-state copy. Accepts `true`/`false`, `true_label`/`false_label`, or `on`/`off`. Config + existing `accessibilityText` makes dynamic-name patches `safe` |
| `explicit_labels` | `fix` label suggestions | Per-node keys: `<relative file>:<line>` or `<relative file>:<component>:<current name>` (empty for unnamed). **Line numbers shift after edits**; rescan and verify, or prefer contract overrides long term |
| `contracts_path` | `scan` | Contract override file path (relative paths resolve from the project root); defaults check `.a11y-audit/contracts.json` then `a11y-contracts.json` |
| `severity_overrides` | static + dynamic rules | Rule ID → `critical`/`serious`/`moderate`/`minor`/`info`; overrides default severity at finding generation and affects ordering, metric weights, HTML, SARIF |
| `disabled_rules` | static + dynamic rules | Rule IDs skipped without generating findings; `stats.skipped_by_disabled_rules` counts skips, `stats.disabled_rules` lists them. Policy-level disabling must be explained in report/PR; prefer per-item `waivers` when possible |
| `waivers` | static rules | All specified keys must match: `rule`, `file` (path suffix), `line` (exact line; shifts after edits), `node_id`, `name`; `reason` required, `by` optional. Waived findings stay in findings with `status=waived` and are excluded from verification/checklists |
| `build_cmd` | `verify` | Build/lint command run in the project root with `shell=True`, timeout 900s; CLI `--build-cmd` takes precedence |
| `mode` | Display/convention only | Not enforced by the engine; mode is decided by the Skill based on whether the user provided a business path |

### 1.2 Label Suggestion Priority (`_suggest_label`)

1. Contract `name.expect.value` (`contract:C-xxxx`, high confidence);
2. `explicit_labels` (high confidence);
3. `labels` (by icon key/token or current name; high confidence);
4. Built-in icon heuristics (play/pause/back/close/search/settings/more/share/favorite/add/delete/edit/camera/mic/cart/menu/home/refresh/next/previous/confirm/cancel/info/warning/bell/scan/location/phone/message/send/download/upload/copy/filter/sort/expand/collapse etc.; medium confidence, `review`);
5. Concatenated descendant display text (container/group copy; medium confidence, `review`);
6. placeholder (input controls; medium confidence, `review`);
7. None → `manual`, with `params.todo` stating what is needed.

**Note**: a `labels` key matching an icon token (e.g. `play` matches token `play` in `ic_play_circle`) applies to every icon containing that token; if a page has multiple "Play" icons with different semantics, use `explicit_labels` or contract overrides per node. Icon heuristics are suggestions only, never auto-applied.

### 1.3 Config Refresh

`ensure_profile` rebuilds the profile when the config file mtime is newer than `profile.json`; if old behavior persists, delete `a11y_audit_output/profile.json` and rerun. `fix` rescans every time, so `labels/label_pairs/waivers` in config take effect immediately.

## 2. Semantic Contract Overrides `.a11y-audit/contracts.json`

Full format/matching in `03-semantic-contract-model.md`. Minimal example:

```json
{
  "overrides": [
    {
      "id": "C-0004",
      "status": "confirmed",
      "intent": "Messages entry card (button)",
      "trigger_path": ["Launch the app", "Open Home", "Tap the \"Messages\" card"],
      "obligations": [
        {"facet": "name", "expect": {"type": "literal", "value": "Messages, 3 unread"}},
        {"facet": "role", "expect": "button"}
      ],
      "notes": ["The whole card is one button focus stop; inner copy is not focused separately"]
    },
    {
      "match": {"file": "Index.ets", "component": "Image", "label_hint": "ic_check", "line": 93},
      "status": "confirmed",
      "obligations": [
        {"facet": "name", "expect": {"type": "literal", "value": "Agree to user agreement"}}
      ]
    }
  ]
}
```

Steps:
1. After `scan`, open `static/contracts.json` and find the target contract's `id`;
2. Copy `contracts/contracts.overrides.template.json` to `.a11y-audit/contracts.json`, fill `expect.value`;
3. Rerun `scan`; confirm `contracts.json.overrides.applied` increased and `unmatched` is 0;
4. Rerun `fix` and confirm the label becomes `label_source=contract:C-xxxx`.

## 3. Business Path `business_path.json`

Full field docs in `08-dynamic-hdc-capture.md`. Minimal runnable example:

```json
{
  "name": "Play on Home and open Settings",
  "description": "Launch the app, tap the Play button, tap Settings at top right, then turn on the Notifications switch on the Settings page",
  "steps": [
    {"action": "click", "target": {"text": "Play"}, "note": "Tap the Play button on Home", "page": "Home", "label": "home_playing", "wait_after": 1.5, "expect": "Button switches to Pause state"},
    {"action": "wait", "seconds": 1.0, "note": "Wait for playback state to settle"},
    {"action": "click", "target": {"text": "Settings", "type": "Button"}, "note": "Tap Settings at top right to enter Settings", "page": "Settings", "wait_after": 2.5},
    {"action": "click", "target": {"key": "notification_switch"}, "note": "Tap the Notifications switch", "page": "Settings", "label": "settings_notifications_on", "wait_after": 1.0, "expect": "Switch turns on and announces the on state"},
    {"action": "back", "note": "Go back to Home", "page": "Home", "wait_after": 1.5}
  ]
}
```

Authoring checklist:
- The first target is findable in the baseline `interactive_targets.md`;
- Every navigation step has enough `wait_after` (1.5–3s);
- `page` is a human-readable page name; `note` carries user semantics;
- Keep the path file at `a11y_audit_output/dynamic/business_path.json` (`verify` defaults to it);
- After editing the path, rerun `capture --path` then `analyze`; to refresh the dynamic baseline use a new `--out` (existing `baseline_dynamic.json` is never overwritten).

## 4. Common Build/Check Commands

```bash
# ArkTS (adjust product/module names to the project)
hvigorw assembleHap --mode module -p product=default -p buildMode=debug --no-daemon

# Use the project's existing lint/tsc/hvigor tasks, e.g.:
hvigorw lint --no-daemon
```
> Build commands must be real tasks available in the project; on failure never fake a pass—the report prints the output tail for troubleshooting.

## 5. Typical End-to-End Command Sequences

### 5.1 Static Mode (no in-app business path provided)

```bash
SK=/path/to/harmonyos-accessibility-audit
PROJ=/path/to/MyHarmonyApp

python3 $SK/scripts/a11y_audit.py profile --project $PROJ
python3 $SK/scripts/a11y_audit.py scan --project $PROJ
# Review findings/contracts → optionally write .a11y-audit/contracts.json and .a11y-audit.json
python3 $SK/scripts/a11y_audit.py fix --project $PROJ            # generate plan/patches
python3 $SK/scripts/a11y_audit.py fix --project $PROJ --apply    # apply safe fixes
# After user confirms review items:
python3 $SK/scripts/a11y_audit.py fix --project $PROJ --apply --include-review
python3 $SK/scripts/a11y_audit.py verify --project $PROJ --build-cmd "hvigorw assembleHap --mode module -p product=default --no-daemon"
python3 $SK/scripts/a11y_audit.py report --project $PROJ
```

### 5.2 Hybrid Mode (user provided a business path)

```bash
python3 $SK/scripts/a11y_audit.py profile --project $PROJ
python3 $SK/scripts/a11y_audit.py scan --project $PROJ
python3 $SK/scripts/a11y_audit.py capture --project $PROJ --hap entry/build/default/outputs/default/entry-default-unsigned.hap   # baseline only, exports interactive_targets.md
# Author $PROJ/a11y_audit_output/dynamic/business_path.json
python3 $SK/scripts/a11y_audit.py capture --project $PROJ --path $PROJ/a11y_audit_output/dynamic/business_path.json
python3 $SK/scripts/a11y_audit.py analyze --project $PROJ
python3 $SK/scripts/a11y_audit.py scan --project $PROJ --path $PROJ/a11y_audit_output/dynamic/business_path.json   # link contracts to trigger paths
python3 $SK/scripts/a11y_audit.py fix --project $PROJ
python3 $SK/scripts/a11y_audit.py fix --project $PROJ --apply
# After user confirms review items: fix --apply --include-review (optionally --rule / --fingerprint)
python3 $SK/scripts/a11y_audit.py verify --project $PROJ --path $PROJ/a11y_audit_output/dynamic/business_path.json --build-cmd "<build cmd>"
python3 $SK/scripts/a11y_audit.py report --project $PROJ
```

> Ordering note: author the path after baseline capture; `scan --path` after `capture` updates contract trigger paths (rewrites current/ir but never overwrites baselines); `fix` rescans automatically, so repeated scanning is harmless.

## 6. Deliverable Checklist Template

```
<out>/
  report.md                      # final report (read this first)
  report.json                    # machine-readable summary
  report.html                    # filterable dashboard
  report.sarif                   # SARIF 2.1.0
  human_confirmation.md          # manual checklist (page/trigger path/expected result)
  verification.json              # verification results (static/dynamic/build)
  semantic_diff.json             # baseline vs current semantic IR diff
  findings.json                  # combined current findings
  profile.json                   # project profile/versions/capabilities
  static/ir.json                 # Semantic IR
  static/baseline_ir.json        # baseline IR for semantic diff
  static/contracts.json          # Semantic Contract Model
  static/contract_conformance.json
  static/navigation_graph.json
  contracts/contracts.overrides.template.json   # contract confirmation template
  static/{baseline,current}_findings.json
  dynamic/manifest.json + step_*/dual trees + dynamic_findings.json + baseline_dynamic.json   # hybrid mode
  dynamic_after/...              # hybrid verification replay
  fixes/fix_plan.md + fixes.json + patches/ + backups/ + rollbacks.json                      # fixes
```

## 7. v2 Config Extensions: Severity Overrides, Disabled Rules, Inline Waivers

### 7.1 New `.a11y-audit.json` fields
```json
{
  "severity_overrides": {
    "A11Y-NAME-009": "serious",
    "A11Y-NAME-008": "moderate"
  },
  "disabled_rules": ["A11Y-FONT-001"]
}
```
- `severity_overrides`: rule ID → `critical | serious | moderate | minor | info`; overrides default severity at finding generation; affects ordering, metric weights, HTML cards and SARIF `level`. Default severities remain in report Appendix A.
- `disabled_rules`: list of rule IDs; hits are skipped without findings, `static/current_findings.json.stats.skipped_by_disabled_rules` counts skips, `stats.disabled_rules` lists them. Applies to both static and dynamic evaluation (dynamic skips during `analyze`). Explain policy-level disabling in the report/PR; prefer per-item `waivers` when possible (keeps traceability).
- Both fields reload through `profile` (profile rebuilds when config mtime is newer; `fix` rescans and rereads config).

### 7.2 Inline Waiver Comments (source)
```ets
// a11y-ignore-next-line A11Y-NAME-002: decorative background image manually confirmed
Image($r('app.media.bg')).width(20).height(20)

// a11y-ignore A11Y-NAME-008 localized copy delivered by the server  (applies to this line or the next)
Row() { ... }.accessibilityText('Time 08:30, Beijing')
```
- Syntax: `a11y-ignore[-next-line] <rule ID|*> [separator reason]`, separators `:`/`-`/`—`; comments may use `//` or `/* */`;
- Applies to the component declaration start line (`ir.nodes.*.line`). `-next-line` matches only the line after the comment; without the suffix matches the comment line and the next line. Putting the comment directly above the declaration is safest;
- Result: matching findings become `status=waived`, `waiver={"by":"inline","reason":...,"line":comment line}`; they remain in findings but are excluded from verification/human confirmation/SARIF;
- Only static rules can be waived inline; dynamic findings have no source line—fix the code or explain manually.
- Parsed into `ir.json.suppressions`; `stats.suppressed_lines` counts comments.

### 7.3 Command Cheat Sheet
```bash
# Rescan and refresh conformance / navigation graph / baseline_ir (first run)
python3 $SKILL/scripts/a11y_audit.py scan --project $PROJ
# Selective review apply (review still requires --include-review)
python3 $SKILL/scripts/a11y_audit.py fix --project $PROJ --apply --include-review --rule A11Y-NAME-009
# Roll back the latest backup
python3 $SKILL/scripts/a11y_audit.py rollback --project $PROJ
# Explain a finding
python3 $SKILL/scripts/a11y_audit.py explain A11Y-ROLE-002 --project $PROJ
# Report generates report.md / report.json / report.html / report.sarif / human_confirmation.md
python3 $SKILL/scripts/a11y_audit.py report --project $PROJ
```
