# Story cards and acceptance criteria

## S1 - Safe capture state transitions

As the active compiler, I can only process a capture selected by the current job.

Acceptance:

- An arbitrary file outside `captures/` remains untouched and the command fails.
- An unselected capture remains untouched and the command fails.
- `create/merge` requires an existing Wiki target; `skip` rejects targets.
- Successful transitions record SHA-256, decision, summary and targets.

## S2 - Portable cold replacement

As the owner, I can stop the old computer and restore the system on a replacement without a
username-specific path.

Acceptance:

- Bootstrap succeeds in an isolated temporary Codex home.
- Runtime deployment hashes match their versioned sources.
- `inbox` resolves to private `captures/` and existing data is preserved in a timestamped backup.
- The default vault is `~/.codex/memory-vault`; bootstrap refuses the Codex-native
  `~/.codex/memories` directory and leaves it untouched.
- Reader mode cannot compile.
- The replacement can query cloned Markdown before taking the compiler lease.

## S3 - Single-writer synchronization

As the owner, I avoid simultaneous Wiki compilers.

Acceptance:

- Compiler commands fail when local and active device ids differ.
- Pull is fast-forward-only and refuses dirty data.
- Publish stages only allowlisted durable paths and scans for high-confidence secrets.
- Failover requires the literal `TAKEOVER` confirmation and a reason.
- Cold takeover records and pushes both the previous and replacement compiler ids.

## S4 - Verifiable Git-only handoff

As the owner, I can prove the private Git remote contains everything needed before retiring the old
computer.

Acceptance:

- Handoff fails unless the current device is the active compiler.
- Handoff fails for an open compile job, dirty worktree, wrong branch or local/remote HEAD mismatch.
- A successful handoff returns machine-readable local and remote commit ids plus `ready: true`.
- Bootstrap removes the retired backup helper so unused recovery paths do not survive deployment.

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

## S10 - Chinese paraphrases require coherent evidence

As the memory owner, I do not receive a confident answer merely because an unrelated long page or
title shares a number, common word or accidental Chinese n-gram with my question.

Acceptance:

- A cold-replacement, restore and single-writer paraphrase ranks the page containing those facts above a
  generic memory-rules page.
- Future events and unknown personal facts abstain when only numbers, question scaffolding or weak
  title overlap match.
- An exact project or page name cannot supply an unsupported attribute such as a password or contact.
- Filtering the title page is insufficient: body-only mentions in unrelated corpus pages must not
  bypass the same entity/residual evidence check.
- Secret-value questions abstain, while password-protection and credential-management workflow
  questions remain searchable.
- A workflow phrase cannot hide a request for the current or recorded credential value.
- First-person multi-field record questions require evidence for at least half of their independent
  query surfaces.
- Multi-part confidence is derived from substantial query-surface coverage and coherent evidence,
  without page-specific aliases, query blacklists or evaluation-ID exceptions.
- Public regression tests, the private tune split and a newly sealed holdout split all pass before
  deployment.
