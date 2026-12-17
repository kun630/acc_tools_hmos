"""Project profiling: language, HarmonyOS SDK, API version, hdc, capabilities."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .util import now_iso, rel_posix, save_json, load_json

SKIP_DIRS = {
    ".git", ".svn", ".hg", "node_modules", "oh_modules", "build", ".hvigor",
    "oh-package", "dist", "out", ".idea", ".preview", ".cxx", "a11y_audit_output",
    "__pycache__", ".a11y-audit",
}

CONFIG_NAMES = (".a11y-audit.json", "a11y-audit.config.json")


def strip_json5(text: str) -> str:
    """Best-effort JSON5 -> JSON: strip // and /* */ comments, trailing commas, quote bare keys."""
    out = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in "\"'":
            q = c
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == q:
                    j += 1
                    break
                j += 1
            lit = text[i:j]
            if q == "'":
                lit = '"' + lit[1:-1].replace('"', '\\"').replace("\\'", "'") + '"'
            out.append(lit)
            i = j
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            nl = text.find("\n", i)
            i = n if nl == -1 else nl
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue
        out.append(c)
        i += 1
    s = "".join(out)
    s = re.sub(r",(\s*[}\]])", r"\1", s)
    s = re.sub(r'([{,]\s*)([A-Za-z_$][\w$]*)(\s*:)', r'\1"\2"\3', s)
    return s


def parse_json5(path: Path) -> Optional[Dict[str, Any]]:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    try:
        obj = json.loads(strip_json5(raw))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def find_project_root(path: Path) -> Path:
    p = path.resolve()
    if p.is_file():
        p = p.parent
    for cand in [p] + list(p.parents):
        if (cand / "AppScope").is_dir() or (cand / "build-profile.json5").is_file():
            return cand
    return p


def load_config(project: Path, explicit: Optional[str] = None) -> Dict[str, Any]:
    cfg_path = Path(explicit) if explicit else None
    if cfg_path and cfg_path.is_file():
        return load_json(cfg_path, {}) or {}
    for name in CONFIG_NAMES:
        p = project / name
        if p.is_file():
            return load_json(p, {}) or {}
    return {}


def _walk_sources(project: Path) -> Dict[str, List[str]]:
    result = {"arkts": [], "cangjie": [], "other_ui": []}
    for root, dirs, files in os.walk(project):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in files:
            p = Path(root) / fn
            rel = rel_posix(p, project)
            if fn.endswith(".ets"):
                result["arkts"].append(rel)
            elif fn.endswith(".cj"):
                result["cangjie"].append(rel)
            elif fn.endswith(".ts") and ("/pages/" in "/" + rel or "/views/" in "/" + rel):
                result["other_ui"].append(rel)
    for k in result:
        result[k].sort()
    return result


def _detect_api_version(project: Path, sdk_path: Optional[Path] = None) -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "compatible": None, "compile": None, "target": None,
        "api_version": None, "raw": {}, "source": None,
    }
    bp = project / "build-profile.json5"
    if bp.is_file():
        raw = bp.read_text(encoding="utf-8", errors="replace")
        for key in ("compatibleSdkVersion", "compileSdkVersion", "targetSdkVersion", "runtimeOS"):
            m = re.search(rf'["\']?{key}["\']?\s*:\s*["\']?([^"\'\n,}}]+)', raw)
            if m:
                info["raw"][key] = m.group(1).strip()
        for key, dst in (("compatibleSdkVersion", "compatible"), ("compileSdkVersion", "compile"),
                         ("targetSdkVersion", "target")):
            v = info["raw"].get(key)
            if v:
                info[dst] = v
                m = re.search(r"\((\d+)\)", v) or re.search(r"(\d+)$", v)
                if m and info["api_version"] is None:
                    info["api_version"] = int(m.group(1))
                    info["source"] = f"build-profile.json5:{key}"
    # SDK's own package metadata as fallback/supplement
    sdk_meta = _sdk_package_meta(sdk_path) if sdk_path else []
    info["sdk_packages"] = sdk_meta
    if info["api_version"] is None:
        for meta in sdk_meta:
            av = meta.get("apiVersion")
            if isinstance(av, int) and av > 0:
                info["api_version"] = av
                info["source"] = f"sdk:{meta.get('_path')}"
                break
    return info


def _sdk_package_meta(sdk_path: Optional[Path]) -> List[Dict[str, Any]]:
    metas: List[Dict[str, Any]] = []
    if not sdk_path or not sdk_path.exists():
        return metas
    candidates = []
    for pattern in ("default/openharmony/ets/oh-uni-package.json", "default/hms/ets/oh-uni-package.json",
                    "*/ets/oh-uni-package.json", "*/openharmony/ets/oh-uni-package.json",
                    "openharmony/ets/oh-uni-package.json", "hms/ets/oh-uni-package.json"):
        candidates.extend(sdk_path.glob(pattern))
    seen = set()
    for p in candidates[:20]:
        if p in seen:
            continue
        seen.add(p)
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(obj, dict):
            small = {k: obj.get(k) for k in ("name", "version", "apiVersion", "displayName", "path") if k in obj}
            small["_path"] = rel_posix(p, sdk_path.parent)
            metas.append(small)
    return metas


def _candidate_sdk_paths(project: Path, config: Dict[str, Any], explicit: Optional[str]) -> List[Path]:
    cands: List[Path] = []
    if explicit:
        cands.append(Path(explicit).expanduser())
    if config.get("sdk_path"):
        cands.append(Path(str(config["sdk_path"])).expanduser())
    # local.properties
    lp = project / "local.properties"
    if lp.is_file():
        m = re.search(r"sdk\.dir\s*=\s*(.+)", lp.read_text(encoding="utf-8", errors="replace"))
        if m:
            cands.append(Path(m.group(1).strip()).expanduser())
    for env in ("DEVECO_SDK_HOME", "HARMONYOS_SDK_HOME", "HOS_SDK_HOME", "OHOS_SDK_HOME", "OHOS_BASE_SDK_HOME"):
        v = os.environ.get(env)
        if v:
            cands.append(Path(v).expanduser())
    home = Path.home()
    cands.extend([
        Path("/Applications/DevEco-Studio.app/Contents/sdk"),
        home / "Library/Huawei/Sdk",
        home / "Library/OpenHarmony/Sdk",
        home / "Huawei/Sdk",
        home / "OpenHarmony/Sdk",
        home / ".ohos/sdk",
    ])
    return cands


def _detect_sdk(project: Path, config: Dict[str, Any], explicit: Optional[str]) -> Dict[str, Any]:
    tried = []
    for c in _candidate_sdk_paths(project, config, explicit):
        tried.append(str(c))
        if c.exists() and c.is_dir():
            return {"path": str(c), "found": True, "candidates_tried": tried}
    return {"path": None, "found": False, "candidates_tried": tried}


def _detect_hdc(config: Dict[str, Any], sdk_path: Optional[Path], explicit: Optional[str]) -> Dict[str, Any]:
    cands: List[Path] = []
    if explicit:
        cands.append(Path(explicit).expanduser())
    if config.get("hdc_path"):
        cands.append(Path(str(config["hdc_path"])).expanduser())
    w = shutil.which("hdc")
    if w:
        cands.append(Path(w))
    if sdk_path:
        for sub in ("default/openharmony/toolchains/hdc", "toolchains/hdc", "openharmony/toolchains/hdc",
                    "default/hms/toolchains/hdc"):
            cands.append(sdk_path / sub)
    cands.extend([
        Path("/Applications/DevEco-Studio.app/Contents/sdk/default/openharmony/toolchains/hdc"),
        Path.home() / "Library/Huawei/Sdk/default/openharmony/toolchains/hdc",
    ])
    for c in cands:
        if c.exists() and c.is_file():
            res = {"path": str(c), "found": True}
            try:
                cp = subprocess.run([str(c), "-v"], capture_output=True, text=True, timeout=8)
                res["version"] = (cp.stdout or cp.stderr).strip().splitlines()[0] if (cp.stdout or cp.stderr).strip() else ""
            except Exception as e:  # noqa: BLE001
                res["version"] = f"unknown ({e})"
            return res
    return {"path": None, "found": False, "version": None}

def _run_short(cmd: List[str], timeout: int = 8) -> Optional[str]:
    try:
        cp = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        out = (cp.stdout or "").strip() or (cp.stderr or "").strip()
        return out.splitlines()[0] if out else ""
    except Exception:
        return None


def _detect_toolchains(project: Path) -> Dict[str, Any]:
    tc: Dict[str, Any] = {}
    for name, cand in (
        ("hvigorw", [project / "hvigorw", project / "hvigorw.bat"]),
        ("cjpm", [shutil.which("cjpm") and Path(shutil.which("cjpm"))]),
        ("cjc", [shutil.which("cjc") and Path(shutil.which("cjc"))]),
    ):
        found = next((p for p in cand if p and Path(p).exists()), None)
        tc[name] = {"path": str(found) if found else None, "found": bool(found)}
    if tc["cjc"]["found"]:
        v = _run_short([tc["cjc"]["path"], "--version"])
        if v:
            tc["cjc"]["version"] = v
    if tc["cjpm"]["found"]:
        v = _run_short([tc["cjpm"]["path"], "--version"])
        if v:
            tc["cjpm"]["version"] = v
    for env in ("CANGJIE_HOME", "CANGJIE_SDK_HOME"):
        if os.environ.get(env):
            tc.setdefault("env", {})[env] = os.environ[env]
    cjpm_tomls = [rel_posix(p, project) for p in project.glob("*/cjpm.toml")] + \
                 [rel_posix(p, project) for p in project.glob("cjpm.toml")]
    tc["cjpm_toml_files"] = sorted(set(cjpm_tomls))
    return tc


ATTR_KEYS = (
    ("accessibilityText", "arkts_accessibilityText"),
    ("accessibilityDescription", "arkts_accessibilityDescription"),
    ("accessibilityLevel", "arkts_accessibilityLevel"),
    ("accessibilityGroup", "arkts_accessibilityGroup"),
    ("accessibilityVirtualNode", "arkts_accessibilityVirtualNode"),
    ("accessibilityRole", "arkts_accessibilityRole"),
    ("accessibilityChecked", "arkts_accessibilityChecked"),
    ("accessibilitySelected", "arkts_accessibilitySelected"),
    ("accessibilityStateDescription", "arkts_accessibilityStateDescription"),
    ("accessibilityTextHint", "arkts_accessibilityTextHint"),
)


def _parse_since(raw: str) -> Optional[float]:
    parts = raw.split(".")
    try:
        major = int(parts[0])
        minor = int(parts[1]) if len(parts) > 1 else 0
        return major + minor / 100.0
    except (ValueError, IndexError):
        return None


def _grep_sdk_capabilities(sdk_path: Optional[Path], api: Optional[int]) -> Dict[str, Any]:
    """Search ArkTS component .d.ts for accessibility attributes and their `@since` levels.

    A capability is True only when the SDK declares the attribute AND the project's
    API level is >= the minimum `@since` of the declaration (if both are known).
    """
    caps: Dict[str, Any] = {}
    if not sdk_path or not sdk_path.exists():
        return caps
    dts_files: List[Path] = []
    for pattern in ("default/openharmony/ets/component/common.d.ts", "default/openharmony/ets/component/*.d.ts",
                    "openharmony/ets/component/common.d.ts", "*/ets/component/common.d.ts"):
        dts_files.extend(sdk_path.glob(pattern))
    dts_files = list(dict.fromkeys(dts_files))
    if not dts_files:
        return caps
    blob_parts = []
    for p in dts_files:
        try:
            blob_parts.append(p.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    blob = "\n".join(blob_parts)
    for attr, key in ATTR_KEYS:
        occurrences = list(re.finditer(rf"^\s*{attr}\s*\(", blob, re.M))
        if not occurrences:
            caps[key] = None
            continue
        sinces: List[float] = []
        for m in occurrences:
            cstart = blob.rfind("/**", 0, m.start())
            cend = blob.rfind("*/", 0, m.start())
            if cstart != -1 and cend != -1 and cstart < cend and len(blob[cend + 2:m.start()].strip()) < 60:
                comment = blob[cstart:cend]
                for sv in re.findall(r"@since\s+([0-9]+(?:\.[0-9]+)*)", comment):
                    v = _parse_since(sv)
                    if v is not None:
                        sinces.append(v)
        min_since = min(sinces) if sinces else None
        caps[key + "_in_sdk"] = True
        if min_since is not None:
            caps[key + "_since"] = min_since
        if api is not None and min_since is not None:
            caps[key] = (float(api) + 1e-9) >= min_since
        else:
            caps[key] = True if api is None else (min_since is None or (float(api) + 1e-9) >= min_since)
    caps["_source"] = "sdk d.ts scan (version-aware @since)"
    return caps


def _parse_module_json5(project: Path) -> List[Dict[str, Any]]:
    mods: List[Dict[str, Any]] = []
    patterns = ["*/src/main/module.json5", "src/main/module.json5", "*/*/src/main/module.json5"]
    seen = set()
    for pat in patterns:
        for p in project.glob(pat):
            if p in seen:
                continue
            seen.add(p)
            obj = parse_json5(p) or {}
            mod = obj.get("module", {}) if isinstance(obj, dict) else {}
            abilities = []
            for a in mod.get("abilities", []) or []:
                if isinstance(a, dict) and a.get("name"):
                    abilities.append(a.get("name"))
            mods.append({
                "module_json5": rel_posix(p, project),
                "name": mod.get("name"),
                "type": mod.get("type", "entry"),
                "mainElement": mod.get("mainElement"),
                "abilities": abilities,
                "pages": mod.get("pages"),
            })
    return mods


def build_profile(project_dir: str, explicit_sdk: Optional[str] = None, explicit_hdc: Optional[str] = None,
                  out: Optional[str] = None, config_path: Optional[str] = None) -> Dict[str, Any]:
    project = find_project_root(Path(project_dir))
    config = load_config(project, config_path)
    sources = _walk_sources(project)
    has_arkts = bool(sources["arkts"] or sources["other_ui"])
    has_cj = bool(sources["cangjie"])
    if has_arkts and has_cj:
        language = "mixed"
    elif has_cj:
        language = "cangjie"
    elif has_arkts:
        language = "arkts"
    else:
        language = "unknown"

    app_cfg = parse_json5(project / "AppScope/app.json5") or {}
    app = app_cfg.get("app", {}) if isinstance(app_cfg, dict) else {}
    modules = _parse_module_json5(project)
    entry = next((m for m in modules if m.get("type") == "entry"), modules[0] if modules else None)

    sdk = _detect_sdk(project, config, explicit_sdk)
    sdk_path = Path(sdk["path"]) if sdk.get("path") else None
    version = _detect_api_version(project, sdk_path)
    hdc = _detect_hdc(config, sdk_path, explicit_hdc)
    toolchains = _detect_toolchains(project)

    api = version.get("api_version")
    caps = _grep_sdk_capabilities(sdk_path, api)
    caps["api_version"] = api
    if caps.get("_source") != "sdk d.ts scan (version-aware @since)" and language in ("arkts", "mixed"):
        # Fall back to documented API levels when SDK typings are unavailable.
        caps["arkts_accessibilityText"] = True if (api is None or api >= 9) else False
        caps["arkts_accessibilityDescription"] = True if (api is None or api >= 9) else False
        caps["arkts_accessibilityLevel"] = True if (api is None or api >= 9) else False
        caps["arkts_accessibilityGroup"] = True if (api is None or api >= 9) else False
        caps["arkts_accessibilityVirtualNode"] = True if (api is None or api >= 11) else False
        for k in ("arkts_accessibilityRole", "arkts_accessibilityChecked", "arkts_accessibilitySelected",
                  "arkts_accessibilityStateDescription", "arkts_accessibilityTextHint"):
            caps[k] = None  # unverified; prefer semantic component
        caps["_source"] = "documented fallback"
    if language in ("cangjie", "mixed"):
        # Cangjie universal accessibility attributes: docs state minimum API version 19.
        cj_ok = True if api is None else api >= 19
        caps["cangjie_a11y_attrs"] = cj_ok
        caps["cangjie_min_api"] = 19
        if api is not None and api < 19:
            caps["cangjie_note"] = f"Project API {api} is below the documented minimum API 19 for Cangjie accessibility attributes; verify availability in the SDK before applying fixes."
    if language == "cangjie":
        caps["recommended_role_strategy"] = "prefer_semantic_component"
    else:
        caps["recommended_role_strategy"] = (
            "role_attr_supported" if caps.get("arkts_accessibilityRole") is True else "prefer_semantic_component"
        )

    # Optional device probe (never fails hard)
    device = {"targets": [], "probed": False}
    if hdc.get("found"):
        out_t = _run_short([hdc["path"], "list", "targets"], timeout=6)
        if out_t is not None:
            targets = [t.strip() for t in out_t.splitlines() if t.strip() and "Empty" not in t]
            device = {"targets": targets, "probed": True}
            if "127.0.0.1" in out_t:
                device["emulator_hint"] = "Detected a 127.0.0.1:<port> target; for emulators run `hdc tconn 127.0.0.1:<port>` first"

    profile = {
        "schema_version": "1.0",
        "generated_at": now_iso(),
        "project_root": str(project),
        "language": language,
        "sources": {
            "arkts_files": len(sources["arkts"]),
            "cangjie_files": len(sources["cangjie"]),
            "other_ts_ui_files": len(sources["other_ui"]),
        },
        "bundle_name": app.get("bundleName"),
        "version_name": app.get("versionName"),
        "version_code": app.get("versionCode"),
        "modules": modules,
        "entry": entry,
        "sdk": {**sdk, "version": version, "hdc": hdc},
        "api_version": api,
        "api_version_source": version.get("source"),
        "compatible_sdk_version": version.get("compatible"),
        "compile_sdk_version": version.get("compile"),
        "target_sdk_version": version.get("target"),
        "runtime_os": version.get("raw", {}).get("runtimeOS"),
        "capabilities": caps,
        "toolchains": toolchains,
        "device": device,
        "config": {
            "mode": config.get("mode"),
            "min_touch_target_vp": config.get("min_touch_target_vp", 48),
            "density": config.get("density"),
            "labels": config.get("labels", {}),
            "label_pairs": config.get("label_pairs", {}),
            "explicit_labels": config.get("explicit_labels", {}),
            "build_cmd": config.get("build_cmd"),
            "contracts_path": config.get("contracts_path"),
            "severity_overrides": config.get("severity_overrides", {}),
            "disabled_rules": config.get("disabled_rules", []),
            "waivers": config.get("waivers", []),
            "device": config.get("device"),
            "bundle": config.get("bundle"),
            "ability": config.get("ability"),
            "hdc_path": config.get("hdc_path"),
            "sdk_path": config.get("sdk_path"),
        },
    }
    if out:
        save_json(Path(out) / "profile.json", profile)
    return profile


def profile_brief(profile: Dict[str, Any]) -> str:
    lang = {"arkts": "ArkTS", "cangjie": "Cangjie", "mixed": "ArkTS + Cangjie (mixed)", "unknown": "Unknown"}.get(
        profile.get("language"), profile.get("language"))
    api = profile.get("api_version")
    lines = [
        f"Project root: {profile.get('project_root')}",
        f"Language: {lang} (ArkTS {profile['sources']['arkts_files']} / Cangjie {profile['sources']['cangjie_files']} files)",
        f"bundleName: {profile.get('bundle_name')}",
        f"API version: {api if api is not None else 'unknown'} (source: {profile.get('api_version_source') or 'unknown'})",
        f"Compatible SDK: {profile.get('compatible_sdk_version')} / Compile SDK: {profile.get('compile_sdk_version')}",
        f"SDK path: {profile['sdk'].get('path') or 'not found'}",
        f"hdc: {profile['sdk']['hdc'].get('path') or 'not found'} {profile['sdk']['hdc'].get('version') or ''}".rstrip(),
        f"Devices: {', '.join(profile.get('device', {}).get('targets', [])) or 'none detected'}",
        f"Capabilities: {json.dumps({k: v for k, v in profile.get('capabilities', {}).items() if k != '_source'}, ensure_ascii=False)}",
    ]
    return "\n".join(lines)
