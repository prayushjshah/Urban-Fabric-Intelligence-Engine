# Pingala intent model: self-hosted Gemma 4 12B

Owner decision (2026-09-17): **no external AI APIs**; train our own model on Gemma 4.
Constitution VIII and research R6 record it.

## What the model does and doesn't do

| Model does | Deterministic code does |
|---|---|
| Read a brief into `BriefSignals`: style, mobility, density, height, storeys, FSI, open space, uses, attractors | Retrieve precedents, blend weights, build the full `DesignIntent` |
| Explain ambiguities in plain language | Apply hard limits (DCPR/UDCPR/GDCR, user limits) and report conflicts |
| Later: turn chat edits into signal diffs | Generate geometry (own kernel) |

Code limits and geometry never depend on the model. If the model is down or returns invalid JSON,
the rule-based reader takes over (`services/intent/src/pingala_intent/signals.py`).

## Files you need

| File | Status |
|---|---|
| `D:\P1_QWIT\gemma-4-transformers-gemma-4-12b-it-assistant-v2.tar.gz` | **The MTP drafter** (4 layers, 845 MB). Only useful for speculative decoding alongside the real model. |
| `gemma-4-12b-it` (transformers, bf16, about 24 GB) | **Needed** for fine-tuning |
| `gemma-4-12b-it` GGUF Q4_K_M (about 7–8 GB) | **Needed** for local serving on the 12 GB RTX 5070 |

Get the weights from Google's official Gemma distribution after accepting the Gemma terms, and
store them under `D:\P1_QWIT\`. Record the version and licence in `models/MODELS.md` when you add them.

## Serving (Windows, no WSL needed)

1. Download a CUDA 12.8+ Windows build of llama.cpp. The RTX 50-series (Blackwell) needs CUDA 12.8 or later.
2. Start the server:
   ```bash
   llama-server -m D:/P1_QWIT/gemma-4-12b-it-Q4_K_M.gguf --port 8080 --ctx-size 8192 -ngl 99 --jinja
   ```
3. Add to `.env`: `LOCAL_LLM_URL=http://127.0.0.1:8080/v1`. The client refuses non-local hosts.
4. Optional speed-up: speculative decoding with the MTP drafter, once llama.cpp or vLLM supports
   Gemma 4 MTP for your build.

## Training (Linux or WSL2 + CUDA)

1. **Build data:** `uv run python ml/intent/build_dataset.py --out data/ml/intent --synthetic 2000`
   - Sources: the curated briefs-300, the 10 golden sites, and seeded synthetic briefs.
   - Every label starts as a weak label from the rule reader, marked `weak_label_needs_review`.
2. **Review:** designers correct labels and write `reviewed.jsonl` (`{id, signals}`). Rebuild with `--reviewed`.
   Target: all 300 benchmark briefs verified before the first real run.
3. **Train:** QLoRA with `ml/intent/train_qlora.py`.
   - The script refuses the drafter archive and refuses unreviewed data unless `--allow-unreviewed`.
   - On a 12 GB GPU: 4-bit base, rank 16, sequence 1024, batch 1 × 16 accumulation. It is tight;
     prefer a 24 GB+ GPU.
4. **Export:** merge the adapter, convert to GGUF, quantise to Q4_K_M, serve as above, and version
   it as `gemma-4-12b-it-pingala-<date>`.
5. **Evaluate:** `uv run python ml/intent/eval_signals.py --data data/ml/intent/val.jsonl --only-verified --model-url ...`
   - The fine-tuned model must beat the rule-reader baseline on verified labels.
   - PRD gate: at least 90% schema-valid on 300 briefs; designers rate intent fidelity at least 4/5.

## Data policy

- Client briefs enter training only with explicit organisation opt-in (constitution VIII).
- No third-party text or model outputs from external AI services are used.
- Every dataset build writes `manifest.json` (counts, seed, review status, licence). Every trained
  adapter writes `training_card.json`.
