#!/usr/bin/env python3
"""Read-only inspection of the existing Pi before its coordinated upgrade."""
import grp
import json
import os
from pathlib import Path
import platform
import pwd
import re
import shutil
import subprocess
import sys

ROOT = Path("/opt/sigcore")
TC_ROOT = Path("/opt/testcentrix")
SERVICE = "sigcorelauncher.service"
TC_SERVICE = "testcentrix.service"
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\Z")
RELEVANT_DIRECTIVE = re.compile(r"^\s*(Alias(?:Match)?|ProxyPass(?:Reverse)?|Redirect(?:Match)?)\s+", re.I)


def run(*args):
    return subprocess.run(args, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=20, check=False)


def present(path):
    return path.exists() or path.is_symlink()


def describe(path):
    try:
        st = path.lstat()
        suffix = f" -> {os.readlink(path)}" if path.is_symlink() else ""
        return f"{path}{suffix} owner={pwd.getpwuid(st.st_uid).pw_name}:{grp.getgrgid(st.st_gid).gr_name} mode={st.st_mode & 0o7777:04o} bytes={st.st_size}"
    except (OSError, KeyError) as exc:
        return f"{path}: unavailable ({exc})"


def config(path):
    with path.open("r", encoding="utf-8-sig") as stream:
        value = json.load(stream)
    if not isinstance(value, dict):
        raise ValueError(f"Invalid object: {path}")
    return value


def apache_routes():
    """Report route owners, not unrelated vhost content or configuration secrets."""
    for directory in (Path("/etc/apache2/conf-enabled"), Path("/etc/apache2/sites-enabled")):
        print(f"  {directory}:")
        if not directory.is_dir():
            print("    missing")
            continue
        for path in sorted(directory.iterdir()):
            print("    " + describe(path))
            if not path.is_file():
                continue
            try:
                for line in path.read_text(errors="replace").splitlines():
                    match = RELEVANT_DIRECTIVE.match(line)
                    if not match:
                        continue
                    # Report only the directive name and which product paths it owns.
                    routes = [route for route in ("/automation", "/operator", "/configuration",
                                                   "/opt/sigcore", "/opt/testcentrix", "8081", "8080")
                              if route in line.lower()]
                    if routes:
                        print(f"      {match.group(1)}: {', '.join(routes)}")
            except OSError:
                print("      could not read route configuration")


def preflight(source, target):
    blockers = []
    def check(ok, problem):
        if not ok:
            blockers.append(problem)

    print(f"Read-only SigCore major-update inspection: {source} -> {target}")
    print(f"Architecture: {platform.machine()}; kernel: {platform.release()}; root: {os.geteuid() == 0}")
    check(os.geteuid() == 0, "Rerun with authorized sudo; complete inspection requires root")
    check(platform.machine() in ("aarch64", "arm64"), "Expected 64-bit ARM Linux")
    for cmd in ("systemctl", "openssl", "apache2ctl", "python3"):
        path = shutil.which(cmd)
        print(f"Tool {cmd}: {path or 'missing'}")
        check(path is not None, f"Missing {cmd}")

    print("\nInstallation layout:")
    for path in (ROOT, ROOT / "SigCoreLauncher", ROOT / "current", ROOT / "versions",
                 ROOT / "releases.json", ROOT / "properties.json", ROOT / "device.json",
                 ROOT / "keys/sigcore_public.pem", ROOT / "completed-tasks.json",
                 ROOT / "automation-data", ROOT / "automation-data/automation.db",
                 ROOT / "automation-data/automation.db-wal", ROOT / "automation-data/automation.db-shm",
                 TC_ROOT):
        print("  " + describe(path))
    check(ROOT.is_dir() and not ROOT.is_symlink(), "SigCore root missing or symlinked")
    check(not present(TC_ROOT), "Existing TestCentrix installation needs explicit reconciliation")
    check(not present(ROOT / "versions" / target), "Target version directory already exists")
    check((ROOT / "keys/sigcore_public.pem").is_file(), "Missing existing trusted public key")
    check((ROOT / "properties.json").is_file(), "Missing persistent properties")
    check((ROOT / "device.json").is_file(), "Missing device configuration")
    check((ROOT / "automation-data/automation.db").is_file(), "Missing existing Automation database")
    check((ROOT / "SigCoreLauncher").is_file(), "Missing root Launcher")
    current = ROOT / "current"
    expected = ROOT / "versions" / source
    check(current.is_symlink() and current.resolve() == expected, "Unexpected active release path")

    print("\nActive release and history:")
    try:
        cfg = config(current / "config.json")
        print("  version:", cfg.get("version"), "revision:", cfg.get("revision"))
        print("  executables:", json.dumps(cfg.get("executables")))
        check(cfg.get("version") == source and cfg.get("revision") == "revB",
              "Active release version or hardware revision does not match")
        exes = cfg.get("executables", [])
        check(isinstance(exes, list) and any(isinstance(x, str) and Path(x).name.lower() == "automationservice"
                                            for x in exes), "Expected old integrated AutomationService")
    except (OSError, ValueError, TypeError) as exc:
        blockers.append(f"Cannot read active release configuration: {exc}")
    try:
        state = config(ROOT / "releases.json")
        history = [(e["version"], e["disposition"]) for e in state["versions"]]
        print("  versions:", json.dumps(history))
        check(len({v for v, _ in history}) == len(history), "Duplicate release versions")
        check(any(v == source and str(d).lower() == "good" for v, d in history),
              "Expected source release is not marked GOOD")
        check(not any(v == target for v, _ in history), "Target release already appears in state")
        check(not any(VERSION.fullmatch(v) and int(v.split(".")[0]) > int(source.split(".")[0])
                      for v, _ in history), "Unexpected other-major release state")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        blockers.append(f"Cannot read release history: {exc}")

    print("\nService ownership:")
    properties = ["LoadState", "ActiveState", "SubState", "UnitFileState", "FragmentPath",
                  "User", "Group", "MainPID", "KillMode", "WorkingDirectory", "ControlGroup"]
    for service in (SERVICE, TC_SERVICE, "sigcore-automation.service", "apache2.service"):
        result = run("systemctl", "show", service, *[f"--property={p}" for p in properties])
        print("  ", service)
        values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        print("    " + " ".join(f"{k}={values.get(k, '?')}" for k in properties))
        if service == SERVICE:
            check(values.get("LoadState") == "loaded" and values.get("ActiveState") == "active",
                  "Old Launcher service is not active and loaded")
        elif service in (TC_SERVICE, "sigcore-automation.service"):
            check(values.get("LoadState") == "not-found" and values.get("ActiveState") != "active",
                  f"Unexpected service unit {service}")

    print("\nProcesses (names only):")
    counts = {}
    for proc in Path("/proc").iterdir():
        if not proc.name.isdecimal():
            continue
        try:
            binary = Path(os.readlink(proc / "exe")).name
        except OSError:
            continue
        if binary in {"SigCoreLauncher", "sigcoreserver", "WebBridge", "ModbusBridge",
                      "SigCoreUpdater", "AutomationService"}:
            counts[binary] = counts.get(binary, 0) + 1
    print("  " + json.dumps(counts, sort_keys=True))
    check(counts.get("SigCoreLauncher") == 1, "Expected exactly one integrated Launcher")
    check(counts.get("AutomationService") == 1, "Expected exactly one integrated AutomationService")

    print("\nApache route ownership:")
    apache_routes()
    print("\nStorage (free bytes):")
    for path in (Path("/opt"), Path("/tmp"), Path("/home")):
        try:
            du = shutil.disk_usage(path)
            print(f"  {path}: {du.free} / {du.total}")
        except OSError as exc:
            print(f"  {path}: {exc}")
    result = run("findmnt", "-n", "-o", "TARGET,FSTYPE", "-T", "/opt")
    print("  /opt filesystem:", result.stdout.strip() or "unknown")
    print("\nNo services stopped, databases opened, files created or configuration changed.")
    if blockers:
        print("PREFLIGHT BLOCKERS:")
        for item in blockers:
            print("  -", item)
        return 1
    print("PASS: expected source installation detected. This is not authorization to activate an upgrade.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3 or not all(VERSION.fullmatch(v) for v in sys.argv[1:]):
        print("Usage: major-preflight.py FROM_VERSION TO_VERSION", file=sys.stderr)
        sys.exit(2)
    try:
        sys.exit(preflight(*sys.argv[1:]))
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print("PREFLIGHT FAILED:", exc, file=sys.stderr)
        sys.exit(1)
