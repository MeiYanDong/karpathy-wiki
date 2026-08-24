# Changelog

## Unreleased

- Move the private vault default to `~/.codex/memory-vault` and refuse the Codex-native
  `~/.codex/memories` path after production evidence showed Codex can rebuild that Git baseline.
- Allow explicit replacement of a stale managed inbox symlink without moving or deleting its old
  target data.
- Adopt a cold replacement workflow: the old compiler must prove clean remote synchronization and
  stop before the new computer explicitly takes over.
- Add a machine-readable `memory_sync.py handoff-check` gate and end-to-end takeover tests.
- Remove the unused restic runtime and deployment path; private Git is the chosen recovery store.
- Include private `extensions/` resources in the durable synchronization allowlist.
- Publish local extension resources before the maintenance entrypoint requires a clean pull.
- Split Chinese queries into confidence surfaces and require substantial multi-part support.
- Reject accidental n-gram, numeric-title, unsupported-attribute and question-scaffolding matches;
  title, identifier and procedural signals can rank candidates but cannot bypass multi-part evidence.
- Apply entity/residual checks corpus-wide and distinguish forbidden secret values from searchable
  credential workflows.

## 3.0.0 - 2026-08-24

- Rename the Codex-only public system from `karpathy-wiki` to `llm-wiki`.
- Separate public runtime code from the private `codex-memory-vault` data repository.
- Make paths portable through `CODEX_HOME`, `MEMORY_DATA_ROOT` and `MEMORY_RUNTIME_ROOT`.
- Enforce one active compiler and add explicit reader/bootstrap/failover flows.
- Restrict raw transitions to captures selected by the current compile job.
- Record source hashes, explicit decisions and target Wiki pages in the durable ledger.
- Add Git sync, secret scanning, restic backup/restore, doctor checks and rollback-safe migration.
- Add Ruff, mypy, pytest, Skill validation and macOS/Linux CI gates.
