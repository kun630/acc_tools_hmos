# 06 · Fix Templates for ArkTS (.ets)

This file gives the **recommended change, before/after code, version constraints and safety level** for every rule in ArkTS. Templates that the `fix` engine can turn into exact edits are marked "engine editable"; the rest are reference implementations for review/manual changes.

> Version constraints: `accessibilityText` / `accessibilityDescription` / `accessibilityLevel` / `accessibilityGroup` / `accessibilityTextHint` are available at project API ≥12 (as measured from the SDK typings); `accessibilityVirtualNode` ≥11; `accessibilityChecked` / `accessibilitySelected` ≥13; `accessibilityRole(role: AccessibilityRoleType)` ≥18; `accessibilityStateDescription` ≥23. Always trust `profile.json.capabilities` (version-aware); when a capability is `false`/`null`, do not write that API—fall back to semantic components.

---

## T-LABEL-01 · Add an Accessible Name (`A11Y-NAME-001` / `A11Y-NAME-007`)

**Principle**: the name says what the control is/does in business language; do not include control-type words ("button", "image") or interaction instructions ("double tap to open") because screen readers append them automatically.

### Icon button (Image/Icon + onClick)
```ets
// Before: screen reader only says "image" or the icon file name
Image($r('app.media.play'))
  .width(32).height(32)
  .onClick(() => { this.isPlaying = !this.isPlaying; })

// After (name + role; see T-ROLE-01 for role)
Image($r('app.media.play'))
  .width(32).height(32)
  .onClick(() => { this.isPlaying = !this.isPlaying; })
  .accessibilityText('Play')
```

### Prefer converting pure icon buttons to Button (role + name in one step)
```ets
Button() {
  Image($r('app.media.play'))
    .width(24).height(24)
    .accessibilityLevel('no') // the child image is no longer focused separately
}
.width(48).height(48)
.accessibilityText('Play')
.onClick(() => { this.isPlaying = !this.isPlaying; })
```

- **Engine edit**: `add_label` inserts `.accessibilityText('...')` at the end of the chain.
- **Safety**: `safe` when contract/config copy exists and the component does not need a role refactor; otherwise `review` (role/grouping involved) or `manual` (no business name).
- **When there is no business name**: never write `'TODO'`, `'button'`, or `'image'`; keep it `manual` and list it in the human checklist.

---

## T-LABEL-02 · Image: Name or Hide (`A11Y-NAME-002`)

```ets
// Option A: meaningful image → name it
Image($r('app.media.banner'))
  .width('100%').height(120)
  .accessibilityText('Spring sale banner')   // review: confirm content with business

// Option B: purely decorative image (divider, background, decoration)
Image($r('app.media.divider'))
  .accessibilityLevel('no')                  // engine-editable, still review: confirm it is not informational
```

- **Engine**: `label_or_hide` never picks automatically; when an icon heuristic exists the fix summary offers a label suggestion, but a human chooses.
- **Rule of thumb**: would deleting the image lose information or function? Yes → name it; no → hide it. If the image contains text, the name should reflect that text.

---

## T-LABEL-03 · Input Labels (`A11Y-NAME-003/004`)

```ets
// Before: placeholder only; it disappears after typing and may not be announced as a name
TextInput({ placeholder: 'Phone number' })
  .width('100%')

// After
TextInput({ placeholder: 'Phone number' })
  .width('100%')
  .accessibilityText('Phone number')        // persistent business label
  // Optional extra description:
  // .accessibilityDescription('Enter an 11-digit mobile number')
```

- **Engine edit**: appends `.accessibilityText('...')` (keeps the placeholder).
- **Safety**: explicit config/contract label → `safe`; inferred from placeholder → `review` (confirm the placeholder is a label, not an example like "e.g. 138xxxx"); no label → `manual`.
- **Search**: `Search({ placeholder: 'Search products' })` gets `accessibilityText('Search products')` the same way.
- For password/verification-code inputs, describe the purpose only ("SMS verification code"); never expose sensitive values in names.

---

## T-LABEL-04 · Clean Control-Type Words / Instructions from Names (`A11Y-NAME-005`)

```ets
// Before: announced like "button, double tap to open, button"
Button('Double tap to open')...
Button('Submit').accessibilityText('Submit button')...

// After
Button('Double tap to open')...          // visible copy decision belongs to product
Button('Submit').accessibilityText('Submit')
```

- **Engine edit**: when `accessibilityText` is a literal and removing the instruction phrase leaves non-empty text, it replaces the argument (`safe`); when the name comes from visible display text or is only a control type, engine never edits visible copy and outputs `review`/`manual` advice.
- If the visible copy itself is "Double tap to open", change the product copy (business decision) or add an `accessibilityText` without the instruction (review).
- Only **announced names** are checked; instructional body text containing "tap" is not in scope.

---

## T-LABEL-05 · Dynamic Name (`A11Y-NAME-006`: play/pause, expand/collapse, etc.)

```ets
// Before: still says "Play" after isPlaying toggles
Image($r('app.media.play')).onClick(() => { this.isPlaying = !this.isPlaying; })
  .accessibilityText('Play')

// After: ArkTS ternary expression
Image($r('app.media.play')).onClick(() => { this.isPlaying = !this.isPlaying; })
  .accessibilityText(this.isPlaying ? 'Pause' : 'Play')
```

- **Engine edit**: `dynamic_label` replaces the argument when `accessibilityText` exists, or appends it at the chain end. Generates `this.<var> ? '<true_label>' : '<false_label>'`.
- **Label sources**: `.a11y-audit.json` `label_pairs`:
  ```json
  { "label_pairs": { "isPlaying": { "true": "Pause", "false": "Play" } } }
  ```
  - Config + existing `accessibilityText` → `safe`; appending without existing accessibilityText → `review`.
  - Only a play/pause icon heuristic (`true=Pause, false=Play`) → `review`; confirm boolean polarity (e.g. `isStopped` is inverted).
  - Otherwise `manual`; todo names the key to configure.
- **Native toggles** (`Toggle/Checkbox/Radio`) do not need this template: they announce state themselves, so labels stay fixed ("Notifications", "WLAN"). Use dynamic names only when a custom control's name carries the state.

---

## T-ROLE-01 · Add Button / Interactive Role (`A11Y-ROLE-001`)

The screen reader must know "this is a button / can be double-tapped". Three cases:

### Case A: project API < 18 or capability unconfirmed (recommended; API 12 measured `accessibilityRole` unavailable)

**Image icon button → wrap in `Button`**:
```ets
// Before: type is Image; screen reader does not hint double-tap
Image($r('app.media.play'))
  .width(32).height(32)
  .accessibilityText('Play')
  .onClick(() => { this.isPlaying = !this.isPlaying; })

// After: outer semantic Button, inner image hidden from screen readers
Button() {
  Image($r('app.media.play'))
    .width(24).height(24)
    .accessibilityLevel('no')
}
.width(48).height(48)
.accessibilityText(this.isPlaying ? 'Pause' : 'Play')
.onClick(() => { this.isPlaying = !this.isPlaying; })
```
Notes:
- Move `onClick` from the image to `Button`; avoid two clickable layers.
- `Button` has a default pressed state/rounded background; if those visuals are unwanted, adjust via `buttonStyle`/transparent background according to SDK availability, or keep the image as a background with a transparent button.
- Put `.accessibilityText` on the Button; hide the inner Image with `accessibilityLevel('no')` so it is not focused again.

**Clickable Text → convert to Button or wrap in Button**:
```ets
// Before
Text('Submit').onClick(() => { this.submit(); })

// After (text button)
Button('Submit').onClick(() => { this.submit(); })
```
To keep a plain-text look, use Button's text styling where the SDK supports it, or wrap `Button() { Text('Submit') }` and adjust background/padding for design; in either case `onClick` stays on the Button, and the inner text is hidden from accessibility (or overridden by the Button's `accessibilityText('Submit')`).

**Clickable Row/Column card → let Button carry the click**:
```ets
// Before: click on Row; inner texts get individual focus
Row() {
  Text('Messages')
  Text('3 unread')
}.onClick(() => { this.openMessages(); })

// After
Button() {
  Row() {
    Text('Messages').accessibilityLevel('no')
    Text('3 unread').accessibilityLevel('no')
  }
}
.width('100%')
.accessibilityText('Messages, 3 unread')
.onClick(() => { this.openMessages(); })
```
Using `accessibilityGroup(true)` without changing the component (T-GROUP-01) makes the Row a plain group, not a button—so GROUP-002 fixes do not replace ROLE-001.

### Case B: ArkTS with API ≥ 18 and SDK-confirmed `accessibilityRole`

```ets
Text('Submit')
  .accessibilityText('Submit')
  .accessibilityRole(AccessibilityRoleType.BUTTON)
  .onClick(() => { this.submit(); })
```
- Match role to semantics: button→`BUTTON`, link→`LINK`, tab→`TAB`, menu item→`MENUITEM`, checkbox→`CHECKBOX`, etc.
- Even when available, **prefer semantic components** (Button/Checkbox/Toggle); `accessibilityRole` suits cases where the component cannot be swapped (custom cards, visually preserved Text).
- If the SDK requires an import for `AccessibilityRoleType`, follow the SDK examples (`common.d.ts` declares it globally; usually no extra import). Trust compiler output.

### Case C: Text with navigation behavior
If the action navigates to a page/link, use the `LINK` role; otherwise `BUTTON`. Do not treat it as plain text just because it looks like text.

- **Engine**: `add_role` does not auto-edit (safety `review`); `params.strategy` reports `accessibility_role` or `wrap_semantic_button`; `params.needs_label` indicates whether T-LABEL-01 is also needed. If the click handler navigates, `params.navigates=true` and `params.navigation_targets` list targets.

---

## T-STATE-01 · Custom Checkbox/Switch → Semantic Control (`A11Y-STATE-001`)

```ets
// Before: Image toggles agreed; screen reader does not know checked state
Image($r('app.media.ic_check'))
  .width(40).height(40)
  .onClick(() => { this.agreed = !this.agreed; })

// After A (recommended): Checkbox
Checkbox({ name: 'agree', group: 'agreement' })
  .select(this.agreed)
  .onChange((value: boolean) => { this.agreed = value; })
  .accessibilityText('Agree to user agreement')
  // add padding/outer container if visual size < 48vp
```

```ets
// After B (system switch): Toggle
Toggle({ type: ToggleType.Switch, isOn: this.notificationOn })
  .onChange((isOn: boolean) => { this.notificationOn = isOn; })
  .accessibilityText('Notifications')
```

```ets
// After C (must stay custom, API ≥ 13 / ≥ 18, capability confirmed):
Row() { /* custom visuals */ }
  .accessibilityGroup(true)
  .accessibilityText('Agree to user agreement')
  .accessibilityRole(AccessibilityRoleType.CHECKBOX)   // API ≥ 18
  .accessibilityChecked(this.agreed)                   // API ≥ 13
  .accessibilityStateDescription(this.agreed ? 'Checked' : 'Not checked') // API ≥ 23, optional
  .onClick(() => { this.agreed = !this.agreed; })
```
For API 12 projects, C's Role/Checked/StateDescription are unavailable; choose A/B, or use `accessibilityVirtualNode` to expose a virtual Checkbox (more complex; verify with official examples).

- **Safety**: `review` (component change affects structure/visuals); `manual` if UX needs a decision.
- A custom toggle that only expresses play/pause (not selection semantics) does not need `checked`—use T-LABEL-05 dynamic names. Do not force Checkbox semantics on every toggled boolean.

---

## T-STATE-02 · Disabled State (`A11Y-STATE-002`)

```ets
// Before: visually dimmed, still clickable and not announced as disabled
Button('Submit')
  .opacity(this.canSubmit ? 1 : 0.4)
  .onClick(() => { this.submit(); })

// After: express disabled state with enabled
Button('Submit')
  .enabled(this.canSubmit)
  .opacity(this.canSubmit ? 1 : 0.4)
  .onClick(() => { this.submit(); })
```
- The engine does not auto-generate conditional expressions (it does not know the disabled condition); `review`, confirm the condition variable manually/config.
- Keeping `onClick` while disabled is usually fine (`enabled(false)` blocks activation), but check custom gesture/router logic.
- Do not convey disabled state by opacity/grey alone; `enabled(false)` also makes the screen reader announce unavailable.

---

## T-LEVEL-01 / 02 / 03 · Accessibility Level Fixes

### `A11Y-LEVEL-001` Interactive control hidden
```ets
// Before
Button('OK')
  .accessibilityLevel('no')
  .onClick(() => { this.submit(); })

// After (engine edit, safe)
Button('OK')
  .accessibilityLevel('yes')
  .onClick(() => { this.submit(); })
```
For `no-hide-descendants`: change to `'yes'` (or remove) and set decorative children to `'no'` individually—review.
If the control truly should not be visible/usable: remove `onClick`/disable it instead of hiding only from accessibility (confirm design intent).

### `A11Y-LEVEL-002` Container `no-hide-descendants` swallows child interactions
```ets
// Before
Column() {
  Button('Retry').onClick(() => { this.retry(); })
  Image($r('app.media.divider'))
}
.accessibilityLevel('no-hide-descendants')

// After
Column() {
  Button('Retry').onClick(() => { this.retry(); })
  Image($r('app.media.divider')).accessibilityLevel('no') // hide only decoration
}
.accessibilityLevel('auto') // or remove the attribute
```
review (confirm which children under the container should be hidden).

### `A11Y-LEVEL-003` Visible informational text hidden with `no`
```ets
// Before: users neither see nor hear "3 attempts left"
Text('3 attempts left').accessibilityLevel('no')

// After: remove the level
Text('3 attempts left')
```
For purely decorative or group-duplicated text, keep the hiding and add a waiver with a reason.

---

## T-GROUP-01 · Merge a Clickable Composite Container into One Focus Stop (`A11Y-GROUP-002`)

```ets
// Before: click on Row, but focus lands on the two Texts
Row() {
  Text('Messages')
  Text('3 unread')
}
.onClick(() => { router.pushUrl({ url: 'pages/Message' }); })

// After (group + merged announcement)
Row() {
  Text('Messages')
  Text('3 unread')
}
.accessibilityGroup(true)
.accessibilityText('Messages, 3 unread')
.onClick(() => { router.pushUrl({ url: 'pages/Message' }); })
```
- **Engine edit**: `group_and_label` inserts `.accessibilityGroup(true)` and `.accessibilityText('...')` at the chain end (when label comes from descendants/contract); `review`.
- Child display text is concatenated automatically in a group, but child `accessibilityText` is **not** concatenated—use the group's explicit `.accessibilityText` when overriding.
- If the container has interactive children (Toggle/Button), **do not group directly** (triggers `A11Y-GROUP-004`); refactor per T-GROUP-04 first, or keep interactive parts independent.
- Role: grouping does not turn a Row into a button; for "button" announcements combine with T-ROLE-01 lifting the click to `Button`.

---

## T-GROUP-02 / 03 / 04 / 05

### T-GROUP-02 Child inside a group explicitly `yes` (`A11Y-GROUP-003`)
```ets
// Before
Row() {
  Text('08:30').accessibilityLevel('yes')
  Text('Beijing')
}
.accessibilityGroup(true)

// After: remove explicit yes (or set 'no')
Row() {
  Text('08:30')
  Text('Beijing')
}
.accessibilityGroup(true)
.accessibilityText('Time 08:30, Beijing')
```

### T-GROUP-03 Empty group (`A11Y-GROUP-001`)
```ets
// Before: focusing may announce nothing
Row() { Blank() }.accessibilityGroup(true)

// After A: add a merged announcement
Row() { /* ... */ }
  .accessibilityGroup(true)
  .accessibilityText('Delivery address: 100 Main St…')
// After B: if it carries no information, remove accessibilityGroup(true) or the container
```
manual: the merged copy is a business decision; never fabricate it.

### T-GROUP-04 Group containing interactive children (`A11Y-GROUP-004`)
```ets
// Before: Toggle inside a group cannot be focused/operated independently
Row() {
  Text('Notifications')
  Toggle({ type: ToggleType.Switch, isOn: this.notificationOn })
    .onChange((isOn: boolean) => { this.notificationOn = isOn; })
}
.accessibilityGroup(true)
.accessibilityText('Notifications switch')

// After A (recommended): group only the information, move the interactive control out
Row() {
  Row() {
    Text('Notifications')
    Text('Receive push messages')
  }
  .accessibilityGroup(true)
  .accessibilityText('Notifications, receive push messages')

  Toggle({ type: ToggleType.Switch, isOn: this.notificationOn })
    .onChange((isOn: boolean) => { this.notificationOn = isOn; })
    .accessibilityText('Notifications switch')
}

// After B: whole row as one clickable switch (semantics = whole row toggles)
// Make Toggle cover the row hit area, or use Checkbox/custom with state attributes (API permitting).
// Do not wrap independent buttons in accessibilityGroup, which swallows their focus.
```

### T-GROUP-05 Reading order (`A11Y-DYN-ORDER-001`)
- Declare components in source order matching visual/reading order (top→bottom, left→right);
- Avoid absolute positioning that puts later-declared components visually earlier (zIndex/offset keeps tree order different from visual order);
- For complex cards, use `accessibilityGroup(true)` to merge into one focus stop, reducing order issues;
- review/manual: order depends on business reading logic; confirm before changing.

---

## T-SIZE-01 · Touch Target at Least 48x48vp (`A11Y-SIZE-001` / `A11Y-DYN-SIZE-001`)

```ets
// Before: clickable 24x24
Button('Add').width(24).height(24).onClick(() => { this.add(); })

// After A: enlarge the click area (keep icon visual size via padding/inner layout)
Button('Add')
  .width(48).height(48)
  .onClick(() => { this.add(); })

// After B: icon button — 48 outer, 24 inner icon
Button() {
  Image($r('app.media.add')).width(24).height(24).accessibilityLevel('no')
}
.width(48).height(48)
.accessibilityText('Add')
.onClick(() => { this.add(); })
```
- The engine does not auto-generate size edits (layout/visual change); it outputs a review summary with `min_vp`.
- To stay visually compact, expand the button with `padding`, or use a transparent outer container for the click; `responseRegion` can also expand the hit area (verify with SDK/layout, and avoid overlapping adjacent controls causing mis-taps).
- 48vp follows HarmonyOS design guidance and common mobile touch target guidance; adjust `min_touch_target_vp` in config if needed and state the custom threshold in the report.

---

## T-COLOR-01 · Contrast (`A11Y-CONTRAST-001`)

```ets
// Before: #777777 on #888888 ≈ 1.26:1
Text('Low contrast text')
  .fontColor('#777777')
  .backgroundColor('#888888')

// After (engine suggestion: #000000 on #888888 ≈ 5.3:1)
Text('Low contrast text')
  .fontColor('#000000')
  .backgroundColor('#888888')
```
- The engine generates a review edit replacing the `fontColor` argument (choosing black or white, whichever has higher contrast on the background).
- Better: follow the design system (e.g. light background + dark text) with a brand color meeting 4.5:1/3:1; do not blindly take the black/white suggestion.
- Backgrounds from resources/themes/images are not computed—verify manually with a contrast tool or design tokens.

---

## T-FONT-01 · Minimum Font Size (`A11Y-FONT-001`)

```ets
// Before
Text('Fine print').fontSize(10)
// After (engine review edit: raise to 14fp)
Text('Fine print').fontSize(14)
```
- Body text should be ≥14fp, at least ≥12fp; check clipping/overflow with large system fonts and long copy.
- Do not blindly enlarge titles/labels to pass the check and break layout; review with design.

---

## T-I18N-01 · Move Announcement Text to Resources (`A11Y-NAME-008`)

```ets
// Before (project has en_US and other locales)
Row() { ... }.accessibilityText('Time 08:30, Beijing')

// After
Row() { ... }.accessibilityText($r('app.string.a11y_time_city', ...))
```
```json
// resources/base/element/string.json
{"string": [{"name": "a11y_time_city", "value": "Time %s, %s"}]}
// resources/en_US/element/string.json
{"string": [{"name": "a11y_time_city", "value": "Time %s, %s"}]}
```
- Engine review only (no auto edit): it cannot create resource keys/translations; parameterized concatenation must use correct resource placeholders.
- Teams may use their own resource keys and record them in contracts/config.

---

## T-DYN-01 · Map Runtime Findings Back to Source

Dynamic rules (`A11Y-DYN-*`) do not produce direct source edits. `analyze` maps matchable nodes to static IR nodes (`related_static_node_id` and `file/line`). Steps:
1. Read `runtime_node` (type/text/bounds/accessibilityId/pagePath) and `trigger_path` in `dynamic/dynamic_findings.json`;
2. If `related_static_node_id` exists, apply the corresponding static template (DYN-NAME-001→T-LABEL-01, DYN-ROLE-001→T-ROLE-01, DYN-EXPOSE-001→T-LEVEL-01/02 or T-GROUP-04, DYN-DUP-001→T-GROUP-01, DYN-SIZE-001→T-SIZE-01, DYN-ORDER-001→T-GROUP-05, DYN-OVERLAP-001→T-SIZE-02/T-ROLE-02, DYN-AMBIGUOUS-001→T-LABEL-09, DYN-NAME-003→T-LABEL-01, DYN-NAME-004→T-LABEL-06);
3. If unmapped, search the project by `pagePath` and text, fix, then rerun `verify --path ...` with the **same business path**;
4. Dynamic findings themselves never edit source; only when the same issue is also hit by a static rule and enters the `fix` plan does `fix` edit/patch it.

---

## Manual / In-Depth Templates (Not Automatic Rules)

### T-FOCUS-01 Dialog / Overlay Focus (manual)
- When a custom dialog/overlay opens, move screen reader focus to the dialog title/first actionable item and keep focus within the dialog; when it closes, return focus to the trigger control.
- Check with the screen reader enabled (human checklist items); do not conclude from static code alone.
- ArkTS focus-control/accessibility-event APIs depend on project SDK version and official docs; do not write APIs into automatic templates before confirming capability.

### T-STATE-03 Proactive Announcement of Important Changes (manual)
- Applies to errors, network loss, countdowns, submission results—changes visible on screen but not necessarily noticed by screen reader users.
- ArkTS: see the system accessibility `sendAccessibilityEvent` with `announceForAccessibility` (verify exact API names/params for the project SDK and official docs).
- Cangjie has an explicit API example (see `07-fix-patterns-cangjie.md`, `sendAccessibilityEvent(EventInfo(type: EVENTTYPE_ANNOUNCEFORACCESSIBILITY, ...))`).
- Do not announce every ordinary text change; it interrupts users. Product and accessibility guidelines should decide.

---

## v2 Extension Templates (ArkTS)

## T-LABEL-06 · Label in Name (`A11Y-NAME-009` / `A11Y-DYN-NAME-004`)

WCAG 2.5.3: the accessible name should contain the visible text. A voice control user seeing "Submit" says "tap Submit"; if the announced name is overridden to "Send", the command does not match.

```ets
// Before: screen shows "Submit", screen reader says "Send"
Button('Submit')
  .accessibilityText('Send')
  .onClick(() => { this.submit(); })

// After A (recommended): use the visible text directly
Button('Submit')
  .accessibilityText('Submit')
  .onClick(() => { this.submit(); })

// After B: visible text + supplementary explanation (visible text still fully contained at the start)
Button('Submit')
  .accessibilityText('Submit, send the form to the reviewer')
  .accessibilityDescription('Cannot be withdrawn after submission')
  .onClick(() => { this.submit(); })
```
- Engine edit: when `accessibilityText` is a literal, `replace_label_literal` replaces it with the visible text (`review`; confirm the final business copy); for a longer "visible text + explanation" name, adjust manually to After B.
- Never change visible copy (`Button('Submit')`) to fit the accessible name; the name must follow the visible copy.
- Dynamic names (play/pause) do not use this template; use T-LABEL-05 and ensure each branch's copy includes the corresponding visible text (if the button displays text).

## T-LABEL-07 · Remove Duplicate Description (`A11Y-NAME-010`)

```ets
// Before: screen reader says "Save, Save"
Button('Save')
  .accessibilityText('Save')
  .accessibilityDescription('Save')
  .onClick(() => { this.save(); })

// After (engine edit, safe: removes the accessibilityDescription modifier)
Button('Save')
  .accessibilityText('Save')
  .onClick(() => { this.save(); })
```
If extra explanation is truly needed, write **additional information** (e.g. "Overwrites the cloud version"), not a restatement of the name.

## T-LABEL-08 · Progress/Loading State Text (`A11Y-PROGRESS-001`)

```ets
// Before: screen reader may only say "progress bar/loading" with no state or value
LoadingProgress().width(40).height(40)
Progress({ value: this.downloaded, total: 100 }).width('80%')

// After A: indeterminate loading (engine suggests "Loading", review)
LoadingProgress()
  .width(40).height(40)
  .accessibilityText('Loading')

// After B: determinate progress — dynamic text with percentage
Progress({ value: this.downloaded, total: 100 })
  .width('80%')
  .accessibilityText(`Downloaded ${this.downloaded}%`)

// After C: group progress with its text description (long copy)
Row() {
  Progress({ value: this.downloaded, total: 100 }).width(120)
    .accessibilityLevel('no')
  Text(`Downloaded ${this.downloaded}%`)
}
.accessibilityGroup(true)
.accessibilityText(`Download progress: downloaded ${this.downloaded}%`)
```
- Engine generates `add_label('Loading')` for `LoadingProgress` (`review`); `Progress/Gauge` without config is `manual`—set `labels.progress` or a contract format and manually turn static copy into a dynamic expression (similar to `label_pairs` in T-LABEL-05).
- Update announcements only when progress/state matters to the user; avoid interrupting at every 1% (update `accessibilityText` every 10% or at completion/failure).

## T-LABEL-09 · Add Context to Same-Name Controls (`A11Y-DYN-AMBIGUOUS-001`)

```ets
// Before: every list row has "Delete"; screen reader only says "Delete, button"
List() {
  ForEach(this.orders, (order: Order) => {
    ListItem() {
      Row() {
        Text(order.title)
        Button('Delete').onClick(() => { this.remove(order); })
      }
    }
  })
}

// After: fold context into the announced name (visible text "Delete" still contained—satisfies T-LABEL-06)
Button('Delete')
  .accessibilityText(`Delete: ${order.title}`)
  .onClick(() => { this.remove(order); })
// Or keep the name "Delete" and distinguish with description (satisfies both T-LABEL-06 and ambiguity)
Button('Delete')
  .accessibilityDescription(`Order ${order.title}`)
  .onClick(() => { this.remove(order); })
```
- Dynamic rule; `fix` never generates this edit; build context text from data templates (use resource placeholders for localization).
- If visually clear group headings exist ("Shipping address / Billing address"), group each section with `accessibilityGroup(true)+accessibilityText(...)`, or waive after confirming descriptions already distinguish them.

## T-ROLE-02 · Split Nested Clickable Controls (`A11Y-ROLE-002` / `A11Y-DYN-OVERLAP-001`)

```ets
// Before: clickable Row with a clickable Button inside — bubbling, focus conflict, overlapping hit areas
Row() {
  Text('Order card')
  Button('View details').onClick(() => { router.pushUrl({ url: 'pages/Detail' }); })
}
.onClick(() => { this.openOrder(); })

// After A (recommended): the whole card is one button, no nested interaction
Button() {
  Row() {
    Text('Order card').accessibilityLevel('no')
    Text('View details ›').accessibilityLevel('no')
  }
}
.width('100%')
.accessibilityText('Order card, view details')
.onClick(() => { this.openOrder(); })

// After B: parent container is informational only, interaction stays on explicit buttons
Row() {
  Text('Order card')
  Button('View details').onClick(() => { this.openOrder(); })
}
// Remove onClick from Row
```
- Engine never auto-edits (`review`, no automatic patch); after splitting, check visuals, 48vp hit areas and group copy.
- Same for "clickable card + inner favorite/share buttons": move inner buttons out of the clickable container, or make the parent non-clickable and trigger only via explicit buttons.

## T-CUSTOM-01 · Custom-Drawn/Embedded Component Semantics (`A11Y-CUSTOM-001`)

```ets
// Minimum viable: at least provide a readable description (when no inner interaction)
Canvas(this.canvasContext)
  .width(200).height(100)
  .accessibilityText('Seven-day sales trend chart: up 12% overall')

// More complete: provide virtual accessibility nodes for custom content (API 11+; verify CustomBuilder passing per SDK)
@Builder
ChartVirtualNode() {
  Column() {
    Text('Seven-day sales trend chart')
    Text('Up 12% overall, highest on Friday')
    Button('View data details').onClick(() => { this.openDetail(); })
  }
}

Canvas(this.canvasContext)
  .width(200).height(100)
  .accessibilityVirtualNode(this.ChartVirtualNode)
```
- Engine never generates virtual nodes (`add_virtual_node`, review, no edit); `params.virtual_node_supported` comes from capability probing.
- The `accessibilityVirtualNode` builder only generates accessibility nodes (no real layout/display); it may contain text and interactive controls (keep hit regions on the canvas synchronized so "readable but not visually present" controls do not occur).
- Embedded Web/Video/Map: describe content with `accessibilityText`; complex internal interactions need equivalent native accessible controls or virtual nodes in the page.
- ArkTS API < 11 has no `accessibilityVirtualNode`; provide descriptions + separate accessible controls instead.

## T-SIZE-02 · Overlapping Hit Areas (`A11Y-DYN-OVERLAP-001`)

- First eliminate nested click handling per T-ROLE-02;
- For overlapping adjacent buttons, check absolute positioning/negative margins/`responseRegion` expansion: shrink/align hit areas or place each button in its own layout cell (`Row` + `space`/`margin`);
- Do not shrink adjacent buttons below 48vp to remove overlap—adjust spacing or overall height so every hit area is ≥48vp and non-overlapping;
- Verify on device by comparing bounds in `dumpLayout -i` (`verify` replay should clear `A11Y-DYN-OVERLAP-001`).

## T-FONT-02 · Fixed Height and Large Fonts (`A11Y-FONT-002`)

```ets
// Before: height 20vp, fontSize 16fp — clipped with large fonts/wrapping
Text('Hint text')
  .height(20)
  .fontSize(16)

// After A (engine review edit: height adjusted to fontSize*1.5 = 24)
Text('Hint text')
  .height(24)
  .fontSize(16)

// After B (recommended for long/multi-line copy): no fixed height, minHeight for adaptivity
Text('Hint text')
  .fontSize(16)
  .constraintSize({ minHeight: 24 })
  .maxLines(3)
  .textOverflow({ overflow: TextOverflow.Ellipsis })
```
- For multi-line/long copy prefer removing fixed `height` and using `constraintSize` + `maxLines` + overflow strategy; verify manually under large system fonts.
- Engine generates `set_text_height` (review): replaces only the `height` value, not converting to `constraintSize`; choose After B per product needs.
