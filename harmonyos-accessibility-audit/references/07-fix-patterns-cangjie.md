# 07 · Fix Templates for Cangjie (.cj)

Applies to Cangjie HarmonyOS projects (`entry/src/main/cangjie/*.cj`, UI declarations using `kit.UIKit.*`).

## 0. Cangjie Version and API Constraints (Read First)

- Cangjie universal accessibility attributes (`accessibilityText` / `accessibilityDescription` / `accessibilityLevel` / `accessibilityGroup` / `accessibilityVirtualNode` / `accessibilityTextHint`, etc.) are documented with a **minimum API version of 19**. If project `api_version < 19`, verify actual support in the current SDK first; only emit manual templates, not applied edits, when uncertain.
- Documented signatures (all return `This`, chainable):
  ```cangjie
  public func accessibilityGroup(value: Bool): This
  public func accessibilityText(value: String): This
  public func accessibilityText(value: AppResource): This
  public func accessibilityDescription(value: String): This
  public func accessibilityDescription(value: AppResource): This
  public func accessibilityLevel(value: String): This          // "auto" | "yes" | "no" | "no-hide-descendants"
  public func accessibilityTextHint(value: String): This
  public func accessibilityVirtualNode(builder: () -> Unit): This
  ```
- Current Cangjie docs provide **no** standalone `accessibilityRole` / `accessibilityChecked` / `accessibilitySelected` universal attributes. Therefore:
  - Missing role → let a semantic `Button` carry the click (do not leave `onClick` on `Image`/`Text`/`Row`);
  - Checkbox/switch → use `Checkbox` / `Toggle` / `Radio` (per current SDK constructors/callbacks);
  - Do not copy ArkTS `.accessibilityRole(...)` or `.accessibilityChecked(...)` into Cangjie.
- Cangjie events appear both with parenthesized closures and **trailing blocks** (the parser supports both):
  ```cangjie
  Button("Submit").onClick {
      evt => this.submit()
  }
  // or
  Button("Submit").onClick({ evt => this.submit() })
  ```
- Resources and dynamic strings:
  - String resources: `@r(app.string.xxx)`; images: `@r(app.media.play)`;
  - Dynamic accessibility text uses `if (...) { "A" } else { "B" }` expressions (official state-toggle example uses this form).

---

## T-LABEL-01 · Add an Accessible Name (`A11Y-NAME-001` / `A11Y-NAME-007`)

```cangjie
// Before: screen reader only says "image" or the icon name
Image(@r(app.media.play))
    .width(32).height(32)
    .onClick {
        evt => this.isPlaying = !this.isPlaying
    }

// After (minimal: add name; see T-ROLE-01 for role)
Image(@r(app.media.play))
    .width(32).height(32)
    .onClick {
        evt => this.isPlaying = !this.isPlaying
    }
    .accessibilityText("Play")
```

```cangjie
// Using a string resource (recommended for localization)
Image(@r(app.media.play))
    .accessibilityText(@r(app.string.a11y_play))
```

- **Engine edit**: `add_label` inserts `.accessibilityText("...")` at the end of the chain on a new line (Cangjie uses double-quoted literals).
- **Safety**: contract/config label → `safe` (non-image) per rules; no business name → `manual` (never write TODO into source).
- Description-only (NAME-007): promote the primary meaning to `accessibilityText(...)`, keep `accessibilityDescription(...)` as supplementary info.

---

## T-LABEL-02 · Image: Name or Hide (`A11Y-NAME-002`)

```cangjie
// A: meaningful → name it (confirm content with business)
Image(@r(app.media.banner))
    .width(100.percent)
    .height(120)
    .accessibilityText("Spring sale banner")

// B: purely decorative (divider/background/decorative icon) → hide from screen readers
Image(@r(app.media.divider))
    .accessibilityLevel("no")
```

- Note: Cangjie's level argument is a **double-quoted string** `"no"`, not ArkTS single quotes.
- Engine `label_or_hide` never picks automatically (review); decide by whether the image conveys information.

---

## T-LABEL-03 · Input Labels (`A11Y-NAME-003/004`)

```cangjie
// Before: placeholder only
TextInput(placeholder: "Phone number").width(100.percent)

// After
TextInput(placeholder: "Phone number")
    .width(100.percent)
    .accessibilityText("Phone number")
    // Optional format hint (API 19+):
    // .accessibilityDescription("Enter an 11-digit mobile number")
```
(Use named-argument syntax per current SDK examples; the key is keeping the placeholder while providing a persistent business label via `accessibilityText`.)

- Engine edit: appends `.accessibilityText("...")`; inferred from placeholder → `review` (confirm placeholder is not an example value).

---

## T-LABEL-04 · Clean Control-Type Words / Instructions from Names (`A11Y-NAME-005`)

```cangjie
// Before
Button("Double tap to open").onClick { ... }
Button("Submit").accessibilityText("Submit button")

// After
Button("Double tap to open").onClick { ... }   // visible copy change is a product decision
Button("Submit").accessibilityText("Submit")
```
- Instruction phrases in literal `accessibilityText` can be cleaned by the engine (`safe` if non-empty after cleaning); changing visible `Button("...")` copy is not auto-edited, only a `review` suggestion.

---

## T-LABEL-05 · Dynamic Name (`A11Y-NAME-006`)

```cangjie
// Before: still says "Play" after toggling
Image(@r(app.media.play)).onClick {
    evt => this.isPlaying = !this.isPlaying
}.accessibilityText("Play")

// After: Cangjie if-expression as the accessibilityText argument
Image(@r(app.media.play)).onClick {
    evt => this.isPlaying = !this.isPlaying
}.accessibilityText(if (this.isPlaying) { "Pause" } else { "Play" })
```

- **Engine edit**: `dynamic_label` replaces an existing `accessibilityText(...)` argument with `if (this.<var>) { "<true_label>" } else { "<false_label>" }`, or appends the modifier.
- **Label sources**: `.a11y-audit.json` → `label_pairs.isPlaying = {"true": "Pause", "false": "Play"}`. Config + existing `accessibilityText` → `safe`; append or icon heuristic → `review`; no config and no icon hint → `manual` (todo names the key).
- The official state-toggle example uses `accessibilityText(if (this.isPlaying) { "Play" } else { "Pause" })`—this is the standard Cangjie way to express dynamic names.

---

## T-ROLE-01 · Missing Role (`A11Y-ROLE-001`) — Use Semantic Components Instead of Role Attributes

Cangjie has no `accessibilityRole` to copy; lift the click to `Button`:

### Icon button
```cangjie
// Before: Image binds onClick; screen reader does not say "button"
Image(@r(app.media.play))
    .width(32).height(32)
    .accessibilityText("Play")
    .onClick {
        evt => this.isPlaying = !this.isPlaying
    }

// After: outer Button carries semantics and click; inner image hidden from screen readers
Button {
    Image(@r(app.media.play))
        .width(24).height(24)
        .accessibilityLevel("no")
}
.width(48).height(48)
.accessibilityText(if (this.isPlaying) { "Pause" } else { "Play" })
.onClick {
    evt => this.isPlaying = !this.isPlaying
}
```
> If the current SDK/compiler uses a different child syntax for `Button` (e.g. `Button() { ... }`), follow its examples; the core requirements are: **click on Button, name on Button, inner image hidden from accessibility**.

### Clickable text → Button
```cangjie
// Before
Text("Submit").onClick {
    evt => this.submit()
}

// After (button)
Button("Submit").onClick {
    evt => this.submit()
}
// To keep a Text look: wrap in Button and adjust background/padding by design; hide the Text child with
// accessibilityLevel("no") and put the name on Button via accessibilityText("Submit").
```

### Clickable composite card → Button + merged inner info
```cangjie
// Before: click on Row; child Texts get individual focus
Row {
    Text("Messages")
    Text("3 unread")
}.onClick {
    evt => this.openMessages()
}

// After
Button {
    Row {
        Text("Messages").accessibilityLevel("no")
        Text("3 unread").accessibilityLevel("no")
    }
}
.width(100.percent)
.accessibilityText("Messages, 3 unread")
.onClick {
    evt => this.openMessages()
}
```
- **Engine**: `add_role` for Cangjie always uses `strategy=wrap_semantic_button`, `safety=review`, no automatic edit (structural rewrite; implement manually or after review).
- Do not treat `.accessibilityGroup(true)` as a role fix: grouping only merges focus; the screen reader still does not announce Row as a button.

---

## T-STATE-01 · Custom Checkbox/Switch → Semantic Component (`A11Y-STATE-001`)

```cangjie
// Before: Image toggles agreed; screen reader does not know checked state
Image(@r(app.media.ic_check))
    .width(40).height(40)
    .onClick {
        evt => this.agreed = !this.agreed
    }

// After: use Radio/Checkbox/Toggle semantic controls (pick per current SDK examples)
// e.g. the official docs' Radio form:
Radio(value: "agree", group: "agreement")
    .checked(this.agreed)
    .accessibilityText("Agree to user agreement")
    .onChange {
        isChecked: Bool => this.agreed = isChecked
    }

// For switches, Toggle (constructor args per SDK):
Toggle(isOn: this.notificationOn)
    .accessibilityText("Notifications")
    .onChange {
        isOn: Bool => this.notificationOn = isOn
    }
```
- Cangjie docs have no universal `accessibilityChecked/Selected`; a custom-drawn control must use `accessibilityVirtualNode` to expose virtual semantic nodes (e.g. a Checkbox description via `@Builder` + `bind`, see official "accessibilityVirtualNode" docs) or simply use standard controls.
- Engine: `semantic_toggle` (review, no automatic edit).

---

## T-STATE-02 · Disabled State (`A11Y-STATE-002`)

```cangjie
// Before: dimmed only
Button("Submit")
    .opacity(this.canSubmit ? 1 : 0.4)
    .onClick {
        evt => this.submit()
    }

// After: add enabled
Button("Submit")
    .enabled(this.canSubmit)
    .opacity(this.canSubmit ? 1 : 0.4)
    .onClick {
        evt => this.submit()
    }
```
(Cangjie ternary/conditional syntax per your language version; alternatively use `if (this.canSubmit) { 1 } else { 0.4 }` as already used in the project. The key is exposing disabled state via `.enabled(...)`, not opacity alone.)

---

## T-LEVEL-01 / 02 / 03 · Accessibility Levels

```cangjie
// LEVEL-001: interactive control hidden
// Before
Button("OK").accessibilityLevel("no").onClick { evt => this.submit() }
// After (engine edit, safe)
Button("OK").accessibilityLevel("yes").onClick { evt => this.submit() }

// LEVEL-002: no-hide-descendants swallows child interactions
// Before
Column {
    Button("Retry").onClick { evt => this.retry() }
    Image(@r(app.media.divider))
}.accessibilityLevel("no-hide-descendants")
// After
Column {
    Button("Retry").onClick { evt => this.retry() }
    Image(@r(app.media.divider)).accessibilityLevel("no")
}.accessibilityLevel("auto")   // or remove the attribute (review)

// LEVEL-003: informational text hidden with no
Text("3 attempts left").accessibilityLevel("no")   // Before
Text("3 attempts left")                            // After (remove hiding, review)
```
- Official docs: `accessibilityLevel("no")` hides only the current component; `no-hide-descendants` hides the component and all children; `auto` means yes for some components, no for others. Never use `no-hide-descendants` on containers with interactive children.

---

## T-GROUP-01 · Merge Composite Container into One Focus Stop (`A11Y-GROUP-002`)

```cangjie
// Before
Row {
    Text("Messages")
    Text("3 unread")
}.onClick {
    evt => this.openMessages()
}

// After
Row {
    Text("Messages")
    Text("3 unread")
}
.accessibilityGroup(true)
.accessibilityText("Messages, 3 unread")
.onClick {
    evt => this.openMessages()
}
```
Official notes:
- With `accessibilityGroup(true)`, the component and all children become one selectable unit and accessibility services stop considering children;
- If the group has no text property and no `accessibilityText`, it concatenates children's **general display text** (depth-first); child `accessibilityText` is not concatenated automatically;
- To override merged content, set `accessibilityText("...")` on the group node.

Engine `group_and_label` appends `.accessibilityGroup(true)` / `.accessibilityText("...")` (review).

---

## T-GROUP-02 / 03 / 04 / 05

```cangjie
// GROUP-002 content: group + merged copy
Row {
    Text("08:30")
    Text("Beijing")
}
.accessibilityGroup(true)
.accessibilityText("Time 08:30, Beijing")
```
- **T-GROUP-02 (explicit yes on child)**: change child `.accessibilityLevel("yes")` to `"auto"` or remove (review).
- **T-GROUP-03 (empty group)**: `.accessibilityGroup(true)` with no text/concatenable child text → add `accessibilityText` or remove grouping (manual).
- **T-GROUP-04 (group with interactive children)**:
  ```cangjie
  // Before: Toggle swallowed by group
  Row {
      Text("Notifications")
      Toggle(isOn: this.notificationOn).onChange { isOn: Bool => this.notificationOn = isOn }
  }
  .accessibilityGroup(true)
  .accessibilityText("Notifications switch")

  // After: group the info, keep interaction independent
  Row {
      Row {
          Text("Notifications")
          Text("Receive push messages")
      }
      .accessibilityGroup(true)
      .accessibilityText("Notifications, receive push messages")

      Toggle(isOn: this.notificationOn)
          .accessibilityText("Notifications switch")
          .onChange { isOn: Bool => this.notificationOn = isOn }
  }
  ```
- **T-GROUP-05 (focus order)**: align declaration order with visual reading order; avoid absolute positioning that breaks it; review/manual.

---

## T-SIZE-01 · Touch Target ≥ 48x48vp

```cangjie
// Before
Button("Add").width(24).height(24).onClick { evt => this.add() }

// After A: enlarge directly
Button("Add").width(48).height(48).onClick { evt => this.add() }

// After B: icon button — 48 outer frame + 24 icon
Button {
    Image(@r(app.media.add)).width(24).height(24).accessibilityLevel("no")
}
.width(48).height(48)
.accessibilityText("Add")
.onClick { evt => this.add() }
```
- Cangjie numeric dimensions default to vp (`.width(48)`); `100.percent` means percentage. Engine never auto-edits sizes (review); threshold configurable via `min_touch_target_vp`.

---

## T-COLOR-01 / T-FONT-01 · Contrast and Font Size

```cangjie
// Before: #777777 on #888888 ≈ 1.26:1 (GRAY on BLACK is 5.3:1 and passes; example uses low contrast)
Text("Low contrast text")
    .fontColor("#777777")
    .backgroundColor("#888888")
// After (engine review edit replaces fontColor):
Text("Low contrast text")
    .fontColor("#000000")          // engine may output Color.BLACK / Color.WHITE for black/white
    .backgroundColor("#888888")

// Font size: <12fp → raise (engine review edit)
Text("Fine print").fontSize(10)   // Before
Text("Fine print").fontSize(14)   // After
```
- Cangjie colors accept named constants (`Color.RED`, `Color.GRAY`) or hex strings; engine `color_literal` emits `Color.BLACK`/`Color.WHITE` for `#000000`/`#FFFFFF`, otherwise `"#RRGGBB"`.
- Resource/theme colors are not parsed; verify manually.

---

## T-I18N-01 · Resource-Based Accessibility Text (`A11Y-NAME-008`)

```cangjie
// Before
Row { ... }.accessibilityText("Time 08:30, Beijing")

// After
Row { ... }.accessibilityText(@r(app.string.a11y_time_city))
```
```json
// resources/base/element/string.json
{"string": [{"name": "a11y_time_city", "value": "Time 08:30, Beijing"}]}
// resources/en_US/element/string.json
{"string": [{"name": "a11y_time_city", "value": "Time 08:30, Beijing"}]}
```
- `accessibilityText(AppResource)` overload is explicitly documented in Cangjie; review, not auto-edited (resource keys/translations need humans/business).

---

## Proactive Announcements (Important Dynamic Changes, Manual Template, Not an Automatic Rule)

Cangjie docs "dynamic content change scenario" API usage (for errors, network loss, countdown end, etc.):

```cangjie
import kit.AccessibilityKit.*

var eventInfo: EventInfo = EventInfo(
    `type`: EventType.EVENTTYPE_ANNOUNCEFORACCESSIBILITY,
    bundleName: "com.example.pagesrouter", // replace with the current app's bundle name
    triggerAction: Action.ACTION_COMMON
)
eventInfo.textAnnouncedForAccessibility = "Network connection lost. Please check your network settings."
sendAccessibilityEvent(eventInfo)
```

- Announce only when the change has a **necessary notification/guidance purpose**; avoid announcing every list refresh or keystroke.
- Bundle name, event type constants and `EventInfo` fields follow the current SDK `kit.AccessibilityKit` docs; the engine never inserts such code automatically—confirm with product, implement manually, and record in the human checklist.

Other official adaptation scenarios (record in human confirmation / manual templates):
- Control state changes (play/pause): dynamic `accessibilityText(if (...) { ... } else { ... })`;
- Operation errors: do not rely on color alone; provide a speakable error text/announcement;
- Multi-dimensional nesting: avoid duplicate parent/child reading; annotate the parent group (`.accessibilityGroup(true)` + `.accessibilityText(...)` or merge text);
- Focus reset after a control disappears: official example requests focus to a component with `.id("...")` via `EventType.EVENTTYPE_REQUESTFOCUSFORACCESSIBILITY` + `eventInfo.customId = "<component id>"` + `sendAccessibilityEvent(eventInfo)` (integrate manually based on the page's actual focus target).

---

## Cangjie Post-Fix Verification Checklist

- After `fix --apply` (safe: e.g. `.accessibilityLevel("no")` → `"yes"`, configured dynamic names), run `verify --build-cmd "<Cangjie project build or cjpm/hvigor command>"`;
- Check `verification.json`: matching rules resolved, no new critical/serious findings, build passed;
- Hybrid same-path recapture: runtime node has a name, `button` type (if converted to Button), duplicates gone;
- Manual screen reader walkthrough: announced copy and state transitions, single focus after grouping, interactive children not swallowed, hit areas, dynamic announcements do not interrupt.

---

# v2 Extension Templates (Cangjie)

## T-LABEL-06 · Label in Name (`A11Y-NAME-009` / `A11Y-DYN-NAME-004`)

```cangjie
// Before: shows "Submit", announces "Send"
Button("Submit")
    .accessibilityText("Send")
    .onClick { evt => this.submit() }

// After (engine can replace, review)
Button("Submit")
    .accessibilityText("Submit")
    .onClick { evt => this.submit() }
// Or: .accessibilityText("Submit, send the form to the reviewer")
```
Do not change visible copy to fit the announced name; each branch of a dynamic name should contain the corresponding visible text (when the button itself displays text).

## T-LABEL-07 · Remove Duplicate Description (`A11Y-NAME-010`, safe auto-edit)

```cangjie
// Before: announces "Save, Save"
Button("Save")
    .accessibilityText("Save")
    .accessibilityDescription("Save")
// After: remove accessibilityDescription("Save")
Button("Save")
    .accessibilityText("Save")
```
If explanation is needed, add extra information (e.g. "Overwrites the cloud version").

## T-LABEL-08 · Progress/Loading State Text (`A11Y-PROGRESS-001`)

```cangjie
LoadingProgress().width(40).height(40).accessibilityText("Loading")   // review suggestion

Progress(value: this.downloaded, total: 100)   // argument names per SDK examples
    .accessibilityText("Downloaded ${this.downloaded}%")   // string interpolation/format per project conventions
```
- Engine suggests `"Loading"` for `LoadingProgress`; `Progress/Gauge` without config is manual—provide a dynamic progress format in config/contracts.
- Avoid announcing every 1% to prevent interruption; update the name at key points (start/finish/failure/every 10%).

## T-LABEL-09 · Same-Name Control Context (`A11Y-DYN-AMBIGUOUS-001`)

```cangjie
// Add data context to each row's "Delete" (visible text still contained)
Button("Delete").accessibilityText("Delete: ${order.title}").onClick { evt => this.remove(order) }
// Or keep the name "Delete" and distinguish with description
Button("Delete").accessibilityDescription("Order ${order.title}").onClick { evt => this.remove(order) }
```
Dynamic rule; no automatic edit; build context text from data templates and use resource placeholders for localization.

## T-ROLE-02 · Split Nested Interaction (`A11Y-ROLE-002` / `A11Y-DYN-OVERLAP-001`)

```cangjie
// Before: Row and inner Button both clickable
Row {
    Text("Order card")
    Button("View details").onClick { evt => this.openOrder() }
}.onClick { evt => this.openOrder() }

// After: one button for the whole card
Button {
    Row {
        Text("Order card").accessibilityLevel("no")
        Text("View details ›").accessibilityLevel("no")
    }
}
.width(100.percent)
.accessibilityText("Order card, view details")
.onClick { evt => this.openOrder() }
```
Or remove the parent click and keep only explicit buttons. Never hide nested clicks behind `accessibilityGroup(true)` (it swallows child interactions and triggers GROUP-004).

## T-CUSTOM-01 · Custom-Drawn/Embedded Content Semantics (`A11Y-CUSTOM-001`)

```cangjie
// Minimum viable: readable description
Canvas(this.canvasContext)
    .width(200).height(100)
    .accessibilityText("Seven-day sales trend chart: up 12% overall")

// Complex content: accessibilityVirtualNode(builder: () -> Unit) combined with @Builder and bind
// Signature: public func accessibilityVirtualNode(builder: () -> Unit): This
// See the current SDK "accessibilityVirtualNode" docs for builder/bind usage;
// virtual nodes only generate accessibility info (no real layout/display) and may contain text/interactive semantic nodes.
```
- Engine `add_virtual_node` is review with no automatic edit; if the current SDK/API <19 lacks virtual nodes, use `accessibilityText` + equivalent accessible controls in the page.

## T-SIZE-02 · Overlapping Hit Areas (`A11Y-DYN-OVERLAP-001`)

- Split nested clicks first (T-ROLE-02); for adjacent overlapping buttons, adjust layout spacing/alignment and shrink excessive `responseRegion`; keep each hit area ≥48vp and non-overlapping;
- After `verify` same-path replay, compare `dumpLayout -i` bounds.

## T-FONT-02 · Fixed Height and Large Fonts (`A11Y-FONT-002`)

```cangjie
// Before: height(20) + fontSize(16)
Text("Hint text").height(20).fontSize(16)
// After A (engine review edit: height → 24)
Text("Hint text").height(24).fontSize(16)
// After B: remove fixed height, use constraints/adaptivity (per SDK-supported modifiers)
Text("Hint text")
    .fontSize(16)
    .constraintSize(minHeight: 24)
```
For multi-line/long copy prefer adaptive height with line limits/ellipsis; regress with large system fonts.
