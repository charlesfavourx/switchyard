# Decision engine design

## Pure engine, mutable store

`Engine` owns a deep copy of validated configuration and has no I/O. `Store` owns configuration loading, snapshot publication, and aggregate counters. Each evaluation retains one engine reference so a concurrent reload cannot mix revisions within a decision.

## Deterministic sampling

The cohort is derived from SHA-256 rather than Python's process-randomized hash. Sampling uses 10,000 buckets; modulo bias from the 64-bit digest prefix is negligible for this demonstration. Thresholds are independent per rule. There is no experiment allocation or mutual-exclusion group model.

## Evaluation order

Disabled flags choose the default without evaluating rules. Otherwise prerequisites are evaluated first, with a per-request memo to avoid repeat work. If they match, rules are checked in declaration order. A condition match outside its rollout cohort falls through to subsequent rules rather than terminating the decision.

## Revision identity

A truncated SHA-256 digest of sorted configuration JSON identifies the snapshot in traces and metrics. It is useful operational metadata, not a cryptographic signature or an approval record. Whitespace changes do not change a revision; rule order changes do.

## Privacy and trust

Subjects are necessary to compute sticky cohorts but are not emitted in aggregate metrics. Traces include bucket and rule outcomes, not attribute values. The trusted caller supplies attributes. Neither this engine nor a client-visible flag decision can establish permission to access data.

## Next work

A versioned configuration schema, bounded telemetry retention, configuration signatures, multivariate weighted allocations, and a production HTTP adapter are future work.
