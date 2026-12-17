"""Secondary deliverables: SARIF 2.1.0 and a self-contained HTML dashboard."""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import SCHEMA_VERSION, __version__
from .dynamic import DYN_RULES
from .rules import RULES
from .util import SEVERITY_LABEL, now_iso, save_json, severity_rank, truncate, write_text

SARIF_LEVEL = {"critical": "error", "serious": "error", "moderate": "warning", "minor": "note", "info": "note"}


def sarif_level(sev: str) -> str:
    return SARIF_LEVEL.get(sev, "note")


def build_sarif(static_findings: List[Dict[str, Any]], dynamic_findings: List[Dict[str, Any]],
                out_dir: Path, profile: Dict[str, Any]) -> Path:
    rules = []
    for rid, meta in sorted({**RULES, **DYN_RULES}.items()):
        rules.append({
            "id": rid,
            "name": meta.get("title", rid),
            "shortDescription": {"text": meta.get("title", rid)},
            "defaultConfiguration": {"level": sarif_level(meta.get("severity", "minor"))},
            "properties": {"scope": meta.get("scope", "dynamic"), "fixTemplate": meta.get("fix_template")},
        })
    results = []
    for f in list(static_findings) + list(dynamic_findings):
        if f.get("status") == "waived":
            continue
        sev = f.get("severity", "minor")
        fix = f.get("fix") or {}
        msg = f"{f.get('message', f.get('title', ''))}"
        if fix.get("summary"):
            msg += f"\nSuggested fix: {fix['summary']} (template {fix.get('template')}, safety={fix.get('safety')})"
        res: Dict[str, Any] = {
            "ruleId": f.get("rule"),
            "level": sarif_level(sev),
            "message": {"text": msg},
            "partialFingerprints": {"harmonyosA11yRuleKey/v1": str(f.get("rule_key") or f.get("fingerprint") or "")},
            "properties": {
                "severity": sev,
                "source": f.get("source", "static"),
                "title": f.get("title"), "component": f.get("component"),
                "contractId": f.get("contract_id"), "contractFacet": f.get("contract_facet"),
                "fixSafety": fix.get("safety"), "fixTemplate": fix.get("template"),
                "fixSummary": fix.get("summary"),
            },
        }
        file = f.get("file")
        if file:
            loc: Dict[str, Any] = {"physicalLocation": {
                "artifactLocation": {"uri": file, "uriBaseId": "%SRCROOT%"},
                "region": {"startLine": int(f.get("line") or 1), "startColumn": 1},
            }}
            loc["logicalLocations"] = [{"fullyQualifiedName": f"{f.get('component') or ''} {f.get('name') or ''}".strip(),
                                        "kind": "function"}]
            res["locations"] = [loc]
        elif f.get("source") == "dynamic":
            res["locations"] = [{
                "logicalLocations": [{
                    "fullyQualifiedName": f"{f.get('step_label') or ''} / {f.get('page') or ''} / "
                                          f"{f.get('component') or ''}",
                    "kind": "resource",
                }],
            }]
        results.append(res)
    sarif = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {
                "name": "harmonyos-accessibility-audit",
                "informationUri": "https://developer.huawei.com/consumer/cn/design/accessibility/",
                "version": __version__,
                "rules": rules,
            }},
            "automationDetails": {"id": "harmonyos-a11y-audit/" + now_iso()[:10]},
            "properties": {
                "project": profile.get("project_root"), "bundle": profile.get("bundle_name"),
                "language": profile.get("language"), "apiVersion": profile.get("api_version"),
                "generatedAt": now_iso(),
            },
            "results": results,
        }],
    }
    p = out_dir / "report.sarif"
    save_json(p, sarif)
    return p


def _e(v: Any) -> str:
    return html.escape("" if v is None else str(v), quote=True)


def _severity_class(sev: str) -> str:
    return {"critical": "sev-critical", "serious": "sev-serious", "moderate": "sev-moderate",
            "minor": "sev-minor", "info": "sev-info"}.get(sev, "sev-info")


def _finding_rows(static_findings: List[Dict[str, Any]], dynamic_findings: List[Dict[str, Any]],
                  verification: Optional[Dict[str, Any]]) -> str:
    rows = []
    status_label = {"remaining": "Remaining", "new": "New", "resolved": "Resolved", "open": "Open"}
    all_f = []
    for f in static_findings:
        all_f.append(("static", f))
    for f in dynamic_findings:
        all_f.append(("dynamic", f))
    all_f.sort(key=lambda x: (severity_rank(x[1].get("severity", "minor")), x[0] != "static",
                              x[1].get("file") or "", x[1].get("line") or 0))
    rem = set()
    new = set()
    if verification:
        rem = {x.get("fingerprint") for x in (verification.get("static") or {}).get("remaining", [])}
        new = {x.get("fingerprint") for x in (verification.get("static") or {}).get("new", [])}
        d = verification.get("dynamic") or {}
        if d.get("ok"):
            rem |= {x.get("fingerprint") for x in d.get("remaining", [])}
            new |= {x.get("fingerprint") for x in d.get("new", [])}
    for source, f in all_f:
        if f.get("status") == "waived":
            continue
        fp = f.get("fingerprint")
        st = "remaining" if fp in rem else ("new" if fp in new else ("open" if not verification else "resolved"))
        sev = f.get("severity", "minor")
        rn = f.get("runtime_node") or {}
        loc = f"{f.get('file')}:{f.get('line')}" if f.get("file") else f"{f.get('step_label') or ''} {f.get('page') or ''} {rn.get('bounds_raw') or ''}"
        fix = f.get("fix") or {}
        name = f.get("name") or (rn.get("text") or rn.get("description"))
        rows.append(
            f'<tr data-sev="{_e(sev)}" data-source="{_e(source)}" data-text="{_e((f.get("rule") or "") + " " + (f.get("message") or "") + " " + loc)}">'
            f'<td><span class="badge {_severity_class(sev)}">{_e(SEVERITY_LABEL.get(sev, sev))}</span></td>'
            f'<td><code>{_e(f.get("rule"))}</code></td>'
            f'<td class="loc">{_e(loc)}</td>'
            f'<td>{_e(f.get("component"))}{" / " + _e(name) if name else ""}</td>'
            f'<td>{_e(f.get("message") or f.get("title"))}</td>'
            f'<td>{_e(truncate(fix.get("summary"), 90))}<br><span class="muted">{_e(fix.get("safety"))} · {_e(fix.get("template"))}</span></td>'
            f'<td>{_e("Dynamic" if source == "dynamic" else "Static")} / {_e(status_label.get(st, st))}</td>'
            f'</tr>')
    if not rows:
        return '<tr><td colspan="7" class="muted">No active findings.</td></tr>'
    return "\n".join(rows)


def generate_html(out_dir: Path, profile: Dict[str, Any], report_summary: Dict[str, Any],
                  static_findings: List[Dict[str, Any]], dynamic_findings: List[Dict[str, Any]],
                  verification: Optional[Dict[str, Any]], contracts_model: Dict[str, Any],
                  conformance: Optional[Dict[str, Any]], graph: Optional[Dict[str, Any]],
                  fixes_model: Optional[Dict[str, Any]], semantic_diff: Optional[Dict[str, Any]],
                  human_items: List[Dict[str, Any]]) -> Path:
    rs = report_summary
    init = rs.get("initial", {})
    cur = rs.get("current", {})
    ver = (verification or {}).get("summary") or {}
    conf = (conformance or {}).get("summary") or {}
    mode = rs.get("mode", "static")
    lang = {"arkts": "ArkTS", "cangjie": "Cangjie", "mixed": "ArkTS + Cangjie (mixed)"}.get(profile.get("language"), profile.get("language"))
    cards = [
        ("Mode", mode, rs.get("mode_reason", "")),
        ("Initial static findings", str(init.get("static", 0)), f"Critical {init.get('static_by_severity', {}).get('critical', 0)} · High {init.get('static_by_severity', {}).get('serious', 0)}"),
        ("Initial dynamic findings", str(init.get("dynamic", 0)), "Hybrid mode" if mode == "hybrid" else "Not run (static mode)"),
        ("Applied fixes", str(rs.get("applied_fixes", 0)), f"Pending review {rs.get('pending_review', 0)} · Manual {rs.get('pending_manual', 0)}"),
        ("Verification", "Executed" if verification else "Not run",
         f"Static resolved {ver.get('resolved_static', '—')} / new {ver.get('new_static', '—')}" if verification else "Run verify"),
        ("Contract conformance", f"{conf.get('conformance_rate', '—')}%", f"met {conf.get('met', 0)} · unmet {conf.get('unmet', 0)} · undetermined {conf.get('undetermined', 0)}"),
        ("Human confirmation items", str(rs.get("human_confirmation_items", 0)), "See human_confirmation.md"),
        ("Semantic changes", str(((verification or {}).get("semantic_diff") or {}).get("changed", 0)) if verification else "—",
         f"Nodes added {((verification or {}).get('semantic_diff') or {}).get('added', 0)} · removed {((verification or {}).get('semantic_diff') or {}).get('removed', 0)}" if verification else ""),
    ]
    cards_html = "\n".join(
        f'<div class="card"><div class="k">{_e(k)}</div><div class="v">{_e(v)}</div><div class="s">{_e(s)}</div></div>'
        for k, v, s in cards)

    # conformance rows
    conf_rows = []
    for c in (conformance or {}).get("contracts", [])[:60]:
        obs = " ".join(
            f'<span class="pill {("ok" if o["status"] == "met" else "bad" if o["status"] == "unmet" else "unk")}">'
            f'{_e(o["facet"])}:{_e(o["status"])}</span>' for o in c.get("obligations", []))
        conf_rows.append(f'<tr><td>{_e(c["id"])}</td><td>{_e(c.get("component"))} @ {_e(c.get("file"))}:{_e(c.get("line"))}</td>'
                         f'<td>{_e(truncate(c.get("intent"), 60))}</td><td>{obs}</td>'
                         f'<td>{"✅" if c.get("conformant") else "⚠️"}</td></tr>')
    conf_html = "\n".join(conf_rows) or '<tr><td colspan="5" class="muted">No contracts</td></tr>'

    # navigation
    nav_html = "<p class='muted'>No navigation graph data</p>"
    if graph:
        gs = graph.get("summary", {})
        edges = "".join(f'<li><code>{_e(e["from"])}</code> → <code>{_e(e["to"])}</code> '
                        f'<span class="muted">({_e(e.get("component"))} @ {_e(e.get("file"))}:{_e(e.get("line"))})</span></li>'
                        for e in graph.get("edges", [])[:50])
        unreach = ", ".join(graph.get("unreachable_registered_pages", [])) or "none"
        unreg = ", ".join(graph.get("unregistered_targets", [])) or "none"
        nav_html = (f'<p>Pages {gs.get("pages", 0)} (registered {gs.get("registered", 0)}, mapped to source {gs.get("with_source_file", 0)}); '
                    f'edges {gs.get("edges", 0)}; entry guess <code>{_e(graph.get("entry_guess"))}</code>; '
                    f'reachable {gs.get("reachable", 0)}; unreachable registered pages: {_e(unreach)}; unregistered targets: {_e(unreg)}</p>'
                    f'<ul class="edges">{edges or "<li class=muted>none</li>"}</ul>'
                    f'<p class="muted">{_e(graph.get("note", ""))}</p>')

    # semantic diff
    diff_html = '<p class="muted">verify has not run or there are no semantic changes.</p>'
    if semantic_diff:
        ds = semantic_diff.get("summary", {})
        items = []
        for c in semantic_diff.get("changed", [])[:40]:
            ch = "; ".join(f'{_e(x["field"])}: {_e(truncate(json.dumps(x["before"], ensure_ascii=False), 40))} → {_e(truncate(json.dumps(x["after"], ensure_ascii=False), 40))}'
                           for x in c.get("changes", []))
            items.append(f'<li><code>{_e(c.get("file"))}:{_e(c.get("line"))}</code> {_e(c.get("component"))} — {ch}</li>')
        diff_html = (f'<p>Matched {ds.get("matched", 0)} nodes; semantic changes on <b>{ds.get("changed", 0)}</b> nodes (accessibility-related {ds.get("a11y_related_changed", 0)}); '
                     f'added {ds.get("added", 0)}; removed {ds.get("removed", 0)}.</p><ul class="changes">{"".join(items) or "<li class=muted>none</li>"}</ul>')

    # human items
    human_rows = []
    for it in human_items[:80]:
        human_rows.append(
            f'<tr><td><b>{_e(it["id"])}</b></td><td><span class="badge {_severity_class(it["severity"])}">{_e(SEVERITY_LABEL.get(it["severity"], it["severity"]))}</span></td>'
            f'<td>{_e(it["page"])}</td><td>{" → ".join(_e(x) for x in it["trigger_path"])}</td>'
            f'<td>{_e(truncate(" ".join(it["issues"]), 120))}</td><td>{_e(truncate(" ".join(it["expected"]), 140))}</td></tr>')
    human_html = "\n".join(human_rows) or '<tr><td colspan="6" class="muted">No pending confirmation items</td></tr>'

    # contract summary count
    cstats = contracts_model.get("stats", {})
    modified = now_iso()
    doc = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>HarmonyOS Accessibility Audit Report · {_e(profile.get('bundle_name'))}</title>
<style>
:root{{--bg:#f6f7fb;--card:#fff;--text:#1c2333;--muted:#6b7385;--line:#e3e7f0;--accent:#2f6fed;--crit:#c62828;--ser:#e65100;--mod:#b28704;--min:#607d8b}}
*{{box-sizing:border-box}}body{{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;background:var(--bg);color:var(--text);line-height:1.55}}
header{{background:#141c2e;color:#fff;padding:26px 32px}}header h1{{margin:0 0 6px;font-size:22px}}header .meta{{color:#b9c3d9;font-size:13px}}
main{{max-width:1360px;margin:0 auto;padding:22px 24px 60px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;margin-bottom:20px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}}.card .k{{font-size:12px;color:var(--muted)}}.card .v{{font-size:22px;font-weight:700;margin:4px 0}}.card .s{{font-size:12px;color:var(--muted)}}
section{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:18px 20px;margin-bottom:18px}}h2{{margin:0 0 12px;font-size:17px}}h3{{font-size:14px;margin:16px 0 8px}}
table{{width:100%;border-collapse:collapse;font-size:13px}}th,td{{text-align:left;padding:8px 9px;border-bottom:1px solid var(--line);vertical-align:top}}th{{background:#f0f3f9;position:sticky;top:0}}
code{{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;background:#f1f4fa;border-radius:4px;padding:1px 5px}}
.badge{{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;color:#fff;white-space:nowrap}}.sev-critical{{background:var(--crit)}}.sev-serious{{background:var(--ser)}}.sev-moderate{{background:var(--mod)}}.sev-minor{{background:var(--min)}}.sev-info{{background:#78909c}}
.pill{{display:inline-block;font-size:11px;padding:1px 6px;border-radius:5px;margin:1px 2px}}.pill.ok{{background:#e6f4ea;color:#1e6b35}}.pill.bad{{background:#fdecea;color:#a3221b}}.pill.unk{{background:#fff4e0;color:#8a5a00}}
.muted{{color:var(--muted)}}.loc{{font-family:ui-monospace,Menlo,monospace;font-size:12px;word-break:break-all}}.filters{{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:10px}}
.filters select,.filters input{{padding:6px 9px;border:1px solid var(--line);border-radius:7px;font-size:13px}}ul.edges,ul.changes{{margin:6px 0;padding-left:20px;font-size:13px}}li{{margin:3px 0}}
details summary{{cursor:pointer;font-weight:600;color:var(--accent)}}.scroll{{overflow:auto;max-height:560px}}
</style></head><body>
<header><h1>HarmonyOS Accessibility Audit &amp; Remediation Report</h1>
<div class="meta">{_e(profile.get('bundle_name'))} · {_e(lang)} · API {_e(profile.get('api_version'))} · generated {_e(modified)} · engine v{_e(__version__)}</div></header>
<main>
<div class="cards">{cards_html}</div>
<section><h2>Findings (static + dynamic)</h2>
<div class="filters">
<select id="fSev"><option value="">All severities</option><option value="critical">Critical</option><option value="serious">High</option><option value="moderate">Medium</option><option value="minor">Low</option></select>
<select id="fSrc"><option value="">All sources</option><option value="static">Static</option><option value="dynamic">Dynamic</option></select>
<input id="fText" placeholder="Filter by rule/location/description…" size="34"/>
</div>
<div class="scroll"><table id="findings"><thead><tr><th>Severity</th><th>Rule</th><th>Location / step</th><th>Component / name</th><th>Issue</th><th>Suggested fix</th><th>Source / verification</th></tr></thead>
<tbody>
{_finding_rows(static_findings, dynamic_findings, verification)}
</tbody></table></div>
<p class="muted">Full limitations, evidence and code snippets are in report.md; step-by-step manual walkthrough is in human_confirmation.md.</p></section>
<section><h2>Semantic Contracts and Conformance ({_e(cstats.get('total', 0))} contracts: inferred {_e(cstats.get('inferred', 0))} / confirmed {_e(cstats.get('confirmed', 0))})</h2>
<p>Conformance rate {_e(conf.get('conformance_rate', '—'))}% (met {_e(conf.get('met', 0))} / unmet {_e(conf.get('unmet', 0))} / undetermined {_e(conf.get('undetermined', 0))} / waived {_e(conf.get('waived', 0))}); contracts fully met {_e(conf.get('contracts_fully_met', 0))}/{_e(conf.get('contracts', 0))}.</p>
<div class="scroll"><table><thead><tr><th>Contract</th><th>Component @ location</th><th>Intent</th><th>Obligation status</th><th>Met</th></tr></thead><tbody>
{conf_html}
</tbody></table></div></section>
<details><summary>Page navigation graph and static coverage</summary>{nav_html}</details>
<details><summary>Semantic changes (before/after IR diff)</summary>{diff_html}</details>
<section><h2>Human Confirmation Items ({len(human_items)})</h2>
<div class="scroll"><table><thead><tr><th>ID</th><th>Severity</th><th>Page</th><th>Trigger path</th><th>Issue</th><th>Expected result</th></tr></thead><tbody>
{human_html}
</tbody></table></div>
<p class="muted">Check steps and tick boxes are in human_confirmation.md; this page does not replace a manual screen reader walkthrough on a device.</p></section>
</main>
<script>
(function(){{const sev=document.getElementById('fSev'),src=document.getElementById('fSrc'),txt=document.getElementById('fText');
function apply(){{const s=sev.value,so=src.value,q=(txt.value||'').toLowerCase();
document.querySelectorAll('#findings tbody tr[data-sev]').forEach(tr=>{{const ok=(!s||tr.dataset.sev===s)&&(!so||tr.dataset.source===so)&&(!q||(tr.dataset.text||'').toLowerCase().includes(q));tr.style.display=ok?'':'none';}});}}
sev.addEventListener('change',apply);src.addEventListener('change',apply);txt.addEventListener('input',apply);}})();
</script></body></html>"""
    p = out_dir / "report.html"
    write_text(p, doc)
    return p
