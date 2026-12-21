# Preserving intent across shell navigation

When the destination opens in a different shell, inspect notifications, references and modal callbacks as well as the rail. A direct link can lose a nested message ID if a parent normalizes the hash before its child mounts. Parse the whole intent once and pass the anchor to the mounted reader. On a stale task ID, leave the detail empty until the user makes a new selection. Never fall back to dispatching the first row.

For an embedded reader that fails only with imported history, compare the main state contract with the reader. The source collection intentionally stays out of state. Load only the selected collection through a same-origin, paged endpoint. Preserve returned data ownership when using a task row to open a team goal. Test with both standalone and mission-managed runs.

Verified 2026-12-21 on one build with old links at three widths, multiple citations on the same topic, historical messages, a missing task ID and an isolated backup restore. Browser checks do not prove that a real system notification was clicked. See [route tests](../../../tests/frontend/deskRoutes.test.js), [desktop session tests](../../../tests/test_desktop.py), and [acceptance cases](../../mission/verification.md#单一工作台复验--030).

## Task list arriving after a link

Reproduced on the packaged 0.3.0 frontend. The backend already knew the new writer, but the mounted workbench only had the initial goal. Refreshing state alone did not rerun a handler tied solely to the navigation request. A second click worked. Test by creating a goal in a separate local request, then opening its writer link before the next poll. Re-check the selected link against fresh state only while that intent remains active. In the isolated 0.3.1 checks, both notification target kinds resolved, and a delayed response could not redirect the user after manual selection or leaving the queue. See `taskLink` in [routes.js](../../../src/desk/routes.js) and [the ownership regression](../../../tests/frontend/deskRoutes.test.js).
