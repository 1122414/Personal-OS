# Report directory reads and workspace startup

A desktop launch loaded the bundle assets and responded to an unauthenticated request with 403. The first state request never completed. A process sample showed an open-directory call with other requests waiting on locks. The regular database had a report root in a protected directory, while a clean Preview database did not. The sample alone cannot establish why the OS stalled.

The original snapshot called `report_index` under the database lock. Holding a temporary report directory read reproduced the blocked lock. Run directory scans outside that lock. [Workspace reads and action receipts](../../../src/api.js) both defer report scans. Only the mounted [report views](../../../src/useReportIndex.js) request the index. Retain the complete response for callers of the existing default snapshot.

On 2026-12-21 a simulated stall covered loading the desk, a task with two sessions and attachments, a direct follow-up and private chat. Returning to the report page after releasing the directory loaded the test article. See [the slow and denied directory cases](../../../tests/test_reports.py) and [desktop authorization tests](../../../tests/test_desktop.py). A signed app loading empty data alone cannot close this case.
