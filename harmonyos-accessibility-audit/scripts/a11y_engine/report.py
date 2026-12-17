"""Deliverable generation: report.md, report.json, human_confirmation.md."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import SCHEMA_VERSION, __version__
from .rules import RULES
from .dynamic import DYN_RULES
from .exports import build_sarif, generate_html
from .util import (SEVERITY_LABEL, dedupe_preserve, load_json, now_iso, save_json, severity_rank,
                   truncate, write_text)

SEV_ORDER = {"critical": 0, "serious": 1, "moderate": 2, "minor": 3, "info": 4}


def _esc(v: Any) -> str:
    return str(v if v is not None else "").replace("|", "\\|").replace("\n", " ")


def _sev(sev: str) -> str:
    return f"{SEVERITY_LABEL.get(sev, sev)} ({sev})"


def _load(out: Path, rel: str, default: Any = None) -> Any:
    v = load_json(out / rel, None)
    return v if v is not None else default


def _active(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [f for f in items if f.get("status") != "waived"]


def _sorted(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return sorted(items, key=lambda f: (SEV_ORDER.get(f.get("severity", "minor"), 9),
                                        f.get("file") or "", f.get("line") or 0,
                                        f.get("step_index") or 0, f["rule"]))


def _mode(profile: Dict[str, Any], manifest: Optional[Dict[str, Any]]) -> Tuple[str, str]:
    if manifest and isinstance(manifest.get("path_plan"), dict) and manifest.get("path_plan", {}).get("steps"):
        return "hybrid", "The user provided an in-app business path (tap/input/swipe steps); static scan plus on-device dynamic capture were executed."
    if manifest and manifest.get("path_plan"):
        return "hybrid", "A business path file exists but contains no executable steps."
    return "static", "No in-app business path was provided; static mode ran (source semantics scan and fixes only)."


def _initial_counts(out: Path, static_baseline: List[Dict[str, Any]], dyn_baseline: List[Dict[str, Any]]) -> Dict[str, Any]:
    s = _active(static_baseline)
    d = _active(dyn_baseline)
    return {
        "static": len(s), "static_by_severity": _sev_count(s),
        "dynamic": len(d), "dynamic_by_severity": _sev_count(d),
        "total_unique_hint": len(s) + len(d),
    }


def _sev_count(items: List[Dict[str, Any]]) -> Dict[str, int]:
    out = {"critical": 0, "serious": 0, "moderate": 0, "minor": 0, "info": 0}
    for f in items:
        if f.get("status") == "waived":
            continue
        sev = f.get("severity", "minor")
        out[sev] = out.get(sev, 0) + 1
    return out


_SEV_WEIGHT = {"critical": 10, "serious": 5, "moderate": 2, "minor": 1, "info": 0}


def _weighted(counts: Dict[str, int]) -> int:
    return sum(_SEV_WEIGHT.get(k, 0) * int(v or 0) for k, v in counts.items())


def _metrics(init_counts: Dict[str, Any], cur_counts: Dict[str, Any],
             verification: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    init_all = {"critical": 0, "serious": 0, "moderate": 0, "minor": 0}
    for src in ("static_by_severity", "dynamic_by_severity"):
        for k, v in (init_counts.get(src) or {}).items():
            if k in init_all:
                init_all[k] += int(v or 0)
    cur_all = {"critical": 0, "serious": 0, "moderate": 0, "minor": 0}
    for src in ("static_by_severity", "dynamic_by_severity"):
        for k, v in (cur_counts.get(src) or {}).items():
            if k in cur_all:
                cur_all[k] += int(v or 0)
    w_init, w_cur = _weighted(init_all), _weighted(cur_all)
    score = 100 if w_init == 0 else max(0, int(round(100.0 * (1.0 - w_cur / float(w_init)))))
    initial_total = int(init_counts.get("static", 0)) + int(init_counts.get("dynamic", 0))
    resolved_total = None
    resolution_rate = None
    if verification:
        s = verification.get("summary", {})
        resolved_total = int(s.get("resolved_static", 0) or 0) + int(s.get("resolved_dynamic", 0) or 0)
        if initial_total > 0:
            resolution_rate = round(100.0 * resolved_total / initial_total, 1)
    return {
        "weight_rule": "critical=10, serious=5, moderate=2, minor=1",
        "initial_weight": w_init, "remaining_weight": w_cur,
        "weighted_remediation_score": score,
        "note": "Weighted remediation score is for comparison across runs/versions only; it is not a compliance certification. Human confirmation and unverified items still apply.",
        "initial_total": initial_total,
        "resolved_total": resolved_total,
        "resolution_rate_percent": resolution_rate,
    }


def _expected_for(f: Dict[str, Any]) -> str:
    rule = f["rule"]
    params = (f.get("fix") or {}).get("params") or {}
    label = params.get("label") or (f.get("name") if f.get("name") not in (None, "<dynamic>") else None)
    t, fa = params.get("true_label"), params.get("false_label")
    m: Dict[str, str] = {
        "A11Y-NAME-001": f"When the control is focused the screen reader announces a specific business label{' \"' + str(label) + '\"' if label else ' (label to be confirmed by the business)'}, followed by the control type (e.g. \"button\"); it must not announce an icon file name or just \"button\".",
        "A11Y-DYN-NAME-001": "The clickable node in the accessibility tree has a non-empty accessible name; focusing it announces \"name + control type\".",
        "A11Y-NAME-002": "Meaningful image: focusing it announces a description of its content. Purely decorative image: with accessibilityLevel('no') focus never lands on it.",
        "A11Y-NAME-003": "Focusing the input announces its business label (e.g. \"Phone number, text field\") instead of an unnamed input.",
        "A11Y-NAME-004": "Focusing the input announces a persistent business label; after typing, when the placeholder disappears, the field's purpose is still clear.",
        "A11Y-NAME-005": "The announced name contains no control-type words (\"button\", \"image\") or interaction instructions (\"double tap to open\"); nothing is duplicated with the hints the screen reader appends.",
        "A11Y-DYN-NAME-002": "The runtime announced name contains no control-type words or interaction instructions and is not announced redundantly.",
        "A11Y-NAME-006": (f"After the state change the announced name changes too: true → \"{t}\", false → \"{fa}\"; the user can clearly tell the current state before and after toggling."
                           if t and fa else "After toggling, the announced name or state information changes so the user can hear which state is active."),
        "A11Y-NAME-007": f"Focusing announces a stable primary name{' \"' + str(label) + '\"' if label else ''}; description is used only as supplementary information.",
        "A11Y-NAME-008": "After switching the system/app language, confirm this accessibility text is localized too; no hard-coded string inconsistent with the UI language remains.",
        "A11Y-ROLE-001": "Focusing announces the control as a \"button\" (or the appropriate interactive role) and hints that it can be double-tapped; double-tapping runs the original click handler.",
        "A11Y-DYN-ROLE-001": "The node is no longer exposed as a clickable Image/Text/Container; the screen reader announces an interactive role such as \"button\".",
        "A11Y-STATE-001": "After toggling, the screen reader announces \"checked/unchecked\" or \"on/off\" (and similar) states; users do not need to rely on color.",
        "A11Y-STATE-002": "In the disabled state the screen reader announces \"unavailable/disabled\" and double-tap does not run the click handler; in the enabled state it is clickable again.",
        "A11Y-LEVEL-001": "Touch exploration/swipe focus can reach the control; focusing announces its name and double-tap runs the original action.",
        "A11Y-LEVEL-002": "Interactive children under the grouped container reappear in the accessibility tree and can be focused and activated by double-tap.",
        "A11Y-LEVEL-003": "Swipe focus passing over this text announces its content; screen reader users get the same information as sighted users.",
        "A11Y-DYN-EXPOSE-001": "This clickable control has a corresponding focusable node in the accessibility tree and can be discovered and activated by touch exploration.",
        "A11Y-GROUP-001": "Focusing the group announces the complete merged text; no silent or empty announcement occurs.",
        "A11Y-GROUP-002": "The whole card is a single focus stop, announces the merged text and double-tap triggers the card click; inner texts are no longer focused individually.",
        "A11Y-DYN-DUP-001": "The information is announced only once during one swipe traversal; parent and child do not repeat the same content.",
        "A11Y-GROUP-003": "Focus behavior inside the grouped container is consistent: focus stays at the group level (or on explicitly exposed children per design), with no lost or duplicated focus.",
        "A11Y-GROUP-004": "Every interactive control inside the group can be focused and double-tap activated individually by the screen reader.",
        "A11Y-SIZE-001": "The clickable hit area is at least 48x48vp; taps near the icon edge still trigger it, and the visual size is not forcibly enlarged/deformed.",
        "A11Y-DYN-SIZE-001": "After conversion, the runtime hit area is at least 48x48vp (or is extended with padding/responseRegion), making it easy to tap.",
        "A11Y-CONTRAST-001": "The text/background contrast reaches at least 4.5:1 (3:1 for large text), clearly legible in low light or with low vision.",
        "A11Y-FONT-001": "The font size is at least 12fp (14fp recommended for body text); with enlarged system fonts text is neither clipped nor overlapping.",
        "A11Y-DYN-ORDER-001": "Swiping from the top to the bottom of the page, focus order matches the visual order (top-to-bottom, left-to-right) without jumping.",
        "A11Y-NAME-009": f"The announced name contains the visible text{' \"' + str(params.get('new')) + '\"' if params.get('new') else ''}, so voice control users speaking the visible label can hit this control.",
        "A11Y-DYN-NAME-004": "The runtime announced name contains the visible text, so users speaking the visible label can hit this control.",
        "A11Y-NAME-010": "The name is announced only once on focus; a description identical to the name is no longer repeated. Any remaining description adds extra information.",
        "A11Y-ROLE-002": "Parent and child are no longer both clickable; every interactive control can be focused and double-tap activated independently, and taps do not accidentally trigger parent or child logic.",
        "A11Y-CUSTOM-001": "The screen reader can perceive the custom-drawn/embedded region's content and actions (via accessibilityVirtualNode or accessibilityText/Description); no blank or meaningless announcement occurs.",
        "A11Y-PROGRESS-001": "Focusing the progress/loading control announces the loading state or completion ratio (e.g. \"Loading\", \"60% downloaded\"); changes of state can be heard.",
        "A11Y-FONT-002": "Text remains fully visible under large system fonts and long copy—no clipping and no overlap with adjacent elements.",
        "A11Y-DYN-OVERLAP-001": "The two clickable hit areas no longer overlap; tapping each area triggers only its own control, with no mis-taps or focus contention.",
        "A11Y-DYN-AMBIGUOUS-001": "Each same-named control has a distinguishable announced name or description (including list-item/object context), so screen reader users can tell what each one does.",
        "A11Y-DYN-NAME-003": "The primary name comes from accessibilityText or display text; focusing announces the primary name first and description only as supplementary info.",
    }
    return m.get(rule, "After the fix this accessibility issue no longer reproduces and the screen reader can perceive and operate the UI correctly.")


def _issue_text(f: Dict[str, Any]) -> str:
    msg = f.get("message") or f.get("title") or ""
    if f.get("source") == "dynamic":
        return msg
    return msg


def build_human_items(out: Path, current_static: List[Dict[str, Any]], current_dyn: List[Dict[str, Any]],
                      verification: Optional[Dict[str, Any]], contracts_model: Dict[str, Any],
                      fixes_plan: Optional[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    # Determine active findings after latest verification (if any)
    st = list(current_static)
    dy = list(current_dyn)
    if verification:
        st_cmp = verification.get("static") or {}
        keep_s = {x.get("fingerprint") for x in (st_cmp.get("remaining", []) + st_cmp.get("new", []))}
        if st_cmp:
            by_fp = {f.get("fingerprint"): f for f in st}
            st = [by_fp[k] for k in keep_s if k in by_fp]
        d_cmp = verification.get("dynamic") or {}
        if d_cmp.get("ok"):
            keep_d = {x.get("fingerprint") for x in (d_cmp.get("remaining", []) + d_cmp.get("new", []))}
            by_fp = {f.get("fingerprint"): f for f in dy}
            dy = [by_fp[k] for k in keep_d if k in by_fp]
    st = [f for f in st if f.get("status") != "waived"]
    dy = [f for f in dy if f.get("status") != "waived"]

    cidx = {c.get("source_node_id"): c for c in contracts_model.get("contracts", []) if c.get("source_node_id")}
    groups: Dict[Tuple, Dict[str, Any]] = {}

    def add_item(f: Dict[str, Any]) -> None:
        src = f.get("source") or "static"
        c = cidx.get(f.get("node_id")) if src == "static" else None
        rn = f.get("runtime_node") or {}
        if src == "dynamic":
            page = f.get("page") or f.get("step_label") or "Unknown page"
            key = ("dynamic", f.get("step_id"), f.get("component"), tuple(rn.get("bounds_raw") or ()) if isinstance(rn.get("bounds_raw"), list) else rn.get("bounds_raw"), f.get("name"))
            path = f.get("trigger_path") or ["Launch the app", f"Navigate/interact to \"{page}\""]
            state = f"Dynamic capture step {f.get('step_label')} (page: {page}; step_id: {f.get('step_id')})"
            evidence = f"Runtime accessibility node {rn.get('type')} bounds={rn.get('bounds_raw')} id={rn.get('accessibilityId')}"
            if f.get("file"):
                evidence += f"; mapped source {f.get('file')}:{f.get('line')}"
        else:
            page = f.get("page") or (Path(f.get("file") or "").stem) or "Unknown page"
            key = ("static", f.get("file"), f.get("node_id"), f.get("component"), f.get("name"))
            path = (c or {}).get("trigger_path") or ["Launch the app", f"Open the \"{page}\" page ({f.get('file')})",
                                                     f"Move screen reader focus to \"{f.get('name') or f.get('component')}\" (around line {f.get('line')})"]
            state = f"Page {page} (source {f.get('file')}:{f.get('line')}, scope={f.get('scope')})"
            evidence = f"Source {f.get('file')}:{f.get('line')}; node {f.get('node_id')} {f.get('path')}"
            if c:
                evidence += f"; contract {c['id']}"
        item = groups.get(key)
        if not item:
            item = {
                "page": page, "source": src, "state": state, "trigger_path": path,
                "component": f.get("component"), "name": f.get("name"),
                "severity": f.get("severity", "minor"),
                "issues": [], "expected": [], "evidence": [],
                "findings": [], "step_id": f.get("step_id"),
            }
            groups[key] = item
        item["severity"] = min([item["severity"], f.get("severity", "minor")], key=lambda s: SEV_ORDER.get(s, 9))
        item["issues"] = dedupe_preserve(item["issues"] + [_issue_text(f)])
        exp = _expected_for(f)
        item["expected"] = dedupe_preserve(item["expected"] + [exp])
        item["evidence"] = dedupe_preserve(item["evidence"] + [evidence])
        item["findings"].append({"rule": f["rule"], "title": f.get("title"), "fingerprint": f.get("fingerprint")})
        if len(path) > len(item["trigger_path"]):
            item["trigger_path"] = path

    for f in _sorted(st + dy):
        add_item(f)

    items = sorted(groups.values(), key=lambda it: (SEV_ORDER.get(it["severity"], 9), it["page"], it["state"]))
    for i, it in enumerate(items, start=1):
        it["id"] = f"HC-{i:03d}"

    # Regression checks for applied fixes (even when resolved)
    regressions = []
    if fixes_plan:
        for p in fixes_plan.get("findings", []):
            if not p.get("applied"):
                continue
            regressions.append({
                "rule": p.get("rule"), "title": p.get("title"), "file": p.get("file"),
                "line": p.get("line"), "summary": p.get("summary"), "severity": p.get("severity"),
            })
    return items, regressions


def render_human_confirmation(profile: Dict[str, Any], mode: str, manifest: Optional[Dict[str, Any]],
                              items: List[Dict[str, Any]], regressions: List[Dict[str, Any]],
                              contracts_model: Dict[str, Any], verification: Optional[Dict[str, Any]]) -> str:
    lang = {"arkts": "ArkTS", "cangjie": "Cangjie", "mixed": "ArkTS + Cangjie (mixed)"}.get(profile.get("language"), profile.get("language"))
    lines = [
        "# Human Confirmation Checklist",
        "",
        "> Audience: walkthrough / acceptance testers (verify each item on a physical device or emulator with the screen reader enabled).",
        f"> Project: `{profile.get('bundle_name')}` ({lang}, API {profile.get('api_version')}); mode: {mode}; "
        f"generated at: {now_iso()}",
        "",
    ]
    sr_note = None
    if manifest:
        sr = None
        for ent in manifest.get("steps", []):
            snap = ent.get("snapshot") or {}
            if snap.get("screen_reader"):
                sr = snap["screen_reader"]
                break
        if sr:
            sr_note = sr
    if mode == "hybrid":
        if sr_note and not sr_note.get("screen_reader_active"):
            lines.append("**Environment note**: During dynamic capture no screen-reader floating navigation window was detected, so the screen reader is considered not active. "
                         "The `dumpLayout -i` semantic tree is still valid, but the expected spoken behavior below must be confirmed manually after enabling the screen reader on the device. "
                         "This tool never changes device accessibility settings automatically.")
        else:
            lines.append("**Environment note**: A screen-reader floating navigation window was detected during dynamic capture (screen reader active). The `focused` field reflects only the window/input focus chain; "
                         "during manual confirmation rely on actual spoken audio and focus movement.")
        lines.append("")
    else:
        lines += [
            "**Environment note**: This run used static mode; no business path was executed on a device. The trigger paths below are inferred from source pages/contracts. "
            "Follow the check steps manually on a device. For automated dynamic verification, provide an in-app business path and rerun in hybrid mode.",
            "",
        ]
    lines += [
        "## How to Use",
        "",
        "1. Manually enable the screen reader on the device (Settings → Accessibility features → Screen reader). Do not change system settings through this tool.",
        "2. Follow each item's Trigger Path to reach the page/state. In static mode the path is inferred from source; adjust to match the actual on-screen copy.",
        "3. Swipe with one finger to move screen reader focus to the target control and listen to the announced name/role/state; double-tap to activate and observe the result.",
        "4. Tick the result as Pass/Fail and record notes. For failures, keep evidence (screenshots/screen recording or hilog) and feed it back into the report.",
        "",
        f"## Overview ({len(items)} items to confirm)",
        "",
    ]
    if items:
        lines += ["| ID | Priority | Page/Step | Issue | Related rules |", "|---|---|---|---|---|"]
        for it in items:
            rules = ", ".join(dedupe_preserve(f["rule"] for f in it["findings"]))
            lines.append(f"| {it['id']} | {_sev(it['severity'])} | {_esc(it['page'])} | "
                         f"{_esc(truncate(it['issues'][0], 60))} | {rules} |")
    else:
        lines.append("There are currently no accessibility issues awaiting human confirmation (all findings are fixed/closed or waived). Spot-check the fixed items under Regression Checks below.")
    lines.append("")

    # group by page preserving order
    by_page: Dict[str, List[Dict[str, Any]]] = {}
    for it in items:
        by_page.setdefault(it["page"], []).append(it)
    for page, pitems in by_page.items():
        lines += [f"## Page / Scenario: {page}", ""]
        for it in pitems:
            lines += [
                f"### {it['id']} [{_sev(it['severity'])}] {it['page']} — {it.get('name') or it.get('component') or 'page control'}",
                "",
                f"- **Page / current state**: {it['state']}",
                f"- **Trigger path**: {' → '.join(it['trigger_path'])}",
                "- **Issue(s) / possible problems**:",
            ]
            for iss in it["issues"]:
                lines.append(f"  - {iss}")
            lines.append("- **Expected result**:")
            for exp in it["expected"]:
                lines.append(f"  - {exp}")
            lines += [
                "- **Check steps**:",
                "  1. Confirm the screen reader is manually enabled on the device and follow the trigger path to the page/state above.",
                "  2. Swipe with one finger to move focus to the target control and record the actual announced name, role, state and order.",
                "  3. Double-tap to activate (or perform the corresponding action) and confirm the function matches expectations and state announcements update accordingly.",
                "  4. Judge each item against the Expected result above.",
                f"- **Evidence**: {'; '.join(it['evidence'])}",
                "- **Verification result**: `[ ] Pass`  `[ ] Fail`  `[ ] Blocked / cannot verify`   Notes: ________________",
                "",
            ]
    if regressions:
        lines += [
            "## Regression Checks: Spot-check Applied Auto-Fixes",
            "",
            "The following fixes were applied by the tool and passed static rescanning. Spot-check them on a device with the screen reader enabled to confirm no visual/interaction regression.",
            "",
            "| # | Rule | Location | Fix applied | Confirm | Result |",
            "|---|---|---|---|---|---|",
        ]
        for i, r in enumerate(regressions[:40], start=1):
            lines.append(f"| R-{i:02d} | {r['rule']} {_esc(r['title'])} | {_esc(r['file'])}:{r['line']} | "
                         f"{_esc(truncate(r['summary'], 60))} | Announcement/role/interaction unchanged and correct | `[ ] Pass` `[ ] Fail` |")
        lines.append("")
    # contract confirmation
    inferred = [c for c in contracts_model.get("contracts", []) if c.get("status") == "inferred"]
    lines += [
        "## Semantic Contract Confirmation (optional but recommended)",
        "",
        f"This run derived {len(contracts_model.get('contracts', []))} semantic contracts, of which {len(inferred)} are still `inferred` (auto-derived). "
        "To pin business semantics (e.g. the exact announcement for a button, whether an image is purely decorative), copy "
        "`contracts/contracts.overrides.template.json` to `.a11y-audit/contracts.json` in the project root, "
        "fill in `expect.value` and `status: confirmed`, and rerun the scan. Confirmed contract expectations feed rule evaluation and fix suggestions.",
        "",
    ]
    if inferred:
        lines += ["| Contract | Page | Component | Intent | Inferred label | Trigger path | Status |", "|---|---|---|---|---|---|---|"]
        for c in inferred[:30]:
            lines.append(f"| {c['id']} | {_esc(c.get('page'))} | {c.get('component')} | {_esc(truncate(c.get('intent'), 40))} | "
                         f"{_esc(c.get('label_hint'))} | {_esc(truncate(' → '.join(c.get('trigger_path') or []) or '(not linked to a business path)', 50))} | {c.get('status')} |")
        if len(inferred) > 30:
            lines.append(f"| … | {len(inferred) - 30} more in `static/contracts.json` | | | | | |")
    lines.append("")
    if verification:
        lines += [
            "## Verification Status Notes",
            "",
            f"- Static verification: {verification.get('summary', {}).get('resolved_static', 0)} resolved, "
            f"{verification.get('summary', {}).get('remaining_static', 0)} remaining, {verification.get('summary', {}).get('new_static', 0)} new.",
        ]
        if verification.get("dynamic", {}).get("ok"):
            lines.append(f"- Dynamic verification: {verification['summary'].get('resolved_dynamic', 0)} resolved, "
                         f"{verification['summary'].get('remaining_dynamic', 0)} remaining, "
                         f"{verification['summary'].get('new_dynamic', 0)} new.")
        elif verification.get("dynamic", {}).get("attempted"):
            lines.append(f"- Dynamic verification incomplete: {verification['dynamic'].get('error')}")
        b = verification.get("build")
        if b is not None:
            lines.append(f"- Build/check: {b.get('summary')} (`{b.get('cmd')}`)")
        lines.append("")
    return "\n".join(lines) + "\n"


def generate_report(project_dir: str, out_dir: str, profile: Dict[str, Any]) -> Dict[str, Any]:
    project = Path(project_dir).resolve()
    out = Path(out_dir)
    static_cur = _load(out, "static/current_findings.json", {"findings": []})
    static_base = _load(out, "static/baseline_findings.json", static_cur)
    dyn_cur = _load(out, "dynamic/dynamic_findings.json", None)
    dyn_base = _load(out, "dynamic/baseline_dynamic.json", dyn_cur)
    dyn_after = _load(out, "dynamic_after/dynamic_findings.json", None)
    manifest = _load(out, "dynamic/manifest.json", None)
    manifest_after = _load(out, "dynamic_after/manifest.json", None)
    contracts = _load(out, "static/contracts.json", {"contracts": [], "stats": {}})
    fixes = _load(out, "fixes/fixes.json", {"findings": [], "summary": {}, "patches": []})
    verification = _load(out, "verification.json", None)
    merged = _load(out, "findings.json", {"static_findings": [], "dynamic_findings": []})
    ir = _load(out, "static/ir.json", {"stats": {}})
    conformance = _load(out, "static/contract_conformance.json", None)
    graph = _load(out, "static/navigation_graph.json", None)
    semantic_diff = _load(out, "semantic_diff.json", None)
    rollbacks = _load(out, "fixes/rollbacks.json", []) or []

    mode, mode_reason = _mode(profile, manifest)
    static_base_list = static_base.get("findings", [])
    static_cur_list = static_cur.get("findings", [])
    dyn_base_list = (dyn_base or {}).get("findings", [])
    dyn_cur_list = (dyn_after or dyn_cur or {}).get("findings", [])

    init_counts = _initial_counts(out, static_base_list, dyn_base_list)
    cur_counts = {
        "static": len(_active(static_cur_list)),
        "static_by_severity": _sev_count(static_cur_list),
        "dynamic": len(_active(dyn_cur_list)),
        "dynamic_by_severity": _sev_count(dyn_cur_list),
    }
    applied = [p for p in fixes.get("findings", []) if p.get("applied")]
    pending_review = [p for p in fixes.get("findings", []) if not p.get("applied") and p.get("safety") in ("review", "safe") and p.get("editable")]
    pending_manual = [p for p in fixes.get("findings", []) if not p.get("applied") and not p.get("editable")]
    metrics = _metrics(init_counts, cur_counts, verification)
    conf_sum = (conformance or {}).get("summary") or {}
    graph_sum = (graph or {}).get("summary") or {}
    diff_sum = ((verification or {}).get("semantic_diff") or {}) if verification else {}

    # human items
    hi = build_human_items(out, static_cur_list, dyn_cur_list, verification, contracts, fixes)
    if isinstance(hi, tuple):
        h_items, regressions = hi
    else:  # pragma: no cover
        h_items, regressions = hi, []

    lang = {"arkts": "ArkTS", "cangjie": "Cangjie", "mixed": "ArkTS + Cangjie (mixed)", "unknown": "Unknown"}.get(
        profile.get("language"), profile.get("language"))
    api = profile.get("api_version")
    caps = profile.get("capabilities") or {}

    lines: List[str] = []
    lines += [
        "# HarmonyOS Accessibility Audit & Remediation Report",
        "",
        f"- Project: `{profile.get('bundle_name')}` (root `{profile.get('project_root')}`)",
        f"- Language / compatible versions: {lang}; API {api if api is not None else 'unknown'}"
        f" (compatible={profile.get('compatible_sdk_version')}, compile={profile.get('compile_sdk_version')}, "
        f"target={profile.get('target_sdk_version')})",
        f"- SDK: `{profile.get('sdk', {}).get('path') or 'not found'}`; hdc: `{profile.get('sdk', {}).get('hdc', {}).get('path') or 'not found'}`",
        f"- Audit mode: **{mode}** — {mode_reason}",
        f"- Generated at: {now_iso()}; tool version: {__version__} (schema {SCHEMA_VERSION})",
        "",
        "## 1. Executive Summary",
        "",
    ]
    if verification:
        s = verification.get("summary", {})
        lines += [
            f"- Initial static findings (non-waived): **{init_counts['static']}** "
            f"(critical {init_counts['static_by_severity'].get('critical', 0)} / serious {init_counts['static_by_severity'].get('serious', 0)} / "
            f"moderate {init_counts['static_by_severity'].get('moderate', 0)} / minor {init_counts['static_by_severity'].get('minor', 0)}).",
        ]
        if mode == "hybrid":
            lines.append(f"- Initial dynamic findings: **{init_counts['dynamic']}** "
                         f"(critical {init_counts['dynamic_by_severity'].get('critical', 0)} / serious {init_counts['dynamic_by_severity'].get('serious', 0)} / "
                         f"moderate {init_counts['dynamic_by_severity'].get('moderate', 0)} / minor {init_counts['dynamic_by_severity'].get('minor', 0)}).")
        else:
            lines.append("- Dynamic findings: not executed (static mode).")
        lines += [
            f"- Auto-applied fixes: **{len(applied)}**; patches awaiting review: {len(pending_review)}; awaiting human decision/confirmation: {len(pending_manual)}.",
            f"- Verification: static resolved **{s.get('resolved_static', 0)}**, remaining **{s.get('remaining_static', 0)}**, "
            f"new **{s.get('new_static', 0)}**;",
        ]
        if verification.get("dynamic", {}).get("ok"):
            lines.append(f"  dynamic resolved **{s.get('resolved_dynamic', 0)}**, remaining **{s.get('remaining_dynamic', 0)}**, new **{s.get('new_dynamic', 0)}**.")
        elif verification.get("dynamic", {}).get("attempted"):
            lines.append(f"  dynamic verification incomplete: {verification['dynamic'].get('error')}.")
        else:
            lines.append("  dynamic verification not executed (static mode).")
        if verification.get("build") is not None:
            lines.append(f"- Build/check: **{verification['build'].get('summary')}** (`{verification['build'].get('cmd')}`).")
        lines.append(f"- Final items for human confirmation: **{len(h_items)}** (see [human_confirmation.md](human_confirmation.md)).")
    else:
        lines += [
            f"- Current static findings (non-waived): **{cur_counts['static']}** "
            f"(critical {cur_counts['static_by_severity'].get('critical', 0)} / serious {cur_counts['static_by_severity'].get('serious', 0)} / "
            f"moderate {cur_counts['static_by_severity'].get('moderate', 0)} / minor {cur_counts['static_by_severity'].get('minor', 0)}).",
            f"- Current dynamic findings: **{cur_counts['dynamic']}**." if mode == "hybrid" else "- Dynamic findings: not executed (static mode).",
            f"- Auto-applied fixes: **{len(applied)}**; patches awaiting review: {len(pending_review)}; awaiting human decision: {len(pending_manual)}.",
            "- Verification: **`verify` has not been run yet**; fixes have not been confirmed by rescan/re-capture.",
            f"- Items for human confirmation: **{len(h_items)}** (see [human_confirmation.md](human_confirmation.md)).",
        ]
    top_remaining = _sorted([f for f in static_cur_list if f.get("status") != "waived" and
                            (not verification or f.get("verification_status") != "resolved")])
    if verification:
        rem_fps = {x["fingerprint"] for x in verification["static"]["remaining"] + verification["static"]["new"]}
        top_remaining = _sorted([f for f in static_cur_list if f.get("fingerprint") in rem_fps and f.get("status") != "waived"])
    crit = [f for f in top_remaining if f.get("severity") in ("critical", "serious")]
    lines.append("")
    lines += [
        "**Quantitative metrics (not a compliance certification)**:",
        f"- Weighted remediation score: **{metrics['weighted_remediation_score']}/100**"
        f" (weights {metrics['weight_rule']}; initial weight {metrics['initial_weight']} → current weight {metrics['remaining_weight']}); "
        + (f"resolution rate: **{metrics['resolution_rate_percent']}%** (initial {metrics['initial_total']} findings, {metrics['resolved_total']} resolved by verification)."
           if metrics.get("resolution_rate_percent") is not None else "verification has not run, so resolution rate is not computed."),
    ]
    if conf_sum:
        lines.append(f"- Semantic contract conformance: **{conf_sum.get('conformance_rate')}%** (met {conf_sum.get('met', 0)} / unmet {conf_sum.get('unmet', 0)} / "
                     f"undetermined {conf_sum.get('undetermined', 0)} / waived {conf_sum.get('waived', 0)}; contracts fully met "
                     f"{conf_sum.get('contracts_fully_met', 0)}/{conf_sum.get('contracts', 0)}).")
    if verification:
        lines.append(f"- Semantic changes (IR diff): matched {diff_sum.get('matched', 0)} nodes, changed **{diff_sum.get('changed', 0)}** "
                     f"(accessibility-related {diff_sum.get('a11y_related_changed', 0)}), added {diff_sum.get('added', 0)}, removed {diff_sum.get('removed', 0)}.")
    if graph_sum:
        lines.append(f"- Page navigation graph: {graph_sum.get('pages', 0)} pages (registered {graph_sum.get('registered', 0)}), "
                     f"{graph_sum.get('edges', 0)} navigation edges, {graph_sum.get('unreachable_registered', 0)} unreachable registered pages "
                     f"(static derivation, for coverage reference only).")
    lines.append("")
    if crit:
        lines.append("**Priority items (critical/serious static findings still present)**:")
        for f in crit[:8]:
            lines.append(f"- [{f['severity']}] `{f['rule']}` {f.get('file')}:{f.get('line')} — {f.get('message')}")
    elif mode == "static":
        lines.append("**Conclusion**: No critical/serious static findings remain; " + ("fixes passed rescan verification." if verification else "complete verification and human confirmation."))
    else:
        lines.append("**Conclusion**: No critical/serious static findings remain (see section 6 for dynamic results).")
    lines.append("")

    # 2. pipeline & scope
    lines += [
        "## 2. Audit Method, Semantic Models and Scope",
        "",
        "This Skill runs a unified pipeline: **project profile → Semantic Contract Model (SCM) → Semantic IR → static/dynamic rules → templated fixes → verification → report and human confirmation**.",
        "",
        "- **Semantic Contract Model**: abstracts what a control *should mean* in the product into intent + trigger path + obligations (role/name/name_dynamic/state/focusable/focus_structure/touch_target/description/announce). "
        "Contracts are auto-derived from the IR as `inferred` and can be confirmed/overridden via `.a11y-audit/contracts.json` as `confirmed`; rule hits and fix suggestions prefer confirmed contract copy.",
        "- **Semantic IR**: a language-neutral node model preserving source spans, component hierarchy, accessibility attributes (accessibilityText/Description/Level/Group/VirtualNode/Role/Checked/Selected/TextHint), "
        "events and state mutations (onClick/onLongClick, `this.x = !this.x`), styles (dimensions/padding/fontSize/color/opacity), resource resolution (`$r('app.string.x')` / `@r(app.string.x)`), identifiers, navigation targets and confidence.",
        "- **Static rules**: naming, roles, state, visibility levels, grouping/focus structure, touch targets, contrast, font size, localization and more — "
        f"{len(RULES)} rules; plus {len(DYN_RULES)} dynamic rules based on real component/accessibility trees.",
        "- **Fixes**: every finding maps to a template and a `safety` level (safe/review/manual); auto-apply is limited to safe items; the rest keep patches/manual templates.",
        "- **Verification**: static mode rescans and compares findings by stable rule keys plus a semantic IR diff; hybrid mode replays the same business path, recaptures both trees and compares; an optional build/check command can run.",
        "",
        "**Scope and limitations (stated honestly)**:",
        "- The parser is a tolerant lightweight structural scanner (not a compiler front end). Dynamic expressions, cross-component wrappers, third-party library internals and indirect `@Builder` expansion may be low-confidence or missed; every result carries evidence and confidence and should be combined with human confirmation.",
        "- Static mode does not verify real-device rendering or spoken audio; dynamic mode uses `uitest dumpLayout` for the component tree (merged/filtered) and `dumpLayout -i` for the window-level accessibility tree.",
        "- The `focused` field of `dumpLayout -i` reflects only the window/input focus chain, **not screen-reader accessibility focus**; the screen reader is considered active when the `com.huawei.hms.floatingnavigation` window appears in the tree. The tool never changes device accessibility settings.",
        "- Contrast checks cover only literal colors parseable from source and the nearest ancestor background; resource colors, theme colors, gradients and image backgrounds need manual review.",
        "- Out-of-scope rules (pure gestures/audio/motion, focus traps, platform-specific screen readers, etc.) are not part of the automated conclusions.",
        "",
        "## 3. Project Profile and Version Compatibility",
        "",
        "| Item | Value |",
        "|---|---|",
        f"| Project root | `{profile.get('project_root')}` |",
        f"| Language | {lang} (.ets {profile['sources']['arkts_files']} / .cj {profile['sources']['cangjie_files']}) |",
        f"| bundleName | `{profile.get('bundle_name')}` |",
        f"| Version | versionName={profile.get('version_name')} / versionCode={profile.get('version_code')} |",
        f"| API / compatible versions | API {api if api is not None else 'unknown'} (source {profile.get('api_version_source') or 'unknown'}); compatible={profile.get('compatible_sdk_version')}; compile={profile.get('compile_sdk_version')} |",
        f"| SDK path | `{profile.get('sdk', {}).get('path') or 'not found'}` |",
        f"| hdc | `{profile.get('sdk', {}).get('hdc', {}).get('path') or 'not found'}` {profile.get('sdk', {}).get('hdc', {}).get('version') or ''} |",
        f"| Devices (profile probe) | {', '.join(profile.get('device', {}).get('targets', [])) or 'none detected'} |",
        f"| Toolchains | hvigorw={profile.get('toolchains', {}).get('hvigorw', {}).get('found')}; cjpm={profile.get('toolchains', {}).get('cjpm', {}).get('found')}; cjc={profile.get('toolchains', {}).get('cjc', {}).get('found')} {profile.get('toolchains', {}).get('cjc', {}).get('version') or ''} |",
        "",
        "**Capability and compatibility notes**:",
        "",
    ]
    lines.append(f"- Capability probe: `{ {k: v for k, v in caps.items() if k not in ('_source',)} }` (basis: {caps.get('_source', 'unknown')})")
    if profile.get("language") in ("cangjie", "mixed"):
        lines.append(f"- Cangjie universal accessibility attributes (accessibilityText/Description/Level/Group/VirtualNode etc.): documented minimum **API 19**; "
                     f"current project API={api}, supported=`{caps.get('cangjie_a11y_attrs')}`. {caps.get('cangjie_note', '')}")
        lines.append("- Cangjie docs provide no standalone accessibilityRole/Checked/Selected attributes; this Skill prefers semantic components (Button/Toggle/Checkbox) + accessibilityText templates for Cangjie roles/state and does not invent unverified APIs.")
    if profile.get("language") in ("arkts", "mixed"):
        lines.append(f"- ArkTS: base accessibility attributes follow SDK d.ts detection; `accessibilityRole={caps.get('arkts_accessibilityRole')}`, "
                     f"`accessibilityChecked={caps.get('arkts_accessibilityChecked')}` (`None` means not confirmed from SDK typings; templates fall back to semantic components instead of writing unconfirmed APIs).")
    modules = profile.get("modules") or []
    if modules:
        lines.append("- Modules: " + "; ".join(f"{m.get('name')}({m.get('type')}) main={m.get('mainElement')} @ {m.get('module_json5')}" for m in modules))
    if graph:
        gs = graph.get("summary", {})
        lines += [
            "",
            "### 3.1 Page Navigation Graph and Static Coverage (heuristic)",
            "",
            f"- Pages **{gs.get('pages', 0)}** (registered in main_pages {gs.get('registered', 0)}, mapped to source {gs.get('with_source_file', 0)}); "
            f"navigation edges **{gs.get('edges', 0)}**; entry guess `{graph.get('entry_guess')}`; reachable pages {gs.get('reachable', 0)}.",
            f"- Unreachable registered pages: {', '.join(graph.get('unreachable_registered_pages') or []) or 'none'}; "
            f"navigation targets not registered in main_pages: {', '.join(graph.get('unregistered_targets') or []) or 'none'}.",
            f"- Note: {graph.get('note', '')}",
        ]
        if graph.get("edges"):
            lines.append("- Navigation edges (first 20): " + "; ".join(
                f"`{e['from']}` → `{e['to']}` ({e.get('component')} @ {e.get('file')}:{e.get('line')})"
                for e in graph["edges"][:20]))
        lines.append("")
    lines.append("")

    # 4. contracts
    cstats = contracts.get("stats", {})
    lines += [
        "## 4. Semantic Contract Model Summary",
        "",
        f"- Total contracts **{cstats.get('total', len(contracts.get('contracts', [])))}**: inferred {cstats.get('inferred', 0)} / "
        f"confirmed {cstats.get('confirmed', 0)} / waived {cstats.get('waived', 0)}; threshold min_touch_target_vp={contracts.get('min_touch_target_vp', 48)}.",
        f"- Human overrides: {contracts.get('overrides', {}).get('applied', 0)} applied, {contracts.get('overrides', {}).get('unmatched', 0)} unmatched; "
        "override file: `.a11y-audit/contracts.json` (template: `contracts/contracts.overrides.template.json`).",
        "",
    ]
    clist = contracts.get("contracts", [])
    if clist:
        lines += ["| Contract | Page/File | Component | Intent | Obligations | Status | Trigger path |", "|---|---|---|---|---|---|---|"]
        for c in clist[:25]:
            ob = ", ".join(f"{o['facet']}{'' if o.get('required') is not True else '*'}" for o in c.get("obligations", []))
            lines.append(f"| {c['id']} | {_esc(c.get('page'))} / {_esc(c.get('file'))}:{c.get('line')} | {c.get('component')} | "
                         f"{_esc(truncate(c.get('intent'), 50))} | {ob} | {c.get('status')} | "
                         f"{_esc(truncate(' → '.join(c.get('trigger_path') or []) or '—', 50))} |")
        if len(clist) > 25:
            lines.append(f"| … | {len(clist) - 25} more in `static/contracts.json` | | | | | |")
        lines += ["", "> `*` marks a required obligation; facets: role, name, name_dynamic, state, focusable, focus_structure, touch_target, description, announce.", ""]
    if conformance:
        cs = conformance.get("summary", {})
        lines += [
            "### 4.1 Contract Conformance Matrix",
            "",
            f"- Conformance rate **{cs.get('conformance_rate')}%**: met {cs.get('met', 0)} / unmet {cs.get('unmet', 0)} / "
            f"undetermined (not statically provable) {cs.get('undetermined', 0)} / waived {cs.get('waived', 0)}; "
            f"of {cs.get('required', 0)} required obligations, unmet {cs.get('required_unmet', 0)}, undetermined {cs.get('required_undetermined', 0)}; "
            f"contracts fully met {cs.get('contracts_fully_met', 0)}/{cs.get('contracts', 0)}.",
            "- Full matrix in `static/contract_conformance.json`. Unmet obligations (first 15):",
            "",
        ]
        unmet = []
        for c in conformance.get("contracts", []):
            for o in c.get("obligations", []):
                if o.get("status") == "unmet":
                    unmet.append(f"`{c['id']}` {c.get('component')}@{c.get('file')}:{c.get('line')} · {o['facet']} — "
                                 f"{', '.join(o.get('finding_rules') or []) or '; '.join(o.get('reason') or [])}")
        if unmet:
            lines += [f"- {u}" for u in unmet[:15]]
            if len(unmet) > 15:
                lines.append(f"- … {len(unmet) - 15} more in `static/contract_conformance.json`")
        else:
            lines.append("- No unmet obligations.")
        lines.append("")

    # 5. static findings
    lines += ["## 5. Static Scan Findings", ""]
    cur_active = [f for f in static_cur_list if f.get("status") != "waived"]
    cur_waived = [f for f in static_cur_list if f.get("status") == "waived"]
    if verification:
        rem = {x["fingerprint"] for x in verification["static"]["remaining"]}
        new = {x["fingerprint"] for x in verification["static"]["new"]}
        for f in cur_active:
            fp = f.get("fingerprint")
            f["_display_status"] = "remaining" if fp in rem else ("new" if fp in new else "resolved")
    else:
        for f in cur_active:
            f["_display_status"] = "open"
    status_label = {"remaining": "Remaining", "new": "New", "resolved": "Resolved", "open": "Open"}
    if cur_active:
        lines += ["| # | Severity | Rule | Location | Component/Name | Issue | Contract | Fix (safety) | Verification |",
                  "|---|---|---|---|---|---|---|---|---|"]
        for i, f in enumerate(_sorted(cur_active), start=1):
            fix = f.get("fix") or {}
            fixp = fix.get("params") or {}
            ptxt = fix.get("summary") or ""
            if fixp.get("todo"):
                ptxt += f" | Needs confirmation: {fixp['todo']}"
            lines.append(
                f"| F-{i:03d} | {_esc(_sev(f.get('severity')))} | `{f['rule']}` | {_esc(f.get('file'))}:{f.get('line')} | "
                f"{_esc(f.get('component'))} / {_esc(f.get('name') or '∅')} | {_esc(truncate(f.get('message'), 110))} | "
                f"{f.get('contract_id') or '—'} | {_esc(truncate(ptxt, 70))} (`{fix.get('safety', 'manual')}`) | "
                f"{status_label.get(f.get('_display_status'), f.get('_display_status'))} |")
        lines.append("")
        lines += ["### Evidence and Rationale for Key Findings (Critical/High)", ""]
        shown = 0
        for f in _sorted(cur_active):
            if f.get("severity") not in ("critical", "serious"):
                continue
            shown += 1
            if shown > 12:
                lines.append(f"- {sum(1 for x in cur_active if x.get('severity') in ('critical', 'serious')) - 12} more in `static/current_findings.json`.")
                break
            lines += [
                f"**{f['rule']} {f.get('title')}** — `{f.get('file')}:{f.get('line')}` ({f.get('component')}, path: {f.get('path')})",
                "",
                f"- Symptom: {f.get('message')}",
                f"- Impact: {f.get('why')}",
                f"- Evidence: {f.get('evidence')}",
            ]
            if f.get("snippet"):
                lines += ["```", str(f["snippet"]).rstrip(), "```"]
            fix = f.get("fix") or {}
            lines.append(f"- Fix direction: {fix.get('summary')} (template {fix.get('template')}, safety `{fix.get('safety')}`)")
            lines.append("")
    else:
        lines.append("The current rescan found no active static rule hits.")
        lines.append("")
    if cur_waived:
        lines += ["### Waived Items (config waivers / inline comments)", "", "| Rule | Location | Reason | Waived by |", "|---|---|---|---|"]
        for f in cur_waived:
            w = f.get("waiver") or {}
            lines.append(f"| `{f['rule']}` | {_esc(f.get('file'))}:{f.get('line')} | {_esc(w.get('reason', ''))} | {_esc(w.get('by', ''))} |")
        lines.append("")

    # 6. dynamic
    lines += ["## 6. Dynamic Capture and Runtime Findings (Hybrid Mode)", ""]
    if mode != "hybrid" or not manifest:
        lines += ["Hybrid-mode dynamic capture was not executed: the user did not provide an in-app business path (or `capture` was not run). Static-mode conclusions contain no real-device dual-tree evidence.", ""]
    else:
        dev = manifest.get("device", {}).get("device")
        sr_active = any(((e.get("snapshot") or {}).get("screen_reader") or {}).get("screen_reader_active") for e in manifest.get("steps", []))
        lines += [
            f"- Device: `{dev}` (targets: {', '.join(manifest.get('device', {}).get('targets', []))}); bundle: `{manifest.get('bundle')}`; ability: `{manifest.get('ability')}`",
            f"- Screen density: {manifest.get('density_effective')} (source {manifest.get('density_source')}, assumed={manifest.get('density_assumed')})",
            f"- Business path: {manifest.get('path_plan', {}).get('name') or '—'}; capture status: **{manifest.get('status')}**"
            + (f"; error: {manifest.get('error')}" if manifest.get("error") else ""),
            f"- Screen reader state: {'floating navigation window detected (active)' if sr_active else 'no floating navigation window detected (considered inactive; used only as a hint, device settings untouched)'}",
            "",
        ]
        lines += ["| Step | Action | Business note | Page | Snapshot | App in foreground | Screen reader | Result |",
                  "|---|---|---|---|---|---|---|---|"]
        for ent in manifest.get("steps", []):
            snap = ent.get("snapshot") or {}
            ex = ent.get("execution") or {}
            note = ent.get("note") or (manifest.get("path_plan", {}).get("steps", [{}] * 99)[ent["index"] - 1].get("note")
                                       if ent.get("index") and isinstance(manifest.get("path_plan"), dict) and ent["index"] - 1 < len(manifest["path_plan"].get("steps", [])) else "") \
                if ent.get("index") else "Initial state (no actions executed)"
            lines.append(f"| {ent.get('index')} | {ent.get('action')} | {_esc(truncate(note, 50))} | "
                         f"{_esc((ent.get('page') or (snap.get('page_paths') or [''])[0]))} | `{snap.get('dir') or '—'}` | "
                         f"{snap.get('app_foreground')} | {((snap.get('screen_reader') or {}).get('screen_reader_active'))} | "
                         f"{'OK' if ent.get('success') else 'Failed: ' + _esc(truncate(ent.get('error') or ex.get('detail'), 50))} |")
        lines.append("")
        if manifest.get("error"):
            lines.append(f"> Capture aborted at: {manifest.get('error')}. Subsequent steps were not executed; dynamic findings cover only captured pages. Fix the business path targets and rerun.")
            lines.append("")
        if dyn_base_list:
            lines += ["### Runtime Findings (initial capture)", "",
                      "| # | Severity | Rule | Step/Page | Node | Issue | Source mapping |", "|---|---|---|---|---|---|---|"]
            for i, f in enumerate(_sorted(dyn_base_list), start=1):
                rn = f.get("runtime_node") or {}
                lines.append(f"| D-{i:03d} | {_esc(_sev(f.get('severity')))} | `{f['rule']}` | {_esc(f.get('step_label'))} / {_esc(f.get('page'))} | "
                             f"{_esc(rn.get('type'))} {_esc(truncate(rn.get('text') or rn.get('description') or '∅', 30))} `{_esc(rn.get('bounds_raw'))}` | "
                             f"{_esc(truncate(f.get('message'), 100))} | {_esc(f.get('file')) + ':' + str(f.get('line')) if f.get('file') else 'unmapped (locate manually)'} |")
            lines.append("")
            for f in dyn_base_list:
                if f.get("message") and f.get("severity") == "critical":
                    lines.append(f"- `{f['rule']}` evidence: {f.get('evidence')}")
            lines.append("")
        else:
            lines.append("Dynamic capture completed, but runtime rules found no additional issues.")
            lines.append("")
        if (dyn_cur or {}).get("notes"):
            lines += ["**Dynamic evidence notes**:", ""] + [f"- {n}" for n in dyn_cur.get("notes", [])] + [""]

    # 7. fixes
    lines += ["## 7. Fix Log", ""]
    fs = fixes.get("summary", {})
    lines.append(f"- Fix plan: {fs.get('findings', 0)} items; with exact edits {fs.get('editable', 0)}; "
                 f"safe {fs.get('safe', 0)} / review {fs.get('review', 0)} / manual {fs.get('manual', 0)}; "
                 f"applied **{fs.get('applied', 0)}**.")
    if fixes.get("last_apply"):
        lines.append(f"- Last apply: {fixes['last_apply'].get('at')} (include_review={fixes['last_apply'].get('include_review')}); "
                     f"backup dir: `{fixes['last_apply'].get('backup_dir')}`; per-file results: {fs.get('applied', 0)} applied.")
    lines.append("")
    if applied:
        lines += ["### Applied Fixes", "", "| Rule | Location | Fix summary | Safety |", "|---|---|---|---|"]
        for p in applied:
            loc = f"{p.get('file')}:{p.get('line')}" if p.get("file") else "dynamic"
            lines.append(f"| `{p.get('rule')}` | {_esc(loc)} | {_esc(truncate(p.get('summary'), 90))} | `{p.get('safety')}` |")
        lines.append("")
    if pending_review:
        lines += ["### Patches Awaiting Review (exact edits/patches generated, not auto-applied)", "", "| Rule | Location | safety | Suggested change | How to apply |", "|---|---|---|---|---|"]
        for p in pending_review:
            loc = f"{p.get('file')}:{p.get('line')}" if p.get("file") else "dynamic"
            lines.append(f"| `{p.get('rule')}` | {_esc(loc)} | `{p.get('safety')}` | {_esc(truncate(p.get('summary'), 100))} | "
                         f"`fix --apply --include-review` or apply the patch manually |")
        lines.append("")
    if pending_manual:
        lines += ["### Items Needing Human Decision / Not Auto-Fixable", "", "| Rule | Location | Reason / to confirm | Template |", "|---|---|---|---|"]
        for p in pending_manual[:30]:
            loc = f"{p.get('file')}:{p.get('line')}" if p.get("file") else f"dynamic {((p.get('params') or {}).get('step_label'))}"
            todo = (p.get("params") or {}).get("todo") or p.get("summary")
            lines.append(f"| `{p.get('rule')}` | {_esc(loc)} | {_esc(truncate(todo, 90))} | `{p.get('template')}` |")
        if len(pending_manual) > 30:
            lines.append(f"| … | {len(pending_manual) - 30} more in `fixes/fixes.json` | | |")
        lines.append("")
    if not (applied or pending_review or pending_manual):
        lines += ["No fix plan has been generated, or there are no items to fix.", ""]
    if fixes.get("patches"):
        lines += ["Patch files are under `fixes/patches/`; the fix plan and template notes are in `fixes/fix_plan.md`; pre-apply backups are under `fixes/backups/`.", ""]
    if rollbacks:
        lines += ["### Rollback History", "", "| Time | Backup used | Files restored |", "|---|---|---|"]
        for rb in rollbacks:
            lines.append(f"| {_esc(rb.get('at'))} | `{_esc(rb.get('backup_dir'))}` | {len(rb.get('restored') or [])} |")
        lines.append("")

    # 8. verification
    lines += ["## 8. Verification Results", ""]
    if not verification:
        lines += ["**Verification has not been executed.** In static mode run `verify` (rescan the same project); in hybrid mode run `verify --path <business path>` (replay the same path and recapture both trees).", ""]
    else:
        s = verification.get("summary", {})
        lines += [
            f"- Static verification (rescan): {verification['static']['before_count']} before → {verification['static']['after_count']} after; "
            f"resolved **{s.get('resolved_static', 0)}**, remaining **{s.get('remaining_static', 0)}**, new **{s.get('new_static', 0)}**; "
            f"new critical/serious **{s.get('new_critical_serious_static', 0)}**; passed={s.get('static_verification_passed')}.",
        ]
        if verification["static"].get("resolved"):
            lines.append("- Resolved: " + "; ".join(f"`{x['rule']}` {x.get('file')}:{x.get('line')} {truncate(x.get('title'), 30)}"
                                                   for x in verification["static"]["resolved"][:20]) +
                         (f" (+{len(verification['static']['resolved']) - 20} more)" if len(verification["static"]["resolved"]) > 20 else ""))
        if verification["static"].get("new"):
            lines.append("- New: " + "; ".join(f"`{x['rule']}` {x.get('file')}:{x.get('line')} {truncate(x.get('title'), 30)}"
                                              for x in verification["static"]["new"][:20]))
        d = verification.get("dynamic", {})
        if d.get("ok"):
            lines += [
                f"- Dynamic verification (same-path replay): {d['before_count']} before → {d['after_count']} after; "
                f"resolved **{len(d['resolved'])}**, remaining **{len(d['remaining'])}**, new **{len(d['new'])}**; passed={s.get('dynamic_verification_passed')}.",
                f"- Recapture manifest: `{d.get('manifest')}`; dual trees and screenshots are under `dynamic_after/`.",
            ]
            if d.get("notes"):
                lines += [f"  - {n}" for n in d["notes"]]
        elif d.get("attempted"):
            lines.append(f"- Dynamic verification failed/incomplete: {d.get('error')} (must not be treated as passed; fix environment/path and rerun `verify`).")
        else:
            lines.append(f"- Dynamic verification not executed: {d.get('skipped_reason', '—')}")
        b = verification.get("build")
        if b is not None:
            lines.append(f"- Build/check: **{b.get('summary')}** (`{b.get('cmd')}`, rc={b.get('returncode')}).")
            if not b.get("ok") and b.get("output_tail"):
                lines += ["", "```", truncate(b["output_tail"][-1200:], 1200), "```"]
        elif verification.get("build") is None:
            lines.append("- Build/check: not executed (no `--build-cmd` or `build_cmd` configured; rerun a project build/lint after code changes).")
        lines.append("")
        if semantic_diff:
            ds = semantic_diff.get("summary", {})
            lines += [
                "### 8.1 Semantic Changes (Semantic IR Diff)",
                "",
                f"- Baseline IR and current IR matched {ds.get('matched', 0)} nodes; semantic fields changed on **{ds.get('changed', 0)}** nodes "
                f"(accessibility-related **{ds.get('a11y_related_changed', 0)}**); nodes added {ds.get('added', 0)}, removed {ds.get('removed', 0)}; files affected {ds.get('files_changed', 0)}.",
                "- Full diff in `semantic_diff.json`. Changed nodes (first 25):",
                "",
            ]
            shown = 0
            for c in semantic_diff.get("changed", []):
                if shown >= 25:
                    lines.append(f"- … {len(semantic_diff.get('changed', [])) - shown} more nodes in `semantic_diff.json`")
                    break
                shown += 1
                ch = "; ".join(
                    f"{x['field']}: `{truncate(str(x['before']), 36)}` → `{truncate(str(x['after']), 36)}`"
                    for x in c.get("changes", [])[:6])
                if len(c.get("changes", [])) > 6:
                    ch += f" (+{len(c['changes']) - 6} more fields)"
                lines.append(f"- `{c.get('file')}:{c.get('line')}` {c.get('component')} (match: {c.get('match')}): {ch}")
            for a in semantic_diff.get("added", [])[:10]:
                lines.append(f"- Node added: `{a.get('file')}:{a.get('line')}` {a.get('component')} {a.get('name') or ''}")
            for r in semantic_diff.get("removed", [])[:10]:
                lines.append(f"- Node removed: `{r.get('file')}:{r.get('line')}` {r.get('component')} {r.get('name') or ''}")
            lines.append("")

    # 9. unverified / limitations
    lines += ["## 9. Unverified Items and Next Steps", ""]
    unverified = []
    if not verification:
        unverified.append("Post-fix rescan/re-capture verification has not been executed; current conclusions do not confirm fixes took effect.")
    else:
        if verification.get("dynamic", {}).get("attempted") and not verification.get("dynamic", {}).get("ok"):
            unverified.append("Dynamic verification did not succeed; runtime behavior has not been re-verified.")
        if verification.get("build") is None:
            unverified.append("No compile/static check was executed; compilability of modified code is unverified.")
        if verification.get("build") is not None and not verification["build"].get("ok"):
            unverified.append("Build/check did not pass; it must be fixed before release.")
    if mode == "hybrid" and manifest and not any(((e.get("snapshot") or {}).get("screen_reader") or {}).get("screen_reader_active") for e in manifest.get("steps", [])):
        unverified.append("The screen reader was not actually enabled during capture: spoken output (content/order/interruptions) was not verified with real screen reader audio.")
    if mode == "static":
        unverified.append("Static mode did not run pages on a real device; runtime visibility/hit areas/reading order are not dynamically verified.")
    unverified.append("Contrast checks cover only parseable literal colors; resource colors, theme colors, image backgrounds and dynamic palettes are not covered.")
    unverified.append("The lightweight parser has limited coverage for cross-file wrappers, conditional dynamic copy and third-party component internals; low-confidence items are left to human confirmation.")
    for u in unverified:
        lines.append(f"- {u}")
    lines += [
        "",
        "**Recommended next steps**:",
        "1. Address critical/serious findings still present in sections 5/6; for `manual` items add business copy and semantic contracts, then rerun `fix`.",
        "2. Review `review` patches (role refactoring, grouping, color/font-size/hit area) and apply as needed with `fix --apply --include-review`, or implement manually after human confirmation.",
        "3. Walk through [human_confirmation.md](human_confirmation.md) item by item on a device with the screen reader manually enabled, fill in the results, and regress multiple locales, large system fonts and orientation changes.",
        "4. Persist important business semantics in `.a11y-audit/contracts.json`, add confirmed false positives to `waivers` with reasons, and integrate into CI for continuous regression.",
        "",
        "## 10. Deliverables and Human Confirmation Entry Point",
        "",
        "- Report: `report.md` (this file), `report.json` (machine-readable summary), `report.html` (filterable dashboard), `report.sarif` (SARIF 2.1.0)",
        "- Human confirmation: **`human_confirmation.md`** (organized by page/trigger path/expected result, including regression spot-checks for applied fixes)",
        "- Semantic contracts: `static/contracts.json`, `static/contract_conformance.json`, `contracts/contracts.overrides.template.json`",
        "- Semantic IR and static findings: `static/ir.json`, `static/baseline_ir.json`, `static/current_findings.json`, `static/baseline_findings.json`",
        "- Page navigation graph: `static/navigation_graph.json` (static derivation, for coverage reference only)",
        "- Dynamic dual trees and manifest: `dynamic/step_*/`, `dynamic/manifest.json`, `dynamic/dynamic_findings.json` (after verification also `dynamic_after/`)",
        "- Fix plan and patches: `fixes/fix_plan.md`, `fixes/fixes.json`, `fixes/patches/`, `fixes/backups/`, `fixes/rollbacks.json`",
        "- Verification results: `verification.json`, `semantic_diff.json`; combined findings: `findings.json`",
        "",
        "## Appendix A. Rule Catalog",
        "",
        "| Rule | Title | Default severity | Scope | Fix template |",
        "|---|---|---|---|---|",
    ]
    for rid, meta in sorted(RULES.items()):
        lines.append(f"| `{rid}` | {meta['title']} | {meta['severity']} | {meta['scope']} | {meta['fix_template']} |")
    for rid, meta in sorted(DYN_RULES.items()):
        lines.append(f"| `{rid}` | {meta['title']} | {meta['severity']} | dynamic | {meta['fix_template']} |")
    lines += ["", "## Appendix B. Key Command Records", ""]
    if manifest:
        lines.append(f"- Baseline capture and path replay manifest: `dynamic/manifest.json` (actual hdc commands in each step's `execution.commands`)")
        if manifest_after:
            lines.append(f"- Verification replay manifest: `dynamic_after/manifest.json`")
    if fixes.get("patches"):
        lines.append(f"- Fix plan: `fixes/fix_plan.md`; {len(fixes.get('patches', []))} patch file(s)")
    lines.append("")

    report_md = "\n".join(lines) + "\n"
    write_text(out / "report.md", report_md)
    human_md = render_human_confirmation(profile, mode, manifest, h_items, regressions, contracts, verification)
    write_text(out / "human_confirmation.md", human_md)

    summary = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now_iso(),
        "project_root": str(project),
        "bundle_name": profile.get("bundle_name"),
        "language": profile.get("language"),
        "api_version": api,
        "mode": mode,
        "mode_reason": mode_reason,
        "initial": init_counts,
        "current": cur_counts,
        "applied_fixes": len(applied),
        "pending_review": len(pending_review),
        "pending_manual": len(pending_manual),
        "human_confirmation_items": len(h_items),
        "human_confirmation_regressions": len(regressions),
        "human_items": [
            {"id": it["id"], "severity": it["severity"], "page": it["page"], "source": it["source"],
             "trigger_path": it["trigger_path"], "issues": it["issues"], "expected": it["expected"],
             "rules": sorted({f["rule"] for f in it["findings"]})}
            for it in h_items
        ],
        "verification": (verification or {}).get("summary"),
        "metrics": metrics,
        "contract_conformance": (conformance or {}).get("summary"),
        "navigation_graph": (graph or {}).get("summary"),
        "semantic_diff": (semantic_diff or {}).get("summary") if verification else None,
        "artifacts": {
            "report_md": "report.md", "human_confirmation_md": "human_confirmation.md",
            "report_html": "report.html", "report_sarif": "report.sarif",
            "findings_json": "findings.json", "verification_json": "verification.json" if verification else None,
            "contracts_json": "static/contracts.json", "conformance_json": "static/contract_conformance.json",
            "ir_json": "static/ir.json", "navigation_graph_json": "static/navigation_graph.json",
            "semantic_diff_json": "semantic_diff.json" if verification else None,
            "fixes_json": "fixes/fixes.json", "fix_plan_md": "fixes/fix_plan.md",
            "dynamic_manifest": "dynamic/manifest.json" if manifest else None,
        },
    }
    # Secondary deliverables: SARIF + self-contained HTML dashboard.
    sarif_path = build_sarif(_active(static_cur_list), _active(dyn_cur_list), out, profile)
    html_path = generate_html(out, profile, summary, static_cur_list, dyn_cur_list, verification, contracts,
                              conformance, graph, fixes, semantic_diff if verification else None, h_items)
    summary["artifacts"]["report_html"] = str(html_path.name)
    summary["artifacts"]["report_sarif"] = str(sarif_path.name)
    save_json(out / "report.json", summary)
    return {"report_md": str(out / "report.md"), "human_md": str(out / "human_confirmation.md"),
            "html": str(html_path), "sarif": str(sarif_path), "summary": summary}
