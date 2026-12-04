#!/usr/bin/env python3
"""V2 release packer and standalone, fixed-path Hostinger receiver (Python >=3.9)."""
import base64
import binascii
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
import time

REPO = "yogawillyutomo/complaint-management-system"
ORIGINS = ("https://github.com/" + REPO, "https://github.com/" + REPO + ".git")
MAX_ARCHIVE = 50 * 1024 * 1024
MAX_TREE = 100 * 1024 * 1024
MAX_FILES = 1024
SHA = re.compile(r"[0-9a-f]{40}")
ASSET = re.compile(r"assets/[A-Za-z0-9_-][A-Za-z0-9_-]{0,180}\.(?:css|js|mjs|png|jpe?g|webp|avif|gif|ico|svg|woff2?|ttf|otf|eot)", re.I)
SOURCE = re.compile(r"(?:app|resources|routes|tests|lang|docs)/[A-Za-z0-9_.@/-]+")
SUPPORT = {".github/workflows/deploy-hostinger-v2.yml", "scripts/hostinger-release-v2.py",
           "scripts/test-hostinger-release-v2.py", "docs/deployment/HOSTINGER_V2.md"}


class Hold(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Hold(reason)


def regular(p):
    return p.is_file() and not p.is_symlink()


def directory(p):
    return p.is_dir() and not p.is_symlink() and p.resolve() == p


def digest(data):
    return hashlib.sha256(data).hexdigest()


def filemap(root):
    require(directory(root), "unsafe or missing build directory")
    result = {}
    total = 0
    for p in sorted(root.rglob("*")):
        name = p.relative_to(root).as_posix()
        if name == "assets" and directory(p):
            continue
        require(regular(p) and (name == "manifest.json" or ASSET.fullmatch(name)),
                "unexpected asset path or type")
        size = p.stat().st_size
        total += size
        require(total <= MAX_TREE and len(result) < MAX_FILES, "build tree exceeds limits")
        result[name] = p.read_bytes()
    manifest(result)
    return result


def manifest(files):
    require("manifest.json" in files, "manifest missing")
    try:
        m = json.loads(files["manifest.json"])
    except (ValueError, UnicodeError) as e:
        raise Hold("invalid manifest JSON") from e
    require(isinstance(m, dict) and bool(m), "empty or invalid manifest")
    require(all(k in m for k in ("resources/css/app.css", "resources/js/app.js")), "entry points missing")
    refs = set()
    for entry in m.values():
        require(isinstance(entry, dict), "invalid manifest entry")
        for key in ("css", "assets"):
            values = entry.get(key, [])
            require(isinstance(values, list) and all(isinstance(x, str) for x in values), "invalid asset references")
            refs.update(values)
        f = entry.get("file")
        require(isinstance(f, str), "manifest file missing")
        refs.add(f)
        for key in ("imports", "dynamicImports"):
            values = entry.get(key, [])
            require(isinstance(values, list) and all(isinstance(x, str) and x in m for x in values),
                    "invalid manifest import")
    require(all(ASSET.fullmatch(x) and x in files for x in refs), "manifest references missing or unsafe asset")
    return refs


def pack(root, out):
    files = filemap(root.resolve())
    with tarfile.open(out, "w", format=tarfile.USTAR_FORMAT) as tf:
        for name, data in sorted(files.items()):
            member = tarfile.TarInfo(name)
            member.size = len(data)
            member.mode = 0o644
            tf.addfile(member, io.BytesIO(data))
    require(out.stat().st_size <= MAX_ARCHIVE, "archive exceeds limit")
    unpack(out)


def unpack(path):
    require(regular(path) and path.stat().st_size <= MAX_ARCHIVE, "invalid archive size or type")
    files = {}
    total = 0
    with tarfile.open(path, "r:") as tf:
        for member in tf:
            name = member.name
            require(member.type in (tarfile.REGTYPE, tarfile.AREGTYPE) and
                    (name == "manifest.json" or ASSET.fullmatch(name)), "unsafe archive member")
            require(name not in files and len(files) < MAX_FILES, "duplicate or too many archive members")
            total += member.size
            require(0 <= member.size <= MAX_ARCHIVE and total <= MAX_ARCHIVE, "archive member exceeds limit")
            data = tf.extractfile(member).read()
            require(len(data) == member.size, "truncated archive member")
            files[name] = data
    manifest(files)
    return files


def run(args, cwd=None, timeout=120, data=None):
    p = subprocess.run(args, cwd=cwd, input=data, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=timeout, check=False)
    require(p.returncode == 0, "command failed: " + str(args[0]) + " " + str(args[1]))
    return p.stdout


def write_tree(root, files):
    root.mkdir(mode=0o755)
    root.chmod(0o755)
    (root / "assets").mkdir(mode=0o755)
    (root / "assets").chmod(0o755)
    for name, data in files.items():
        path = root / name
        path.write_bytes(data)
        path.chmod(0o644)


def atomic_json(path, obj):
    tmp = path.with_suffix(".tmp")
    with tmp.open("x", encoding="utf-8") as f:
        json.dump(obj, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    sync_dir(path.parent)


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Receiver:
    def __init__(self, home, app=None, web=None, origins=ORIGINS):
        self.home = home
        self.app = app or home / "apps/cms-telkom"
        self.web = web or home / "domains/cms-telkom.com/public_html"
        self.origins = origins
        self.ssh = home / ".ssh"
        self.state = self.ssh / "cms-release-v2-state"
        self.pub = self.ssh / "cms-release-v2-signing.pub.pem"
        self.journal = self.state / "pending.json"

    def git(self, *args):
        return run(["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", *args], self.app)

    def head(self):
        return self.git("rev-parse", "HEAD").decode().strip()

    def preflight(self):
        require(directory(self.app) and directory(self.web) and directory(self.app / "public"),
                "unexpected physical production paths")
        require(directory(self.app / ".git"), "repository missing")
        require(self.git("symbolic-ref", "--short", "HEAD").strip() == b"main", "not main")
        require(self.git("remote", "get-url", "origin").decode().strip() in self.origins, "unexpected origin")
        require(not self.git("status", "--porcelain", "--untracked-files=all"), "dirty source")
        require(regular(self.app / ".env") and regular(self.app / "vendor/autoload.php"), "runtime missing")
        return self.head()

    def mirror(self):
        a, b = filemap(self.app / "public/build"), filemap(self.web / "build")
        require(a == b, "source and public assets differ")
        return a

    def check_scope(self, old, target):
        raw = self.git("diff", "--name-status", "-z", "--no-renames", old, target)
        fields = raw.split(b"\0")[:-1]
        require(len(fields) % 2 == 0, "invalid git diff")
        for i in range(0, len(fields), 2):
            status, path = (x.decode("ascii") for x in fields[i:i+2])
            require(status in ("A", "M", "D") and
                    (SOURCE.fullmatch(path) or path in SUPPORT) and
                    all(x not in ("", ".", "..") and not x.startswith(".") for x in path.split("/")[1:]),
                    "changes outside V2 scope")
            for ref in ([old] if status == "D" else [target] if status == "A" else [old, target]):
                entry = self.git("ls-tree", ref, "--", path)
                require(entry.startswith(b"100644 blob "), "unexpected git file mode")

    def refresh(self, route_cached):
        run(["php", "artisan", "route:clear"], self.app)
        run(["php", "artisan", "view:cache"], self.app)
        if route_cached:
            run(["php", "artisan", "route:cache"], self.app)

    def smoke(self, files):
        url = "https://cms-telkom.com"
        for path in ("/login", "/.env", "/.git/config", "/composer.json",
                     "/vendor/autoload.php", "/storage/logs/laravel.log"):
            code = run(["curl", "-sS", "--max-time", "20", "-o", "/dev/null",
                        "-w", "%{http_code}", url + path], timeout=25)
            require(code in ((b"200",) if path == "/login" else (b"403", b"404")), "HTTP smoke failed: " + path)
        for name in sorted(manifest(files)):
            data = run(["curl", "-fsS", "--max-time", "20", "--max-filesize", str(MAX_ARCHIVE),
                        url + "/build/" + name], timeout=25)
            require(digest(data) == digest(files[name]), "HTTP asset checksum mismatch: " + name)

    def authorize(self, target, stream, work):
        line = stream.readline(1024)
        sigline = stream.readline(2048)
        require(line.endswith(b"\n") and sigline.endswith(b"\n"), "invalid release framing")
        parts = line.decode("ascii").rstrip("\n").split(" ")
        require(len(parts) == 7 and parts[:3] == ["CMS_RELEASE_V2", REPO, target], "release identity mismatch")
        checksum, issued, expires, nonce = parts[3:]
        require(re.fullmatch(r"[a-f0-9]{64}", checksum) and re.fullmatch(r"[0-9]{10}", issued) and
                re.fullmatch(r"[0-9]{10}", expires) and re.fullmatch(r"[a-f0-9]{32}", nonce), "invalid authorization fields")
        now = int(time.time())
        require(int(issued) - 60 <= now <= int(expires) and 0 < int(expires)-int(issued) <= 600,
                "expired or invalid release authorization")
        require(regular(self.pub), "signing public key unavailable")
        try:
            sig = base64.b64decode(sigline.strip(), validate=True)
        except binascii.Error as e:
            raise Hold("invalid signature encoding") from e
        require(0 < len(sig) <= 1024, "invalid signature length")
        sigfile = work / "signature"
        sigfile.write_bytes(sig)
        run(["openssl", "dgst", "-sha256", "-verify", str(self.pub),
             "-signature", str(sigfile)], data=line, timeout=15)
        archive = work / "release.tar"
        h = hashlib.sha256()
        total = 0
        with archive.open("xb") as f:
            while True:
                data = stream.read(65536)
                if not data:
                    break
                total += len(data)
                require(total <= MAX_ARCHIVE, "release archive too large")
                h.update(data)
                f.write(data)
        require(h.hexdigest() == checksum and int(time.time()) <= int(expires), "archive digest or authorization expired")
        return nonce, unpack(archive)

    def deploy(self, target, stream):
        require(directory(self.ssh), "unsafe SSH directory")
        self.state.mkdir(mode=0o700, exist_ok=True)
        require(directory(self.state) and stat.S_IMODE(self.state.stat().st_mode) == 0o700, "unsafe release state")
        lockpath = self.ssh / "cms-telkom-deploy.lock"
        fd = os.open(lockpath, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as e:
                raise Hold("another deployment holds the lock") from e
            require(not self.journal.exists() and not self.journal.is_symlink() and
                    not self.journal.with_suffix(".tmp").exists(), "pending recovery journal; operator intervention required")
            old = self.preflight()
            with tempfile.TemporaryDirectory(prefix="incoming-", dir=self.state) as work:
                nonce, new = self.authorize(target, stream, Path(work))
                self.git("fetch", "--no-tags", "origin", "refs/heads/main:refs/remotes/origin/main")
                require(self.git("rev-parse", "refs/remotes/origin/main").decode().strip() == target, "stale or non-main target")
                self.git("merge-base", "--is-ancestor", old, target)
                self.check_scope(old, target)
                prior = self.mirror()
                self.smoke(prior)
                # Keep old hashed assets for browser sessions; refuse collisions and bound growth.
                combined = dict(prior)
                for name, data in new.items():
                    require(name == "manifest.json" or name not in prior or prior[name] == data,
                            "hashed asset collision")
                    combined[name] = data
                require(sum(map(len, combined.values())) <= MAX_TREE and len(combined) <= MAX_FILES,
                        "retained assets exceed limit; manual maintenance required")
                receipt = self.state / ("used-" + nonce)
                try:
                    with receipt.open("x") as f:
                        f.write(target + "\n")
                        f.flush()
                        os.fsync(f.fileno())
                    sync_dir(self.state)
                except FileExistsError as e:
                    raise Hold("release authorization replay") from e
                require(self.preflight() == old, "source changed during preflight")
                if old == target:
                    require(all(prior.get(k) == v for k, v in new.items()), "current SHA asset mismatch")
                    print("CMS_RELEASE_V2_ALREADY_CURRENT HEAD=" + old, flush=True)
                    return
                route_cached = any((self.app / "bootstrap/cache").glob("routes*.php"))
                live = [self.app / "public/build", self.web / "build"]
                parents = [self.app.parent, self.web.parent]
                require(all(directory(p) and p.stat().st_dev == d.parent.stat().st_dev
                            for p, d in zip(parents, live)), "staging filesystem mismatch")
                stages = []
                try:
                    for parent in parents:
                        stages.append(Path(tempfile.mkdtemp(prefix=".cms-v2-", dir=parent)))
                    for s in stages:
                        write_tree(s / "new", combined)
                        require(filemap(s / "new") == combined, "staged asset mismatch")
                    atomic_json(self.journal, {"old": old, "target": target,
                                "live": [str(p) for p in live], "stages": [str(s) for s in stages],
                                "route_cached": route_cached})
                except BaseException:
                    # If journal exists, preserve the stages for manual inspection.
                    if not self.journal.exists():
                        for s in stages:
                            shutil.rmtree(s)
                    raise
                try:
                    for p, s in zip(live, stages):
                        p.rename(s / "old")
                        (s / "new").rename(p)
                        sync_dir(p.parent)
                        sync_dir(s)
                    self.git("merge", "--ff-only", "--no-edit", target)
                    self.refresh(route_cached)
                    require(self.preflight() == target and self.mirror() == combined, "post-deploy verification failed")
                    self.smoke(combined)
                except BaseException:
                    try:
                        self.git("reset", "--keep", old)
                        for p, s in zip(live, stages):
                            if (s / "old").exists():
                                if p.exists():
                                    p.rename(s / "failed-new")
                                (s / "old").rename(p)
                                sync_dir(p.parent)
                                sync_dir(s)
                        self.refresh(route_cached)
                        require(self.preflight() == old and self.mirror() == prior, "rollback integrity failed")
                        self.smoke(prior)
                        self.journal.unlink()
                        sync_dir(self.state)
                        for s in stages:
                            shutil.rmtree(s)
                        print("CMS_RELEASE_V2_ROLLBACK_OK HEAD=" + old, file=sys.stderr, flush=True)
                    except BaseException:
                        print("CMS_RELEASE_V2_RECOVERY_REQUIRED", file=sys.stderr, flush=True)
                        raise
                    raise
                # Commit the transaction before removing private rollback staging.
                self.journal.unlink()
                sync_dir(self.state)
                for s in stages:
                    shutil.rmtree(s)
                print("CMS_RELEASE_V2_OK HEAD=" + target, flush=True)


def serve():
    command = os.environ.get("SSH_ORIGINAL_COMMAND", "")
    receiver = Receiver(Path.home())
    if command == "cms-release-v2-probe":
        print("CMS_RELEASE_V2_PROBE_OK")
        return
    if command == "cms-release-v2-status":
        old = receiver.preflight()
        receiver.mirror()
        require(not receiver.journal.exists(), "pending recovery journal")
        print("CMS_RELEASE_V2_STATUS_OK HEAD=" + old)
        return
    match = re.fullmatch(r"cms-release-v2 ([a-f0-9]{40})", command)
    require(match, "command denied")
    receiver.deploy(match.group(1), sys.stdin.buffer)


def interrupted(signum, frame):
    raise Hold("deployment interrupted")


if __name__ == "__main__":
    os.umask(0o077)
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, interrupted)
    try:
        if len(sys.argv) == 4 and sys.argv[1] == "pack":
            pack(Path(sys.argv[2]), Path(sys.argv[3]))
        elif sys.argv[1:] == ["serve"]:
            serve()
        else:
            raise Hold("invalid invocation")
    except Exception as e:
        print("CMS_RELEASE_V2_HOLD: " + str(e), file=sys.stderr)
        sys.exit(1)
