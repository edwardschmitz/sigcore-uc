#!/usr/bin/env python3
"""Transactional on-device installer for the 2.0.29 -> 3.0.0 migration.

Requires a signed major package and authorized maintenance window. Staging,
activation, and manual rollback are deliberately separate. Never auto-start
the old or new hardware-control applications after a failure.
"""
import argparse
import contextlib
import datetime
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import pwd
import grp
import shutil
import socket
import sqlite3
import stat
import struct
import subprocess
import sys
import time
import urllib.request

HERE = Path(__file__).resolve().parent


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


M = load_module("major_package", HERE / "major-package.py")
PREFLIGHT = load_module("major_preflight", HERE / "major-preflight.py")

SC = Path("/opt/sigcore")
TC = Path("/opt/testcentrix")
WORK = Path("/opt/sigcore-major-upgrade")
SYSTEMD = Path("/etc/systemd/system")
APACHE = Path("/etc/apache2")
SC_UNIT = "sigcorelauncher.service"
TC_UNIT = "testcentrix.service"
SOURCE = "2.0.29"
TARGET = "3.0.0"
MARKER_NAME = "in-progress"
DROPIN = "90-sigcore-major-upgrade.conf"
DB_REL = Path("automation-data/automation.db")
LEGACY_CONF = "sigcore-automation.conf"
LEGACY_SITE = "sigcore-operator.conf"
NEW_SC_CONF = "sigcore-website.conf"
NEW_TC_CONF = "testcentrix-hosted.conf"
LOG_FIELDS = {"server", "port", "database", "user", "password",
              "connectionTimeoutSec", "commandTimeoutSec"}
REQUIRED_PROCESSES = {"SigCoreLauncher", "sigcoreserver", "WebBridge", "SigCoreUpdater", "ModbusBridge"}
RELEVANT = REQUIRED_PROCESSES | {"AutomationService"}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def present(path):
    return path.exists() or path.is_symlink()


def fsync_dir(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_bytes(path, content, mode=0o600, uid=0, gid=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".major-tmp")
    if present(temp):
        require(temp.is_file() and not temp.is_symlink(), f"Unsafe temporary path: {temp}")
        temp.unlink()
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            os.fchown(stream.fileno(), uid, gid)
            os.fsync(stream.fileno())
        os.replace(temp, path)
        fsync_dir(path.parent)
    finally:
        if present(temp):
            temp.unlink()


def atomic_copy(src, dest, mode=None, uid=None, gid=None):
    require(src.is_file() and not src.is_symlink(), f"Expected ordinary file: {src}")
    st = src.stat()
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = dest.with_name(dest.name + ".major-tmp")
    if present(temp):
        require(temp.is_file() and not temp.is_symlink(), f"Unsafe temporary path: {temp}")
        temp.unlink()
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as output, src.open("rb") as source:
            shutil.copyfileobj(source, output, length=1024 * 1024)
            output.flush()
            os.fchmod(output.fileno(), stat.S_IMODE(st.st_mode) if mode is None else mode)
            os.fchown(output.fileno(), st.st_uid if uid is None else uid, st.st_gid if gid is None else gid)
            os.fsync(output.fileno())
        os.replace(temp, dest)
        fsync_dir(dest.parent)
    finally:
        if present(temp):
            temp.unlink()


def atomic_link(path, target):
    temp = path.with_name(path.name + ".major-tmp")
    if present(temp):
        require(temp.is_symlink(), f"Unsafe temporary link: {temp}")
        temp.unlink()
    os.symlink(str(target), temp)
    os.replace(temp, path)
    fsync_dir(path.parent)


def unlink_file(path):
    if present(path):
        require(not path.is_dir() or path.is_symlink(), f"Refusing to remove directory: {path}")
        path.unlink()
        fsync_dir(path.parent)


def run(*args, check=True, capture=False, timeout=60):
    result = subprocess.run([str(a) for a in args], check=False, text=True,
                            stdout=subprocess.PIPE if capture else None,
                            stderr=subprocess.PIPE if capture else None, timeout=timeout)
    if check and result.returncode:
        raise RuntimeError(f"Command failed ({result.returncode}): {' '.join(map(str, args))}")
    return result


def systemctl(*args, **kwargs):
    return run("systemctl", *args, **kwargs)


def active(unit):
    return systemctl("is-active", "--quiet", unit, check=False).returncode == 0


def enabled(unit):
    return systemctl("is-enabled", "--quiet", unit, check=False).returncode == 0


def counts():
    result = {}
    for proc in Path("/proc").iterdir():
        if not proc.name.isdecimal():
            continue
        try:
            name = Path(os.readlink(proc / "exe")).name.removesuffix(" (deleted)")
        except OSError:
            continue
        if name in RELEVANT:
            result[name] = result.get(name, 0) + 1
    return result


def wait_until(predicate, message, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(1)
    require(False, message)


def root_lock():
    require(os.geteuid() == 0, "Installer must run with authorized root privileges")
    if not WORK.exists():
        WORK.mkdir(mode=0o700)
        fsync_dir(WORK.parent)
    st = WORK.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid == 0 and not (st.st_mode & 0o077),
            "Upgrade journal must be a private root-owned directory")
    fd = os.open(WORK / "lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise RuntimeError("Another major upgrade operation is running")
    return os.fdopen(fd, "w")


def tx_path():
    return WORK / TARGET


def journal(tx):
    return M.json_load((tx / "journal.json").read_bytes())


def state(tx, phase, **fields):
    path = tx / "journal.json"
    obj = journal(tx) if present(path) else {}
    obj.update(fields, phase=phase, updated_utc=datetime.datetime.now(datetime.timezone.utc).isoformat())
    atomic_bytes(path, M.canonical_json(obj))
    print("Checkpoint:", phase, flush=True)


def mark_inhibited():
    marker = WORK / MARKER_NAME
    if not present(marker):
        atomic_bytes(marker, b"Major upgrade in progress. Do not start product services.\n")
    for unit in (SC_UNIT, TC_UNIT):
        folder = SYSTEMD / (unit + ".d")
        require(not folder.is_symlink(), f"Unsafe service drop-in directory: {folder}")
        path = folder / DROPIN
        content = f"[Unit]\nConditionPathExists=!{marker}\n".encode()
        if present(path):
            require(path.is_file() and not path.is_symlink() and path.read_bytes() == content,
                    f"Unexpected existing upgrade inhibitor: {path}")
        else:
            atomic_bytes(path, content, 0o644)
    systemctl("daemon-reload")


def clear_inhibitor():
    unlink_file(WORK / MARKER_NAME)
    # Leave persistent condition drop-ins in place. They inhibit both services if
    # the marker is ever recreated during a future recovery operation.
    systemctl("daemon-reload")


def stop_products():
    # Disable on disk before mutating anything; do not automatically resume on reboot.
    for unit in (TC_UNIT, SC_UNIT):
        result = systemctl("show", unit, "--property=LoadState", "--value", capture=True, check=False)
        if result.stdout.strip() == "not-found":
            continue
        require(result.returncode == 0 and result.stdout.strip() == "loaded", f"Unexpected unit state: {unit}")
        systemctl("disable", unit)
        systemctl("stop", unit, timeout=120)
        require(not active(unit), f"{unit} did not stop")
    wait_until(lambda: not counts(), "Product processes still running; no installation files changed", 20)


def managed_paths():
    return {
        "launcher": SC / "SigCoreLauncher",
        "releases": SC / "releases.json",
        "current": SC / "current",
        "completed": SC / "completed-tasks.json",
        "properties": SC / "properties.json",
        "device": SC / "device.json",
        "public-key": SC / "keys/sigcore_public.pem",
        "old-unit": SYSTEMD / SC_UNIT,
        "new-unit": SYSTEMD / TC_UNIT,
        "legacy-conf-enabled": APACHE / "conf-enabled" / LEGACY_CONF,
        "legacy-site-enabled": APACHE / "sites-enabled" / LEGACY_SITE,
        "legacy-conf-available": APACHE / "conf-available" / LEGACY_CONF,
        "legacy-site-available": APACHE / "sites-available" / LEGACY_SITE,
        "sc-conf-available": APACHE / "conf-available" / NEW_SC_CONF,
        "tc-conf-available": APACHE / "conf-available" / NEW_TC_CONF,
        "sc-conf-enabled": APACHE / "conf-enabled" / NEW_SC_CONF,
        "tc-conf-enabled": APACHE / "conf-enabled" / NEW_TC_CONF,
    }


def snapshot_files(tx):
    backup = tx / "backup"
    backup.mkdir(mode=0o700)
    index = {}
    for label, path in managed_paths().items():
        if not present(path):
            index[label] = {"kind": "absent"}
            continue
        st = path.lstat()
        if stat.S_ISLNK(st.st_mode):
            index[label] = {"kind": "symlink", "target": os.readlink(path),
                            "uid": st.st_uid, "gid": st.st_gid}
        else:
            require(stat.S_ISREG(st.st_mode), f"Cannot snapshot non-regular file: {path}")
            temp = backup / label
            atomic_copy(path, temp, 0o600, 0, 0)
            index[label] = {"kind": "file", "mode": stat.S_IMODE(st.st_mode),
                            "uid": st.st_uid, "gid": st.st_gid, "sha256": M.hash_file(temp)}
    atomic_bytes(backup / "index.json", M.canonical_json(index))
    return index


def restore_files(tx, labels):
    backup = tx / "backup"
    index = M.json_load((backup / "index.json").read_bytes())
    paths = managed_paths()
    require(set(index) == set(paths), "Backup index does not match installer layout")
    # Validate every chosen backup before changing any file.
    for label in labels:
        info = index[label]
        if info["kind"] == "file":
            require(M.hash_file(backup / label) == info["sha256"], f"Corrupt backup: {label}")
    for label in labels:
        info, path = index[label], paths[label]
        if info["kind"] == "file":
            atomic_copy(backup / label, path, info["mode"], info["uid"], info["gid"])
        elif info["kind"] == "symlink":
            atomic_link(path, info["target"])
            os.lchown(path, info["uid"], info["gid"])
        else:
            require(info["kind"] == "absent", f"Invalid backup record: {label}")
            unlink_file(path)


def db_check(path):
    require(path.is_file() and not path.is_symlink(), f"Expected SQLite file: {path}")
    with contextlib.closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=10)) as conn:
        require(conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)],
                f"SQLite integrity check failed: {path}")
        tables = tuple(sorted(r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")))
        require(tables, f"SQLite database has no application tables: {path}")
        # Inspect counts, not configuration values.
        return {name: conn.execute('SELECT count(*) FROM "' + name.replace('"', '""') + '"').fetchone()[0]
                for name in tables}


def sqlite_backup(source, dest):
    require(not present(dest), f"Database backup destination already exists: {dest}")
    before = db_check(source)
    with contextlib.closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=10)) as live:
        with contextlib.closing(sqlite3.connect(dest)) as saved:
            live.backup(saved)
            saved.commit()
            # Independent standalone snapshot, not dependent on a copied WAL file.
            saved.execute("PRAGMA journal_mode=DELETE")
    os.chmod(dest, 0o600)
    with dest.open("rb") as file:
        os.fsync(file.fileno())
    fsync_dir(dest.parent)
    require(db_check(dest) == before, "SQLite snapshot table inventory mismatch")
    return before


def properties_for_testcentrix(source):
    obj = json.loads(source.read_text(encoding="utf-8-sig"))
    require(isinstance(obj, dict), "Invalid SigCore properties")
    network, global_props, logger = obj.get("network") or {}, obj.get("global") or {}, obj.get("logger") or {}
    require(all(isinstance(x, dict) for x in (network, global_props, logger)), "Malformed logging properties")
    # Preserve the existing event-log identity and connection settings without
    # copying hardware calibration, I/O or other SigCore properties.
    return {
        "network": {"hostname": network.get("hostname")},
        "global": {"systemSerialNumber": global_props.get("systemSerialNumber")},
        "logger": {k: v for k, v in logger.items() if k in LOG_FIELDS},
    }


def extract_scu(source, destination):
    M.inspect_scu(source, TARGET)
    destination.mkdir(mode=0o755)
    with source.open("rb") as stream:
        require(M.read_exact(stream, 4) == b"SCU1", "Invalid SCU")
        count, = struct.unpack("<I", M.read_exact(stream, 4))
        for _ in range(count):
            n, = struct.unpack("<H", M.read_exact(stream, 2))
            name = M.read_exact(stream, n).decode("utf-8")
            M.safe_relative(name)
            size, = struct.unpack("<Q", M.read_exact(stream, 8))
            path = destination / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as out:
                remaining = size
                while remaining:
                    block = M.read_exact(stream, min(remaining, 1024 * 1024))
                    out.write(block)
                    remaining -= len(block)
                os.fchmod(out.fileno(), 0o755 if name in M.EXECUTABLES else 0o644)
                out.flush()
                os.fsync(out.fileno())
    # All ancestors must be traversable by Apache and other service users.
    for directory in [destination, *(p for p in destination.rglob("*") if p.is_dir())]:
        os.chmod(directory, 0o755)
        fsync_dir(directory)


def validate_clean_install():
    require(not present(SC / "versions" / TARGET), "Target release already exists")
    require(not present(TC), "TestCentrix root already exists")
    require(not present(SYSTEMD / TC_UNIT), "TestCentrix unit already exists")
    require(not present(APACHE / "conf-enabled" / NEW_SC_CONF)
            and not present(APACHE / "conf-enabled" / NEW_TC_CONF),
            "New Apache routes already enabled")
    require(not present(WORK / MARKER_NAME), "An incomplete installation is inhibited; recover it first")


def validate_env():
    require(SC.is_dir() and not SC.is_symlink(), "Invalid SigCore installation root")
    require((SC / "versions").is_dir() and not (SC / "versions").is_symlink(),
            "Invalid release root")
    require((SC / "current").is_symlink() and (SC / "current").resolve() == SC / "versions" / SOURCE,
            "Active release is not the required source version")
    require((SC / DB_REL).is_file() and not (SC / DB_REL).is_symlink(), "Missing old Automation database")
    require((SC / "keys/sigcore_public.pem").is_file(), "Installed public key missing")
    require(enabled(SC_UNIT) and active(SC_UNIT), "Expected enabled running Launcher service")
    require(not active(TC_UNIT), "Independent TestCentrix is already running")
    require(counts().get("AutomationService") == 1, "Expected exactly one existing Automation process")
    require(counts().get("SigCoreLauncher") == 1, "Expected exactly one existing Launcher")
    for path in (APACHE / "conf-enabled", APACHE / "conf-available", APACHE / "sites-enabled", SYSTEMD):
        require(path.is_dir() and not path.is_symlink(), f"Missing expected directory: {path}")
    require((APACHE / "conf-enabled" / LEGACY_CONF).is_symlink(), "Expected legacy hosted routes are absent")
    run("apache2ctl", "configtest")


def validate_backup_source():
    require(not counts(), "Product process restarted after maintenance stop")
    config = M.json_load((SC / "current/config.json").read_bytes())
    require(config.get("version") == SOURCE and config.get("revision") == "revB"
            and "AutomationService" in config.get("executables", []), "Source release changed since preflight")
    release = M.json_load((SC / "releases.json").read_bytes())
    require(any(x.get("version") == SOURCE and str(x.get("disposition")).lower() == "good"
                for x in release["versions"]), "Source release is not GOOD")
    require(not any(x.get("version") == TARGET for x in release["versions"]), "Target entered release state")
    return release


def new_unit_content():
    return f"""[Unit]
Description=TestCentrix Automation
Wants=network-online.target
After=network-online.target {SC_UNIT}

[Service]
Type=simple
User=sigcoreuc
Group=sigcoreuc
WorkingDirectory={TC}/current
ExecStart={TC}/current/AutomationService
Environment=SIGCORE_AUTOMATION_BIND=http://127.0.0.1:8081
UnsetEnvironment=SIGCORE_AUTOMATION_TEST_MODE SIGCORE_AUTOMATION_DB
Restart=on-failure
RestartSec=2
KillMode=control-group
TimeoutStopSec=60
UMask=0027

[Install]
WantedBy=multi-user.target
""".encode()


def stage_testcentrix(tx, manifest):
    version = manifest["testcentrix_version"]
    root = tx / "testcentrix-stage"
    root.mkdir(mode=0o755)
    rel = root / "versions" / version
    rel.mkdir(parents=True, mode=0o755)
    os.chmod(root / "versions", 0o755)
    payload = tx / "verified/testcentrix"
    atomic_copy(payload / "AutomationService", rel / "AutomationService", 0o755, 0, 0)
    atomic_copy(payload / "config.json", rel / "config.json", 0o644, 0, 0)
    atomic_copy(payload / "testcentrix-hosted.conf", rel / "testcentrix-hosted.conf", 0o644, 0, 0)
    # Stage link using final product path; it becomes valid after the atomic rename.
    atomic_link(root / "current", TC / "versions" / version)
    uid, gid = pwd.getpwnam("sigcoreuc").pw_uid, grp.getgrnam("sigcoreuc").gr_gid
    data = root / "automation-data"
    data.mkdir(mode=0o750)
    os.chown(data, uid, gid)
    atomic_copy(tx / "backup/automation.db", data / "automation.db", 0o640, uid, gid)
    props = properties_for_testcentrix(SC / "properties.json")
    atomic_bytes(root / "properties.json", M.canonical_json(props), 0o600, uid, gid)
    atomic_bytes(root / "releases.json", M.canonical_json({
        "versions": [{"version": version, "disposition": "Ready",
                      "createdUtc": datetime.datetime.now(datetime.timezone.utc).isoformat()}]}), 0o644)
    require(db_check(data / "automation.db") == db_check(tx / "backup/automation.db"),
            "Migrated TestCentrix DB mismatch")
    return root


def install_routes(tx):
    release = SC / "versions" / TARGET
    atomic_copy(release / "sigcore-website.conf", APACHE / "conf-available" / NEW_SC_CONF, 0o644, 0, 0)
    atomic_copy(tx / "verified/testcentrix/testcentrix-hosted.conf",
                APACHE / "conf-available" / NEW_TC_CONF, 0o644, 0, 0)
    unlink_file(APACHE / "conf-enabled" / LEGACY_CONF)
    unlink_file(APACHE / "sites-enabled" / LEGACY_SITE)
    atomic_link(APACHE / "conf-enabled" / NEW_SC_CONF, "../conf-available/" + NEW_SC_CONF)
    atomic_link(APACHE / "conf-enabled" / NEW_TC_CONF, "../conf-available/" + NEW_TC_CONF)
    run("apache2ctl", "configtest")
    systemctl("reload", "apache2.service")


def mark_website_task():
    path = SC / "completed-tasks.json"
    if path.exists():
        # Preserve exact old task keys; current code writes completedTasks.
        obj = json.loads(path.read_text(encoding="utf-8-sig"))
    else:
        obj = {"completedTasks": []}
    matches = [k for k in obj if k.lower() == "completedtasks"]
    require(len(matches) <= 1, "Ambiguous installation task state")
    key = matches[0] if matches else "completedTasks"
    values = obj.setdefault(key, [])
    require(isinstance(values, list) and all(isinstance(v, str) for v in values),
            "Invalid installation task state")
    if "install-sigcore-website-v1" not in values:
        values.append("install-sigcore-website-v1")
    atomic_bytes(path, M.canonical_json(obj), 0o644)


def install(package):
    require(not tx_path().exists(), f"Existing transaction: {tx_path()}; inspect status or recover explicitly")
    require(PREFLIGHT.preflight(SOURCE, TARGET) == 0, "Device preflight failed")
    validate_env()
    validate_clean_install()
    need = package.stat().st_size * 3 + 512 * 1024 * 1024
    require(shutil.disk_usage(WORK).free > need, "Insufficient disk space for authenticated staging and backup")
    tx = tx_path()
    tx.mkdir(mode=0o700)
    fsync_dir(tx.parent)
    state(tx, "verifying")
    # Keep executable recovery code outside both product roots. The authenticated
    # data package cannot supply or replace the trusted installer scripts.
    for script in ("major-install.py", "major-package.py", "major-preflight.py"):
        atomic_copy(HERE / script, tx / script, 0o700, 0, 0)
    manifest = M.unpack_and_verify(package, SC / "keys/sigcore_public.pem", tx / "verified")
    require(manifest["from_version"] == SOURCE and manifest["sigcore_version"] == TARGET,
            "No migration handler for this source/target combination")
    extract_scu(tx / "verified/sigcore/update.scu", tx / "sigcore-stage")
    state(tx, "staged", source=SOURCE, target=TARGET, testcentrix=manifest["testcentrix_version"])
    finish_install(tx, manifest)


def verify_staged(tx, expected_hash):
    """Reauthenticate the retained package and verify the exact staged release."""
    require(tx.is_dir() and not tx.is_symlink(), "Invalid staged transaction")
    verified = tx / "verified"
    require(verified.is_dir() and not verified.is_symlink(), "Missing verified payload")
    for path in verified.rglob("*"):
        require(not path.is_symlink() and (path.is_file() or path.is_dir()),
                f"Unexpected staged payload entry: {path}")
    require({p.relative_to(verified).as_posix() for p in verified.rglob("*") if p.is_file()}
            == M.PAYLOAD | M.METADATA, "Staged payload inventory mismatch")
    meta = verified / "installer-manifest.json"
    require(M.DIGEST.fullmatch(expected_hash) and M.hash_file(meta) == expected_hash,
            "Staged manifest does not match your local signed package")
    public = SC / "keys/sigcore_public.pem"
    M.verify_signature(meta, verified / "installer-manifest.sig", public)
    manifest = M.json_load(meta.read_bytes())
    M.validate_outer_manifest(manifest)
    require(manifest["from_version"] == SOURCE and manifest["sigcore_version"] == TARGET,
            "Unsupported staged migration")
    for name, info in manifest["files"].items():
        path = verified / name
        require(path.stat().st_size == info["size"] and M.hash_file(path) == info["sha256"],
                f"Staged payload hash mismatch: {name}")
    M.verify_sigcore(verified / "sigcore", TARGET, public)
    M.check_elf(verified / "sigcore/SigCoreLauncher")
    M.check_elf(verified / "testcentrix/AutomationService")
    tc = M.json_load((verified / "testcentrix/config.json").read_bytes())
    require(tc == {"version": manifest["testcentrix_version"], "architecture": "linux-arm64",
                   "executables": ["AutomationService"]}, "TestCentrix configuration mismatch")
    # Compare the extracted SCU directly to the authenticated SCU stream. All
    # paths and sizes were independently validated by verify_sigcore.
    stage = tx / "sigcore-stage"
    require(stage.is_dir() and not stage.is_symlink(), "Missing staged SigCore release")
    for path in stage.rglob("*"):
        require(not path.is_symlink() and (path.is_file() or path.is_dir()), f"Unsafe staged path: {path}")
    seen = set()
    with (verified / "sigcore/update.scu").open("rb") as stream:
        require(M.read_exact(stream, 4) == b"SCU1", "Invalid SCU magic")
        count, = struct.unpack("<I", M.read_exact(stream, 4))
        for _ in range(count):
            n, = struct.unpack("<H", M.read_exact(stream, 2))
            name = M.read_exact(stream, n).decode("utf-8")
            M.safe_relative(name)
            size, = struct.unpack("<Q", M.read_exact(stream, 8))
            path = stage / name
            require(path.is_file() and path.stat().st_size == size, f"Staged SCU size mismatch: {name}")
            digest = hashlib.sha256()
            remaining = size
            while remaining:
                block = M.read_exact(stream, min(remaining, 1024 * 1024))
                digest.update(block)
                remaining -= len(block)
            require(digest.hexdigest() == M.hash_file(path), f"Staged SCU hash mismatch: {name}")
            require(stat.S_IMODE(path.stat().st_mode) == (0o755 if name in M.EXECUTABLES else 0o644),
                    f"Staged executable/asset mode mismatch: {name}")
            seen.add(name)
    require({p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()} == seen,
            "Unexpected staged SCU files")
    return manifest


def resume_staged(expected_hash):
    tx = tx_path()
    require(journal(tx)["phase"] == "staged", "Only a fully staged, uncommitted installation may resume")
    require(PREFLIGHT.preflight(SOURCE, TARGET) == 0, "Device preflight failed")
    validate_env()
    validate_clean_install()
    manifest = verify_staged(tx, expected_hash)
    require(shutil.disk_usage(WORK).free > 512 * 1024 * 1024,
            "Insufficient free disk space for migration backups")
    # Persist the newly supplied trusted installer implementation for recovery
    # and subsequent lifecycle commands. No signed package is reuploaded.
    for script in ("major-install.py", "major-package.py", "major-preflight.py"):
        source = HERE / script
        if source.resolve() != (tx / script).resolve():
            atomic_copy(source, tx / script, 0o700, 0, 0)
    print("Retained stage authenticated; continuing without reupload.", flush=True)
    finish_install(tx, manifest)


def finish_install(tx, manifest):
    validate_env()
    validate_clean_install()
    print("Stopping products for the requested installation. No services will automatically start.", flush=True)
    state(tx, "inhibiting")
    mark_inhibited()
    stop_products()
    state(tx, "quiesced")
    release = validate_backup_source()
    snapshot_files(tx)
    db_counts = sqlite_backup(SC / DB_REL, tx / "backup/automation.db")
    atomic_bytes(tx / "backup/database-inventory.json", M.canonical_json(db_counts))
    stage_testcentrix(tx, manifest)
    state(tx, "snapshot-complete")
    # No installed product files are mutated before this durable state.
    state(tx, "committing")
    require(not counts(), "Products unexpectedly restarted")
    require(not present(SC / "versions" / TARGET) and not present(TC), "Unexpected install destination")
    os.rename(tx / "sigcore-stage", SC / "versions" / TARGET)
    fsync_dir(SC / "versions")
    fsync_dir(tx)
    os.rename(tx / "testcentrix-stage", TC)
    fsync_dir(TC.parent)
    fsync_dir(tx)
    atomic_copy(tx / "verified/sigcore/SigCoreLauncher", SC / "SigCoreLauncher", 0o755, 0, 0)
    release["versions"].append({"version": TARGET, "disposition": "Ready",
                                "createdUtc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                                "reason": "Major installer"})
    atomic_bytes(SC / "releases.json", M.canonical_json(release), 0o644)
    atomic_link(SC / "current", SC / "versions" / TARGET)
    atomic_bytes(SYSTEMD / TC_UNIT, new_unit_content(), 0o644)
    systemctl("daemon-reload")
    install_routes(tx)
    mark_website_task()
    require(not counts(), "Unexpected process activation")
    state(tx, "installed")
    print("INSTALLATION STAGED. Both services remain stopped and inhibited. Next: activate only when equipment is safe.")


def web_get(route):
    try:
        with urllib.request.urlopen("http://127.0.0.1" + route, timeout=3) as response:
            return response.status == 200
    except (OSError, ValueError):
        return False


def web_core_identity():
    try:
        with urllib.request.urlopen("http://127.0.0.1:8080/api/status", timeout=3) as response:
            status = json.loads(response.read(262144))
        section = next(item for item in status["sections"] if item.get("section") == "SigCore")
        values = {item["label"]: item.get("data") for item in section["items"]}
        old = json.loads((tx_path() / "backup/properties").read_text(encoding="utf-8-sig"))
        serial = (old.get("global") or {}).get("systemSerialNumber")
        return bool(serial) and values.get("Serial Number") == serial and values.get("Version") == TARGET
    except (OSError, ValueError, KeyError, TypeError, StopIteration):
        return False


def core_ready():
    try:
        with socket.create_connection(("127.0.0.1", 7020), timeout=2):
            pass
        versions = M.json_load((SC / "releases.json").read_bytes())["versions"]
        return (active(SC_UNIT) and (SC / "current").resolve() == SC / "versions" / TARGET
                and any(v.get("version") == TARGET and v.get("disposition", "").lower() == "good" for v in versions)
                and all(counts().get(n) == 1 for n in REQUIRED_PROCESSES)
                and counts().get("AutomationService", 0) == 0 and web_get("/configuration/")
                and web_core_identity())
    except (OSError, ValueError, KeyError, TypeError):
        return False


def hosted_ready():
    try:
        with urllib.request.urlopen("http://127.0.0.1/operator/status", timeout=3) as response:
            status = json.loads(response.read(65536))
        return (active(TC_UNIT) and counts().get("AutomationService") == 1
                and all(counts().get(n) == 1 for n in REQUIRED_PROCESSES)
                and isinstance(status.get("hasScreens"), bool)
                and web_get("/") and web_get("/automation/") and web_get("/operator/")
                and web_get("/configuration/"))
    except (OSError, ValueError, AttributeError):
        return False


def activate():
    tx = tx_path()
    j = journal(tx)
    require(j["phase"] == "installed", f"Activation requires installed checkpoint; current: {j['phase']}")
    require(not counts() and present(WORK / MARKER_NAME), "Products not safely inhibited")
    require((SC / "current").resolve() == SC / "versions" / TARGET
            and (TC / "current").resolve() == TC / "versions" / j["testcentrix"], "Unexpected release links")
    require(db_check(TC / DB_REL) == db_check(tx / "backup/automation.db"), "Migrated DB inventory changed")
    run("apache2ctl", "configtest")
    print("Starting both products; configured Startup Scripts may execute.", flush=True)
    state(tx, "activating")
    try:
        clear_inhibitor()
        systemctl("start", SC_UNIT)
        wait_until(core_ready, "SigCore failed initial 3.0.0 probation, API listener or web checks", 100)
        systemctl("start", TC_UNIT)
        wait_until(hosted_ready, "TestCentrix service or hosted Apache routes failed readiness", 60)
        release_path = TC / "releases.json"
        release = M.json_load(release_path.read_bytes())
        release["versions"][0]["disposition"] = "Good"
        atomic_bytes(release_path, M.canonical_json(release), 0o644)
        systemctl("enable", SC_UNIT, TC_UNIT)
        require(enabled(SC_UNIT) and enabled(TC_UNIT), "Services not enabled")
        state(tx, "active")
        print("ACTIVATION PASSED. Independent services are enabled. Complete device I/O, configuration and reboot regression before release.")
    except BaseException:
        print("Activation failed. Inhibiting and stopping both products; no automatic rollback/start.", file=sys.stderr)
        mark_inhibited()
        stop_products()
        state(tx, "activation-failed")
        raise


def move_aside(src, dst):
    if present(src):
        require(not present(dst), f"Recovery destination already exists: {dst}")
        os.rename(src, dst)
        fsync_dir(src.parent)
        fsync_dir(dst.parent)


def rollback():
    tx = tx_path()
    j = journal(tx)
    phase = j["phase"]
    require(phase not in ("rolled-back", "verified-only", "verifying", "staged"),
            f"No live commit to roll back in phase {phase}; inspect transaction first")
    print("Restoring 2.0.29; preserving post-upgrade data in recovery. Services will remain stopped.", flush=True)
    mark_inhibited()
    stop_products()
    backup = tx / "backup"
    # Snapshot is complete before any product file is changed. If installation
    # was interrupted earlier, no old product file needs restoration.
    mutation_possible = phase in {"committing", "installed", "activating", "active", "activation-failed", "rolling-back"}
    if mutation_possible:
        require((backup / "index.json").is_file() and (backup / "automation.db").is_file(),
                "Missing required recovery checkpoint")
        recovery = tx / "recovery"
        recovery.mkdir(mode=0o700, exist_ok=True)
        if phase != "rolling-back":
            # Keep post-upgrade settings in case the operator needs to reconcile them.
            for label in ("properties", "device", "completed", "releases"):
                path = managed_paths()[label]
                if path.is_file():
                    atomic_copy(path, recovery / ("post-upgrade-" + label), 0o600, 0, 0)
            state(tx, "rolling-back")
        move_aside(TC, recovery / "testcentrix")
        move_aside(SC / "versions" / TARGET, recovery / "sigcore-release")
        restore_files(tx, ["launcher", "releases", "current", "completed", "properties", "device",
                           "old-unit", "new-unit", "legacy-conf-enabled", "legacy-site-enabled",
                           "legacy-conf-available", "legacy-site-available", "sc-conf-available",
                           "tc-conf-available", "sc-conf-enabled", "tc-conf-enabled"])
        # The original DB was never moved. Do not replace or discard it.
        require(db_check(SC / DB_REL) == M.json_load((backup / "database-inventory.json").read_bytes()),
                "Original database inventory differs; leave products stopped for explicit recovery")
    systemctl("daemon-reload")
    run("apache2ctl", "configtest")
    systemctl("reload", "apache2.service")
    require(not counts(), "Unexpected process start during rollback")
    state(tx, "rolled-back")
    print(f"Rollback files restored. All products remain stopped and inhibited. Recovery: {tx}")


def resume_old():
    tx = tx_path()
    require(journal(tx)["phase"] == "rolled-back", "Old startup requires rolled-back checkpoint")
    require((SC / "current").resolve() == SC / "versions" / SOURCE and not present(TC),
            "Old layout not fully restored")
    require(not counts(), "A product process is unexpectedly running")
    print("Starting the original integrated release; configured Startup Scripts may execute.", flush=True)
    try:
        clear_inhibitor()
        systemctl("start", SC_UNIT)
        wait_until(lambda: active(SC_UNIT) and counts().get("AutomationService") == 1,
                   "Old integrated service did not start", 60)
        systemctl("enable", SC_UNIT)
        state(tx, "old-resumed")
    except BaseException:
        mark_inhibited()
        stop_products()
        raise


def abort_stage():
    tx = tx_path()
    j = journal(tx)
    require(j["phase"] in ("verifying", "staged"), "Live changes may have occurred; use rollback instead")
    require(not present(WORK / MARKER_NAME), "An active inhibitor requires explicit recovery")
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    target = WORK / f"{TARGET}-aborted-{stamp}"
    move_aside(tx, target)
    print("Pre-cutover stage archived without touching the running products:", target)


def archive_rollback():
    tx = tx_path()
    require(journal(tx)["phase"] == "old-resumed", "Archive only after explicit old-release recovery")
    require((SC / "current").resolve() == SC / "versions" / SOURCE and not present(TC)
            and active(SC_UNIT) and not present(WORK / MARKER_NAME),
            "Old active layout was not re-established")
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    target = WORK / f"{TARGET}-recovered-{stamp}"
    move_aside(tx, target)
    print("Recovery journal and all saved data preserved at:", target)


def status():
    tx = tx_path()
    print("Transaction:", tx)
    if present(tx / "journal.json"):
        print(json.dumps(journal(tx), indent=2))
    else:
        print("No transaction")
    print("Inhibited:", present(WORK / MARKER_NAME))
    print("Processes:", counts())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("install")
    p.add_argument("package", type=Path)
    resume = sub.add_parser("resume-staged")
    resume.add_argument("manifest_hash")
    for action in ("activate", "rollback", "resume-old", "status", "abort-stage", "archive-rollback"):
        sub.add_parser(action)
    args = parser.parse_args()
    try:
        with root_lock():
            if args.command == "install":
                install(args.package.resolve())
            elif args.command == "resume-staged":
                resume_staged(args.manifest_hash)
            else:
                {"activate": activate, "rollback": rollback, "resume-old": resume_old, "status": status, "abort-stage": abort_stage, "archive-rollback": archive_rollback}[args.command]()
        return 0
    except (Exception, KeyboardInterrupt) as exc:
        print(f"FAIL: {exc}. Inspect journal/status before retrying; never start services blindly.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
