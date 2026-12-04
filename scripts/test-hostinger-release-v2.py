import base64
import importlib.util
import io
import json
import os
from pathlib import Path
import secrets
import subprocess
import tarfile
import tempfile
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("release", Path(__file__).with_name("hostinger-release-v2.py"))
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)


def git(cwd, *args):
    return subprocess.check_output(["git", "-C", str(cwd), *args], stderr=subprocess.DEVNULL).decode().strip()


def assets(label):
    css = "assets/app-" + label + ".css"
    js = "assets/app-" + label + ".js"
    return {"manifest.json": json.dumps({"resources/css/app.css": {"file": css},
            "resources/js/app.js": {"file": js}}).encode(), css: label.encode(), js: b""}


class ReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = tempfile.TemporaryDirectory()
        cls.key = Path(cls.keys.name) / "key.pem"
        cls.pub = Path(cls.keys.name) / "pub.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048",
                        "-out", str(cls.key)], check=True, capture_output=True)
        subprocess.run(["openssl", "pkey", "-in", str(cls.key), "-pubout", "-out", str(cls.pub)],
                       check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.keys.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        (self.home / ".ssh").mkdir(mode=0o700)
        (self.home / ".ssh/cms-release-v2-signing.pub.pem").write_bytes(self.pub.read_bytes())
        self.remote = self.home / "remote.git"
        self.seed = self.home / "seed"
        self.seed.mkdir()
        subprocess.run(["git", "init", "--bare", "--initial-branch=main", str(self.remote)], check=True, capture_output=True)
        git(self.seed, "init", "-b", "main")
        git(self.seed, "config", "user.name", "CI Fixture")
        git(self.seed, "config", "user.email", "fixture@example.test")
        (self.seed / "resources/views").mkdir(parents=True)
        (self.seed / "resources/views/account.blade.php").write_text("old")
        (self.seed / ".gitignore").write_text(".env\n/vendor/\n/public/build/\n")
        git(self.seed, "add", ".")
        git(self.seed, "commit", "-m", "baseline")
        self.old = git(self.seed, "rev-parse", "HEAD")
        git(self.seed, "remote", "add", "origin", str(self.remote))
        git(self.seed, "push", "origin", "main")
        self.app = self.home / "app"
        subprocess.run(["git", "clone", str(self.remote), str(self.app)], check=True, capture_output=True)
        self.web = self.home / "web"
        self.web.mkdir()
        (self.app / "public").mkdir()
        (self.app / "vendor").mkdir()
        (self.app / "vendor/autoload.php").touch()
        (self.app / ".env").touch()
        self.prior = assets("old")
        r.write_tree(self.app / "public/build", self.prior)
        r.write_tree(self.web / "build", self.prior)
        self.receiver = r.Receiver(self.home, self.app, self.web, (str(self.remote),))
        self.target = self.commit("resources/views/account.blade.php", "new")
        self.new = assets("new")
        r.write_tree(self.home / "build", self.new)
        self.archive = self.home / "release.tar"
        r.pack(self.home / "build", self.archive)

    def commit(self, path, content):
        (self.seed / path).write_text(content)
        git(self.seed, "add", path)
        git(self.seed, "commit", "-m", "change")
        git(self.seed, "push", "origin", "main")
        return git(self.seed, "rev-parse", "HEAD")

    def envelope(self, target=None, archive=None, expiry=None, nonce=None):
        data = self.archive.read_bytes() if archive is None else archive
        now = int(time.time())
        end = now + 300 if expiry is None else expiry
        line = ("CMS_RELEASE_V2 " + r.REPO + " " + (target or self.target) + " " +
                r.digest(data) + " " + str(now) + " " + str(end) + " " +
                (nonce or secrets.token_hex(16)) + "\n").encode()
        signature = subprocess.check_output(["openssl", "dgst", "-sha256", "-sign", str(self.key)], input=line)
        return line + base64.b64encode(signature) + b"\n" + data

    def deploy(self, envelope, target=None, fail=False):
        with patch.object(self.receiver, "smoke"), patch.object(self.receiver, "refresh",
                side_effect=[r.Hold("synthetic PHP failure"), None] if fail else None):
            self.receiver.deploy(target or self.target, io.BytesIO(envelope))

    def assert_baseline(self):
        self.assertEqual(self.receiver.head(), self.old)
        self.assertEqual(self.receiver.mirror(), self.prior)
        self.assertFalse(self.receiver.journal.exists())

    def test_success_replay_and_retained_assets(self):
        env = self.envelope()
        self.deploy(env)
        self.assertEqual(self.receiver.head(), self.target)
        expected = self.prior | self.new
        self.assertEqual(self.receiver.mirror(), expected)
        self.assertFalse(self.receiver.journal.exists())
        with self.assertRaisesRegex(r.Hold, "replay"):
            self.deploy(env)
        self.deploy(self.envelope())

    def test_rollback_restores_source_and_assets(self):
        with self.assertRaisesRegex(r.Hold, "synthetic PHP failure"):
            self.deploy(self.envelope(), fail=True)
        self.assert_baseline()

    def test_unsigned_or_tampered(self):
        env = self.envelope()
        with self.assertRaises(r.Hold):
            self.deploy(env[:-1] + bytes([env[-1] ^ 1]))
        with self.assertRaises(r.Hold):
            self.deploy(env.replace(b"CMS_RELEASE_V2", b"CMS_RELEASE_V3", 1))
        header, signature, archive = env.split(b"\n", 2)
        forged = base64.b64encode(b"invalid-signature")
        with self.assertRaises(r.Hold):
            self.deploy(header + b"\n" + forged + b"\n" + archive)
        self.assert_baseline()

    def test_failed_rollback_keeps_recovery_journal(self):
        with patch.object(self.receiver, "smoke"), patch.object(self.receiver, "refresh",
                side_effect=[r.Hold("synthetic failure"), r.Hold("synthetic rollback failure")]):
            with self.assertRaisesRegex(r.Hold, "rollback failure"):
                self.receiver.deploy(self.target, io.BytesIO(self.envelope()))
        self.assertTrue(self.receiver.journal.exists())
        with self.assertRaisesRegex(r.Hold, "pending recovery"):
            self.deploy(self.envelope())

    def test_hashed_asset_collision(self):
        conflict = self.new.copy()
        conflict["assets/app-old.css"] = b"different contents"
        r.write_tree(self.home / "collision", conflict)
        archive = self.home / "collision.tar"
        r.pack(self.home / "collision", archive)
        with self.assertRaisesRegex(r.Hold, "collision"):
            self.deploy(self.envelope(archive=archive.read_bytes()))
        self.assert_baseline()

    def test_expired(self):
        with self.assertRaisesRegex(r.Hold, "expired"):
            self.deploy(self.envelope(expiry=int(time.time())-1))
        self.assert_baseline()

    def test_scope_and_stale(self):
        blocked = self.commit("composer.json", "{}")
        with self.assertRaisesRegex(r.Hold, "stale"):
            self.deploy(self.envelope())
        with self.assertRaisesRegex(r.Hold, "outside V2 scope"):
            self.deploy(self.envelope(target=blocked), target=blocked)
        self.assert_baseline()

    def test_archive_traversal_and_links(self):
        for name, typ in [("../escape.php", tarfile.REGTYPE), ("assets/x.js", tarfile.SYMTYPE),
                          ("assets/x.php", tarfile.REGTYPE), ("assets/x.php.js", tarfile.REGTYPE)]:
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w") as tf:
                entry = tarfile.TarInfo(name)
                entry.type = typ
                entry.linkname = "/etc/passwd" if typ == tarfile.SYMTYPE else ""
                tf.addfile(entry, io.BytesIO(b""))
            with self.assertRaisesRegex(r.Hold, "unsafe archive"):
                self.deploy(self.envelope(archive=buf.getvalue()))
        self.assert_baseline()

    def test_pending_journal_holds(self):
        self.receiver.state.mkdir(mode=0o700)
        self.receiver.journal.write_text("{}")
        with self.assertRaisesRegex(r.Hold, "pending recovery"):
            self.deploy(self.envelope())
        self.assertEqual(self.receiver.head(), self.old)

    def test_missing_manifest_reference_and_duplicate(self):
        broken = dict(self.new)
        del broken["assets/app-new.js"]
        with self.assertRaisesRegex(r.Hold, "missing"):
            r.manifest(broken)
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tf:
            for _ in range(2):
                entry = tarfile.TarInfo("manifest.json")
                tf.addfile(entry, io.BytesIO(b""))
        with self.assertRaisesRegex(r.Hold, "duplicate"):
            self.deploy(self.envelope(archive=buf.getvalue()))
        self.assert_baseline()


if __name__ == "__main__":
    unittest.main(verbosity=2)
