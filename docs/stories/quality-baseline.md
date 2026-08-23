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

## S6 - Relevant memory is recalled before history-dependent work

As a Codex user, I can phrase a prior decision in new words and still receive the relevant
Markdown evidence before the agent answers.

Acceptance:

- Retrieval is local-first and never requires a third-party LLM or network call.
- The legacy query CLI remains usable while JSON output exposes title, path, score and evidence.
- Chinese paraphrases, competing project pages and no-result queries have behavioral tests.
- The global managed protocol tells Codex when to query and when to skip memory lookup.

## S7 - Current facts outrank expired or superseded history

As a Codex user, I do not receive an obsolete project state as if it were current.

Acceptance:

- New Markdown memories persist type, scope, stability, status, provenance and refresh metadata.
- Historical Markdown without frontmatter remains readable and is never bulk-rewritten merely for
  conformance.
- Health reports expired, stale, contradictory and broken supersession metadata separately from
  link integrity.
- Retrieval excludes expired or superseded material by default while retaining an explicit
  historical-query mode.

## S8 - Low-value captures fail before publication

As the memory owner, I do not depend on prompt compliance alone to keep build logs and temporary
task state out of long-term memory.

Acceptance:

- Newly published top-level captures pass deterministic Markdown metadata and content validation.
- Missing decision use, source of truth, stability or refresh policy produces an actionable error.
- Legacy processed receipts remain readable and are not retroactively rejected.
- The personal-memory Skill uses the same schema and validation command as the runtime.

## S9 - Memory quality is measured independently of storage reliability

As the memory owner, I can compare retrieval changes against a stable question set before rollout.

Acceptance:

- A local evaluation command reports hit rate, MRR, abstention accuracy and failed cases.
- CI exercises a public synthetic corpus; the private vault may supply a personal evaluation set.
- Production maintenance requires both the tune and holdout splits; a missing private suite fails.
- Full durable publication independently reruns health and both live-Wiki splits before Git staging.
- Pre-existing staged content is rejected so unscanned files cannot ride along with a safe publish.
- Storage/sync tests and retrieval-quality tests are reported separately.
- A passing portability or state-machine test is never presented as proof of recall quality.
