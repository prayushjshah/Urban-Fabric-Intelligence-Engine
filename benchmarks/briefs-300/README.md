# briefs-300 — M5 intent engine benchmark

**Gate (PRD §5, M5 "ready when")**: on the 300-brief test set, **≥ 90%** of briefs yield a
schema-valid `DesignIntent`; mean **intent fidelity ≥ 4/5** (expert rating); **conflicts are always
surfaced** (100% of `must_surface_conflicts` kinds appear in `DesignIntent.conflicts`).

## Files

| File | Content |
|---|---|
| `schema.json` | JSON Schema (2020-12) for one line of `briefs.jsonl` |
| `briefs.jsonl` | Briefs, one JSON object per line — **20 seed briefs** now, 300 at Gate 1 |
| `ratings.csv` | *(to add)* expert fidelity ratings: `brief_id,rater_id,intent_id,fidelity_1_5,notes` |

## Composition targets for the full 300

- At least 60% Maharashtra / Gujarat contexts (UDCPR / GDCR), the rest international precedent-led.
- At least 10% non-English briefs (Marathi, Gujarati, Hindi) — seeds `B-016`, `B-017`.
- At least 15% deliberate conflict probes (brief vs code, brief vs site, precedent vs precedent).
- Mix of lengths: one-liners, paragraphs, and multi-page competition briefs (excerpted).

## Scoring protocol

1. Run M5 on each brief (with `site_ref` context when present); record validity against UPS.
2. Two independent experts rate fidelity 1–5 without seeing the model name; disagreements > 1
   point go to a third rater. Report mean and share ≥ 4.
3. A conflict counts as surfaced only if its `kind` appears in `DesignIntent.conflicts` with a
   plain-language message.

`expected.density / height / street_character` are coarse labels for automated sanity checks, not
exact targets. `precedent_hints` are keys from `services/knowledge/seed/library.json`.
