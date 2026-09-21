# pingala-methods

A small, queryable catalogue of how cities are built up computationally: street networks, blocks,
plots, use and density, massing, open space, evaluation and optimisation. Each record is one use
of a method (about 250 tokens), written in our own words, with the kernel function it plugs into
and a citation.

- `data/methods.jsonl`: one record per line (schema: `src/pingala_methods/record.schema.json`).
- `data/sources.json`: citations. `cept:*` = a CEPT University student project (studio, term,
  title, student, URL). `general:*` = general computational-urbanism knowledge, not from CEPT.
- Research notes and the recommended pipeline: `docs/research/cept-computational-urbanism.md`.

No student text or pseudocode is copied. Records paraphrase the method and keep only numbers
(ranges, radii, spacings).

## Query

```python
from pingala_methods import query

r = query(stage="network", context="organic, waterfront, 12 ha, existing stubs", k=5,
          budget_tokens=400)
r.text      # compact cards, one line each, within the budget
r.ids       # ranked record ids
r = query(stage="plots", context={"tags": ["organic"], "site_ha": 12}, full=True)
r.records   # full records with citations expanded (only when full=True)
```

The context can be free text or a dict (`tags`, `site_ha`, `density`, `fsi`, `text`). Text is read
for tags (organic, grid, waterfront, flood, slope, existing_stubs, heritage, transit, walkable,
greenfield, brownfield, climate, density), site area (`12 ha`, `0.5 km2`, `30 acres`) and
density (`FSI 3`, `900 pph`). Ranking: matching tags, then site-area fit, then light BM25 on the
record text, then the record's `fit` for Pingala. Ties break on id, so results are
deterministic. There are no network or ML dependencies.

```
uv run pingala methods query --stage network --context "organic, waterfront, 12 ha, existing stubs"
uv run pingala methods stats      # counts by stage, family and source; validates the dataset
```

## How to use the cards

- **Intent service or LLM prompt**: after the brief is read, call `query(stage, context)` for the
  stage being edited and put `r.text` in the prompt as "methods available". Ask the model to pick
  method ids and parameter values inside the listed ranges. Don't paste full records unless the
  model asks for one. Use `full=True` for a single id when you need steps or pitfalls.
  Only brief and edit text goes to the provider (constitution 2.0.0). Cards are our own text, so
  they can be sent.
- **Kernel**: each record's `hook` names the file and function (`new`, `extend` or `exists`). A
  kernel option should carry the method id, e.g. `network.method = "gen.stub-extension"`. Then
  output provenance can cite the method and its source.
- **Explanations in the UI**: show `card` plus the citation title and term, never the student
  text.

## Adding a record

1. Append one JSON line to `data/methods.jsonl`. Keep it to about 250 tokens: at most 8 short
   steps, 3 metrics and 2 pitfalls, and a card of 60 tokens or fewer.
2. Add its citation to `data/sources.json`. Use `general:` for anything not from a CEPT project.
3. Run `uv run python scripts/test_all.py libs/methods`. The tests validate the schema, sizes,
   citations and ranking determinism.
