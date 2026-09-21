# Backlog: owner-requested, not started

## Urban language model: word-association vector dataset (owner, 2026-09-22; "the time will come")

Map the words designers use in briefs and edits to their possible spatial meanings, then combine several words to reach the best reading.

**How it works**
- Each term gets its synonyms, related phrases and example sentences, plus the design strategies it can mean and the parameter changes each strategy implies.
- For example, "dense" can mean:
  - fewer, taller buildings with more open ground;
  - lower buildings spread out on larger footprints;
  - simply more floor area.

**What it needs**
- An extensive urban-design literature corpus: planning texts, design guides, studio work and regulations.
- The follow-up and feedback data now being captured from Refine edits (feature `edits`). Its option choices and undo signals are the first labelled pairs for this dataset.

**What it feeds**
- Brief and edit interpretation, used alongside or distilled into Claude, Gemini or a self-hosted model.
- Precedent search.
- Policy Lab rule-set wording.

## Owner review, 2026-09-22: collected, NOT started (resume after the site-wide review)

The owner's diagnosis: many pieces run in parallel, but none work together yet. Cohesion comes first.

1. **Show multiple typologies per design** in generation. This depends on the typology kernel build, which is running.
2. **Plot vs buildable-area logic must actually be visible in the output.** The typology kernel build is running.
3. **Global safety floors, never violated silently.** Spacing between buildings must scale with height (two 20-floor buildings can never be about 1 m apart). Streets must be workable (minimum widths, no stub edges), and every building must have a height. These were added to the running kernel build.
4. **Decision provenance:** every decision traced input → logic → data → statistic → number. The audit is running and writes `docs/audit/decision-provenance.md`.
5. **Environmental layer at master-plan level:**
   - terrain (slope, elevation)
   - hydrology (drainage, flood, water bodies)
   - climate and weather
   - sun path and prevailing wind driving orientation, block depth, spacing and open space
6. **Detailed-report prompts (optional, not compulsory):** ask for the maximum FSI and the use split (residential / commercial / mixed-use / industrial) when a user wants a detailed report.
7. **Land-use map for the whole design,** with explained logic for why residential, commercial, mixed-use and industrial go where they do. It is learned from our city data, OpenGen, CEPT pseudocode and case studies.
8. **Use ALL student projects from the two CEPT studios, not a hand-picked subset.** Take every project and normalise statistically across the whole sample, so that weak individual projects average out.
