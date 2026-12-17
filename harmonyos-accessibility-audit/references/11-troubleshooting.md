# 11 · Troubleshooting Guide

## A. Profile / CLI

| Symptom | Likely cause | Action |
|---|---|---|
| `No module named a11y_engine` | Not run via the entry script or directory missing after copy | Always run `python3 $SKILL/scripts/a11y_audit.py`; the entry adds `scripts/` to `sys.path` |
| `Language: Unknown` | `--project` points at a parent/wrong path, or no `.ets/.cj` files | Point to the root containing `AppScope/` |
| `SDK path: not found` | DevEco not in default location and no env var | `--sdk /path/to/sdk` or `sdk_path` in `.a11y-audit.json`; static still runs with fallback capabilities, hybrid also needs `hdc_path` |
| `API version: unknown` | No `compatibleSdkVersion` etc. in `build-profile.json5` and no SDK metadata | Complete project config; the report notes conservative fallback |
| Capability booleans differ from expectation | `@since` changes across SDK versions | Check `*_since`, `*_in_sdk`, `_source` in `profile.json`; trust the local SDK vs project API comparison; upgrade project API or adjust fix strategy manually |
| `profile.json` config not refreshed | Cache check failed or config mtime older than profile | Delete `a11y_audit_output/profile.json` and rerun, or rerun `scan`/`fix` (mtime check rebuilds) |
| Contract overrides `unmatched > 0` | Line/component/label changed or ids drifted | Use `match` (file+component+label_hint+line±2) instead of/alongside `id`; inspect `contracts.json.overrides.unmatched_items` |

## B. Static Parsing / Rules

| Symptom | Likely cause | Action |
|---|---|---|
| A component is absent from IR | File has no `build()`/`@Builder` region; component inside a custom component/third-party library; `@Styles/@Extend` definitions | Parsing scope is `build`/`@Builder`; review cross-component/style macros manually and record in human checklist; never fake IR |
| Cangjie `onClick { ... }` not detected | Needs trailing-block modifier support (already supported for `.onXxx { ... }`) | For non-standard/macro syntax, verify manually; check `modifier_names`/`actions` in `ir.json` |
| `MyWidget().onClick(...)` only flags the call site | Parser does not expand cross-file/component internals | Fix call-site role/name if applicable and inspect MyWidget manually; its own definition file is scanned for its internal nodes |
| False "missing name" | Name passed via variable/method; resource unresolved | Check `name.origin/dynamic` and `evidence`; missing resource keys give `resolved=false`; use contract/config/waiver |
| `A11Y-NAME-006` false positive/negative | State variable name does not reflect semantics; state changed via method call | False positive: waive/confirm naming convention; false negative: add to human checklist or note in contract notes |
| `A11Y-GROUP-004` flags a Toggle in a group | Group really swallows child interaction | Refactor per T-GROUP-04; if the Toggle is actually disabled/decorative, waive with reason |
| Contrast rule does not fire | Colors from resources/theme/gradients/images/translucent alpha | Static covers literal colors only; verify manually with a contrast tool and add to human checklist |
| `A11Y-SIZE-001` misses/false-positives | Size from parent, percentage, padding/box model | Hybrid mode uses measured bounds in `DYN-SIZE-001`; static evidence prints raw width/height/padding |
| Too many valid hits | Project uses different design specs (e.g. 44vp, different copy rules) | Waive per item with reasons or adjust `min_touch_target_vp`; do not delete rules or edit findings files |
| Patches land at wrong positions after repeated `fix --apply` | Old bug; `fix` now rescans every time | Upgrade to current implementation; if still occurring, delete `fixes/` and rerun `scan` + `fix` |

## C. Fix / Verification

| Symptom | Cause | Action |
|---|---|---|
| All items are `manual` | No business labels/state copy configured, no icon heuristic | Ask user/config for `labels`, `label_pairs`, `explicit_labels` or contract `expect.value`, then rerun `scan` + `fix` |
| Review fix not applied | Missing `--include-review`, or finding is not `editable` in `fixes.json` | After user consent add `--include-review`; implement non-editable items from templates manually |
| `sanity check failed: unbalanced` | Special syntax near the edit point (trailing dots/comments) | File untouched; inspect edit positions in `fixes/fixes.json`, edit manually per template, or use `fixes/patches` as reference |
| `fix --apply` says applied=0 despite editable fixes | Conflict (same node/modifier owned by an earlier finding) or file changed | Check `fixes/fix_plan.md` and `fixes.json`; rescan + `fix`; verify `edits` not empty |
| `verify` shows new_static > 0 | Patch introduced new issues (e.g. grouping causes GROUP-003/004) or renamed structure retriggers a rule | Inspect `verification.json.static.new` and the latest backup diff; roll back/fix and rerun fix + verify; do not ignore |
| `verify` dynamic `ok=false` | Device disconnected, target missing, capture error, app not foreground, manifest issue | Inspect `verification.dynamic.error` and the failing step in `dynamic_after/manifest.json`; fix environment/path and rerun. **Never treat as passed** |
| `verify` dynamic skipped | No `--path` and no `dynamic/business_path.json` | Hybrid mode must keep the path file; recapture with `--path` or pass `--path` explicitly |
| Build failed | Code changes or environment | Inspect `verification.build.output_tail`; revert/fix code or config; build failure must be reported |
| Report says static mode though capture ran | Manifest has no `path_plan.steps` (baseline only) | Baseline is not hybrid; recapture with `--path`, then `analyze`/`verify`/`report` |

## D. Hybrid Mode / hdc

| Symptom | Cause | Action |
|---|---|---|
| `hdc not found` | DevEco not installed / not in PATH | Install or set `--hdc` / `hdc_path`; static mode can continue |
| `No device available` | Device disconnected/unauthorized/emulator not started | Connect and authorize; for emulators run `hdc tconn 127.0.0.1:<port>`; check `hdc list targets` |
| `Unable to determine bundleName / abilityName` | Missing/unparsable `AppScope/app.json5` or `module.json5` | Set `bundle`/`ability` in `.a11y-audit.json` |
| `Failed to install hap` | Wrong path, signature, storage, OS version | Use absolute build artifact path; inspect `hap_installed.output` in manifest |
| `Target not found in current component tree` | Wrong target text, previous step did not reach expected page, need scroll/wait | Read previous `summary.md` and `interactive_targets.md`; fix target or add `wait_after`/swipe; rerun capture |
| `Target app window not found in the accessibility tree at capture time` | App exited/launcher/lock screen/system dialog/bundle mismatch | Verify bundle first; ensure steps do not exit the app or trigger permission dialogs; optionally use `--no-launch` with the app manually in foreground; do not use this snapshot as page evidence |
| Baseline captured launcher | `aa start` failed or wrong Ability | Check `manifest.launch.output`; verify `module.json5` mainElement/skills; reinstall latest with `--hap`; explicitly configure `bundle/ability` |
| Capture timeout | Device lag/dialog blocking/`uitest` unavailable | Check device screen/unlock; retry; increase `--wait`; fall back to static when no device |
| `analyze` says manifest not found | No capture or different `--out` | Use the same `--project`/`--out` for capture and analyze |
| Screen reader state stays false | Screen reader switch not enabled; running service process does not count | For real spoken verification, have the user manually enable the screen reader on device and recapture; the tool does not change settings |
| Screen reader enabled but no floating window in tree | System version differences/floating bar hidden/different implementation | Record actual bundle list (notes/manifest snapshot bundles) and confirm manually; do not judge from process alone |
| Expect `focused` to verify focus order | Device-verified: `focused` only reflects window/input focus chain | Put focus/reading order in manual confirmation; dynamic only runs the static heuristic `DYN-ORDER-001` |
| Dynamic findings contradict static (e.g. added accessibilityText but runtime still unnamed) | Runtime control grouped/hidden, dynamic override, unresolved resource, rendering difference, wrong node mapping | Compare `runtime_node` bounds/accessibilityId with `related_static_node_id`; verify the built app on device contains the fix; use same-path `verify`; confirm manually if needed |

## E. Report / Human Confirmation

| Symptom | Action |
|---|---|
| Trigger path in `human_confirmation.md` is "Open the Index page" rather than a business path | Normal in static mode; in hybrid mode run `scan --path dynamic/business_path.json` after capture before `report`, or provide `trigger_path` in contract overrides |
| Too many human confirmation items | Prioritize critical/high, walk through by page; process manual/review items then `verify` + `report`—the checklist automatically keeps only remaining items |
| Same control appears multiple times | Static and dynamic are separate items; when dynamic maps to the same node, report section 6 merges evidence. Check them together during the walkthrough; full merging can be done by "trigger path + control" during testing |
| `pending_manual` includes review items with no automatic edit | Normal: they need manual template refactoring (e.g. role wrapping, structural change); distinguished by `editable=false` |
| Need to redeliver | Rerun `report`; if config/contracts/source changed, rerun the full `scan → fix → verify → report` chain—do not rerun report alone or it will disagree with the files |

## F. Self-Tests

```bash
python3 $SKILL/tests/test_engine.py
```

Coverage:
- ArkTS sample: multi-rule scan, no false hits on decorative image/correct grouping, `fix --apply` (safe), static `verify`, `report`, contract override, config labels/state copy/waivers, dynamic label patch;
- Cangjie sample: no-paren child blocks, trailing-block `onClick`, `@r` resources, `@Builder`, dynamic `if/else` patch, `--include-review` merged modifiers, rescan + build command verification;
- Synthetic dynamic dual trees: 7 original + 4 new runtime rules, screen reader floating-window detection, before/after comparison, missing-manifest error, screen-reader-off notes;
- Utilities: tree filtering/flattening/bounds, multiset comparison, stable fingerprint semantics.

## G. v2 Advanced Feature Troubleshooting

| Symptom | Cause | Action |
|---|---|---|
| `explain` output lacks "Fix plan/edits" | Only `scan` ran; no `fixes/fixes.json` yet | Run a dry-run `fix` (does not modify source) then `explain`; or read only "Fix candidate" params |
| `explain` finds no match | Query is not a full rule id/fingerprint and substring does not match rule/file/message | Use `finding_fingerprint` from `fixes/fixes.json`, or a rule id; raise `--limit` |
| Some same-rule items remain after `--rule A11Y-NAME-009` | If multiple findings of the rule exist, all are selected as expected; remaining ones with `editable=false` (e.g. add_role has no automatic edit) need manual template work | Check `editable`/`edits` in `fixes/fixes.json`; handle review/manual separately |
| `--include-review --rule X` changed nothing | The rule's findings are `manual`/non-editable (ROLE-001, CUSTOM-001, GROUP-004, ROLE-002), or already applied/waived | Confirm `safety/editable` with `explain`; refactor manually per template |
| After `rollback`, report still shows resolved | Verification/report not rerun after rollback | Rerun `scan → verify → report`; `fixes.json` is rebuilt by a new `fix` |
| `rollback --backup` not found | Relative name not under `fixes/backups/`, or apply never ran/backup deleted | Check `fixes/fixes.json.last_apply.backup_dir` or `ls fixes/backups/`; pass the directory name or absolute path |
| Inline `a11y-ignore` has no effect | Comment not on the component start line or the line above; wrong rule id; `-next-line` separated by blank/other code; hitting a dynamic rule | Inspect `ir.json.suppressions` (line/mode/rule); put the comment directly above the declaration; dynamic issues cannot be waived via source comments |
| Inline `*` waived all issues on a line | Wildcard applies to every rule on that component start line | Use a specific rule ID; waivers must stay traceable (`waiver.reason` is kept) |
| `disabled_rules` active but the rule still appears in appendix | Appendix A lists rule catalog metadata, not findings | Check `current_findings.json.stats.disabled_rules` and `skipped_by_disabled_rules`; explain the disabling reason in report/PR |
| Weighted score changes after `severity_overrides` | Metrics use overridden severities | Expected; pin `.a11y-audit.json` for team baselines and record it in the report |
| Many `undetermined` in contract conformance | Touch dimensions, custom state, description/announce are not statically provable; or clickable container ungrouped | Check `reason` in `contract_conformance.json`; hybrid `analyze`/`verify` adds runtime evidence; clarify business decisions via contract overrides/waivers |
| `unreachable_registered_pages` flags a reachable page | Routes built dynamically, server/push, system back stack, or Navigation name jumps not statically resolved | Heuristic boundary; confirm manually and note in report, or extend `navigation_targets` extraction (with tests) |
| Semantic diff shows removed+added for rename/component swap | Component type changed (Image→Button, Text→Button wrapper) are different nodes; or large declaration reordering misaligns positional matching | Confirm against `fixes/backups/<ts>/*.diff`; add `.id()` to key controls for stable matching in new baselines |
| Semantic diff shows `changed` but rule counts unchanged | Fix changed modifiers/attributes without clearing rule hits (e.g. changed accessibilityText copy but other rules remain) | Judge completion by rules remaining/new; semantic diff explains what changed |
| `report.html` blank/empty table | Browser disabled inline JS (filter script will not run, but table should still display); or all findings waived | Use `report.md`; HTML has no network dependencies—if still broken check file encoding/size |
| SARIF has no line numbers for dynamic issues in code scanning | Dynamic finding has no source mapping (`file=null`); SARIF only writes logicalLocations | Add `.id()` to controls or let `analyze` map to static nodes and regenerate; unmapped dynamic items still appear in properties/logicalLocations |
