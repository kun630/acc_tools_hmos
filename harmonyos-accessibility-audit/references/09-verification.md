# 09 · Verification

Implementation: `scripts/a11y_engine/pipeline.py` (`compare_findings` / `run_verify`); command: `verify`; outputs: `verification.json`, `semantic_diff.json`.

## 1. Goals

Answer three questions with evidence:
1. Did applied fixes make the corresponding static rule hits disappear?
2. Were new static issues introduced (especially critical/serious)?
3. In hybrid mode, did the real runtime accessibility tree improve (same-business-path replay) with no new runtime issues, and does the code still build?

## 2. Static Verification

`verify` steps:
1. Read `static/baseline_findings.json` (stored on first `scan`; repeated rescans from `fix` never overwrite it);
2. Run the full static scan again (IR → contracts → rules), writing `static/current_findings.json` and `static/ir.json`;
3. Compare with `compare_findings(before, after)` (ignoring `status=waived` items).

### 2.1 Comparison Key: stable `rule_key`

- Static `rule_key = rule | file | component | icon token | contract facet` (no name, line number, or fix type);
- `fingerprint = rule_key#index` (numbered by source order when a key has multiple entries);
- `compare_findings` compares **multisets of `rule_key`**:
  - `resolved`: present in baseline but fewer in current (entries taken from baseline);
  - `remaining`: still present in current within baseline count (entries taken from current);
  - `new`: current count exceeds baseline (entries taken from current).

**Why not line numbers/names**: fixing `.accessibilityText(...)` changes the name (e.g. `Play` → dynamic `<dynamic>`), and inserted lines shift line numbers; a fingerprint containing those would falsely count the same issue as "resolved + new". With stable `rule_key`:
- Renames/line shifts → still `remaining` (correct);
- Fixing reduces rule hits for that file/component → counts move into `resolved`;
- Adding a same-kind issue in the same file/component while the count stays unchanged shows as `remaining`, not `new` (known limitation of multiset comparison; for instance fixing one NAME-006 on Image and adding another keeps the count). Use manual confirmation and evidence to catch this; if finer granularity is needed, add a source anchor to the fingerprint and establish a fresh baseline.

### 2.2 Static Verification Fields

```json
{
  "static": {
    "resolved": [{"fingerprint": "...", "rule_key": "...", "rule": "A11Y-LEVEL-001", "file": "...", "line": 45}],
    "remaining": [ ... ],
    "new": [ ... ],
    "before_count": 26,
    "after_count": 25
  },
  "summary": {
    "resolved_static": 1,
    "remaining_static": 25,
    "new_static": 0,
    "remaining_critical_serious_static": 13,
    "new_critical_serious_static": 0,
    "static_verification_passed": true
  }
}
```

- `static_verification_passed = (new_critical_serious_static == 0)`: only requires no new critical/serious findings; `remaining` critical/serious items are usually unresolved `manual`/`review` items and must be listed in the report and human checklist—they do not mean "accepted".
- `verify --strict` exits non-zero on: new critical/serious static findings, build failure, dynamic verification failure, or new dynamic findings.

## 3. Dynamic Verification (Hybrid Mode Only)

Triggered when `verify` receives `--path` or `dynamic/business_path.json` exists and is readable.

Steps:
1. Read dynamic baseline `dynamic/baseline_dynamic.json` (fallback `dynamic/dynamic_findings.json`);
2. `capture` with the **same path file** relaunches the app, replays every step and captures dual trees into `dynamic_after/` (also writes manifest and a business_path copy);
3. If capture `status != ok`: `verification.dynamic = {attempted: true, ok: false, error: ...}`—**not a pass**;
4. `analyze_dynamic(subdir="dynamic_after")` computes runtime findings and compares with the dynamic baseline (key: `rule_key` = `dyn|rule|step_id|component|page`, excluding names/lines/bounds);
5. Write `dynamic_after/dynamic_findings.json` without overwriting `dynamic/dynamic_findings.json` (baseline preserved).

### 3.1 Dynamic Verification Fields

```json
{
  "dynamic": {
    "attempted": true,
    "ok": true,
    "resolved": [ ... ],
    "remaining": [ ... ],
    "new": [ ... ],
    "before_count": 14,
    "after_count": 4,
    "manifest": ".../dynamic_after/manifest.json",
    "notes": ["A screen-reader floating navigation window was detected...", "..."]
  }
}
```

Pass criteria (report / `--strict`):
- `ok == true`;
- `new_dynamic == 0` (`summary.dynamic_verification_passed`);
- Every step in the capture manifest has `success=true` and each snapshot `app_foreground=true` (any capture step failure means status != ok; `app_foreground=false` is a warning not an automatic fail, but the snapshot is exposed in analysis/report for manual review).

When dynamic verification fails/is skipped, `summary.resolved_dynamic/remaining_dynamic/new_dynamic` are `null`; the report states "incomplete/not executed" and must not be treated as passed.

## 4. Build Verification

- `verify --build-cmd "<command>"` or `.a11y-audit.json` `build_cmd`;
- Runs in the project root (`shell=True`, inherited env), timeout 900s, captures the last 6000 chars of stdout/stderr; `returncode==0` passes; recorded in `verification.build` (`cmd`, `returncode`, `ok`, `output_tail`, `summary`);
- Example commands (adapt to actual project scripts):
  - ArkTS: `hvigorw assembleHap --mode module -p product=default -p buildMode=debug --no-daemon`
  - Cangjie: use the project's own hvigor/build script (e.g. `hvigorw assembleHap ...`) or the team's CI command;
  - Minimum: the engine's bracket/quote sanity check runs during `fix --apply`, but it is **not** a compile check.
- Without a command: the report states "compile check not executed" as an unverified item; never imply compilation passed.

## 5. How Report/Annotations Consume Verification

- `merge_out` reads `verification.json`, annotates current static findings with `verification_status` (remaining/new; resolved items are no longer in the current file) and `dynamic_evidence` (runtime evidence for the same node);
- `report.md` section 1 lists counts and pass flags; section 5 shows each static finding's verification status; section 8 lists resolved/remaining/new details, dynamic results, build result and error output; section 9 lists unverified items;
- `human_confirmation.md` lists only findings **still present** (remaining/new after verification; all current open items if not verified), plus regression spot-checks for applied safe fixes;
- `report.json` includes `verification.summary` and counts.

## 6. Rollback and Rerun

- If an apply goes wrong: `fixes/backups/<timestamp>/` holds pre-change files and diffs; restore the files and rerun `scan` (`fix`/`verify` rescan automatically).
- Re-running `fix --apply` needs no manual cleanup: `fix` rescans each time; backup dirs are timestamp-isolated.
- Re-running `verify` overwrites `verification.json` and `dynamic_after/`, while static baseline `static/baseline_findings.json` and dynamic baseline `dynamic/baseline_dynamic.json` stay unchanged; for a completely fresh baseline, use a new `--out` directory and rerun `scan`/`capture`.
- After fixing `manual` items (e.g. adding business names to config/contracts), rerun `scan → fix → verify → report` so the report/checklist reflects the latest state.

## 7. v2: Semantic IR Diff and Quantitative Metrics

### 7.1 Semantic changes (`semantic_diff.json`)
`verify` also compares `static/baseline_ir.json` (stored on first scan) with current IR:
- Matching: identifiers `.id()/.key()` within the same file/component (`match=identifier`), remaining nodes paired by line order (`match=positional`);
- Compared fields: name/name_origin, accessibilityText(raw/value/dynamic), accessibilityDescription, accessibilityLevel, accessibilityGroup, accessibilityRole, checked/selected, virtual_node, role_inferred, needs_role_declaration, click_like, modifiers set, width/height/fontSize/fontColor/opacity, identifiers, navigation_targets;
- Output: `changed` (with `changes: [{field,before,after}]` and `a11y_fields`), `added`, `removed`, `summary`;
- `verification.json.semantic_diff` stores the summary, report section 8.1 lists details, HTML dashboard shows it (see `13-advanced-features.md`).
- Purpose: confirm fixes changed semantics as intended (e.g. accessibilityLevel no→yes, added accessibilityText) and catch unintended changes (e.g. a node's click_like/role accidentally changed).

### 7.2 Contract conformance
Every scan (including rescans inside `fix` and `verify`) recomputes `static/contract_conformance.json`: obligations hit by static findings for the matching facet are `unmet`; others derive `met/undetermined` from IR (touch dimensions, custom-drawn state etc. are `undetermined` when not statically provable). Report section 4.1 and HTML show the rate and unmet obligations.

### 7.3 Quantitative metrics (`report.json.metrics`)
- Weights: critical=10 / serious=5 / moderate=2 / minor=1;
- `initial_weight` = baseline static + dynamic active finding weights; `remaining_weight` = current static + current dynamic (prefers `dynamic_after` after verification) active weights;
- `weighted_remediation_score = max(0, round(100 * (1 - remaining_weight / initial_weight)))` (100 when initial weight is 0);
- With verification: `resolution_rate_percent = resolved_total / initial_total * 100` (resolved_total = static resolved + dynamic resolved if dynamic succeeded);
- This score is **not a compliance certification**; it sits alongside `static_verification_passed` / `dynamic_verification_passed` / `build.ok` and cannot replace them.

### 7.4 Pass conditions that still apply (unchanged)
- Static: `new_static == 0` and `new_critical_serious_static == 0`;
- Dynamic: `dynamic.ok == true` and `new_dynamic == 0`, plus any `app_foreground=false` snapshot needs manual review;
- Build (if executed): `build.ok == true`;
- Manual confirmation items reviewed one by one (`human_confirmation.md`).
