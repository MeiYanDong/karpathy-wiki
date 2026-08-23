# Codex Memory 2.0 portability tech spec

## Scope

Make the current personal memory mechanism reproducible on another computer without keeping a
Claude compatibility branch or placing private memories in a public repository.

## Components and ownership

| Component | Location | Durable | Owner |
|---|---|---:|---|
| Runtime and Skills | public `llm-wiki` | yes | pull request + CI |
| Captures, Wiki and extensions | private `codex-memory-vault` | yes | user / active compiler |
| Compiler lease and ledger | private data repo | yes | active compiler |
| Job state and logs | local runtime | no | current machine |
| Encrypted snapshots | restic backend | yes | user-selected provider |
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

1. Capture writers publish the exact newly created file.
2. The active compiler secret-scans and publishes local `extensions/` changes, then requires a
   clean data repo and performs a fast-forward-only pull.
3. It prepares one bounded job, edits Wiki pages, records every capture transition and reaches
   `complete`.
4. It runs health/doctor, stages the durable allowlist (including `extensions/`), scans secrets,
   commits, rebases and pushes.
5. A push failure leaves local state visibly dirty and is reported as unsynced.

The data repository intentionally permits direct automation commits to `main`; a PR-only policy
would make the daily compiler depend on manual merging. Public code remains PR-gated.

## Failover and recovery

Normal new computers bootstrap as reader. Failover first requires a clean, up-to-date data clone,
then records the previous compiler id, reason and time in `compiler.json` and pushes that commit.
An open local job blocks takeover unless explicitly abandoned; the job file is renamed, not deleted.

Restic restore always targets a new empty directory. Verify repository contents, run doctor using the
restored data root, compare checkpoints/hashes, and only then choose a controlled cutover. Git alone
does not protect against credential loss or deliberate history deletion, so restic is a separate
layer.

## Secrets and privacy

- `auth.json`, `.env`, private keys and restic password files are blocked from publication.
- GitHub private status controls access but does not replace secret hygiene.
- The scanner reports only location and rule, never the matched value.
- Backup provider configuration stays outside both repositories.

## Release and runtime verification

`bootstrap.py` copies versioned runtime files and writes SHA-256 values to `deployment.json`.
`doctor.py` verifies paths, data schema, compatibility link, role/lease, Git state, remote and deployed
hashes. This is the project's actual deployment check; there is no unrelated cloud deployment.
