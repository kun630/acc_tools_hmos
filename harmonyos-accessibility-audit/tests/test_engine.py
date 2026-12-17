#!/usr/bin/env python3
"""Automated tests for the accessibility audit engine (stdlib unittest only).

Run: python3 tests/test_engine.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL / "scripts"
CLI = SCRIPTS / "a11y_audit.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(SCRIPTS))

from a11y_engine.dynamic import detect_screen_reader, flatten_tree, normalize_runtime_node  # noqa: E402
from a11y_engine.pipeline import compare_findings  # noqa: E402


def run_cli(*args, expect=0):
    cp = subprocess.run([sys.executable, str(CLI), *args], capture_output=True, text=True)
    if expect is not None and cp.returncode != expect:
        raise AssertionError(f"CLI {' '.join(args)} rc={cp.returncode}\nSTDOUT:\n{cp.stdout}\nSTDERR:\n{cp.stderr}")
    return cp


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


class StaticArkTSFlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="a11y_arkts_"))
        self.proj = self.tmp / "app"
        shutil.copytree(FIXTURES / "arkts_app", self.proj)
        self.out = self.tmp / "out"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_scan_fix_apply_verify_report(self):
        cp = run_cli("profile", "--project", str(self.proj), "--out", str(self.out))
        self.assertIn("ArkTS", cp.stdout)
        cp = run_cli("scan", "--project", str(self.proj), "--out", str(self.out))
        findings = load(self.out / "static/current_findings.json")["findings"]
        rules = [f["rule"] for f in findings]
        for expected in ("A11Y-NAME-001", "A11Y-NAME-002", "A11Y-NAME-005", "A11Y-NAME-006",
                         "A11Y-ROLE-001", "A11Y-STATE-001", "A11Y-LEVEL-001", "A11Y-GROUP-001",
                         "A11Y-GROUP-002", "A11Y-GROUP-004", "A11Y-SIZE-001", "A11Y-CONTRAST-001",
                         "A11Y-FONT-001", "A11Y-STATE-002", "A11Y-NAME-004"):
            self.assertIn(expected, rules, f"missing rule {expected}")
        # The decorative image at line 26 must NOT be flagged.
        self.assertFalse(any(f["rule"] == "A11Y-NAME-002" and f["line"] == 26 for f in findings))
        # The good group must NOT be flagged for empty group.
        self.assertFalse(any(f["rule"] == "A11Y-GROUP-001" and f["line"] == 68 for f in findings))
        contracts = load(self.out / "static/contracts.json")
        self.assertGreater(len(contracts["contracts"]), 5)
        self.assertTrue((self.out / "contracts/contracts.overrides.template.json").exists())

        # fix dry-run then apply safe
        run_cli("fix", "--project", str(self.proj), "--out", str(self.out))
        src = self.proj / "entry/src/main/ets/pages/Index.ets"
        self.assertIn("Button('确定')\n        .accessibilityLevel('no')", src.read_text(encoding="utf-8"))
        run_cli("fix", "--project", str(self.proj), "--out", str(self.out), "--apply")
        text = src.read_text(encoding="utf-8")
        self.assertIn("Button('确定')\n        .accessibilityLevel('yes')", text)
        plan = load(self.out / "fixes/fixes.json")
        self.assertEqual(plan["summary"]["applied"], 1)
        self.assertTrue(any(plan["findings"][i].get("applied") for i in range(len(plan["findings"]))))
        self.assertTrue(list((self.out / "fixes/patches").glob("*.patch")))
        self.assertTrue(list((self.out / "fixes/backups").iterdir()))

        # verify (static)
        run_cli("verify", "--project", str(self.proj), "--out", str(self.out))
        ver = load(self.out / "verification.json")
        self.assertEqual(ver["summary"]["resolved_static"], 1)
        self.assertEqual(ver["summary"]["new_static"], 0)
        self.assertTrue(ver["summary"]["static_verification_passed"])
        self.assertFalse(ver["dynamic"]["attempted"])

        # report + human confirmation
        run_cli("report", "--project", str(self.proj), "--out", str(self.out))
        rep = (self.out / "report.md").read_text(encoding="utf-8")
        human = (self.out / "human_confirmation.md").read_text(encoding="utf-8")
        self.assertIn("Semantic Contract Model", rep)
        self.assertIn("Verification Results", rep)
        self.assertIn("Human Confirmation Checklist", human)
        self.assertIn("Trigger path", human)
        self.assertIn("Expected result", human)
        self.assertIn("Verification result", human)
        rj = load(self.out / "report.json")
        self.assertEqual(rj["mode"], "static")
        self.assertGreater(rj["human_confirmation_items"], 0)

    def test_contract_override_and_config_labels(self):
        # First scan to obtain deterministic contract ids
        run_cli("scan", "--project", str(self.proj), "--out", str(self.out))
        contracts = load(self.out / "static/contracts.json")["contracts"]
        row_c = next(c for c in contracts if c["component"] == "Row" and c["line"] == 30)
        cfg_dir = self.proj / ".a11y-audit"
        cfg_dir.mkdir(exist_ok=True)
        (cfg_dir / "contracts.json").write_text(json.dumps({
            "overrides": [{
                "id": row_c["id"], "status": "confirmed",
                "obligations": [{"facet": "name", "expect": {"type": "literal", "value": "消息中心，3 条未读新消息"},
                                 "basis": "人工确认"}],
            }]
        }, ensure_ascii=False), encoding="utf-8")
        (self.proj / ".a11y-audit.json").write_text(json.dumps({
            "labels": {"play": "播放按钮"},
            "label_pairs": {"isPlaying": {"true": "暂停播放", "false": "开始播放"}},
            "waivers": [{"rule": "A11Y-NAME-008", "file": "Index.ets", "reason": "测试豁免"}],
        }, ensure_ascii=False), encoding="utf-8")
        run_cli("scan", "--project", str(self.proj), "--out", str(self.out))
        contracts2 = load(self.out / "static/contracts.json")
        self.assertEqual(contracts2["overrides"]["applied"], 1)
        row_c2 = next(c for c in contracts2["contracts"] if c["line"] == 30 and c["component"] == "Row")
        self.assertEqual(row_c2["status"], "confirmed")
        findings = load(self.out / "static/current_findings.json")["findings"]
        n1 = next(f for f in findings if f["rule"] == "A11Y-NAME-001" and f["line"] == 30)
        self.assertEqual(n1["fix"]["params"]["label"], "消息中心，3 条未读新消息")
        self.assertTrue(n1["fix"]["params"]["label_source"].startswith("contract"))
        self.assertTrue(all(f["status"] == "waived" for f in findings if f["rule"] == "A11Y-NAME-008"))
        n6 = next(f for f in findings if f["rule"] == "A11Y-NAME-006" and f["line"] == 12)
        self.assertEqual(n6["fix"]["params"]["true_label"], "暂停播放")
        self.assertEqual(n6["fix"]["safety"], "safe")  # config pair + existing accessibilityText -> mechanical
        run_cli("fix", "--project", str(self.proj), "--out", str(self.out))
        fixes = load(self.out / "fixes/fixes.json")["findings"]
        dyn = next(p for p in fixes if p["rule"] == "A11Y-NAME-006" and p["line"] == 12)
        self.assertTrue(dyn["editable"])
        self.assertTrue(any("this.isPlaying ? '暂停播放' : '开始播放'" in e["replacement"] for e in dyn["edits"]))


class StaticCangjieFlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="a11y_cj_"))
        self.proj = self.tmp / "app"
        shutil.copytree(FIXTURES / "cangjie_app", self.proj)
        self.out = self.tmp / "out"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_cangjie_scan_and_fix(self):
        cp = run_cli("profile", "--project", str(self.proj), "--out", str(self.out))
        self.assertIn("Cangjie", cp.stdout)
        run_cli("scan", "--project", str(self.proj), "--out", str(self.out))
        ir = load(self.out / "static/ir.json")
        self.assertEqual(ir["stats"]["nodes"], 22)
        # builder region parsed separately
        self.assertTrue(any(n.get("scope", "").endswith("CardTitle") for n in ir["nodes"].values()))
        findings = load(self.out / "static/current_findings.json")["findings"]
        rules = [f["rule"] for f in findings]
        for expected in ("A11Y-NAME-001", "A11Y-NAME-002", "A11Y-NAME-004", "A11Y-NAME-006",
                         "A11Y-ROLE-001", "A11Y-LEVEL-001", "A11Y-GROUP-002", "A11Y-GROUP-004",
                         "A11Y-SIZE-001", "A11Y-FONT-001"):
            self.assertIn(expected, rules)
        # toggle detection through trailing-closure onClick
        play = next(n for n in ir["nodes"].values() if n["component"] == "Image" and n["line"] == 22)
        self.assertEqual(play["toggle_vars"], ["isPlaying"])
        self.assertTrue(play["click_like"])
        # config label pairs => safe dynamic patch in Cangjie if/else syntax
        (self.proj / ".a11y-audit.json").write_text(json.dumps({
            "label_pairs": {"isPlaying": {"true": "暂停", "false": "播放"}},
            "build_cmd": "true",
        }, ensure_ascii=False), encoding="utf-8")
        run_cli("scan", "--project", str(self.proj), "--out", str(self.out))
        run_cli("fix", "--project", str(self.proj), "--out", str(self.out), "--apply")
        src = self.proj / "entry/src/main/cangjie/index.cj"
        text = src.read_text(encoding="utf-8")
        self.assertIn('accessibilityText(if (this.isPlaying) { "暂停" } else { "播放" })', text)
        self.assertIn('Button("确定").accessibilityLevel("yes")', text)
        # apply review changes too, then verify (with build_cmd=true)
        run_cli("fix", "--project", str(self.proj), "--out", str(self.out), "--apply", "--include-review")
        text2 = src.read_text(encoding="utf-8")
        self.assertIn('.accessibilityText("消息中心 3 条未读")', text2)
        self.assertIn('.accessibilityText("手机号")', text2)
        run_cli("verify", "--project", str(self.proj), "--out", str(self.out))
        ver = load(self.out / "verification.json")
        self.assertGreaterEqual(ver["summary"]["resolved_static"], 5)
        self.assertEqual(ver["summary"]["new_static"], 0)
        self.assertTrue(ver["build"]["ok"])
        run_cli("report", "--project", str(self.proj), "--out", str(self.out))
        self.assertTrue((self.out / "report.md").exists())


class DynamicAnalysisTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="a11y_dyn_"))
        self.proj = self.tmp / "app"
        shutil.copytree(FIXTURES / "arkts_app", self.proj)
        self.out = self.tmp / "out"
        run_cli("scan", "--project", str(self.proj), "--out", str(self.out))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _node(self, typ, bounds, text="", clickable="false", desc="", key="", aid="", page="pages/Index",
              children=None, bundle="com.example.a11ydemo", long_clickable="false"):
        return {
            "attributes": {
                "type": typ, "bounds": bounds, "text": text, "description": desc, "hint": "",
                "clickable": clickable, "longClickable": long_clickable, "checkable": "false",
                "checked": "false", "selected": "false", "enabled": "true", "focused": "false",
                "scrollable": "false", "opacity": "1.000000", "key": key, "id": aid,
                "accessibilityId": aid, "pagePath": page, "bundleName": bundle,
                "originalText": text,
            },
            "children": children or [],
        }

    def _make_dynamic(self, subdir="dynamic", fixed=False):
        d = self.out / subdir
        (d / "step_000_baseline").mkdir(parents=True, exist_ok=True)
        (d / "step_001_打开设置").mkdir(parents=True, exist_ok=True)
        # baseline: app window with many runtime issues + reader floating window
        children = [
            # empty clickable Button -> DYN-NAME-001
            self._node("Button", "[100,200][300,300]", "", "true", aid="1"),
            # small clickable Image -> DYN-ROLE-001 + DYN-SIZE-001
            self._node("Image", "[10,10][40,40]", "播放", "true", aid="2"),
            # duplicate announcement: parent and child same text & overlapping bounds
            self._node("Row", "[100,400][900,520]", "消息中心", "false", aid="3", children=[
                self._node("Text", "[100,400][600,480]", "消息中心", "false", aid="4"),
            ]),
            # normal Button
            self._node("Button", "[100,700][400,900]", "提交", "true", aid="5"),
            # forbidden phrase
            self._node("Button", "[100,1000][500,1200]", "单指双击即可打开", "true", aid="6"),
        ]
        if fixed:
            children = [
                self._node("Button", "[100,150][300,300]", "确认", "true", aid="1"),
                self._node("Button", "[10,10][200,200]", "播放", "true", aid="2"),
                self._node("Row", "[100,400][900,520]", "", "false", aid="3", children=[
                    self._node("Text", "[100,400][600,480]", "消息中心", "false", aid="4"),
                ]),
                self._node("Button", "[100,700][400,900]", "提交", "true", aid="5"),
                self._node("Button", "[100,1000][500,1200]", "打开", "true", aid="6"),
            ]
        app_window = self._node("Column", "[0,0][1080,1920]", "", "false", page="pages/Index",
                                children=children, aid="0")
        floating = self._node("Row", "[300,1800][780,1880]", "", "false",
                              bundle="com.huawei.hms.floatingnavigation", page="", aid="99")
        a11y = [app_window, floating]
        # component tree: app root + an extra clickable node not present in a11y tree -> DYN-EXPOSE-001
        comp_extra = self._node("Button", "[600,1500][900,1700]", "未暴露按钮", "true", aid="77")
        comp = [self._node("Column", "[0,0][1080,1920]", "", "false", page="pages/Index",
                           children=children + ([] if fixed else [comp_extra]), aid="0")]
        for stem in ("step_000_baseline", "step_001_打开设置"):
            (d / stem / "a11y_tree.json").write_text(json.dumps(a11y, ensure_ascii=False), encoding="utf-8")
            (d / stem / "component_tree.json").write_text(json.dumps(comp, ensure_ascii=False), encoding="utf-8")
        plan = {
            "name": "打开设置页",
            "steps": [
                {"action": "click", "target": {"text": "设置", "type": "Button"}, "note": "点击底部「设置」",
                 "page": "设置页", "label": "打开设置"},
                {"action": "wait", "seconds": 0.1, "note": "等待页面加载"},
            ],
        }
        (d / "business_path.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        manifest = {
            "schema_version": "1.0", "started_at": "2026-01-01T00:00:00+08:00", "subdir": subdir,
            "device": {"device": "FAKE123", "targets": ["FAKE123"], "is_emulator": False},
            "bundle": "com.example.a11ydemo", "ability": "EntryAbility",
            "density": 3.0, "density_source": "config.density", "density_assumed": False,
            "density_effective": 3.0, "status": "ok",
            "path_plan": plan, "path_file": str(d / "business_path.json"),
            "steps": [
                {"index": 0, "label": "baseline", "kind": "baseline", "action": "capture", "success": True,
                 "snapshot": {"dir": "step_000_baseline", "component_tree": str(d / "step_000_baseline/component_tree.json"),
                              "a11y_tree": str(d / "step_000_baseline/a11y_tree.json"),
                              "page_paths": ["pages/Index"], "app_foreground": True,
                              "screen_reader": detect_screen_reader(a11y), "screen_size": [1080, 1920]}},
                {"index": 1, "action": "click", "note": "点击底部「设置」", "page": "设置页",
                 "label": "打开设置", "success": True, "execution": {"commands": ["hdc shell uitest uiInput click 200 1000"]},
                 "snapshot": {"dir": "step_001_打开设置", "component_tree": str(d / "step_001_打开设置/component_tree.json"),
                              "a11y_tree": str(d / "step_001_打开设置/a11y_tree.json"),
                              "page_paths": ["pages/Index"], "app_foreground": True,
                              "screen_reader": detect_screen_reader(a11y), "screen_size": [1080, 1920]}},
            ],
        }
        (d / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    def test_analyze_runtime_rules_and_verify_compare(self):
        self._make_dynamic("dynamic")
        cp = run_cli("analyze", "--project", str(self.proj), "--out", str(self.out))
        dyn = load(self.out / "dynamic/dynamic_findings.json")
        rules = {f["rule"] for f in dyn["findings"]}
        for r in ("A11Y-DYN-NAME-001", "A11Y-DYN-ROLE-001", "A11Y-DYN-SIZE-001", "A11Y-DYN-DUP-001",
                  "A11Y-DYN-NAME-002", "A11Y-DYN-EXPOSE-001"):
            self.assertIn(r, rules)
        # screen reader detection from floating window
        self.assertTrue(dyn["steps"][0]["screen_reader_active"])
        # source mapping: runtime button "未暴露按钮" not in IR, but duplicate/others maybe mapped
        self.assertTrue((self.out / "dynamic/baseline_dynamic.json").exists())
        merged = load(self.out / "findings.json")
        self.assertEqual(merged["mode"], "hybrid")
        self.assertGreater(len(merged["dynamic_findings"]), 0)

        # simulate after state (all runtime issues fixed) and compare
        self._make_dynamic("dynamic_after", fixed=True)
        run_cli("analyze", "--project", str(self.proj), "--out", str(self.out), "--subdir", "dynamic_after")
        after = load(self.out / "dynamic_after/dynamic_findings.json")
        baseline = load(self.out / "dynamic/baseline_dynamic.json")
        cmp = compare_findings(baseline["findings"], after["findings"])
        self.assertGreaterEqual(len(cmp["resolved"]), 5)
        self.assertEqual(len(cmp["new"]), 0)
        # baseline still has issues on second run (baseline preserved)
        self.assertGreater(len(load(self.out / "dynamic/dynamic_findings.json")["findings"]), 0)

    def test_analyze_failure_when_no_manifest(self):
        cp = run_cli("analyze", "--project", str(self.proj), "--out", str(self.out), expect=2)
        self.assertIn("Dynamic capture manifest not found", cp.stderr)

    def test_screen_reader_off_notes(self):
        self._make_dynamic("dynamic")
        # remove floating window
        for stem in ("step_000_baseline", "step_001_打开设置"):
            p = self.out / "dynamic" / stem / "a11y_tree.json"
            data = json.loads(p.read_text(encoding="utf-8"))
            data = [w for w in data if w["attributes"].get("bundleName") != "com.huawei.hms.floatingnavigation"]
            p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        run_cli("analyze", "--project", str(self.proj), "--out", str(self.out))
        dyn = load(self.out / "dynamic/dynamic_findings.json")
        self.assertFalse(dyn["steps"][0]["screen_reader_active"])
        self.assertTrue(any("No floating navigation window" in n for n in dyn["notes"]))


class UnitHelpersTest(unittest.TestCase):
    def test_flatten_filter_and_bounds(self):
        tree = [
            {"attributes": {"type": "root", "bundleName": "app.a", "bounds": "[0,0][100,100]", "clickable": "false"},
             "children": [{"attributes": {"type": "Button", "bounds": "[10,10][60,60]", "text": "OK", "clickable": "true"},
                           "children": []}]},
            {"attributes": {"type": "root", "bundleName": "other.b"}, "children": []},
        ]
        nodes = flatten_tree(tree, "app.a")
        self.assertEqual([n["type"] for n in nodes], ["root", "Button"])
        n = normalize_runtime_node(nodes[1])
        self.assertEqual(n["center"], [35, 35])
        self.assertEqual(n["size"], [50, 50])
        self.assertTrue(n["clickable"])
        self.assertEqual(detect_screen_reader(tree)["screen_reader_active"], False)

    def test_compare_findings_multiset(self):
        before = [
            {"rule": "R1", "fingerprint": "R1|a#0", "status": "open", "file": "a", "line": 1, "severity": "critical"},
            {"rule": "R2", "fingerprint": "R2|a#0", "status": "open", "file": "a", "line": 2, "severity": "minor"},
            {"rule": "R3", "fingerprint": "R3|a#0", "status": "waived", "file": "a", "line": 3, "severity": "minor"},
        ]
        after = [
            {"rule": "R2", "fingerprint": "R2|a#0", "status": "open", "file": "a", "line": 2, "severity": "minor"},
            {"rule": "R4", "fingerprint": "R4|a#0", "status": "open", "file": "a", "line": 9, "severity": "minor"},
        ]
        cmp = compare_findings(before, after)
        self.assertEqual([x["rule"] for x in cmp["resolved"]], ["R1"])
        self.assertEqual([x["rule"] for x in cmp["remaining"]], ["R2"])
        self.assertEqual([x["rule"] for x in cmp["new"]], ["R4"])




class AdvancedStaticFlowTest(unittest.TestCase):
    """Covers v2 features: new rules, inline suppression, severity/disable config,
    navigation graph, contract conformance, semantic diff, selective apply, rollback,
    explain, HTML/SARIF exports."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="a11y_adv_"))
        self.proj = self.tmp / "app"
        shutil.copytree(FIXTURES / "advanced_app", self.proj)
        self.out = self.tmp / "out"
        (self.proj / ".a11y-audit.json").write_text(json.dumps({
            "severity_overrides": {"A11Y-NAME-009": "serious"},
            "disabled_rules": ["A11Y-FONT-001"],
        }, ensure_ascii=False), encoding="utf-8")
        run_cli("profile", "--project", str(self.proj), "--out", str(self.out))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _scan(self):
        run_cli("scan", "--project", str(self.proj), "--out", str(self.out))
        return load(self.out / "static/current_findings.json")["findings"]

    def test_advanced_scan_rules_config_graph_conformance(self):
        findings = self._scan()
        by_rule = {}
        for f in findings:
            by_rule.setdefault(f["rule"], []).append(f)
        # new static rules
        n9 = by_rule["A11Y-NAME-009"][0]
        self.assertEqual(n9["severity"], "serious")  # severity override applied
        self.assertEqual(n9["line"], 12)
        self.assertEqual(n9["fix"]["type"], "replace_label_literal")
        self.assertEqual(n9["fix"]["params"]["new"], "提交")
        n10 = by_rule["A11Y-NAME-010"][0]
        self.assertEqual(n10["fix"]["type"], "remove_description")
        self.assertEqual(n10["fix"]["safety"], "safe")
        self.assertTrue(any(f["line"] == 23 for f in by_rule["A11Y-ROLE-002"]))
        self.assertTrue(any(f["line"] == 31 for f in by_rule["A11Y-CUSTOM-001"]))
        prog = by_rule["A11Y-PROGRESS-001"][0]
        self.assertEqual(prog["fix"]["params"]["label"], "Loading")
        self.assertTrue(any(f["line"] == 42 for f in by_rule["A11Y-FONT-002"]))
        # disabled rule produces no finding + stats record it
        self.assertNotIn("A11Y-FONT-001", by_rule)
        model = load(self.out / "static/current_findings.json")
        self.assertIn("A11Y-FONT-001", model["stats"]["disabled_rules"])
        self.assertGreaterEqual(model["stats"]["skipped_by_disabled_rules"], 1)
        # inline suppression
        img = by_rule["A11Y-NAME-002"][0]
        self.assertEqual(img["status"], "waived")
        self.assertEqual(img["waiver"]["by"], "inline")
        self.assertIn("装饰性背景图", img["waiver"]["reason"])
        # IR identifiers + navigation targets
        ir = load(self.out / "static/ir.json")
        next_btn = next(n for n in ir["nodes"].values() if n["component"] == "Button" and n.get("identifiers", {}).get("id") == "next_btn")
        self.assertIn("pages/Settings", next_btn["navigation_targets"])
        # navigation graph
        graph = load(self.out / "static/navigation_graph.json")
        self.assertEqual(graph["entry_guess"], "pages/Index")
        self.assertIn("pages/Orphan", graph["unreachable_registered_pages"])
        self.assertEqual(graph["summary"]["edges"], 2)
        self.assertIn("pages/Settings", {e["to"] for e in graph["edges"]})
        # contract conformance + baseline IR
        conf = load(self.out / "static/contract_conformance.json")
        self.assertGreater(conf["summary"]["obligations"], 10)
        self.assertIn("unmet", conf["summary"])
        self.assertTrue((self.out / "static/baseline_ir.json").exists())

    def test_safe_fix_verify_semantic_diff_and_exports(self):
        self._scan()
        run_cli("fix", "--project", str(self.proj), "--out", str(self.out), "--apply")
        src = self.proj / "entry/src/main/ets/pages/Index.ets"
        text = src.read_text(encoding="utf-8")
        self.assertNotIn(".accessibilityDescription('保存')", text)
        self.assertIn(".accessibilityText('发送')", text)  # review not auto-applied
        run_cli("verify", "--project", str(self.proj), "--out", str(self.out))
        ver = load(self.out / "verification.json")
        self.assertEqual(ver["summary"]["resolved_static"], 1)
        self.assertEqual(ver["summary"]["new_static"], 0)
        self.assertGreaterEqual(ver["semantic_diff"]["a11y_related_changed"], 1)
        sd = load(self.out / "semantic_diff.json")
        ch = next(c for c in sd["changed"] if c["line"] == 17)
        fields = {x["field"] for x in ch["changes"]}
        self.assertIn("accessibilityDescription", fields)
        # report + exports
        run_cli("report", "--project", str(self.proj), "--out", str(self.out))
        rep = (self.out / "report.md").read_text(encoding="utf-8")
        for needle in ("Page Navigation Graph", "Contract Conformance Matrix", "Weighted remediation score", "Semantic Changes (Semantic IR Diff)", "report.html", "report.sarif"):
            self.assertIn(needle, rep)
        html_doc = (self.out / "report.html").read_text(encoding="utf-8")
        self.assertIn("data-sev=", html_doc)
        self.assertIn("Semantic Contracts and Conformance", html_doc)
        sarif = load(self.out / "report.sarif")
        self.assertEqual(sarif["version"], "2.1.0")
        self.assertGreater(len(sarif["runs"][0]["results"]), 5)
        self.assertTrue(any(r["ruleId"] == "A11Y-NAME-009" for r in sarif["runs"][0]["results"]))
        rj = load(self.out / "report.json")
        self.assertIn("weighted_remediation_score", rj["metrics"])
        self.assertGreater(rj["contract_conformance"]["obligations"], 0)
        self.assertEqual(rj["artifacts"]["report_html"], "report.html")
        self.assertTrue((self.out / "report.html").exists())

    def test_selective_apply_explain_and_rollback(self):
        self._scan()
        run_cli("fix", "--project", str(self.proj), "--out", str(self.out))  # dry-run plan for explain edits
        cp = run_cli("explain", "A11Y-NAME-009", "--project", str(self.proj), "--out", str(self.out))
        self.assertIn("Fix candidate", cp.stdout)
        self.assertIn("replace_arg", cp.stdout)
        self.assertIn("IR node", cp.stdout)
        # selective review apply: only NAME-009
        run_cli("fix", "--project", str(self.proj), "--out", str(self.out),
                "--apply", "--include-review", "--rule", "A11Y-NAME-009")
        src = self.proj / "entry/src/main/ets/pages/Index.ets"
        text = src.read_text(encoding="utf-8")
        self.assertIn(".accessibilityText('提交')", text)
        self.assertNotIn(".accessibilityText('发送')", text)
        # LoadingProgress (also review-editable) must NOT have been touched
        self.assertNotIn("LoadingProgress()\n        .width(40)\n        .height(40)\n        .accessibilityText", text)
        self.assertIn(".accessibilityText('保存')", text)  # safe item not applied because filtered by rule
        # rollback restores the file
        run_cli("rollback", "--project", str(self.proj), "--out", str(self.out))
        text2 = src.read_text(encoding="utf-8")
        self.assertIn(".accessibilityText('发送')", text2)
        self.assertTrue((self.out / "fixes/rollbacks.json").exists())


class NewDynamicRulesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="a11y_dyn2_"))
        self.proj = self.tmp / "app"
        shutil.copytree(FIXTURES / "arkts_app", self.proj)
        self.out = self.tmp / "out"
        run_cli("scan", "--project", str(self.proj), "--out", str(self.out))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _node(self, typ, bounds, text="", clickable="false", desc="", original=None, aid=""):
        return {
            "attributes": {
                "type": typ, "bounds": bounds, "text": text, "description": desc, "hint": "",
                "originalText": original if original is not None else text,
                "clickable": clickable, "longClickable": "false", "checkable": "false",
                "checked": "false", "selected": "false", "enabled": "true", "focused": "false",
                "scrollable": "false", "opacity": "1.000000", "key": "", "id": aid,
                "accessibilityId": aid, "pagePath": "pages/Index", "bundleName": "com.example.a11ydemo",
            },
            "children": [],
        }

    def test_overlap_ambiguous_description_only_label_in_name(self):
        d = self.out / "dynamic"
        stem = "step_000_baseline"
        (d / stem).mkdir(parents=True, exist_ok=True)
        children = [
            # overlapping clickables
            self._node("Button", "[100,100][300,250]", "保存", "true", aid="1"),
            self._node("Button", "[150,150][350,300]", "取消", "true", aid="2"),
            # same name, non-overlapping, no descriptions -> ambiguous
            self._node("Button", "[50,400][250,550]", "删除", "true", aid="3"),
            self._node("Button", "[300,400][500,550]", "删除", "true", aid="4"),
            # description-only (no text) -> DYN-NAME-003
            self._node("Button", "[50,700][250,850]", "", "true", desc="仅说明", aid="5"),
            # visible 提交 but spoken 发送 -> DYN-NAME-004
            self._node("Button", "[50,900][250,1050]", "发送", "true", original="提交", aid="6"),
        ]
        window = self._node("Column", "[0,0][1080,1920]", "", "false", aid="0")
        window["children"] = children
        (d / stem / "a11y_tree.json").write_text(json.dumps([window], ensure_ascii=False), encoding="utf-8")
        (d / stem / "component_tree.json").write_text(json.dumps([window], ensure_ascii=False), encoding="utf-8")
        manifest = {
            "schema_version": "1.0", "subdir": "dynamic",
            "device": {"device": "FAKE", "targets": ["FAKE"]}, "bundle": "com.example.a11ydemo",
            "ability": "EntryAbility", "density": 3.0, "density_source": "config.density",
            "density_assumed": False, "density_effective": 3.0, "status": "ok",
            "path_plan": {"name": "synthetic", "steps": []},
            "steps": [{"index": 0, "label": "baseline", "action": "capture", "success": True,
                       "snapshot": {"dir": stem, "component_tree": str(d / stem / "component_tree.json"),
                                    "a11y_tree": str(d / stem / "a11y_tree.json"),
                                    "page_paths": ["pages/Index"], "app_foreground": True,
                                    "screen_size": [1080, 1920]}}],
        }
        (d / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        run_cli("analyze", "--project", str(self.proj), "--out", str(self.out))
        dyn = load(self.out / "dynamic/dynamic_findings.json")
        rules = {f["rule"] for f in dyn["findings"]}
        for r in ("A11Y-DYN-OVERLAP-001", "A11Y-DYN-AMBIGUOUS-001", "A11Y-DYN-NAME-003", "A11Y-DYN-NAME-004"):
            self.assertIn(r, rules, f"missing {r}; got {sorted(rules)}")
        amb = next(f for f in dyn["findings"] if f["rule"] == "A11Y-DYN-AMBIGUOUS-001")
        self.assertIn("删除", amb["message"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
