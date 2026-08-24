# ADR 0003: Git-only cold device handoff

- Status: Accepted
- Date: 2026-08-24
- Supersedes: the snapshot layer in ADR 0001

## Context

The owner currently uses one computer and intends to retire it when moving to a replacement. Keeping
an encrypted snapshot tool adds credentials, provider setup and recovery procedures that the owner
does not want to operate. The real product requirement is narrower: prove that the private Git
remote contains the old computer's durable Markdown state, then let a replacement continue from it.

## Decision

Use a cold, Git-only handoff:

1. The old active compiler completes maintenance.
2. `memory_sync.py handoff-check` fetches the private remote and fails unless the compiler lease is
   local, the compile job is closed, the worktree is clean, the branch is `main` and local HEAD equals
   `origin/main`.
3. After a `ready: true` receipt, the old computer stops running.
4. The replacement clones the public runtime and private Markdown repository, bootstraps as reader
   and proves recall with a real query.
5. Explicit failover pushes the replacement device id while preserving the previous compiler id.

The runtime does not install or maintain restic. The private Git remote is the only off-device
recovery source for this system.

## Consequences

- There is no active-active compiler mode and no coordination service between two running Macs.
- Replacement is reproducible from two clones; local SQLite indexes are rebuilt from Markdown.
- A local commit or successful script exit is insufficient: handoff requires remote commit equality,
  and the replacement requires query readback before takeover.
- Losing the private Git remote and every local copy at the same time is an accepted unrecoverable
  event. Changing that risk decision requires a new ADR rather than silently adding another backup
  provider.
