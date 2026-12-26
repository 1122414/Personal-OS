# Bundled Python signature

## Signals and mechanism

After launching the macOS client, `codesign --verify --deep --strict` failed although signing passed immediately after the build. Python had written `__pycache__` files inside `Contents/Resources/runtime/server/`, changing the signed bundle on first use.

## Handling and limits

Set `PYTHONDONTWRITEBYTECODE=1` in the child process environment before launching the bundled server. Keep its writable database, ready file, and log under Application Support, outside the app bundle. This applies when Python source is packaged as resources and run from inside a signed `.app`; it does not establish a general distribution or notarization policy.

## Evidence and verification

The startup environment is set in [`desktop/PersonalOSApp.swift`](../../../desktop/PersonalOSApp.swift). After building with [`scripts/build-macos-app.sh`](../../../scripts/build-macos-app.sh), launching the native app and using Settings, `codesign --verify --deep --strict --verbose=2 'build/Personal OS.app'` passed and `find 'build/Personal OS.app' -name '__pycache__' -o -name '*.pyc'` returned no files. Verified once on 2026-09-23.

## First launch and relaunch (2026-12-21)

A missing database leaf can retain the /private/tmp spelling while Foundation has already resolved the existing parent to /tmp. Comparing the reconstructed absolute paths rejected the legitimate first launch. Validate the canonical data root and check the database and log entries themselves for links. The Python service also checks database ownership and hard links. Run [the native check](../../../scripts/check-macos-app.swift) twice on one empty directory, then verify the signature and check for bytecode again. The illustrated preview, clean-source build and extracted local ZIP all passed. These local checks do not imply notarization.
## A single release identity (2026-12-21)

From 0.4.0, run the same signed application with a separate data root for a smoke test. The [native check](../../../scripts/check-macos-app.swift) starts the application twice, rejects the old bundle, checks for a working temporary database and closes the server. Check the signature again after exit. The release build passed twice in this environment.

For a sandbox test, place the disposable HOME outside both the system temporary directory and /tmp. [The runtime profile](../../../server/runtime.py) permits temporary files. Putting HOME there made the "outside" file in [RealSandboxTests](../../../tests/test_runtime.py) writable. The unchanged test passed when the test HOME moved outside the writable region. No runtime policy or assertion needed changing.

### Release verification (2026-12-22)

Repeated the two isolated launches and post-exit signature check on 0.5.0 (8). Compared the packaged Python sources and built assets with the merged tree. Old readiness files can outlive a launcher. Count the active application, its child, the open database handle and the listener before diagnosing duplicate services. One application and one loopback-only database owner were observed despite multiple readiness files. See [W07](../../mission/verification.md#晴砚持续统筹与原生交接).

### Fresh public builds (2026-12-26)

A clean worktree reported three skips before the PDFKit and WebKit helpers existed. Build the app with [the macOS script](../../../scripts/build-macos-app.sh) and run the full suite again. Both 0.6.0 build 12 trees passed 373 Python tests and 56 frontend tests with no skips. Both signed packages passed two isolated WebView launches and strict signature checks after exit. The local app then served the expected asset from the regular data directory. Compare each bundle with its own dist folder since optional themes change the JavaScript filename.

## Distinguish the desktop isolation flag from test isolation (2026-12-27)

Exporting PERSONAL_OS_ISOLATED=1 to the entire test suite blocked the simulated assistant and MCP loopback route. Twelve cases in [test_assistant.py](../../../tests/test_assistant.py) failed before reaching their intended assertions. Use a temporary HOME and a minimal environment for the suite, let individual tests enable their own modes, and keep the desktop smoke test on its own data directory. A separate launch harness once read an existing but empty ready file. Poll for a valid port as [the native client](../../../desktop/PersonalOSApp.swift) does.

Both builds of 0.7.0 passed all 69 frontend and 380 Python tests with the helpers in place. Strict signature verification and packaged resource comparisons succeeded on both versions. Test the actual UI using a disposable service and a WKWebView. After opening a lazily loaded form wait for the target field, then check that the real submit button is enabled and receives the hit while the notification is visible. A disabled button could pass a hit-only assertion.
