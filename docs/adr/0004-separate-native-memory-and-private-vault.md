# ADR 0004: Separate Codex-native memory from the private llm-wiki vault

- Status: Accepted
- Date: 2026-08-24

## Context

The first portable design attached the private `codex-memory-vault` remote directly to
`~/.codex/memories/`. Production evidence then showed Codex recreating that directory's Git metadata
with a new `Initialize Codex git baseline` commit, no custom remote and an unrelated history. The
Markdown files remained present, but the private-vault synchronization contract was no longer true.

One directory cannot safely be owned by both the native Codex memory lifecycle and llm-wiki's
single-writer Git protocol.

## Decision

- Keep `~/.codex/memories/` under exclusive Codex-native ownership.
- Clone the private llm-wiki repository to `~/.codex/memory-vault/`.
- Make `memory-vault` the default `MEMORY_DATA_ROOT` for bootstrap, runtime, automation and Skills.
- Fail bootstrap when the requested data root resolves to the native `~/.codex/memories/` path.
- Do not delete, merge, reinitialize or attach a remote to the native directory during migration.

## Consequences

- Codex may update its native memories without breaking the llm-wiki remote or compiler lease.
- The old private Git history can be cloned normally on a replacement computer.
- Existing native memory files remain available to Codex, while AGENTS routes llm-wiki recall to the
  independent Markdown vault.
- The one-time migration needs a fresh clone of the verified private remote plus explicit transfer of
  any newly confirmed capture that was written after the native Git baseline was rebuilt.
