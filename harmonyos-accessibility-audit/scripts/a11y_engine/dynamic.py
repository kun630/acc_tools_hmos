"""Hybrid mode: business-path replay over hdc + component/a11y tree capture + runtime analysis."""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import SCHEMA_VERSION
from .rules import FORBIDDEN_TYPE_RE, INSTRUCTION_RE, RULES
from .util import load_json, norm_key, norm_ws, now_iso, save_json, truncate, write_text

READER_FLOATING_BUNDLES = {"com.huawei.hms.floatingnavigation"}

DYN_RULES: Dict[str, Dict[str, str]] = {
    "A11Y-DYN-EXPOSE-001": {"title": "Clickable in component tree but not exposed in accessibility tree", "severity": "critical",
                            "fix_template": "T-DYN-01"},
    "A11Y-DYN-NAME-001": {"title": "Runtime clickable node has an empty accessible name", "severity": "critical",
                          "fix_template": "T-LABEL-01"},
    "A11Y-DYN-ROLE-001": {"title": "Runtime clickable node type is not an interactive role such as Button", "severity": "serious",
                          "fix_template": "T-ROLE-01"},
    "A11Y-DYN-DUP-001": {"title": "Runtime adjacent/overlapping nodes announce the same content twice", "severity": "moderate",
                         "fix_template": "T-GROUP-01"},
    "A11Y-DYN-SIZE-001": {"title": "Runtime clickable target is smaller than 48vp", "severity": "serious",
                          "fix_template": "T-SIZE-01"},
    "A11Y-DYN-NAME-002": {"title": "Runtime announced name contains control type or interaction instructions", "severity": "minor",
                          "fix_template": "T-LABEL-04"},
    "A11Y-DYN-ORDER-001": {"title": "Runtime focus traversal order clearly differs from visual order", "severity": "minor",
                           "fix_template": "T-GROUP-05"},
    "A11Y-DYN-OVERLAP-001": {"title": "Clickable hit areas overlap, risking mis-taps or focus contention", "severity": "moderate",
                             "fix_template": "T-SIZE-02"},
    "A11Y-DYN-AMBIGUOUS-001": {"title": "Multiple clickable controls share the same name on one page without distinguishing descriptions", "severity": "moderate",
                               "fix_template": "T-LABEL-09"},
    "A11Y-DYN-NAME-003": {"title": "Runtime clickable node has only description, no primary name", "severity": "moderate",
                          "fix_template": "T-LABEL-01"},
    "A11Y-DYN-NAME-004": {"title": "Runtime announced name does not contain visible text", "severity": "moderate",
                          "fix_template": "T-LABEL-06"},
}


def _norm_label_match(s: Optional[str]) -> str:
    return re.sub(r"[^0-9a-z一-鿿]+", "", (s or "").lower())

ROLE_TYPE_FOR_RUNTIME = {"Text", "Image", "SymbolGlyph", "Span", "Row", "Column", "Stack", "Flex",
                         "RelativeContainer", "GridRow", "GridCol"}


# ---------------------------------------------------------------------------
# hdc helpers
# ---------------------------------------------------------------------------

class HdcError(RuntimeError):
    pass


def _hdc_prefix(profile: Dict[str, Any], device: Optional[str] = None) -> List[str]:
    hdc = ((profile.get("sdk") or {}).get("hdc") or {}).get("path")
    if not hdc:
        raise HdcError("hdc not found. Install DevEco Studio / configure sdk_path, or set hdc_path in .a11y-audit.json.")
    pre = [hdc]
    if device:
        pre += ["-t", device]
    return pre


def run_hdc(profile: Dict[str, Any], args: List[str], device: Optional[str] = None,
            timeout: int = 30, allow_fail: bool = False) -> Tuple[int, str, str]:
    cmd = _hdc_prefix(profile, device) + args
    try:
        cp = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        if allow_fail:
            return 124, "", f"timeout after {timeout}s"
        raise HdcError(f"hdc command timed out: {' '.join(args[:3])} ... ({e})")
    except OSError as e:
        raise HdcError(f"Unable to execute hdc: {e}")
    out, err = cp.stdout or "", cp.stderr or ""
    if cp.returncode != 0 and not allow_fail:
        raise HdcError(f"hdc command failed (rc={cp.returncode}): {' '.join(args[:3])}...\n{err or out}")
    return cp.returncode, out, err


def list_targets(profile: Dict[str, Any]) -> List[str]:
    try:
        _, out, _ = run_hdc(profile, ["list", "targets"], allow_fail=True, timeout=8)
    except HdcError:
        return []
    return [t.strip() for t in out.splitlines() if t.strip() and "Empty" not in t and "empty" not in t]


def resolve_device(profile: Dict[str, Any], device: Optional[str]) -> Dict[str, Any]:
    targets = list_targets(profile)
    if not targets:
        raise HdcError("No device available: connect a physical device or start an emulator (hdc list targets is empty).")
    chosen = device or targets[0]
    if chosen not in targets:
        if re.match(r"^127\.0\.0\.1:\d+$", chosen):
            run_hdc(profile, ["tconn", chosen], allow_fail=True, timeout=10)
            time.sleep(1)
            targets = list_targets(profile)
            if chosen not in targets:
                raise HdcError(f"Unable to connect to emulator {chosen}; current targets: {targets}")
        else:
            raise HdcError(f"Specified device {chosen} is not in hdc list targets: {targets}")
    return {"device": chosen, "targets": targets, "is_emulator": bool(re.match(r"^127\.0\.0\.1:\d+$", chosen))}


def detect_density(profile: Dict[str, Any], device: Optional[str]) -> Tuple[Optional[float], str]:
    cfg = (profile.get("config") or {}).get("density")
    if isinstance(cfg, (int, float)) and cfg > 0:
        return float(cfg), "config.density"
    for args in (["shell", "hidumper", "-s", "DisplayManagerService", "-a", "-a"],
                 ["shell", "hidumper", "-s", "DisplayManagerService", "-a", "all"]):
        rc, out, err = run_hdc(profile, args, device, allow_fail=True, timeout=10)
        text = out + "\n" + err
        m = re.search(r"(?:density|Density|dpi)[^\d]{0,12}(\d+(?:\.\d+)?)", text)
        if m:
            try:
                val = float(m.group(1))
                if val > 10:  # dpi value, convert to density ratio (160dpi baseline)
                    val = val / 160.0
                if 0.5 <= val <= 6:
                    return round(val, 3), "hidumper(DisplayManagerService)"
            except ValueError:
                pass
    return None, "unknown"


def detect_screen_reader(a11y_tree: Any) -> Dict[str, Any]:
    """Per device-verified behaviour: screen reader is ON iff floating navigation window exists."""
    bundles = set()

    def walk(n: Any) -> None:
        if isinstance(n, list):
            for x in n:
                walk(x)
            return
        if not isinstance(n, dict):
            return
        attrs = n.get("attributes", n if "bundleName" in n else {})
        if attrs.get("bundleName"):
            bundles.add(str(attrs["bundleName"]))
        for ch in n.get("children", []) or []:
            walk(ch)

    walk(a11y_tree)
    floating = sorted(b for b in bundles if b in READER_FLOATING_BUNDLES or "floatingnavigation" in b.lower())
    return {
        "screen_reader_active": bool(floating),
        "floating_navigation_windows": floating,
        "bundles_in_a11y_tree": sorted(bundles),
        "basis": "The screen reader is considered active when the floating navigation window com.huawei.hms.floatingnavigation appears in dumpLayout -i output; "
                 "detection only, device settings are never changed automatically.",
    }


# ---------------------------------------------------------------------------
# Tree parsing
# ---------------------------------------------------------------------------

def _attrs(node: Any) -> Dict[str, Any]:
    if not isinstance(node, dict):
        return {}
    a = node.get("attributes")
    if isinstance(a, dict) and a:
        return a
    if "type" in node or "bounds" in node:
        return node
    return {}


def parse_bounds(s: Optional[str]) -> Optional[Tuple[int, int, int, int]]:
    if not s:
        return None
    m = re.findall(r"\[(-?\d+),(-?\d+)\]", str(s))
    if len(m) == 2:
        return int(m[0][0]), int(m[0][1]), int(m[1][0]), int(m[1][1])
    return None


def _bool(v: Any) -> bool:
    return str(v).strip().lower() == "true"


def flatten_tree(tree: Any, filter_bundle: Optional[str] = None) -> List[Dict[str, Any]]:
    """Flatten dumpLayout JSON (dict tree or list of windows) preserving depth.

    If filter_bundle is given, only nodes within windows/subtrees whose
    bundleName matches are returned; when nothing matches, caller can fall back
    to the unfiltered tree.
    """
    out: List[Dict[str, Any]] = []

    def walk(node: Any, depth: int, inherited_bundle: Optional[str], inherited_page: Optional[str],
             in_scope: bool, parent_idx: Optional[int], ancestor_path: str) -> None:
        if isinstance(node, list):
            for x in node:
                walk(x, depth, inherited_bundle, inherited_page, in_scope, parent_idx, ancestor_path)
            return
        if not isinstance(node, dict):
            return
        a = _attrs(node)
        b = a.get("bundleName") or inherited_bundle
        page = a.get("pagePath") or inherited_page
        scope = in_scope or (filter_bundle is not None and b == filter_bundle)
        if filter_bundle is not None and not scope:
            # maybe a descendant window declares bundleName
            for ch in node.get("children", []) or []:
                walk(ch, depth, b, page, False, parent_idx, ancestor_path)
            return
        idx = len(out)
        a2 = dict(a)
        a2["_depth"] = depth
        a2["_parent_index"] = parent_idx
        a2["_path"] = f"{ancestor_path}/{a.get('type', '?')}[{idx}]"
        a2["_bundle"] = b
        a2["_page"] = page
        a2["_children"] = len(node.get("children", []) or [])
        out.append(a2)
        for ch in node.get("children", []) or []:
            walk(ch, depth + 1, b, page, True, idx, a2["_path"])

    if isinstance(tree, list):
        # window list: each entry either window with bundleName or app root
        for w in tree:
            walk(w, 0, None, None, False, None, "")
    else:
        walk(tree, 0, None, None, filter_bundle is None, None, "")
    return out


def load_tree_nodes(path: Path, bundle: Optional[str]) -> Tuple[List[Dict[str, Any]], bool]:
    tree = load_json(path, None)
    if tree is None:
        return [], False
    nodes = flatten_tree(tree, bundle) if bundle else flatten_tree(tree)
    filtered = bool(bundle) and bool(nodes)
    if bundle and not nodes:
        nodes = flatten_tree(tree)
    return nodes, filtered


def normalize_runtime_node(n: Dict[str, Any]) -> Dict[str, Any]:
    b = parse_bounds(n.get("bounds"))
    center = [int((b[0] + b[2]) / 2), int((b[1] + b[3]) / 2)] if b else None
    size = [max(0, b[2] - b[0]), max(0, b[3] - b[1])] if b else None
    return {
        "type": n.get("type") or "",
        "text": n.get("text") or "",
        "originalText": n.get("originalText") or "",
        "description": n.get("description") or "",
        "hint": n.get("hint") or "",
        "accessibilityId": n.get("accessibilityId") or "",
        "id": n.get("id") or "",
        "key": n.get("key") or "",
        "pagePath": n.get("_page") or n.get("pagePath") or "",
        "bundleName": n.get("_bundle") or n.get("bundleName") or "",
        "bounds": b,
        "bounds_raw": n.get("bounds") or "",
        "center": center,
        "size": size,
        "clickable": _bool(n.get("clickable")) or _bool(n.get("longClickable")),
        "longClickable": _bool(n.get("longClickable")),
        "checkable": _bool(n.get("checkable")),
        "checked": n.get("checked"),
        "selected": n.get("selected"),
        "enabled": n.get("enabled"),
        "focused": _bool(n.get("focused")),
        "scrollable": _bool(n.get("scrollable")),
        "visible": (n.get("opacity") not in ("0", "0.0", "0.000000")) and (b is None or (b[2] > b[0] and b[3] > b[1])),
        "opacity": n.get("opacity"),
        "depth": n.get("_depth", 0),
        "parent_index": n.get("_parent_index"),
        "children_count": n.get("_children", 0),
        "_raw": n,
    }


def _display_name(n: Dict[str, Any]) -> str:
    return (n.get("text") or n.get("description") or n.get("hint") or "").strip()


def _screen_size(comp_nodes: List[Dict[str, Any]]) -> Tuple[int, int]:
    w, h = 1260, 2720
    for n in comp_nodes:
        b = parse_bounds(n.get("bounds"))
        if b:
            w = max(w, b[2])
            h = max(h, b[3])
    return w, h


def _iou(a: Optional[Tuple[int, int, int, int]], b: Optional[Tuple[int, int, int, int]]) -> float:
    if not a or not b:
        return 0.0
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    if x2 <= x1 or y2 <= y1:
        return 0.0
    inter = (x2 - x1) * (y2 - y1)
    area_a = max(1, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / float(area_a + area_b - inter)


def _contains(outer: Optional[Tuple[int, int, int, int]], inner: Optional[Tuple[int, int, int, int]],
              slack: int = 8) -> bool:
    if not outer or not inner:
        return False
    return (inner[0] >= outer[0] - slack and inner[1] >= outer[1] - slack and
            inner[2] <= outer[2] + slack and inner[3] <= outer[3] + slack)


# ---------------------------------------------------------------------------
# Capture / path replay
# ---------------------------------------------------------------------------

def _ability(profile: Dict[str, Any]) -> Optional[str]:
    cfg = profile.get("config") or {}
    if cfg.get("ability"):
        return cfg["ability"]
    entry = profile.get("entry") or {}
    return entry.get("mainElement") or (entry.get("abilities") or [None])[0]


def _bundle(profile: Dict[str, Any]) -> Optional[str]:
    return (profile.get("config") or {}).get("bundle") or profile.get("bundle_name")


def _safe_label(s: str) -> str:
    s = re.sub(r"[^\w一-鿿-]+", "_", s.strip(), flags=re.UNICODE).strip("_")
    return s[:40] or "state"


def launch_app(profile: Dict[str, Any], device: Optional[str]) -> Dict[str, Any]:
    bundle, ability = _bundle(profile), _ability(profile)
    if not bundle or not ability:
        raise HdcError("Unable to determine bundleName / abilityName; configure bundle and ability in .a11y-audit.json.")
    args = ["shell", "aa", "start", "-a", ability, "-b", bundle]
    rc, out, err = run_hdc(profile, args, device, allow_fail=True, timeout=20)
    return {"cmd": f"hdc shell aa start -a {ability} -b {bundle}", "rc": rc,
            "output": truncate(out or err, 200), "bundle": bundle, "ability": ability}


def dump_component_tree(profile: Dict[str, Any], device: Optional[str], out_dir: Path, stem: str) -> Path:
    remote = f"/data/local/tmp/a11y_comp_{int(time.time() * 1000)}.json"
    local = out_dir / f"{stem}_component_tree.json"
    run_hdc(profile, ["shell", "uitest", "dumpLayout", "-p", remote], device, timeout=40)
    cp, out, err = run_hdc(profile, ["file", "recv", remote, str(local)], device, timeout=40)
    run_hdc(profile, ["shell", "rm", "-f", remote], device, allow_fail=True, timeout=10)
    if not local.exists():
        raise HdcError(f"Failed to capture component tree: {out} {err}")
    return local


def dump_a11y_tree(profile: Dict[str, Any], device: Optional[str], out_dir: Path, stem: str) -> Path:
    remote = f"/data/local/tmp/a11y_tree_{int(time.time() * 1000)}.json"
    local = out_dir / f"{stem}_a11y_tree.json"
    run_hdc(profile, ["shell", "uitest", "dumpLayout", "-i", "-p", remote], device, timeout=40)
    cp, out, err = run_hdc(profile, ["file", "recv", remote, str(local)], device, timeout=40)
    run_hdc(profile, ["shell", "rm", "-f", remote], device, allow_fail=True, timeout=10)
    if not local.exists():
        raise HdcError(f"Failed to capture accessibility tree: {out} {err}")
    return local


def take_screenshot(profile: Dict[str, Any], device: Optional[str], out_dir: Path, stem: str) -> Optional[Path]:
    remote = f"/data/local/tmp/a11y_shot_{int(time.time() * 1000)}.png"
    local = out_dir / f"{stem}_screenshot.png"
    run_hdc(profile, ["shell", "snapshot_display", "-f", remote], device, allow_fail=True, timeout=20)
    run_hdc(profile, ["file", "recv", remote, str(local)], device, allow_fail=True, timeout=20)
    run_hdc(profile, ["shell", "rm", "-f", remote], device, allow_fail=True, timeout=10)
    return local if local.exists() else None


def capture_snapshot(profile: Dict[str, Any], device: Optional[str], out_dir: Path, index: int,
                     label: str, screenshots: bool = False) -> Dict[str, Any]:
    safe = _safe_label(label)
    stem = f"step_{index:03d}_{safe}"
    step_dir = out_dir / stem
    step_dir.mkdir(parents=True, exist_ok=True)
    comp = dump_component_tree(profile, device, step_dir, stem)
    a11y = dump_a11y_tree(profile, device, step_dir, stem)
    bundle = _bundle(profile)
    comp_nodes, comp_filtered = load_tree_nodes(comp, bundle)
    a11y_nodes, a11y_filtered = load_tree_nodes(a11y, bundle)
    reader = detect_screen_reader(load_json(a11y, None))
    comp_norm = [normalize_runtime_node(n) for n in comp_nodes]
    a11y_norm = [normalize_runtime_node(n) for n in a11y_nodes]
    app_visible = any(n["bundleName"] == bundle for n in a11y_nodes) if bundle else True
    page_paths = sorted({n["pagePath"] for n in a11y_norm + comp_norm if n.get("pagePath")})
    summary = {
        "step_index": index,
        "label": label,
        "dir": stem,
        "component_tree": str(comp),
        "a11y_tree": str(a11y),
        "component_filtered_by_bundle": comp_filtered,
        "a11y_filtered_by_bundle": a11y_filtered,
        "app_foreground": app_visible,
        "page_paths": page_paths,
        "screen_reader": reader,
        "component_nodes": len(comp_norm),
        "a11y_nodes": len(a11y_norm),
        "interactive_component_nodes": sum(1 for n in comp_norm if n["clickable"]),
        "clickable_a11y_nodes": sum(1 for n in a11y_norm if n["clickable"]),
        "screen_size": list(_screen_size(comp_nodes)),
    }
    if screenshots:
        shot = take_screenshot(profile, device, step_dir, stem)
        summary["screenshot"] = str(shot) if shot else None
    # human/agent-readable summary
    lines = [f"# {stem}", f"- label: {label}", f"- app_foreground: {app_visible}",
             f"- page_paths: {', '.join(page_paths) or '∅'}",
             f"- screen_reader_active: {reader['screen_reader_active']}",
             f"- component_nodes: {summary['component_nodes']} / a11y_nodes: {summary['a11y_nodes']}",
             "", "## Clickable/focusable targets (from component tree)"]
    for n in comp_norm:
        if not n["clickable"]:
            continue
        name = _display_name(n)
        if not name and not n["key"] and not n["accessibilityId"]:
            continue
        lines.append(f"- {n['type']} text={name!r} key={n['key']!r} id={n['accessibilityId']!r} "
                     f"bounds={n['bounds_raw']} center={n['center']}")
    write_text(step_dir / "summary.md", "\n".join(lines) + "\n")
    summary["summary_md"] = str(step_dir / "summary.md")
    return summary


def _screen_targets(comp_nodes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for n in comp_nodes:
        nn = normalize_runtime_node(n)
        if not nn["clickable"] and not nn["text"]:
            continue
        out.append({
            "type": nn["type"], "text": nn["text"] or None, "key": nn["key"] or None,
            "accessibilityId": nn["accessibilityId"] or None, "hint": nn["hint"] or None,
            "bounds": nn["bounds"], "center": nn["center"], "clickable": nn["clickable"],
        })
    # dedupe by center+text
    seen, res = set(), []
    for t in out:
        k = (tuple(t["bounds"] or []), t["text"], t["type"])
        if k in seen:
            continue
        seen.add(k)
        res.append(t)
    return res


def _find_target(comp_nodes: List[Dict[str, Any]], target: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if "x" in target and "y" in target:
        return {"center": [int(target["x"]), int(target["y"])], "_direct": True}
    norm = [normalize_runtime_node(n) for n in comp_nodes]
    if target.get("type"):
        typed = [n for n in norm if n["type"] == target["type"]]
        if typed:
            norm = typed
    if target.get("key"):
        for n in norm:
            if n["key"] == target["key"] and n["center"]:
                return n
    if target.get("accessibilityId"):
        for n in norm:
            if n["accessibilityId"] == str(target["accessibilityId"]) and n["center"]:
                return n
    if target.get("text"):
        t = str(target["text"])
        for n in norm:
            if n["text"] == t and n["center"]:
                return n
        for n in norm:
            if t and t in (n["text"] or "") and n["center"]:
                return n
        # forEach-style duplicate texts: match clickable first
        for n in norm:
            if t in (n["text"] or "") and n["clickable"] and n["center"]:
                return n
    if target.get("hint"):
        for n in norm:
            if n["hint"] == target["hint"] and n["center"]:
                return n
    if target.get("type"):
        idx = int(target.get("index", 0))
        matches = [n for n in norm if n["type"] == target["type"] and n["center"]]
        if 0 <= idx < len(matches):
            return matches[idx]
    return None


def _swipe_points(direction: str, w: int, h: int) -> Tuple[int, int, int, int]:
    cx, cy = w // 2, h // 2
    dist = h // 3 if direction in ("up", "down") else w // 3
    return {
        "up": (cx, cy + dist, cx, cy - dist), "down": (cx, cy - dist, cx, cy + dist),
        "left": (cx + dist, cy, cx - dist, cy), "right": (cx - dist, cy, cx + dist, cy),
    }.get(direction, (cx, cy + dist, cx, cy - dist))


def _execute_step(profile: Dict[str, Any], device: Optional[str], step: Dict[str, Any],
                  comp_nodes: List[Dict[str, Any]], screen: Tuple[int, int]) -> Dict[str, Any]:
    action = str(step.get("action", "")).lower()
    target = step.get("target") or {}
    res: Dict[str, Any] = {"action": action, "success": False, "commands": [], "detail": ""}
    if action == "wait":
        time.sleep(float(step.get("seconds", 1)))
        res.update(success=True, detail=f"waited {step.get('seconds', 1)}s")
        return res
    if action in ("back", "home"):
        key = 2 if action == "back" else 1
        args = ["shell", "uitest", "uiInput", "keyEvent", str(key)]
        rc, out, err = run_hdc(profile, args, device, allow_fail=True, timeout=20)
        res["commands"].append(f"hdc shell uitest uiInput keyEvent {key}")
        res.update(success=(rc == 0), detail=truncate(out or err, 160))
        return res
    if action in ("swipe", "fling"):
        w, h = screen
        if "from" in step and "to" in step:
            x1, y1 = int(step["from"][0]), int(step["from"][1])
            x2, y2 = int(step["to"][0]), int(step["to"][1])
        else:
            x1, y1, x2, y2 = _swipe_points(str(step.get("direction", "up")).lower(), w, h)
        if action == "swipe":
            speed = int(step.get("speed", 600))
            args = ["shell", "uitest", "uiInput", "swipe", str(x1), str(y1), str(x2), str(y2), str(speed)]
        else:
            step_len = int(step.get("step_length", 80))
            speed = int(step.get("speed", 2000))
            args = ["shell", "uitest", "uiInput", "fling", str(x1), str(y1), str(x2), str(y2),
                    str(step_len), str(speed)]
        rc, out, err = run_hdc(profile, args, device, allow_fail=True, timeout=20)
        res["commands"].append("hdc " + " ".join(args))
        res.update(success=(rc == 0), detail=truncate(out or err, 160))
        time.sleep(float(step.get("wait_after", 1.0)))
        return res
    if action in ("click", "double_click", "long_click", "input"):
        node = _find_target(comp_nodes, target)
        if not node or not node.get("center"):
            res["detail"] = f"Target not found in current component tree: {target}"
            return res
        x, y = node["center"]
        if action == "double_click":
            cmd_args = ["shell", "uitest", "uiInput", "doubleClick", str(x), str(y)]
        elif action == "long_click":
            dur = int(step.get("duration", 1500))
            cmd_args = ["shell", "uitest", "uiInput", "longClick", str(x), str(y), str(dur)]
        else:
            cmd_args = ["shell", "uitest", "uiInput", "click", str(x), str(y)]
        rc, out, err = run_hdc(profile, cmd_args, device, allow_fail=True, timeout=20)
        res["commands"].append("hdc " + " ".join(cmd_args))
        if rc != 0:
            res["detail"] = truncate(out or err, 160)
            return res
        time.sleep(float(step.get("wait_after", 0.8)))
        if action == "input":
            text = str(step.get("text", target.get("text", "")))
            # remove quotes; hdc args are passed as list, keep spaces inside one argument
            in_args = ["shell", "uitest", "uiInput", "inputText", text]
            rc2, out2, err2 = run_hdc(profile, in_args, device, allow_fail=True, timeout=20)
            res["commands"].append(f'hdc shell uitest uiInput inputText "{text}"')
            if rc2 != 0:
                res["detail"] = truncate(out2 or err2, 160)
                return res
            time.sleep(float(step.get("wait_after", 0.6)))
        res.update(success=True, detail=f"{action} @ ({x},{y}) {node.get('type', '')} {truncate(node.get('text'), 30)}",
                   resolved_target={"center": [x, y], "type": node.get("type"), "text": node.get("text")})
        return res
    if action == "snapshot":
        res.update(success=True, detail="snapshot")
        return res
    res["detail"] = f"Unsupported action: {action}"
    return res


def capture(project_dir: str, out_dir: str, profile: Dict[str, Any], path_file: Optional[str] = None,
            device: Optional[str] = None, hap: Optional[str] = None, no_launch: bool = False,
            screenshots: bool = False, subdir: str = "dynamic", wait_before: float = 2.0) -> Dict[str, Any]:
    """Capture baseline (and optional business path steps) into <out>/<subdir>/."""
    project = Path(project_dir).resolve()
    out = Path(out_dir)
    dyn_dir = out / subdir
    dyn_dir.mkdir(parents=True, exist_ok=True)
    dev_info = resolve_device(profile, device or (profile.get("config") or {}).get("device"))
    dev = dev_info["device"]
    density, density_src = detect_density(profile, dev)
    manifest: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "started_at": now_iso(),
        "subdir": subdir,
        "device": dev_info,
        "bundle": _bundle(profile),
        "ability": _ability(profile),
        "density": density,
        "density_source": density_src,
        "density_assumed": density is None,
        "density_effective": density if density is not None else 3.0,
        "hap_installed": None,
        "launch": None,
        "path_file": None,
        "path_plan": None,
        "steps": [],
        "status": "in_progress",
    }
    if hap:
        hap_path = str(Path(hap).expanduser().resolve())
        rc, o, e = run_hdc(profile, ["install", "-r", hap_path], dev, allow_fail=True, timeout=120)
        manifest["hap_installed"] = {"hap": hap_path, "rc": rc, "output": truncate(o or e, 300)}
        if rc != 0:
            manifest["status"] = "failed"
            manifest["error"] = f"Failed to install hap: {truncate(o or e, 400)}"
            save_json(dyn_dir / "manifest.json", manifest)
            return manifest
    if not no_launch:
        manifest["launch"] = launch_app(profile, dev)
        time.sleep(wait_before)
    plan = None
    if path_file:
        plan = load_json(path_file, None)
        if not isinstance(plan, dict) or not isinstance(plan.get("steps"), list):
            manifest["status"] = "failed"
            manifest["error"] = f"Unable to parse business path file or missing steps array: {path_file}"
            save_json(dyn_dir / "manifest.json", manifest)
            return manifest
        manifest["path_file"] = str(Path(path_file).resolve())
        manifest["path_plan"] = plan
        shutil.copyfile(path_file, dyn_dir / "business_path.json")
    # baseline
    try:
        base = capture_snapshot(profile, dev, dyn_dir, 0, "baseline", screenshots)
    except HdcError as e:
        manifest["status"] = "failed"
        manifest["error"] = str(e)
        save_json(dyn_dir / "manifest.json", manifest)
        return manifest
    manifest["steps"].append({"index": 0, "label": "baseline", "kind": "baseline", "action": "capture",
                              "success": True, "snapshot": base})
    if plan is None:
        # baseline-only mode: export targets to help author the business path
        try:
            comp_nodes, _ = load_tree_nodes(Path(base["component_tree"]), _bundle(profile))
        except Exception:  # noqa: BLE001
            comp_nodes = []
        targets = _screen_targets(comp_nodes)
        save_json(dyn_dir / "interactive_targets.json", targets)
        lines = ["# Interactive targets on the current page (for authoring a business path)", ""]
        for i, t in enumerate(targets):
            lines.append(f"{i}. type={t['type']} text={t['text']!r} key={t['key']!r} "
                         f"hint={t['hint']!r} center={t['center']} clickable={t['clickable']}")
        write_text(dyn_dir / "interactive_targets.md", "\n".join(lines) + "\n")
        manifest["interactive_targets"] = {"json": str(dyn_dir / "interactive_targets.json"),
                                           "md": str(dyn_dir / "interactive_targets.md"),
                                           "count": len(targets)}
        manifest["status"] = "baseline_ok"
        manifest["finished_at"] = now_iso()
        save_json(dyn_dir / "manifest.json", manifest)
        return manifest

    # replay steps
    comp_nodes, _ = load_tree_nodes(Path(base["component_tree"]), _bundle(profile))
    screen = tuple(base.get("screen_size") or (1260, 2720))
    status = "ok"
    error = None
    for i, st in enumerate(plan.get("steps", []), start=1):
        if not isinstance(st, dict):
            status, error = "failed", f"step {i} is not an object"
            break
        action = str(st.get("action", "")).lower()
        entry: Dict[str, Any] = {"index": i, "action": action, "note": st.get("note"),
                                 "page": st.get("page"), "expect": st.get("expect")}
        exec_res = _execute_step(profile, dev, st, comp_nodes, screen)
        entry["execution"] = exec_res
        entry["success"] = bool(exec_res.get("success"))
        if not entry["success"]:
            entry["error"] = exec_res.get("detail")
            manifest["steps"].append(entry)
            status, error = "failed", f"step {i} ({action}) failed: {exec_res.get('detail')}"
            break
        # capture after every step except pure wait (unless wait specifies label/page)
        should_capture = action != "wait" or st.get("page") or st.get("label")
        if should_capture:
            time.sleep(float(st.get("wait_after", 0.6)))
            label = st.get("label") or st.get("page") or (
                f"{action}_{(st.get('target') or {}).get('text', '')}" if action != "snapshot" else "snapshot")
            try:
                snap = capture_snapshot(profile, dev, dyn_dir, i, str(label), screenshots)
            except HdcError as e:
                entry["success"] = False
                entry["error"] = f"Capture failed: {e}"
                manifest["steps"].append(entry)
                status, error = "failed", entry["error"]
                break
            entry["snapshot"] = snap
            if snap.get("component_tree"):
                comp_nodes, _ = load_tree_nodes(Path(snap["component_tree"]), _bundle(profile))
            screen = tuple(snap.get("screen_size") or screen)
            if not snap.get("app_foreground"):
                entry["warning"] = "Target app window not found in the accessibility tree at capture time (app may have exited or the launcher was captured)"
        manifest["steps"].append(entry)
    manifest["status"] = status
    manifest["error"] = error
    manifest["finished_at"] = now_iso()
    save_json(dyn_dir / "manifest.json", manifest)
    return manifest


# ---------------------------------------------------------------------------
# Runtime analysis
# ---------------------------------------------------------------------------

def _static_match(ir: Dict[str, Any], rn: Dict[str, Any], step_page: Optional[str]) -> Optional[Dict[str, Any]]:
    nodes = ir.get("nodes", {})
    cands = []
    rtext = norm_key(rn.get("text"))
    rtype = rn.get("type")
    page_hint = step_page or ""
    if rn.get("pagePath"):
        page_hint = rn["pagePath"].split("/")[-1] or page_hint
    for n in nodes.values():
        ids = n.get("identifiers") or {}
        id_match = False
        id_score = 0
        if rn.get("key") and ids.get("key") == rn.get("key"):
            id_match = True
            id_score += 10
        if rn.get("id") and ids.get("id") == rn.get("id"):
            id_match = True
            id_score += 8
        if rn.get("accessibilityId") and ids.get("id") == rn.get("accessibilityId"):
            id_match = True
            id_score += 8
        if rn.get("clickable") and not n.get("click_like") and not id_match:
            continue
        comp = n["component"]
        type_ok = (comp == rtype) or (rtype == "Button" and comp in ("Button",)) or \
                  (rtype in ("Image", "SymbolGlyph") and comp in ("Image", "SymbolGlyph")) or id_match
        if not type_ok:
            continue
        score = id_score
        nm = norm_key((n.get("name") or {}).get("value"))
        tx = norm_key((n.get("text") or {}).get("value"))
        if rtext and (rtext == nm or rtext == tx):
            score += 5
        elif rtext and nm and (rtext in nm or nm in rtext):
            score += 2
        elif not rtext and (n.get("name") or {}).get("empty") and n.get("click_like"):
            score += 1
        if page_hint and n.get("page_guess") and (page_hint in n["page_guess"] or n["page_guess"] in page_hint):
            score += 3
        if score > 0:
            cands.append((score, n))
    if not cands:
        return None
    cands.sort(key=lambda x: -x[0])
    best = cands[0]
    if best[0] < 4:
        return None
    return best[1]


def analyze_dynamic(ir: Dict[str, Any], profile: Dict[str, Any], out_dir: str,
                    subdir: str = "dynamic") -> Dict[str, Any]:
    out = Path(out_dir)
    dyn_dir = out / subdir
    manifest = load_json(dyn_dir / "manifest.json", None)
    if not manifest:
        raise FileNotFoundError(f"Dynamic capture manifest not found: {dyn_dir / 'manifest.json'}; run capture first.")
    cfg = profile.get("config") or {}
    min_vp = float(cfg.get("min_touch_target_vp", 48) or 48)
    disabled_rules = set(cfg.get("disabled_rules") or [])
    severity_overrides = cfg.get("severity_overrides") or {}
    density = float(manifest.get("density_effective") or 3.0)
    density_known = not manifest.get("density_assumed", True)
    bundle = manifest.get("bundle")
    plan = manifest.get("path_plan") or {}
    plan_steps = plan.get("steps", []) if isinstance(plan, dict) else []

    findings: List[Dict[str, Any]] = []
    step_summaries = []
    cumulative_path = ["Launch the app into its initial page"]
    notes: List[str] = []
    reader_seen = False
    for ent in manifest.get("steps", []):
        snap = ent.get("snapshot")
        idx = ent.get("index")
        if idx and idx - 1 < len(plan_steps):
            ps = plan_steps[idx - 1]
            lbl = ps.get("note") or ps.get("page") or f"{ps.get('action')} {(ps.get('target') or {}).get('text', '')}".strip()
            if ps.get("action") != "wait" or ps.get("page"):
                cumulative_path.append(lbl)
        if not snap:
            continue
        step_label = snap.get("dir") or f"step_{idx:03d}"
        plan_page = plan_steps[idx - 1].get("page") if (idx and idx - 1 < len(plan_steps)) else None
        page = ent.get("page") or plan_page or (snap.get("page_paths") or [""])[0] or ""
        # Always re-derive screen-reader state from the tree being analysed (never trust a stale manifest copy).
        a11y_tree_obj = load_json(Path(snap["a11y_tree"]), None)
        sr = detect_screen_reader(a11y_tree_obj) if a11y_tree_obj is not None else (snap.get("screen_reader") or {})
        reader_seen = reader_seen or bool(sr.get("screen_reader_active"))
        comp_raw, _ = load_tree_nodes(Path(snap["component_tree"]), bundle)
        a11y_raw, _ = load_tree_nodes(Path(snap["a11y_tree"]), bundle)
        comp = [normalize_runtime_node(n) for n in comp_raw]
        a11y = [normalize_runtime_node(n) for n in a11y_raw]
        W, H = snap.get("screen_size") or _screen_size(comp_raw)
        screen_area = max(1, W * H)
        base = {
            "source": "dynamic", "confidence": "high" if density_known else "medium",
            "step_index": idx, "step_id": step_label, "step_label": ent.get("label") or step_label,
            "page": page, "page_paths": snap.get("page_paths") or [],
            "trigger_path": list(cumulative_path), "file": None, "line": None, "node_id": None,
            "first_seen": now_iso(), "status": "open",
        }

        def add(rule: str, rn: Dict[str, Any], message: str, evidence: str, fix_type: str,
                safety: str = "manual", extra: Optional[Dict[str, Any]] = None) -> None:
            if rule in disabled_rules:
                return
            m = _static_match(ir, rn, page)
            f = dict(base)
            f.update({
                "rule": rule, "title": DYN_RULES[rule]["title"],
                "severity": severity_overrides.get(rule, DYN_RULES[rule]["severity"]),
                "message": message, "evidence": evidence,
                "runtime_node": {k: rn.get(k) for k in ("type", "text", "description", "hint", "accessibilityId",
                                                        "key", "pagePath", "bounds_raw", "center", "clickable",
                                                        "checkable", "checked", "selected")},
                "name": _display_name(rn) or None,
                "component": rn.get("type"),
                "fix": {"type": fix_type, "safety": safety, "template": DYN_RULES[rule]["fix_template"],
                        "summary": "Fix the source using runtime evidence (see template)" if m else "Runtime issue found; locate and fix in source manually",
                        "params": {}},
            })
            if m:
                f["related_static_node_id"] = m["id"]
                f["file"] = m["file"]
                f["line"] = m["line"]
                f["component"] = m["component"]
                f["runtime_page"] = page
                f["evidence"] += f"; mapped_static={m['id']} {m['component']}@{m['file']}:{m['line']}"
            if extra:
                f.update(extra)
            findings.append(f)

        # --- DYN-EXPOSE-001: clickable visible comp node missing from a11y tree
        a11y_click = [n for n in a11y if n["clickable"] and n["visible"]]
        for cn in comp:
            if not cn["clickable"] or not cn["visible"]:
                continue
            if cn["size"] and (cn["size"][0] <= 0 or cn["size"][1] <= 0):
                continue
            area = (cn["size"][0] * cn["size"][1]) if cn["size"] else 0
            if area > 0.85 * screen_area:
                continue
            matched = False
            for an in a11y_click:
                if not cn["bounds"] or not an["bounds"]:
                    continue
                if _iou(cn["bounds"], an["bounds"]) > 0.35 or _contains(an["bounds"], cn["bounds"], 12) or _contains(cn["bounds"], an["bounds"], 12):
                    # type/text should not grossly contradict
                    if not cn["text"] or not an["text"] or norm_key(cn["text"]) == norm_key(an["text"]):
                        matched = True
                        break
            if not matched:
                add("A11Y-DYN-EXPOSE-001", cn,
                    f"Clickable {cn['type']} in the component tree ({_display_name(cn) or 'no text'}, {cn['bounds_raw']}) has no corresponding focusable node in the accessibility tree.",
                    f"comp={{type={cn['type']}, text={cn['text']!r}, bounds={cn['bounds_raw']}}}; a11y_clickable_nodes={len(a11y_click)}",
                    "manual")

        # --- per-a11y-node rules
        seen_dup = set()
        order_nodes = []
        for i, an in enumerate(a11y):
            name = _display_name(an)
            if an["size"] and (an["size"][0] * an["size"][1]) > 0.65 * screen_area and not name:
                continue  # window/root container
            if not an["visible"]:
                continue
            if an["clickable"]:
                # DYN-NAME-001
                if not name and an["bounds"]:
                    add("A11Y-DYN-NAME-001", an,
                        f"Clickable {an['type']} in the accessibility tree (bounds={an['bounds_raw']}) has no accessible name (text/description/hint are all empty).",
                        f"a11y node: type={an['type']} accessibilityId={an['accessibilityId']} text='' description='' hint='' bounds={an['bounds_raw']}",
                        "add_label")
                # DYN-NAME-003: description-only name (no primary text/accessibilityText)
                if not an["text"].strip() and an["description"].strip():
                    add("A11Y-DYN-NAME-003", an,
                        f"Clickable {an['type']} in the accessibility tree has only description (\"{an['description'].strip()}\") and no primary name text/accessibilityText.",
                        f"a11y node: text='' description={an['description']!r} bounds={an['bounds_raw']}",
                        "add_label")
                # DYN-ROLE-001
                if an["type"] in ROLE_TYPE_FOR_RUNTIME:
                    add("A11Y-DYN-ROLE-001", an,
                        f"This node is clickable in the accessibility tree, but its type is still {an['type']}; screen readers will not announce an interactive role such as 'button'.",
                        f"a11y node: type={an['type']} clickable=true text={an['text']!r} bounds={an['bounds_raw']}",
                        "add_role")
                # DYN-SIZE-001
                if an["size"]:
                    w_vp, h_vp = an["size"][0] / density, an["size"][1] / density
                    if (w_vp + 0.01 < min_vp or h_vp + 0.01 < min_vp) and not (w_vp > 600 or h_vp > 600):
                        add("A11Y-DYN-SIZE-001", an,
                            f"Runtime clickable target is only {w_vp:.1f}x{h_vp:.1f}vp (px {an['size'][0]}x{an['size'][1]}, density={density:g}), smaller than {min_vp:g}vp.",
                            f"a11y node: bounds={an['bounds_raw']}; density={density:g}({manifest.get('density_source')}); min_vp={min_vp:g}",
                            "expand_touch_target",
                            extra={"importance": "high"})
            # DYN-NAME-002 forbidden phrases
            if name:
                instr = INSTRUCTION_RE.search(name)
                bad_type = FORBIDDEN_TYPE_RE.match(name.strip())
                if instr or bad_type:
                    sev = DYN_RULES["A11Y-DYN-NAME-002"]["severity"]
                    add("A11Y-DYN-NAME-002", an,
                        f"Runtime announced name \"{name}\" contains {'interaction instructions' if instr else 'a control type'} \"{(instr.group(0) if instr else name)}\", duplicating what the screen reader appends automatically.",
                        f"a11y node: text={name!r}; matched={(instr.group(0) if instr else name)!r}",
                        "clean_name")
            # DYN-NAME-004: accessible name does not contain visible original text (label-in-name)
            if an["clickable"]:
                orig = (an.get("originalText") or "").strip()
                shown_name = (an.get("text") or "").strip()
                if orig and shown_name:
                    on, tn = _norm_label_match(orig), _norm_label_match(shown_name)
                    if on and tn and on not in tn:
                        add("A11Y-DYN-NAME-004", an,
                            f"Runtime announced name \"{shown_name}\" does not contain the visible text \"{orig}\"; voice control commands naming the visible label cannot match this control.",
                            f"a11y node: text={shown_name!r}; originalText={orig!r}; bounds={an['bounds_raw']}",
                            "label_in_name")
            if name or an["clickable"]:
                order_nodes.append(an)
            # duplicate announcements: same text & overlapping/contained bounds
            if name:
                for prev in findings:
                    if prev.get("source") != "dynamic" or prev.get("step_id") != step_label:
                        continue
                    if prev["rule"] != "A11Y-DYN-DUP-001":
                        continue
                    prn = prev.get("runtime_node") or {}
                    if norm_key(prev.get("name")) != norm_key(name):
                        continue
                    pb = parse_bounds(prn.get("bounds_raw"))
                    if _iou(pb, an["bounds"]) > 0.3 or _contains(pb, an["bounds"], 4) or _contains(an["bounds"], pb, 4):
                        seen_dup.add(norm_key(name))
                        break
                else:
                    pass
                key_n = norm_key(name)
                if key_n in seen_dup:
                    continue
                # look ahead for a duplicate candidate
                for other in a11y[i + 1:]:
                    if norm_key(_display_name(other)) == key_n and other["visible"] and other["bounds"]:
                        if _iou(other["bounds"], an["bounds"]) > 0.3 or _contains(other["bounds"], an["bounds"], 4) or _contains(an["bounds"], other["bounds"], 4):
                            seen_dup.add(key_n)
                            add("A11Y-DYN-DUP-001", an,
                                f"\"{truncate(name, 30)}\" appears repeatedly in overlapping/contained areas of the accessibility tree; the screen reader must swipe past the same information multiple times.",
                                f"a11y nodes duplicated: {an['type']}@{an['bounds_raw']} and {other['type']}@{other['bounds_raw']}; "
                                "when a parent and child expose the same text, use accessibilityGroup(true) to merge them into a single focus stop.",
                                "group_focus")
                            break

        # --- DYN-ORDER-001: DFS order vs visual order
        uniq = []
        seen_pos = set()
        for an in order_nodes:
            if not an["bounds"]:
                continue
            keyp = (an["bounds"][0], an["bounds"][1], an["bounds"][2], an["bounds"][3], norm_key(an["text"]))
            if keyp in seen_pos:
                continue
            seen_pos.add(keyp)
            uniq.append(an)
        if len(uniq) >= 5:
            visual = sorted(range(len(uniq)), key=lambda k: (uniq[k]["bounds"][1], uniq[k]["bounds"][0]))
            pos_in_visual = {idx: rank for rank, idx in enumerate(visual)}
            seq = [pos_in_visual[k] for k in range(len(uniq))]
            inv = sum(1 for a in range(len(seq)) for b in range(a + 1, len(seq)) if seq[a] > seq[b])
            ratio = inv / float(len(seq) * (len(seq) - 1) / 2.0)
            if ratio > 0.25 and inv >= 4:
                pseudo = {"type": "TreeOrder", "text": f"{len(uniq)} nodes", "bounds_raw": "multiple",
                          "bounds": None, "clickable": False}
                add("A11Y-DYN-ORDER-001", pseudo,
                    f"Accessibility-tree depth-first order differs clearly from visual order (inversion ratio {ratio:.0%}); screen reader focus may jump around while swiping.",
                    f"nodes={len(uniq)}; inversions={inv}; ratio={ratio:.2f}; threshold=0.25; check component declaration order / absolute positioning / zIndex in source",
                    "reorder_focus")

        # --- DYN-OVERLAP-001: overlapping clickable hit areas
        clickables = [an for an in a11y if an["clickable"] and an["visible"] and an["bounds"] and
                      not (an["size"] and an["size"][0] * an["size"][1] > 0.65 * screen_area)]
        overlap_added = 0
        for i in range(len(clickables)):
            if overlap_added >= 12:
                break
            for j in range(i + 1, len(clickables)):
                if overlap_added >= 12:
                    break
                a, b = clickables[i], clickables[j]
                iou = _iou(a["bounds"], b["bounds"])
                if iou > 0.2:
                    overlap_added += 1
                    add("A11Y-DYN-OVERLAP-001", a,
                        f"Two clickable hit areas overlap by {iou:.0%}: {a['type']} \"{truncate(_display_name(a) or '∅', 20)}\""
                        f" ({a['bounds_raw']}) and {b['type']} \"{truncate(_display_name(b) or '∅', 20)}\" ({b['bounds_raw']})",
                        f"pair_iou={iou:.2f}; A={a['type']}@{a['bounds_raw']} name={_display_name(a)!r}; "
                        f"B={b['type']}@{b['bounds_raw']} name={_display_name(b)!r}; "
                        "Nested click handling, stacked absolute positioning or an oversized responseRegion can all cause mis-taps/focus contention",
                        "fix_overlap")

        # --- DYN-AMBIGUOUS-001: identical names on non-overlapping clickable controls
        by_name: Dict[str, List[Dict[str, Any]]] = {}
        for an in clickables:
            nm = _display_name(an)
            if nm:
                by_name.setdefault(norm_key(nm), []).append(an)
        amb_added = 0
        for key_n, group in by_name.items():
            if amb_added >= 8:
                break
            if len(group) < 2:
                continue
            distinct: List[Dict[str, Any]] = []
            for n in group:
                if not any(_iou(n["bounds"], o["bounds"]) > 0.2 or
                           _contains(o["bounds"], n["bounds"], 4) or _contains(n["bounds"], o["bounds"], 4)
                           for o in distinct):
                    distinct.append(n)
            if len(distinct) < 2:
                continue
            descs = [n["description"].strip() for n in distinct if n["description"].strip()]
            if len(set(descs)) >= len(distinct):
                continue  # each control already has a distinct description
            amb_added += 1
            disp = _display_name(distinct[0])
            add("A11Y-DYN-AMBIGUOUS-001", distinct[0],
                f"This page has {len(distinct)} clickable controls with the same name \"{truncate(disp, 30)}\" and no distinguishing descriptions; screen reader users cannot tell them apart.",
                "controls=" + "; ".join(f"{n['type']}@{n['bounds_raw']} desc={n['description']!r}" for n in distinct[:6]),
                "add_context_label")

        step_summaries.append({
            "step_index": idx, "step_id": step_label, "page": page, "page_paths": snap.get("page_paths"),
            "app_foreground": snap.get("app_foreground"),
            "screen_reader_active": sr.get("screen_reader_active"),
            "component_nodes": len(comp), "a11y_nodes": len(a11y),
            "clickable_a11y_nodes": len(a11y_click),
            "findings": sum(1 for f in findings if f.get("step_id") == step_label),
        })

    if not reader_seen:
        notes.append("No floating navigation window (com.huawei.hms.floatingnavigation) was detected during capture, so the screen reader is considered not active. "
                     "dumpLayout -i is still a valid base semantic tree; spoken output (order, audio) must be verified manually with the screen reader enabled.")
    else:
        notes.append("A screen-reader floating navigation window was detected; the screen reader is active. Note: the focused field in dumpLayout -i reflects only the window/input focus chain, not accessibility focus.")
    if not density_known:
        notes.append(f"Unable to read screen density from the device; vp is estimated with density={density:g} (density_assumed=true); small-target findings are marked medium confidence.")

    # fingerprints & dedupe dynamic findings
    counters: Dict[str, int] = {}
    findings.sort(key=lambda f: (f.get("step_index") or 0, f["rule"], (f.get("runtime_node") or {}).get("bounds_raw") or ""))
    for f in findings:
        base = "|".join(["dyn", f["rule"], str(f.get("step_id")), f.get("component") or "",
                         str(f.get("page") or "")])
        i = counters.get(base, 0)
        counters[base] = i + 1
        f["fingerprint"] = f"{base}#{i}"
        f["rule_key"] = base
    for f in findings:
        fix = f.get("fix") or {}
        fix["safety"] = "manual"  # runtime findings never auto-applied directly
        fix["summary"] = fix.get("summary", "")
        if f.get("related_static_node_id"):
            n = (ir.get("nodes") or {}).get(f["related_static_node_id"])
            if n:
                fix["params"] = {"related_node_id": n["id"], "file": n["file"], "line": n["line"]}

    model = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now_iso(),
        "subdir": subdir,
        "device": manifest.get("device"),
        "bundle": bundle,
        "density": density, "density_source": manifest.get("density_source"),
        "density_known": density_known,
        "path_name": plan.get("name") if isinstance(plan, dict) else None,
        "rules": DYN_RULES,
        "steps": step_summaries,
        "findings": findings,
        "notes": notes,
        "stats": {
            "steps": len(step_summaries),
            "total": len(findings),
            "by_severity": {s: sum(1 for f in findings if f["severity"] == s) for s in ("critical", "serious", "moderate", "minor")},
            "by_rule": {r: sum(1 for f in findings if f["rule"] == r) for r in sorted({f["rule"] for f in findings})},
        },
    }
    save_json(out / subdir / "dynamic_findings.json", model)
    return model
