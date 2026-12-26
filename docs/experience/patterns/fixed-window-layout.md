# Fixed window layout

## Signals and mechanism

The desktop window displayed a scrollbar for the entire interface. In [`src/styles.css`](../../../src/styles.css), `.app-shell` used `min-height:100vh` while `.page` and several grids/panels had large minimum heights. Their combined size could exceed the window, so the outer document scrolled.

## Handling and limits

Keep the root and shell at the viewport height. Give nested flex/grid containers `min-height:0` so they can shrink, then allow scrolling in content panels. The Today dashboard needs explicit grid rows and its action buttons outside its scrolling list. For narrow or short windows, scroll the main content region instead of clipping controls. This pattern applies to the desktop client layout; it does not imply that every panel should be fixed height on small screens.

## Verification

After rebuilding the macOS app, the Today, Tasks and Settings screens filled the window without an outer page scrollbar. The Today action buttons and all four overview cards remained visible at the normal window size. Verified once on 2026-09-23.

## Session panes (2026-12-21)

The [desk](../../../src/desk/desk.css) uses independent scroll regions. At 390 pixels, preserve both pane IDs but show the active session, with controls for switching. At 1440 pixels, verify the two panes, the scrollable result, the task decision list and restored pane widths. The browser passes and the native WebKit preview in [P06](../../mission/verification.md) checked these layouts. Narrow browser tests do not cover a physical phone.

## Responsive rules surviving a layout change (2026-12-22)

The [V4 prototype](../../../plan_/12.21/ui-preview-v4.html) looked correct at 1440 × 900. At 1280 × 800 a previous height query added an 18px bottom margin to `.desk-head`, canceling the composer's negative margin. At 390px the former status icon's 14px grid column captured the task title after the icon became a pseudo-element.

Measure the banner bottom minus the composer top at both heights. Recheck grid tracks when removing an in-flow child. Size the handoff steps against `.queue` so a sidebar change can restore the wider arrangement. Chromium verified the 18px overlap across nine widths from 340 to 1440px. A separate check covered horizontal overflow in nine views at ten sizes. An offscreen WKWebView verified the desktop dimensions. These results apply to the local prototype.

## Overflowing rail menus (2026-12-22)

The art theme popover is 274px wide and sits in a 244px rail. `.s-rail` uses `backdrop-filter`, which creates a stacking context, while the later `.s-stage` sibling paints above that overflow. The popover still looked complete, but `elementFromPoint` on the auto-theme switch and the right edge of each theme preview hit `.s-welcome`. Raising `.s-rail` to `position:relative; z-index:18` and `.s-stage` to `z-index:1` restored hits. After the change, the switch center and preview right edge resolved to the popover controls, and enabling auto theme switched the 15:15 clock to amber. Check overflowing rail menus with hit-testing, not only screenshots. Narrow automation screenshots can also crop a 1440px layout and hide the mission sign-off rail even when `getBoundingClientRect` reports the full width.

## Sign-off at desktop minimum size (2026-12-26)

In 0.6.0 build 12, [the narrow rule](../../../src/desk/desk.css) switches the task to a column at 1100 px and below. The sign-off panel takes its full content height before the task body gets any remaining space. A long result and review left the task body at zero height in a 900 × 620 viewport while acceptance remained clickable. At 1100 × 700 the body had 64 px in WebKit and 58 px in Chromium. Measure the body independently of document overflow. Collapsing the panel restored 566 px. A temporary single scrolling column with the journal closed exposed the file link and kept acceptance reachable in both Chromium and WKWebView. This experiment did not change build 12.

Test the [evening reminder](../../../src/TodoReminder.jsx) with pending items. Both engines rendered 4 × 4 buttons. In Chromium a title click left five pending items and clicking the button left four. Dismiss the reminder and immediately fill a new task. At 900 × 620 the notice received the hit at the enabled submit button's center until it expired. Check before and after the timer in [App.jsx](../../../src/App.jsx). Reproduced in both engines.

## Single scroll at the sign-off breakpoint (2026-12-27)

Verified in 0.7.0 with Chromium and native WKWebView. Use the outer task scroll at widths up to 1100 px when the review pane is expanded. Give the body natural height in that case. Recheck the split layout at 1101 px and restore an independent body scroll if the user folds the review pane. Open a long review at 900 × 620, jump to the changed file, then open and dismiss confirmation. The body must stay reachable even when the decision is below the fold.

Measure the hit area with the reminder populated. A visible square alone gave a false positive. The new full row is at least 44 px high in both engines. Use a center hit test while the toast is present. The submit button must receive it. The main HTML no longer loads a remote font sheet. See [desk.css](../../../src/desk/desk.css) and [TodoReminder.jsx](../../../src/TodoReminder.jsx).
