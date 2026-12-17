"""Semantic Contract Model (SCM).

A contract states what a UI object must *mean* to assistive technology,
independently of whether it is implemented in ArkTS or Cangjie:

    intent + trigger path + obligations[role/name/name_dynamic/state/focusable/
    touch_target/focus_structure/description] + status + evidence

Contracts are auto-derived from the Semantic IR as `inferred`, then can be
confirmed/overridden by a project-level contract file (human-in-the-loop).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from . import SCHEMA_VERSION
from .profile import load_config
from .util import load_json, now_iso, save_json

OBLIGATION_FACETS = (
    "role", "name", "name_dynamic", "state", "focusable", "focus_structure",
    "touch_target", "description", "announce",
)

INTERACTIVE_ROLE_EXPECT = {"text": "button", "image": "button", "container": "button",
                           "custom": "button", "textfield": "textfield"}


def _steps_paths(path_plan: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Return cumulative natural-language trigger paths for each step."""
    if not path_plan or not isinstance(path_plan.get("steps"), list):
        return []
    out = []
    cumulative = ["Launch the app into its initial page"]
    for idx, st in enumerate(path_plan.get("steps", [])):
        action = st.get("action", "")
        target = st.get("target") or {}
        label = st.get("note") or st.get("page")
        if not label:
            if action in ("click", "double_click", "long_click"):
                t = target.get("text") or target.get("key") or target.get("type") or f"({target.get('x')},{target.get('y')})"
                label = f"Tap \"{t}\""
            elif action == "input":
                label = f"Type \"{target.get('text', st.get('text', ''))}\" into the input"
            elif action in ("swipe", "fling"):
                label = f"Swipe {st.get('direction', 'up')}"
            elif action == "back":
                label = "Navigate back"
            elif action == "wait":
                label = f"Wait {st.get('seconds', 1)}s"
            elif action == "snapshot":
                label = st.get("label") or "Capture current page"
            else:
                label = action
        if action == "wait" and idx > 0 and not st.get("page"):
            continue
        cumulative = cumulative + [label]
        out.append({
            "step_index": idx,
            "label": st.get("label") or (st.get("page") or ""),
            "page": st.get("page"),
            "targets": [str(v) for v in target.values() if isinstance(v, (str, int))],
            "path": list(cumulative),
        })
    return out


def _match_trigger(node: Dict[str, Any], paths: List[Dict[str, Any]]) -> List[str]:
    if not paths:
        return []
    page = node.get("page_guess") or ""
    name = (node.get("name") or {}).get("value") or ""
    icon = (node.get("icon_hint") or {}).get("icon_key") or ""
    for p in paths:
        pg = (p.get("page") or "")
        if pg and (pg == page or pg in page or page in pg):
            return [f"{x}" for x in p["path"]]
    for p in paths:
        for t in p.get("targets", []):
            if name and (t == name or (len(t) >= 2 and (t in name or name in t))):
                return list(p["path"])
            if icon and icon.lower() in t.lower():
                return list(p["path"])
    return []


def _intent(node: Dict[str, Any]) -> str:
    comp = node["component"]
    name = (node.get("name") or {}).get("value")
    icon = (node.get("icon_hint") or {}).get("icon_key")
    state_hint = ""
    if node.get("toggle_vars"):
        state_hint = f", state var {', '.join(node['toggle_vars'])}"
    bits = [f"{comp} component"]
    if name and name != "<dynamic>":
        bits.append(f"\"{name}\"")
    if icon:
        bits.append(f"(icon: {icon})")
    if state_hint:
        bits.append(state_hint)
    return " ".join(bits)


def derive_obligations(node: Dict[str, Any], min_target_vp: float = 48) -> List[Dict[str, Any]]:
    ob: List[Dict[str, Any]] = []
    comp = node["component"]
    interactive = bool(node.get("interactive"))
    click_like = bool(node.get("click_like"))
    role = node.get("role_inferred") or "generic"

    if interactive:
        expected_role = node.get("role_explicit") or (
            "button" if node.get("needs_role_declaration") else role
        )
        if expected_role in ("custom", "container", "generic"):
            expected_role = "button"
        ob.append({"facet": "role", "required": True, "expect": expected_role,
                   "status": "inferred",
                   "basis": f"component={comp}, clickable={click_like}"})
        ob.append({"facet": "name", "required": True,
                   "expect": {"type": "literal_or_dynamic", "value": None},
                   "status": "inferred",
                   "basis": "Interactive controls must have an accessible name; use business language, not the icon file name"})
        toggles = bool(node.get("toggle_vars")) or comp in ("Toggle", "Checkbox", "Radio", "CheckboxGroup")
        if toggles:
            ob.append({"facet": "name_dynamic", "required": True,
                       "expect": {"vars": node.get("toggle_vars") or [], "kind": "state_ternary"},
                       "status": "inferred",
                       "basis": "Stateful toggle controls should have distinct names or state semantics per state"})
            ob.append({"facet": "state", "required": True,
                       "expect": {"states": ["checked/selected/on", "unchecked/selected/off"]},
                       "status": "inferred",
                       "basis": "Checked/on state must be exposed by a semantic component or accessibility state attribute"})
        ob.append({"facet": "focusable", "required": True, "expect": True, "status": "inferred",
                   "basis": "Interactive elements must be focusable by the screen reader"})
        ob.append({"facet": "touch_target", "required": True,
                   "expect": {"min_vp": min_target_vp}, "status": "inferred",
                   "basis": "Clickable targets should be at least 48x48vp"})
        # group / focus structure
        child_texts = []
        for cid in node.get("child_ids", []):
            pass
        if click_like and node.get("is_container") and node.get("child_ids"):
            ob.append({"facet": "focus_structure", "required": True, "expect": "single_group",
                       "status": "inferred",
                       "basis": "Clickable composite containers should be exposed as a single semantic object"})
    elif comp in ("Image", "SymbolGlyph", "ImageSpan"):
        ob.append({"facet": "name", "required": "name_or_hidden",
                   "expect": {"type": "literal_or_dynamic", "value": None},
                   "status": "inferred",
                   "basis": "Meaningful images need accessibility text; decorative images should set accessibilityLevel('no')"})
        ob.append({"facet": "role", "required": False, "expect": "image", "status": "inferred"})
    elif comp in ("TextInput", "TextArea", "Search"):
        ob.append({"facet": "name", "required": True,
                   "expect": {"type": "literal_or_dynamic", "value": None}, "status": "inferred",
                   "basis": "Input controls need an accessible label (accessibilityText, or accessibilityTextHint + placeholder)"})
        ob.append({"facet": "role", "required": True, "expect": "textfield", "status": "inferred"})
    return ob


def derive_contracts(ir: Dict[str, Any], profile: Dict[str, Any],
                     path_plan: Optional[Dict[str, Any]] = None,
                     out_dir: Optional[str] = None) -> Dict[str, Any]:
    nodes = ir.get("nodes", {})
    cfg = profile.get("config", {}) or {}
    min_vp = float(cfg.get("min_touch_target_vp", 48) or 48)
    paths = _steps_paths(path_plan)
    contracts: List[Dict[str, Any]] = []
    idx = 0
    for nid in sorted(nodes.keys()):
        n = nodes[nid]
        interesting = bool(n.get("interactive")) or n["component"] in (
            "Image", "SymbolGlyph", "ImageSpan", "TextInput", "TextArea", "Search")
        if not interesting:
            continue
        idx += 1
        ob = derive_obligations(n, min_vp)
        if not ob:
            continue
        label = (n.get("name") or {}).get("value")
        if not label or label == "<dynamic>":
            label = (n.get("icon_hint") or {}).get("icon_key") or n["component"]
        contracts.append({
            "id": f"C-{idx:04d}",
            "source_node_id": nid,
            "language": n["language"],
            "file": n["file"],
            "line": n["line"],
            "component": n["component"],
            "page": n.get("page_guess"),
            "scope": n.get("scope"),
            "intent": _intent(n),
            "label_hint": label,
            "trigger_path": _match_trigger(n, paths),
            "obligations": ob,
            "source_snapshot": {
                "name": n.get("name", {}).get("value"),
                "name_origin": n.get("name", {}).get("origin"),
                "accessibility_level": (n.get("accessibility", {}).get("level") or {}).get("value"),
                "group": (n.get("accessibility") or {}).get("group"),
                "role_inferred": n.get("role_inferred"),
            },
            "status": "inferred",
            "origin": "auto-derived",
            "notes": [],
        })
    model = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now_iso(),
        "project_root": ir.get("project_root"),
        "language": profile.get("language"),
        "api_version": profile.get("api_version"),
        "min_touch_target_vp": min_vp,
        "path_name": (path_plan or {}).get("name") if path_plan else None,
        "contracts": contracts,
        "stats": {"total": len(contracts), "inferred": len(contracts), "confirmed": 0},
    }
    if out_dir:
        save_json(Path(out_dir) / "static" / "contracts.inferred.json", model)
    return model


def _node_label(ir: Dict[str, Any], node_id: str) -> Optional[str]:
    n = (ir.get("nodes") or {}).get(node_id)
    if not n:
        return None
    return (n.get("name") or {}).get("value")


def _override_matches(ov: Dict[str, Any], c: Dict[str, Any], ir: Dict[str, Any]) -> bool:
    if ov.get("id") and ov["id"] in (c["id"], c.get("source_node_id")):
        return True
    m = ov.get("match")
    if not isinstance(m, dict):
        return False
    if m.get("file") and not str(c.get("file", "")).endswith(str(m["file"])):
        return False
    if m.get("component") and m["component"] != c.get("component"):
        return False
    if m.get("page") and m["page"] != c.get("page"):
        return False
    if m.get("line") is not None and abs(int(m["line"]) - int(c.get("line", 0))) > 2:
        return False
    if m.get("label_hint") and m["label_hint"] != c.get("label_hint"):
        # also allow matching IR node accessible name
        nm = _node_label(ir, c.get("source_node_id", ""))
        if m["label_hint"] != nm:
            return False
    return True


def load_overrides(project: Path, profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    cfg = profile.get("config", {}) or {}
    cands = []
    if cfg.get("contracts_path"):
        cp = Path(str(cfg["contracts_path"])).expanduser()
        if not cp.is_absolute():
            cp = project / cp
        cands.append(cp)
    cands.extend([project / ".a11y-audit" / "contracts.json", project / "a11y-contracts.json"])
    for p in cands:
        if p.is_file():
            obj = load_json(p, None)
            if isinstance(obj, dict):
                return obj.get("overrides") or obj.get("contracts") or []
            if isinstance(obj, list):
                return obj
    return []


def apply_overrides(contracts_model: Dict[str, Any], ir: Dict[str, Any], project: Path,
                    profile: Dict[str, Any]) -> Dict[str, Any]:
    overrides = load_overrides(project, profile)
    applied = 0
    unmatched = []
    for ov in overrides:
        if not isinstance(ov, dict):
            continue
        hit = False
        for c in contracts_model["contracts"]:
            if not _override_matches(ov, c, ir):
                continue
            hit = True
            applied += 1
            c["origin"] = "override"
            if ov.get("status"):
                c["status"] = ov["status"]
            elif c["status"] == "inferred":
                c["status"] = "confirmed"
            for k in ("intent", "trigger_path", "notes", "waived_reason"):
                if k in ov:
                    c[k] = ov[k]
            for ob_new in ov.get("obligations", []) or []:
                facet = ob_new.get("facet")
                if facet not in OBLIGATION_FACETS:
                    continue
                existing = next((o for o in c["obligations"] if o.get("facet") == facet), None)
                if existing:
                    existing.update({k: v for k, v in ob_new.items() if k != "facet"})
                    existing["status"] = ob_new.get("status", "confirmed")
                    existing["basis"] = ob_new.get("basis", existing.get("basis", "override"))
                else:
                    c["obligations"].append({**ob_new, "status": ob_new.get("status", "confirmed")})
        if not hit:
            unmatched.append(ov)
    contracts_model["overrides"] = {"applied": applied, "unmatched": len(unmatched),
                                    "unmatched_items": unmatched[:20]}
    contracts_model["stats"] = {
        "total": len(contracts_model["contracts"]),
        "inferred": sum(1 for c in contracts_model["contracts"] if c["status"] == "inferred"),
        "confirmed": sum(1 for c in contracts_model["contracts"] if c["status"] == "confirmed"),
        "waived": sum(1 for c in contracts_model["contracts"] if c["status"] == "waived"),
    }
    return contracts_model


def contract_index(model: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {c["source_node_id"]: c for c in model.get("contracts", []) if c.get("source_node_id")}


def get_facet(contract: Optional[Dict[str, Any]], facet: str) -> Optional[Dict[str, Any]]:
    if not contract:
        return None
    for o in contract.get("obligations", []):
        if o.get("facet") == facet:
            return o
    return None


def expected_label(contract: Optional[Dict[str, Any]]) -> Optional[str]:
    ob = get_facet(contract, "name")
    if not ob:
        return None
    exp = ob.get("expect")
    if isinstance(exp, dict):
        val = exp.get("value")
        if isinstance(val, str) and val and not val.startswith("<"):
            return val
        if isinstance(val, list) and val:
            return " / ".join(str(v) for v in val)
    elif isinstance(exp, str) and exp and exp not in ("literal_or_dynamic",):
        return None
    return None


def save_confirmed_template(contracts_model: Dict[str, Any], out_dir: Path) -> Path:
    """Write an override file skeleton the reviewer can copy into .a11y-audit/contracts.json."""
    p = out_dir / "contracts" / "contracts.overrides.template.json"
    data = {
        "schema_version": SCHEMA_VERSION,
        "overrides": [
            {
                "id": c["id"],
                "status": "confirmed",
                "intent": c["intent"],
                "trigger_path": c["trigger_path"],
                "obligations": [
                    {"facet": "name", "expect": {"type": "literal", "value": c.get("label_hint") or ""},
                     "basis": "Human-confirmed business label"}
                ],
                "_comment": f"{c['file']}:{c['line']} {c['component']}",
            }
            for c in contracts_model.get("contracts", [])[:50]
        ],
    }
    save_json(p, data)
    return p


def evaluate_conformance(ir: Dict[str, Any], contracts_model: Dict[str, Any],
                         findings: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Evaluate each contract obligation against IR + active findings.

    Returns a conformance matrix with met / unmet / undetermined / waived status
    and a (non-certifying) conformance rate. Findings always win as `unmet`.
    """
    nodes = ir.get("nodes", {}) or {}
    cfg_min_vp = float(contracts_model.get("min_touch_target_vp", 48) or 48)
    hits: Dict[tuple, List[str]] = {}
    for f in findings:
        if f.get("status") == "waived":
            continue
        nid, facet = f.get("node_id"), f.get("contract_facet")
        if nid and facet:
            hits.setdefault((nid, facet), []).append(f["rule"])

    def result(facet: str, required: Any, node: Optional[Dict[str, Any]], contract_status: str):
        if contract_status == "waived":
            return "waived", ["contract_status=waived"]
        rules = hits.get((node["id"], facet), []) if node else []
        if rules:
            return "unmet", [f"finding={r}" for r in sorted(set(rules))]
        if node is None:
            return "undetermined", ["source node no longer exists in IR"]
        if required is not True and required != "name_or_hidden":
            return "met", ["optional obligation"]
        acc = node.get("accessibility") or {}
        name = node.get("name") or {}
        comp = node.get("component")
        st = node.get("style") or {}
        if facet == "role":
            if node.get("needs_role_declaration"):
                return "unmet", ["needs_role_declaration=true"]
            return "met", [f"role={node.get('role_explicit') or node.get('role_inferred')}"]
        if facet == "name":
            if required == "name_or_hidden":
                if (not name.get("empty") and not name.get("weak")) or not node.get("accessible"):
                    return "met", ["named or hidden from accessibility"]
                return "unmet", ["no accessible name and not hidden"]
            if comp in ("TextInput", "TextArea", "Search"):
                if acc.get("text") or acc.get("text_hint"):
                    return "met", ["input has accessibilityText/TextHint"]
                return "unmet", ["input has no accessible label"]
            if not name.get("empty") and not name.get("weak"):
                return "met", [f"name={name.get('value')} ({name.get('origin')})"]
            return "unmet", ["no usable accessible name"]
        if facet == "name_dynamic":
            at = acc.get("text_analysis") or {}
            tx = node.get("text") or {}
            if at.get("dynamic") or tx.get("dynamic"):
                return "met", ["dynamic name expression detected"]
            return "unmet", ["name is static while state toggles"]
        if facet == "state":
            if node.get("is_native_toggle") or acc.get("checked") or acc.get("selected"):
                return "met", ["native toggle or accessibilityChecked/Selected"]
            return "undetermined", ["custom control: verify state semantics at runtime"]
        if facet == "focusable":
            if node.get("accessible") and node.get("interactive"):
                return "met", ["accessible & interactive"]
            return "unmet", ["interactive node hidden from accessibility"]
        if facet == "focus_structure":
            if acc.get("group"):
                return "met", ["accessibilityGroup(true)"]
            if node.get("is_container") and node.get("click_like"):
                return "undetermined", ["clickable container without group; verify runtime focus"]
            return "met", ["no composite focus requirement"]
        if facet == "touch_target":
            if st.get("has_response_region"):
                return "met", ["responseRegion present"]
            ws = [(st.get("width") or {}), (st.get("height") or {})]
            if all(w.get("value") is not None and not w.get("percent") and w.get("unit") in ("vp", None) and
                   float(w["value"]) >= cfg_min_vp for w in ws):
                return "met", ["explicit width/height meet threshold"]
            return "undetermined", ["dimensions not provable statically; verify with dynamic rule"]
        if facet in ("description", "announce"):
            return "undetermined", ["manual / runtime verification required"]
        return "undetermined", ["no static evaluator"]

    rows = []
    counts = {"met": 0, "unmet": 0, "undetermined": 0, "waived": 0}
    req_unmet = req_undetermined = req_total = 0
    contracts_fully_met = 0
    for c in contracts_model.get("contracts", []):
        node = nodes.get(c.get("source_node_id"))
        cstatus = c.get("status", "inferred")
        obs = []
        c_met = True
        for ob in c.get("obligations", []):
            facet = ob.get("facet", "")
            required = ob.get("required")
            res, reason = result(facet, required, node, cstatus)
            counts[res] = counts.get(res, 0) + 1
            is_req = required is True or required == "name_or_hidden"
            if is_req:
                req_total += 1
                if res == "unmet":
                    req_unmet += 1
                    c_met = False
                elif res == "undetermined":
                    req_undetermined += 1
                    c_met = False
            obs.append({"facet": facet, "required": required, "expect": ob.get("expect"),
                        "status": res, "reason": reason, "finding_rules": sorted(set(hits.get((c.get("source_node_id"), facet), [])))})
        if cstatus != "waived" and c_met:
            contracts_fully_met += 1
        rows.append({
            "id": c["id"], "intent": c.get("intent"), "file": c.get("file"), "line": c.get("line"),
            "page": c.get("page"), "component": c.get("component"), "contract_status": cstatus,
            "conformant": cstatus != "waived" and c_met, "obligations": obs,
        })
    denom = counts["met"] + counts["unmet"] + counts["undetermined"]
    return {
        "schema_version": "1.0",
        "generated_at": now_iso(),
        "summary": {
            "contracts": len(rows),
            "contracts_fully_met": contracts_fully_met,
            "obligations": sum(counts.values()),
            "met": counts["met"], "unmet": counts["unmet"],
            "undetermined": counts["undetermined"], "waived": counts["waived"],
            "required": req_total, "required_unmet": req_unmet,
            "required_undetermined": req_undetermined,
            "conformance_rate": round(100.0 * counts["met"] / denom, 1) if denom else 100.0,
        },
        "contracts": rows,
    }
