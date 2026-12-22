#!/usr/bin/env python3
"""Windows SSH/SCP entry point for the major installer; no /tmp payload uploads."""
import argparse
import hashlib
import zipfile
from pathlib import Path
import re
import shlex
import subprocess
import sys
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REMOTE_ROOT = "/opt/sigcore-major-upgrade"
HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}\Z")
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\Z")


def run(args, **kw):
    return subprocess.run(args, check=True, **kw)


def remote_command(*args):
    return shlex.join(str(a) for a in args)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "activate", "rollback", "resume-old", "status", "abort-stage", "archive-rollback"))
    parser.add_argument("host")
    parser.add_argument("version")
    args = parser.parse_args()
    if not HOST.fullmatch(args.host) or not VERSION.fullmatch(args.version):
        parser.error("Invalid host or numeric version")
    if args.version != "3.0.0":
        parser.error("This cutover implementation supports 3.0.0 only")
    target = f"sigcoreuc@{args.host}"
    if args.action != "install":
        script = f"{REMOTE_ROOT}/{args.version}/major-install.py"
        run(["ssh", "-t", target, remote_command("sudo", "-n", "python3", "-B", script, args.action)])
        return
    package = ROOT / "build" / "major-update" / args.version / f"SigCore-{args.version}-major-update.zip"
    if not package.is_file():
        sys.exit(f"Missing signed package: {package}")
    scripts = [HERE / name for name in ("major-install.py", "major-package.py", "major-preflight.py")]
    for path in scripts:
        if not path.is_file():
            sys.exit(f"Installer source missing: {path}")
    # Check the journal before transferring a large package. This is a read-only
    # query; resume-staged rechecks the phase and authenticates the retained stage
    # under the remote installer lock before stopping anything.
    journal_path = f"{REMOTE_ROOT}/{args.version}/journal.json"
    query = ("import json, pathlib, sys; p=pathlib.Path(sys.argv[1]); "
             "print(json.loads(p.read_text())['phase'] if p.exists() else 'none')")
    result = run(["ssh", target, remote_command("sudo", "-n", "python3", "-B", "-c", query, journal_path)],
                 capture_output=True, text=True)
    phase = result.stdout.strip()
    if phase not in ("none", "staged"):
        sys.exit(f"Existing transaction is {phase}; use major-update status to inspect it")
    resume = phase == "staged"
    manifest_hash = None
    if resume:
        with zipfile.ZipFile(package) as archive:
            info = archive.getinfo("installer-manifest.json")
            if info.file_size > 64 * 1024:
                sys.exit("Invalid package manifest size")
            manifest_hash = hashlib.sha256(archive.read(info)).hexdigest()
    # Unique disk-backed incoming directory; never place the multi-hundred MB
    # package in the Pi's RAM-backed /tmp.
    incoming = "/home/sigcoreuc/.sigcore-major-upload-" + uuid.uuid4().hex
    run(["ssh", target, remote_command("mkdir", "-m", "700", incoming)])
    files = scripts if resume else [package, *scripts]
    print("Resuming staged installation; uploading only updated installer scripts..." if resume else
          "Uploading signed package and installer to the Pi's home filesystem...", flush=True)
    try:
        run(["scp", "-q", *(str(p) for p in files), target + ":" + incoming + "/"])
        action = ["resume-staged", manifest_hash] if resume else ["install", incoming + "/" + package.name]
        run(["ssh", target, remote_command("sudo", "-n", "python3", "-B",
                                           incoming + "/major-install.py", *action)])
    except BaseException:
        print(f"Upload retained for investigation: {incoming}", file=sys.stderr)
        raise
    # Clean only exact known uploaded files, not an arbitrary directory tree.
    run(["ssh", target, remote_command("rm", "-f", *(incoming + "/" + p.name for p in files))])
    run(["ssh", target, remote_command("rmdir", incoming)])


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError, KeyboardInterrupt) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        sys.exit(1)
