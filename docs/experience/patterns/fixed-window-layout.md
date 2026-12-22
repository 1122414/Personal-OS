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
