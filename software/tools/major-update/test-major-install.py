#!/usr/bin/env python3
"""Exercise the migration and recovery against disposable files, never a real Pi.

Systemd, process readiness and Apache commands are simulated. Real SQLite files,
atomic renames, signature verification, release extraction, and rollback file
restoration are exercised on disk.
"""
import contextlib
import importlib.util
import io
import json
import os
import sys
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

if os.name != "posix":
    sys.exit("Cutover fixture suite requires Linux; package tests run on Windows via test-major-installer.")

HERE = Path(__file__).resolve().parent


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


I = load("major_install", "major-install.py")
PKG = load("major_package_tests", "test-major-package.py")


class InstallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        PKG.PackageTests.setUpClass()
        cls.package = PKG.PackageTests.package
        cls.key = PKG.PackageTests.pub

    @classmethod
    def tearDownClass(cls):
        PKG.PackageTests.tearDownClass()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.sc, self.tc, self.work = root / "sigcore", root / "testcentrix", root / "upgrade"
        self.systemd, self.apache = root / "systemd", root / "apache"
        for path in (self.sc / "versions/2.0.29", self.sc / "automation-data", self.sc / "keys",
                     self.work, self.systemd, self.apache / "conf-enabled", self.apache / "conf-available",
                     self.apache / "sites-enabled", self.apache / "sites-available"):
            path.mkdir(parents=True, exist_ok=True)
        self.active_units = {I.SC_UNIT, "apache2.service"}
        self.enabled_units = {I.SC_UNIT}
        self.started = []
        self.old_config = {"version": I.SOURCE, "revision": "revB",
                           "executables": ["sigcoreserver", "WebBridge", "SigCoreUpdater", "ModbusBridge", "AutomationService"]}
        self.old_properties = {"global": {"systemSerialNumber": "TEST-001", "systemName": "fixture"},
                               "network": {"hostname": "testhost"}, "logger": {"server": "local",
                               "password": "fixture only"}, "hardware": [1, 2, 3]}
        self.old_history = {"versions": [{"version": "2.0.28", "disposition": "Good"},
                                         {"version": "2.0.29", "disposition": "Good"}]}
        self.files = {
            self.sc / "SigCoreLauncher": b"old launcher",
            self.sc / "versions/2.0.29/config.json": I.M.canonical_json(self.old_config),
            self.sc / "properties.json": I.M.canonical_json(self.old_properties),
            self.sc / "device.json": b'{"fixture":true}',
            self.sc / "completed-tasks.json": b'{"CompletedTasks":["existing"]}',
            self.sc / "releases.json": I.M.canonical_json(self.old_history),
            self.sc / "keys/sigcore_public.pem": self.key.read_bytes(),
            self.systemd / I.SC_UNIT: b"old unit",
            self.apache / "conf-available" / I.LEGACY_CONF: b"old Apache config",
        }
        for path, data in self.files.items():
            path.write_bytes(data)
        (self.sc / "current").symlink_to(self.sc / "versions/2.0.29")
        (self.apache / "conf-enabled" / I.LEGACY_CONF).symlink_to("../conf-available/" + I.LEGACY_CONF)
        db = self.sc / I.DB_REL
        with contextlib.closing(sqlite3.connect(db)) as conn:
            conn.execute("CREATE TABLE points(id TEXT PRIMARY KEY, value INTEGER)")
            conn.execute("INSERT INTO points VALUES('persistent-guid', 42)")
            conn.commit()
        self.old_db = db.read_bytes()
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.stack.close)
        for name, value in {"SC": self.sc, "TC": self.tc, "WORK": self.work, "SYSTEMD": self.systemd,
                             "APACHE": self.apache, "HERE": HERE}.items():
            self.stack.enter_context(patch.object(I, name, value))
        self.stack.enter_context(patch.object(I.PREFLIGHT, "preflight", return_value=0))
        # Fixture paths are unprivileged. No change to real host ownership.
        for fn in ("fchown", "chown", "lchown"):
            self.stack.enter_context(patch.object(I.os, fn))
        self.stack.enter_context(patch.object(I.pwd, "getpwnam", return_value=SimpleNamespace(pw_uid=1000)))
        self.stack.enter_context(patch.object(I.grp, "getgrnam", return_value=SimpleNamespace(gr_gid=1000)))
        self.stack.enter_context(patch.object(I, "systemctl", side_effect=self.systemctl))
        self.stack.enter_context(patch.object(I, "run", return_value=SimpleNamespace(returncode=0)))
        self.stack.enter_context(patch.object(I, "active", side_effect=lambda unit: unit in self.active_units))
        self.stack.enter_context(patch.object(I, "enabled", side_effect=lambda unit: unit in self.enabled_units))
        self.stack.enter_context(patch.object(I, "counts", side_effect=self.counts))
        self.stack.enter_context(patch.object(I, "wait_until", side_effect=self.wait_until))
        self.stack.enter_context(contextlib.redirect_stdout(io.StringIO()))

    def systemctl(self, action, *units, **kw):
        if action == "show":
            unit = units[0]
            return SimpleNamespace(returncode=0, stdout="loaded\n" if (self.systemd / unit).exists() else "not-found\n")
        if action == "stop":
            self.active_units.difference_update(units)
        if action == "disable":
            self.enabled_units.difference_update(units)
        if action == "start":
            self.started.extend(units)
            self.active_units.update(units)
        if action == "enable":
            self.enabled_units.update(units)
        return SimpleNamespace(returncode=0, stdout="")

    def counts(self):
        result = {}
        if I.SC_UNIT in self.active_units:
            result.update({n: 1 for n in I.REQUIRED_PROCESSES})
            if (self.sc / "current").resolve().name == "2.0.29":
                result["AutomationService"] = 1
        if I.TC_UNIT in self.active_units:
            result["AutomationService"] = 1
        return result

    @staticmethod
    def wait_until(predicate, message, seconds=60):
        if not predicate():
            raise RuntimeError(message)

    def install(self):
        I.install(self.package)

    def assert_restored(self):
        self.assertEqual(I.journal(I.tx_path())["phase"], "rolled-back")
        self.assertEqual((self.sc / "current").resolve(), self.sc / "versions/2.0.29")
        self.assertFalse(self.tc.exists())
        self.assertFalse((self.sc / "versions/3.0.0").exists())
        self.assertFalse((self.systemd / I.TC_UNIT).exists())
        self.assertFalse((self.apache / "conf-enabled" / I.NEW_SC_CONF).exists())
        self.assertTrue((self.apache / "conf-enabled" / I.LEGACY_CONF).is_symlink())
        for path, original in self.files.items():
            self.assertEqual(path.read_bytes(), original, str(path))
        self.assertEqual((self.sc / I.DB_REL).read_bytes(), self.old_db)
        self.assertFalse(self.counts())
        self.assertTrue((self.work / I.MARKER_NAME).exists())

    def test_install_preserves_source_and_stops_without_starting(self):
        self.install()
        self.assertEqual(I.journal(I.tx_path())["phase"], "installed")
        self.assertEqual(self.started, [])
        self.assertFalse(self.counts())
        self.assertTrue((self.work / I.MARKER_NAME).exists())
        self.assertEqual((self.sc / "current").resolve(), self.sc / "versions/3.0.0")
        self.assertEqual((self.sc / I.DB_REL).read_bytes(), self.old_db)
        self.assertEqual((self.sc / "properties.json").read_bytes(), self.files[self.sc / "properties.json"])
        self.assertEqual((self.sc / "device.json").read_bytes(), self.files[self.sc / "device.json"])
        self.assertEqual(I.db_check(self.tc / I.DB_REL), {"points": 1})
        with contextlib.closing(sqlite3.connect(self.tc / I.DB_REL)) as conn:
            self.assertEqual(conn.execute("SELECT * FROM points").fetchall(), [("persistent-guid", 42)])
        props = json.loads((self.tc / "properties.json").read_bytes())
        self.assertEqual(props["global"], {"systemSerialNumber": "TEST-001"})
        self.assertNotIn("hardware", props)
        self.assertEqual(props["logger"], self.old_properties["logger"])
        self.assertTrue((self.apache / "conf-enabled" / I.NEW_TC_CONF).is_symlink())
        self.assertFalse((self.apache / "conf-enabled" / I.LEGACY_CONF).exists())
        history = json.loads((self.sc / "releases.json").read_bytes())
        self.assertEqual(history["versions"][:2], self.old_history["versions"])
        self.assertEqual(history["versions"][-1]["disposition"], "Ready")

    def test_rollback_restores_exact_prior_files(self):
        self.install()
        I.rollback()
        self.assert_restored()
        self.assertTrue((I.tx_path() / "recovery/testcentrix" / I.DB_REL).is_file())

    def test_interrupted_commit_recovery(self):
        with patch.object(I, "install_routes", side_effect=RuntimeError("injected Apache failure")):
            with self.assertRaisesRegex(RuntimeError, "injected"):
                self.install()
        self.assertEqual(I.journal(I.tx_path())["phase"], "committing")
        self.assertTrue((self.work / I.MARKER_NAME).exists())
        self.assertFalse(self.counts())
        I.rollback()
        self.assert_restored()

    def stage_only(self):
        with patch.object(I, "finish_install", side_effect=RuntimeError("interrupted before stop")):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                self.install()
        self.assertEqual(I.journal(I.tx_path())["phase"], "staged")
        self.assertFalse((self.work / I.MARKER_NAME).exists())
        self.assertEqual(self.counts().get("AutomationService"), 1)

    def test_interrupted_stage_can_resume_without_reupload(self):
        self.stage_only()
        digest = I.M.hash_file(I.tx_path() / "verified/installer-manifest.json")
        I.resume_staged(digest)
        self.assertEqual(I.journal(I.tx_path())["phase"], "installed")
        self.assertFalse(self.counts())
        self.assertEqual(self.started, [])

    def test_tampered_staged_tree_rejected_before_service_stop(self):
        self.stage_only()
        digest = I.M.hash_file(I.tx_path() / "verified/installer-manifest.json")
        (I.tx_path() / "sigcore-stage/www/menu.html").write_bytes(b"<wrong")
        with self.assertRaisesRegex(RuntimeError, "Staged SCU hash mismatch"):
            I.resume_staged(digest)
        self.assertEqual(self.counts().get("AutomationService"), 1)
        self.assertFalse((self.work / I.MARKER_NAME).exists())

    def test_different_local_manifest_cannot_resume(self):
        self.stage_only()
        with self.assertRaisesRegex(RuntimeError, "does not match"):
            I.resume_staged("0" * 64)
        self.assertEqual(self.counts().get("AutomationService"), 1)

    def test_activation_order_and_enable_only_after_ready(self):
        self.install()
        with patch.object(I, "core_ready", side_effect=lambda: self.counts().get("AutomationService", 0) == 0
                          and I.SC_UNIT in self.active_units), patch.object(I, "hosted_ready", side_effect=lambda: I.TC_UNIT in self.active_units):
            I.activate()
        self.assertEqual(self.started, [I.SC_UNIT, I.TC_UNIT])
        self.assertEqual(I.journal(I.tx_path())["phase"], "active")
        self.assertFalse((self.work / I.MARKER_NAME).exists())
        self.assertEqual(self.enabled_units, {I.SC_UNIT, I.TC_UNIT})

    def test_activation_failure_stops_and_inhibits(self):
        self.install()
        with patch.object(I, "core_ready", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "probation"):
                I.activate()
        self.assertEqual(I.journal(I.tx_path())["phase"], "activation-failed")
        self.assertEqual(self.started, [I.SC_UNIT])
        self.assertFalse(self.counts())
        self.assertTrue((self.work / I.MARKER_NAME).exists())
        self.assertEqual(self.enabled_units, set())
        I.rollback()
        self.assert_restored()

    def test_wal_snapshot_includes_committed_uncheckpointed_data(self):
        original = self.sc / I.DB_REL
        snapshot = self.work / "wal-backup.db"
        with contextlib.closing(sqlite3.connect(original)) as conn:
            self.assertEqual(conn.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
            conn.execute("PRAGMA wal_autocheckpoint=0")
            conn.execute("INSERT INTO points VALUES ('wal-guid', 17)")
            conn.commit()
            self.assertTrue(Path(str(original) + "-wal").exists())
            self.assertEqual(I.sqlite_backup(original, snapshot), {"points": 2})
            with contextlib.closing(sqlite3.connect(snapshot)) as saved:
                self.assertEqual(saved.execute("SELECT value FROM points WHERE id='wal-guid'").fetchone(), (17,))

    def test_interrupted_rollback_can_resume(self):
        self.install()
        with patch.object(I, "restore_files", side_effect=RuntimeError("injected restoration failure")):
            with self.assertRaisesRegex(RuntimeError, "injected"):
                I.rollback()
        self.assertEqual(I.journal(I.tx_path())["phase"], "rolling-back")
        self.assertTrue((self.work / I.MARKER_NAME).exists())
        I.rollback()
        self.assert_restored()

    def test_post_activation_changes_are_retained_in_recovery(self):
        self.install()
        # Simulate changes after first activation.
        I.state(I.tx_path(), "active")
        with contextlib.closing(sqlite3.connect(self.tc / I.DB_REL)) as conn:
            conn.execute("INSERT INTO points VALUES ('new-guid', 7)")
            conn.commit()
        changed = b'{"new":"changed"}'
        (self.sc / "properties.json").write_bytes(changed)
        I.rollback()
        self.assert_restored()
        rec = I.tx_path() / "recovery"
        self.assertEqual((rec / "post-upgrade-properties").read_bytes(), changed)
        self.assertEqual(I.db_check(rec / "testcentrix" / I.DB_REL), {"points": 2})


if __name__ == "__main__":
    unittest.main(verbosity=2)
