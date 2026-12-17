"""Static accessibility rule engine over the Semantic IR + Semantic Contracts."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from . import SCHEMA_VERSION
from .contracts import contract_index, expected_label, get_facet
from .semantic_ir import (ACTIVATABLE_BY_DEFAULT, CONTAINER_COMPONENTS, CUSTOM_DRAWING_COMPONENTS,
                          IMAGE_COMPONENTS, INPUT_COMPONENTS, NATIVE_TOGGLE_COMPONENTS,
                          ROLE_BEARING_INTERACTIVE, TEXT_ARG_COMPONENTS)
from .util import dedupe_preserve, norm_key, norm_ws, now_iso, truncate

RULES: Dict[str, Dict[str, str]] = {
    "A11Y-NAME-001": {"title": "Clickable control has no accessible name", "severity": "critical", "scope": "static+dynamic",
                      "fix_template": "T-LABEL-01"},
    "A11Y-NAME-002": {"title": "Image is exposed without description or hidden", "severity": "serious", "scope": "static",
                      "fix_template": "T-LABEL-02"},
    "A11Y-NAME-003": {"title": "Input control has no accessible label or placeholder", "severity": "serious", "scope": "static",
                      "fix_template": "T-LABEL-03"},
    "A11Y-NAME-004": {"title": "Input control relies on placeholder only", "severity": "moderate", "scope": "static",
                      "fix_template": "T-LABEL-03"},
    "A11Y-NAME-005": {"title": "Accessible name contains control type or interaction instructions", "severity": "minor", "scope": "static+dynamic",
                      "fix_template": "T-LABEL-04"},
    "A11Y-NAME-006": {"title": "Stateful toggle control keeps a fixed name", "severity": "serious", "scope": "static",
                      "fix_template": "T-LABEL-05"},
    "A11Y-NAME-007": {"title": "Interactive control uses accessibilityDescription as its name", "severity": "moderate",
                      "scope": "static", "fix_template": "T-LABEL-01"},
    "A11Y-NAME-008": {"title": "Hard-coded accessibility text in a multi-locale project", "severity": "minor", "scope": "static",
                      "fix_template": "T-I18N-01"},
    "A11Y-ROLE-001": {"title": "Clickable non-semantic component lacks button/link role", "severity": "serious", "scope": "static+dynamic",
                      "fix_template": "T-ROLE-01"},
    "A11Y-STATE-001": {"title": "Custom checkbox/switch lacks state semantics", "severity": "serious", "scope": "static",
                       "fix_template": "T-STATE-01"},
    "A11Y-STATE-002": {"title": "Disabled state conveyed by opacity only (no enabled(false))", "severity": "moderate",
                       "scope": "static", "fix_template": "T-STATE-02"},
    "A11Y-LEVEL-001": {"title": "Interactive control hidden by accessibilityLevel", "severity": "critical", "scope": "static",
                       "fix_template": "T-LEVEL-01"},
    "A11Y-LEVEL-002": {"title": "no-hide-descendants hides interactive descendants", "severity": "critical", "scope": "static",
                       "fix_template": "T-LEVEL-02"},
    "A11Y-LEVEL-003": {"title": "Visible informational text hidden with accessibilityLevel('no')", "severity": "moderate",
                       "scope": "static", "fix_template": "T-LEVEL-03"},
    "A11Y-GROUP-001": {"title": "Accessibility group has nothing to announce", "severity": "moderate", "scope": "static",
                       "fix_template": "T-GROUP-03"},
    "A11Y-GROUP-002": {"title": "Clickable composite container is not grouped; children get separate focus", "severity": "serious", "scope": "static+dynamic",
                       "fix_template": "T-GROUP-01"},
    "A11Y-GROUP-003": {"title": "Child inside a group explicitly sets accessibilityLevel('yes')", "severity": "moderate",
                       "scope": "static", "fix_template": "T-GROUP-02"},
    "A11Y-GROUP-004": {"title": "Accessibility group contains interactive children", "severity": "critical", "scope": "static",
                       "fix_template": "T-GROUP-04"},
    "A11Y-SIZE-001": {"title": "Clickable target smaller than 48x48vp", "severity": "moderate", "scope": "static+dynamic",
                      "fix_template": "T-SIZE-01"},
    "A11Y-CONTRAST-001": {"title": "Insufficient text/background contrast", "severity": "moderate", "scope": "static",
                          "fix_template": "T-COLOR-01"},
    "A11Y-FONT-001": {"title": "Text font size smaller than 12fp", "severity": "minor", "scope": "static",
                      "fix_template": "T-FONT-01"},
    "A11Y-NAME-009": {"title": "Accessible name does not contain visible text (Label in Name)", "severity": "moderate",
                      "scope": "static+dynamic", "fix_template": "T-LABEL-06"},
    "A11Y-NAME-010": {"title": "Accessibility description duplicates the name", "severity": "minor", "scope": "static",
                      "fix_template": "T-LABEL-07"},
    "A11Y-ROLE-002": {"title": "Clickable control contains nested interactive children", "severity": "serious", "scope": "static",
                      "fix_template": "T-ROLE-02"},
    "A11Y-CUSTOM-001": {"title": "Custom-drawn/embedded component lacks virtual node or readable semantics", "severity": "serious", "scope": "static",
                        "fix_template": "T-CUSTOM-01"},
    "A11Y-PROGRESS-001": {"title": "Progress/loading control lacks accessible state text", "severity": "moderate", "scope": "static",
                          "fix_template": "T-LABEL-08"},
    "A11Y-FONT-002": {"title": "Fixed text height is too small for the font size (large-font clipping risk)", "severity": "moderate",
                      "scope": "static", "fix_template": "T-FONT-02"},
}

ICON_LABELS: Dict[str, str] = {
    "play": "Play", "pause": "Pause", "stop": "Stop", "back": "Back", "close": "Close", "cancel": "Cancel",
    "search": "Search", "settings": "Settings", "setting": "Settings", "more": "More", "share": "Share",
    "favorite": "Favorite", "like": "Like", "add": "Add", "plus": "Add", "delete": "Delete", "remove": "Remove",
    "edit": "Edit", "camera": "Camera", "mic": "Microphone", "microphone": "Microphone", "cart": "Cart",
    "menu": "Menu", "home": "Home", "refresh": "Refresh", "next": "Next", "previous": "Previous",
    "confirm": "Confirm", "ok": "OK", "info": "Info", "warning": "Warning", "bell": "Notifications",
    "notification": "Notifications", "scan": "Scan", "location": "Location", "phone": "Phone", "message": "Messages",
    "send": "Send", "download": "Download", "upload": "Upload", "copy": "Copy", "filter": "Filter",
    "sort": "Sort", "list": "List", "grid": "Grid", "expand": "Expand", "collapse": "Collapse",
    "arrow_left": "Back", "arrow_right": "Next", "left": "Back", "right": "Next",
}

FORBIDDEN_TYPE_RE = re.compile(r"^(按钮|图片|图标|图像|button|image|icon|tab|选项卡|标签页)$", re.I)
INSTRUCTION_RE = re.compile(
    r"(单指双击即可[^，。,.!！]*|单指双击|双击即可[^，。,.!！]*|双击打开|双击查看|轻点两下即可[^，。,.!！]*|"
    r"点击即可[^，。,.!！]*|点击打开|double[\s-]?tap(\s+to\s+\w+)?|tap\s+twice(\s+to\s+\w+)?)", re.I)
TOGGLE_HINT_RE = re.compile(r"(check|select|toggle|switch|enable|agree|expand|open|radio|on$)", re.I)


def _is_hidden_like(value: Optional[str]) -> bool:
    return value in ("no", "no-hide-descendants")


def _own_level(n: Dict[str, Any]) -> str:
    return ((n.get("accessibility") or {}).get("level") or {}).get("value") or "auto"


def _mod(n: Dict[str, Any], name: str) -> Optional[Dict[str, Any]]:
    return next((m for m in n.get("modifiers", []) if m["name"] == name), None)


def _all_descendants(nid: str, nodes: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    stack = list(nodes[nid].get("child_ids", []))
    while stack:
        cid = stack.pop(0)
        c = nodes.get(cid)
        if not c:
            continue
        out.append(c)
        stack.extend(c.get("child_ids", []))
    return out


def _path_components(n: Dict[str, Any], nodes: Dict[str, Dict[str, Any]]) -> str:
    parts = []
    cur: Optional[Dict[str, Any]] = n
    while cur is not None:
        parts.append(cur["component"])
        pid = cur.get("parent_id")
        cur = nodes.get(pid) if pid else None
    return " > ".join(reversed(parts))


def _descendant_display_texts(n: Dict[str, Any], nodes: Dict[str, Dict[str, Any]]) -> List[str]:
    out: List[str] = []
    for d in _all_descendants(n["id"], nodes):
        if not d.get("accessible") and not d.get("accessibility_hidden_ancestor"):
            # nested group still contributes display text per docs (depth-first)?
            pass
        if d["component"] in TEXT_ARG_COMPONENTS:
            t = (d.get("text") or {}).get("value")
            if t:
                out.append(t)
    return out


def _heuristic_label(node: Dict[str, Any], config: Dict[str, Any]) -> Tuple[Optional[str], str, Optional[str]]:
    """Return (label, source, token)."""
    icon = ((node.get("icon_hint") or {}).get("icon_key") or "").lower()
    labels = {str(k).lower(): str(v) for k, v in (config.get("labels") or {}).items()}
    # 1) project-configured exact labels
    if icon:
        if icon in labels:
            return labels[icon], "config.labels(icon)", icon
        tokens = [t for t in re.split(r"[^a-z0-9]+", icon) if t]
        for tok in sorted(tokens, key=len, reverse=True):
            if tok in labels:
                return labels[tok], f"config.labels({tok})", tok
        for tok in sorted(tokens, key=len, reverse=True):
            if tok in ICON_LABELS:
                return ICON_LABELS[tok], f"icon_heuristic({tok})", tok
    # 2) config label by current text
    cur = ((node.get("name") or {}).get("value") or "").strip()
    if cur and cur.lower() in labels:
        return labels[cur.lower()], "config.labels(text)", cur
    return None, "none", None


def _suggest_label(node: Dict[str, Any], contract: Optional[Dict[str, Any]], config: Dict[str, Any],
                   nodes: Dict[str, Dict[str, Any]], profile: Dict[str, Any]) -> Dict[str, Any]:
    exp = expected_label(contract)
    if exp:
        return {"label": exp, "source": f"contract:{contract['id']}", "confidence": "high"}
    # explicit per-node override: config.explicit_labels["file:line"] or ["file:component:name"]
    explicit = config.get("explicit_labels") or {}
    for key in (f"{node['file']}:{node['line']}", f"{node['file']}:{node['component']}:{node.get('name', {}).get('value') or ''}"):
        if key in explicit:
            return {"label": str(explicit[key]), "source": "config.explicit_labels", "confidence": "high"}
    label, src, tok = _heuristic_label(node, config)
    if label:
        conf = "high" if src.startswith("config.labels") else "medium"
        return {"label": label, "source": src, "confidence": conf, "heuristic": True}
    # group merged descendant texts
    if node.get("is_container") or node.get("click_like"):
        texts = [t for t in _descendant_display_texts(node, nodes) if t.strip()]
        if texts:
            return {"label": " ".join(texts), "source": "descendant_text", "confidence": "medium",
                    "heuristic": True}
    return {"label": None, "source": "none", "confidence": "none"}


def _fix(ftype: str, safety: str, summary: str, template: str, **params: Any) -> Dict[str, Any]:
    return {"type": ftype, "safety": safety, "summary": summary, "template": template, "params": params}


def _bad_name_candidates(node: Dict[str, Any]) -> List[Tuple[str, str]]:
    """Return [(where, name_text)] for effective name candidates that contain forbidden content."""
    out = []
    at = (node.get("accessibility") or {}).get("text")
    if at:
        an = at.get("analysis") or {}
        vals = [an.get("value")] if an.get("value") else (an.get("candidates") or [])
        for v in vals:
            if v:
                out.append(("accessibilityText", v))
    else:
        t = (node.get("text") or {}).get("value")
        if t:
            out.append(("display_text", t))
    return out


def _fits_instruction_clean(v: str) -> str:
    cleaned = INSTRUCTION_RE.sub("", v)
    cleaned = re.sub(r"^[\s,，。.!！;；:：、-]+|[\s,，。.!！;；:：、-]+$", "", cleaned)
    return cleaned


def _ancestor_with_bg(n: Dict[str, Any], nodes: Dict[str, Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    cur = n
    while cur is not None:
        col = (cur.get("style") or {}).get("backgroundColor")
        if col and col.get("a", 255) >= 255:
            return col
        pid = cur.get("parent_id")
        cur = nodes.get(pid) if pid else None
    return None


def _rel_lum(c: Dict[str, Any]) -> float:
    def ch(v: int) -> float:
        x = v / 255.0
        return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(c["r"]) + 0.7152 * ch(c["g"]) + 0.0722 * ch(c["b"])


def contrast_ratio(a: Dict[str, Any], b: Dict[str, Any]) -> float:
    la, lb = _rel_lum(a), _rel_lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


class StaticRuleEngine:
    def __init__(self, ir: Dict[str, Any], profile: Dict[str, Any], contracts_model: Dict[str, Any]):
        self.ir = ir
        self.nodes: Dict[str, Dict[str, Any]] = ir.get("nodes", {})
        self.profile = profile
        self.cfg = profile.get("config", {}) or {}
        self.caps = profile.get("capabilities", {}) or {}
        self.contracts = contracts_model
        self.cidx = contract_index(contracts_model)
        self.min_vp = float(self.cfg.get("min_touch_target_vp", 48) or 48)
        self.res = ir.get("resources", {}) or {}
        self.suppressions: Dict[str, List[Dict[str, Any]]] = ir.get("suppressions", {}) or {}
        self.disabled_rules = set(self.cfg.get("disabled_rules") or [])
        self.severity_overrides = self.cfg.get("severity_overrides") or {}
        self._line_cache: Dict[str, List[str]] = {}
        self.findings: List[Dict[str, Any]] = []
        self.contract_hits: Dict[str, Dict[str, List[str]]] = {}
        self.skipped_disabled = 0

    # -- finding helper -----------------------------------------------------
    def add(self, rule: str, node: Dict[str, Any], message: str, evidence: str, fix: Optional[Dict[str, Any]],
            facet: Optional[str] = None, confidence: str = "high", extra: Optional[Dict[str, Any]] = None,
            anchor_node: Optional[Dict[str, Any]] = None) -> None:
        if rule in self.disabled_rules:
            self.skipped_disabled += 1
            return
        meta = RULES[rule]
        c = self.cidx.get(node["id"])
        f = {
            "rule": rule,
            "title": meta["title"],
            "severity": self.severity_overrides.get(rule, meta["severity"]),
            "confidence": confidence,
            "source": "static",
            "file": node["file"],
            "line": node.get("line"),
            "end_line": node.get("end_line"),
            "node_id": node["id"],
            "component": node["component"],
            "page": node.get("page_guess"),
            "language": node.get("language"),
            "scope": node.get("scope"),
            "path": _path_components(node, self.nodes),
            "name": (node.get("name") or {}).get("value"),
            "snippet": self._snippet(node),
            "message": message,
            "evidence": evidence,
            "why": self._why(rule),
            "contract_id": c["id"] if c else None,
            "contract_facet": facet,
            "fix": fix,
        }
        if extra:
            f.update(extra)
        self.findings.append(f)
        if c:
            hit = self.contract_hits.setdefault(c["id"], {}).setdefault(facet or "other", [])
            hit.append(rule)

    def _snippet(self, node: Dict[str, Any], max_lines: int = 8) -> str:
        try:
            p = self.ir.get("_project_path")
            text = open(f"{p}/{node['file']}", "r", encoding="utf-8", errors="replace").read().splitlines() \
                if p else []
            if text:
                lines = text[max(0, node["line"] - 1): min(len(text), node.get("end_line", node["line"]))]
                return "\n".join(lines[:max_lines])
        except OSError:
            pass
        return f"{node['component']}({node.get('args_raw', '')[:80]})"

    @staticmethod
    def _why(rule: str) -> str:
        return {
            "A11Y-NAME-001": "When the screen reader focuses a clickable element it only announces the control type or icon file name; the user cannot tell what it does and cannot act independently.",
            "A11Y-NAME-002": "Images are focused and announced as 'image' by default, with no description of their content and unnecessary noise for purely decorative images.",
            "A11Y-NAME-003": "An input control without an accessible label leaves screen reader users unsure what to type; placeholder cannot replace a persistent label.",
            "A11Y-NAME-004": "A placeholder disappears after typing and is not guaranteed to be announced reliably as a label.",
            "A11Y-NAME-005": "Screen readers automatically append hints such as 'button' or 'double tap to activate' based on control type and gesture settings; repeating them in the name causes redundant announcements.",
            "A11Y-NAME-006": "After state changes such as play/pause or expand/collapse, the name stays the same and screen reader users cannot tell the current state.",
            "A11Y-NAME-007": "Description is meant as supplementary information, not the primary name; in some contexts it does not replace a missing accessibilityText.",
            "A11Y-NAME-008": "When the app supports multiple languages, hard-coded announcement text does not switch with the language; users of other languages cannot understand it.",
            "A11Y-ROLE-001": "The screen reader announces Text/Image/containers as text or images rather than buttons, so users are not told they can double-tap to activate.",
            "A11Y-STATE-001": "A custom-drawn checkbox/switch does not expose its checked state; screen reader users cannot tell whether it is on or off.",
            "A11Y-STATE-002": "Click handling is still present and not disabled; the screen reader still presents the control as clickable, but nothing happens or the result is unexpected.",
            "A11Y-LEVEL-001": "The control is visually clickable but hidden from the accessibility tree; screen reader users cannot discover or operate it at all.",
            "A11Y-LEVEL-002": "no-hide-descendants hides all descendants as well, making interactive child controls unreachable for screen readers.",
            "A11Y-LEVEL-003": "Visible text carrying information is hidden; screen reader users lose information available to sighted users.",
            "A11Y-GROUP-001": "The group has neither accessibility text nor concatenable text; focusing it may announce nothing at all.",
            "A11Y-GROUP-002": "Click is bound on the parent container, but screen reader focus lands on individual child texts; children cannot trigger the click and the information is fragmented.",
            "A11Y-GROUP-003": "With accessibilityGroup(true) on the parent, children should not receive independent focus; an explicit 'yes' causes inconsistent behavior.",
            "A11Y-GROUP-004": "accessibilityGroup(true) prevents child components from receiving independent focus; interactive controls inside the group become inoperable for screen reader users.",
            "A11Y-SIZE-001": "The touch target is too small for users with motor impairments or low vision to tap accurately.",
            "A11Y-CONTRAST-001": "Low-vision users struggle to read text in low light or low-contrast conditions.",
            "A11Y-FONT-001": "Small font sizes hinder low-vision users and large-font adaptation.",
            "A11Y-NAME-009": "Voice control users speak the visible text on screen to operate controls; if the accessible name does not contain the visible text, voice commands naming the visible label cannot match the control (WCAG 2.5.3 Label in Name).",
            "A11Y-NAME-010": "Information already in the name is repeated in the description; the screen reader announces the same content twice, adding auditory burden.",
            "A11Y-ROLE-002": "When both parent and child are clickable, focus and click ownership are ambiguous, leading to double activation, accidental taps or an inoperable child.",
            "A11Y-CUSTOM-001": "Custom-drawn or embedded content such as Canvas/XComponent/Web does not generate child nodes automatically; the screen reader sees only a meaningless container or cannot perceive the inner content and actions at all.",
            "A11Y-PROGRESS-001": "Progress bars/loading indicators may only announce 'progress bar' without a value or loading state, so screen reader users cannot tell whether work is in progress or how far it has got.",
            "A11Y-FONT-002": "A fixed height below the required line height causes clipping or overlap under large system fonts or long text, so low-vision users cannot read the full content.",
        }.get(rule, "Accessibility semantics are incomplete.")

    # -- rules --------------------------------------------------------------
    def run(self) -> List[Dict[str, Any]]:
        ordered = [self.nodes[k] for k in sorted(self.nodes.keys())]
        for n in ordered:
            self.rule_name_001(n)
            self.rule_name_002(n)
            self.rule_name_input(n)
            self.rule_name_005(n)
            self.rule_name_006(n)
            self.rule_name_007(n)
            self.rule_name_008(n)
            self.rule_role_001(n)
            self.rule_state_001(n)
            self.rule_state_002(n)
            self.rule_level_001(n)
            self.rule_level_002(n)
            self.rule_level_003(n)
            self.rule_group_001(n)
            self.rule_group_002(n)
            self.rule_group_003(n)
            self.rule_group_004(n)
            self.rule_size_001(n)
            self.rule_contrast_001(n)
            self.rule_font_001(n)
            self.rule_name_009(n)
            self.rule_name_010(n)
            self.rule_role_002(n)
            self.rule_custom_001(n)
            self.rule_progress_001(n)
            self.rule_font_002(n)
        # LEVEL-002 is emitted from hidden ancestors; dedupe/waive/fingerprint
        self.findings = self._dedupe(self.findings)
        for f in self.findings:
            f["status"] = "open"
            f["first_seen"] = now_iso()
        self._assign_fingerprints()
        self._waive()
        return self.findings

    def rule_level_002(self, n: Dict[str, Any]) -> None:
        if _own_level(n) != "no-hide-descendants":
            return
        desc = _all_descendants(n["id"], self.nodes)
        blocked = [d for d in desc if d.get("click_like") or d["component"] in ACTIVATABLE_BY_DEFAULT]
        if not blocked:
            return
        fix = _fix("set_level", "review",
                   "Do not use no-hide-descendants on containers with interactive children: switch to auto/remove it and set accessibilityLevel('no') only on genuinely decorative children",
                   "T-LEVEL-02", target="self", from_level="no-hide-descendants", to_level="auto")
        self.add("A11Y-LEVEL-002", n,
                 f"Container {n['component']} uses accessibilityLevel('no-hide-descendants'), hiding {len(blocked)} interactive child controls from the accessibility tree as well.",
                 "level=no-hide-descendants; interactive_descendants=" +
                 ", ".join(f"{d['id']}:{d['component']}@{d['line']}" for d in blocked[:6]),
                 fix, facet="focusable")

    @staticmethod
    def _dedupe(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        seen = set()
        out = []
        for f in items:
            key = (f["rule"], f.get("node_id"), f.get("extra_key") or "", f.get("message"))
            if key in seen:
                continue
            seen.add(key)
            out.append(f)
        return out

    def _assign_fingerprints(self) -> None:
        counters: Dict[str, int] = {}
        for f in sorted(self.findings, key=lambda x: (x["file"], x.get("line") or 0, x["rule"])):
            # rule_key intentionally excludes the display name and line numbers so that
            # renaming a control or shifting lines does not look like "resolved + new".
            base = "|".join([
                f["rule"], f.get("file") or "", f.get("component") or "",
                norm_key((f.get("fix") or {}).get("params", {}).get("icon_token") or ""),
                str(f.get("contract_facet") or ""),
            ])
            idx = counters.get(base, 0)
            counters[base] = idx + 1
            f["fingerprint"] = f"{base}#{idx}"
            f["rule_key"] = base

    def _waive(self) -> None:
        waivers = self.cfg.get("waivers") or []
        for f in self.findings:
            for w in waivers:
                if w.get("rule") and w["rule"] != f["rule"]:
                    continue
                if w.get("file") and not str(f.get("file", "")).endswith(str(w["file"])):
                    continue
                if w.get("line") is not None and int(w["line"]) != int(f.get("line") or 0):
                    continue
                if w.get("node_id") and w["node_id"] != f.get("node_id"):
                    continue
                if w.get("name") and norm_key(w["name"]) != norm_key(f.get("name")):
                    continue
                f["status"] = "waived"
                f["waiver"] = {"reason": w.get("reason", ""), "by": w.get("by", "config")}
                break
            if f.get("status") == "waived":
                continue
            # Inline suppressions: // a11y-ignore-next-line RULE: reason
            line = int(f.get("line") or 0)
            for sup in self.suppressions.get(f.get("file", ""), []):
                if sup.get("rule") != "*" and sup.get("rule") != f["rule"]:
                    continue
                sup_line = int(sup.get("line") or 0)
                if sup.get("mode") == "next-line":
                    applies = (line == sup_line + 1)
                else:
                    applies = (line == sup_line or line == sup_line + 1)
                if applies:
                    f["status"] = "waived"
                    f["waiver"] = {"reason": sup.get("reason", "inline suppression"), "by": "inline",
                                   "line": sup_line}
                    break

    # ---- naming ----
    def rule_name_001(self, n: Dict[str, Any]) -> None:
        if not n.get("click_like") or not n.get("accessible"):
            return
        if n["component"] in INPUT_COMPONENTS:
            return  # handled by NAME-003/004
        name = n.get("name") or {}
        if not name.get("empty") and not name.get("weak"):
            return
        if name.get("weak"):
            return  # NAME-007
        contract = self.cidx.get(n["id"])
        sug = _suggest_label(n, contract, self.cfg, self.nodes, self.profile)
        if sug["label"]:
            safe = "safe" if sug["confidence"] == "high" and n["component"] not in IMAGE_COMPONENTS else "review"
            fix = _fix("add_label", safe,
                       f"Add accessibilityText('{sug['label']}') (source: {sug['source']})",
                       "T-LABEL-01", label=sug["label"], label_source=sug["source"],
                       icon_token=sug.get("heuristic") and _heuristic_label(n, self.cfg)[2] or None)
        else:
            fix = _fix("add_label", "manual",
                       "Confirm the business label before adding accessibilityText; do not invent product copy",
                       "T-LABEL-01", label=None, label_source="none",
                       todo="Enter the business label for this control (no control-type words like 'button' or interaction hints like 'double tap')")
        self.add(
            "A11Y-NAME-001", n,
            f"Clickable {n['component']} has no accessible name (accessibilityText and text are both empty); the screen reader only announces the control type.",
            f"component={n['component']}; click={n['actions'].get('click', {}).get('raw', '')[:80]!r}; "
            f"level={_own_level(n)}; name=∅; icon_hint={(n.get('icon_hint') or {}).get('icon_key')}",
            fix, facet="name")

    def rule_name_002(self, n: Dict[str, Any]) -> None:
        if n["component"] not in IMAGE_COMPONENTS or n.get("click_like") or not n.get("accessible"):
            return
        acc = n.get("accessibility") or {}
        if acc.get("text"):
            return
        if acc.get("virtual_node"):
            return
        icon_key = (n.get("icon_hint") or {}).get("icon_key")
        sug = _suggest_label(n, self.cidx.get(n["id"]), self.cfg, self.nodes, self.profile)
        fix = _fix("label_or_hide", "review",
                   "Choose one: add accessibilityText if the image conveys information; set accessibilityLevel('no') if it is purely decorative",
                   "T-LABEL-02", label=sug.get("label"), label_source=sug.get("source"),
                   hide_mod="accessibilityLevel", hide_value="no")
        self.add(
            "A11Y-NAME-002", n,
            f"Image {icon_key or n['component']} has neither accessibilityText nor is it hidden from the screen reader.",
            f"component={n['component']}; args={truncate(n.get('args_raw'), 100)!r}; "
            f"accessibilityText=∅; level={_own_level(n)}; icon_hint={icon_key}",
            fix, facet="name",
            extra={"icon_token": icon_key})

    def rule_name_input(self, n: Dict[str, Any]) -> None:
        if n["component"] not in INPUT_COMPONENTS or not n.get("accessible"):
            return
        acc = n.get("accessibility") or {}
        has_at = bool(acc.get("text")) and not ((acc.get("text") or {}).get("analysis") or {}).get("empty")
        has_hint_attr = bool(acc.get("text_hint"))
        placeholder = n.get("hint") or ""
        if has_at or has_hint_attr:
            return
        contract = self.cidx.get(n["id"])
        sug = _suggest_label(n, contract, self.cfg, self.nodes, self.profile)
        label = sug.get("label")
        if not label and placeholder:
            label, sug = placeholder, {"source": "placeholder", "confidence": "medium"}
        if label:
            fix = _fix("add_label", "safe" if placeholder and sug.get("confidence") == "high" else "review",
                       f"Add accessibilityText('{label}')" + (" (derived from placeholder; confirm it is a real label)" if placeholder else ""),
                       "T-LABEL-03", label=label, label_source=sug.get("source"),
                       keep_placeholder=True)
        else:
            fix = _fix("add_label", "manual", "Confirm the input label with the business and add accessibilityText; keep/add a placeholder",
                       "T-LABEL-03", label=None, label_source="none",
                       todo="Enter the input's business label, e.g. 'Phone number' or 'Search keywords'")
        if placeholder:
            self.add("A11Y-NAME-004", n,
                     f"Input control {n['component']} relies only on placeholder \"{placeholder}\" for a hint and has no persistent accessible label.",
                     f"placeholder={placeholder!r}; accessibilityText=∅; accessibilityTextHint=∅",
                     fix, facet="name")
        else:
            self.add("A11Y-NAME-003", n,
                     f"Input control {n['component']} has no accessibilityText, accessibilityTextHint or placeholder.",
                     "accessibilityText=∅; accessibilityTextHint=∅; placeholder=∅",
                     fix, facet="name")

    def rule_name_005(self, n: Dict[str, Any]) -> None:
        if n["component"] in INPUT_COMPONENTS or not n.get("accessible"):
            return
        cands = _bad_name_candidates(n)
        for where, val in cands:
            instr = INSTRUCTION_RE.search(val)
            if instr:
                cleaned = _fits_instruction_clean(val)
                if where == "accessibilityText" and cleaned:
                    fix = _fix("replace_label_literal", "safe",
                               f"Remove the interaction hint that screen readers append automatically; change the name to \"{cleaned}\"",
                               "T-LABEL-04", old=val, new=cleaned, where="accessibilityText")
                else:
                    fix = _fix("clean_name_manual", "review",
                               "The name contains interaction instructions; if it comes from visible text, do not change the visible copy—add an accessibilityText without the instructions instead",
                               "T-LABEL-04", old=val, new=cleaned or None, where=where)
                self.add("A11Y-NAME-005", n,
                         f"Accessible name \"{val}\" contains interaction instructions \"{instr.group(0)}\"; screen readers append similar hints automatically, causing redundancy.",
                         f"where={where}; name={val!r}; matched={instr.group(0)!r}", fix)
                return
            if FORBIDDEN_TYPE_RE.match(val.strip()):
                fix = _fix("clean_name_manual", "manual",
                           f"Name \"{val}\" is only a control type; confirm the actual meaning with the business and replace it with a specific label",
                           "T-LABEL-04", old=val, new=None, where=where)
                self.add("A11Y-NAME-005", n,
                         f"Accessible name \"{val}\" is only a control type, so the screen reader announces something redundant like 'button, button'.",
                         f"where={where}; name={val!r}", fix)
                return

    def rule_name_006(self, n: Dict[str, Any]) -> None:
        comp = n["component"]
        native_toggle = comp in ("Toggle", "Checkbox", "Radio", "CheckboxGroup")
        toggle_vars = n.get("toggle_vars") or []
        if not toggle_vars or native_toggle:
            return
        if not n.get("accessible"):
            return
        acc = n.get("accessibility") or {}
        at = acc.get("text")
        if at:
            an = at.get("analysis") or {}
            if an.get("dynamic"):
                return
            current = an.get("value")
        else:
            t = (n.get("text") or {})
            if not t or t.get("dynamic"):
                return
            current = t.get("value")
        if not current:
            return
        var = toggle_vars[0]
        pairs = (self.cfg.get("label_pairs") or {}).get(var) or {}
        true_label = pairs.get("true") or pairs.get("true_label") or pairs.get("on")
        false_label = pairs.get("false") or pairs.get("false_label") or pairs.get("off")
        fix_params: Dict[str, Any] = {"var": var, "current_label": current,
                                      "true_label": true_label, "false_label": false_label,
                                      "has_accessibility_text": bool(at)}
        if true_label and false_label:
            fix = _fix("dynamic_label", "safe" if at else "review",
                       f"Name changes dynamically with {var}: true → \"{true_label}\", false → \"{false_label}\"",
                       "T-LABEL-05", **fix_params)
        else:
            # Try heuristic pair from icon (e.g. play/pause)
            icon = ((n.get("icon_hint") or {}).get("icon_key") or "").lower()
            if "play" in icon or "pause" in icon:
                true_label, false_label = "Pause", "Play"
                fix_params.update({"true_label": true_label, "false_label": false_label})
                fix = _fix("dynamic_label", "review",
                           f"Play/pause-like icon detected; generated dynamic name (true → \"{true_label}\", false → \"{false_label}\"). Confirm boolean polarity.",
                           "T-LABEL-05", **fix_params)
            else:
                fix = _fix("dynamic_label", "manual",
                           f"The control toggles {var} but its name is fixed as \"{current}\". Provide business labels for both states of {var} in config.label_pairs",
                           "T-LABEL-05", **fix_params,
                           todo=f"label_pairs.{var} = {{'true': '<state-on label>', 'false': '<state-off label>'}}")
        self.add("A11Y-NAME-006", n,
                 f"The control toggles state variable {var} on tap, but its accessible name is fixed as \"{current}\"; the announcement does not update after the state changes.",
                 f"toggle_var={var}; name={current!r}; name_origin={(n.get('name') or {}).get('origin')}; "
                 f"dynamic={bool(at and (at.get('analysis') or {}).get('dynamic'))}",
                 fix, facet="name_dynamic", extra={"state_var": var})

    def rule_name_007(self, n: Dict[str, Any]) -> None:
        if not n.get("click_like") or not n.get("accessible"):
            return
        name = n.get("name") or {}
        if name.get("origin") != "description":
            return
        val = name.get("value")
        if not val:
            return
        fix = _fix("add_label", "review" if self.cfg.get("explicit_labels") else "review",
                   f"Promote the accessibilityDescription content to accessibilityText('{val}') and keep description as supplementary info",
                   "T-LABEL-01", label=val, label_source="description", icon_token=None)
        self.add("A11Y-NAME-007", n,
                 f"Clickable control only sets accessibilityDescription (\"{val}\") and has no primary name.",
                 "accessibilityText=∅; accessibilityDescription present and used as a weak name",
                 fix, facet="name")

    def rule_name_008(self, n: Dict[str, Any]) -> None:
        if not self.res.get("has_multiple_locales"):
            return
        at = (n.get("accessibility") or {}).get("text")
        if not at:
            return
        an = at.get("analysis") or {}
        if an.get("kind") != "literal" or not (an.get("value") or "").strip():
            return
        # Only Chinese/CJK literals are clearly user-facing copy worth localizing.
        if not re.search(r"[一-鿿]", an["value"]):
            return
        res_type = "app.string" if n["language"] == "arkts" else "@r(app.string.<key>)"
        fix = _fix("i18n_resource", "review",
                   f"Move the hard-coded announcement text \"{an['value']}\" to a string resource ({res_type}) and add translations for every locale",
                   "T-I18N-01", value=an["value"], language=n["language"],
                   resource_example="$r('app.string.xxx')" if n["language"] == "arkts" else "@r(app.string.xxx)")
        self.add("A11Y-NAME-008", n,
                 f"The project has multiple locale resource directories, but accessibilityText is hard-coded as \"{an['value']}\".",
                 f"locales={self.res.get('locales')}; accessibilityText={an['value']!r}",
                 fix, facet="name", confidence="medium")

    # ---- role / state ----
    def rule_role_001(self, n: Dict[str, Any]) -> None:
        if not n.get("click_like") or not n.get("accessible"):
            return
        if not n.get("needs_role_declaration"):
            return
        role_supported = self.caps.get("arkts_accessibilityRole")
        strategy = "accessibility_role" if (n["language"] == "arkts" and role_supported is True) else "wrap_semantic_button"
        navigates = bool(n.get("navigation_targets"))
        summary = ("Declare accessibilityRole(Button) on the control and keep an accessible name" if strategy == "accessibility_role"
                   else "Wrap the current content in a semantic Button (keep visuals and onClick); do not leave click handling on Row/Image/Text")
        if navigates:
            summary += f"; this click handler navigates to another page ({' → '.join(n.get('navigation_targets') or [])}); if the semantics are a link, consider Link or a control with the LINK role"
        fix = _fix("add_role", "review", summary, "T-ROLE-01", strategy=strategy,
                   component=n["component"], language=n["language"],
                   role_supported=role_supported, role_value=n.get("role_explicit"),
                   navigates=navigates, navigation_targets=n.get("navigation_targets") or [],
                   needs_label=(not (n.get("name") or {}).get("value")))
        self.add("A11Y-ROLE-001", n,
                 f"{n['component']} has a click handler but is not a semantic control such as Button, so the screen reader does not announce it as a 'button'.",
                 f"component={n['component']}; click={truncate((n['actions'].get('click') or {}).get('raw'), 80)!r}; "
                 f"accessibilityRole={n.get('role_explicit')}; inferred_role={n.get('role_inferred')}; "
                 f"strategy={strategy}; navigation_targets={n.get('navigation_targets') or []}",
                 fix, facet="role", extra={"strategy": strategy})

    def rule_state_001(self, n: Dict[str, Any]) -> None:
        comp = n["component"]
        if comp in ("Toggle", "Checkbox", "Radio", "CheckboxGroup"):
            return
        tv = n.get("toggle_vars") or []
        if not tv:
            return
        icon = ((n.get("icon_hint") or {}).get("icon_key") or "").lower()
        text = " ".join(filter(None, [n.get("name", {}).get("value") or "", (n.get("text") or {}).get("value") or ""]))
        if not (any(TOGGLE_HINT_RE.search(v) for v in tv) or re.search(r"(check|switch|toggle|radio)", icon)
                or re.search(r"(勾选|选中|开关|是否|check|select|switch|toggle|enable)", text, re.I)):
            return
        if not n.get("accessible"):
            return
        has_state_attr = bool((n.get("accessibility") or {}).get("checked") or
                              (n.get("accessibility") or {}).get("selected"))
        if has_state_attr:
            return
        fix = _fix("semantic_toggle", "review",
                   f"Use Toggle/Checkbox/Radio to carry state; if custom drawing is mandatory, expose the checked state and a dynamic name (variable {tv[0]})",
                   "T-STATE-01", var=tv[0], component=comp,
                   checked_attr_supported=self.caps.get("arkts_accessibilityChecked"))
        self.add("A11Y-STATE-001", n,
                 f"Custom control toggles {tv[0]} but does not expose state through a standard control or accessibility state attribute.",
                 f"component={comp}; toggle_vars={tv}; accessibilityChecked/Selected=∅; icon={icon}",
                 fix, facet="state")

    def rule_state_002(self, n: Dict[str, Any]) -> None:
        if not n.get("click_like") or not n.get("accessible"):
            return
        st = n.get("style") or {}
        op = st.get("opacity")
        if op is None or op >= 1.0 or "enabled" in st:
            return
        fix = _fix("add_enabled", "review",
                   "Set enabled(false) when the disabled condition holds (ArkTS/Cangjie: .enabled(!disabled)); do not rely on opacity alone",
                   "T-STATE-02", opacity=op)
        self.add("A11Y-STATE-002", n,
                 f"Control dims itself with opacity({op:g}) but still has a click handler and no enabled(false).",
                 f"opacity={op}; enabled modifier=∅; click={truncate((n['actions'].get('click') or {}).get('raw'), 60)!r}",
                 fix, facet="focusable", confidence="medium")

    # ---- level ----
    def rule_level_001(self, n: Dict[str, Any]) -> None:
        if not n.get("click_like"):
            return
        lvl = _own_level(n)
        if lvl not in ("no", "no-hide-descendants"):
            return
        if n.get("accessibility_hidden_ancestor"):
            return  # LEVEL-002 handles ancestor
        if lvl == "no-hide-descendants":
            fix = _fix("set_level", "review",
                       "Change to accessibilityLevel('yes') or remove it, and handle each decorative child individually (avoid no-hide-descendants)",
                       "T-LEVEL-01", target="self", from_level=lvl, to_level="yes",
                       new_raw_only=True)
        else:
            fix = _fix("set_level", "safe",
                       "Change accessibilityLevel('no') to 'yes' so the clickable control is discoverable by screen readers",
                       "T-LEVEL-01", target="self", from_level=lvl, to_level="yes")
        self.add("A11Y-LEVEL-001", n,
                 f"Clickable {n['component']} sets accessibilityLevel({lvl!r}), so screen readers cannot discover or operate it.",
                 f"level={lvl}; click={truncate((n['actions'].get('click') or {}).get('raw'), 80)!r}; "
                 f"role_inferred={n.get('role_inferred')}",
                 fix, facet="focusable")

    def rule_level_003(self, n: Dict[str, Any]) -> None:
        if n["component"] not in ("Text", "Span", "Marquee", "TextClock", "TextTimer", "Link"):
            return
        if n.get("click_like") or n.get("accessibility_hidden_ancestor") or n.get("in_group_ancestor"):
            return
        if _own_level(n) != "no":
            return
        txt = (n.get("text") or {}).get("value") or ""
        if len(txt.strip()) <= 1 or not re.search(r"[\w一-鿿]", txt):
            return
        if not ((n.get("style") or {}).get("visibility") != "none"):
            return
        fix = _fix("remove_level", "review",
                   "If this text carries information, remove accessibilityLevel('no'); if it is decorative/duplicate, add a waiver explaining why",
                   "T-LEVEL-03", from_level="no")
        self.add("A11Y-LEVEL-003", n,
                 f"Visible text \"{truncate(txt, 30)}\" is removed from the accessibility tree by accessibilityLevel('no').",
                 f"text={txt!r}; level=no; group_ancestor=False; click=False",
                 fix, confidence="medium")

    # ---- grouping ----
    def rule_group_001(self, n: Dict[str, Any]) -> None:
        acc = n.get("accessibility") or {}
        if not acc.get("group") or not n.get("accessible"):
            return
        if not (n.get("name") or {}).get("empty"):
            return
        fix = _fix("add_label", "manual",
                   "Add accessibilityText (the final announcement) to the group container, or remove accessibilityGroup(true)",
                   "T-GROUP-03", label=None, label_source="none",
                   todo="Enter the single merged phrase for the group, or confirm the group is unnecessary")
        self.add("A11Y-GROUP-001", n,
                 f"Container {n['component']} sets accessibilityGroup(true), but has no own text/accessibility text and no concatenable display text in its children.",
                 "accessibilityGroup=true; accessibilityText=∅; own_text=∅; merged_child_text=∅; name=∅",
                 fix, facet="name")

    def rule_group_002(self, n: Dict[str, Any]) -> None:
        if not (n.get("click_like") and n.get("accessible") and n.get("is_container")):
            return
        if (n.get("accessibility") or {}).get("group"):
            return
        desc = _all_descendants(n["id"], self.nodes)
        focusable_children = []
        for d in desc:
            if not d.get("accessible"):
                continue
            has_text = bool((d.get("text") or {}).get("value")) or d["component"] in ("Image", "SymbolGlyph")
            if has_text or d.get("click_like"):
                focusable_children.append(d)
        if not focusable_children:
            return
        child_texts = [t for t in _descendant_display_texts(n, self.nodes) if t.strip()]
        contract = self.cidx.get(n["id"])
        label = expected_label(contract) or (" ".join(child_texts) if child_texts else None)
        if not label:
            sug = _suggest_label(n, contract, self.cfg, self.nodes, self.profile)
            label = sug.get("label")
        if label:
            fix = _fix("group_and_label", "review",
                       f"Add accessibilityGroup(true) + accessibilityText('{label}') to the container so the whole card is a single focus stop",
                       "T-GROUP-01", label=label, label_source="descendant_text" if not expected_label(contract) else "contract",
                       group_mod="accessibilityGroup", group_value=True)
        else:
            fix = _fix("group_and_label", "manual",
                       "Add accessibilityGroup(true) and confirm the merged announcement; children will no longer be focused individually",
                       "T-GROUP-01", label=None, label_source="none",
                       todo="Provide the merged announcement text for this card")
        self.add("A11Y-GROUP-002", n,
                 f"Clickable container {n['component']} does not set accessibilityGroup(true) but has {len(focusable_children)} independently focusable children; screen reader focus lands on the children instead of the clickable container.",
                 "click=yes; accessibilityGroup=false; accessible_focusable_children=" +
                 ", ".join(f"{d['id']}:{d['component']}" for d in focusable_children[:6]),
                 fix, facet="focus_structure")

    def rule_group_003(self, n: Dict[str, Any]) -> None:
        if not n.get("in_group_ancestor"):
            return
        if _own_level(n) != "yes":
            return
        fix = _fix("set_level", "review",
                   "The parent sets accessibilityGroup(true); change the child's accessibilityLevel('yes') to 'auto' (or explicit 'no') to avoid a grouping conflict",
                   "T-GROUP-02", target="self", from_level="yes", to_level="auto")
        self.add("A11Y-GROUP-003", n,
                 f"Child {n['component']} sits inside an accessibilityGroup(true) container yet explicitly sets accessibilityLevel('yes').",
                 "in_group_ancestor=True; level=yes", fix, facet="focus_structure", confidence="medium")

    def rule_group_004(self, n: Dict[str, Any]) -> None:
        acc = n.get("accessibility") or {}
        if not acc.get("group") or not n.get("accessible"):
            return
        desc = _all_descendants(n["id"], self.nodes)
        blocked = [d for d in desc if d.get("click_like") or d["component"] in ACTIVATABLE_BY_DEFAULT]
        if not blocked:
            return
        lvl = _own_level(n)
        fix = _fix("ungroup_for_interactive", "review",
                   "Grouping swallows independent focus: move interactive controls out of the group, or lift the interaction to the group container and give it a proper role/name",
                   "T-GROUP-04", interactive_children=[d["id"] for d in blocked[:8]])
        self.add("A11Y-GROUP-004", n,
                 f"Container {n['component']} sets accessibilityGroup(true) but contains {len(blocked)} interactive child controls; once grouped they cannot be focused or activated individually by screen readers.",
                 "accessibilityGroup=true; interactive_descendants=" +
                 ", ".join(f"{d['id']}:{d['component']}@{d['line']}" for d in blocked[:6]),
                 fix, facet="focus_structure")

    # ---- size ----
    def rule_size_001(self, n: Dict[str, Any]) -> None:
        if not n.get("click_like") or not n.get("accessible"):
            return
        st = n.get("style") or {}
        if st.get("has_response_region"):
            return
        pad = st.get("padding") or {"h": 0.0, "v": 0.0}
        minv = self.min_vp
        dims = {}
        for key, pad_key in (("width", "h"), ("height", "v")):
            info = st.get(key) or {}
            val = info.get("value")
            unit = info.get("unit")
            if val is None or info.get("percent") or unit not in ("vp", None):
                continue
            min_info = st.get("min" + key.capitalize()) or {}
            if (min_info.get("value") or 0) >= minv:
                continue
            # padding compensation (best effort; box-sizing varies by layout)
            effective = val + 2 * float(pad.get(pad_key, 0.0) or 0.0)
            if effective + 1e-6 < minv:
                dims[key] = val
        if not dims:
            return
        detail = ", ".join(f"{k}={v:g}vp" for k, v in dims.items())
        fix = _fix("expand_touch_target", "review",
                   f"Expand the touch target to at least {minv:g}x{minv:g}vp: increase width/height, add padding, or extend the hit area with responseRegion (do not shrink the icon itself)",
                   "T-SIZE-01", min_vp=minv, dims=dims,
                   suggested_mod=f"constraintSize(minWidth: {minv:g}, minHeight: {minv:g})")
        self.add("A11Y-SIZE-001", n,
                 f"Clickable control has explicitly small dimensions ({detail}, and still below {minv:g}vp after padding compensation).",
                 f"{detail}; padding(h={pad.get('h')}, v={pad.get('v')}); responseRegion=∅; size_source=explicit literals",
                 fix, facet="touch_target")

    # ---- contrast / font ----
    def rule_contrast_001(self, n: Dict[str, Any]) -> None:
        comp = n["component"]
        if comp not in ("Text", "Span", "Button", "Link", "TextInput", "TextArea"):
            return
        txt = (n.get("text") or {}).get("value")
        if comp in ("Text", "Span", "Link") and not txt:
            return
        st = n.get("style") or {}
        fg = st.get("fontColor")
        if not fg or fg.get("a", 255) < 255:
            return
        bg = st.get("backgroundColor") if (st.get("backgroundColor") or {}).get("a", 255) >= 255 else None
        if not bg:
            cur = n.get("parent_id")
            while cur and not bg:
                p = self.nodes.get(cur)
                if not p:
                    break
                c = (p.get("style") or {}).get("backgroundColor")
                if c and c.get("a", 255) >= 255:
                    bg = c
                    break
                cur = p.get("parent_id")
        if not bg:
            return
        fs = (st.get("fontSize") or {}).get("value")
        large = fs is not None and fs >= 18
        threshold = 3.0 if large else 4.5
        ratio = contrast_ratio(fg, bg)
        if ratio + 0.01 >= threshold:
            return
        black = {"r": 0, "g": 0, "b": 0, "a": 255, "hex": "#000000"}
        white = {"r": 255, "g": 255, "b": 255, "a": 255, "hex": "#FFFFFF"}
        suggestion = white if contrast_ratio(white, bg) >= contrast_ratio(black, bg) else black
        fix = _fix("replace_color", "review",
                   f"Adjust fontColor {fg['hex']} to {suggestion['hex']} (contrast {contrast_ratio(fg, bg):.2f}:1 → {contrast_ratio(suggestion, bg):.2f}:1, threshold {threshold:g}:1)",
                   "T-COLOR-01", old_hex=fg["hex"], new_hex=suggestion["hex"], threshold=threshold,
                   ratio=round(ratio, 2), bg_hex=bg["hex"])
        self.add("A11Y-CONTRAST-001", n,
                 f"Text color {fg['hex']} on background {bg['hex']} has a contrast ratio of {ratio:.2f}:1, below {threshold:g}:1.",
                 f"fg={fg['hex']}; bg={bg['hex']}({'self' if (st.get('backgroundColor') or {}).get('hex') == bg['hex'] else 'ancestor'}); "
                 f"fontSize={fs if fs is not None else 'unknown'}; threshold={threshold}:1",
                 fix, confidence="high" if fs is not None else "medium")

    def rule_font_001(self, n: Dict[str, Any]) -> None:
        if n["component"] not in ("Text", "Span", "Button", "Link", "TextInput"):
            return
        if not n.get("accessible"):
            return
        fs = ((n.get("style") or {}).get("fontSize") or {}).get("value")
        if fs is None or fs >= 12:
            return
        if n["component"] in ("Text", "Span", "Link") and not (n.get("text") or {}).get("value"):
            return
        fix = _fix("set_font_size", "review",
                   f"Increase font size from {fs:g}fp to at least 12fp (14fp recommended for body text); verify no clipping and large-font support",
                   "T-FONT-01", old=fs, new=max(12.0, 14.0) if fs < 14 else 12.0)
        self.add("A11Y-FONT-001", n, f"Text font size is {fs:g}fp, below 12fp.",
                 f"fontSize={fs:g}fp; component={n['component']}", fix, confidence="medium")

    # ---- extensions: label-in-name / redundant description / nested controls / custom drawing ----
    @staticmethod
    def _norm_match_text(s: Optional[str]) -> str:
        return re.sub(r"[^0-9a-z一-鿿]+", "", (s or "").lower())

    def rule_name_009(self, n: Dict[str, Any]) -> None:
        if n["component"] in INPUT_COMPONENTS or not n.get("accessible"):
            return
        acc = n.get("accessibility") or {}
        at = acc.get("text")
        if not at:
            return
        an = at.get("analysis") or {}
        if an.get("dynamic") or an.get("kind") not in ("literal", "resource") or not an.get("value"):
            return
        acc_val = str(an["value"])
        acc_norm = self._norm_match_text(acc_val)
        if not acc_norm:
            return
        visible_parts: List[str] = []
        t = n.get("text") or {}
        if t.get("value") and not t.get("dynamic"):
            visible_parts.append(str(t["value"]))
        if not visible_parts:
            visible_parts = [x for x in _descendant_display_texts(n, self.nodes) if x.strip()]
        if not visible_parts:
            return
        visible = " ".join(visible_parts).strip()
        vis_norm = self._norm_match_text(visible)
        if not vis_norm or vis_norm in acc_norm:
            return
        fix = _fix("replace_label_literal", "review",
                   f"Make the accessible name include the visible text \"{visible}\" (use \"{visible}\" directly, or a fuller phrase that contains it)",
                   "T-LABEL-06", old=acc_val, new=visible, where="accessibilityText")
        self.add("A11Y-NAME-009", n,
                 f"Accessible name \"{acc_val}\" does not contain the visible text \"{visible}\"; voice control commands naming the visible label cannot match this control.",
                 f"visible_text={visible!r}; accessibilityText={acc_val!r}; visible_norm={vis_norm!r}; acc_norm={acc_norm!r}",
                 fix, facet="name")

    def rule_name_010(self, n: Dict[str, Any]) -> None:
        if not n.get("accessible"):
            return
        acc = n.get("accessibility") or {}
        desc = acc.get("description")
        if not desc:
            return
        dan = desc.get("analysis") or {}
        if dan.get("dynamic") or dan.get("kind") not in ("literal", "resource") or not dan.get("value"):
            return
        name = n.get("name") or {}
        if name.get("origin") == "description" or name.get("empty") or name.get("dynamic"):
            return
        name_val = str(name.get("value") or "")
        desc_val = str(dan["value"])
        if not name_val or self._norm_match_text(name_val) != self._norm_match_text(desc_val):
            return
        fix = _fix("remove_description", "safe",
                   f"Description \"{desc_val}\" is identical to the name; remove the duplicate accessibilityDescription to avoid double announcements",
                   "T-LABEL-07", value=desc_val)
        self.add("A11Y-NAME-010", n,
                 f"accessibilityDescription duplicates the name (both are \"{name_val}\"); the screen reader announces it twice on focus.",
                 f"name={name_val!r}; description={desc_val!r}", fix)

    def rule_role_002(self, n: Dict[str, Any]) -> None:
        if not (n.get("click_like") and n.get("accessible")):
            return
        desc = _all_descendants(n["id"], self.nodes)
        nested = [d for d in desc if d.get("accessible") and
                  (d.get("click_like") or d["component"] in ACTIVATABLE_BY_DEFAULT)]
        if not nested:
            return
        fix = _fix("avoid_nested_interactive", "review",
                   "Avoid clickable parent and child at once: move the child control out of the clickable parent, or move click handling to the outer container and express the child interaction visually/by state",
                   "T-ROLE-02", interactive_children=[d["id"] for d in nested[:8]])
        self.add("A11Y-ROLE-002", n,
                 f"Clickable {n['component']} contains {len(nested)} nested interactive child controls; focus and click ownership conflict, causing accidental taps or an inoperable child.",
                 "parent_click=" + truncate((n["actions"].get("click") or {}).get("raw"), 60) +
                 "; nested=" + ", ".join(f"{d['id']}:{d['component']}@{d['line']}" for d in nested[:6]),
                 fix, facet="focus_structure")

    def rule_custom_001(self, n: Dict[str, Any]) -> None:
        if not n.get("accessible") or not n.get("is_custom_drawing"):
            return
        acc = n.get("accessibility") or {}
        if acc.get("virtual_node") or acc.get("text") or acc.get("description"):
            return
        if not (n.get("name") or {}).get("empty"):
            return
        contract = self.cidx.get(n["id"])
        sug = _suggest_label(n, contract, self.cfg, self.nodes, self.profile)
        caps = self.profile.get("capabilities") or {}
        vn_supported = bool(caps.get("arkts_accessibilityVirtualNode") if n.get("language") == "arkts"
                            else caps.get("cangjie_a11y_attrs"))
        fix = _fix("add_virtual_node", "review",
                   "Provide accessibilityVirtualNode for the custom-drawn/embedded component to expose inner semantic nodes, or at least add accessibilityText / accessibilityDescription describing its content and actions"
                   + (f" (suggested label: {sug['label']}, source {sug['source']})" if sug.get("label") else " (business must provide the description)"),
                   "T-CUSTOM-01", component=n["component"], language=n.get("language"),
                   virtual_node_supported=vn_supported, label=sug.get("label"), label_source=sug.get("source"),
                   interactive=bool(n.get("interactive")))
        self.add("A11Y-CUSTOM-001", n,
                 f"Custom-drawn/embedded component {n['component']} has no accessibilityVirtualNode and no readable name/description; screen readers cannot perceive its content or actions.",
                 f"component={n['component']}; click_like={n.get('click_like')}; virtual_node=False; accessibilityText=∅; description=∅; "
                 f"virtual_node_supported={vn_supported}",
                 fix, facet="name")

    def rule_progress_001(self, n: Dict[str, Any]) -> None:
        comp = n["component"]
        if comp not in ("Progress", "LoadingProgress", "Gauge") or not n.get("accessible"):
            return
        acc = n.get("accessibility") or {}
        if acc.get("text") or acc.get("description") or not (n.get("name") or {}).get("empty"):
            return
        contract = self.cidx.get(n["id"])
        sug = _suggest_label(n, contract, self.cfg, self.nodes, self.profile)
        label, src = sug.get("label"), sug.get("source")
        if not label and comp == "LoadingProgress":
            label, src = "Loading", "component_default"
        if label:
            fix = _fix("add_label", "review",
                       f"Add accessible state text to {comp}; suggested accessibilityText('{label}') (source {src}). Bind dynamic text if a progress value exists",
                       "T-LABEL-08", label=label, label_source=src)
        else:
            fix = _fix("add_label", "manual",
                       "Provide accessible state for the progress control, e.g. dynamic text '60% loaded' or 'Loading'; a static 'progress bar' label does not convey the value",
                       "T-LABEL-08", label=None, label_source="none",
                       todo="Configure labels.progress or define a dynamic progress text format in the contract")
        self.add("A11Y-PROGRESS-001", n,
                 f"Progress/loading control {comp} has no accessibilityText or description; screen reader users cannot tell the loading state or completion ratio.",
                 f"component={comp}; accessibilityText=∅; description=∅; name=∅", fix, facet="name")

    def rule_font_002(self, n: Dict[str, Any]) -> None:
        if n["component"] not in ("Text", "Span", "Button", "Link", "TextInput", "TextArea"):
            return
        if not n.get("accessible"):
            return
        st = n.get("style") or {}
        h = st.get("height") or {}
        fs = (st.get("fontSize") or {}).get("value")
        hv = h.get("value")
        if hv is None or fs is None or h.get("percent") or h.get("unit") not in ("vp", None):
            return
        if n["component"] in ("Text", "Span", "Link") and not (n.get("text") or {}).get("value"):
            return
        if hv <= 0 or hv + 1e-6 >= fs * 1.35:
            return
        new_h = round(fs * 1.5, 1)
        fix = _fix("set_text_height", "review",
                   f"Fixed height {hv:g}vp is less than 1.35x the {fs:g}fp font size; use at least {new_h:g}vp, or switch to minHeight/remove the fixed height for large system fonts",
                   "T-FONT-02", old=hv, new=new_h, font_size=fs)
        self.add("A11Y-FONT-002", n,
                 f"Text fixed height is {hv:g}vp while the font size is {fs:g}fp; the height is below 1.35x the font size, so large system fonts or long text may clip or overlap.",
                 f"height={hv:g}vp; fontSize={fs:g}fp; ratio={hv / fs:.2f}; threshold=1.35", fix, confidence="medium")


def evaluate_static(ir: Dict[str, Any], profile: Dict[str, Any], contracts_model: Dict[str, Any],
                    out_dir: Optional[str] = None) -> Dict[str, Any]:
    ir.setdefault("_project_path", ir.get("project_root"))
    engine = StaticRuleEngine(ir, profile, contracts_model)
    findings = engine.run()
    model = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now_iso(),
        "rules": RULES,
        "findings": findings,
        "contract_hits": engine.contract_hits,
        "stats": {
            "total": len(findings),
            "active": sum(1 for f in findings if f.get("status") != "waived"),
            "waived": sum(1 for f in findings if f.get("status") == "waived"),
            "inline_waived": sum(1 for f in findings if (f.get("waiver") or {}).get("by") == "inline"),
            "disabled_rules": sorted(engine.disabled_rules),
            "skipped_by_disabled_rules": engine.skipped_disabled,
            "by_severity": _count_by(findings, "severity"),
            "by_rule": _count_by(findings, "rule"),
        },
    }
    return model


def _count_by(items: List[Dict[str, Any]], key: str) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for it in items:
        if it.get("status") == "waived":
            continue
        v = str(it.get(key))
        out[v] = out.get(v, 0) + 1
    return out
