"""QLoRA fine-tuning of Gemma 4 12B-it for brief -> BriefSignals (run on Linux/WSL2 with CUDA).

NOT run on the Windows dev host by default: needs torch+CUDA, transformers>=5.10 (Gemma 4 unified
architecture), peft, trl, bitsandbytes. Install into a separate environment, e.g.:

  python -m venv .venv-train && . .venv-train/bin/activate
  pip install "torch>=2.7" "transformers>=5.10" peft trl bitsandbytes datasets accelerate

Memory plan for a 12 GB GPU (RTX 5070): 4-bit NF4 base (~7 GB), LoRA r=16 on attention+MLP,
max_seq_len 1024, batch 1 x grad-accum 16, gradient checkpointing, paged AdamW 8-bit. Expect
it to be tight; a 24 GB+ GPU is recommended for production runs.
Output: LoRA adapter + training card.

  python ml/intent/train_qlora.py --base /models/gemma-4-12b-it --data data/ml/intent \
      --out models/intent/gemma-4-12b-it-pingala-lora --epochs 2
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--base", required=True, help="Local path to gemma-4-12b-it weights (not the MTP drafter)"
    )
    ap.add_argument(
        "--data",
        type=Path,
        required=True,
        help="Folder with train.jsonl / val.jsonl / manifest.json",
    )
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--epochs", type=float, default=2.0)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--rank", type=int, default=16)
    ap.add_argument("--max-seq-len", type=int, default=1024)
    ap.add_argument(
        "--allow-unreviewed", action="store_true", help="Train on weak labels (experiments only)"
    )
    args = ap.parse_args()

    import torch
    from datasets import load_dataset
    from peft import LoraConfig
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    from trl import SFTConfig, SFTTrainer

    config = json.loads((Path(args.base) / "config.json").read_text(encoding="utf-8"))
    if "assistant" in str(config.get("model_type", "")) or "Assistant" in str(
        config.get("architectures", "")
    ):
        raise SystemExit(
            "This is the Gemma 4 MTP drafter (assistant), not the 12B model. "
            "Point --base at gemma-4-12b-it."
        )

    data = load_dataset(
        "json",
        data_files={
            "train": str(args.data / "train.jsonl"),
            "validation": str(args.data / "val.jsonl"),
        },
    )
    if not args.allow_unreviewed:
        data = data.filter(lambda row: row["review_status"] == "verified")
        if len(data["train"]) == 0:
            raise SystemExit(
                "No designer-verified examples yet. Review labels first or pass --allow-unreviewed."
            )

    tokenizer = AutoTokenizer.from_pretrained(args.base)
    model = AutoModelForCausalLM.from_pretrained(
        args.base,
        quantization_config=BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.bfloat16,
            bnb_4bit_use_double_quant=True,
        ),
        torch_dtype=torch.bfloat16,
        device_map="auto",
    )
    lora = LoraConfig(
        r=args.rank,
        lora_alpha=args.rank * 2,
        lora_dropout=0.05,
        target_modules=[
            "q_proj",
            "k_proj",
            "v_proj",
            "o_proj",
            "gate_proj",
            "up_proj",
            "down_proj",
        ],
        task_type="CAUSAL_LM",
    )
    trainer = SFTTrainer(
        model=model,
        processing_class=tokenizer,
        train_dataset=data["train"],
        eval_dataset=data["validation"],
        peft_config=lora,
        args=SFTConfig(
            output_dir=str(args.out),
            num_train_epochs=args.epochs,
            learning_rate=args.lr,
            per_device_train_batch_size=1,
            gradient_accumulation_steps=16,
            gradient_checkpointing=True,
            max_length=args.max_seq_len,
            optim="paged_adamw_8bit",
            bf16=True,
            logging_steps=10,
            eval_strategy="epoch",
            save_strategy="epoch",
            assistant_only_loss=True,
            report_to="none",
        ),
    )
    trainer.train()
    trainer.save_model(str(args.out))
    card = {
        "base": args.base,
        "task": "brief_to_signals",
        "data_manifest": json.loads((args.data / "manifest.json").read_text(encoding="utf-8")),
        "hyperparameters": {
            "epochs": args.epochs,
            "lr": args.lr,
            "rank": args.rank,
            "max_seq_len": args.max_seq_len,
        },
        "trained_on_unreviewed": args.allow_unreviewed,
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "licence": "Gemma 4: Apache 2.0 (per model card). Training data: internal.",
    }
    (args.out / "training_card.json").write_text(json.dumps(card, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
