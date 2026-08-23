# Story cards and acceptance criteria

## S1 - Safe capture state transitions

As the active compiler, I can only process a capture selected by the current job.

Acceptance:

- An arbitrary file outside `captures/` remains untouched and the command fails.
- An unselected capture remains untouched and the command fails.
- `create/merge` requires an existing Wiki target; `skip` rejects targets.
- Successful transitions record SHA-256, decision, summary and targets.

## S2 - Portable new-computer bootstrap

As the owner, I can restore the system without a username-specific path.

Acceptance:

- Bootstrap succeeds in an isolated temporary Codex home.
- Runtime deployment hashes match their versioned sources.
- `inbox` resolves to private `captures/` and existing data is preserved in a timestamped backup.
- Reader mode cannot compile.

## S3 - Single-writer synchronization

As the owner, I avoid simultaneous Wiki compilers.

Acceptance:

- Compiler commands fail when local and active device ids differ.
- Pull is fast-forward-only and refuses dirty data.
- Publish stages only allowlisted durable paths and scans for high-confidence secrets.
- Failover requires the literal `TAKEOVER` confirmation and a reason.

## S4 - Recoverable encrypted backup

As the owner, I can restore memory after Git loss or corruption.

Acceptance:

- Backup requires restic, an explicit repository and a `0600` password file.
- Restore refuses home, Codex home, active data root and non-empty targets.
- Documentation never claims backup is live without a snapshot and `restic check` receipt.

## S5 - Merge gate matches release

As a maintainer, I can prove a change is safe before local deployment.

Acceptance:

- Ruff format/lint, mypy, pytest, zsh syntax, Skill validation and secret scan run via `make check`.
- GitHub Actions runs the same gate on macOS and Linux/Python 3.9.
- Tests exercise bootstrap and the runtime's business outcomes, not just exit codes.
