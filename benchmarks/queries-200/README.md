# queries-200 — M4 precedent search benchmark

**Gate (PRD §5, M4 "ready when")**: expert **top-5 relevance ≥ 80%** on the 200-query benchmark,
and **p95 query latency < 150 ms at 100k vectors**.

## Files

| File | Content |
|---|---|
| `schema.json` | JSON Schema for one line of `queries.jsonl` |
| `queries.jsonl` | **20 seed queries** now (200 at Gate 1): text, optional feel targets and filters, and the sample keys experts judge relevant |
| `judgements.csv` | *(to add)* per-result expert labels: `query_id,sample_key,rank,relevant_0_1,rater_id` |

## Metric

- **Top-5 relevance** = precision@5: the share of the top-5 results the expert panel judges
  relevant, averaged over all queries. Gate: ≥ 0.80. Also report hit@5 (at least one relevant
  result in the top 5) for diagnosis.
- `relevant_keys` in the seed file are curator judgements against the 31-sample seed library
  (`services/knowledge/seed/library.json`) and must be re-judged by the expert panel once the
  library holds real, analysed samples.
- **Latency**: measured against `PgVectorStore` loaded with 100k vectors (synthetic padding allowed
  for load testing), warm cache, 200 queries × 10 repetitions; report p50/p95/p99.

Seed vectors are synthetic (`vectors_provenance = synthetic-seed`), so relevance numbers on the
seed library only validate the harness, not retrieval quality.
