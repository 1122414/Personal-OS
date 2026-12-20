# Bundled Python signature

## Signals and mechanism

After launching the macOS client, `codesign --verify --deep --strict` failed although signing passed immediately after the build. Python had written `__pycache__` files inside `Contents/Resources/runtime/server/`, changing the signed bundle on first use.

## Handling and limits

Set `PYTHONDONTWRITEBYTECODE=1` in the child process environment before launching the bundled server. Keep its writable database, ready file, and log under Application Support, outside the app bundle. This applies when Python source is packaged as resources and run from inside a signed `.app`; it does not establish a general distribution or notarization policy.

## Evidence and verification

The startup environment is set in [`desktop/PersonalOSApp.swift`](../../../desktop/PersonalOSApp.swift). After building with [`scripts/build-macos-app.sh`](../../../scripts/build-macos-app.sh), launching the native app and using Settings, `codesign --verify --deep --strict --verbose=2 'build/Personal OS.app'` passed and `find 'build/Personal OS.app' -name '__pycache__' -o -name '*.pyc'` returned no files. Verified once on 2026-09-23.

## First launch and relaunch (2026-12-21)

A missing database leaf can retain the /private/tmp spelling while Foundation has already resolved the existing parent to /tmp. Comparing the reconstructed absolute paths rejected the legitimate first launch. Validate the canonical data root and check the database and log entries themselves for links. The Python service also checks database ownership and hard links. Run [the native check](../../../scripts/check-macos-preview.swift) twice on one empty directory, then verify the signature and check for bytecode again. The illustrated preview, clean-source build and extracted local ZIP all passed. These local checks do not imply notarization.
