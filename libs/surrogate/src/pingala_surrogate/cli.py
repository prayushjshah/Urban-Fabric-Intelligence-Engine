"""``pingala surrogate ...``: train the learned evaluation layer, and measure what it costs.

    pingala surrogate corpus-status              # rows, scenarios, splits, kernel versions
    pingala surrogate train                      # fit surrogates + failure predictor, write bundle
    pingala surrogate report                      # held-out error tables (markdown + json)
    pingala surrogate reject-rate                 # the false-rejection rate against the kernel
    pingala surrogate audit <discards.jsonl>      # what the failure gate threw away

Everything is local: trees on the CPU, nothing hosted, no site data leaving the machine.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

import typer

app = typer.Typer(
    help="Surrogates, failure prediction and the rejection rule (local only).",
    no_args_is_help=True,
)

DEFAULT_CORPUS = Path("D:/pingala-data/surrogates/corpus")
DEFAULT_BUNDLE = Path("D:/pingala-data/surrogates/bundles/current")
CorpusOpt = Annotated[Path, typer.Option(help="Corpus root (shards under <root>/<label>)")]
LabelOpt = Annotated[str, typer.Option(help="Corpus label (a kernel version, normally)")]
BundleOpt = Annotated[Path, typer.Option(help="Bundle directory")]


def _rows(corpus: Path, label: str, experiments: Path | None) -> list[dict[str, Any]]:
    from pingala_surrogate import corpus as corpus_mod

    rows = corpus_mod.read_shards(corpus / label)
    if experiments is not None and experiments.exists():
        extra = _experiment_rows(experiments)
        if extra:
            typer.echo(f"  + {len(extra)} rows adapted from {experiments}")
            rows.extend(extra)
    return rows


def _experiment_rows(directory: Path) -> list[dict[str, Any]]:
    """The wider experiment corpus, adapted to this contract; unknown columns are ignored."""
    import pyarrow.parquet as pq

    from pingala_surrogate.corpus import adapt_experiment_rows

    raw: list[dict[str, Any]] = []
    for shard in sorted(directory.rglob("*.parquet")):
        try:
            raw.extend(pq.read_table(shard).to_pylist())
        except Exception as exc:  # a shard still being written is skipped, not fatal
            typer.echo(f"  ! {shard.name}: {exc}")
    return adapt_experiment_rows(raw, label=f"experiments:{directory.name}")


@app.command("corpus-status")
def corpus_status(
    corpus: CorpusOpt = DEFAULT_CORPUS,
    label: LabelOpt = "kernel-0.9.0",
    experiments: Annotated[Path | None, typer.Option(help="The wider experiment corpus")] = None,
) -> None:
    """What the corpus holds right now: rows, scenarios, splits, kernel versions, failure rates."""
    from collections import Counter

    rows = _rows(corpus, label, experiments)
    if not rows:
        typer.echo(f"no shards under {corpus / label}")
        raise typer.Exit(1)
    kinds = Counter(str(r.get("sample_kind")) for r in rows)
    splits = Counter(str(r.get("split")) for r in rows)
    kernels = Counter(str(r.get("kernel_version")) for r in rows)
    status = Counter(str(r.get("status")) for r in rows)
    failures = {
        name: round(
            sum(1 for r in rows if (r.get(f"f_{name}") or 0) >= 0.5) / max(1, len(rows)), 4
        )
        for name in ("spacing", "code", "fsi_miss", "connectivity", "daylight")
    }
    times = [float(r["wall_time_s"]) for r in rows if r.get("wall_time_s")]
    typer.echo(
        json.dumps(
            {
                "rows": len(rows),
                "scenarios": len({str(r.get("scenario_id")) for r in rows}),
                "sample_kinds": dict(kinds),
                "splits": dict(splits),
                "kernel_versions": dict(kernels),
                "status": dict(status),
                "failure_rates": failures,
                "kernel_seconds_mean": round(sum(times) / len(times), 3) if times else None,
                "kernel_seconds_total": round(sum(times), 1),
            },
            indent=1,
        )
    )


@app.command()
def train(
    corpus: CorpusOpt = DEFAULT_CORPUS,
    label: LabelOpt = "kernel-0.9.0",
    out: BundleOpt = DEFAULT_BUNDLE,
    experiments: Annotated[Path | None, typer.Option(help="The wider experiment corpus")] = None,
    max_iter: Annotated[int, typer.Option(help="Boosting iterations per model")] = 300,
    seed: int = 0,
) -> None:
    """Fit one surrogate per measurable output plus the failure predictor, and write the bundle."""
    from pingala_kernel import KERNEL_VERSION

    from pingala_surrogate import report as report_mod
    from pingala_surrogate.reject import Rule, false_rejection_rate, requirements_for
    from pingala_surrogate.train import train_bundle, train_failure_predictor

    rows = _rows(corpus, label, experiments)
    if not rows:
        typer.echo(f"no shards under {corpus / label}")
        raise typer.Exit(1)
    mixed = {str(r.get("kernel_version")) for r in rows}
    if len(mixed) > 1:
        typer.echo(f"corpus mixes kernel versions {sorted(mixed)}; train one kernel at a time")
        raise typer.Exit(1)
    kernel_version = next(iter(mixed))
    typer.echo(f"{len(rows)} rows, kernel {kernel_version} (installed: {KERNEL_VERSION})")
    bundle, parts = train_bundle(
        rows,
        corpus_label=label,
        kernel_version=kernel_version,
        seed=seed,
        max_iter=max_iter,
        log=typer.echo,
    )
    predictor = train_failure_predictor(
        parts, kernel_version=kernel_version, seed=seed, max_iter=max_iter, log=typer.echo
    )
    heldout = parts["heldout"] or parts["valid"]
    bundle.metrics = {
        "targets": report_mod.evaluate(bundle, heldout),
        "failures": report_mod.evaluate_failures(predictor, heldout),
    }
    measured, predictions, rule = _reject_inputs(bundle, heldout)
    if rule is not None:
        result = false_rejection_rate(rule, predictions, measured)
        bundle.metrics["false_rejection"] = result.to_json()
    bundle.notes = {
        "heldout_scenarios": len({str(r.get("scenario_id")) for r in heldout}),
        "failure_classes_skipped": predictor.skipped,
    }
    out.mkdir(parents=True, exist_ok=True)
    bundle.save(out)
    import joblib

    joblib.dump(predictor, out / "failure.joblib", compress=3)
    typer.echo(report_mod.error_table(bundle.metrics["targets"]))
    typer.echo("")
    typer.echo(report_mod.failure_table(bundle.metrics["failures"]))
    typer.echo("")
    typer.echo(json.dumps(bundle.metrics.get("false_rejection") or {}, indent=1))
    typer.echo(f"bundle -> {out}")
    _ = Rule, requirements_for  # imported for the doc-level contract, used in _reject_inputs


def _reject_inputs(bundle: Any, rows: list[dict[str, Any]]) -> tuple[Any, Any, Any]:
    """Held-out measured values, surrogate predictions and the rejection rule to score.

    The requirements are read from the rows themselves (the FSI goal the design was aiming at and
    the open-space share asked for), so the measurement uses the same rule the search would.
    """
    from pingala_surrogate.reject import Requirement, Rule
    from pingala_surrogate.targets import TARGET_NAMES
    from pingala_surrogate.train import build_table

    table = build_table(rows)
    predictions = bundle.predict(table.x)
    measured = [{name: row.get(name) for name in TARGET_NAMES} for row in rows]
    goals = [row.get("fsi_goal") for row in rows]
    median_goal = sorted(g for g in goals if g) or [1.5]
    requirements = [
        Requirement("spacing_violations", "max", 0.0, hard=True),
        Requirement("fsi", "band", float(median_goal[len(median_goal) // 2]), band=0.5),
        Requirement("daylight_proxy", "min", 0.25),
    ]
    allowed = [name for name in bundle.usable_targets() if name in TARGET_NAMES]
    return measured, predictions, Rule.build(requirements, allowed)


@app.command()
def report(
    bundle: BundleOpt = DEFAULT_BUNDLE,
    markdown: Annotated[Path | None, typer.Option(help="Write the tables here as well")] = None,
) -> None:
    """Print the stored held-out error tables and the false-rejection rate."""
    from pingala_surrogate import report as report_mod
    from pingala_surrogate.bundle import Bundle

    loaded = Bundle.load(bundle)
    targets = (loaded.metrics or {}).get("targets") or {}
    failures = (loaded.metrics or {}).get("failures") or {}
    text = "\n\n".join(
        [
            f"Kernel `{loaded.kernel_version}` · dataset `{loaded.dataset_hash}` · "
            f"{loaded.rows_heldout} held-out rows",
            report_mod.error_table(targets),
            report_mod.failure_table(failures),
            "```json\n"
            + json.dumps((loaded.metrics or {}).get("false_rejection") or {}, indent=1)
            + "\n```",
        ]
    )
    typer.echo(text)
    if markdown is not None:
        markdown.parent.mkdir(parents=True, exist_ok=True)
        markdown.write_text(text + "\n", encoding="utf-8")
        typer.echo(f"markdown -> {markdown}")


@app.command("reject-rate")
def reject_rate(
    bundle: BundleOpt = DEFAULT_BUNDLE,
    corpus: CorpusOpt = DEFAULT_CORPUS,
    label: LabelOpt = "kernel-0.9.0",
) -> None:
    """Re-measure the false-rejection rate against the kernel on the held-out split."""
    from pingala_surrogate.bundle import Bundle
    from pingala_surrogate.reject import false_rejection_rate
    from pingala_surrogate.train import split_rows

    loaded = Bundle.load(bundle)
    rows = _rows(corpus, label, None)
    heldout = split_rows(rows)["heldout"]
    measured, predictions, rule = _reject_inputs(loaded, heldout)
    result = false_rejection_rate(rule, predictions, measured)
    typer.echo(json.dumps(result.to_json(), indent=1))
    if not result.within_budget():
        typer.echo("false-rejection rate is above budget: rejection stays off", err=True)
        raise typer.Exit(1)


@app.command()
def audit(
    log: Annotated[Path, typer.Argument(help="A discards.jsonl written by a search")],
) -> None:
    """Read a discard log back: how many candidates went, how many were thrown away, and why."""
    from pingala_surrogate.failure import audit as read_audit

    typer.echo(json.dumps(read_audit(log), indent=1))


@app.command("feature-contract")
def feature_contract() -> None:
    """Print the surrogate input contract and what is deliberately left out of it."""
    from pingala_surrogate.features import EXCLUDED_PARAMS, FEATURE_NAMES, features_hash

    typer.echo(
        json.dumps(
            {
                "hash": features_hash(),
                "features": list(FEATURE_NAMES),
                "excluded": EXCLUDED_PARAMS,
            },
            indent=1,
        )
    )


__all__ = ["app"]
