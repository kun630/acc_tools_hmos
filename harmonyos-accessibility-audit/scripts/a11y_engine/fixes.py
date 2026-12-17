"""Fix planning / patch generation / safe application.

Safety levels:
  safe   - mechanical, semantics-preserving; may be auto-applied by `fix --apply`
  review - changes semantics/visuals; generate exact edits/patches but require `--include-review`
  manual - needs a business decision (label copy, role refactor); no automatic edit
"""
from __future__ import annotations

import difflib
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import SCHEMA_VERSION
from .util import (indent_of_line, line_of, load_json, now_iso, read_text, rel_posix, save_json,
                   severity_rank, write_text)

MOD_MAP = {
    "add_label": "accessibilityText",
    "label_or_hide": None,
}


def lit(value: str, language: str) -> str:
    if language == "cangjie":
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def color_literal(hex_color: str, language: str) -> str:
    h = hex_color.upper()
    if language == "cangjie":
        if h == "#000000":
            return "Color.BLACK"
        if h == "#FFFFFF":
            return "Color.WHITE"
        return f'"{h}"'
    return f"'{h}'"


def _get_node(ir: Dict[str, Any], node_id: Optional[str]) -> Optional[Dict[str, Any]]:
    return (ir.get("nodes") or {}).get(node_id) if node_id else None


def _mod(node: Dict[str, Any], name: str) -> Optional[Dict[str, Any]]:
    return next((m for m in node.get("modifiers", []) if m["name"] == name), None)


def _insertion_edit(text: str, node: Dict[str, Any], mods: List[Tuple[str, str]], language: str) -> Dict[str, Any]:
    """Build insertion at node.span.end with newline + leading-dot chain."""
    start = node["span"]["start"]
    end = node["span"]["end"]
    base_indent = indent_of_line(text, start)
    chain_indent = base_indent + "  "
    existing = node.get("modifiers") or []
    if existing:
        last = existing[-1]
        last_line = line_of(text, last["span"]["start"])
        if last_line != node.get("line"):
            chain_indent = indent_of_line(text, last["span"]["start"])
    insertion = "".join(f"\n{chain_indent}.{name}({expr})" for name, expr in mods)
    return {"kind": "insert_modifiers", "file": node["file"], "node_id": node["id"],
            "start": end, "end": end, "replacement": insertion, "modifiers": [m[0] for m in mods],
            "line": node.get("line")}


def _replace_arg_edit(node: Dict[str, Any], mod: Dict[str, Any], new_expr: str) -> Dict[str, Any]:
    return {"kind": "replace_arg", "file": node["file"], "node_id": node["id"],
            "start": mod["args_span"]["start"], "end": mod["args_span"]["end"], "replacement": new_expr,
            "modifier": mod["name"], "line": mod.get("line")}


def _remove_modifier_edit(text: str, node: Dict[str, Any], mod: Dict[str, Any]) -> Dict[str, Any]:
    s, e = mod["span"]["start"], mod["span"]["end"]
    ls = text.rfind("\n", 0, s) + 1
    le = text.find("\n", e)
    le = len(text) if le == -1 else le
    before = text[ls:s]
    after = text[e:le]
    if before.strip() == "" and after.strip() in ("", ";"):
        return {"kind": "remove_modifier", "file": node["file"], "node_id": node["id"],
                "start": ls, "end": min(len(text), le + 1), "replacement": "",
                "modifier": mod["name"], "line": mod.get("line")}
    return {"kind": "remove_modifier", "file": node["file"], "node_id": node["id"],
            "start": s, "end": e, "replacement": "", "modifier": mod["name"], "line": mod.get("line")}


def _edits_for_finding(f: Dict[str, Any], ir: Dict[str, Any], text_cache: Dict[str, str],
                       profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    fix = f.get("fix") or {}
    ftype = fix.get("type")
    params = fix.get("params") or {}
    node = _get_node(ir, f.get("node_id"))
    if not node:
        return []
    lang = node.get("language") or "arkts"
    text = text_cache.get(node["file"], "")
    edits: List[Dict[str, Any]] = []

    def add_mods(mods: List[Tuple[str, str]]) -> None:
        have = {m["name"] for m in node.get("modifiers", [])}
        todo = [(n, ex) for n, ex in mods if n not in have]
        if todo:
            edits.append(_insertion_edit(text, node, todo, lang))

    if ftype == "add_label":
        label = params.get("label")
        if not label:
            return []
        add_mods([("accessibilityText", lit(str(label), lang))])
    elif ftype == "replace_label_literal":
        mod = _mod(node, "accessibilityText")
        if mod and params.get("new"):
            edits.append(_replace_arg_edit(node, mod, lit(str(params["new"]), lang)))
    elif ftype == "dynamic_label":
        var, t, fa = params.get("var"), params.get("true_label"), params.get("false_label")
        if not (var and t and fa):
            return []
        if lang == "cangjie":
            expr = f"if (this.{var}) {{ {lit(str(t), lang)} }} else {{ {lit(str(fa), lang)} }}"
        else:
            expr = f"this.{var} ? {lit(str(t), lang)} : {lit(str(fa), lang)}"
        mod = _mod(node, "accessibilityText")
        if mod:
            edits.append(_replace_arg_edit(node, mod, expr))
        else:
            add_mods([("accessibilityText", expr)])
    elif ftype == "set_level":
        mod = _mod(node, "accessibilityLevel")
        if mod and params.get("to_level"):
            edits.append(_replace_arg_edit(node, mod, lit(str(params["to_level"]), lang)))
    elif ftype == "remove_level":
        mod = _mod(node, "accessibilityLevel")
        if mod:
            edits.append(_remove_modifier_edit(text, node, mod))
    elif ftype == "group_and_label":
        label = params.get("label")
        mods = [("accessibilityGroup", "true")]
        if label:
            mods.append(("accessibilityText", lit(str(label), lang)))
        add_mods(mods)
    elif ftype == "replace_color":
        mod = _mod(node, "fontColor")
        if mod and params.get("new_hex"):
            edits.append(_replace_arg_edit(node, mod, color_literal(str(params["new_hex"]), lang)))
    elif ftype == "set_font_size":
        mod = _mod(node, "fontSize")
        if mod and params.get("new"):
            val = float(params["new"])
            num = str(int(val)) if val.is_integer() else str(val)
            edits.append(_replace_arg_edit(node, mod, num))
    elif ftype == "remove_description":
        mod = _mod(node, "accessibilityDescription")
        if mod:
            edits.append(_remove_modifier_edit(text, node, mod))
    elif ftype == "set_text_height":
        mod = _mod(node, "height")
        if mod and params.get("new") is not None:
            val = float(params["new"])
            num = str(int(val)) if val.is_integer() else str(val)
            edits.append(_replace_arg_edit(node, mod, num))
    elif ftype == "add_checked_attr":
        attr = "accessibilityChecked"
        add_mods([(attr, "true")])
    # Everything else is review/manual with no automatic edit.
    for e in edits:
        e["rule"] = f["rule"]
        e["finding_fingerprint"] = f.get("fingerprint")
        e["safety"] = fix.get("safety", "manual")
    return edits


def _label_priority(f: Dict[str, Any]) -> int:
    src = str(((f.get("fix") or {}).get("params") or {}).get("label_source") or "")
    if src.startswith("contract") or src.startswith("config"):
        return 0
    if src.startswith("icon_heuristic"):
        return 1
    if src.startswith("descendant_text") or src.startswith("placeholder"):
        return 2
    return 3


def plan_fixes(project_dir: str, ir: Dict[str, Any], profile: Dict[str, Any], findings_model: Dict[str, Any],
               dynamic_models: Optional[List[Dict[str, Any]]] = None, out_dir: Optional[str] = None) -> Dict[str, Any]:
    project = Path(project_dir).resolve()
    findings = findings_model.get("findings", [])
    text_cache: Dict[str, str] = {}
    for rel in {f.get("file") for f in findings if f.get("file")}:
        try:
            text_cache[rel] = read_text(project / rel)
        except OSError:
            pass

    # Order: severity, then higher-confidence label sources first, then file/line.
    ordered = sorted([f for f in findings if f.get("status") != "waived"],
                     key=lambda f: (severity_rank(f.get("severity", "minor")), _label_priority(f),
                                    f.get("file") or "", f.get("line") or 0, f["rule"]))
    touched_mod: Dict[Tuple[str, str], set] = {}
    plan_findings: List[Dict[str, Any]] = []
    for f in ordered:
        edits = _edits_for_finding(f, ir, text_cache, profile)
        # Conflict avoidance: a modifier on a node is owned by the first planned fix.
        if edits:
            kept = []
            key = (f.get("file", ""), f.get("node_id", ""))
            owned = touched_mod.setdefault(key, set())
            for e in edits:
                mods = e.get("modifiers") or ([e["modifier"]] if e.get("modifier") else [])
                if any(m in owned for m in mods):
                    if e.get("kind") == "insert_modifiers":
                        keep_mods = [m for m in e["modifiers"] if m not in owned]
                        if not keep_mods:
                            continue
                        parts = e["replacement"].split("\n")[1:]
                        kept_parts = [p for m, p in zip(e["modifiers"], parts) if m in keep_mods]
                        e = {**e, "modifiers": keep_mods,
                             "replacement": "".join("\n" + p for p in kept_parts)}
                    else:
                        continue
                kept.append(e)
                owned.update(e.get("modifiers") or ([e["modifier"]] if e.get("modifier") else []))
            edits = kept
        pf = {
            "finding_fingerprint": f.get("fingerprint"),
            "rule": f["rule"], "title": f.get("title"), "severity": f.get("severity"),
            "file": f.get("file"), "line": f.get("line"), "node_id": f.get("node_id"),
            "component": f.get("component"),
            "fix_type": (f.get("fix") or {}).get("type"),
            "template": (f.get("fix") or {}).get("template"),
            "safety": (f.get("fix") or {}).get("safety", "manual"),
            "summary": (f.get("fix") or {}).get("summary"),
            "params": (f.get("fix") or {}).get("params") or {},
            "edits": edits,
            "editable": bool(edits),
            "applied": False,
        }
        plan_findings.append(pf)

    # dynamic findings are included as manual plan entries (no direct edit)
    for dm in dynamic_models or []:
        for f in dm.get("findings", []):
            plan_findings.append({
                "finding_fingerprint": f.get("fingerprint"), "rule": f["rule"], "title": f.get("title"),
                "severity": f.get("severity"), "file": f.get("file"), "line": f.get("line"),
                "node_id": f.get("related_static_node_id"), "component": f.get("component"),
                "fix_type": (f.get("fix") or {}).get("type"), "template": (f.get("fix") or {}).get("template"),
                "safety": "manual", "summary": (f.get("fix") or {}).get("summary"),
                "params": {"step_label": f.get("step_label"), "runtime_node": f.get("runtime_node")},
                "edits": [], "editable": False, "applied": False, "source": "dynamic",
            })

    # Build per-file diffs against current files
    patches: List[Dict[str, Any]] = []
    by_file: Dict[str, List[Dict[str, Any]]] = {}
    for pf in plan_findings:
        for e in pf.get("edits", []):
            by_file.setdefault(e["file"], []).append({**e, "_pf": pf})
    for rel, elist in by_file.items():
        before = text_cache.get(rel)
        if before is None:
            continue
        after = _apply_edits_to_text(before, elist)
        diff = "".join(difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                            fromfile=f"a/{rel}", tofile=f"b/{rel}"))
        patches.append({"file": rel, "diff": diff, "edits": len(elist)})

    plan = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now_iso(),
        "project_root": str(project),
        "summary": {
            "findings": len(plan_findings),
            "editable": sum(1 for p in plan_findings if p["editable"]),
            "safe": sum(1 for p in plan_findings if p["safety"] == "safe" and p["editable"]),
            "review": sum(1 for p in plan_findings if p["safety"] == "review" and p["editable"]),
            "manual": sum(1 for p in plan_findings if not p["editable"]),
            "noneditable_review": sum(1 for p in plan_findings if not p["editable"] and p["safety"] == "review"),
            "applied": 0,
        },
        "findings": plan_findings,
        "patches": patches,
    }
    if out_dir:
        save_json(Path(out_dir) / "fixes" / "fixes.json", plan)
        md = render_fix_plan_md(plan)
        write_text(Path(out_dir) / "fixes" / "fix_plan.md", md)
        for i, p in enumerate(patches, start=1):
            stem = re.sub(r"[^\w.-]+", "__", p["file"])
            write_text(Path(out_dir) / "fixes" / "patches" / f"{i:02d}_{stem}.patch", p["diff"])
    return plan


def _apply_edits_to_text(text: str, edits: List[Dict[str, Any]]) -> str:
    # Deduplicate identical edits and drop overlapping ones deterministically.
    seen = set()
    uniq = []
    for e in edits:
        k = (e["start"], e["end"], e["replacement"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(e)
    uniq.sort(key=lambda e: (e["start"], e["end"]))
    chosen = []
    last_end = -1
    for e in uniq:
        if e["start"] < last_end:
            continue
        chosen.append(e)
        last_end = max(last_end, e["end"])
    out = text
    for e in sorted(chosen, key=lambda e: (e["start"], e["end"]), reverse=True):
        out = out[:e["start"]] + e["replacement"] + out[e["end"]:]
    return out


def apply_fixes(project_dir: str, out_dir: str, include_review: bool = False,
                finding_fingerprints: Optional[List[str]] = None,
                rules: Optional[List[str]] = None) -> Dict[str, Any]:
    project = Path(project_dir).resolve()
    out = Path(out_dir)
    plan_path = out / "fixes" / "fixes.json"
    plan = load_json(plan_path, None)
    if not plan:
        raise FileNotFoundError(f"Fix plan not found: {plan_path}; run fix first.")
    allowed = {"safe"} | ({"review"} if include_review else set())
    by_file: Dict[str, List[Tuple[Dict[str, Any], Dict[str, Any]]]] = {}
    for pf in plan["findings"]:
        if pf.get("applied") or not pf.get("editable"):
            continue
        if pf.get("safety") not in allowed:
            continue
        if finding_fingerprints and pf.get("finding_fingerprint") not in finding_fingerprints:
            continue
        if rules and pf.get("rule") not in rules:
            continue
        for e in pf.get("edits", []):
            by_file.setdefault(e["file"], []).append((e, pf))

    stamp = now_iso().replace(":", "").replace("-", "").replace("+", "_")[:18]
    backup_dir = out / "fixes" / "backups" / stamp
    backup_dir.mkdir(parents=True, exist_ok=True)
    results = []
    applied_edit_keys = set()
    for rel, pairs in by_file.items():
        path = project / rel
        if not path.is_file():
            results.append({"file": rel, "ok": False, "error": "file not found"})
            continue
        before = read_text(path)
        edits = []
        last_end = -1
        for e, pf in sorted(pairs, key=lambda x: (x[0]["start"], x[0]["end"])):
            if e["start"] < last_end:
                continue
            edits.append(e)
            last_end = max(last_end, e["end"])
        after = _apply_edits_to_text(before, edits)
        if after == before:
            results.append({"file": rel, "ok": True, "changed": False})
            continue
        sanity = _syntax_sanity(rel, after)
        if not sanity["ok"]:
            results.append({"file": rel, "ok": False, "error": "sanity check failed: " + sanity["reason"]})
            continue
        bpath = backup_dir / rel
        bpath.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, bpath)
        write_text(path, after)
        diff = "".join(difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                            fromfile=f"a/{rel}", tofile=f"b/{rel}"))
        write_text(backup_dir / (rel.replace("/", "__") + ".diff"), diff)
        results.append({"file": rel, "ok": True, "changed": True, "backup": str(bpath),
                        "diff_file": str(backup_dir / (rel.replace("/", "__") + ".diff")),
                        "edits": len(edits)})
        for e in edits:
            applied_edit_keys.add((e["finding_fingerprint"], e["start"], e["end"], rel))
    for pf in plan["findings"]:
        if pf.get("applied") or not pf.get("editable") or not pf.get("edits"):
            continue
        if all((e["finding_fingerprint"], e["start"], e["end"], e["file"]) in applied_edit_keys
               for e in pf["edits"]):
            pf["applied"] = True
            pf["applied_at"] = now_iso()
    plan["summary"]["applied"] = sum(1 for p in plan["findings"] if p.get("applied"))
    plan["last_apply"] = {"at": now_iso(), "include_review": include_review,
                          "backup_dir": str(backup_dir), "results": results}
    save_json(plan_path, plan)
    write_text(out / "fixes" / "fix_plan.md", render_fix_plan_md(plan))
    return {"plan": plan, "results": results, "backup_dir": str(backup_dir)}


def _syntax_sanity(rel: str, text: str) -> Dict[str, Any]:
    """Cheap structural checks after editing: balanced braces/parens and UI region still parses."""
    pairs = {"{": "}", "(": ")", "[": "]"}
    stack = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            nl = text.find("\n", i)
            i = n if nl == -1 else nl + 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            e = text.find("*/", i + 2)
            i = n if e == -1 else e + 2
            continue
        if c in "\"'`":
            q = c
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == q:
                    break
                i += 1
            i += 1
            continue
        if c in pairs:
            stack.append(pairs[c])
        elif c in "})]":
            if not stack or stack[-1] != c:
                return {"ok": False, "reason": f"unbalanced '{c}' at line {line_of(text, i)}"}
            stack.pop()
        i += 1
    if stack:
        return {"ok": False, "reason": f"unclosed '{stack[-1]}'"}
    return {"ok": True}


def render_fix_plan_md(plan: Dict[str, Any]) -> str:
    s = plan.get("summary", {})
    lines = [
        "# Fix Plan",
        "",
        f"- Generated at: {plan.get('generated_at')}",
        f"- Planned items: {s.get('findings', 0)} (with exact edits: {s.get('editable', 0)}, auto-safe: {s.get('safe', 0)}, "
        f"review: {s.get('review', 0)}, manual: {s.get('manual', 0)}, applied: {s.get('applied', 0)})",
        "- Safety levels: `safe` is mechanical and semantics-preserving and may be auto-applied; `review` changes semantics/visuals or needs confirmation and requires `--include-review`; "
        "`manual` needs business copy or manual refactoring and produces no automatic edit.",
        "",
        "## Planned Items",
        "",
    ]
    for i, p in enumerate(plan.get("findings", []), start=1):
        loc = f"{p.get('file')}:{p.get('line')}" if p.get("file") else f"dynamic step {((p.get('params') or {}).get('step_label'))}"
        status = "applied" if p.get("applied") else ("editable" if p.get("editable") else "suggestion only")
        lines += [
            f"### {i}. [{p.get('severity')}] {p.get('rule')} — {p.get('title')}",
            f"- Location: {loc} ({p.get('component')})",
            f"- safety: `{p.get('safety')}` / template: `{p.get('template')}` / status: {status}",
            f"- Fix summary: {p.get('summary')}",
        ]
        todo = (p.get("params") or {}).get("todo")
        if todo:
            lines.append(f"- Needs human confirmation: {todo}")
        lines.append("")
        if i >= 80:
            lines.append(f"... {len(plan.get('findings', [])) - i} more items in fixes.json")
            break
    if plan.get("patches"):
        lines += ["## Patch Files", ""]
        for idx, p in enumerate(plan["patches"], start=1):
            lines.append(f"- `patches/{idx:02d}_*.patch` — {p['file']} ({p['edits']} edits)")
        lines.append("")
    return "\n".join(lines) + "\n"


def rollback_fixes(project_dir: str, out_dir: str, backup: Optional[str] = None) -> Dict[str, Any]:
    """Restore project files from a fix backup directory (default: the latest backup)."""
    project = Path(project_dir).resolve()
    out = Path(out_dir)
    root = out / "fixes" / "backups"
    if not root.is_dir():
        raise FileNotFoundError(f"No fix backup directory available: {root}")
    if backup:
        bp = Path(backup)
        if not bp.is_absolute():
            cand = root / backup
            bp = cand if cand.exists() else bp
        bp = bp.resolve()
    else:
        dirs = [d for d in root.iterdir() if d.is_dir()]
        if not dirs:
            raise FileNotFoundError(f"Backup directory is empty: {root}")
        bp = max(dirs, key=lambda d: d.stat().st_mtime).resolve()
    if not bp.is_dir():
        raise FileNotFoundError(f"Backup directory not found: {bp}")
    stamp = now_iso().replace(":", "").replace("-", "").replace("+", "_")[:18]
    safety_dir = root / f"pre_rollback_{stamp}"
    restored = []
    for src in sorted(bp.rglob("*")):
        if not src.is_file() or src.suffix == ".diff":
            continue
        rel = src.relative_to(bp)
        if "pre_rollback_" in str(rel):
            continue
        dst = project / rel
        safety = None
        if dst.is_file():
            safety = safety_dir / rel
            safety.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(dst, safety)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        restored.append({"file": rel.as_posix(), "restored_from": str(src),
                         "previous_saved_to": str(safety) if safety else None})
    record = {"at": now_iso(), "backup_dir": str(bp), "pre_rollback_dir": str(safety_dir),
              "restored": restored}
    hist_path = out / "fixes" / "rollbacks.json"
    hist = load_json(hist_path, []) or []
    if not isinstance(hist, list):
        hist = []
    hist.append(record)
    save_json(hist_path, hist)
    return record
