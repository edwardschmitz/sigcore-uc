# SigCore major installer: 2.0.29 to 3.0.0

Development checkpoint 2. Requires checkpoint 1 (major package builder) already extracted at the SigCore repository root. Add these files at that same root. The existing build commands are unchanged.

The installation envelope is generic; this cutover intentionally supports only the tested migration pair 2.0.29 -> 3.0.0. A future major version must define and test its own state/configuration migration handler. TestCentrix's independent release number is specified at package build time.

## Verification status

- All 12 package verification tests passed.
- All 11 Linux filesystem/SQLite migration and rollback tests passed in temporary fixtures, with disposable RSA keys. Actual systemd, network listeners, hardware and Apache are simulated in these tests.
- The development Pi preflight on 192.168.0.103 reported ARM64, 2.0.29 Good, one integrated Launcher and one AutomationService, the old hosted Apache configuration, no independent TestCentrix root, and sufficient disk-backed storage.
- The real package must be built and the following staged cutover must be verified on the development Pi. No real device installation, activation, I/O, reboot or rollback was executed as part of source development.

## Commands from sigcore-uc\build

Already-built, signed local SigCore 3.0.0 SCU and Launcher, and the separate built ARM64 TestCentrix executable, are input artifacts. If the envelope has not yet been generated:

```bat
build-major-installer 2.0.29 3.0.0 1.0.0
```

The proposed initial TestCentrix version is 1.0.0. The existing local signed package remains at build/major-update/3.0.0. Run the install only during an authorized maintenance window on the development Pi with equipment in a safe state:

```bat
install-major-update 192.168.0.103 3.0.0
```

The wrapper uploads to a unique private directory in the user's disk-backed home, NOT the Pi's RAM-backed /tmp. It authenticates the signed payload against the Pi's existing public key, stages files, verifies preflight, and then stops the products. Running the explicit command authorizes installation; there is no redundant interactive prompt. A repeated command resumes a matching authenticated staged transaction without uploading its package again. A successful installation ends with both services stopped and persistently inhibited. The old 2.x release, original Automation DB, and configuration are retained. No start or reboot is automatic.

Inspect the exact checkpoint:

```bat
major-update status 192.168.0.103 3.0.0
```

When the equipment is safe to start and potentially execute configured startup scripts:

```bat
major-update activate 192.168.0.103 3.0.0
```

Running the explicit activation command authorizes startup. It starts the Launcher, waits for 3.0.0 Good probation and the host API (including reported version and serial identity), then starts independent TestCentrix, verifies the hosted website and enables both services. Failure inhibits and stops both services; it does not restart the old release without approval. Do not interpret the first activation as full hardware or release qualification.

## Recovery

If the install was cancelled/failed before the running products were inhibited, archive the non-live stage and retry after diagnosing the failure:

```bat
major-update abort-stage 192.168.0.103 3.0.0
```

After the installer entered its maintenance checkpoint, inspect the journal and do not blindly retry. An explicit rollback stops and inhibits both services, restores the old Launcher, release history/current link, configuration, Apache ownership, and service files, then keeps the old installation stopped. Any TestCentrix configuration/data and changed SigCore settings from the new installation are retained in the root-only recovery directory, not silently merged or destroyed. Manual process-state reconciliation is required before restarting.

```bat
major-update rollback 192.168.0.103 3.0.0
```

After rollback, explicitly authorize restarting the original integrated release and its startup scripts:

```bat
major-update resume-old 192.168.0.103 3.0.0
```

Once the old service has been verified, archive the rollback journal without deleting the recovery files, allowing another test attempt:

```bat
major-update archive-rollback 192.168.0.103 3.0.0
```

The root-only transaction is stored at /opt/sigcore-major-upgrade/3.0.0; it includes the trusted installer code, authenticated payload, journal, backup metadata, consistent SQLite checkpoint, and recovery artifacts. Do not manually remove it during an incomplete cutover. The marker and systemd condition prevent unexpected starts during installation and recovery. The old service is disabled until intentional activation/resume. Never remove the marker by hand to bypass recovery.

## Installation ownership decisions

- Preserve the existing root-owned SigCore Launcher service definition.
- Use a distinct testcentrix.service running without root privileges as the existing sigcoreuc service/data user; TestCentrix communicates to local SigCore through its API.
- SigCore remains under /opt/sigcore with its release history; new Launcher limits selection to the installed major.
- TestCentrix lives under /opt/testcentrix with its own versions, current link, release state, properties file and independent writable automation-data directory. The logger gets only the original host/serial and logging properties, not physical I/O configuration.
- The old Automation DB is not deleted or moved. After stopping the original service, SQLite backup captures committed data (including WAL when present). The copied DB is validated before independent activation. Transfer scratch directories are not migrated.
- Install and validate the separate Apache route files, preserving other Apache vhosts and old disabled configuration files. Record the website task as satisfied because the installer has performed it.
- Retain old major files and backup for explicit recovery. Normal distributed updates remain same-major.

## Remaining qualification

Complete actual installer/rollback regression on the designated device, verify configured Points, scripts, screens, hardware behavior, host API, web routing, and reboot persistence. Independent TestCentrix service and release storage are delivered here; its independent update and same-major release-management mechanism still needs implementation and qualification. Do not promote this package or expose 3.0.0 to the distributed update feed.
