"""Build the language-neutral Semantic IR from parsed ArkTS / Cangjie UI chains."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import SCHEMA_VERSION
from .parser import parse_ui_file
from .profile import SKIP_DIRS, load_config
from .util import (dedupe_preserve, find_matching, line_of, load_json, norm_key, norm_ws,
                   now_iso, read_text, rel_posix, save_json, sha1, strip_quotes)

# ---------------------------------------------------------------------------
# Component knowledge (conservative; unknown components are treated as custom)
# ---------------------------------------------------------------------------

ROLE_BY_COMPONENT: Dict[str, str] = {
    "Button": "button", "Image": "image", "SymbolGlyph": "image", "ImageSpan": "image",
    "Text": "text", "Span": "text", "Marquee": "text", "TextClock": "text", "TextTimer": "text",
    "RichText": "text", "RichEditor": "textfield",
    "TextInput": "textfield", "TextArea": "textfield", "Search": "search",
    "Checkbox": "checkbox", "CheckboxGroup": "checkbox", "Radio": "radio", "Toggle": "switch",
    "Slider": "slider", "Select": "select", "Rating": "rating", "Progress": "progress",
    "LoadingProgress": "progress", "Link": "link", "TabContent": "tab", "Tabs": "tablist",
    "ListItem": "listitem", "List": "list", "Grid": "grid", "GridItem": "griditem",
    "WaterFlow": "grid", "FlowItem": "griditem", "Swiper": "carousel", "Menu": "menu",
    "MenuItem": "menuitem", "MenuItemGroup": "menu", "Navigation": "navigation",
    "NavDestination": "page", "NavRouter": "navigation", "Stepper": "stepper",
    "DatePicker": "picker", "TimePicker": "picker", "TextPicker": "picker",
    "Web": "web", "Video": "video", "Gauge": "gauge", "Refresh": "refresh", "Scroll": "scroll",
    "Dialog": "dialog", "AlertDialog": "dialog", "CustomDialog": "dialog",
}

CONTAINER_COMPONENTS = {
    "Row", "Column", "Stack", "Flex", "RelativeContainer", "GridRow", "GridCol", "Scroll",
    "List", "ListItem", "Grid", "GridItem", "WaterFlow", "FlowItem", "Swiper", "Tabs",
    "TabContent", "Navigation", "NavDestination", "Refresh", "SideBarContainer", "Panel",
    "Blank", "Divider", "Badge", "Counter", "Form", "FormItem", "Scrollable", "Swiper",
}

# Components that already carry an interactive semantic role.
ROLE_BEARING_INTERACTIVE = {
    "Button", "Checkbox", "CheckboxGroup", "Radio", "Toggle", "Slider", "TextInput", "TextArea",
    "Search", "Select", "Rating", "Link", "MenuItem", "DatePicker", "TimePicker", "TextPicker",
    "Stepper", "RichEditor", "Web", "Video",
}
# Components that accept click-like actions and need to be announced as controls.
ACTIVATABLE_BY_DEFAULT = {
    "Button", "Checkbox", "CheckboxGroup", "Radio", "Toggle", "Slider", "TextInput", "TextArea",
    "Search", "Select", "Rating", "Link", "MenuItem", "DatePicker", "TimePicker", "TextPicker",
    "Stepper", "RichEditor", "Web", "Video",
}
TEXT_ARG_COMPONENTS = {"Text", "Button", "Span", "Marquee", "TextClock", "TextTimer", "Link",
                       "RichText", "MenuItem", "TabContent", "Toast"}
INPUT_COMPONENTS = {"TextInput", "TextArea", "Search"}
IMAGE_COMPONENTS = {"Image", "SymbolGlyph", "ImageSpan"}
CUSTOM_DRAWING_COMPONENTS = {"Canvas", "XComponent", "Web", "Video", "Map", "MapComponent", "WebView", "Drawing"}
NATIVE_TOGGLE_COMPONENTS = {"Toggle", "Checkbox", "Radio", "CheckboxGroup"}

NAV_PATTERNS = (
    re.compile(r"(?:pushUrl|replaceUrl|pushPathByName|pushDestinationByName|pushPath|pushDestination|"
               r"pushNamedRoute|replacePath|pushPathInfo|pushDestinationInfo)\s*\(\s*\{[^}]{0,500}?"
               r"(?:url|name)\s*:\s*['\"]([^'\"]+)['\"]", re.S),
    re.compile(r"(?:url|name)\s*:\s*['\"](pages/[^'\"]+)['\"]"),
    re.compile(r"['\"](pages/[A-Za-z0-9_/\-]+)['\"]"),
)
SUPPRESS_RE = re.compile(
    r"a11y-ignore(-next-line)?\s+(A11Y-[A-Z0-9-]+|\*)(?:\s*[:：—\-]\s*(.*?))?\s*$", re.I)


def parse_suppressions(code: str) -> List[Dict[str, Any]]:
    """Parse inline suppression comments:
      // a11y-ignore-next-line A11Y-NAME-002: decorative image manually confirmed
      // a11y-ignore A11Y-NAME-008 reason...
    """
    out: List[Dict[str, Any]] = []
    for idx, line in enumerate(code.splitlines(), start=1):
        if "a11y-ignore" not in line.lower():
            continue
        body = line
        if "//" in body:
            body = body.split("//", 1)[1]
        elif "/*" in body:
            body = body.split("/*", 1)[1]
        body = body.replace("*/", "").strip()
        m = SUPPRESS_RE.search(body)
        if not m:
            continue
        out.append({
            "line": idx,
            "mode": "next-line" if m.group(1) else "same-or-next",
            "rule": m.group(2).upper() if m.group(2) != "*" else "*",
            "reason": (m.group(3) or "").strip() or "inline suppression",
        })
    return out


def normalize_route(raw: str) -> str:
    r = raw.strip().strip("'\"").lstrip("/")
    r = r.split("?")[0]
    r = re.sub(r"\.(ets|cj|ts)$", "", r)
    return r


def _extract_navigation_targets(*texts: str) -> List[str]:
    targets: List[str] = []
    for text in texts:
        if not text:
            continue
        for pat in NAV_PATTERNS:
            for m in pat.finditer(text):
                val = m.group(1)
                if val and "${" not in val:
                    targets.append(normalize_route(val))
    return dedupe_preserve([t for t in targets if t])

COLOR_NAMES = {
    "red": "#FF0000", "green": "#008000", "blue": "#0000FF", "black": "#000000",
    "white": "#FFFFFF", "gray": "#808080", "grey": "#808080", "yellow": "#FFFF00",
    "orange": "#FFA500", "pink": "#FFC0CB", "purple": "#800080", "transparent": "#00000000",
    "brown": "#A52A2A", "cyan": "#00FFFF", "magenta": "#FF00FF", "lightgray": "#D3D3D3",
    "lightgrey": "#D3D3D3", "darkgray": "#A9A9A9", "silver": "#C0C0C0",
}


# ---------------------------------------------------------------------------
# Resources
# ---------------------------------------------------------------------------

def load_resources(project: Path) -> Dict[str, Any]:
    strings: Dict[str, Dict[str, str]] = {}
    media: List[str] = []
    for root, dirs, files in os.walk(project):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        parts = Path(root).parts
        if "resources" not in parts:
            continue
        # .../resources/<qualifier>/element/string.json
        if os.path.basename(root) == "element" or os.path.basename(root) == "media":
            kind = os.path.basename(root)
            qual = "base"
            try:
                idx = parts.index("resources")
                if idx + 1 < len(parts):
                    qual = parts[idx + 1]
            except ValueError:
                pass
            if kind == "element":
                for fn in files:
                    if fn.endswith(".json"):
                        obj = load_json(Path(root) / fn, None)
                        if isinstance(obj, list):
                            bucket = strings.setdefault(qual, {})
                            for item in obj:
                                if isinstance(item, dict) and item.get("name"):
                                    bucket.setdefault(str(item["name"]), str(item.get("value", "")))
                        elif isinstance(obj, dict) and "string" in obj:
                            bucket = strings.setdefault(qual, {})
                            for item in obj.get("string", []):
                                if isinstance(item, dict) and item.get("name"):
                                    bucket.setdefault(str(item["name"]), str(item.get("value", "")))
            elif kind == "media":
                for fn in files:
                    media.append(Path(fn).stem)
    locales = sorted(strings.keys())
    return {"strings": strings, "locales": locales, "media": sorted(set(media)),
            "has_multiple_locales": len([l for l in locales if l != "base"]) > 0}


def resolve_resource(res: Dict[str, Any], rtype: str, key: str) -> Dict[str, Any]:
    if rtype == "string":
        base = res.get("strings", {}).get("base", {})
        val = base.get(key)
        present = [loc for loc, mp in res.get("strings", {}).items() if key in mp]
        return {
            "resolved": val is not None,
            "value": val,
            "key": key,
            "type": "string",
            "locales_present": sorted(present),
            "only_base": bool(val is not None and not any(l != "base" for l in present)),
        }
    if rtype == "media":
        return {"resolved": key in res.get("media", []), "value": None, "key": key, "type": "media",
                "locales_present": [], "only_base": False}
    if rtype == "symbol":
        return {"resolved": True, "value": None, "key": key, "type": "symbol",
                "locales_present": [], "only_base": False}
    return {"resolved": False, "value": None, "key": key, "type": rtype,
            "locales_present": [], "only_base": False}


RESOURCE_RE = re.compile(
    r"(?:\$r\(\s*['\"]app\.(\w+)\.(\w+)['\"](?:\s*,[^)]*)?\)|@r\(\s*app\.(\w+)\.(\w+)\s*\))"
)


def analyze_expr(raw: Optional[str], resources: Dict[str, Any]) -> Dict[str, Any]:
    """Classify an ArkTS/Cangjie expression used as text/label/color/etc."""
    base = {"raw": raw.strip() if isinstance(raw, str) else "", "kind": "none", "value": None,
            "dynamic": False, "empty": True, "resource": None, "candidates": []}
    if raw is None:
        return base
    s = raw.strip()
    if not s:
        return base
    raw = s
    # unwrap redundant outer parentheses
    while s.startswith("(") and find_matching(s, 0, len(s)) == len(s) - 1:
        s = s[1:-1].strip()

    m = RESOURCE_RE.fullmatch(s)
    if not m:
        m = RESOURCE_RE.search(s)
        if m:
            # Only treat as pure resource when the match covers the whole expression
            if m.start() != 0 or m.end() != len(s):
                m = None
    if m:
        rtype = (m.group(1) or m.group(3) or "").lower()
        key = m.group(2) or m.group(4) or ""
        # normalize sys.symbol keys (with dots) — media/resource keys usually \w+
        if rtype not in ("string", "media", "symbol", "color", "float", "boolean", "plural"):
            rtype = rtype or "string"
        res = resolve_resource(resources, rtype, key)
        return {**base, "raw": raw, "kind": "resource", "value": res.get("value"),
                "empty": not bool(res.get("value")), "resource": res, "type": rtype,
                "dynamic": False, "candidates": [res["value"]] if res.get("value") else []}

    # whole string literal (single/double/backtick without interpolation)
    if s[0] in "\"'`":
        end = _skip_string_local(s, 0, len(s))
        if end == len(s):
            body = s[1:-1]
            if s[0] == "`" and "${" in body:
                cands = [x.strip() for x in re.findall(r"['\"]([^'\"]*)['\"]", body)]
                return {**base, "raw": raw, "kind": "dynamic", "dynamic": True, "empty": not bool(cands),
                        "value": None, "candidates": cands}
            val = strip_quotes(s)
            if val is None:
                val = body
            return {**base, "raw": raw, "kind": "literal", "value": val, "empty": val.strip() == "",
                    "candidates": [val]}

    # dynamic ternary / Cangjie if-expression / this binding / function call
    cands = [mm.group(2) for mm in re.finditer(r"(?<!\w)(['\"])((?:\\.|(?!\1).)*)\1", s)]
    cands = [c for c in cands if c is not None]
    is_dyn = any(tok in s for tok in ("this.", "?", "${", "if", " ? ", "=>")) or bool(cands)
    return {**base, "raw": raw, "kind": "dynamic" if is_dyn else "expr", "dynamic": bool(is_dyn or cands),
            "value": None, "empty": False, "candidates": dedupe_preserve(cands)}


def _skip_string_local(s: str, i: int, end: int) -> int:
    q = s[i]
    i += 1
    while i < end:
        if s[i] == "\\":
            i += 2
            continue
        if q == "`" and s[i] == "$" and i + 1 < end and s[i + 1] == "{":
            close = find_matching(s, i + 1, end, "{", "}")
            i = end if close == -1 else close + 1
            continue
        if s[i] == q:
            return i + 1
        i += 1
    return end


def split_top_level(raw: str, sep_chars: str = ",") -> List[str]:
    parts, depth, start, i, n = [], 0, 0, 0, len(raw)
    while i < n:
        c = raw[i]
        if c in "\"'`":
            i = _skip_string_local(raw, i, n)
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif depth == 0 and c in sep_chars:
            parts.append(raw[start:i])
            start = i + 1
        i += 1
    tail = raw[start:]
    if tail.strip() or parts:
        parts.append(tail)
    return [p.strip() for p in parts]


def parse_object_keys(raw: str) -> Dict[str, str]:
    """Tolerant parse of `{ placeholder: 'x', width: 48 }` or `placeholder: 'x'` named args."""
    s = raw.strip()
    if s.startswith("{") and s.endswith("}"):
        s = s[1:-1]
    out: Dict[str, str] = {}
    for part in split_top_level(s):
        m = re.match(r"['\"]?([A-Za-z_]\w*)['\"]?\s*[:=]\s*(.+)$", part, re.S)
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


def numeric_value(raw: Optional[str]) -> Optional[float]:
    """Parse numeric dimension values. Returns number if literal, else None."""
    if raw is None:
        return None
    s = raw.strip()
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*(?:\.?(vp|fp|px|percent|%)|['\"](?:(-?\d+(?:\.\d+)?)(vp|fp|px|%))['\"])?", s)
    if not m:
        return None
    try:
        return float(m.group(1) or m.group(3))
    except (TypeError, ValueError):
        return None


def parse_size_value(raw: Optional[str]) -> Dict[str, Any]:
    if raw is None:
        return {"value": None, "unit": None, "percent": False}
    s = raw.strip()
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*(?:\.?(vp|fp|px))?", s)
    if m:
        return {"value": float(m.group(1)), "unit": "vp" if not m.group(2) else m.group(2), "percent": False}
    m = re.fullmatch(r"['\"](-?\d+(?:\.\d+)?)(vp|fp|px|%)['\"]", s)
    if m:
        return {"value": float(m.group(1)), "unit": m.group(2), "percent": m.group(2) == "%"}
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\.(vp|fp|px|percent)", s)
    if m:
        return {"value": float(m.group(1)), "unit": "vp" if m.group(2) == "vp" else m.group(2),
                "percent": m.group(2) == "percent"}
    return {"value": None, "unit": None, "percent": False}


def parse_color(raw: Optional[str]) -> Optional[Dict[str, Any]]:
    if raw is None:
        return None
    s = raw.strip().strip("()")
    m = re.fullmatch(r"['\"](#[0-9A-Fa-f]{3,8})['\"]", s)
    if not m:
        m = re.fullmatch(r"(#[0-9A-Fa-f]{3,8})", s)
    hexv = m.group(1) if m else None
    if not hexv:
        m2 = re.fullmatch(r"(?:Color\.)?([A-Za-z]+)", s)
        if m2 and m2.group(1).lower() in COLOR_NAMES:
            hexv = COLOR_NAMES[m2.group(1).lower()]
        elif s.lower() in COLOR_NAMES:
            hexv = COLOR_NAMES[s.lower()]
    if not hexv:
        # ArkTS $r('app.color.x') / Cangjie @r(app.color.x) cannot be resolved statically
        return None
    h = hexv[1:]
    if len(h) == 3:
        r, g, b = (int(ch * 2, 16) for ch in h)
        a = 255
    elif len(h) == 6:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        a = 255
    elif len(h) == 8:
        a, r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16)
    elif len(h) == 4:
        a = int(h[0] * 2, 16)
        r, g, b = int(h[1] * 2, 16), int(h[2] * 2, 16), int(h[3] * 2, 16)
    else:
        return None
    return {"hex": hexv.upper(), "r": r, "g": g, "b": b, "a": a}


# ---------------------------------------------------------------------------
# IR construction
# ---------------------------------------------------------------------------

TOUCH_ACTION_MODS = {"onClick": "click", "onLongClick": "longClick", "onSubmit": "submit",
                     "onChange": "change", "onTouch": None, "onAppear": None}


def _mod_map(node: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for m in node.get("modifiers", []):
        out[m["name"]] = m
    return out


def _extract_actions(mods: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    actions: Dict[str, Any] = {}
    for mname, act in (("onClick", "click"), ("onLongClick", "longClick"), ("onSubmit", "submit"),
                       ("onChange", "change")):
        if mname in mods:
            raw = mods[mname]["args_raw"]
            actions[act] = {"present": True, "raw": raw, "line": mods[mname]["line"],
                            "is_toggle": bool(re.search(r"this\.[A-Za-z_]\w*\s*=\s*!\s*this\.[A-Za-z_]\w*", raw)),
                            "mutations": _extract_mutations(raw)}
    for gname in ("gesture", "priorityGesture", "parallelGesture"):
        if gname in mods:
            raw = mods[gname]["args_raw"]
            if "TapGesture" in raw and "click" not in actions:
                actions["click"] = {"present": True, "raw": raw, "line": mods[gname]["line"],
                                    "is_toggle": False, "mutations": _extract_mutations(raw),
                                    "via": gname}
            if "LongPressGesture" in raw and "longClick" not in actions:
                actions["longClick"] = {"present": True, "raw": raw, "line": mods[gname]["line"],
                                        "is_toggle": False, "mutations": _extract_mutations(raw),
                                        "via": gname}
    return actions


def _extract_mutations(raw: str) -> Dict[str, Any]:
    mutations: Dict[str, Any] = {}
    for m in re.finditer(r"this\.([A-Za-z_]\w*)\s*=\s*(!?\s*this\.[A-Za-z_]\w*|[^;,\n)]+)", raw):
        var, rhs = m.group(1), m.group(2).strip()
        mutations[var] = {"rhs": rhs, "toggle": bool(re.fullmatch(rf"!\s*this\.{re.escape(var)}", rhs))}
    for m in re.finditer(r"this\.([A-Za-z_]\w*)\s*(\+\+|--|\+=|-=)", raw):
        mutations.setdefault(m.group(1), {"rhs": m.group(2), "toggle": False})
    return mutations


def _extract_bindings(raw: str) -> List[str]:
    return dedupe_preserve(re.findall(r"this\.([A-Za-z_]\w*)", raw))


def _extract_style(mods: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    style: Dict[str, Any] = {}
    for key in ("width", "height", "minWidth", "minHeight", "maxWidth", "maxHeight"):
        if key in mods:
            style[key] = parse_size_value(mods[key]["args_raw"])
    if "size" in mods and not (style.get("width", {}).get("value") is not None and
                               style.get("height", {}).get("value") is not None):
        obj = parse_object_keys(mods["size"]["args_raw"])
        if "width" in obj:
            style["width"] = parse_size_value(obj["width"])
        if "height" in obj:
            style["height"] = parse_size_value(obj["height"])
    if "constraintSize" in mods:
        obj = parse_object_keys(mods["constraintSize"]["args_raw"])
        for k in ("minWidth", "minHeight", "maxWidth", "maxHeight"):
            if k in obj:
                style[k] = parse_size_value(obj[k])
    # padding (number / object / named args)
    padding = {"h": 0.0, "v": 0.0, "any": False}
    if "padding" in mods:
        raw = mods["padding"]["args_raw"].strip()
        num = numeric_value(raw)
        if num is not None:
            padding = {"h": abs(num), "v": abs(num), "any": True}
        else:
            obj = parse_object_keys(raw) if (raw.startswith("{") or ":" in raw) else {}
            if obj:
                def n(k: str) -> Optional[float]:
                    return numeric_value(obj.get(k)) if k in obj else None
                left, right, top, bottom = n("left"), n("right"), n("top"), n("bottom")
                x, y = n("x"), n("y")
                vals = [v for v in (left, right, top, bottom, x, y) if v is not None]
                if vals:
                    horizontal = [v for v in (left, right, x) if v is not None]
                    vertical = [v for v in (top, bottom, y) if v is not None]
                    padding = {"h": max(horizontal) if horizontal else max(vals),
                               "v": max(vertical) if vertical else max(vals), "any": True}
    style["padding"] = padding
    if "fontSize" in mods:
        fs = numeric_value(mods["fontSize"]["args_raw"])
        style["fontSize"] = {"value": fs, "unit": "fp" if fs is not None else None}
    if "fontColor" in mods:
        col = parse_color(mods["fontColor"]["args_raw"])
        if col:
            style["fontColor"] = col
    if "backgroundColor" in mods:
        col = parse_color(mods["backgroundColor"]["args_raw"])
        if col:
            style["backgroundColor"] = col
    if "opacity" in mods:
        style["opacity"] = numeric_value(mods["opacity"]["args_raw"])
    if "visibility" in mods:
        raw = mods["visibility"]["args_raw"]
        if "None" in raw:
            style["visibility"] = "none"
        elif "Hidden" in raw:
            style["visibility"] = "hidden"
        else:
            style["visibility"] = "visible"
    if "enabled" in mods:
        style["enabled_raw"] = mods["enabled"]["args_raw"].strip()
    style["has_response_region"] = "responseRegion" in mods
    style["has_hit_test_behavior"] = "hitTestBehavior" in mods
    return style


def _first_string_lit(raw: str) -> Optional[str]:
    m = re.search(r"(['\"])((?:\\.|(?!\1).)*)\1", raw)
    if m:
        return m.group(2)
    return None


def _component_text_args(node: Dict[str, Any], resources: Dict[str, Any]) -> Dict[str, Any]:
    comp = node["component"]
    raw = node.get("args_raw") or ""
    kinds = split_top_level(raw) if raw.strip() else []
    first = kinds[0] if kinds else ""
    out = {"hint": None, "hint_analysis": None, "input_text": None}
    if comp in INPUT_COMPONENTS:
        obj = parse_object_keys(raw) if raw.strip() else {}
        ph = obj.get("placeholder") or obj.get("hint")
        if ph is None:
            # ArkTS Search('placeholder')? Search first arg is value; placeholder via object only
            pass
        if ph is not None:
            out["hint_analysis"] = analyze_expr(ph, resources)
            out["hint"] = out["hint_analysis"].get("value") or ph.strip()
        txt = obj.get("text") or obj.get("value")
        if txt is not None:
            out["input_text"] = analyze_expr(txt, resources)
        return out
    return out


def _annotation_hints(node: Dict[str, Any]) -> Dict[str, Any]:
    """Icon-name heuristics from resource keys / media names, used only as suggestions."""
    raw = (node.get("args_raw") or "")
    if node["component"] == "Button":
        m = re.search(r"button\s*\(\s*\{[^}]*icon\s*:\s*([^,}]+)", raw, re.I)
        if m:
            raw = raw + " " + m.group(1)
    key_guess = None
    m = re.search(r"(?:app\.media\.|app\.symbol\.|sys\.symbol\.)([A-Za-z0-9_]+)", raw)
    if m:
        key_guess = m.group(1)
    return {"icon_key": key_guess}


def _walk_roots(roots: List[Dict[str, Any]]):
    for r in roots:
        yield r
        for x in _walk_roots(r.get("children", [])):
            yield x


def _infer_name(node: Dict[str, Any], access: Dict[str, Any], text_an: Optional[Dict[str, Any]],
                desc_an: Optional[Dict[str, Any]], group: bool, resources: Dict[str, Any],
                children_text: List[str]) -> Dict[str, Any]:
    at = access.get("text_analysis")
    if at and not at.get("empty") and at.get("kind") != "none":
        return {"value": at.get("value") or ("<dynamic>" if at.get("dynamic") else None),
                "origin": "accessibilityText", "analysis": at, "dynamic": bool(at.get("dynamic")),
                "weak": False, "empty": False}
    if text_an and not text_an.get("empty") and text_an.get("kind") in ("literal", "resource", "dynamic"):
        return {"value": text_an.get("value") or ("<dynamic>" if text_an.get("dynamic") else None),
                "origin": "text", "analysis": text_an, "dynamic": bool(text_an.get("dynamic")),
                "weak": False, "empty": False}
    if group and children_text:
        merged = " ".join(children_text).strip()
        if merged:
            return {"value": merged, "origin": "group_merged_text", "analysis": None, "dynamic": False,
                    "weak": False, "empty": False}
    if desc_an and not desc_an.get("empty") and desc_an.get("kind") not in ("none", None):
        return {"value": desc_an.get("value") or ("<dynamic>" if desc_an.get("dynamic") else None),
                "origin": "description", "analysis": desc_an, "dynamic": bool(desc_an.get("dynamic")),
                "weak": True, "empty": False}
    return {"value": None, "origin": "none", "analysis": None, "dynamic": False, "weak": False,
            "empty": True}


def _collect_child_texts(node: Dict[str, Any], resources: Dict[str, Any]) -> List[str]:
    """Depth-first merge of descendant display texts (not accessibilityText), per docs."""
    out: List[str] = []
    for ch in node.get("children", []):
        comp = ch["component"]
        if comp in TEXT_ARG_COMPONENTS:
            kinds = split_top_level(ch.get("args_raw") or "")
            if kinds:
                an = analyze_expr(kinds[0], resources)
                if an.get("value"):
                    out.append(an["value"])
        out.extend(_collect_child_texts(ch, resources))
    return out


def normalize_node(node: Dict[str, Any], resources: Dict[str, Any], project: Path) -> Dict[str, Any]:
    mods = _mod_map(node)
    comp = node["component"]
    actions = _extract_actions(mods)
    style = _extract_style(mods)
    access: Dict[str, Any] = {"text": None, "description": None, "level": {"value": "auto"},
                              "group": False, "role": None, "checked": None, "selected": None,
                              "virtual_node": False, "text_hint": None}

    def mod_info(name: str) -> Optional[Dict[str, Any]]:
        m = mods.get(name)
        if not m:
            return None
        an = analyze_expr(m["args_raw"], resources)
        return {"raw": m["args_raw"], "analysis": an, "value": an.get("value"),
                "dynamic": an.get("dynamic"), "line": m["line"],
                "modifier_span": {"start": m["start"], "end": m["end"],
                                  "args_start": m["args_start"], "args_end": m["args_end"]}}

    t = mod_info("accessibilityText")
    if t:
        access["text"] = t
        access["text_analysis"] = t["analysis"]
    d = mod_info("accessibilityDescription")
    if d:
        access["description"] = d
        access["description_analysis"] = d["analysis"]
    lv = mod_info("accessibilityLevel")
    if lv:
        raw = (lv["raw"] or "").strip().strip("'\"")
        access["level"] = {"value": raw if raw else "auto", "raw": lv["raw"], "line": lv["line"],
                           "modifier_span": lv["modifier_span"]}
    g = mod_info("accessibilityGroup")
    if g:
        access["group"] = bool(re.search(r"\btrue\b", g["raw"] or "", re.I))
    r = mod_info("accessibilityRole")
    if r:
        raw_role = (r["raw"] or "").strip()
        m2 = re.search(r"([A-Za-z_]+)\s*$", raw_role)
        access["role"] = {"value": (m2.group(1).lower() if m2 else raw_role.strip("'\"").lower()),
                          "raw": r["raw"], "modifier_span": r["modifier_span"], "line": r["line"]}
    c = mod_info("accessibilityChecked")
    if c:
        access["checked"] = c
    s = mod_info("accessibilitySelected")
    if s:
        access["selected"] = s
    if "accessibilityVirtualNode" in mods:
        access["virtual_node"] = True
    th = mod_info("accessibilityTextHint")
    if th:
        access["text_hint"] = th
    for k in ("accessibilityStateDescription",):
        if k in mods:
            access[k] = mod_info(k)

    text_an = None
    kinds = split_top_level(node.get("args_raw") or "") if (node.get("args_raw") or "").strip() else []
    if comp in TEXT_ARG_COMPONENTS and kinds:
        text_an = analyze_expr(kinds[0], resources)
    input_args = _component_text_args(node, resources)
    if comp in INPUT_COMPONENTS and text_an is None:
        text_an = input_args.get("input_text")  # display value, not a label

    group = access["group"]
    children_text = _collect_child_texts(node, resources) if group or comp in CONTAINER_COMPONENTS else []
    # For input controls, the first argument / value is the current input value, NOT a label.
    name_text_an = None if comp in INPUT_COMPONENTS else text_an
    name = _infer_name(node, access, name_text_an, access.get("description_analysis"), group, resources,
                       children_text)
    # Text-less Button with child Text: use child display text as name source
    if name["empty"] and comp in ("Button", "MenuItem", "TabContent"):
        direct = []
        for ch in node.get("children", []):
            if ch["component"] in TEXT_ARG_COMPONENTS and (ch.get("args_raw") or "").strip():
                an = analyze_expr(split_top_level(ch["args_raw"])[0], resources)
                if not an.get("empty") and an.get("value"):
                    direct.append(an["value"])
        if direct:
            name = {"value": " ".join(direct), "origin": "child_text", "analysis": text_an,
                    "dynamic": False, "weak": False, "empty": False}

    click_like = "click" in actions or "longClick" in actions
    activatable = comp in ACTIVATABLE_BY_DEFAULT or click_like
    interactive = bool(activatable)
    declared_role = access["role"]["value"] if access.get("role") else None
    base_role = ROLE_BY_COMPONENT.get(comp, "custom" if comp not in CONTAINER_COMPONENTS else "container")
    role_bearing = comp in ROLE_BEARING_INTERACTIVE
    role_inferred = declared_role or (base_role if role_bearing or not click_like else "button")
    needs_role_decl = bool(click_like and not role_bearing and
                           (declared_role or "").lower() not in ("button", "link", "checkbox", "radio",
                                                                  "switch", "switchbutton", "tab", "menuitem"))
    if comp in ("Image", "SymbolGlyph", "ImageSpan") and click_like and not declared_role:
        role_inferred = "button"
    if comp in ("Text", "Span") and click_like and not declared_role:
        role_inferred = "button"

    toggle_vars = dedupe_preserve(
        v for act in actions.values() if act.get("present")
        for v, info in (act.get("mutations") or {}).items() if info.get("toggle")
    )
    mutations = {}
    for act in actions.values():
        if act.get("present"):
            for v, info in (act.get("mutations") or {}).items():
                mutations[v] = info

    # bindings anywhere in args + modifier args
    all_raw = (node.get("args_raw") or "") + " " + " ".join(m["args_raw"] for m in node.get("modifiers", []))
    bindings = _extract_bindings(all_raw)

    identifiers: Dict[str, str] = {}
    identifier_dynamic = False
    for id_mod in ("id", "key"):
        m = mods.get(id_mod)
        if not m:
            continue
        an = analyze_expr(m["args_raw"], resources)
        val = an.get("value")
        if val is None:
            val = (m["args_raw"] or "").strip().strip("'\"")
            identifier_dynamic = identifier_dynamic or bool(an.get("dynamic"))
        if val:
            identifiers[id_mod] = str(val)
    action_raw = " ".join((a.get("raw") or "") for a in actions.values() if a.get("present"))
    navigation_targets = _extract_navigation_targets(action_raw, node.get("args_raw") or "")

    norm: Dict[str, Any] = {
        "component": comp,
        "language": node["language"],
        "file": node["file"],
        "scope": node.get("scope"),
        "line": node["line"],
        "end_line": node["end_line"],
        "span": {"start": node["start"], "end": node["end"]},
        "args_raw": (node.get("args_raw") or "").strip(),
        "modifiers": [{"name": m["name"], "args_raw": m["args_raw"].strip(), "line": m["line"],
                       "span": {"start": m["start"], "end": m["end"]},
                       "args_span": {"start": m["args_start"], "end": m["args_end"]}}
                      for m in node.get("modifiers", [])],
        "modifier_names": [m["name"] for m in node.get("modifiers", [])],
        "accessibility": access,
        "actions": actions,
        "interactive": interactive,
        "click_like": click_like,
        "activatable": activatable,
        "role_base": base_role,
        "role_declared": bool(role_bearing or declared_role),
        "role_bearing_component": role_bearing,
        "role_inferred": role_inferred,
        "role_explicit": declared_role,
        "needs_role_declaration": needs_role_decl,
        "name": name,
        "text": text_an,
        "hint": input_args.get("hint"),
        "hint_analysis": input_args.get("hint_analysis"),
        "bindings": bindings,
        "mutations": mutations,
        "toggle_vars": toggle_vars,
        "style": style,
        "icon_hint": _annotation_hints(node),
        "identifiers": identifiers,
        "identifier_dynamic": identifier_dynamic,
        "navigation_targets": navigation_targets,
        "is_container": comp in CONTAINER_COMPONENTS,
        "is_custom_drawing": comp in CUSTOM_DRAWING_COMPONENTS,
        "is_native_toggle": comp in NATIVE_TOGGLE_COMPONENTS,
        "is_dynamic_ui": bool(re.search(r"\b(ForEach|LazyForEach|Repeat|if)\b", all_raw)),
        "accessibility_hidden_ancestor": False,
        "in_group_ancestor": False,
        "accessible": True,
        "parent_id": None,
        "child_ids": [],
    }
    return norm


def _apply_ancestor_state(nodes_by_id: Dict[str, Dict[str, Any]]) -> None:
    def visit(nid: str, hidden_anc: bool, group_anc: bool) -> None:
        n = nodes_by_id[nid]
        level = (n["accessibility"].get("level") or {}).get("value", "auto")
        n["accessibility_hidden_ancestor"] = hidden_anc
        n["in_group_ancestor"] = group_anc
        own_hidden = level in ("no", "no-hide-descendants")
        n["accessible"] = not (hidden_anc or own_hidden or group_anc)
        # children inherit no-hide-descendants (level 'no' only hides the node itself)
        child_hidden = hidden_anc or (level == "no-hide-descendants")
        child_group = group_anc or bool(n["accessibility"].get("group"))
        for cid in n["child_ids"]:
            visit(cid, child_hidden, child_group)

    for nid, n in nodes_by_id.items():
        if not n.get("parent_id"):
            visit(nid, False, False)


def build_ir(project_dir: str, out_dir: Optional[str] = None) -> Dict[str, Any]:
    project = Path(project_dir).resolve()
    config = load_config(project)
    resources = load_resources(project)
    nodes_by_id: Dict[str, Dict[str, Any]] = {}
    files_out: List[Dict[str, Any]] = []
    suppressions: Dict[str, List[Dict[str, Any]]] = {}
    counter = [0]

    def add_node(raw: Dict[str, Any], parent_id: Optional[str], file_id: str, ids_out: List[str]) -> str:
        counter[0] += 1
        nid = f"n_{counter[0]:04d}"
        norm = normalize_node(raw, resources, project)
        norm["id"] = nid
        norm["parent_id"] = parent_id
        norm["file_id"] = file_id
        norm["children"] = []
        nodes_by_id[nid] = norm
        ids_out.append(nid)
        for ch in raw.get("children", []):
            cid = add_node(ch, nid, file_id, ids_out)
            norm["child_ids"].append(cid)
            nodes_by_id[cid]["parent_id"] = nid
        return nid

    source_files: List[Tuple[str, str]] = []
    for root, dirs, files in os.walk(project):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in files:
            if fn.endswith(".ets"):
                source_files.append((rel_posix(Path(root) / fn, project), "arkts"))
            elif fn.endswith(".cj"):
                source_files.append((rel_posix(Path(root) / fn, project), "cangjie"))
    source_files.sort()

    for rel, lang in source_files:
        p = project / rel
        try:
            code = read_text(p)
        except OSError:
            continue
        # quick skip: only parse files that can define UI
        if lang == "arkts" and not re.search(r"\b(build|@Builder|@Entry|@Component)\b", code):
            continue
        if lang == "cangjie" and not re.search(r"\b(func\s+build|@Builder|@Component|@Entry)\b", code):
            continue
        parsed = parse_ui_file(code, lang, rel)
        sup = parse_suppressions(code)
        if sup:
            suppressions[rel] = sup
        if not parsed["flat"]:
            continue
        file_id = f"f_{len(files_out) + 1:03d}"
        ids: List[str] = []
        scope_roots = []
        for reg in parsed["regions"]:
            root_ids = []
            for r in reg["roots"]:
                rid = add_node(r, None, file_id, ids)
                root_ids.append(rid)
            scope_roots.append({"scope": reg["scope"], "root_ids": root_ids})
        files_out.append({
            "id": file_id,
            "file": rel,
            "language": lang,
            "scope_roots": scope_roots,
            "node_ids": ids,
            "declared_components": parsed.get("declared_components", []),
            "line_count": parsed.get("line_count"),
            "sha1": sha1(code),
        })

    _apply_ancestor_state(nodes_by_id)

    # Guess page route for each file (drives contracts / report grouping)
    for f in files_out:
        rel = f["file"]
        m = re.search(r"(?:pages|views|page)/([^/]+?)(?:\.ets|\.cj)$", rel)
        f["page_guess"] = m.group(1) if m else Path(rel).stem
        for nid in f["node_ids"]:
            nodes_by_id[nid]["page_guess"] = f["page_guess"]

    ir = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now_iso(),
        "project_root": str(project),
        "resources": {k: v for k, v in resources.items()},
        "files": files_out,
        "nodes": nodes_by_id,
        "suppressions": suppressions,
        "stats": {
            "files": len(files_out),
            "nodes": len(nodes_by_id),
            "interactive_nodes": sum(1 for n in nodes_by_id.values() if n["interactive"]),
            "click_like_nodes": sum(1 for n in nodes_by_id.values() if n["click_like"]),
            "navigation_edges": sum(len(n.get("navigation_targets") or []) for n in nodes_by_id.values()),
            "suppressed_lines": sum(len(v) for v in suppressions.values()),
            "languages": sorted({f["language"] for f in files_out}),
        },
    }
    if out_dir:
        save_json(Path(out_dir) / "static" / "ir.json", ir)
    return ir


def node_brief(n: Dict[str, Any]) -> str:
    name = n.get("name", {}).get("value")
    return f"{n['id']} {n['component']}@{n['file']}:{n['line']}" + (f" '{name}'" if name else "")
