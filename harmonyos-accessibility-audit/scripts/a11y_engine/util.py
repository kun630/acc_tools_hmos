"""Small shared helpers. Standard library only."""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


def now_iso() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def load_json(path: os.PathLike, default: Any = None) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


def save_json(path: os.PathLike, data: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def read_text(path: os.PathLike) -> str:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def write_text(path: os.PathLike, text: str) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


def sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", errors="replace")).hexdigest()


def rel_posix(path: os.PathLike, root: os.PathLike) -> str:
    try:
        return Path(os.path.relpath(str(path), str(root))).as_posix()
    except ValueError:
        return str(path).replace("\\", "/")


def line_index(text: str) -> List[int]:
    """Return offsets where each 1-based line starts (index 0 is line 1)."""
    starts = [0]
    for m in re.finditer("\n", text):
        starts.append(m.end())
    return starts


def offset_to_line(starts: List[int], offset: int) -> int:
    """1-based line number for a character offset (bisect)."""
    import bisect
    return bisect.bisect_right(starts, offset)


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, max(0, offset)) + 1


def indent_of_line(text: str, offset: int) -> str:
    ls = text.rfind("\n", 0, offset) + 1
    m = re.match(r"[ \t]*", text[ls:offset])
    return m.group(0) if m else ""


def norm_ws(value: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (value or "").strip())


def norm_key(value: Optional[str]) -> str:
    return re.sub(r"\s+", "", (value or "").strip()).lower()


def truncate(value: Optional[str], n: int = 140) -> str:
    s = norm_ws(value)
    return s if len(s) <= n else s[: n - 1] + "…"


def strip_quotes(s: str) -> Optional[str]:
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        body = s[1:-1]
        if s[0] == '"':
            try:
                return bytes(body, "utf-8").decode("unicode_escape") if "\\" in body else body
            except Exception:
                pass
        return body.replace("\\'", "'").replace('\\"', '"').replace("\\n", "\n")
    return None


def find_matching(text: str, open_idx: int, end: int, open_ch: str = "(", close_ch: str = ")") -> int:
    """Find matching close char, skipping strings/comments. Returns -1 on failure."""
    depth = 0
    i = open_idx
    while i < end:
        c = text[i]
        if c == "/" and i + 1 < end and text[i + 1] == "/":
            nl = text.find("\n", i, end)
            i = end if nl == -1 else nl + 1
            continue
        if c == "/" and i + 1 < end and text[i + 1] == "*":
            close = text.find("*/", i + 2, end)
            i = end if close == -1 else close + 2
            continue
        if c in "\"'`":
            i = skip_string(text, i, end)
            continue
        if c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def skip_string(text: str, i: int, end: int) -> int:
    """i points at a quote; return index just after the closing quote."""
    q = text[i]
    i += 1
    while i < end:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if q == "`" and c == "$" and i + 1 < end and text[i + 1] == "{":
            # skip ${ ... } with balanced braces
            j = find_matching(text, i + 1, end, "{", "}")
            i = end if j == -1 else j + 1
            continue
        if c == q:
            return i + 1
        i += 1
    return end


def ensure_out_dir(project: os.PathLike, out: Optional[str]) -> Path:
    from . import OUT_DIR_NAME
    p = Path(out) if out else Path(project) / OUT_DIR_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def severity_rank(sev: str) -> int:
    return {"critical": 0, "serious": 1, "moderate": 2, "minor": 3, "info": 4}.get(sev, 5)


SEVERITY_LABEL = {
    "critical": "Critical",
    "serious": "High",
    "moderate": "Medium",
    "minor": "Low",
    "info": "Info",
}


def dedupe_preserve(items: Iterable[str]) -> List[str]:
    seen = set()
    out = []
    for x in items:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out
