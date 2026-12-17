"""Tolerant UI DSL scanners for ArkTS (.ets) and Cangjie (.cj).

This is intentionally a *lightweight structural scanner*, not a full compiler
front-end: it extracts component chains, nesting, modifiers and exact source
spans inside build()/@Builder regions, which is what the semantic IR and the
patch engine need. Anything it cannot prove is marked with low confidence and
left to human confirmation.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from .util import find_matching, line_index, offset_to_line, skip_string

IDENT_START = re.compile(r"[A-Za-z_$]")
IDENT_CONT = re.compile(r"[A-Za-z0-9_$]")

CONTROL_SCAN_FUNCS = {"ForEach", "LazyForEach", "Repeat"}


def skip_ws_comments(code: str, i: int, end: int) -> int:
    while i < end:
        c = code[i]
        if c.isspace():
            i += 1
            continue
        if c == "/" and i + 1 < end and code[i + 1] == "/":
            nl = code.find("\n", i, end)
            i = end if nl == -1 else nl + 1
            continue
        if c == "/" and i + 1 < end and code[i + 1] == "*":
            close = code.find("*/", i + 2, end)
            i = end if close == -1 else close + 2
            continue
        break
    return i


def prev_nonspace(code: str, i: int, floor: int = 0) -> str:
    j = i - 1
    while j >= floor and code[j].isspace():
        j -= 1
    return code[j] if j >= floor else ""


class UIScanner:
    def __init__(self, code: str, language: str, file: str = ""):
        self.code = code
        self.language = language
        self.file = file
        self._lines = line_index(code)

    def _line(self, off: int) -> int:
        return offset_to_line(self._lines, off)

    def scan_region(self, start: int, end: int, parent: Optional[Dict[str, Any]], scope: str,
                    depth: int = 0) -> List[Dict[str, Any]]:
        if depth > 60:
            return []
        code = self.code
        nodes: List[Dict[str, Any]] = []
        i = start
        while i < end:
            c = code[i]
            if c in "\"'`":
                i = skip_string(code, i, end)
                continue
            if c == "/" and i + 1 < end and code[i + 1] == "/":
                nl = code.find("\n", i, end)
                i = end if nl == -1 else nl + 1
                continue
            if c == "/" and i + 1 < end and code[i + 1] == "*":
                close = code.find("*/", i + 2, end)
                i = end if close == -1 else close + 2
                continue
            if c == "{":
                close = find_matching(code, i, end, "{", "}")
                if close == -1:
                    i += 1
                    continue
                nodes.extend(self.scan_region(i + 1, close, parent, scope, depth + 1))
                i = close + 1
                continue
            if c == "(":
                # parentheses not consumed by a component: skip balanced to avoid
                # mistaking code inside call arguments for UI components
                close = find_matching(code, i, end, "(", ")")
                i = (close + 1) if close != -1 else i + 1
                continue
            if IDENT_START.match(c) and (i == start or not IDENT_CONT.match(code[i - 1])):
                m = re.match(r"[A-Za-z_$][A-Za-z0-9_$]*", code[i:end])
                if not m:
                    i += 1
                    continue
                ident = m.group(0)
                ident_end = i + len(ident)
                prev = prev_nonspace(code, i, start)
                if not ident[0].isupper() or prev == ".":
                    i = ident_end
                    continue
                j = skip_ws_comments(code, ident_end, end)
                if j >= end or code[j] not in "({":
                    i = ident_end
                    continue
                # Exclude declarations / object constructors that can appear in build blocks.
                if ident in ("ForEach", "LazyForEach", "Repeat"):
                    if code[j] == "(":
                        aclose = find_matching(code, j, end, "(", ")")
                        if aclose != -1:
                            # scan arrow/closure bodies inside the args as siblings
                            self._scan_closures(j + 1, aclose, parent, scope, nodes, depth)
                            j2 = skip_ws_comments(code, aclose + 1, end)
                            if j2 < end and code[j2] == "{":
                                bclose = find_matching(code, j2, end, "{", "}")
                                if bclose != -1:
                                    nodes.extend(self.scan_region(j2 + 1, bclose, parent, scope, depth + 1))
                                    i = bclose + 1
                                    continue
                            i = aclose + 1
                            continue
                    i = ident_end
                    continue

                has_paren = code[j] == "("
                args_start = args_end = None
                args_raw = ""
                cursor = ident_end
                if has_paren:
                    aclose = find_matching(code, j, end, "(", ")")
                    if aclose == -1:
                        i = ident_end
                        continue
                    args_start, args_end = j + 1, aclose
                    args_raw = code[j + 1:aclose]
                    cursor = aclose + 1
                    nxt = skip_ws_comments(code, cursor, end)
                else:
                    aclose = j
                    nxt = j

                node: Dict[str, Any] = {
                    "component": ident,
                    "language": self.language,
                    "file": self.file,
                    "scope": scope,
                    "start": i,
                    "end": aclose + 1,
                    "line": self._line(i),
                    "end_line": self._line(aclose),
                    "has_paren": has_paren,
                    "args_start": args_start,
                    "args_end": args_end,
                    "args_raw": args_raw,
                    "modifiers": [],
                    "children": [],
                    "parent": parent,
                    "depth": (parent["depth"] + 1) if parent else 0,
                }
                if nxt < end and code[nxt] == "{" and ident not in ("If",):
                    bclose = find_matching(code, nxt, end, "{", "}")
                    if bclose != -1:
                        node["block_start"] = nxt
                        node["block_end"] = bclose
                        children = self.scan_region(nxt + 1, bclose, node, scope, depth + 1)
                        node["children"] = children
                        cursor = bclose + 1
                    else:
                        cursor = nxt
                elif nxt < end and code[nxt] == "(" and not has_paren:
                    # Cangjie function call fallback (should not happen often)
                    cursor = nxt
                # modifier chain
                mods: List[Dict[str, Any]] = []
                pos = cursor
                while True:
                    k = skip_ws_comments(code, pos, end)
                    if k >= end or code[k] != ".":
                        break
                    m2 = re.match(r"\.\s*([A-Za-z_$][A-Za-z0-9_$]*)", code[k:end])
                    if not m2:
                        break
                    mname = m2.group(1)
                    p = k + m2.end()
                    p = skip_ws_comments(code, p, end)
                    if p < end and code[p] == "(":
                        mclose = find_matching(code, p, end, "(", ")")
                        if mclose == -1:
                            break
                        mods.append({
                            "name": mname,
                            "args_raw": code[p + 1:mclose],
                            "args_start": p + 1,
                            "args_end": mclose,
                            "start": k,
                            "end": mclose + 1,
                            "line": self._line(k),
                        })
                        pos = mclose + 1
                    elif p < end and code[p] == "{" and mname.startswith("on"):
                        # Cangjie trailing-closure modifier, e.g. `.onClick { evt => ... }`
                        bclose = find_matching(code, p, end, "{", "}")
                        if bclose == -1:
                            break
                        mods.append({
                            "name": mname,
                            "args_raw": code[p + 1:bclose],
                            "args_start": p + 1,
                            "args_end": bclose,
                            "start": k,
                            "end": bclose + 1,
                            "line": self._line(k),
                            "trailing_block": True,
                        })
                        pos = bclose + 1
                    else:
                        break
                node["modifiers"] = mods
                node["end"] = pos if mods else max(node["end"], cursor)
                node["end_line"] = self._line(node["end"])
                nodes.append(node)
                i = node["end"]
                continue
            i += 1
        return nodes

    def _scan_closures(self, start: int, end: int, parent: Optional[Dict[str, Any]], scope: str,
                       out: List[Dict[str, Any]], depth: int) -> None:
        code = self.code
        i = start
        while i < end:
            c = code[i]
            if c in "\"'`":
                i = skip_string(code, i, end)
                continue
            if c == "{":
                close = find_matching(code, i, end, "{", "}")
                if close == -1:
                    i += 1
                    continue
                out.extend(self.scan_region(i + 1, close, parent, scope, depth + 1))
                i = close + 1
                continue
            if c == "(":
                close = find_matching(code, i, end, "(", ")")
                i = (close + 1) if close != -1 else i + 1
                continue
            i += 1


def _find_regions(code: str, language: str) -> List[Tuple[int, int, str]]:
    """Locate build()/@Builder bodies. Returns [(body_start, body_end, scope_name)]."""
    regions: List[Tuple[int, int, str]] = []
    decls = list(re.finditer(r"(?:struct|class)\s+([A-Za-z_]\w*)", code))

    def scope_at(off: int) -> str:
        name = "<file>"
        for m in decls:
            if m.start() < off:
                name = m.group(1)
            else:
                break
        return name

    if language == "arkts":
        pats = [
            r"\bbuild\s*\(\s*\)\s*\{",
            r"@Builder\b[\s\S]{0,120}?\b([A-Za-z_]\w*)\s*\([^)]*\)\s*\{",
        ]
        for idx, pat in enumerate(pats):
            for m in re.finditer(pat, code):
                brace = code.find("{", m.start(), min(len(code), m.end() + 40))
                # For @Builder pattern the regex already ends at '{'
                if pat.startswith("@Builder"):
                    brace = m.end() - 1
                if brace == -1:
                    continue
                close = find_matching(code, brace, len(code), "{", "}")
                if close == -1:
                    continue
                scope = scope_at(m.start())
                if idx == 1:
                    scope = f"{scope}.{m.group(1)}"
                regions.append((brace + 1, close, scope))
    else:
        for m in re.finditer(r"\bfunc\s+([A-Za-z_]\w*)\s*\([^)]*\)\s*(?::\s*[^{]+)?\{", code):
            fname = m.group(1)
            before = code[max(0, m.start() - 80):m.start()]
            is_builder = bool(re.search(r"@Builder\b", before))
            if fname != "build" and not is_builder:
                continue
            brace = m.end() - 1
            close = find_matching(code, brace, len(code), "{", "}")
            if close == -1:
                continue
            scope = scope_at(m.start())
            if fname not in ("build",):
                scope = f"{scope}.{fname}"
            regions.append((brace + 1, close, scope))
    # Deduplicate nested regions (e.g. build inside @Builder regex overlap)
    regions.sort(key=lambda r: (r[0], -r[1]))
    dedup: List[Tuple[int, int, str]] = []
    for reg in regions:
        if any(d[0] <= reg[0] and reg[1] <= d[1] for d in dedup):
            continue
        dedup.append(reg)
    return dedup


def parse_ui_file(code: str, language: str, file: str = "") -> Dict[str, Any]:
    """Parse one source file into region roots and a flattened node list.

    Node parent links are object references; callers must strip them
    (semantic_ir handles assigning stable ids).
    """
    scanner = UIScanner(code, language, file)
    regions = _find_regions(code, language)
    out_regions = []
    flat: List[Dict[str, Any]] = []

    def walk(n: Dict[str, Any]) -> None:
        flat.append(n)
        for ch in n.get("children", []):
            walk(ch)

    for (bs, be, scope) in regions:
        roots = scanner.scan_region(bs, be, None, scope)
        out_regions.append({"scope": scope, "body_start": bs, "body_end": be, "roots": roots})
        for r in roots:
            walk(r)
    declarations = re.findall(r"@Component\b[\s\S]{0,80}?(?:struct|class)\s+([A-Za-z_]\w*)", code)
    return {"file": file, "language": language, "regions": out_regions, "flat": flat,
            "declared_components": declarations, "line_count": code.count("\n") + 1}
