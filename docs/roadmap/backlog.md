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
