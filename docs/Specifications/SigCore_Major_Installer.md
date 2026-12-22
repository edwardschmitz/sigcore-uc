# SigCore major-version installer infrastructure

Status: checkpoint 1, build/authentication/preflight implemented. **Not yet an installable upgrade.** No live system has been changed. The old Rev A to Rev B migration script was a one-off for 2.0.25; this work does not run it.

## Repository and commands

Keep the infrastructure under the existing SigCore source/build layout:

- `build/build-major-installer.bat`: build a local signed major-upgrade payload from published artifacts.
- `build/test-major-installer.bat`: exercise packaging and verification with disposable keys and synthetic binaries.
- `build/preflight-major-installer.bat`: inspect an existing Pi over SSH with no writes or service changes.
- `software/tools/major-update/major-package.py`: builder and verifier; Python 3 and OpenSSL.
- `software/tools/major-update/major-preflight.py`: read-only installation inventory.

Extract this source overlay into the **sigcore-uc repository root** (the directory containing build and software), not into build or TestCentrix. Existing source files and build commands are not replaced.

From `sigcore-uc\build`, run:

```bat
test-major-installer
```

The existing SigCore `build-package-local 3.0.0` must already have succeeded and the TestCentrix `build` must have published the ARM64 executable. The proposed first independent TestCentrix version is 1.0.0; it is a separate explicit argument, not derived from the SigCore version. The default sibling repository is TestCentrix; pass a path as the fourth argument if located elsewhere.

```bat
build-major-installer 2.0.29 3.0.0 1.0.0
```

This reads the existing signed SCU and manifest, root Launcher publish output, TestCentrix ARM64 publish output and TestCentrix hosted Apache config. The batch file rebuilds SigCoreUpdateBuilder and uses its established signing routine, just like an ordinary update; no new passphrase prompt is intended. OpenSSL is used only for public-key verification on the production path. Git for Windows normally provides OpenSSL, and the script also searches PATH. Do not include credentials or private signing keys in an artifact or chat.

The output is `build\major-update\3.0.0\SigCore-3.0.0-major-update.zip`. It is an authenticated payload, **not the runnable installer yet**. The builder refuses to overwrite an existing package; preserve or move aside a previous candidate before rebuilding. It verifies the exact ZIP before publishing it to that local output location. Nothing is uploaded or distributed.

Run preflight on the designated development Pi:

```bat
preflight-major-installer 192.168.0.103 2.0.29 3.0.0
```

This requires the existing SSH login and authorized non-interactive sudo (as used by the existing development deployment commands). It reads service ownership, active release and history, known configuration file metadata, Apache route ownership, process counts, architecture and storage. It does not display persistent configuration contents, open SQLite, change services, upload an archive or restart any process. Send the output for the next installer checkpoint. Unexpected layouts are blockers, not reasons to overwrite an installation.

## Package contract

The fixed version-1 envelope contains:

- Signed existing SigCore SCU and inner manifest, including both original signatures.
- Separately authenticated root SigCoreLauncher.
- Separate TestCentrix executable, its version description and hosted Apache configuration.
- Outer RSA/SHA-256/PKCS#1 signed manifest containing source version, both independent target versions, revision, architecture, and SHA-256/size for every payload file.

The verifier requires an existing trusted SigCore public key, never a key provided by the package. It validates both signing layers, exact entry inventory, safe SCU paths, target configuration, release executable inventory, SHA-256 hashes and ARM64 ELF headers. The package cannot introduce an integrated AutomationService into the SigCore SCU. The builder assumes the input binaries were freshly built and regression-tested on the development PC; the ELF check does not prove their assembly versions or runtime behavior.

On Linux, an eventual installer can call the verification function directly, in a fresh private directory on a disk-backed volume. Do not extract large packages into the Pi's RAM-backed /tmp.

## Next checkpoint

Use the actual device preflight to implement transactional activation against the verified live layout. Implement consistent SQLite backup after quiescence; preserve the old release state, Launcher, device configuration and keys; provision TestCentrix's independent persistent data and service; make Apache ownership changes and validate before reload. Keep automatic process startup subject to the maintenance-window safety decision. Implement recovery from interruption and explicit coordinated rollback. See the existing SigCore_3.0.0_Installation_Contract.md for required qualification.

The ordinary distributed updater remains separate and cannot activate a new major version. This checkpoint does not change the current build, developer deployment, or release/promotion workflow.
