# Separate product identity from a personal theme

- Signals: UI documents call the workspace “属于博士自己的数字工作空间”; supplied home references include Skadi artwork and additional navigation items.
- Mechanism: descriptive copy from one personalized skin can be mistaken for the universal product identity or feature scope.
- Supporting case: on 2026-09-23 the user corrected this interpretation: Personal OS must remain general-purpose; 博士 is the Arknights protagonist's title, used by the developer personally; 浊心斯卡蒂 supplies the current theme imagery.
- Handling: distinguish generic product workflow from configurable nickname, character, artwork, and palette. Preserve supplied originals, but derive generated inner-page navigation from the product scope. Map themes by visual appearance, not greetings embedded in reference images.
- Limits: this clarification does not itself specify a full theme marketplace, avatar system, or additional V0.1 implementation work.
- Evidence: [asset index](../../reference-assets/README.md), [UI document](../../Personal-OSUI设计文档.md). User clarification confirmed once; this record is a design interpretation, not a software verification result.

## 2026-12-20 · The same character can greet a visitor and lead a private conversation

The user wants both characters to be present and to choose who takes the lead. The [visitor and owner layouts](../../reference-assets/2026-12-20-qing-yan/interfaces/07-mobile.jpg) show Qing in both contexts. Check which actions and information are visible when the speaker stays the same. The account determines access. The time of day, the artwork and the choice of speaker carry no authority. Reviewed once in static layouts. Runtime authorization and user preference remain unverified.

## Runtime check (2026-12-21)

The visual speaker can remain the same across audiences. A separate [static template](../../../src/guest/house.html) and sandboxed [preview](../../../src/desk/GuestPreview.jsx) receive only the two approved public scenes. Tests blocked access to the parent page and storage, and observed no external requests from the standalone guest document. A clean Git archive without the local illustration directory built and opened in WKWebView. Verified twice on this Mac. This does not cover an external website's authentication, old reference files in the repository or rights to publish art.


## Navigation without desktop authority (2026-12-21)

A public visitor and a signed-in site owner can choose the same portrait. Keep the account check on the site and recheck at navigation. Other programs can also open a custom scheme, so the local [invitation](../../../desktop/HouseInvitation.swift) accepts only two exact URLs, the standard app asks before navigation and the website receives no private data. Verified the [Swift parser](../../../scripts/check-house-invitation.swift) and the [public export allowlist](../../../tests/frontend/guest.test.js). An empty thread previously displayed the same welcome view even after opening a conversation. In a local browser fixture both partners now enter the composer on first visit, keep their own unsent drafts and ignore unknown destinations. This does not prove handoff from a deployed site.
