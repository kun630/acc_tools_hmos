# 02 · Project Profile, Language Detection, Versions and SDK Compatibility

Implementation: `scripts/a11y_engine/profile.py`; output: `profile.json`; command: `profile`.

## 1. Language Detection

| Result | Basis |
|---|---|
| `arkts` | `.ets` files exist (or `.ts` under `pages/views`), no `.cj` |
| `cangjie` | `.cj` files exist, no `.ets` |
| `mixed` | Both `.ets` and `.cj` exist |
| `unknown` | Neither exists; check the project path |

Excluded: `.git`, `node_modules`, `oh_modules`, `build`, `.hvigor`, `oh-package`, `dist`, `out`, `.idea`, `.preview`, `.cxx`, `a11y_audit_output`, `.a11y-audit`, etc.

Cangjie projects usually live in `entry/src/main/cangjie/*.cj` with `entry/cjpm.toml`; ArkTS in `entry/src/main/ets/**/*.ets`. Mixed projects may combine ArkTS pages and Cangjie pages/components; the engine picks parsers by extension.

## 2. App and Module Info

- `AppScope/app.json5` (tolerant JSON5 parse): `bundleName`, `versionName`, `versionCode`.
- `*/src/main/module.json5` and `src/main/module.json5`: module `name/type/mainElement/abilities/pages`. The `entry` module's `mainElement` or first Ability is used for `aa start -a <ability> -b <bundle>`.
- Config overrides: `.a11y-audit.json` `bundle`, `ability`, `device`.

## 3. API Version and SDK Detection

### 3.1 Version source priority
1. `compatibleSdkVersion` / `compileSdkVersion` / `targetSdkVersion` in `build-profile.json5`, e.g. `"5.0.0(12)"` or `"6.0.0(20)"` → the number in parentheses (or trailing number) is the API level. `api_version` takes the first parsed `compatibleSdkVersion`; `source` records the key.
2. Otherwise, `apiVersion` from SDK `**/ets/oh-uni-package.json`.
3. Otherwise: `api_version=null`, conservative fallback (3.3), reported as "unknown".

`profile.json` keeps raw strings for `compatible_sdk_version`, `compile_sdk_version`, `target_sdk_version`, `runtime_os`.

### 3.2 SDK / hdc / toolchain search order
- Explicit CLI `--sdk` / `--hdc` (highest priority);
- `.a11y-audit.json` `sdk_path` / `hdc_path`;
- `local.properties` `sdk.dir`;
- Env vars: `DEVECO_SDK_HOME`, `HARMONYOS_SDK_HOME`, `HOS_SDK_HOME`, `OHOS_SDK_HOME`, `OHOS_BASE_SDK_HOME`;
- Common paths: `/Applications/DevEco-Studio.app/Contents/sdk`, `~/Library/Huawei/Sdk`, `~/Library/OpenHarmony/Sdk`, `~/Huawei/Sdk`, `~/OpenHarmony/Sdk`, `~/.ohos/sdk`;
- `hdc` also searched via `PATH`, SDK `default/openharmony/toolchains/hdc`, etc., with `hdc -v` recorded (probe only, no device changes).
- Toolchains recorded: `hvigorw` (project), `cjpm`/`cjc` (PATH and `CANGJIE_HOME`/`CANGJIE_SDK_HOME`), and per-module `cjpm.toml` paths.

### 3.3 ArkTS accessibility attributes: version-aware capability probing
The engine scans SDK `ets/component/*.d.ts` (preferring `common.d.ts`) for each attribute's method declaration, reads the minimum `@since` in its adjacent JSDoc, and compares with project `api_version`. Measured on a local SDK:

| Attribute | SDK minimum @since | API 12 project | API 18+ project |
|---|---|---|---|
| `accessibilityText(value: string / Resource)` | 12 (measured declaration) | ✅ | ✅ |
| `accessibilityDescription` | 10 | ✅ | ✅ |
| `accessibilityLevel` | 12 | ✅ | ✅ |
| `accessibilityGroup` | 12 | ✅ | ✅ |
| `accessibilityVirtualNode` | 11 | ✅ | ✅ |
| `accessibilityTextHint` | 12 | ✅ | ✅ |
| `accessibilityChecked` / `accessibilitySelected` | 13 | ❌ | ✅ |
| `accessibilityRole(role: AccessibilityRoleType)` | 18 | ❌ | ✅ |
| `accessibilityStateDescription` | 23 | ❌ | ✅ |

> Values come from scanning DevEco SDK `common.d.ts`; other SDK versions may differ. The engine always uses the comparison of local SDK and project API, saving `*_in_sdk`, `*_since`, and final boolean capability in `profile.json`.

Relevant signatures (SDK d.ts measured):
```ts
accessibilityRole(role: AccessibilityRoleType): T;
accessibilityChecked(isCheck: boolean): T;
accessibilitySelected(isSelect: boolean): T;
accessibilityTextHint(value: string): T;
accessibilityStateDescription(description: string | Resource | undefined): T;
```
`AccessibilityRoleType` includes `BUTTON`, `IMAGE`, `CHECKBOX`, `RADIO`, `SWITCH`, `TAB`, `LINK`, etc.

**Without SDK typings**: ArkTS base attributes follow documented assumptions (`accessibilityText/Description/Level/Group` API 9+, `VirtualNode` API 11+); `Role/Checked/Selected/StateDescription/TextHint` are set to `null` (unverified), and fix templates fall back to semantic components rather than writing unconfirmed APIs.

### 3.4 Cangjie capabilities
- Cangjie universal accessibility attributes (`accessibilityText` / `accessibilityDescription` / `accessibilityLevel` / `accessibilityGroup` / `accessibilityVirtualNode` / `accessibilityTextHint`, with `String` and `AppResource` overloads) are documented with a minimum of **API 19**.
- If project API < 19, `capabilities.cangjie_a11y_attrs=false` and `cangjie_note` warns; verify against SDK/docs before fixing, and treat edits as manual when uncertain (the engine still generates edits for Cangjie safe fixes—confirm or handle manually when API < 19).
- Current Cangjie docs list the attributes above and **no** standalone `accessibilityRole` / `accessibilityChecked` / `accessibilitySelected` universal modifiers; role/state fixes should use semantic components (`Button`, `Toggle`, `Checkbox`, `Radio`) + `accessibilityText`, without inventing APIs.

### 3.5 Role strategy summary

| Condition | `recommended_role_strategy` | Role fix approach |
|---|---|---|
| ArkTS and `arkts_accessibilityRole=true` | `role_attr_supported` | May add `accessibilityRole(AccessibilityRoleType.BUTTON)`, but semantic `Button` or wrapping in `Button` is still preferred |
| ArkTS with lower API or unknown capability | `prefer_semantic_component` | Wrap content in semantic `Button`, keeping visuals and `onClick` |
| Cangjie | `prefer_semantic_component` | Wrap/replace with `Button { ... }` / `Button('label')` |

## 4. Output Example

```json
{
  "language": "arkts",
  "bundle_name": "com.example.a11ydemo",
  "api_version": 12,
  "api_version_source": "build-profile.json5:compatibleSdkVersion",
  "compatible_sdk_version": "5.0.0(12)",
  "sdk": {
    "path": "/Applications/DevEco-Studio.app/Contents/sdk",
    "hdc": {"path": ".../toolchains/hdc", "version": "Ver: 3.2.0f"}
  },
  "device": {"targets": [], "probed": true},
  "capabilities": {
    "arkts_accessibilityText": true,
    "arkts_accessibilityRole": false,
    "arkts_accessibilityRole_since": 18.0,
    "recommended_role_strategy": "prefer_semantic_component"
  }
}
```

## 5. Common Questions

- **Detected as unknown**: confirm `--project` points to the project root, not a parent directory or single file; or `cd` to the root and omit `--project`.
- **Wrong API version**: `build-profile.json5` may contain both compatible and compile versions; check `api_version_source` in `profile.json`.
- **SDK found but hdc not executable**: check permissions/architecture; pass `--hdc` or set `hdc_path`.
- **Empty device list**: static mode is unaffected; hybrid mode needs a connected device or started emulator plus `hdc tconn 127.0.0.1:<port>`.
