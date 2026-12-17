"""Semantic-level diff between the baseline IR and the post-fix IR.

Rule counts tell you whether a rule still fires; this module records *what
accessibility semantics actually changed* on each UI node (name, level, group,
role, modifiers, dimensions, colors, navigation, identifiers).
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

from . import SCHEMA_VERSION
from .util import now_iso

A11Y_FIELDS = {
    "name", "name_origin", "accessibilityText", "accessibilityDescription",
    "accessibilityLevel", "accessibilityGroup", "accessibilityRole",
    "accessibilityChecked", "accessibilitySelected", "virtual_node",
    "role_inferred", "needs_role_declaration", "click_like",
}


def _view(n: Dict[str, Any]) -> Dict[str, Any]:
    a = n.get("accessibility") or {}
    st = n.get("style") or {}
    at = a.get("text") or {}
    desc = a.get("description") or {}
    return {
        "name": (n.get("name") or {}).get("value"),
        "name_origin": (n.get("name") or {}).get("origin"),
        "accessibilityText": {"raw": at.get("raw"), "value": at.get("value"),
                              "dynamic": bool(at.get("dynamic"))} if at else None,
        "accessibilityDescription": desc.get("raw"),
        "accessibilityLevel": (a.get("level") or {}).get("value") or "auto",
        "accessibilityGroup": bool(a.get("group")),
        "accessibilityRole": (a.get("role") or {}).get("value"),
        "accessibilityChecked": (a.get("checked") or {}).get("raw"),
        "accessibilitySelected": (a.get("selected") or {}).get("raw"),
        "virtual_node": bool(a.get("virtual_node")),
        "role_inferred": n.get("role_inferred"),
        "needs_role_declaration": bool(n.get("needs_role_declaration")),
        "click_like": bool(n.get("click_like")),
        "modifiers": sorted(set(n.get("modifier_names") or [])),
        "width": (st.get("width") or {}).get("value"),
        "height": (st.get("height") or {}).get("value"),
        "fontSize": (st.get("fontSize") or {}).get("value"),
        "fontColor": (st.get("fontColor") or {}).get("hex"),
        "opacity": st.get("opacity"),
        "identifiers": n.get("identifiers") or {},
        "navigation_targets": n.get("navigation_targets") or [],
    }


def _ids(n: Dict[str, Any]) -> Tuple[str, ...]:
    ids = n.get("identifiers") or {}
    return tuple(f"{k}={v}" for k, v in sorted(ids.items()))


def diff_ir(before: Dict[str, Any], after: Dict[str, Any]) -> Dict[str, Any]:
    bn: Dict[str, Dict[str, Any]] = before.get("nodes", {}) or {}
    an: Dict[str, Dict[str, Any]] = after.get("nodes", {}) or {}
    b_sorted = sorted(bn.items(), key=lambda kv: (kv[1].get("file", ""), kv[1].get("line") or 0, kv[1].get("component") or ""))
    a_sorted = sorted(an.items(), key=lambda kv: (kv[1].get("file", ""), kv[1].get("line") or 0, kv[1].get("component") or ""))

    # Index before-nodes by (file, component)
    b_idx: Dict[Tuple[str, str], List[Tuple[str, Dict[str, Any]]]] = defaultdict(list)
    for bid, n in b_sorted:
        b_idx[(n.get("file", ""), n.get("component", ""))].append((bid, n))
    used_b: set = set()
    pairs: List[Tuple[str, str, Dict[str, Any], Dict[str, Any], str]] = []

    # Pass 1: identifiers (id/key) match regardless of line positions
    for aid, a in a_sorted:
        a_ids = set(_ids(a))
        if not a_ids:
            continue
        for bid, b in b_idx.get((a.get("file", ""), a.get("component", "")), []):
            if bid in used_b:
                continue
            if a_ids & set(_ids(b)):
                used_b.add(bid)
                pairs.append((aid, bid, a, b, "identifier"))
                break

    # Pass 2: positional match among remaining nodes of the same file+component
    a_remaining: Dict[Tuple[str, str], List[Tuple[str, Dict[str, Any]]]] = defaultdict(list)
    for aid, a in a_sorted:
        if not any(p[0] == aid for p in pairs):
            a_remaining[(a.get("file", ""), a.get("component", ""))].append((aid, a))
    for key, alist in a_remaining.items():
        blist = [(bid, b) for bid, b in b_idx.get(key, []) if bid not in used_b]
        for (aid, a), (bid, b) in zip(alist, blist):
            used_b.add(bid)
            pairs.append((aid, bid, a, b, "positional"))

    changed: List[Dict[str, Any]] = []
    changed_ids = set()
    for aid, bid, a, b, how in pairs:
        va, vb = _view(a), _view(b)
        changes = []
        for field in sorted(set(va) | set(vb)):
            if field in ("identifiers",):
                if va.get(field) != vb.get(field) and _ids(a) and _ids(b):
                    changes.append({"field": field, "before": va.get(field), "after": vb.get(field)})
                continue
            if va.get(field) != vb.get(field):
                changes.append({"field": field, "before": va.get(field), "after": vb.get(field)})
        if changes:
            changed_ids.add(aid)
            changed.append({
                "after_node_id": aid, "before_node_id": bid, "file": a.get("file"),
                "line": a.get("line"), "before_line": b.get("line"), "component": a.get("component"),
                "name_before": (b.get("name") or {}).get("value"), "name_after": (a.get("name") or {}).get("value"),
                "match": how,
                "changes": changes,
                "a11y_fields": sorted({c["field"] for c in changes} & A11Y_FIELDS),
            })

    # Unmatched after = added; unmatched before = removed
    a_matched = {p[0] for p in pairs}
    added = [{
        "node_id": aid, "file": n.get("file"), "line": n.get("line"), "component": n.get("component"),
        "name": (n.get("name") or {}).get("value"), "click_like": bool(n.get("click_like")),
    } for aid, n in a_sorted if aid not in a_matched]
    removed = [{
        "node_id": bid, "file": n.get("file"), "line": n.get("line"), "component": n.get("component"),
        "name": (n.get("name") or {}).get("value"), "click_like": bool(n.get("click_like")),
    } for bid, n in b_sorted if bid not in used_b]

    files_changed = sorted({c["file"] for c in changed} |
                           {x["file"] for x in added} | {x["file"] for x in removed})
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now_iso(),
        "summary": {
            "before_nodes": len(bn), "after_nodes": len(an),
            "matched": len(pairs), "changed": len(changed),
            "a11y_related_changed": sum(1 for c in changed if c["a11y_fields"]),
            "added": len(added), "removed": len(removed),
            "files_changed": len(files_changed),
        },
        "changed": changed,
        "added": added,
        "removed": removed,
        "files": files_changed,
    }
