# Agent result text is not file evidence

- Signals: Codex reports file creation or modification, while the Task and Review pages say no separate artifact exists.
- Mechanism: an Agent's natural-language result is stored on `AgentRun` and `Task`, but does not populate `Artifact` or `ArtifactCreated` events by itself.
- Diagnosis: compare the reported path with the actual workspace, then inspect `agent_run`, `artifact`, and activity records. A valid result summary does not prove that a file changed.
- Handling: capture a bounded file metadata snapshot before and after each run, record created/modified/deleted files as artifacts, and show them next to the Agent result before approval. Treat the snapshot as evidence to inspect, not proof that the changes are correct.
- Limits: hidden paths, dependency/build directories, and workspaces over 20,000 visible files may be incomplete. A file modified and restored with the same size and timestamp can also evade this comparison.
- Supporting case: the 2026-09-23 browser acceptance run created `hello.txt`, but Review showed no artifact. A subsequent run modified that file; the updated Review showed `hello.txt · 修改 · 待审核`, and approval changed its status.
- Verification: `tests/test_store.py::StoreTests.test_agent_result_waits_for_user_review` and the isolated browser acceptance run; verified once.

## Failure-path counterexample (2026-09-29)

The [project audit](../../2026-09-29_project-audit-and-first-use.md), R04, re-ran the existing successful-run test and separately simulated a process that creates a visible file and then exits with code 1. The file existed and the task became Blocked, but no Artifact was recorded. At baseline `5205d68`, `Store._run_codex` only compares snapshots on success; cancellation/interruption can also return before that comparison.

The successful-run method remains useful but is not complete coverage of execution evidence. Inspect the real workspace even when a run failed or was canceled. A future repair should collect evidence for all terminal states after the process has stopped, retaining failure status and accounting for concurrent changes. The failure-path defect was verified once; cancellation/interruption omissions are code-based inferences here, not independently reproduced runs. No repair was applied in the audit.

## Repair verification (2026-09-29)

The repair persists the baseline on AgentRun and collects evidence after process termination on both success and error paths. Startup recovery collects missing evidence once and explicitly labels it as recovered, because other changes may have occurred since interruption. Overlapping workspaces cannot run concurrently inside this application. This does not prevent edits by external tools.

`tests/test_repairs.py` now covers failed/canceled processes, timeout, and restart after Running/Canceled records, alongside existing successful and client-close tests. All passed in the repair validation; these are simulated subprocesses and isolated workspaces, not evidence of a real cloud model's correctness. The old failure-path omission is repaired; metadata snapshot limitations still apply.

## Check what changed and which run delivered it (2026-12-21)

An early verifier counted twenty clicks on static text, transparent text or covered content. Require a visible, hittable control, a real change after the action and visible content at the target. Save the same step for the baseline and candidate. Bind it to the candidate digest, then recheck files and screenshots on acceptance. On macOS 14 or newer, an offscreen WKWebView can stall on inactive scheduling. The isolated [WebCheck](../../../desktop/WebCheck.swift) disables that throttling for its lifetime. [WebKit counterexamples](../../../tests/test_mission_web.py) passed repeatedly using system WebKit and synthetic model replies. This verifies specific actions and visible text, with no guarantee of pixel parity.

A second failure reproduced at `357ad22` when a writer failed but its old file still met the check. A question to the peer advanced Blocked to Ready using the peer answer. Check that the prior delivery is reviewable, retrieve the original writer run, and match the digest before allowing a separate follow-up. Store the peer response only in its own session. A fresh reviewer needs the task-wide updates, while a single-pane message stays with that pane. [Mission regressions](../../../tests/test_missions.py) and the isolated browser case in [P03](../../mission/verification.md) verified the correction in `6b4ba8e`.

### Conditional fixes need a fresh review (2026-12-22)

A review-first request can have three distinct outcomes. A pass leaves the conditional author idle. A concrete failure can invoke the named author and must return to the reviewer with the new candidate. An unknown result leaves a decision for the owner. A request explicitly restricted to reading cannot become a write after a failure. Treat an explicit question marker as a handoff to the owner and return the answer to the asking session.

Check the underlying file and text digests on submission and retrieval. When no objective check was configured, keep the review evidence but retain the manual judgment state. [Supervision cases](../../../tests/test_supervision.py) and [native cases](../../../tests/test_native.py) passed repeatedly with synthetic outputs. The [isolated desktop workflow](../../mission/verification.md#晴砚持续统筹与原生交接) also covered a staged file with distinct saved edits. No inference quality claim follows from the scripted reviewers.

### Old candidates outside staging (2026-12-22)

A successful `return_work` left a full `previous-*` sibling outside the temporary staging directory. Its cleanup could never reach that sibling. Keep the original for rollback until the second rename succeeds, then remove only that specific old directory. A wildcard risks deleting another handoff's recovery copy. [Native tests](../../../tests/test_native.py) reproduced the leak, then verified delivery, a failed second rename, retry and preservation of an unrelated sibling. A separate 24-round exercise left no additional copies. Cleanup is best effort and does not reclaim pre-existing or crash-interrupted copies.

### Native claim expiry and late delivery (2026-12-26)

One successful MCP request used to leave a client marked connected until the grant ended. Check recent contact separately from a request to claim work. Only a matching claim, revision and valid file read with an explicit stage can report progress. A reminder waits for the next client read. A passive status poll does not extend the lease.

Expire and retire pending writes under the same lock as return_work. Reassign only within the authorized pool after confirming that both the candidate and any read-only peer copy stayed intact. A silent CLI still owns its workspace. [Native handoff tests](../../../tests/test_native.py) cover reminder deduplication, late writes, unclaimed assignments, prior approval and pinned reviewers. Verified with real local sockets, synthetic workers and controlled clocks. An isolated browser run also observed the two-minute reminder. A receipt in one client does not establish that another idle editor is running.

## Comparing an accepted candidate to its original (2026-12-27)

A manifest holds hashes, not frozen text. Reading the project's current file as the old version can silently attribute later edits to the agent. [The preview path](../../../server/missions.py) checks the requested digest, candidate inventory and saved baseline. Read the original only for an unchanged project binding and verify the bytes and executable bit. Missing, replaced or oversized originals suppress the diff. A removed file can show verified original content, never a current file from a different location.

Verified once with a dirty working tree, staged and unstaged content, a changed mode, a deleted file, a replacement link, and candidate tampering in [test_review_diff_checks_frozen_bytes_and_preserves_private_source](../../../tests/test_missions.py). The WebKit fixture also exercised the text diff and the screenshot comparison. An inline filename missing from the change list is a prompt to check the claim, never a reason to fetch that path. Suppress hints for partial lists.
