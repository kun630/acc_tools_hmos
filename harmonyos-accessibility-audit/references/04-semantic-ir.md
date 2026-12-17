# 04 · Semantic IR (Semantic Intermediate Representation)

Implementation: `scripts/a11y_engine/parser.py` (structural scanner) + `semantic_ir.py` (normalization); output: `static/ir.json`.

## 1. Design Goals

- **Language-neutral**: ArkTS and Cangjie UI declarations normalize to the same node fields, so rules, contracts and fix templates do not need separate analyses.
- **Source coordinates**: every component and modifier keeps exact character spans and line numbers; the fix engine generates minimal edits (insert/replace/delete) instead of rewriting whole files.
- **Origin and confidence**: names from `accessibilityText`, display text, group concatenation or description are distinguished; dynamic expressions keep `candidates`; uncertain items go to rules/human confirmation.

## 2. Parsing Scope and Syntax

The parser locates each `build()` and `@Builder` region, then uses a tolerant recursive scanner for:
- Component calls: uppercase identifier + optional argument parens + optional child block `{ ... }` + modifier chain `.name(args)`;
- ArkTS: `Column() { ... }.width('100%')`, `Button('Submit').onClick(() => { ... })`;
- Cangjie: `Column { ... }.width(100.percent)` (no-paren child block), `Image(@r(app.media.play)).onClick { evt => ... }` (trailing-block modifier), `TextInput(placeholder: "Phone")`;
- Conditionals/loops:
  - Components inside `if (cond) { ... } else { ... }` keep the same parent (condition semantics are not expanded; `is_dynamic_ui` is informational only);
  - Components inside `ForEach` / `LazyForEach` / `Repeat` argument closures and trailing blocks keep the parent;
  - Modifier arguments (e.g. `.onClick(() => { ... })`) are **not** scanned as UI components; only state mutations are extracted;
- Strings/template literals/comments are skipped so brackets or keywords inside them are not misread;
- `@Component` declaration names are stored in file `declared_components`, but custom component internals require parsing their own files; cross-file composition is not expanded.

**Known boundaries** (not a compiler front end; manual confirmation needed):
- Components appearing only in one conditional branch (the component is found, but its condition/state linkage is not expanded);
- Higher-order wrappers/custom component internals (unless the definition is in the project and parsed as its own nodes; call sites are not merged with internals);
- Cangjie builder/modifiers without an `on` prefix before `{`, macro expansion, UI inside string interpolation;
- ArkTS `@Styles`/`@Extend` property definitions (not merged into call-site nodes);
- Builders nested inside modifier arguments.

## 3. Node Fields (`ir.json.nodes.<id>`)

```json
{
  "id": "n_0002",
  "file": "entry/src/main/ets/pages/Index.ets",
  "file_id": "f_001",
  "page_guess": "Index",
  "language": "arkts",
  "scope": "Index",
  "parent_id": "n_0001",
  "child_ids": ["n_0003"],
  "depth": 1,
  "line": 12,
  "end_line": 18,
  "span": {"start": 412, "end": 641},
  "component": "Image",
  "args_raw": "$r('app.media.play')",
  "modifiers": [
    {"name": "width", "args_raw": "32", "line": 13, "span": {"start": 470, "end": 480}, "args_span": {"start": 477, "end": 479}}
  ],
  "modifier_names": ["width", "height", "onClick", "accessibilityText"],
  "accessibility": {
    "text": {"raw": "'Play'", "value": "Play", "dynamic": false, "line": 18,
             "modifier_span": {"start": 600, "end": 630, "args_start": 619, "args_end": 624}},
    "text_analysis": {"kind": "literal", "value": "Play", "dynamic": false, "candidates": ["Play"]},
    "description": null,
    "level": {"value": "auto"},
    "group": false,
    "role": null,
    "checked": null,
    "selected": null,
    "virtual_node": false,
    "text_hint": null
  },
  "actions": {
    "click": {"present": true, "raw": "() => { this.isPlaying = !this.isPlaying; }", "is_toggle": true,
              "mutations": {"isPlaying": {"rhs": "!this.isPlaying", "toggle": true}}}
  },
  "interactive": true,
  "click_like": true,
  "activatable": true,
  "role_base": "image",
  "role_declared": false,
  "role_bearing_component": false,
  "role_inferred": "button",
  "role_explicit": null,
  "needs_role_declaration": true,
  "name": {"value": "Play", "origin": "accessibilityText", "dynamic": false, "weak": false, "empty": false},
  "text": {"kind": "none", "value": null, "empty": true},
  "hint": null,
  "bindings": ["isPlaying"],
  "mutations": {"isPlaying": {"rhs": "!this.isPlaying", "toggle": true}},
  "toggle_vars": ["isPlaying"],
  "style": {"width": {"value": 32.0, "unit": "vp", "percent": false}, "height": {"value": 32.0, "unit": "vp", "percent": false},
            "padding": {"h": 0.0, "v": 0.0, "any": false}, "has_response_region": false},
  "icon_hint": {"icon_key": "play"},
  "is_container": false,
  "is_dynamic_ui": false,
  "accessibility_hidden_ancestor": false,
  "in_group_ancestor": false,
  "accessible": true
}
```

Field notes:

| field | meaning |
|---|---|
| `span` | character range from component start to the end of the last modifier; `fix` inserts new modifiers at `span.end` on a new line |
| `modifiers[].span` / `args_span` | full modifier range (for removal) and argument range inside parens (for value replacement) |
| `component` | component name (starts uppercase) |
| `args_raw` | raw component arguments; text/resource/placeholder are parsed from here |
| `name` | effective accessible name: `accessibilityText` > own display text / child text (Button etc.) > group-concatenated child display text > `accessibilityDescription` (`weak=true`). `origin` records the source; `empty/weak/dynamic` feed rules |
| `text` | display text expression analysis (for inputs this is the current value, not a name) |
| `accessibility.text` | raw `accessibilityText` args, parsed value, dynamic flag and source spans |
| `accessibility.level.value` | `auto` (default) / `yes` / `no` / `no-hide-descendants` |
| `accessibility.group` | `accessibilityGroup(true)` |
| `accessibility.role.value` | lowercase role name from `accessibilityRole(...)` (e.g. `button`) |
| `actions` | `click` (onClick / TapGesture), `longClick`, `change`, `submit`, including `mutations` and `is_toggle` |
| `toggle_vars` | state variables toggled as `this.x = !this.x` in click handlers |
| `bindings` | all `this.x` identifiers appearing in component/modifier args |
| `role_base` / `role_inferred` | intrinsic component role / inferred interactive role (`button` when declaration is needed) |
| `role_declared` | whether it is a role-bearing component or has an explicit `accessibilityRole` |
| `needs_role_declaration` | click handler + non-semantic component + no role attribute; basis for `A11Y-ROLE-001` |
| `style` | dimensions (`width/height/minWidth/minHeight/maxWidth/maxHeight`, unit vp/px/percent/unknown), padding (h/v), fontSize, fontColor, backgroundColor, opacity, visibility, enabled_raw, responseRegion/hitTestBehavior flags |
| `icon_hint.icon_key` | icon keyword extracted from `app.media.*` / `sys.symbol.*`, used only for label suggestions |
| `accessible` | whether the node is individually exposed to the screen reader after considering its own level, ancestor `no-hide-descendants`, and ancestor `accessibilityGroup(true)` |
| `accessibility_hidden_ancestor` / `in_group_ancestor` | ancestor state, used by grouping/level rules |

## 4. Expression and Resource Analysis

`analyze_expr(raw, resources)` result:

| `kind` | example | `value` / `candidates` |
|---|---|---|
| `none` | empty | `empty=true` |
| `literal` | `'Play'` / `"Play"` / `` `Play` `` | string value; empty string counts as empty |
| `resource` | `$r('app.string.play')`, `$r('app.media.play')`, `@r(app.string.play)`, `@r(app.media.play)` | string resources resolve the base-locale value; missing → `resolved=false`; media returns key |
| `dynamic` | `this.isPlaying ? 'Pause' : 'Play'`, Cangjie `if (...) { "Pause" } else { "Play" }`, template interpolation | `dynamic=true`; `candidates` collects all string literals |

Resource resolution scope: `**/resources/<qualifier>/element/*.json` (array format or `{"string":[...]}`) and `resources/*/media/*` file stems.
`resources.has_multiple_locales`: true when a directory other than `base` exists (e.g. `en_US`); used by `A11Y-NAME-008` for hard-coded text warnings.

Color parsing: `#RGB/#RRGGBB/#AARRGGBB/#ARGB` and named colors (`Color.RED`, `Color.Gray`, etc.); resource/theme/variable colors are not parsed (contrast rule skips rather than guesses).

## 5. Role, State and Ancestor Derivation

- **Role-bearing interactive components** (`role_declared=true`, no refactor needed): `Button`, `Checkbox`, `CheckboxGroup`, `Radio`, `Toggle`, `Slider`, `TextInput`, `TextArea`, `Search`, `Select`, `Rating`, `Link`, `MenuItem`, `DatePicker`, `TimePicker`, `TextPicker`, `Stepper`, `RichEditor`, `Web`, `Video`.
- **Activatable**: the above, or any component with `onClick` / `onLongClick` / tap gesture.
- **Needs role declaration**: click handler + component not in the role-bearing set + no interactive `accessibilityRole`. E.g. `Image(...).onClick`, `Text(...).onClick`, `Row() {...}.onClick`, `.onClick` on a custom component.
- **Clickable text components**: when `Text` has onClick, `role_inferred=button` but `role_declared=false`, so it triggers both `NAME-001` (if unnamed) and `ROLE-001`.
- **State mutations**: from `onClick` (including Cangjie trailing blocks) / `onChange` args:
  - `this.x = !this.x` → `toggle=true`;
  - `this.x = expr`, `this.x++/--/+=/-=` → mutation;
  - `this.x` appearing in args → `bindings`.
- **Ancestor propagation** (`_apply_ancestor_state`):
  - own level `no` or `no-hide-descendants` → `accessible=false`;
  - ancestor level `no-hide-descendants` → all descendants get `accessibility_hidden_ancestor=true`, `accessible=false`;
  - ancestor `accessibilityGroup(true)` → descendants get `in_group_ancestor=true`, `accessible=false` (per official semantics: grouped children are no longer focused individually).

## 6. Confidence and Limitations

- Names/state/attributes come from static syntax; direct forms are high-confidence; indirect variables (`Button(this.label)`) are treated as dynamic (`value` empty, `dynamic=true`) and never falsely reported as missing names.
- `toggle_vars` only detects direct assignments; state changed via `setState`/method calls is not detected, so `A11Y-NAME-006` may be missed—confirm manually.
- `style` units: unitless numbers in ArkTS/Cangjie are treated as `vp` for dimensions and `fp` for `fontSize`; `'48vp'`, `48.vp`, `48px`, `100%`/`100.percent` are parsed; `calc`/percentage expressions are not resolved to numbers.
- Padding hit-area compensation is a static estimate (box model varies); `A11Y-SIZE-001` evidence prints width/height/padding raw values for human judgment.
- `@Builder` regions are parsed as separate `scope`s (e.g. `Index.CardTitle`) with `parent_id=null`; call sites (`this.CardTitle()`) are not component nodes, so builder nodes are not merged into the calling page hierarchy—rules still check the builder nodes themselves.

## 7. v2 New Fields

| field | location | meaning |
|---|---|---|
| `identifiers` | node | literal identifiers extracted from `.id(...)` / `.key(...)` (e.g. `{"id": "next_btn", "key": "home_play"}`); used for runtime node matching (`_static_match`: key hit +10, id/accessibilityId hit +8, type mismatch allowed) and semantic diff anchors |
| `identifier_dynamic` | node | true when `id/key` args are dynamic expressions (e.g. `this.item.id`); excluded from exact matching |
| `navigation_targets` | node | page targets extracted from action text (onClick etc.) and component args, normalized routes (strip leading `/`, query, `.ets/.cj`); feeds `static/navigation_graph.json` and ROLE-001 fix hints; targets containing `${}` are ignored |
| `is_custom_drawing` | node | component in `Canvas / XComponent / Web / Video / Map / MapComponent / WebView / Drawing`, used by `A11Y-CUSTOM-001` |
| `is_native_toggle` | node | component in `Toggle / Checkbox / Radio / CheckboxGroup`, used by NAME-006/STATE-001/contract conformance |
| `suppressions` | IR top level (per file) | inline waiver parse results: `[{"line": 52, "mode": "next-line" \| "same-or-next", "rule": "A11Y-NAME-002" \| "*", "reason": "..."}]`; the rule engine marks matching findings `waived (by=inline)` |
| `stats.navigation_edges` / `stats.suppressed_lines` | IR top level | total navigation targets / inline waiver comments |

**Inline comment parsing** (`parse_suppressions`):
- `// a11y-ignore-next-line A11Y-NAME-002: decorative image manually confirmed` → `mode=next-line`, applies only to the next line (the component declaration start);
- `// a11y-ignore A11Y-NAME-008 reason` → `mode=same-or-next`, applies to the comment line and the next line;
- rule slot accepts `*` for all rules on that line; comments may use `//` or `/* ... */`.

**Navigation target parsing** (`_extract_navigation_targets`) covers:
- `url: 'pages/x'` / `name: 'pages/x'` object args in `router.pushUrl / replaceUrl`, `NavPathStack.pushPath / pushPathByName / pushDestination / pushDestinationByName`, `pushNamedRoute / replacePath`, etc.;
- any `url/name: 'pages/...'` or `'pages/...'` string literal (Cangjie also supported);
- results normalized by `normalize_route`; dynamically concatenated `${}` targets are ignored and the graph note declares this heuristic.
