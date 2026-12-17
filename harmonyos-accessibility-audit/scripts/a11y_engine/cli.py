"""Command line interface for the HarmonyOS accessibility audit engine."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __version__
from .dynamic import capture
from .fixes import apply_fixes, plan_fixes, rollback_fixes
from .pipeline import (analyze_dynamic_and_merge, ensure_profile, run_scan, run_verify)
from .profile import find_project_root, profile_brief
from .report import generate_report
from .util import SEVERITY_LABEL, ensure_out_dir, load_json, save_json, truncate


def _out(project: str, out: Optional[str]) -> Path:
    return ensure_out_dir(project, out)


def _profile(args: argparse.Namespace) -> Dict[str, Any]:
    project = str(find_project_root(Path(args.project)))
    out = _out(project, args.out)
    prof = ensure_profile(project, str(out), sdk=getattr(args, "sdk", None) or None,
                          hdc=getattr(args, "hdc", None) or None,
                          config_path=getattr(args, "config", None) or None)
    args._project = project
    args._out = out
    return prof


def cmd_profile(args: argparse.Namespace) -> int:
    prof = _profile(args)
    if args.json:
        print(json.dumps(prof, ensure_ascii=False, indent=2))
    else:
        print(profile_brief(prof))
        print(f"\nOutput: {args._out / 'profile.json'}")
        caps = prof.get("capabilities", {})
        if caps.get("cangjie_note"):
            print("Note: " + caps["cangjie_note"])
        if prof.get("device", {}).get("emulator_hint"):
            print("Hint: " + prof["device"]["emulator_hint"])
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    prof = _profile(args)
    res = run_scan(args._project, str(args._out), prof, path_file=args.path, contracts_file=args.contracts)
    st = res["static"]["stats"]
    print(f"[scan] Semantic IR: {res['ir']['stats']['nodes']} nodes / {res['ir']['stats']['files']} UI files; "
          f"contracts: {res['contracts']['stats']['total']}; static findings: {st['active']} (waived {st['waived']})")
    bysev = st.get("by_severity", {})
    print("  Severities: " + ", ".join(f"{SEVERITY_LABEL.get(k, k)}={bysev.get(k, 0)}" for k in ("critical", "serious", "moderate", "minor")))
    for f in sorted(res["static"]["findings"], key=lambda x: (x.get("status") == "waived", x.get("line") or 0))[:12]:
        if f.get("status") == "waived":
            continue
        print(f"  - [{f['severity']}] {f['rule']} {f['file']}:{f['line']} {f['component']} — {f['title']}")
        fx = f.get("fix") or {}
        if fx.get("params", {}).get("todo"):
            print(f"      Needs confirmation: {fx['params']['todo']}")
    print(f"  Outputs: {args._out}/static/ir.json, static/contracts.json, static/current_findings.json, findings.json")
    conf = res.get("conformance", {}).get("summary", {})
    if conf:
        print(f"  Contract conformance: {conf.get('conformance_rate')}% (met {conf.get('met', 0)} / unmet {conf.get('unmet', 0)} / "
              f"undetermined {conf.get('undetermined', 0)}; fully met {conf.get('contracts_fully_met', 0)}/{conf.get('contracts', 0)})")
    graph = res.get("navigation_graph", {}).get("summary", {})
    if graph:
        print(f"  Navigation graph: pages {graph.get('pages', 0)} / edges {graph.get('edges', 0)} / "
              f"unreachable registered pages {graph.get('unreachable_registered', 0)} (see static/navigation_graph.json)")
    st_extra = res["static"]["stats"]
    if st_extra.get("inline_waived"):
        print(f"  Inline waivers: {st_extra['inline_waived']} (a11y-ignore comments)")
    if st_extra.get("disabled_rules"):
        print(f"  Disabled rules: {', '.join(st_extra['disabled_rules'])} (skipped {st_extra.get('skipped_by_disabled_rules', 0)} hits)")
    print(f"  Contract confirmation template: {args._out}/contracts/contracts.overrides.template.json")
    if not args.path:
        print("  Hint: if the user provided an in-app business execution path, pass --path <business_path.json> to link contracts to real trigger paths.")
    return 0


def cmd_capture(args: argparse.Namespace) -> int:
    prof = _profile(args)
    man = capture(args._project, str(args._out), prof, path_file=args.path, device=args.device,
                  hap=args.hap, no_launch=args.no_launch, screenshots=args.screenshots,
                  subdir="dynamic", wait_before=args.wait)
    print(f"[capture] Status: {man.get('status')}; device: {man.get('device', {}).get('device')}; "
          f"density={man.get('density_effective')} ({man.get('density_source')})")
    if man.get("error"):
        print("  Error: " + str(man.get("error")), file=sys.stderr)
    if man.get("status") == "baseline_ok":
        it = man.get("interactive_targets") or {}
        print(f"  Baseline only (no business path provided). Exported {it.get('count')} interactive targets: {it.get('md')}")
        print("  Next: author a business path JSON (action/target/note/page) from interactive_targets.md, then run capture --path <file>")
    elif man.get("status") == "ok":
        snaps = [e for e in man.get("steps", []) if e.get("snapshot")]
        print(f"  Replayed {len(man.get('path_plan', {}).get('steps', []))} steps, captured dual trees for {len(snaps)} states (including baseline).")
        print(f"  Next: analyze --project {args._project}")
    write_target = args._out / "dynamic" / "manifest.json"
    print(f"  Manifest: {write_target}")
    return 0 if man.get("status") in ("ok", "baseline_ok") else 2


def cmd_analyze(args: argparse.Namespace) -> int:
    prof = _profile(args)
    try:
        dyn = analyze_dynamic_and_merge(args._project, str(args._out), prof, subdir=args.subdir)
    except FileNotFoundError as e:
        print(f"[analyze] Error: {e}", file=sys.stderr)
        return 2
    st = dyn.get("stats", {})
    print(f"[analyze] subdir={args.subdir} steps {st.get('steps', 0)}; dynamic findings {st.get('total', 0)}: "
          + ", ".join(f"{k}={v}" for k, v in (st.get('by_severity') or {}).items() if v))
    for f in dyn.get("findings", [])[:15]:
        rn = f.get("runtime_node") or {}
        print(f"  - [{f['severity']}] {f['rule']} step={f.get('step_label')} {rn.get('type')} "
              f"{rn.get('text') or rn.get('description') or '∅'!r} @ {rn.get('bounds_raw')}")
        print(f"      {f.get('message')}")
    for n in dyn.get("notes", []):
        print("  Note: " + n)
    print(f"  Outputs: {args._out}/{args.subdir}/dynamic_findings.json, findings.json")
    return 0


def cmd_fix(args: argparse.Namespace) -> int:
    prof = _profile(args)
    out = args._out
    # Always rescan before planning so spans/line numbers match the current source
    # (safe for repeated `fix --apply` runs after earlier edits).
    scan_res = run_scan(args._project, str(out), prof)
    ir = scan_res["ir"]
    static_cur = scan_res["static"]
    dyn_models = []
    dyn_cur = load_json(out / "dynamic" / "dynamic_findings.json", None)
    if dyn_cur:
        dyn_models.append(dyn_cur)
    plan = plan_fixes(args._project, ir, prof, static_cur, dyn_models, str(out))
    s = plan["summary"]
    print(f"[fix] Fix plan: {s['findings']} items (editable {s['editable']}: safe {s['safe']} / review {s['review']}; "
          f"manual {s['manual']}, of which non-editable review suggestions {s.get('noneditable_review', 0)})")
    print(f"  Plan: {out}/fixes/fix_plan.md; machine-readable: {out}/fixes/fixes.json; patches: {out}/fixes/patches/")
    for p in plan["findings"]:
        if p.get("editable") and p.get("safety") == "safe":
            print(f"  [auto-safe] {p['rule']} {p.get('file')}:{p.get('line')} — {p.get('summary')}")
        elif p.get("safety") == "manual":
            todo = (p.get("params") or {}).get("todo")
            print(f"  [manual] {p['rule']} {p.get('file')}:{p.get('line')} — {todo or p.get('summary')}")
    if not args.apply:
        print("  Dry run: plan and patches generated, source not modified. To apply: fix --apply (safe only) or fix --apply --include-review (includes review).")
        return 0
    res = apply_fixes(args._project, str(out), include_review=args.include_review,
                      finding_fingerprints=args.fingerprint or None, rules=args.rule or None)
    n_changed = sum(1 for r in res["results"] if r.get("ok") and r.get("changed"))
    print(f"[fix] Applied: {res['plan']['summary']['applied']} findings, modified {n_changed} file(s); backup dir: {res['backup_dir']}")
    for r in res["results"]:
        if not r.get("ok"):
            print(f"  [FAILED] {r.get('file')}: {r.get('error')}", file=sys.stderr)
        elif r.get("changed"):
            print(f"  [MODIFIED] {r['file']} ({r['edits']} edits) diff: {r.get('diff_file')}")
    if not args.include_review and res["plan"]["summary"].get("review", 0) > 0:
        print(f"  {res['plan']['summary']['review']} review fix(es) were not applied (need review; add --include-review).")
    print("  Next: verify (static rescan; hybrid mode adds --path <business path> to replay and recapture both trees).")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    prof = _profile(args)
    ver = run_verify(args._project, str(args._out), prof, path_file=args.path, build_cmd=args.build_cmd,
                     device=args.device, hap=args.hap, no_launch=args.no_launch, screenshots=args.screenshots)
    s = ver["summary"]
    print(f"[verify] Static: resolved {s['resolved_static']} / remaining {s['remaining_static']} / new {s['new_static']} "
          f"(new critical/serious: {s['new_critical_serious_static']}); passed={s['static_verification_passed']}")
    d = ver.get("dynamic", {})
    if d.get("ok"):
        print(f"[verify] Dynamic: resolved {s['resolved_dynamic']} / remaining {s['remaining_dynamic']} / new {s['new_dynamic']}; "
              f"passed={s['dynamic_verification_passed']}")
    elif d.get("attempted"):
        print(f"[verify] Dynamic: incomplete — {d.get('error')}", file=sys.stderr)
    else:
        print(f"[verify] Dynamic: skipped — {d.get('skipped_reason', 'static mode')}")
    if ver.get("build") is not None:
        print(f"[verify] Build/check: {ver['build'].get('summary')}")
    if ver.get("semantic_diff"):
        ds = ver["semantic_diff"]
        print(f"[verify] Semantic changes: matched {ds.get('matched', 0)} nodes, changed {ds.get('changed', 0)} "
              f"(accessibility-related {ds.get('a11y_related_changed', 0)}), added {ds.get('added', 0)}, removed {ds.get('removed', 0)}")
    print(f"  Outputs: {args._out}/verification.json, {args._out}/semantic_diff.json")
    if s["new_critical_serious_static"] > 0:
        print("  Warning: fixes introduced new critical/serious static findings; inspect the patches.", file=sys.stderr)
    if args.strict:
        failed = False
        if s.get("new_critical_serious_static", 0) > 0:
            failed = True
        if ver.get("build") is not None and not ver["build"].get("ok"):
            failed = True
        if d.get("attempted") and not d.get("ok"):
            failed = True
        if d.get("ok") and len(d.get("new", [])) > 0:
            failed = True
        return 1 if failed else 0
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    prof = _profile(args)
    res = generate_report(args._project, str(args._out), prof)
    s = res["summary"]
    print(f"[report] Mode: {s['mode']}; human confirmation items: {s['human_confirmation_items']}; applied fixes: {s['applied_fixes']}")
    print(f"  Report: {res['report_md']}")
    print(f"  Human confirmation checklist: {res['human_md']}")
    print(f"  Dashboard: {res.get('html')}; SARIF: {res.get('sarif')}")
    return 0


def cmd_rollback(args: argparse.Namespace) -> int:
    prof = _profile(args)
    try:
        rec = rollback_fixes(args._project, str(args._out), backup=args.backup)
    except FileNotFoundError as e:
        print(f"[rollback] Error: {e}", file=sys.stderr)
        return 2
    print(f"[rollback] Restored {len(rec['restored'])} file(s) from {rec['backup_dir']}; pre-rollback state saved at {rec['pre_rollback_dir']}")
    for r in rec["restored"]:
        print(f"  - {r['file']}")
    print("  Next: rerun scan/fix/verify/report so the report matches the source.")
    return 0


def cmd_explain(args: argparse.Namespace) -> int:
    prof = _profile(args)
    out = args._out
    static_cur = load_json(out / "static" / "current_findings.json", {}) or {}
    dyn = load_json(out / "dynamic" / "dynamic_findings.json", {}) or {}
    ir = load_json(out / "static" / "ir.json", {}) or {}
    fixes = load_json(out / "fixes" / "fixes.json", {}) or {}
    all_f = list(static_cur.get("findings", [])) + list(dyn.get("findings", []))
    if not all_f:
        print("[explain] Nothing scanned/analyzed yet, or no findings exist.", file=sys.stderr)
        return 2
    q = (args.query or "").strip()
    matches = [f for f in all_f if f.get("fingerprint") == q or f.get("rule") == q]
    if not matches:
        ql = q.lower()
        matches = [f for f in all_f if ql and (ql in (f.get("fingerprint") or "").lower() or
                                                ql in (f.get("rule") or "").lower() or
                                                ql in (f.get("file") or "").lower() or
                                                ql in (f.get("message") or "").lower())]
    if not matches:
        print(f"[explain] No findings match \"{q}\". Use --rule <rule id> or a fingerprint.", file=sys.stderr)
        return 2
    fix_by_fp = {p.get("finding_fingerprint"): p for p in fixes.get("findings", [])}
    matches.sort(key=lambda f: (f.get("severity") != "critical", f.get("severity") != "serious", f.get("file") or "", f.get("line") or 0))
    for f in matches[: args.limit]:
        c = (f.get("fix") or {})
        p = fix_by_fp.get(f.get("fingerprint")) or {}
        print("=" * 78)
        print(f"{f['rule']} [{f.get('severity')}] {f.get('title')}")
        print(f"fingerprint: {f.get('fingerprint')}")
        loc = f"{f.get('file')}:{f.get('line')}" if f.get("file") else f"dynamic step={f.get('step_label')} page={f.get('page')}"
        print(f"Location: {loc}  Component: {f.get('component')}  Name: {f.get('name')}  Source/status: {f.get('source')}/{f.get('status')}")
        print(f"Issue: {f.get('message')}")
        if f.get("why"):
            print(f"Rationale: {f.get('why')}")
        if f.get("path"):
            print(f"Component path: {f.get('path')}")
        if f.get("evidence"):
            print(f"Evidence: {f.get('evidence')}")
        if f.get("trigger_path"):
            print(f"Trigger path: {' → '.join(f.get('trigger_path') or [])}")
        rn = f.get("runtime_node")
        if rn:
            print(f"Runtime node: type={rn.get('type')} text={rn.get('text')!r} desc={rn.get('description')!r} "
                  f"bounds={rn.get('bounds_raw')} accessibilityId={rn.get('accessibilityId')}")
        if f.get("contract_id"):
            print(f"Contract: {f.get('contract_id')} facet={f.get('contract_facet')}")
        if f.get("snippet"):
            print("Source snippet:\n" + str(f["snippet"]).rstrip())
        print(f"Fix candidate: type={c.get('type')} safety={c.get('safety')} template={c.get('template')}")
        print(f"  Summary: {c.get('summary')}")
        if c.get("params"):
            interesting = {k: v for k, v in (c.get("params") or {}).items() if v not in (None, "", [], {})}
            print(f"  Params: {json.dumps(interesting, ensure_ascii=False)}")
        if p:
            print(f"  Fix plan: editable={p.get('editable')} applied={p.get('applied')} edits={len(p.get('edits') or [])}")
            for e in p.get("edits") or []:
                print(f"    - {e['kind']} @ {e.get('file')} offsets {e['start']}..{e['end']} → {truncate(e.get('replacement'), 120)!r}")
        nid = f.get("node_id") or f.get("related_static_node_id")
        n = (ir.get("nodes") or {}).get(nid) if nid else None
        if n:
            a = n.get("accessibility") or {}
            print(f"IR node {nid}: component={n.get('component')} role_inferred={n.get('role_inferred')} "
                  f"needs_role={n.get('needs_role_declaration')} accessible={n.get('accessible')}")
            print(f"  name={(n.get('name') or {}).get('value')!r}({(n.get('name') or {}).get('origin')}) "
                  f"level={(a.get('level') or {}).get('value')} group={a.get('group')} "
                  f"a11yText={(a.get('text') or {}).get('raw')!r} modifiers={n.get('modifier_names')}")
            if n.get("identifiers"):
                print(f"  identifiers={n.get('identifiers')} navigation_targets={n.get('navigation_targets')}")
        print(f"Template reference: references/{'06-fix-patterns-arkts.md' if f.get('language') == 'arkts' else '07-fix-patterns-cangjie.md'} / 05-rule-catalog.md")
    if len(matches) > args.limit:
        print(f"... {len(matches) - args.limit} more matches; narrow the query or raise --limit")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="a11y_audit.py",
        description="HarmonyOS accessibility audit and remediation engine (ArkTS + Cangjie; static/hybrid modes).")
    p.add_argument("--version", action="version", version=f"a11y_audit {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    def common(sp: argparse.ArgumentParser, needs_device: bool = False) -> None:
        sp.add_argument("--project", default=".", help="HarmonyOS project directory (default: current dir; searches upward for AppScope/build-profile.json5)")
        sp.add_argument("--out", default=None, help="Output directory (default: <project>/a11y_audit_output)")
        sp.add_argument("--sdk", default=None, help="HarmonyOS SDK path (overrides auto-detection)")
        sp.add_argument("--hdc", default=None, help="hdc executable path (overrides auto-detection)")
        sp.add_argument("--config", default=None, help="Config file path (default: <project>/.a11y-audit.json)")
        if needs_device:
            sp.add_argument("--device", default=None, help="hdc target SN/address (default: first device)")
            sp.add_argument("--hap", default=None, help="Install/update the given hap before launching the app")
            sp.add_argument("--no-launch", action="store_true", help="Do not run aa start automatically (app already in foreground)")
            sp.add_argument("--screenshots", action="store_true", help="Also save a screenshot per step (snapshot_display)")

    sp = sub.add_parser("profile", help="Detect language, compatible versions, SDK/hdc paths and capabilities")
    common(sp)
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_profile)

    sp = sub.add_parser("scan", help="Static scan: build Semantic IR / contracts / rule findings")
    common(sp)
    sp.add_argument("--path", default=None, help="Business path JSON (links contracts to trigger paths)")
    sp.add_argument("--contracts", default=None, help="Contract override file (replaces project .a11y-audit/contracts.json)")
    sp.set_defaults(func=cmd_scan)

    sp = sub.add_parser("capture", help="Hybrid mode: replay a business path over hdc and capture component + accessibility trees (without --path: baseline only and export interactive targets)")
    common(sp, needs_device=True)
    sp.add_argument("--path", default=None, help="Business path JSON (steps)")
    sp.add_argument("--wait", type=float, default=2.0, help="Seconds to wait after launching the app (default 2.0)")
    sp.set_defaults(func=cmd_capture)

    sp = sub.add_parser("analyze", help="Analyze captured dual trees, produce runtime findings and merge findings.json")
    common(sp)
    sp.add_argument("--subdir", default="dynamic", help="Dynamic capture subdirectory (default dynamic; verification replay is dynamic_after)")
    sp.set_defaults(func=cmd_analyze)

    sp = sub.add_parser("fix", help="Generate templated fix plan/patches from findings; --apply applies fixes")
    common(sp)
    sp.add_argument("--apply", action="store_true", help="Apply fixes (safe only by default; add --include-review for review items)")
    sp.add_argument("--include-review", action="store_true", help="Also apply review-level exact edits (requires human confirmation)")
    sp.add_argument("--rule", action="append", default=None, help="Only apply the given rule (repeatable), e.g. --rule A11Y-NAME-001")
    sp.add_argument("--fingerprint", action="append", default=None, help="Only apply the finding with the given fingerprint (repeatable)")
    sp.set_defaults(func=cmd_fix)

    sp = sub.add_parser("rollback", help="Restore files from fix backups (default: latest backup)")
    common(sp)
    sp.add_argument("--backup", default=None, help="Backup directory name or path (default: latest under fixes/backups)")
    sp.set_defaults(func=cmd_rollback)

    sp = sub.add_parser("explain", help="Explain a finding: evidence, IR node, fix params/edits, runtime evidence")
    common(sp)
    sp.add_argument("query", help="Rule ID (e.g. A11Y-NAME-001), fingerprint, or substring")
    sp.add_argument("--limit", type=int, default=3, help="Maximum matches to show (default 3)")
    sp.set_defaults(func=cmd_explain)

    sp = sub.add_parser("verify", help="Verify: static rescan; replay and recapture dual trees when a business path exists; optional build command")
    common(sp, needs_device=True)
    sp.add_argument("--path", default=None, help="Business path JSON (defaults to dynamic/business_path.json)")
    sp.add_argument("--build-cmd", default=None, help="Build/check command (run in the project root; can also set build_cmd in config)")
    sp.add_argument("--strict", action="store_true", help="Exit non-zero on new critical/serious findings, build failure, or dynamic verification failure/new findings")
    sp.set_defaults(func=cmd_verify)

    sp = sub.add_parser("report", help="Generate final report.md / report.json / report.html / report.sarif / human_confirmation.md")
    common(sp)
    sp.set_defaults(func=cmd_report)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("Interrupted", file=sys.stderr)
        return 130
    except Exception as e:  # noqa: BLE001
        print(f"[error] {type(e).__name__}: {e}", file=sys.stderr)
        return 1
