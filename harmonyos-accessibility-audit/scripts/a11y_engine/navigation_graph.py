"""Static page/navigation graph derived from main_pages.json + IR navigation targets."""
from __future__ import annotations

import json
import os
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import SCHEMA_VERSION
from .profile import SKIP_DIRS
from .semantic_ir import normalize_route
from .util import now_iso, rel_posix


def _registered_routes(project: Path) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for root, dirs, files in os.walk(project):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        if "main_pages.json" not in files:
            continue
        p = Path(root) / "main_pages.json"
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        src = obj.get("src") if isinstance(obj, dict) else None
        if isinstance(src, list):
            for r in src:
                if isinstance(r, str):
                    out.append({"route": normalize_route(r), "source": rel_posix(p, project)})
    # dedupe by route preserving order
    seen = set()
    res = []
    for r in out:
        if r["route"] in seen:
            continue
        seen.add(r["route"])
        res.append(r)
    return res


def build_navigation_graph(project_dir: str, ir: Dict[str, Any]) -> Dict[str, Any]:
    project = Path(project_dir).resolve()
    files = ir.get("files", [])
    nodes = ir.get("nodes", {})
    registered = _registered_routes(project)

    def file_for_route(route: str) -> Optional[str]:
        rr = normalize_route(route)
        last = rr.split("/")[-1]
        for f in files:
            fp = f.get("file", "")
            stem = Path(fp).stem
            noext = fp.rsplit(".", 1)[0]
            if noext.endswith("/" + rr) or noext == rr:
                return fp
            if f.get("page_guess") == last and ("pages/" in fp or "pages/" in rr):
                return fp
        for f in files:
            if f.get("page_guess") == last:
                return f.get("file")
        return None

    pages: Dict[str, Dict[str, Any]] = {}
    for r in registered:
        fp = file_for_route(r["route"])
        pages[r["route"]] = {"page": r["route"].split("/")[-1], "route": r["route"], "file": fp,
                             "registered": True, "source": r["source"]}
    # implicit pages from files not covered by registered routes
    covered_files = {p["file"] for p in pages.values() if p.get("file")}
    for f in files:
        if f.get("file") in covered_files:
            continue
        pg = f.get("page_guess") or Path(f["file"]).stem
        key = f"pages/{pg}" if "pages/" not in f["file"].replace("\\", "/") else normalize_route(
            f["file"].split("/pages/", 1)[-1].rsplit(".", 1)[0])
        if key in pages:
            # attach file to existing registered route
            if not pages[key].get("file"):
                pages[key]["file"] = f["file"]
            continue
        pages[key] = {"page": pg, "route": key, "file": f["file"], "registered": False, "source": "ir"}

    # canonical key for a node's page / target
    route_by_page_file: Dict[str, str] = {}
    for key, p in pages.items():
        if p.get("file"):
            route_by_page_file[p["file"]] = key
        route_by_page_file.setdefault("#page#" + p["page"], key)

    def key_for_node(n: Dict[str, Any]) -> str:
        fp = n.get("file")
        if fp in route_by_page_file:
            return route_by_page_file[fp]
        pg = n.get("page_guess") or ""
        return route_by_page_file.get("#page#" + pg, f"pages/{pg}")

    def key_for_target(t: str) -> str:
        rr = normalize_route(t)
        if rr in pages:
            return rr
        if "pages/" not in rr and rr in {"Index", "Home"}:
            for k in pages:
                if k.split("/")[-1] == rr:
                    return k
        return rr

    edges: List[Dict[str, Any]] = []
    adj: Dict[str, List[str]] = defaultdict(list)
    seen_edge = set()
    for nid in sorted(nodes.keys()):
        n = nodes[nid]
        targets = n.get("navigation_targets") or []
        if not targets:
            continue
        src = key_for_node(n)
        for t in targets:
            dst = key_for_target(t)
            ek = (src, dst, n.get("file"), n.get("line"))
            if ek in seen_edge:
                continue
            seen_edge.add(ek)
            edges.append({
                "from": src, "to": dst, "target_raw": t, "file": n.get("file"), "line": n.get("line"),
                "node_id": nid, "component": n.get("component"),
                "name": (n.get("name") or {}).get("value"),
                "trigger": (n.get("actions", {}).get("click") or {}).get("raw", "")[:120],
            })
            adj[src].append(dst)
            if dst not in pages:
                pages[dst] = {"page": dst.split("/")[-1], "route": dst, "file": None,
                              "registered": False, "source": "navigation_target"}

    # entry guess / reachability (heuristic)
    entry = None
    for pref in ("index", "home", "launch", "entry", "main"):
        for k in pages:
            if pages[k]["page"].lower().startswith(pref):
                entry = k
                break
        if entry:
            break
    if not entry:
        with_file = [k for k, p in pages.items() if p.get("file")]
        entry = with_file[0] if with_file else (next(iter(pages)) if pages else None)
    reachable = set()
    if entry:
        q = deque([entry])
        reachable.add(entry)
        while q:
            u = q.popleft()
            for v in adj.get(u, []):
                if v not in reachable:
                    reachable.add(v)
                    q.append(v)
    for k, p in pages.items():
        p["reachable"] = k in reachable if entry else None
        p["is_entry"] = (k == entry)
    unreachable = [k for k, p in pages.items() if p["registered"] and entry and k not in reachable]
    unregistered_targets = sorted({e["to"] for e in edges if e["to"] not in pages or not pages[e["to"]].get("registered")})
    model = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now_iso(),
        "heuristic": True,
        "note": "Page graph is derived from main_pages.json and statically extracted router/NavPathStack targets. Dynamically built routes, conditional jumps and system pages are not covered; verify unreachable pages manually.",
        "entry_guess": entry,
        "pages": [
            {**pages[k], "incoming": sum(1 for e in edges if e["to"] == k),
             "outgoing": sum(1 for e in edges if e["from"] == k)}
            for k in sorted(pages.keys())
        ],
        "edges": edges,
        "unreachable_registered_pages": unreachable,
        "unregistered_targets": unregistered_targets,
        "summary": {
            "pages": len(pages),
            "registered": sum(1 for p in pages.values() if p.get("registered")),
            "with_source_file": sum(1 for p in pages.values() if p.get("file")),
            "edges": len(edges),
            "reachable": len([k for k in pages if k in reachable]),
            "unreachable_registered": len(unreachable),
            "unregistered_targets": len(unregistered_targets),
        },
    }
    return model
