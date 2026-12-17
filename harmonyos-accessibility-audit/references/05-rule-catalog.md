# 05 · Rule Catalog (Static + Dynamic)

Rule metadata lives in `scripts/a11y_engine/rules.py` (`RULES`) and `dynamic.py` (`DYN_RULES`); the report appendix lists them all. This file explains each rule's **trigger conditions, evidence, fix direction and known false-positive boundaries** for triage and manual review.

## 0. Severity Definitions

| severity | meaning |
|---|---|
| `critical` | Screen reader users cannot discover, identify or operate a key interactive control at all (interactive control hidden, unnamed button, group swallowing interactive children) |
| `serious` | Operable but semantics are wrong, causing misunderstanding or difficulty (not a button role, stale state name, undescribed image, fragmented composite card focus) |
| `moderate` | Clearly degrades experience or affects specific users (placeholder-only inputs, small touch targets, low contrast, empty group, unexposed disabled state) |
| `minor` | Redundancy / best practice / localization (redundant phrases in names, small fonts, hard-coded announcement text, minor reading-order issues) |

Fix `safety`: `safe` (auto-applicable) / `review` (exact patch, needs confirmation) / `manual` (needs business copy or manual refactor). Each rule's concrete safety depends on context (whether contract/config copy is available, whether the attribute already exists); consult `fixes/fixes.json`.

---

## 1. Static Rules (27)

### Naming (NAME)

#### `A11Y-NAME-001` Clickable control has no accessible name — critical
- **Trigger**: `click_like=true` and `accessible=true`, effective name `empty=true`; excludes input controls (NAME-003/004) and weak names (NAME-007).
- **Why**: Focusing announces only "button/image/container" or the icon file name; users cannot know its function.
- **Evidence**: `component`, `click` snippet, `level`, `name=∅`, `icon_hint`.
- **Fix T-LABEL-01**: add `.accessibilityText(...)`; without business copy → `manual` with `todo`. Icon heuristics/child text/contract/config labels provide suggestions.
- **Boundaries**: indirectly named via variable (`Button(this.label)`) is treated as dynamic (has a name) and does not trigger. An unnamed clickable `Row` also triggers `A11Y-ROLE-001` and `A11Y-GROUP-002` (expected: name / role / grouping are separate facets).

#### `A11Y-NAME-002` Image is exposed without description or hidden — serious
- **Trigger**: `Image` / `SymbolGlyph` / `ImageSpan`, not `click_like` (clickable images go to NAME-001 + ROLE-001), `accessible=true`, no `accessibilityText`, no `accessibilityVirtualNode`.
- **Why**: Images focus and announce as "image" by default, giving no information and adding noise for decorative images.
- **Fix T-LABEL-02** (`label_or_hide`, review): choose either add `accessibilityText` if meaningful, or `accessibilityLevel('no')` if purely decorative (ArkTS `'no'` / Cangjie `"no"`). An icon-name heuristic is offered but still needs confirmation of the image's purpose.
- **Boundaries**: inside an `accessibilityGroup(true)` with a merged parent name, child images have `accessible=false` and do not trigger (correct: whole group is announced). Icon fonts (`Text('\u{e600}')`) are out of scope.

#### `A11Y-NAME-003` Input control has no label or placeholder — serious
- **Trigger**: `TextInput` / `TextArea` / `Search`, `accessible=true`, no `accessibilityText`, no `accessibilityTextHint`, no `placeholder/hint`.
- **Fix T-LABEL-03**: add `accessibilityText`; keep/add placeholder. Without copy → manual.
- **Boundaries**: the input's current `text/value` is not a label (the IR avoids this).

#### `A11Y-NAME-004` Input control relies on placeholder only — moderate
- **Trigger**: same as NAME-003, but placeholder/hint exists and neither `accessibilityText` nor `accessibilityTextHint`.
- **Why**: placeholder disappears after typing and is not guaranteed to be announced reliably as a persistent name.
- **Fix T-LABEL-03**: add `accessibilityText` (prefer contract/config copy; placeholder as suggestion is `review` to confirm it is a label, not an example).
- **Boundaries**: `accessibilityTextHint` is available in ArkTS API 12+ (verified by capability probe); setting only a hint currently counts as a label (teams requiring a primary label should supplement manually).

#### `A11Y-NAME-005` Name contains control type or interaction instructions — minor
- **Trigger**: effective name (accessibilityText or display text) matches:
  - type-only words: `按钮|图片|图标|图像|button|image|icon|tab|选项卡|标签页`;
  - instructions: `单指双击即可...|单指双击|双击即可...|双击打开|双击查看|轻点两下即可...|点击即可...|点击打开|double tap...|tap twice...`.
- **Why**: Screen readers append "button", "double tap to activate" etc. based on control type and gesture settings; repeating them causes redundancy.
- **Fix T-LABEL-04**: literal `accessibilityText` phrases can be mechanically cleaned (`safe` if non-empty after cleanup); type-only or visible-text cases are review/manual (do not edit visible copy directly—add a clean `accessibilityText` instead).
- **Boundaries**: non-Chinese instruction phrases have limited coverage; confirm other languages manually.

#### `A11Y-NAME-006` Stateful toggle control keeps a fixed name — serious
- **Trigger**:
  - A non-native toggle (excluding `Toggle/Checkbox/Radio/CheckboxGroup`) has click-handler toggling `this.x = !this.x`;
  - Effective name is non-dynamic `accessibilityText` or literal display text (dynamic ternary/`if` does not trigger).
- **Why**: After play/pause or expand/collapse, the screen reader still says the old name.
- **Fix T-LABEL-05**: generate a dynamic expression:
  - ArkTS: `.accessibilityText(this.isPlaying ? 'Pause' : 'Play')`
  - Cangjie: `.accessibilityText(if (this.isPlaying) { "Pause" } else { "Play" })`
  - Copy comes from config `label_pairs.<var>` (`true/false` or `true_label/false_label/on/off`); with only a play/pause icon heuristic it suggests `true=Pause, false=Play` (review; confirm polarity); otherwise manual + todo.
- **Boundaries**: native `Toggle/Checkbox` announce state themselves, so fixed labels are normally fine and do not trigger; state changed via method calls rather than direct assignment may be missed; if variable names do not map to name semantics, confirm the mapping manually.

#### `A11Y-NAME-007` Interactive control uses accessibilityDescription as its name — moderate
- **Trigger**: `click_like` and `accessible`, no accessibilityText/display text, name from `accessibilityDescription` (`name.origin=description`, `weak=true`).
- **Fix T-LABEL-01** (review): promote the description content to `accessibilityText`, keep description as supplementary info.
- **Boundaries**: some teams accept description as a fallback; here a stricter primary-name requirement is applied.

#### `A11Y-NAME-008` Hard-coded accessibility text in a multi-locale project — minor
- **Trigger**: non-base locale resource directory exists (`has_multiple_locales=true`), `accessibilityText` is a literal containing CJK characters.
- **Fix T-I18N-01** (review): move to a string resource (ArkTS `$r('app.string.xxx')`, Cangjie `@r(app.string.xxx)`) and add translations. Not auto-edited because keys/translations cannot be invented.
- **Boundaries**: non-CJK hard-coded strings (English) do not trigger; server-delivered copy does not trigger, but if locales are actually uncovered confirm manually.

### Role and State (ROLE / STATE)

#### `A11Y-ROLE-001` Clickable non-semantic component lacks interactive role — serious
- **Trigger**: `click_like` and `accessible`, `needs_role_declaration=true`: component not in role-bearing interactive set (e.g. `Image/Text/Row/Column/Stack/Flex/ListItem/custom`), and no interactive `accessibilityRole` (button/link/checkbox/radio/switch/tab/menuitem).
- **Why**: Screen reader announces text/image/container, not a button, and does not hint double-tap activation.
- **Fix T-ROLE-01** (review, no automatic edit):
  - `strategy=accessibility_role`: ArkTS with `capabilities.arkts_accessibilityRole=true` (API ≥ 18 and declared in SDK) may add `.accessibilityRole(AccessibilityRoleType.BUTTON)`; semantic components still preferred.
  - `strategy=wrap_semantic_button`: ArkTS API < 18 / unknown capability / Cangjie: wrap content and click logic in `Button`.
- **Boundaries**: `Text.onClick` also triggers `A11Y-NAME-001` when unnamed; once `accessibilityRole(BUTTON)` is present `needs_role_declaration=false` and the rule stops firing. `Image` inside `Button` does not trigger (Button carries the role; image just needs to not be focusable).
- **v2 note**: if the click handler contains navigation (e.g. `router.pushUrl` to `pages/Settings`), `params.navigates=true` and `params.navigation_targets` are included; fix summary mentions using Link or a LINK role when the semantics are a link.

#### `A11Y-ROLE-002` Clickable control contains nested interactive children — serious
- **Trigger**: a `click_like` and `accessible` parent has descendants that are `accessible` and (`click_like` or an activatable component such as Button/Checkbox/Toggle/TextInput).
- **Why**: Both parent and child clickable → focus and click ownership conflict: child may be inoperable by double-tap, taps bubble to parent logic, or focus target is unclear.
- **Fix T-ROLE-02** (review, no automatic edit): move interactive children out of the clickable parent, or lift click handling to the outermost container and make children presentational; redesign interaction if inseparable (do not hide behind `accessibilityGroup`).
- **Boundaries**: when the parent sets `accessibilityGroup(true)`, children have `accessible=false` and this rule does not fire—`A11Y-GROUP-004` reports the grouped-interactive-children problem instead. Decorative non-interactive Image/Text do not trigger.

#### `A11Y-STATE-001` Custom checkbox/switch lacks state semantics — serious
- **Trigger**: non-native toggle with `toggle_vars` non-empty and any of:
  - variable name matches `check|select|toggle|switch|enable|agree|expand|open|radio|on$` (case-insensitive);
  - icon key contains check/switch/toggle/radio;
  - name/text contains 勾选/选中/开关/是否 or check/select/switch/toggle/enable;
  - and no `accessibilityChecked` / `accessibilitySelected`.
- **Why**: Screen reader cannot announce on/off or checked/unchecked state.
- **Fix T-STATE-01** (review): use `Toggle/Checkbox/Radio`; if custom drawing is mandatory, expose state and dynamic name (ArkTS API ≥13 can use `accessibilityChecked/Selected`; API <13 or Cangjie should use semantic components/virtual node).
- **Boundaries**: play/pause buttons toggling `isPlaying` do not match (state conveyed by name; NAME-006 handles it); variable `agreed` matches `agree` and may trigger—confirm whether it is checkbox semantics.

#### `A11Y-STATE-002` Disabled state conveyed by opacity only — moderate
- **Trigger**: `click_like` and `accessible`, literal `style.opacity < 1`, and no `enabled(...)` modifier.
- **Why**: Click handler still exists; screen reader still presents it as clickable while it looks disabled—behavior and semantics conflict.
- **Fix T-STATE-02** (review, no automatic edit): set `.enabled(!disabled)` under the disabled condition (same syntax in ArkTS/Cangjie), not opacity alone.
- **Boundaries**: opacity may signal non-disabled visuals (secondary buttons, loading); confidence medium, never auto-applied. Other disabled mechanisms may cause false positives—confirm manually.

### Visibility Level (LEVEL)

#### `A11Y-LEVEL-001` Interactive control hidden by accessibilityLevel — critical
- **Trigger**: `click_like=true`, own `level` is `no` or `no-hide-descendants`, no hidden ancestor (that case goes to LEVEL-002).
- **Fix T-LEVEL-01**:
  - `no` → `'yes'`/`"yes"` (`safe`, auto-applied);
  - `no-hide-descendants` → `'yes'` or remove (review, because hiding decorative children may have been intended).
- **Boundaries**: if the control truly should not be clickable, remove the click handler rather than expose it; confirm design intent (the engine assumes a clickable control should be reachable).

#### `A11Y-LEVEL-002` no-hide-descendants hides interactive descendants — critical
- **Trigger**: node with `level=no-hide-descendants` and descendants that are `click_like` or activatable (`Button/Checkbox/Toggle/TextInput/...`).
- **Fix T-LEVEL-02** (review): container to `auto`/remove `no-hide-descendants`; set `accessibilityLevel('no')` individually on genuinely decorative children.
- **Note**: even if the container itself is also clickable (triggering LEVEL-001), the unreachable-descendant problem still needs fixing.

#### `A11Y-LEVEL-003` Visible informational text hidden with no — moderate
- **Trigger**: `Text/Span/Marquee/TextClock/TextTimer/Link`, not `click_like`, no hidden ancestor, not inside a group, own `level=no`; text has at least 2 word/character units (single char/symbol considered decorative); `visibility != None`.
- **Fix T-LEVEL-03** (review): if informative, remove `no`; if decorative/duplicate, add a waiver explaining why.
- **Boundaries**: icon font glyphs, single decorative chars, child text inside groups do not trigger. False positives can be waived as "decorative / duplicated by group".

### Grouping and Focus Structure (GROUP)

#### `A11Y-GROUP-001` Accessibility group has nothing to announce — moderate
- **Trigger**: `accessibilityGroup(true)`, `accessible=true`, effective name empty (no own text/accessibilityText and no concatenable child display text).
- **Fix T-GROUP-003** (manual, no automatic edit): add a merged announcement or remove the unnecessary group. Complex groups with `accessibilityVirtualNode` may also trigger if unnamed; confirm manually.

#### `A11Y-GROUP-002` Clickable composite container is not grouped — serious
- **Trigger**: `click_like`, `accessible`, `is_container=true` (Row/Column/Stack/Flex/ListItem etc.), no `accessibilityGroup(true)`, with at least one independently focusable child (Text with text, Image/SymbolGlyph, or clickable node).
- **Why**: Click is on the parent container, but screen reader focus lands on child texts, which cannot trigger the click—information is fragmented.
- **Fix T-GROUP-01** (review): add `.accessibilityGroup(true)` + `.accessibilityText('merged phrase')`; suggestion from contract or concatenated child display text. If the container also has interactive children, do not blindly group (triggers GROUP-004); refactor instead.
- **Boundaries**: containers where all children are hidden via `accessibilityLevel('no')` have no focusable children and do not trigger; containers with only non-text decorative children do not trigger.

#### `A11Y-GROUP-003` Child inside a group explicitly sets level yes — moderate
- **Trigger**: `in_group_ancestor=true` (some ancestor `accessibilityGroup(true)`) and own `level=yes`.
- **Fix T-GROUP-002** (review): child to `auto` or explicitly `no` to avoid conflict with the parent group.
- **Boundaries**: behavior for explicit `yes` inside a group may vary by system version—moderate and needs device confirmation.

#### `A11Y-GROUP-004` Accessibility group contains interactive children — critical
- **Trigger**: `accessibilityGroup(true)`, `accessible`, with descendant `click_like` or activatable components (Toggle/Button/Checkbox etc.).
- **Why**: Per official docs, grouped children cannot receive independent focus; inner switches/buttons become inoperable for screen reader users.
- **Fix T-GROUP-004** (review): move interactive controls out of the group, or lift interaction to the group container and handle inner state separately (e.g. whole-row toggle with proper state semantics).
- **Boundaries**: if the inner interactive control is actually disabled/used only decoratively, confirm and waive; do not ignore this rule just because items "look grouped visually".

### Touch Target / Visual / Localization (SIZE / CONTRAST / FONT)

#### `A11Y-SIZE-001` Clickable target smaller than 48x48vp — moderate
- **Trigger**: `click_like`, `accessible`, explicit numeric `width` or `height` (vp) where `value + 2*padding(direction) < min_touch_target_vp` (default 48); skipped if `constraintSize` minWidth/minHeight ≥ 48 or `responseRegion` exists; percentage sizes not judged.
- **Fix T-SIZE-01** (review, no automatic edit): enlarge size, add padding, or use `responseRegion` to extend hit area without deforming the icon; params include `min_vp` and `dims`.
- **Boundaries**: with only one dimension given, only that dimension is checked; hit area may come from a parent wrapper (static cannot tell)—confirm via dynamic `A11Y-DYN-SIZE-001` and manual review. Box model effects of padding depend on layout; evidence lists raw values.

#### `A11Y-CONTRAST-001` Insufficient text/background contrast — moderate
- **Trigger**: `Text/Span/Button/Link/TextInput/TextArea` with parseable literal `fontColor` (alpha=255), background from self or nearest ancestor with non-transparent literal `backgroundColor`; WCAG ratio: font size ≥18fp uses 3:1, otherwise 4.5:1; below threshold triggers.
- **Fix T-COLOR-01** (review): suggest black or white whichever has higher contrast; patch replaces the `fontColor` arg. Evidence includes fg/bg hex, ratio, threshold.
- **Boundaries**: resource/theme/gradient/image backgrounds are not parsed → skipped (not treated as pass); large-text does not detect bold (≥14fp bold may use 3:1; engine conservatively uses 4.5); translucent alpha colors skipped.

#### `A11Y-FONT-001` Text font size smaller than 12fp — minor
- **Trigger**: text-like component `accessible=true`, literal `fontSize < 12`; empty Text skipped.
- **Fix T-FONT-001** (review): raise to 12fp (14fp recommended body) and verify no clipping under large fonts; patch replaces the number.
- **Boundaries**: theme/resource font sizes not parsed; 12fp is a helpful threshold, not an official hard minimum—teams may waive per design specs.

#### `A11Y-NAME-009` Accessible name does not contain visible text (Label in Name) — moderate
- **Trigger**: non-input control, `accessible`, has `accessibilityText` (literal/resource, non-dynamic), and has visible text (own `text` or concatenated descendant display text, non-dynamic); normalized (lowercase, whitespace/punctuation stripped) visible text is not a substring of the accessible name.
- **Why**: Voice/switch control users speak the visible on-screen text to activate controls; if the accessible name omits it, voice commands naming the visible text cannot match (WCAG 2.5.3).
- **Fix T-LABEL-06** (review, auto-generates replacement): make `accessibilityText` include the visible text (use it directly or "visible text + extra info"); do not change visible copy to fit the name.
- **Boundaries**: dynamic names (ternary/`if`) are not compared; case-insensitive, punctuation ignored; pure numeric/symbol visible text still checked; resource values that fail to resolve are skipped.

#### `A11Y-NAME-010` Accessibility description duplicates the name — minor
- **Trigger**: `accessible`, `accessibilityDescription` literal/resource value exists, name is not from description (not weak), non-dynamic, and both are identical after normalization.
- **Why**: Screen reader reads name then description; identical text is redundant.
- **Fix T-LABEL-07** (`safe`, auto-edit): delete the duplicate `accessibilityDescription` modifier (`remove_description` removes the modifier/whole line).
- **Boundaries**: only exact duplicates trigger; descriptions that add information do not. Names coming from description fall under NAME-007.

### Custom Drawing, Progress, Large Font (CUSTOM / PROGRESS / FONT)

#### `A11Y-CUSTOM-001` Custom-drawn/embedded component lacks virtual node or readable semantics — serious
- **Trigger**: component in `Canvas / XComponent / Web / Video / Map / MapComponent / WebView / Drawing`, `accessible`, no `accessibilityVirtualNode`, no `accessibilityText` / `accessibilityDescription`, and effective name empty.
- **Why**: Custom-drawn/embedded content does not generate accessibility children automatically; screen readers see a meaningless container or cannot perceive inner content/actions.
- **Fix T-CUSTOM-01** (review, no automatic edit): expose virtual semantic nodes with `accessibilityVirtualNode`, or at least add `accessibilityText` / `accessibilityDescription` describing content and actions; `params.virtual_node_supported` comes from capability probing (ArkTS `accessibilityVirtualNode` / Cangjie API 19+).
- **Boundaries**: nodes with accessibilityText/description/virtual node do not trigger; clickable Canvas also triggers `A11Y-NAME-001` and `A11Y-ROLE-001` (name and role are separate from virtual-node content).

#### `A11Y-PROGRESS-001` Progress/loading control lacks accessible state text — moderate
- **Trigger**: `Progress / LoadingProgress / Gauge`, `accessible`, no `accessibilityText`, no `accessibilityDescription`, name empty.
- **Why**: Progress bars/loading indicators may only read "progress bar" without state or value; users cannot tell whether work is proceeding.
- **Fix T-LABEL-08**: contract/config copy first; without config, `LoadingProgress` suggests "Loading" (`component_default`, review); `Progress` without label is manual—business must provide a dynamic progress format (e.g. "60% loaded"). Static labels suit indeterminate loading only; determinate progress should bind dynamic text (via `label_pairs` or contract `name` + dynamic expression).
- **Boundaries**: progress controls with `accessibilityText` do not trigger; whether dynamic bound text actually announces the value needs manual/contract confirmation.

#### `A11Y-FONT-002` Fixed text height is too small for the font size — moderate
- **Trigger**: `Text / Span / Button / Link / TextInput / TextArea`, `accessible`, both numeric `height` (vp) and numeric `fontSize` (fp), with `height < fontSize * 1.35` (Text/Span/Link must have display text).
- **Why**: Fixed height below normal line height clips, overlaps or truncates text under large system fonts, long copy or dynamic font scaling.
- **Fix T-FONT-002** (review, auto-replaces `height` arg): raise to at least `fontSize * 1.5`, or switch to `minHeight` / remove the fixed height; also review `maxLines` and overflow.
- **Boundaries**: percentage/resource heights and missing fontSize are not judged; a Button fixed at 48 height with 16fp does not trigger (48 ≥ 21.6); a small height may simultaneously trigger SIZE-001 (hit area vs text clipping are different facets).

---

## 2. Dynamic Rules (11, based on runtime dual trees)

Dynamic findings have `source="dynamic"`, plus `step_id`, `step_label`, `page`, `trigger_path` (cumulative business path), and `runtime_node` (type/text/description/hint/accessibilityId/key/bounds/center/clickable/checkable/checked/selected). When matched to a static IR node, they carry `related_static_node_id` and source `file/line`.

> All dynamic fixes are `manual` (never source edits); they verify static fix effects and surface issues the static parser cannot see (wrappers, dynamic layout, real focus structure).

#### `A11Y-DYN-EXPOSE-001` Clickable in component tree but not exposed in accessibility tree — critical
- **Detection**: component-tree node `clickable=true`, visible, area not covering >85% of screen; no accessibility-tree clickable node with bounds IoU>0.35 or mutual containment (±12px) and non-contradictory text.
- **Likely causes**: `accessibilityLevel('no'/'no-hide-descendants')`, parent group swallowing, component not implementing accessibility nodes, dynamically hidden.
- **Fix**: using `related_static_node_id`, apply `T-LEVEL-01/02`, `T-GROUP-04`, `T-DYN-01`; unmapped runtime nodes need manual location.

#### `A11Y-DYN-NAME-001` Runtime clickable node has an empty accessible name — critical
- **Detection**: accessibility-tree node `clickable=true`, visible, bounds area ≤65% of screen (exclude window root), `text/description/hint` all empty.
- **Fix**: `T-LABEL-01`; note the runtime `text` field may already include accessibilityText—if source appears named but runtime is empty, check grouping/hiding/dynamic override/unresolved resources.

#### `A11Y-DYN-NAME-003` Runtime clickable node has only description, no primary name — moderate
- **Detection**: clickable, visible node with empty `text` and non-empty `description`.
- **Why**: Mirrors static `A11Y-NAME-007`: description does not reliably replace a primary name; empty runtime `text` means no primary name.
- **Fix**: `T-LABEL-01`, moving primary semantics into `accessibilityText`; keep description as supplementary.
- **Boundaries**: non-clickable nodes not reported; nodes with non-empty `text` not reported.

#### `A11Y-DYN-NAME-004` Runtime announced name does not contain visible text — moderate
- **Detection**: clickable, visible node with non-empty `originalText` (visible UI text) and `text` (announced text), where normalized `originalText` is not a substring of `text`.
- **Why**: Runtime counterpart of static `A11Y-NAME-009`; catches dynamic overrides static parsing misses (resources/concatenation/wrappers).
- **Fix**: `T-LABEL-06`; if a system version's `originalText` semantics differ, confirm manually and waive.

#### `A11Y-DYN-NAME-002` Runtime name contains type words or interaction instructions — minor
- **Detection**: runtime accessible name matches the same regexes as `NAME-005` (type-only or instruction phrases).
- **Fix**: `T-LABEL-04`.

#### `A11Y-DYN-ROLE-001` Runtime clickable node type is not an interactive role — serious
- **Detection**: accessibility-tree node `clickable=true` with `type` in `Image/Text/SymbolGlyph/Span/Row/Column/Stack/Flex/RelativeContainer/GridRow/GridCol`.
- **Fix**: `T-ROLE-01` (semantic Button / role attribute). If the type is a system rendering difference (wrapped Button shown as Row), confirm and waive.

#### `A11Y-DYN-DUP-001` Overlapping/contained duplicate announcement — moderate
- **Detection**: two visible accessibility nodes in the same snapshot with identical normalized non-empty name, bounds IoU>0.3 or mutual containment (±4px), not the same node.
- **Fix**: `T-GROUP-01` merge parent/child into one focus stop, or hide the duplicate child with `accessibilityLevel('no')`. Evidence lists both types/bounds.

#### `A11Y-DYN-OVERLAP-001` Clickable hit areas overlap — moderate
- **Detection**: pairs of visible, clickable, non-giant-container nodes in one snapshot with bounds IoU > 0.2 (up to 12 pairs per step). Evidence gives IoU and both type/bounds/name.
- **Cause**: nested click handling (clickable parent and child), stacked absolute positioning, or oversized `responseRegion` expansion cause mis-taps/focus contention.
- **Fix**: `T-SIZE-02` (remove nested click, shrink hit area, adjust layout); cross-check `A11Y-ROLE-002` and `A11Y-DYN-DUP-001`. If overlap is intentional hit-area expansion verified on device, confirm and waive.

#### `A11Y-DYN-AMBIGUOUS-001` Multiple same-name clickable controls without distinguishing descriptions — moderate
- **Detection**: ≥2 clickable nodes in one snapshot with the same normalized accessible name; cluster by overlapping/contained bounds; if ≥2 non-overlapping controls remain and their `description`s do not give each a distinct non-empty description, report one finding (up to 8 names per step).
- **Why**: Multiple "Delete/Play/Edit" controls announced identically leave users unsure which item they act on.
- **Fix**: `T-LABEL-09`—include context in name or description (e.g. "Delete: Order 12345", "Play: Nocturne"), or place controls inside list items with group names; common in `ForEach` lists, requiring data-bound context text.
- **Boundaries**: overlapping same-name nodes are handled by `A11Y-DYN-DUP-001`, not ambiguity; each having a distinct description skips; dynamic list data needs page-specific manual confirmation.

#### `A11Y-DYN-SIZE-001` Runtime clickable target smaller than 48vp — serious
- **Detection**: accessibility-tree `clickable=true` and visible; `width_px/density < 48` or `height_px/density < 48`, excluding huge containers (width or height >600vp). Density comes from `hidumper DisplayManagerService` (fallback config/default 3.0; `density_known=false` marks confidence medium).
- **Fix**: `T-SIZE-01`; if the actual clickable area is enlarged by a parent (tree clickable bounds do not equal hit area), confirm and waive.

#### `A11Y-DYN-ORDER-001` Focus traversal order clearly differs from visual order — minor
- **Detection**: per snapshot, take nodes with a name or clickable (deduplicated), count ≥5; convert depth-first (tree) order to ranks in visual `(top,left)` order and compute inversion ratio `inversions / n(n-1)/2 > 0.25` with inversions ≥4.
- **Fix**: `T-GROUP-05` (review/manual): adjust component declaration order, avoid absolute positioning that breaks tree/visual order, or regroup. Not a hard error (some design differences are valid)—confirm expected order manually.

---

## 3. Scenarios Not Covered by Dynamic Rules (Manual Confirmation)

- Whether speech is clear, interrupted, or natural (needs real audio/manual walkthrough);
- Focus traps, custom dialog focus containment/return, focus landing after an element disappears (`T-FOCUS-01` manual reference; not auto-detected);
- Dynamic content announcements (errors, countdowns, network status): implement proactive announcements per business need (see Cangjie template and ArkTS docs); the engine does not decide which changes must be announced;
- Gesture conflicts (swipes/double-taps vs screen reader gestures), whether custom virtual nodes are complete (`accessibilityVirtualNode` only checks presence, not virtual node content);
- Orientation changes, foldables, large system fonts, runtime layout clipping across locales;
- Image/icon contrast under resource colors and dark mode.

## 4. Handling False Positives

1. Prefer config `waivers` (with `rule`, `file`, `line`/`name`/`node_id`, `reason`) and keep a traceable record in the report;
2. Contract `status=waived` expresses business non-applicability but does not suppress rule hits—pair it with a waiver or explain in the report;
3. Never hand-edit `current_findings.json` / `verification.json` to delete entries; all conclusions should be reproducible by rerunning the engine.
