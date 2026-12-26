# Verify choices at the native session boundary

A saved picker value alone cannot establish which setting reached the client. Partner chat and planning use Codex app-server, while execution and resume use CLI arguments. The old app-server adapter always sent Medium. A native thread can retain a previous override even if a later call omits its flag.

Keep the requested model and level on each run. Validate the combination against fresh local metadata, change only child-process arguments or environment, and keep channel defaults separate from explicit project choices. Resume with explicit levels. When a model changes or an override is cleared, carry recent history into a fresh session so the old value cannot silently persist.

On this Mac, the bundled WorkBuddy distribution contained only the lite entry. Its standard launcher failed while loading the full entry. Inspect packaged files before selecting the vendor-provided lite switch. Loading help can involve telemetry, so do not probe it during a normal view refresh.

The local provider in [check-macos-channels.py](../../../scripts/check-macos-channels.py) exercises genuine clients with synthetic replies. Read Codex turn metadata and the native Persistent directive. In the tested builds, the generic wire effort alone showed disabled for Persistent and XHigh for Ultra. Kimi exposes its choice under the thinking object. Check the second turn's native session ID and the selected level after a change. Never record private prompts, configuration files or request headers.

On 2026-12-21, both installed Codex entry points with Kimi passed ten local replies each, including live changes to High. [Unit tests](../../../tests/test_model_selection.py) exercise missing levels, stale metadata, process isolation and alternate command construction. This establishes local argument and protocol behavior only. It does not verify account access, cloud inference or quality.

## Attachments must reach the requested session

A successful text turn did not prove image input. In the 2026-12-21 local probe, Kimi print mode passed an @path as text. An ACP startup model flag alone also left the fixture default selected. Send image content blocks after setting the model on the created or resumed session. Keep the child environment consistent with the session effort. The environment took precedence in the tested Kimi build.

Use different image bytes for the initial task and a directed follow-up. Verify the bytes received at the local provider for both role orders and match the session IDs. A repeated image, a filename in the prompt, or a peer receiving the directed file must fail the check. Both Codex executables paired with Kimi passed this probe using synthetic responses. See [attachment tests](../../../tests/test_attachments.py) for input validation, storage and routing. These probes establish client behavior only for the tested builds and do not establish cloud vision support.

## A detected client may have several identities (2026-12-21)

The default provider and a subscription-backed model in the same client can use different routes. Keep discovery, explicit model ID, process acknowledgement and actual successful completion separate. A stale OAuth grant must not become another provider's job. Surface a specific sign-in message and leave the task blocked. A prior success is not proof that the last attempted route is still signed in.

Verified once on a real expired grant and independent ChatGPT sessions. [The local regression suite](../../../tests/test_conductor.py) also exercises a more recent login failure, model binding and reply isolation. No stored secret or custom endpoint is required to reproduce the tests.

### Subscription discovery and final outputs (2026-12-22)

Cursor returned success for its account status while both model-list commands reported an authentication failure. A selected product name cannot establish which account or version is usable. Require a matching model identifier from the intended client for named Opus requests. A reported mismatch, a login error or an incomplete receipt must remain visible. Avoid retrying through a standalone client or guessing another ID. A successful MCP handshake establishes the local tool protocol only.

A separate failure can occur after a valid model response. Mixing intermediate commentary into a final JSON response breaks structured planning. Keep the final answer by message ID and ignore commentary when collecting a decision. See [partner model tests](../../../tests/test_partner_models.py) and [supervision tests](../../../tests/test_supervision.py). Verified with local fixtures. The status discrepancy was observed on one installation, and live Opus inference remains unverified.

### Antigravity config discovery (2026-12-22)

The [documented global config](https://antigravity.google/docs/mcp/) lives under `~/.gemini/config/`. On one 2.42 installation, nine tool schemas appeared under `~/.gemini/antigravity/mcp/personal_os/` while `~/.gemini/antigravity/mcp_config.json` was absent. A cache directory alone cannot select a config. Check the client's displayed path and the [installer dry run](../../../README.md#原生客户端与换机). Test a sole alternate file separately from a fresh installation and a machine with both files. [Config tests](../../../tests/test_mcp_config.py) exercise all three using isolated homes. The alternate layout was tested with fixtures only.

### On-demand model catalog refresh and partner login signals (2026-12-24)

Three failure modes interact at the model picker boundary:

1. **Stale cache vs. explicit refresh**: `discover_models()` caches non-local CLI catalogs for 600 seconds. Without an explicit `refresh=1` bypass on `/api/agent_models` (and cache eviction on empty/login errors), users who sign in to a CLI still see stale failure states until TTL expiry. Meanwhile, keeping `catalog` only in component-local React state discards already-loaded lists when switching channels back and forth, whereas a module-level cache keyed by `runtime:stamp` preserves catalogs across switches without probing `onDemand` CLIs (`cursor`, `workbuddy`, `gemini`) during passive mounts.
2. **WorkBuddy catalog metadata**: `codebuddy --help` lists supported model IDs, while `~/.workbuddy/models.json` (or `~/.codebuddy/models.json`) holds non-sensitive display names, `supportsImages`, and `reasoning.supportedEfforts`. Enriching CLI-advertised IDs with local metadata (and falling back to local metadata only when `--help` yields none) surfaces effort options and friendly labels without reading auth/endpoint fields.
3. **Partner chat login errors**: `partner_turn` previously discarded `answer.error` behind a generic message and was ignored when computing `login_needed` (which only inspected `agent_runs`). Classifying `login_failure()` into `PartnerError(reason="login")` and including non-action `partner_turn` rows in `store.state()` / `conductor.capability()` ensures WorkBuddy/Cursor auth failures surface specific sign-in commands (`codebuddy` `/login`, `cursor-agent login`) and mark the channel as needing login.

Also note for `<select>` styling: `src/desk/tools.css` renders the dropdown chevron using two `linear-gradient` layers with two `background-position` values (`calc(100% - 14px) center, calc(100% - 10px) center`). Overriding `background-position` with a single value collapses both 4×4 triangles onto one point.

Verified on 2026-12-24 via [model selection tests](../../../tests/test_model_selection.py), [partner model tests](../../../tests/test_partner_models.py), full backend suite (350 tests), frontend tests (51 tests), and Chromium UI verification on isolated server. Live WorkBuddy/Cursor cloud inference remains unverified while both CLIs await local re-login on this Mac.

## Distinguish channel evidence from authorization (2026-12-26)

An available binary, a local model catalog, a successful conversation and a completed work order establish different facts. A saved team can also have a stale binary, model or project binding. Use [the common evidence projection](../../../server/channel_health.py) for settings, the partner response and planning. Check signatures again at dispatch. Keep explicit login checks outside the Store lock, retain only a typed result and timestamp, and ignore out-of-order or mismatched responses. The CLI status cannot establish paid access, available quota or which provider will process the next prompt.

Verified with isolated status executables, catalog failures and a reopened database in [channel tests](../../../tests/test_channels.py). [Conversation tests](../../../tests/test_conductor.py) exercise both partners without invoking the chat model for status queries. Saving an independent team, switching projects and returning to the unsent draft also passed in Chromium. The tests do not establish cloud availability.

## Codex login and the selected provider can differ (2026-12-26)

One desktop installation had a ChatGPT login and a custom default provider at the same time. Resolve the binary with the [desktop search order](../../../desktop/PersonalOSApp.swift). A shell might select a different executable. For an explicitly confirmed standalone team, bind the login choice to the [team signature](../../../server/teams.py). Check the login before sending input, exclude API overrides and ignore user configuration on the [scoped execution path](../../../server/runtime.py). Keep unscoped chat and delivery evidence separate. Reject ambiguous login output without storing account details or silently switching providers.

[Channel tests](../../../tests/test_channels.py) cover both leads, worker routing, rejection of key and unknown responses, and the resume argument. One isolated, signed 0.6.0 build 10 run returned the expected synthetic answer through a real ChatGPT session. Transferring that result preserved the single run. Live autonomous planning, resume and cross-vendor review remain unverified by this case.

Two short paths also need coverage. The explicit `Client(model)` form once skipped team selection, and the conversational status query used the default provider's receipts even for a scoped team. Both failures reproduced with stand-in clients. Check team membership, signatures and provider identity before explicit work and after scope changes. Verify a scoped task receipt stays visible to the appropriate partner when the default login fails. See [conversation routing tests](../../../tests/test_conductor.py) and [the scoped status test](../../../tests/test_channels.py).

## Desktop handoff, model access and local file failures (2026-12-26)

Cursor can report a local login after the service rejected its model list. The workbench used to let that newer status clear the error. Reproduced using fixtures. Match the launcher stamp, ignore empty refreshes as recovery evidence and require a newer model list or a response from that same command path. A successful editor return does not establish command-line access. In settings, refresh the channel snapshot when a list finishes. Otherwise the header can lag the picker by a polling interval.

The installed stdio adapter and isolated desktop service handled a Qing to Antigravity handoff and a Yan to Cursor handoff with synthetic answers. Check claim, progress, return, pending human review and revocation separately. Editors have to ask for work. Tool discovery alone does not start a conversation. See [native handoff tests](../../../tests/test_native.py) and [channel tests](../../../tests/test_channels.py). The sign-in flow was checked with a local launcher fixture. Live account recovery and provider inference remain unverified.

Kimi can read a custom default while listing a separate managed Kimi Code profile. Check the profile locally without recording provider secrets. A managed sandbox probe permitted workspace registration under a disposable HOME/.kimi-code and blocked a different data root outside permitted paths. This is one reproducible failure mechanism. A generic read error from a restricted probe does not identify the missing path or prove a login failure. Keep the write boundary and redact local path errors before reporting them. See [partner model tests](../../../tests/test_partner_models.py).

## Dispatch catalog and shared channel state (2026-12-26)

A rejected Cursor catalog in [Dispatch](../../../src/desk/Dispatch.jsx) displayed an authentication error next to an unverified role label. Settings stayed unverified until a workspace refresh. Compare the [picker callback](../../../src/ModelField.jsx) with its use in [Settings](../../../src/desk/Sections.jsx). Test the role, picker and settings immediately after rejection and after refreshing. Reproduced with an isolated build 12 fixture. Submitting after the rejection correctly blocked on the same channel when execution also rejected authentication. A catalog error alone does not establish execution failure.

In a separate desktop-only test, both partners routed a review to Antigravity, sent its finding to Cursor and returned the changed file to the original reviewer. Compare the second review's digest and file contents, then confirm a single pending human review. The packaged MCP transport and scheduler ran with scripted clients. This does not demonstrate editor wake-up or live model access. See [native review tests](../../../tests/test_native.py).

## Rejected catalog and saved workflow boundaries (2026-12-27)

A successful local account query can coexist with a refused Cursor catalog. Keep the refusal for that executable signature until positive remote evidence, and count only processes with a start receipt. A desktop pickup for the same brand has its own authorization and status. Repeatedly verified using [channel tests](../../../tests/test_channels.py) and an isolated browser with a scripted Cursor executable. The tests cannot establish current subscription health.

In [workflows.py](../../../server/workflows.py) reuse only declarative roles from a personally accepted delivery. Rebuild a new selection through normal creation and compare signatures before dispatch. Check two projects with the same display name, a revoked grant, a changed team, and a new identical grant. [The native tests](../../../tests/test_native.py) and scripted desktop pickup exercised these cases. No client secret or previous task input is required for the recipe.
