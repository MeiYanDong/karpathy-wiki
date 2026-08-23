# ADR 0002: Markdown source of truth with rebuildable local recall

- Status: Accepted
- Date: 2026-08-24

## Context

The portable two-repository design reliably preserves captures and Wiki pages, but persistence is
not the same product outcome as useful memory. The existing query path uses lexical occurrence
counts, global instructions trigger automatic writes but not automatic reads, and historical facts
have no consistent validity or supersession model.

The user selected Markdown as the permanent representation and asked for the remaining memory
workflow to be improved without replacing Markdown with an opaque database.

## Decision

Markdown in the private data repository remains the only durable source of truth. Any search
database, vector data, cache or ranking trace is derived local state under the runtime directory and
must be safe to delete and rebuild.

The active design has four cooperating layers:

1. **Admission:** new captures use structured Markdown frontmatter and pass deterministic validation
   before their explicit-path Git publication.
2. **Consolidation:** Codex still performs source-aware create/merge/skip decisions, while temporal
   metadata records active, expired and superseded material instead of flattening history. Updated
   pages separate `## 当前有效结论` from `## 历史记录`; recall boosts the former and de-emphasizes
   the latter unless history is requested.
3. **Recall:** a local index combines mixed Chinese/Latin tokenization, field weights, IDF, evidence
   coherence, status and freshness. Chinese confidence uses clause-sized surface coverage so an
   accidental boundary n-gram, a numeric title hit or question scaffolding cannot stand in for the
   subject being asked about. Multi-part questions require multiple supported surfaces or a complete
   exact-phrase match; titles, identifiers and procedural wording may rank qualified candidates but
   cannot supply a missing attribute. Title-derived entity/residual checks apply to all candidates,
   closing the bypass where an unrelated page mentions the entity in its body. Secret-value requests
   abstain by construction, while credential workflow questions remain searchable. An optional local
   semantic signal may be enabled only when a measured Chinese evaluation improves.
4. **Evaluation:** retrieval quality is tested separately from state transitions, synchronization and
   recovery.

The managed `AGENTS.md` block invokes recall only for requests that depend on prior preferences,
decisions, projects, workflows or historical context. Self-contained requests avoid unnecessary
lookup. Retrieved memory routes Codex to the current source of truth and never replaces live code,
runtime or external evidence.

## Consequences

- Existing Markdown remains readable and Git-diffable; no bulk migration is required.
- A missing or corrupt derived index cannot destroy memory and falls back to rebuilding from files.
- Readers on multiple computers may build independent indexes without violating the single-writer
  Wiki lease.
- New metadata is strict at the capture boundary and progressive for legacy Wiki pages.
- Page and section metadata reduce temporal errors but do not make every sentence an independently
  versioned fact. Legacy long pages can still contain mixed-age statements; drift-prone answers must
  re-check their current source of truth, and fact-level temporal records remain a later migration
  only if evaluation shows section-level separation is insufficient.
- Local semantic models add download, disk and inference cost, so they remain evaluation-gated rather
  than a mandatory portability dependency.
- A framework or sidecar can be compared later, but it must consume Markdown read-only and outperform
  the same private evaluation set before production adoption.

## Deferred decision

The portable core currently supports Python 3.9 and has no runtime dependencies. Current FastEmbed
releases require a newer Python runtime, so this change does not silently add or pin an obsolete
embedding stack. A separate runtime-version ADR and measured Chinese benchmark are required before a
local semantic sidecar becomes part of the default installation.
