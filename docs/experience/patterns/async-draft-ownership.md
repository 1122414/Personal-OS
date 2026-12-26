# Async responses must own an input revision

## Signals and mechanism

An unsent learning question disappears after switching to materials, a successful slow request clears text entered while it was pending, or an older detail request overwrites a newer response. These have related ownership boundaries: transient components should not own topic-wide drafts, and a delayed callback cannot assume it still owns the current input or view.

## Diagnosis and handling

Keep text, selected material IDs, request IDs and draft revisions at the keyed topic workspace. A successful send clears only its submitted revision; failures keep the idempotency key unless the payload changes. Remove selections only when their material leaves the topic. For detail reads, assign a request sequence and ignore obsolete results and errors. Stop the loader on unmount, including reload attempts made by late mutation callbacks; restart it during effect setup for React Strict Mode.

## Supporting case and verification

Model and effort are part of a draft too. The same text with a different selection needs a new request ID. Switching partners should restore each draft and its own selection. A delayed model-list request must not overwrite the choices for another runtime. Verified 2026-12-21 with two independent chat drafts, a two-pane follow-up, reloaded channel defaults and [learning reducer regression](../../../tests/frontend/model-choice.test.js).

The browser reproduced the old “type → materials → chat → empty input” path on 2026-09-29. After the repair, “chat → materials → summary → chat” retained both the question and its selected material. Deterministic cases in [learning-state.test.js](../../../tests/frontend/learning-state.test.js) cover successful/failed sends, edits while waiting, changes away and back, unlinking selected materials, reversed response order, obsolete errors and stopped/restarted loaders.

Verification: unit scenarios and the tab-switch UI path verified once. The resumed in-app browser check on 2026-09-29 held a successful send response, entered a second question, and verified the second question survived. A simulated HTTP 503 retained that input; retry produced one saved question and then cleared the composer. Page identity, screenshot, DOM and console checks passed with fixed offline Agent replies. The earlier browser restoration blocker is resolved. This pattern was first applied to the learning workspace. The global workspace snapshot path is covered by the extension below; other editors still require their own draft-lifetime checks.

## Applicability limits

The draft lives in the mounted topic workspace; navigating to another topic, reloading, or exiting the app does not persist it. Request sequencing does not prove server-side write ordering or solve retries for non-idempotent APIs. These require separate acceptance criteria.

## Global snapshots and overlapping writes

The follow-up browser test reproduced a saved record appearing and then disappearing when a pre-save poll returned; SQLite still contained the record. A later poll can hide this regression quickly, so release the captured response before the next poll and check the named item immediately. Do not restore unsafe code merely to reproduce it.

The global coordinator in [workspaceRequests.js](../../../src/workspaceRequests.js) invalidates reads when a mutation starts. A single mutation can publish its response directly. When writes overlap, neither launch order nor response order establishes which snapshot is newest: wait for all writes to settle, then read once. Skip background reads while writes are pending. A failed reconciliation read returns a warning without converting the completed write into a failure or repeating it. Track outstanding operations independently, and cancel notification timers when their notice changes. Summary autosave uses the same coordinator while retaining local error handling.

Verified once in 8 deterministic cases in [workspace-requests.test.js](../../../tests/frontend/workspace-requests.test.js), plus browser flows for old-poll replay, overlapping record/state writes, persistent error notification, quiet summary autosave, and summary revision conflict preserving typed input. The global strategy intentionally defers visible snapshots during overlapping writes. Its coverage is one mounted app instance; it does not establish distributed write ordering or persist unsent drafts across restarts.

## A visible peer answer can arrive before the writer finishes (2026-12-21)

A browser check saw a completed peer message, typed a follow-up and pressed Return while the writer was still integrating. The draft remained unsent. Treat the enabled send control as the condition for delivery, keep the draft by session, and explain why it is still waiting. Do not silently auto-send after the user may have changed their mind. Verified once in the browser at `6b4ba8e`, including Return during work, explicit send when ready, and unchanged writer evidence. See [Sessions](../../../src/desk/Sessions.jsx) and [P03](../../mission/verification.md).
## The selected project belongs to the draft (2026-12-21)

A first-project fallback made independent work impossible whenever the user already had registered projects. The previous empty-start action still registered a project. The main composer now stores an explicit selection per partner draft. Starting a task without a project requires a distinct scope checked by the server. Clearing the selection removes references and saved routing. Project-linked tasks keep their original scope.

Browser verification initially showed Cancel navigating to a previously opened session. Returning to the dispatch origin preserved the current text and project on retest. Also verified adding and canceling a project, switching back to independent work with registered projects, and independent native execution against a local reply. [Mission tests](../../../tests/test_missions.py) cover rejection of conflicting inputs and continuation after restart. Drafts remain in memory only.

The [V3 prototype](../../../plan_/12.21/ui-preview-v3.html) exposed a synchronous variant. Switching from a saved team to a project without one updated the rules but left the previous roles visible. In `changeProject` and `restoreProfile`, keep a separate team draft for each project and for the unassigned state. Restore the owner, role text, models and effort together, using defaults for a new scope. Verified in Chromium with 23 sample projects by switching A → B → A → unassigned → B → A and checking unsent role edits and owners. This check covers only the prototype.

Repeated the switch sequence in the [V4 prototype](../../../plan_/12.21/ui-preview-v4.html) on 2026-12-22. Chromium restored A's four roles, owner, Kimi Max setting and draft descriptions, B's pair with Claude, and the unassigned defaults. The shared goal stayed intact. Check the visible agent badges as well as the model selector after each switch.

## Dispatch from a private conversation (2026-12-21)

The old private prompt deliberately denied delegation. Editing the prompt alone leaves the speaker without a service receipt. Route explicit owner commands through the existing mission actions, persist the turn and request together, then display current results by mission ID. Text supplied as a research subject can name another provider. Check the recipient separately from mentions. “叫停 Kimi” must take precedence over the assignment verb “叫”.

Verified once with [conversation tests](../../../tests/test_conductor.py) and desktop/narrow browser views against local doubles. An early run ended in a checkmark without accessible status text. Verify the actual label after human acceptance. Track the scroll container and its content during streamed status and viewport changes. Conversation mode, selected project, target version and attachments travel with the same draft. Keep private-only mode after a successful send, clear one-time delegation.


### Incomplete assignment (2026-12-21)

A bare recipient such as “派 Kimi 干活” gives no deliverable. Clearing the input after the clarification can lose the named recipient, while inferring it later from a private transcript can misroute an unrelated message. The receipt supplies an editable prefix only. The [draft hook](../../../src/desk/parts.jsx) applies it only to the submitted draft, generates a new request ID and drops the hint when edited away. Verified with [conductor tests](../../../tests/test_conductor.py) and a browser fixture that canceled the suggestion, repeated it and completed a single standalone assignment. No cross-provider claim follows from that fixture.

### Native jobs can finish between polls (2026-12-22)

A client submitted and finished a short task while both running-job samples were empty. The UI waited for the next full snapshot, making a valid submission look lost. Include a small activity marker in the authenticated lightweight poll and refresh the full snapshot on change. Preserve request ordering, avoid using a heartbeat as a change signal and deduplicate the notification by goal.

The [poller](../../../src/useWorkspaceData.js) and [activity transition test](../../../tests/test_native.py) cover the signal. Verified once in an isolated browser connected to the installed stdio adapter. A short request and its result appeared after the next activity poll without a manual refresh. The adapter client and worker replies were scripted.

## Dispatch scope and delayed navigation (2026-12-26)

The prototype checks above do not cover the packaged [dispatch form](../../../src/desk/Dispatch.jsx). In 0.6.0 build 12, leaving for Todos and reopening New Task discarded the goal, project, mode and check. Switching projects within the form did the opposite. Set up a pair in A with an attachment, assignment and path check. Select B, change the goal and reselect pair. Intercepting the outgoing request before transport showed B's project ID with all three A fields. No task was sent. Keep drafts in memory by scope, recheck authority on restore and verify the serialized request.

Hold a successful welcome send until the user starts typing to the other partner. The [chat callback](../../../src/desk/Companion.jsx) reopened the first partner. The second draft survived. A late create response also reopened a task after leaving for Todos. Check current navigation intent before redirecting as well as input ownership before clearing. Both paths reproduced once in isolated Chromium. These findings were open in build 12.

## Scope and retry ownership in 0.7.0 (2026-12-27)

Build 12's three draft problems above were reproduced before the change. In [dispatchDraft.js](../../../src/desk/dispatchDraft.js) the owner includes the source and stable project ID or the explicit standalone scope. A conversation can also target one mission. Attachments stay in memory. Capture the navigation before the request and check it again before opening a conversation or delivery. Independently compare the draft identity before clearing anything.

A recorded refusal needs a new request ID when the user retries after granting access. A lost HTTP reply must reuse the previous ID. Repeatedly verified in isolated Chromium with selected projects, a pending send, a late create and a refused workflow followed by reauthorization. [Draft tests](../../../tests/frontend/dispatch-draft.test.js) cover state transitions. A process restart still clears unsent drafts.
