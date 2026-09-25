"""``pingala surrogate ...``: train the learned evaluation layer, and measure what it costs.

    pingala surrogate corpus-status              # rows, scenarios, splits, kernel versions
    pingala surrogate train                      # fit surrogates + failure predictor, write bundle
    pingala surrogate report                      # held-out error tables (markdown + json)
    pingala surrogate reject-rate                 # the false-rejection rate against the kernel
    pingala surrogate learning-curve              # held-out error against corpus size
    pingala surrogate audit <discards.jsonl>      # what the failure gate threw away

Everything is local: trees on the CPU, nothing hosted, no site data leaving the machine.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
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


def _own(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rows this repository's own corpus produced."""
    return [r for r in rows if not str(r.get("label") or "").startswith("lab:")]


def _lab(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rows adapted from the R&D lab's experiment records."""
    return [r for r in rows if str(r.get("label") or "").startswith("lab:")]


def _one_kernel(rows: list[dict[str, Any]]) -> str:
    """The single kernel version the rows belong to; a mixed corpus is refused, not averaged."""
    mixed = {str(r.get("kernel_version")) for r in rows}
    if len(mixed) > 1:
        typer.echo(f"corpus mixes kernel versions {sorted(mixed)}; train one kernel at a time")
        raise typer.Exit(1)
    return next(iter(mixed))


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
    lab: Annotated[bool, typer.Option(help="Also use the R&D lab's experiment records")] = False,
    lab_root: Annotated[Path | None, typer.Option(help="Lab corpus root")] = None,
    contract: Annotated[
        str, typer.Option(help="full (this corpus's features) | shared (what both corpora give)")
    ] = "full",
    max_iter: Annotated[int, typer.Option(help="Boosting iterations per model")] = 300,
    seed: int = 0,
) -> None:
    """Fit one surrogate per measurable output plus the failure predictor, and write the bundle."""
    from pingala_kernel import KERNEL_VERSION

    from pingala_surrogate import lab as lab_mod
    from pingala_surrogate import report as report_mod
    from pingala_surrogate.features import FEATURE_NAMES
    from pingala_surrogate.reject import TUNING_TARGET, false_rejection_rate, tune_margin
    from pingala_surrogate.train import train_bundle, train_failure_predictor

    rows = _rows(corpus, label, experiments)
    if not rows:
        typer.echo(f"no shards under {corpus / label}")
        raise typer.Exit(1)
    kernel_version = _one_kernel(rows)
    lab_note: dict[str, Any] = {}
    if lab:
        lab_rows, lab_note = lab_mod.load(lab_root, kernel_version=kernel_version)
        typer.echo(
            f"  + {len(lab_rows)} lab rows at kernel {kernel_version} "
            f"(dropped {lab_note['dropped']})"
        )
        rows = rows + lab_rows
    keep = tuple(FEATURE_NAMES)
    if contract == "shared":
        keep = lab_mod.shared_features(lab_note.get("shared_features") or FEATURE_NAMES)
        rows = lab_mod.mask_to(rows, keep)
        typer.echo(f"  contract 'shared': {len(keep)} of {len(FEATURE_NAMES)} features in play")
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
    own_heldout, lab_heldout = _own(heldout), _lab(heldout)
    if own_heldout and lab_heldout:
        # kept apart on purpose: which rows each number was measured on
        bundle.metrics["targets_own_corpus"] = report_mod.evaluate(bundle, own_heldout)
        bundle.metrics["targets_lab_corpus"] = report_mod.evaluate(bundle, lab_heldout)
    # the rule's boldness is tuned on the validation split and then *measured* on held-out rows
    tuning = parts["valid"] or heldout
    margin, sweep = tune_margin(lambda m: _score(bundle, tuning, m))
    measured, predictions, scored = _reject_inputs(bundle, heldout, margin)
    result = false_rejection_rate(
        scored, predictions, measured, verdicts=(scored.good, scored.decided)
    )
    bundle.notes = {"reject_margin": margin}
    bundle.metrics["false_rejection"] = {
        **result.to_json(),
        "margin": margin,
        "requirements_allowed": scored.allowed,
        "tuned_on": {"rows": len(tuning), "target": TUNING_TARGET},
        "margin_sweep": sweep,
    }
    bundle.notes = {
        "reject_margin": margin,
        "heldout_scenarios": len({str(r.get("scenario_id")) for r in heldout}),
        "failure_classes_skipped": predictor.skipped,
        "contract": contract,
        "features_in_play": len(keep),
        "rows_by_source": {"own_corpus": len(_own(rows)), "lab_corpus": len(_lab(rows))},
        "heldout_by_source": {
            "own_corpus": len(own_heldout),
            "lab_corpus": len(lab_heldout),
        },
        "lab": {k: v for k, v in lab_note.items() if k != "shared_features"},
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


def _reject_inputs(
    bundle: Any, rows: list[dict[str, Any]], margin: float = 1.0
) -> tuple[Any, Any, Any]:
    """Held-out measured values, surrogate predictions and the rejection rule to score.

    The rule is the one the search stack would build for these rows — the requirements each row's
    own intent implies (its FSI ask, its open-space ask, the safety floor), kept only where the
    bundle's measured error is inside what that requirement needs. Measuring a different rule from
    the one the product runs would make the published number meaningless.

    Rows are scored one intent at a time, because a per-row FSI ask cannot be collapsed into a
    single band without either flattering or slandering the rule.
    """
    import numpy as np

    from pingala_surrogate.reject import Requirement, Rule
    from pingala_surrogate.targets import TARGET_BY_NAME, TARGET_NAMES
    from pingala_surrogate.train import build_table

    table = build_table(rows)
    predictions = bundle.predict(table.x)
    measured = [{name: row.get(name) for name in TARGET_NAMES} for row in rows]
    errors = (bundle.metrics or {}).get("targets") or {}

    def allowed_for(requirement: Requirement) -> bool:
        target = TARGET_BY_NAME.get(requirement.target)
        row = errors.get(requirement.target) or {}
        if target is None:
            return False
        error = row.get("mae" if target.kind == "regression" else "error_rate")
        return error is not None and float(error) <= requirement.error_budget(target.threshold)

    # one rule per distinct FSI ask, so a row is judged against what its own brief asked for
    goals = [float(r["fsi_goal"]) if r.get("fsi_goal") else None for r in rows]
    size = len(rows)
    mask = np.zeros(size, dtype=bool)
    reasons: list[list[str]] = [[] for _ in range(size)]
    good = np.zeros(size, dtype=bool)
    decided = np.zeros(size, dtype=bool)
    allowed_names: set[str] = set()
    for goal in sorted({g for g in goals if g}):
        index = [i for i, g in enumerate(goals) if g == goal]
        # the same requirements the search builds: the brief's FSI band and a daylight floor.
        # Spacing is not here — it is a hard class the failure predictor owns (see reject.py).
        requirements = [
            Requirement("fsi", "band", goal, band=0.5),
            Requirement("daylight_proxy", "min", 0.2),
        ]
        rule = Rule.build(
            requirements, [r.target for r in requirements if allowed_for(r)], margin
        )
        allowed_names |= set(rule.allowed)
        slice_predictions = {
            name: type(p)(
                mean=np.asarray(p.mean)[index],
                lo=np.asarray(p.lo)[index],
                hi=np.asarray(p.hi)[index],
                sigma=np.asarray(p.sigma)[index],
            )
            for name, p in predictions.items()
        }
        part_mask, part_reasons = rule.reject(slice_predictions)
        for local, row_index in enumerate(index):
            mask[row_index] = bool(part_mask[local])
            reasons[row_index] = part_reasons[local]
            verdict = rule.met_by_kernel(measured[row_index])
            if verdict is not None:
                decided[row_index] = True
                good[row_index] = bool(verdict)
    return (measured, predictions, _Scored(mask, reasons, good, decided, sorted(allowed_names)))


@dataclass(frozen=True)
class _Scored:
    """A rule already applied per intent: the mask, the reasons and the kernel's verdict."""

    mask: Any
    reasons: list[list[str]]
    good: Any
    decided: Any
    allowed: list[str]

    def reject(self, predictions: Any) -> tuple[Any, list[list[str]]]:
        return self.mask, self.reasons

    def met_by_kernel(self, measured: Any) -> bool | None:
        raise NotImplementedError  # the verdicts were computed per intent above

    def active(self) -> tuple[Any, ...]:
        return ()


def _score(bundle: Any, rows: list[dict[str, Any]], margin: float) -> Any:
    """The false-rejection result for one margin, on one set of rows."""
    from pingala_surrogate.reject import false_rejection_rate

    measured, predictions, scored = _reject_inputs(bundle, rows, margin)
    return false_rejection_rate(
        scored, predictions, measured, verdicts=(scored.good, scored.decided)
    )


@app.command("lab-status")
def lab_status(
    lab_root: Annotated[Path | None, typer.Option(help="Lab corpus root")] = None,
    kernel: Annotated[str, typer.Option(help="Kernel version to keep")] = "0.9.0",
) -> None:
    """What the R&D lab's experiment records give this contract, and what had to be dropped."""
    from pingala_surrogate import lab as lab_mod

    rows, note = lab_mod.load(lab_root, kernel_version=kernel)
    coverage = {
        name: sum(1 for r in rows if r.get(name) is not None)
        for name in (
            "fsi",
            "open_space_share",
            "daylight_proxy",
            "spacing_violations",
            "street_continuity",
            "intersection_density",
            "hard_rule_compliance",
        )
    }
    typer.echo(json.dumps({**note, "target_coverage": coverage}, indent=1))


@app.command("learning-curve")
def learning_curve(
    corpus: CorpusOpt = DEFAULT_CORPUS,
    label: LabelOpt = "kernel-0.9.0",
    lab: Annotated[bool, typer.Option(help="Also use the R&D lab's experiment records")] = True,
    lab_root: Annotated[Path | None, typer.Option(help="Lab corpus root")] = None,
    target: Annotated[str, typer.Option(help="Which output to trace")] = "fsi",
    fractions: Annotated[str, typer.Option(help="Shares of training scenarios")] = "0.25,0.5,1.0",
    max_iter: Annotated[int, typer.Option(help="Boosting iterations per model")] = 300,
    out: Annotated[Path | None, typer.Option(help="Write the curve here as JSON")] = None,
) -> None:
    """Held-out error against corpus size — the evidence that decides whether to change the model.

    The question this answers is not "how good is the surrogate" but "is more data still the
    cheaper answer than a different model". Scenarios are dropped whole (never rows), so each point
    on the curve is a genuinely smaller corpus rather than a thinned one, and the held-out split is
    the same at every point. ``pingala_surrogate.raster.should_train`` reads the last two points.
    """
    import hashlib

    from pingala_surrogate import lab as lab_mod
    from pingala_surrogate import report as report_mod
    from pingala_surrogate.targets import TARGET_BY_NAME
    from pingala_surrogate.train import split_rows, train_bundle

    rows = _rows(corpus, label, None)
    if lab:
        lab_rows, _ = lab_mod.load(lab_root, kernel_version=_one_kernel(rows))
        rows = rows + lab_rows
    kernel_version = _one_kernel(rows)
    parts = split_rows(rows)
    scenarios = sorted({str(r["scenario_id"]) for r in parts["train"]})

    def rank(scenario: str) -> float:
        raw = hashlib.sha256(f"curve:{scenario}".encode()).digest()[:4]
        return int.from_bytes(raw, "big") / 2**32

    ordered = sorted(scenarios, key=rank)
    curve: list[dict[str, Any]] = []
    spec = TARGET_BY_NAME.get(target)
    if spec is None:
        typer.echo(f"no such output: {target}")
        raise typer.Exit(1)
    for fraction in [float(x) for x in fractions.split(",") if x.strip()]:
        keep = set(ordered[: max(1, int(len(ordered) * fraction))])
        subset = [r for r in rows if str(r["scenario_id"]) in keep or r["split"] == "heldout"]
        subset += [r for r in parts["valid"] if str(r["scenario_id"]) not in keep]
        bundle, sub_parts = train_bundle(
            subset, corpus_label=label, kernel_version=kernel_version, max_iter=max_iter
        )
        metrics = report_mod.evaluate(bundle, sub_parts["heldout"])
        row = metrics.get(target) or {}
        error = row.get("mae" if spec.kind == "regression" else "error_rate")
        curve.append(
            {
                "fraction": fraction,
                "train_scenarios": len(keep),
                "train_rows": bundle.rows_train,
                "heldout_rows": row.get("rows"),
                "error": error,
                "r2": row.get("r2"),
                "threshold": spec.threshold,
                "inside_threshold": row.get("usable"),
            }
        )
        typer.echo(json.dumps(curve[-1]))
    history = [float(point["error"]) for point in curve if point["error"] is not None]
    verdict: dict[str, Any] = {"target": target, "curve": curve}
    if history:
        from pingala_surrogate.raster import should_train

        train_it, why = should_train(
            target, heldout_error=history[-1], threshold=spec.threshold, error_history=history
        )
        verdict.update(train_raster_model=train_it, reason=why)
    typer.echo(json.dumps(verdict, indent=1))
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(verdict, indent=1) + "\n", encoding="utf-8")
        typer.echo(f"curve -> {out}")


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
    margin = float((loaded.notes or {}).get("reject_margin") or 1.0)
    measured, predictions, scored = _reject_inputs(loaded, heldout, margin)
    result = false_rejection_rate(
        scored, predictions, measured, verdicts=(scored.good, scored.decided)
    )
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
