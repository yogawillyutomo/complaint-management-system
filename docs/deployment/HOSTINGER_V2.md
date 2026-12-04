# Hostinger release V2 — candidate

**Dormant by default:** production job requires repository variable CMS_RELEASE_V2_ENABLED=true.
Do not set it, merge this candidate, install a receiver, or create new credentials until separately authorized.
Keep V1 workflow, forced command, key restrictions, and existing production configuration intact.

## Model
Successful Tests main push -> exact-SHA build (no production credentials) -> own immutable workflow artifact ->
production reviewer -> sign SHA, archive digest, short expiry and random nonce -> restricted receiver.
Manual dispatch on main is available for recovery. PRs can build/test only. The receiver also checks
latest remote main, fast-forward, clean source, and category allowlist. No untrusted PR artifacts are used.
The signing private key must be distinct from the SSH key and stored ONLY in production environment secret
HOSTINGER_RELEASE_SIGNING_KEY; install the corresponding PEM public key in ~/.ssh/cms-release-v2-signing.pub.pem.
The existing SSH host pin and environment protection remain required.

## Scope
Allows regular mode 100644 source files under app/, resources/, routes/, tests/, lang/, docs/,
and the four named V2 support files. Holds migrations, Composer/npm dependency files, configuration,
public wrapper, storage, .env, and all other paths. Vite assets are built on GitHub; no Node on hosting.
The signed tar contains only manifest.json and approved regular asset filenames. Reject traversal, links,
duplicates, missing manifest references, oversize packages and checksum mismatch. Zero-byte JS is valid.
Old hashed assets remain available, subject to a 100 MiB / 1024-file cap; pruning is separate maintenance.

## Installation and gates (not executed)
Verify Python >=3.9, openssl, git, PHP, curl, permissions, filesystem rename semantics, available quota,
route cache status, and exact current V1 baseline on hosting. Stage the reviewed receiver outside the repo.
Preserve V1 gate and add only exact V2 probe/status/release command routing to the fixed standalone receiver.
Do not accept arbitrary arguments or invoke receiver from mutable source. Verify signatures, default-off
switch, no shell/forwarding, signed and unsigned remote tests, and isolated rollback on actual host.
Only then separately approve production key installation and enablement. Main protection and reviewer
settings must be checked; protect workflow modifications. The signing key is an additional authorization
factor, not a proof against a compromised main, reviewer, runner or both stolen secrets. Host remains shared UID.

## Transaction and recovery
Receiver serializes with V1's flock. Stages both source/public build copies outside the checkout and document root on the same respective filesystems.
Records pending.json before changing live paths. Publishes hashed asset union, fast-forwards source, refreshes
route/view cache, validates mirror and checks HTTPS login, denied private paths, and actual referenced asset bytes.
Ordinary failure attempts reset --keep and restoration of both old asset directories and caches.
A hard kill, failed rollback, or filesystem failure may leave pending.json and staged backups. Do not rerun or
delete these files blindly: hold deployments, inspect old/target and stage/live paths in the journal, verify git
and asset state, and use a separate manual recovery checkpoint. Directory renames and source updates are not
a globally atomic transaction; brief partial availability is possible. No production failure injection.
Consumed authorization nonces persist; replay is denied. Re-run creates a fresh signed authorization.
Receipts and retained assets are bounded operational maintenance items, not auto-pruned.
V1 must not run while V2 has unresolved recovery state; keep V2 disabled during manual V1 recovery. Its per-file allowlist will not accept arbitrary V2 releases or reverse a fast-forward. Retaining V1 means retaining the known handler and prior recovery procedure, not guaranteeing V1 can deploy a newer V2 commit.

## Acceptance
PR CI validates synthetic real Git transactions, signatures and archive policy. PHP/HTTP calls in synthetic
fixtures are mocked. Actual Hostinger prerequisites, remote signature enforcement, browser UAT and production
rollout are still pending. Host identity was pinned from previously trusted known_hosts with owner-approved
exception to independent confirmation. Do not infer deployment authorization from green CI.
