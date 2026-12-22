#!/usr/bin/env python3
"""Build and authenticate a coordinated SigCore/TestCentrix major-upgrade envelope.

No deployment or service changes. Python's standard library + OpenSSL, using
the existing SigCore RSA/SHA-256/PKCS#1 signing convention.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import zipfile

FORMAT = "sigcore-major-update-v1"
EXECUTABLES = {"sigcoreserver", "WebBridge", "ModbusBridge", "SigCoreUpdater"}
PAYLOAD = {
    "sigcore/update.scu", "sigcore/update.scu.sig", "sigcore/manifest.json",
    "sigcore/manifest.sig", "sigcore/SigCoreLauncher",
    "testcentrix/AutomationService", "testcentrix/config.json",
    "testcentrix/testcentrix-hosted.conf",
}
METADATA = {"installer-manifest.json", "installer-manifest.sig"}
VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
MAX_METADATA = 64 * 1024
MAX_FILE = 1 << 30
MAX_ARCHIVE = 2 << 30


def require(condition, message):
    if not condition:
        raise ValueError(message)


def version(value):
    require(isinstance(value, str) and VERSION.fullmatch(value), f"Invalid version: {value!r}")
    return tuple(map(int, value.split(".")))


def validate_versions(source, target, automation):
    a, b = version(source), version(target)
    version(automation)
    require(b[0] == a[0] + 1 and b[1:] == (0, 0),
            "Only a consecutive major-version .0.0 upgrade is supported")


def json_load(data):
    def no_duplicates(pairs):
        out = {}
        for key, value in pairs:
            require(key not in out, f"Duplicate JSON key: {key}")
            out[key] = value
        return out
    require(len(data) <= MAX_METADATA, "JSON metadata too large")
    return json.loads(data, object_pairs_hook=no_duplicates)


def canonical_json(data):
    return (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8")


def hash_file(path):
    with Path(path).open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
        return digest.hexdigest()


def openssl():
    exe = shutil.which("openssl")
    if not exe and os.name == "nt":
        git = shutil.which("git")
        roots = []
        if git:
            roots.append(Path(git).resolve().parent.parent)
        roots.extend(Path(os.environ.get(key, default)) / "Git" for key, default in
                     (("ProgramFiles", r"C:\Program Files"), ("ProgramFiles(x86)", r"C:\Program Files (x86)")))
        for root in roots:
            candidate = root / "usr" / "bin" / "openssl.exe"
            if candidate.is_file():
                exe = str(candidate)
                break
    require(exe, "OpenSSL not found (install Git for Windows or OpenSSL)")
    return exe


def run_ssl(*args, **kwargs):
    subprocess.run([openssl(), *map(str, args)], check=True, **kwargs)


def sign(data, signature, private_key):
    # Used by the disposable-key test fixtures, not by the production build.
    run_ssl("dgst", "-sha256", "-sign", private_key, "-out", signature, data)


def sign_major_manifest(root, manifest, signature, private_key):
    """Invoke the established SigCore UpdateBuilder; never prompt via OpenSSL."""
    output = root / "build/update/Release/net8.0"
    builder = output / ("SigCoreUpdateBuilder.exe" if os.name == "nt" else "SigCoreUpdateBuilder")
    require(builder.is_file(), "SigCoreUpdateBuilder must be rebuilt: run build-major-installer.bat")
    require(signature == manifest.with_suffix(".sig"), "Unexpected major signature filename")
    subprocess.run([str(builder), "--sign-major-manifest", str(manifest), str(private_key)], check=True)
    require(signature.is_file() and 0 < signature.stat().st_size <= MAX_METADATA,
            "UpdateBuilder did not produce the major manifest signature")


def verify_signature(data, signature, public_key):
    run_ssl("dgst", "-sha256", "-verify", public_key, "-signature", signature, data,
            stdout=subprocess.DEVNULL)


def key_fingerprint(key):
    result = subprocess.run([openssl(), "pkey", "-pubin", "-in", str(key),
                             "-outform", "DER"], check=True, stdout=subprocess.PIPE)
    return hashlib.sha256(result.stdout).hexdigest()


def check_elf_header(data, name):
    require(len(data) >= 20 and data[:4] == b"\x7fELF" and data[4:6] == b"\x02\x01"
            and int.from_bytes(data[18:20], "little") == 183,
            f"{name} is not a Linux ARM64 executable")


def check_elf(path):
    with path.open("rb") as stream:
        check_elf_header(stream.read(64), path.name)


def read_exact(stream, n):
    value = stream.read(n)
    require(len(value) == n, "Truncated SCU archive")
    return value


def safe_relative(name):
    require(name and "\\" not in name and "\x00" not in name and ":" not in name,
            f"Unsafe archive path: {name!r}")
    p = PurePosixPath(name)
    require(not p.is_absolute() and all(part not in ("", ".", "..") for part in name.split("/")),
            f"Unsafe archive path: {name!r}")
    return p


def inspect_scu(path, expected_version):
    """Inspect SCU1 exactly; reject ambiguous paths, truncated entries and old Automation."""
    size = path.stat().st_size
    require(size < MAX_ARCHIVE, "SCU exceeds supported size")
    seen = set()
    seen_folded = set()
    with path.open("rb") as stream:
        require(read_exact(stream, 4) == b"SCU1", "Wrong SCU magic")
        count, = struct.unpack("<I", read_exact(stream, 4))
        require(0 < count <= 10000, "Invalid SCU file count")
        config = None
        for _ in range(count):
            length, = struct.unpack("<H", read_exact(stream, 2))
            name = read_exact(stream, length).decode("utf-8")
            safe_relative(name)
            require(name.casefold() not in seen_folded, f"Duplicate SCU path: {name}")
            seen.add(name)
            seen_folded.add(name.casefold())
            require("automationservice" not in name.casefold() and
                    name.casefold().split("/")[-1] not in
                    {"sigcore-operator.conf", "sigcore-automation.conf", "install-operator-interface.sh"},
                    f"Legacy integrated payload: {name}")
            length, = struct.unpack("<Q", read_exact(stream, 8))
            require(length <= MAX_FILE and length <= size - stream.tell(), f"Invalid SCU entry size: {name}")
            if name == "config.json":
                require(length <= MAX_METADATA, "SCU config too large")
                config = json_load(read_exact(stream, length))
            elif name in EXECUTABLES:
                require(length >= 64, f"Executable too small: {name}")
                check_elf_header(read_exact(stream, 64), name)
                stream.seek(length - 64, os.SEEK_CUR)
            else:
                stream.seek(length, os.SEEK_CUR)
        require(stream.tell() == size, "Trailing bytes in SCU")
    require(EXECUTABLES | {"config.json", "installation-tasks.json", "sigcore-website.conf",
                          "install-sigcore-website.sh", "www/menu.html"} <= seen,
            "Incomplete SigCore payload")
    require(isinstance(config, dict) and config.get("version") == expected_version
            and config.get("revision") == "revB"
            and isinstance(config.get("executables"), list)
            and len(config["executables"]) == len(EXECUTABLES)
            and set(config["executables"]) == EXECUTABLES,
            "SCU version, revision or executable configuration mismatch")
    # A file must not be an ancestor of a second file.
    for name in seen:
        require(not any(str(parent).casefold() in seen_folded for parent in PurePosixPath(name).parents),
                f"SCU path conflicts with parent file: {name}")


def verify_sigcore(root, target, public_key):
    root = Path(root)
    verify_signature(root / "manifest.json", root / "manifest.sig", public_key)
    verify_signature(root / "update.scu", root / "update.scu.sig", public_key)
    obj = json_load((root / "manifest.json").read_bytes())
    require(obj.get("latest_version") == target and obj.get("hardware_rev") == "revB"
            and obj.get("public_key_fingerprint", "").lower() == key_fingerprint(public_key),
            "SigCore inner manifest identity or public key mismatch")
    entries = obj.get("versions", [])
    matching = [e for e in entries if e.get("version") == target]
    require(len(matching) == 1, "Missing/duplicate target version in inner manifest")
    entry = matching[0]
    require(entry.get("hash_sha256", "").lower() == hash_file(root / "update.scu"),
            "Inner manifest SCU digest mismatch")
    require(len(entry.get("executables", [])) == len(EXECUTABLES)
            and set(entry.get("executables", [])) == EXECUTABLES,
            "Unexpected inner executable manifest")
    inspect_scu(root / "update.scu", target)


def validate_outer_manifest(manifest):
    require(isinstance(manifest, dict) and manifest.get("format") == FORMAT
            and manifest.get("revision") == "revB"
            and manifest.get("architecture") == "linux-arm64",
            "Unsupported major-upgrade format")
    validate_versions(manifest.get("from_version"), manifest.get("sigcore_version"),
                      manifest.get("testcentrix_version"))
    require(isinstance(manifest.get("files"), dict) and set(manifest["files"]) == PAYLOAD,
            "Package inventory differs from the expected format")
    for name, details in manifest["files"].items():
        require(isinstance(details, dict) and type(details.get("size")) is int
                and 0 < details["size"] <= MAX_FILE and isinstance(details.get("sha256"), str)
                and DIGEST.fullmatch(details["sha256"]), f"Invalid entry metadata: {name}")


def unpack_and_verify(package, public_key, dest):
    """Authenticate against an already trusted public key; dest must be fresh/private."""
    require(not dest.exists(), "Verification destination must not already exist")
    dest.mkdir(mode=0o700)
    with zipfile.ZipFile(package) as archive:
        infos = archive.infolist()
        names = [i.filename for i in infos]
        require(len(names) == len(PAYLOAD | METADATA) and set(names) == PAYLOAD | METADATA,
                "Unexpected, missing or duplicate ZIP entries")
        require(sum(i.file_size for i in infos) <= MAX_ARCHIVE, "Installer package too large")
        for i in infos:
            require(not i.is_dir() and not stat.S_ISLNK(i.external_attr >> 16)
                    and 0 < i.file_size <= (MAX_METADATA if i.filename in METADATA else MAX_FILE),
                    f"Unsupported ZIP entry: {i.filename}")
        for name in METADATA:
            (dest / name).write_bytes(archive.read(name))
        verify_signature(dest / "installer-manifest.json", dest / "installer-manifest.sig", public_key)
        manifest = json_load((dest / "installer-manifest.json").read_bytes())
        validate_outer_manifest(manifest)
        for name, details in manifest["files"].items():
            info = archive.getinfo(name)
            require(info.file_size == details["size"], f"Size mismatch: {name}")
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256()
            with archive.open(info) as source, target.open("xb") as output:
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    output.write(block)
                    digest.update(block)
            require(digest.hexdigest() == details["sha256"], f"Hash mismatch: {name}")
    verify_sigcore(dest / "sigcore", manifest["sigcore_version"], public_key)
    check_elf(dest / "sigcore/SigCoreLauncher")
    check_elf(dest / "testcentrix/AutomationService")
    tc = json_load((dest / "testcentrix/config.json").read_bytes())
    require(tc == {"version": manifest["testcentrix_version"], "architecture": "linux-arm64",
                   "executables": ["AutomationService"]}, "TestCentrix configuration mismatch")
    return manifest


def build(args):
    source, target, automation = args.from_version, args.sigcore_version, args.testcentrix_version
    validate_versions(source, target, automation)
    root = args.sigcore_root.resolve()
    tc = args.testcentrix_root.resolve()
    update = root / "build/update/updates/revB" / target
    public = root / "keys/sigcore_public.pem"
    private = root / "keys/sigcore_private.pem"
    sources = {f"sigcore/{name}": update / name for name in
               ("update.scu", "update.scu.sig", "manifest.json", "manifest.sig")}
    sources.update({
        "sigcore/SigCoreLauncher": root / "build/launcher/publish/SigCoreLauncher",
        "testcentrix/AutomationService": tc / "build/automationservice/publish/AutomationService",
        "testcentrix/testcentrix-hosted.conf": tc / "deployment/apache/testcentrix-hosted.conf",
    })
    for name, path in sources.items():
        require(path.is_file() and 0 < path.stat().st_size <= MAX_FILE, f"Missing/invalid build artifact: {path}")
    verify_sigcore(update, target, public)
    check_elf(sources["sigcore/SigCoreLauncher"])
    check_elf(sources["testcentrix/AutomationService"])
    output = root / "build/major-update" / target
    output.mkdir(parents=True, exist_ok=True)
    final = output / f"SigCore-{target}-major-update.zip"
    require(not final.exists(), f"Package already exists; move it aside before rebuilding: {final}")
    with tempfile.TemporaryDirectory(prefix="major-build-", dir=output) as temp:
        temp = Path(temp)
        cfg = temp / "testcentrix-config.json"
        cfg.write_bytes(canonical_json({"version": automation, "architecture": "linux-arm64",
                                        "executables": ["AutomationService"]}))
        sources["testcentrix/config.json"] = cfg
        manifest = {"format": FORMAT, "from_version": source, "sigcore_version": target,
                    "testcentrix_version": automation, "revision": "revB", "architecture": "linux-arm64",
                    "files": {name: {"size": path.stat().st_size, "sha256": hash_file(path)}
                              for name, path in sorted(sources.items())}}
        validate_outer_manifest(manifest)
        meta = temp / "installer-manifest.json"
        sig = temp / "installer-manifest.sig"
        meta.write_bytes(canonical_json(manifest))
        sign_major_manifest(root, meta, sig, private)
        provisional = temp / "package.zip"
        with zipfile.ZipFile(provisional, "w", compression=zipfile.ZIP_STORED) as archive:
            for name, path in sources.items():
                archive.write(path, name)
            archive.write(meta, meta.name)
            archive.write(sig, sig.name)
        unpack_and_verify(provisional, public, temp / "verified")
        os.replace(provisional, final)
    print(f"PASS: signed and independently verified {source} -> {target} / TestCentrix {automation}")
    print(f"Package: {final}")
    print("Local package only. No upload, activation or publication.")


def verify(args):
    # On a Pi use the installed public key, never a replacement key from the package.
    with tempfile.TemporaryDirectory(prefix="major-verify-", dir=args.scratch) as temp:
        manifest = unpack_and_verify(args.package, args.public_key, Path(temp) / "verified")
    print(f"PASS: authenticated major package {manifest['from_version']} -> {manifest['sigcore_version']}")
    print(f"TestCentrix {manifest['testcentrix_version']}; {manifest['architecture']}")
    print("No installation performed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("build")
    p.add_argument("from_version")
    p.add_argument("sigcore_version")
    p.add_argument("testcentrix_version")
    p.add_argument("--sigcore-root", type=Path, required=True)
    p.add_argument("--testcentrix-root", type=Path, required=True)
    p.set_defaults(func=build)
    p = sub.add_parser("verify")
    p.add_argument("package", type=Path)
    p.add_argument("--public-key", type=Path, default=Path("/opt/sigcore/keys/sigcore_public.pem"))
    p.add_argument("--scratch", type=Path, required=True,
                   help="Disk-backed existing directory with sufficient space, NOT the Pi /tmp RAM disk")
    p.set_defaults(func=verify)
    args = parser.parse_args()
    try:
        args.func(args)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile,
            subprocess.CalledProcessError, RuntimeError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
