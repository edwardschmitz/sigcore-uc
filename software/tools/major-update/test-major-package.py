#!/usr/bin/env python3
"""Tests use disposable RSA keys and dummy payloads, never production or a Pi."""
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

SPEC = importlib.util.spec_from_file_location("major_package", Path(__file__).with_name("major-package.py"))
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


def elf(machine=183):
    data = bytearray(64)
    data[:6] = b"\x7fELF\x02\x01"
    data[18:20] = machine.to_bytes(2, "little")
    return bytes(data)


def make_scu(path, entries):
    with path.open("wb") as output:
        output.write(b"SCU1" + struct.pack("<I", len(entries)))
        for name, data in entries:
            encoded = name.encode()
            output.write(struct.pack("<H", len(encoded)) + encoded + struct.pack("<Q", len(data)) + data)


class PackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name) / "sigcore"
        cls.tc = Path(cls.temp.name) / "TestCentrix"
        cls.update = cls.root / "build/update/updates/revB/3.0.0"
        cls.pub = cls.root / "keys/sigcore_public.pem"
        cls.priv = cls.root / "keys/sigcore_private.pem"
        cls.pub.parent.mkdir(parents=True)
        cls.update.mkdir(parents=True)
        M.run_ssl("genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048",
                  "-out", cls.priv, stderr=M.subprocess.DEVNULL)
        M.run_ssl("pkey", "-in", cls.priv, "-pubout", "-out", cls.pub)
        cls.payloads = {
            name: elf() for name in M.EXECUTABLES
        }
        cls.payloads.update({"config.json": M.canonical_json({"version": "3.0.0", "revision": "revB",
                                                              "executables": sorted(M.EXECUTABLES)}),
                             "installation-tasks.json": b"{}", "sigcore-website.conf": b"#",
                             "install-sigcore-website.sh": b"#!/bin/sh", "www/menu.html": b"<html>"})
        make_scu(cls.update / "update.scu", list(cls.payloads.items()))
        cls.inner = {"hardware_rev": "revB", "latest_version": "3.0.0",
                     "public_key_fingerprint": M.key_fingerprint(cls.pub),
                     "versions": [{"version": "3.0.0", "hash_sha256": M.hash_file(cls.update / "update.scu"),
                                   "executables": sorted(M.EXECUTABLES)}]}
        (cls.update / "manifest.json").write_bytes(M.canonical_json(cls.inner))
        M.sign(cls.update / "manifest.json", cls.update / "manifest.sig", cls.priv)
        M.sign(cls.update / "update.scu", cls.update / "update.scu.sig", cls.priv)
        for path, content in ((cls.root / "build/launcher/publish/SigCoreLauncher", elf()),
                              (cls.tc / "build/automationservice/publish/AutomationService", elf()),
                              (cls.tc / "deployment/apache/testcentrix-hosted.conf", b"# TestCentrix hosted\n")):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        cls.args = SimpleNamespace(from_version="2.0.29", sigcore_version="3.0.0", testcentrix_version="1.0.0",
                                   sigcore_root=cls.root, testcentrix_root=cls.tc)
        # Exercise the end-to-end envelope and public-key validation using
        # disposable keys; the production signer is the Windows UpdateBuilder.
        with contextlib.redirect_stdout(io.StringIO()), patch.object(
                M, "sign_major_manifest", side_effect=lambda root, data, sig, key: M.sign(data, sig, key)):
            M.build(cls.args)
        cls.package = cls.root / "build/major-update/3.0.0/SigCore-3.0.0-major-update.zip"

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def verify(self, package, key=None):
        with tempfile.TemporaryDirectory() as tmp:
            return M.unpack_and_verify(package, key or self.pub, Path(tmp) / "verified")

    def altered(self, tmp, transformations, extras=()):
        out = Path(tmp) / "altered.zip"
        with zipfile.ZipFile(self.package) as original, zipfile.ZipFile(out, "w") as archive:
            for name in original.namelist():
                archive.writestr(name, transformations.get(name, original.read(name)))
            for name, value in extras:
                archive.writestr(name, value)
        return out

    def test_valid_package_and_no_signing_keys(self):
        result = self.verify(self.package)
        self.assertEqual(result["sigcore_version"], "3.0.0")
        self.assertEqual(result["testcentrix_version"], "1.0.0")
        with zipfile.ZipFile(self.package) as z:
            self.assertEqual(set(z.namelist()), M.PAYLOAD | M.METADATA)
            self.assertFalse(any(name.endswith(".pem") for name in z.namelist()))

    def test_production_signer_invokes_existing_update_builder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            builder = root / "build/update/Release/net8.0" / (
                "SigCoreUpdateBuilder.exe" if M.os.name == "nt" else "SigCoreUpdateBuilder")
            builder.parent.mkdir(parents=True)
            builder.touch()
            manifest = root / "installer-manifest.json"
            sig = manifest.with_suffix(".sig")
            manifest.write_bytes(b"{}")
            def fake_run(command, **kwargs):
                self.assertEqual(command, [str(builder), "--sign-major-manifest",
                                          str(manifest), str(self.priv)])
                self.assertTrue(kwargs["check"])
                sig.write_bytes(b"test-signature")
            with patch.object(M.subprocess, "run", side_effect=fake_run):
                M.sign_major_manifest(root, manifest, sig, self.priv)
            self.assertEqual(sig.read_bytes(), b"test-signature")

    def test_no_overwrite(self):
        before = M.hash_file(self.package)
        with self.assertRaisesRegex(ValueError, "already exists"):
            M.build(self.args)
        self.assertEqual(M.hash_file(self.package), before)

    def test_tampered_launcher_or_testcentrix_rejected(self):
        for name in ("sigcore/SigCoreLauncher", "testcentrix/AutomationService", "sigcore/update.scu"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                path = self.altered(tmp, {name: elf(62)})
                with self.assertRaisesRegex(ValueError, "mismatch"):
                    self.verify(path)

    def test_tampered_signed_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.altered(tmp, {"installer-manifest.json": b"{}"})
            with self.assertRaises(M.subprocess.CalledProcessError):
                self.verify(path)

    def test_unexpected_archive_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.altered(tmp, {}, [("../escape", b"test")])
            with self.assertRaisesRegex(ValueError, "Unexpected"):
                self.verify(path)

    def test_wrong_trusted_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            key = Path(tmp) / "key.pem"
            public = Path(tmp) / "public.pem"
            M.run_ssl("genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048",
                      "-out", key, stderr=M.subprocess.DEVNULL)
            M.run_ssl("pkey", "-in", key, "-pubout", "-out", public)
            with self.assertRaises(M.subprocess.CalledProcessError):
                self.verify(self.package, public)

    def test_invalid_versions(self):
        for a, b in (("2.0.29", "2.0.30"), ("2.0.29", "4.0.0"), ("2.0.29", "3.0.1"),
                     ("../2.0.29", "3.0.0")):
            with self.subTest(a=a, b=b), self.assertRaises(ValueError):
                M.validate_versions(a, b, "1.0.0")

    def test_invalid_scu_entries(self):
        cases = [("../escape", b"x"), ("a/../../escape", b"x"), ("a\\b", b"x"),
                 ("AutomationService", elf()), ("SIGCORESERVER", elf()),
                 ("www/menu.html/child", b"x")]
        for name, data in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                file = Path(tmp) / "invalid.scu"
                make_scu(file, list(self.payloads.items()) + [(name, data)])
                with self.assertRaises(ValueError):
                    M.inspect_scu(file, "3.0.0")

    def test_incorrect_architecture(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.scu"
            data = dict(self.payloads, sigcoreserver=elf(62))
            make_scu(path, list(data.items()))
            with self.assertRaisesRegex(ValueError, "not a Linux ARM64"):
                M.inspect_scu(path, "3.0.0")

    def test_truncated_or_trailing_scu(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.scu"
            data = (self.update / "update.scu").read_bytes()
            for bad in (data[:-1], data + b"extra"):
                path.write_bytes(bad)
                with self.assertRaises(ValueError):
                    M.inspect_scu(path, "3.0.0")

    def test_incorrect_release_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.scu"
            data = dict(self.payloads)
            data["config.json"] = M.canonical_json({"version": "3.0.1", "revision": "revB",
                                                   "executables": sorted(M.EXECUTABLES)})
            make_scu(path, list(data.items()))
            with self.assertRaisesRegex(ValueError, "configuration mismatch"):
                M.inspect_scu(path, "3.0.0")


if __name__ == "__main__":
    unittest.main(verbosity=2)
