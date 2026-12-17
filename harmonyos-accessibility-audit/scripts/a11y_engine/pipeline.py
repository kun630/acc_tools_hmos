"""End-to-end pipeline orchestration and verification."""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import SCHEMA_VERSION
from .contracts import apply_overrides, derive_contracts, evaluate_conformance, save_confirmed_template
from .dynamic import analyze_dynamic, capture
from .navigation_graph import build_navigation_graph
from .profile import build_profile
from .rules import evaluate_static, RULES
from .semantic_diff import diff_ir
from .semantic_ir import build_ir
from .util import load_json, now_iso, save_json, write_text


# ---------------------------------------------------------------------------
# Scan / merge
# ---------------------------------------------------------------------------

def ensure_profile(project_dir: str, out_dir: str, sdk: Optional[str] = None,
                   hdc: Optional[str] = None, config_path: Optional[str] = None,
                   refresh: bool = False) -> Dict[str, Any]:
    out = Path(out_dir)
    p = out / "profile.json"
    if p.is_file() and not refresh and not (sdk or hdc or config_path):
        prof = load_json(p, None)
        if prof:
            project = Path(project_dir).resolve()
            # Rebuild if a project config file is newer than the cached profile.
            newest_cfg = None
            for name in (".a11y-audit.json", "a11y-audit.config.json"):
                cp = project / name
                if cp.is_file() and (newest_cfg is None or cp.stat().st_mtime > newest_cfg):
                    newest_cfg = cp.stat().st_mtime
            if newest_cfg is None or newest_cfg <= p.stat().st_mtime:
                return prof
    return build_profile(project_dir, sdk, hdc, str(out), config_path)


def run_scan(project_dir: str, out_dir: str, profile: Dict[str, Any], path_file: Optional[str] = None,
             contracts_file: Optional[str] = None) -> Dict[str, Any]:
    out = Path(out_dir)
    ir = build_ir(project_dir, str(out))
    path_plan = load_json(path_file, None) if path_file else None
    if isinstance(path_plan, dict) and path_plan.get("steps") is not None:
        save_json(out / "static" / "business_path.json", path_plan)
    else:
        existing = load_json(out / "static" / "business_path.json", None)
        path_plan = existing if isinstance(existing, dict) else None
    contracts = derive_contracts(ir, profile, path_plan, str(out))
    if contracts_file:
        # merge explicit contracts file into project-level override lookup by temporarily reading it
        import json
        try:
            obj = json.loads(Path(contracts_file).read_text(encoding="utf-8"))
            ovs = obj.get("overrides") or obj.get("contracts") or [] if isinstance(obj, dict) else obj
            # apply directly via monkeypatch-free path: write into contracts_model by reusing helper
            prof2 = dict(profile)
            prof2["config"] = dict(profile.get("config") or {})
            prof2["config"]["contracts_path"] = str(Path(contracts_file).resolve())
            contracts = apply_overrides(contracts, ir, Path(project_dir).resolve(), prof2)
        except Exception:  # noqa: BLE001
            contracts = apply_overrides(contracts, ir, Path(project_dir).resolve(), profile)
    else:
        contracts = apply_overrides(contracts, ir, Path(project_dir).resolve(), profile)
    save_json(out / "static" / "contracts.json", contracts)
    save_confirmed_template(contracts, out)
    static_model = evaluate_static(ir, profile, contracts, str(out))
    save_json(out / "static" / "current_findings.json", static_model)
    if not (out / "static" / "baseline_findings.json").exists():
        save_json(out / "static" / "baseline_findings.json", static_model)
    if not (out / "static" / "baseline_ir.json").exists():
        save_json(out / "static" / "baseline_ir.json", ir)
    conformance = evaluate_conformance(ir, contracts, static_model.get("findings", []))
    save_json(out / "static" / "contract_conformance.json", conformance)
    graph = build_navigation_graph(project_dir, ir)
    save_json(out / "static" / "navigation_graph.json", graph)
    merge_out(out, profile, static_model)
    return {"ir": ir, "contracts": contracts, "static": static_model, "path_plan": path_plan,
            "conformance": conformance, "navigation_graph": graph}


def analyze_dynamic_and_merge(project_dir: str, out_dir: str, profile: Dict[str, Any],
                              subdir: str = "dynamic", baseline: bool = True) -> Dict[str, Any]:
    out = Path(out_dir)
    ir = load_json(out / "static" / "ir.json", None)
    if not ir:
        ir = build_ir(project_dir, str(out))
    dyn = analyze_dynamic(ir, profile, str(out), subdir=subdir)
    if subdir == "dynamic" and baseline:
        b = out / "dynamic" / "baseline_dynamic.json"
        if not b.exists():
            save_json(b, dyn)
    static_model = load_json(out / "static" / "current_findings.json", None) or {"findings": []}
    merge_out(out, profile, static_model, [dyn])
    return dyn


def merge_out(out: Path, profile: Dict[str, Any], static_model: Dict[str, Any],
              dynamic_models: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Write canonical out/findings.json from current static + dynamic analysis files."""
    if dynamic_models is None:
        dynamic_models = []
        # After hybrid verification, prefer the replayed (after-fix) dynamic findings.
        cand = out / "dynamic_after" / "dynamic_findings.json"
        if not cand.exists():
            cand = out / "dynamic" / "dynamic_findings.json"
        d = load_json(cand, None)
        if d:
            dynamic_models.append(d)
    static_findings = static_model.get("findings", [])
    dyn_findings: List[Dict[str, Any]] = []
    for dm in dynamic_models:
        dyn_findings.extend(dm.get("findings", []))
    by_static: Dict[str, List[Dict[str, Any]]] = {}
    for d in dyn_findings:
        nid = d.get("related_static_node_id")
        if nid:
            by_static.setdefault(nid, []).append({
                "fingerprint": d.get("fingerprint"), "rule": d["rule"], "step_id": d.get("step_id"),
                "step_label": d.get("step_label"), "page": d.get("page"), "message": d.get("message"),
                "runtime_node": d.get("runtime_node"),
            })
    # verification annotations from latest verification.json
    ver = load_json(out / "verification.json", None)
    status_map: Dict[str, str] = {}
    if ver:
        for item in (ver.get("static") or {}).get("remaining", []):
            status_map[item.get("fingerprint")] = "remaining"
        for item in (ver.get("static") or {}).get("new", []):
            status_map[item.get("fingerprint")] = "new"
        for item in (ver.get("static") or {}).get("resolved", []):
            status_map[item.get("fingerprint")] = "resolved"
    for f in static_findings:
        if f.get("fingerprint") in status_map:
            f["verification_status"] = status_map[f["fingerprint"]]
        if f.get("node_id") in by_static:
            f["dynamic_evidence"] = by_static[f["node_id"]]
    merged = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now_iso(),
        "project_root": profile.get("project_root"),
        "language": profile.get("language"),
        "mode": "hybrid" if dyn_findings or (out / "dynamic" / "manifest.json").exists() else "static",
        "static_findings": static_findings,
        "dynamic_findings": dyn_findings,
        "dynamic_by_static": by_static,
        "stats": {
            "static_total": len([f for f in static_findings if f.get("status") != "waived"]),
            "static_by_severity": _count(static_findings, "severity"),
            "dynamic_total": len(dyn_findings),
            "dynamic_by_severity": _count(dyn_findings, "severity"),
        },
    }
    save_json(out / "findings.json", merged)
    return merged


def _count(items: List[Dict[str, Any]], key: str) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for it in items:
        if it.get("status") == "waived":
            continue
        v = str(it.get(key))
        out[v] = out.get(v, 0) + 1
    return out


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------

def _fp(f: Dict[str, Any]) -> str:
    return str(f.get("fingerprint") or f.get("rule_key") or f"{f.get('rule')}|{f.get('file')}|{f.get('line')}")


def _brief(f: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "fingerprint": _fp(f), "rule_key": f.get("rule_key"), "rule": f.get("rule"),
        "title": f.get("title"), "severity": f.get("severity"), "file": f.get("file"),
        "line": f.get("line"), "component": f.get("component"), "name": f.get("name"),
        "page": f.get("page"), "step_id": f.get("step_id"), "step_label": f.get("step_label"),
        "source": f.get("source"), "message": f.get("message"),
    }


def _cmp_key(f: Dict[str, Any]) -> str:
    """Stable comparison key: rule_key excludes display names and line numbers."""
    return str(f.get("rule_key") or _fp(f))


def compare_findings(before: List[Dict[str, Any]], after: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Multiset comparison by stable rule_key (renames/line shifts stay 'remaining')."""
    from collections import Counter
    b_active = [f for f in before if f.get("status") != "waived"]
    a_active = [f for f in after if f.get("status") != "waived"]
    bc = Counter(_cmp_key(f) for f in b_active)
    ac = Counter(_cmp_key(f) for f in a_active)
    resolved: List[Dict[str, Any]] = []
    remaining: List[Dict[str, Any]] = []
    new: List[Dict[str, Any]] = []
    b_used: Counter = Counter()
    for f in b_active:
        k = _cmp_key(f)
        if b_used[k] < ac.get(k, 0):
            b_used[k] += 1
            continue
        resolved.append(_brief(f))
    a_used: Counter = Counter()
    for f in a_active:
        k = _cmp_key(f)
        a_used[k] += 1
        if a_used[k] <= bc.get(k, 0):
            remaining.append(_brief(f))
        else:
            new.append(_brief(f))
    return {"resolved": resolved, "remaining": remaining, "new": new,
            "before_count": len(b_active), "after_count": len(a_active)}


def _run_build(project: Path, cmd: str) -> Dict[str, Any]:
    try:
        cp = subprocess.run(cmd, shell=True, cwd=str(project), capture_output=True, text=True, timeout=900)
        out = (cp.stdout or "") + ("\n" + cp.stderr if cp.stderr else "")
        tail = out[-6000:]
        ok = cp.returncode == 0
        return {"cmd": cmd, "returncode": cp.returncode, "ok": ok, "output_tail": tail,
                "summary": "Build/check passed" if ok else f"Build/check failed (rc={cp.returncode})"}
    except subprocess.TimeoutExpired:
        return {"cmd": cmd, "returncode": 124, "ok": False, "output_tail": "", "summary": "Timed out (900s)"}
    except Exception as e:  # noqa: BLE001
        return {"cmd": cmd, "returncode": -1, "ok": False, "output_tail": str(e), "summary": f"Unable to execute: {e}"}


def run_verify(project_dir: str, out_dir: str, profile: Dict[str, Any], path_file: Optional[str] = None,
               build_cmd: Optional[str] = None, device: Optional[str] = None, hap: Optional[str] = None,
               no_launch: bool = False, screenshots: bool = False) -> Dict[str, Any]:
    project = Path(project_dir).resolve()
    out = Path(out_dir)
    baseline_static = load_json(out / "static" / "baseline_findings.json", None) \
        or load_json(out / "static" / "current_findings.json", None) or {"findings": []}
    # 1) static rescan
    scan = run_scan(project_dir, str(out), profile)
    static_cmp = compare_findings(baseline_static.get("findings", []), scan["static"].get("findings", []))
    # 1b) semantic IR diff (what actually changed on each node)
    baseline_ir = load_json(out / "static" / "baseline_ir.json", None)
    semantic_diff = diff_ir(baseline_ir or scan["ir"], scan["ir"])
    save_json(out / "semantic_diff.json", semantic_diff)
    verification: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now_iso(),
        "project_root": str(project),
        "static": static_cmp,
        "semantic_diff": semantic_diff.get("summary", {}),
        "dynamic": {"attempted": False},
        "build": None,
        "summary": {},
    }
    # 2) dynamic verify (same business path)
    cfg = profile.get("config") or {}
    pf = path_file
    if not pf:
        cand = out / "dynamic" / "business_path.json"
        if cand.is_file():
            pf = str(cand)
    if pf and Path(pf).is_file():
        baseline_dyn = load_json(out / "dynamic" / "baseline_dynamic.json", None) \
            or load_json(out / "dynamic" / "dynamic_findings.json", None)
        try:
            man = capture(project_dir, str(out), profile, path_file=pf, device=device or cfg.get("device"),
                          hap=hap, no_launch=no_launch, screenshots=screenshots, subdir="dynamic_after")
            if man.get("status") != "ok":
                verification["dynamic"] = {"attempted": True, "ok": False,
                                           "error": man.get("error") or f"capture status={man.get('status')}",
                                           "manifest": str(out / "dynamic_after" / "manifest.json")}
            else:
                after_dyn = analyze_dynamic(scan["ir"], profile, str(out), subdir="dynamic_after")
                if baseline_dyn:
                    dyn_cmp = compare_findings(baseline_dyn.get("findings", []), after_dyn.get("findings", []))
                    dyn_cmp.update({"attempted": True, "ok": True,
                                    "manifest": str(out / "dynamic_after" / "manifest.json"),
                                    "notes": after_dyn.get("notes", [])})
                    verification["dynamic"] = dyn_cmp
                else:
                    verification["dynamic"] = {"attempted": True, "ok": False,
                                               "error": "Missing dynamic baseline dynamic/baseline_dynamic.json; cannot compare before/after",
                                               "after_total": len(after_dyn.get("findings", []))}
        except Exception as e:  # noqa: BLE001
            verification["dynamic"] = {"attempted": True, "ok": False, "error": str(e)}
    elif pf:
        verification["dynamic"] = {"attempted": False, "skipped_reason": f"Business path file does not exist: {pf}"}
    else:
        verification["dynamic"] = {"attempted": False, "skipped_reason": "Static mode or no business path provided; dynamic verification skipped"}

    # 3) optional build/lint check
    bcmd = build_cmd or cfg.get("build_cmd")
    if bcmd:
        verification["build"] = _run_build(project, str(bcmd))

    # 4) summary
    s = verification["summary"]
    s["resolved_static"] = len(static_cmp["resolved"])
    s["remaining_static"] = len(static_cmp["remaining"])
    s["new_static"] = len(static_cmp["new"])
    s["remaining_critical_serious_static"] = sum(
        1 for f in static_cmp["remaining"] if f.get("severity") in ("critical", "serious"))
    s["new_critical_serious_static"] = sum(
        1 for f in static_cmp["new"] if f.get("severity") in ("critical", "serious"))
    if verification["dynamic"].get("ok"):
        s["resolved_dynamic"] = len(verification["dynamic"]["resolved"])
        s["remaining_dynamic"] = len(verification["dynamic"]["remaining"])
        s["new_dynamic"] = len(verification["dynamic"]["new"])
    else:
        s["resolved_dynamic"] = None
        s["remaining_dynamic"] = None
        s["new_dynamic"] = None
    if verification["build"] is not None:
        s["build_ok"] = verification["build"].get("ok")
    s["static_verification_passed"] = (s["new_critical_serious_static"] == 0)
    s["dynamic_verification_passed"] = (
        verification["dynamic"].get("ok") and len(verification["dynamic"].get("new", [])) == 0
        if verification["dynamic"].get("attempted") else None)
    save_json(out / "verification.json", verification)
    # update merged findings annotations
    static_model = scan["static"]
    merge_out(out, profile, static_model)
    return verification
