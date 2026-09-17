# perception-500 — M3 perception (feel) benchmark

**Gate (PRD §5, M3 "ready when")**: perception scores **correlate ≥ 0.7** (Spearman, per
dimension) with an expert panel over **500 street-level images**; facade **WWR within ±10%**
(absolute percentage points) of hand-annotated values.

## Files

| File | Content |
|---|---|
| `panel.csv` | Expert ratings, one row per (image, rater, dimension). Header only for now |
| `images.csv` | *(to add)* image register: `image_id,sample_key,source_id,licence,terms_url,attribution,acquired_at,uri,derived_only` |
| `wwr.csv` | *(to add)* hand-annotated window-to-wall ratios: `image_id,facade_id,level,wwr_annotated,annotator_id` |

## Expert panel protocol

1. **Image set**: 500 images from at least 60 seed-library samples, stratified by region (≥ 60%
   Asia/Africa/Latin America), time of day and street type. Only images whose licence permits
   derived-feature use (constitution VIII); every image recorded in `images.csv`. No faces or
   licence plates are rated; blur before display.
2. **Panel**: at least 7 raters (architects, urban designers, and 2+ non-expert residents), at least
   3 based in India. Record rater background, not identity, in results.
3. **Dimensions** (FeelVector): enclosure, complexity, legibility, human_scale, transparency,
   imageability, safety, liveliness. Each has a written definition and 3 anchor images shown before
   rating.
4. **Rating**: 1–7 Likert per dimension, images in randomised order per rater, max 60 images per
   session, 10% repeated images to measure intra-rater reliability.
5. **Aggregation**: drop raters with intra-rater Spearman < 0.5; normalise to 0–1; use the median
   across raters. Report inter-rater agreement (Krippendorff's alpha) per dimension.
6. **Evaluation**: Spearman correlation between M3 scores and panel medians per dimension; gate
   passes when every dimension reaches ≥ 0.7 (report dimensions below 0.7 separately).
