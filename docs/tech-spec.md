# Codex Memory 2.0 portability tech spec

## Scope

Make the current personal memory mechanism reproducible on another computer without keeping a
Claude compatibility branch or placing private memories in a public repository.

## Filesystem ownership

`~/.codex/memories/` belongs to Codex's native memory subsystem and may have its Git baseline rebuilt
by Codex. The llm-wiki private repository therefore lives at `~/.codex/memory-vault/`. Bootstrap
refuses the native path instead of attaching a custom remote to a directory with another owner.

## Components and ownership

| Component | Location | Durable | Owner |
|---|---|---:|---|
| Runtime and Skills | public `llm-wiki` | yes | pull request + CI |
| Captures, Wiki and extensions | `~/.codex/memory-vault` private repo | yes | user / active compiler |
| Compiler lease and ledger | private data repo | yes | active compiler |
| Job state and logs | local runtime | no | current machine |
| Search index and ranking cache | local runtime | no | each reader/compiler device |
| Codex auth | keychain or local Codex auth store | no | Codex; never copied by this system |

## State machine

```text
captures/*.md
  ├─ skip/create/merge → captures/processed/*.md + ledger action
  ├─ transient failure → captures/retry/*.md + failure state
  └─ terminal failure  → captures/failed/*.md + failure state
```

Only an unhandled file named in the active job can transition. `create/merge` is accepted only after
the named Wiki page exists. Moving a capture and recording the action are both part of the business
outcome verified by tests.

## Synchronization protocol

1. Capture writers publish the exact newly created top-level file. Explicit-path publication is
   otherwise limited to `extensions/`; compiler-owned Wiki, processed, ledger and checkpoint state
   can only use the fully gated all-durable path.
2. The active compiler secret-scans and publishes local `extensions/` changes, then requires a
   clean data repo and performs a fast-forward-only pull.
3. It prepares one bounded job, edits Wiki pages, records every capture transition and reaches
   `complete`.
4. It runs health/doctor and both private retrieval splits. Full durable publication repeats health
   and live-Wiki evaluation before staging, then stages the allowlist (including `extensions/`),
   scans secrets, commits, rebases and pushes. Pre-existing staged content is rejected.
5. A push failure leaves local state visibly dirty and is reported as unsynced.

The data repository intentionally permits direct automation commits to `main`; a PR-only policy
would make the daily compiler depend on manual merging. Public code remains PR-gated.

## Cold handoff and recovery

Device replacement is cold, not active-active. Before retirement, the old active compiler completes
maintenance and runs `memory_sync.py handoff-check`. That command fetches the private remote and only
returns ready when the local device still owns the compiler lease, no compile job is open, the data
worktree is clean and local HEAD equals `origin/main`. The old computer is then stopped.

The new computer clones both repositories and bootstraps as reader. A real query readback proves that
the cloned Markdown is usable before `failover.py` records the previous compiler id, reason and time
in `compiler.json` and pushes the new lease. The old computer is not contacted during takeover.

The private Git remote is the accepted sole recovery store. Loss of that remote and all local copies
is an explicitly accepted out-of-scope disaster; the runtime does not install or advertise a second
backup system.

## Secrets and privacy

- `auth.json`, `.env` and private keys are blocked from publication.
- GitHub private status controls access but does not replace secret hygiene.
- The scanner reports only location and rule, never the matched value.

## Release and runtime verification

`bootstrap.py` copies versioned runtime files and writes SHA-256 values to `deployment.json`.
`doctor.py` verifies paths, data schema, compatibility link, role/lease, Git state, remote and deployed
hashes. This is the project's actual deployment check; there is no unrelated cloud deployment.

## Recall and quality model

Markdown Wiki pages are canonical. The query runtime may maintain a local SQLite index under the
runtime root, but the database is derived and must be rebuildable from Markdown alone. Readers build
their own index and never require the compiler lease.

New captures use validated frontmatter for memory type, scope, status, stability, provenance,
validity and refresh policy. Legacy pages remain readable without a bulk rewrite. Current recall
excludes expired and superseded material unless the caller explicitly asks for history.
When a structured capture creates or touches a page, that target must also become structured; this
progressively migrates edited pages without rewriting untouched legacy history.
Structured active pages place present guidance under `## 当前有效结论` and retain superseded
material under `## 历史记录`; this is a section-level safeguard, not a claim that every legacy
sentence has fact-level temporal metadata.

The managed Codex protocol triggers recall for history-dependent requests and skips it for
self-contained work. Recall results are routing evidence: drift-prone facts still require a fresh
read of the named source of truth.

Chinese confidence is computed from clause-sized query surfaces, not from one overlap-connected
n-gram chain. Interrogative and ordinal scaffolding does not independently establish confidence;
a multi-part question needs substantial support for at least two surfaces unless its complete
normalized text occurs in the page. A title or identifier may rank an already-qualified page but
cannot supply an unsupported attribute. Numeric-only, two-character or accidental title overlap is
not a strong title anchor; single-surface direct navigation may use a precise non-numeric title, and
all other returned evidence must contain at least two independent lexical clusters. These rules are
generic and must not contain page names or evaluation-query exceptions.

First-person record lookups that ask for several independent fields, such as an order, amount and
date, require evidence for at least half of their query surfaces. This semantic-class gate prevents
unrelated commercial pages from fabricating a personal record while still allowing an exact or
well-supported record page to be retrieved.

Entity/attribute questions use the full Wiki title set to identify the strongest entity anchor once,
then apply its residual attribute check to every candidate. A candidate whose title or tags contain
the entity must separately support the residual; a body-only alias must support entity and residual
in one evidence chunk. A punctuated project identifier may route across chunks only when the exact
identifier occurs in the document and the residual still has evidence.

Long Chinese surfaces require support near both their beginning and end, so an entity prefix cannot
hide an unsupported trailing attribute. A non-empty title residual that contains no verifiable
surface abstains, except for a direct definition question. Requests for actual secret values always
abstain because secrets are excluded from this memory system; procedural questions about rotating,
protecting or deploying credentials remain searchable. The secret gate is default-deny and resolves
the requested object relative to the credential: an explicit current/recorded value stays blocked
even when it appears inside a rotation or deployment sentence.

Retrieval quality is measured with a question set independent of storage tests. The minimum report
contains hit rate, reciprocal rank, abstention accuracy and per-case failures. The private suite has
a tune split and a holdout split; both are required after compilation so an absent suite cannot be
reported as a passing quality gate. Production evaluation rejects embedded fixture pages and therefore
measures the private Markdown Wiki itself. Optional local semantic models are accepted only when they improve
the Chinese evaluation without making network access or external provider credentials a runtime
requirement.
