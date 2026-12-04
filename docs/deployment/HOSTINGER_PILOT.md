# Hostinger deployment pilot

Status: candidate only. Do not install or enable until reviewed and authorized.

This first pilot deploys only the account navigation patch and its deployment support files.
It deliberately does not synchronize new Vite assets, run Composer, migrations, seeders, or alter
environment configuration, storage, database or other domains. Existing production build files
must remain identical to the published copies. The ordinary Tests workflow still builds Vite.
A full artifact-based release pipeline is a subsequent scope, not a capability of this pilot.

The server-side handler must be installed as a reviewed standalone copy under the existing
forced-command path in ~/.ssh, not executed from a mutable checkout. Preserve the restricted
authorized_keys entry. Verify probe, denial, forwarding denial, status, and rollback rehearsal
before storing any private key in GitHub. An operator must validate the actual SSH host key
through a trusted channel and pin it in HOSTINGER_KNOWN_HOSTS.

Environment production: selected branch main, required reviewer, no administrator bypass.
Secrets: HOSTINGER_DEPLOY_KEY and HOSTINGER_KNOWN_HOSTS. Environment variables:
HOSTINGER_HOST, HOSTINGER_PORT and HOSTINGER_USER. Never log or commit credentials.

Workflow is manually dispatched on main, requires a successful Tests push run for the exact SHA,
then waits for production approval. The server checks remote main, fast-forward ancestry,
clean source, changed-path allowlist, file modes, existing assets and HTTP smoke. It compiles
Blade views after applying the commit. On ordinary deployment errors it attempts git reset --keep
to the recorded previous HEAD and recompiles views. Abrupt server termination or failed rollback
requires operator recovery. Browser login and password-change UAT remain separate.

The forced command limits this key, not the Unix hosting account. A compromised trusted main
or deployment handler is still dangerous, and a stolen key can invoke an eligible deploy without
GitHub's reviewer gate. Protect the key, main branch and workflow. Do not treat shared hosting
as isolation between applications. A dedicated hosting identity is preferable for broader releases.

No deployment or merge is authorized merely because validation passes.
