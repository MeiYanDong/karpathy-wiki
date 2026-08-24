# ADR 0001: Codex-only portable memory with separated code and private data

- Status: Accepted
- Date: 2026-08-24
- Note: The snapshot portion was superseded by [ADR 0003](0003-git-only-cold-device-handoff.md).

## Context

The previous runtime lived in unversioned files under one Mac, while the public repository still
described a Claude/Anthropic implementation. Captures, Wiki pages and operational receipts had no
complete off-device recovery path. Multiple computers compiling simultaneously would also create
conflicting Wiki edits and ambiguous raw state transitions.

## Decision

Use two repositories:

1. Public `llm-wiki` for Codex Skills, runtime, tests, CI and migration tooling.
2. Private `codex-memory-vault` for captures, Wiki, ledger, checkpoints and compiler lease.

Exactly one device owns `active_compiler_id`. Other devices may pull, query and publish uniquely
named captures. Compiler transfer requires an explicit failover command which updates and pushes
the lease. Git provides synchronization and history; restic supplies a separate encrypted snapshot
layer. The backup storage provider is deliberately not chosen in this ADR.

## Consequences

- A new computer can be rebuilt from two clones plus bootstrap and doctor.
- Private memory never enters the public code repository.
- The automated compiler must pull before work and push only after a complete job.
- A dirty data worktree or compiler mismatch fails closed.
- Data-repo `main` accepts automation commits directly; public code uses pull requests and CI.
- Provider cost and data residency remain a separate material decision.
