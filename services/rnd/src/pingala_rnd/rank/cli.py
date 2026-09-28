"""``pingala rnd rank ...``: fit the option ranking to the teacher's expectations.

    pingala rnd rank dump    # every option of every study, so any weighting can be re-ranked
    pingala rnd rank pairs   # preference pairs from the teacher's expectations (ties excluded)
    pingala rnd rank fit     # Bradley-Terry on the objective scores -> weights.json (train only)
    pingala rnd rank report  # top-option agreement, oracle and hard rates, diversity

Defaults: ``--root D:/pingala-data/rnd/conformance-10k`` (the scenarios, the oracle answers and
the dumps) and ``--source D:/pingala-data/rnd/data-era-2026-09-22`` (areas + R&D library).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

import typer

app = typer.Typer(help="Option ranking: preference pairs, fitted weights, held-out report.",
                  no_args_is_help=True)

DEFAULT_ROOT = Path("D:/pingala-data/rnd/conformance-10k")
DEFAULT_SOURCE = Path("D:/pingala-data/rnd/data-era-2026-09-22")

RootOpt = Annotated[Path, typer.Option(help="Conformance directory (scenarios, oracle, options)")]
SourceOpt = Annotated[Path, typer.Option(help="R&D inputs: areas/ and library/")]


def _ws(root: Path, source: Path) -> Any:
    from pingala_rnd.conformance.runner import Workspace

    return Workspace(root, source)


def _oracle_ids(root: Path, split: str | None, limit: int | None) -> list[str]:
    """Scenario ids that have a teacher expectation, in id order, of ``split``."""
    from pingala_rnd.rank.pairs import load_answers, load_scenarios

    answers = load_answers(root)
    scenarios = load_scenarios(root)
    ids = sorted(sid for sid in answers if sid in scenarios)
    if split and split != "all":
        ids = [sid for sid in ids if scenarios[sid].get("split") == split]
    return ids[:limit] if limit else ids


@app.command()
def dump(
    root: RootOpt = DEFAULT_ROOT,
    source: SourceOpt = DEFAULT_SOURCE,
    label: Annotated[str, typer.Option(help="Dump label (options/<label>)")] = "opts-1",
    split: Annotated[str, typer.Option(help="train | heldout | all")] = "all",
    ids: Annotated[str | None, typer.Option(help="Comma-separated scenario ids")] = None,
    limit: Annotated[int | None, typer.Option(help="At most N scenarios")] = None,
    workers: Annotated[int, typer.Option(help="Worker processes (leave the box headroom)")] = 4,
    options: Annotated[int, typer.Option(help="Options per study")] = 8,
    with_edit: Annotated[bool, typer.Option(help="Also dump the edited study's options")] = False,
    batch: Annotated[int, typer.Option(help="Scenarios per worker process")] = 10,
    hours: Annotated[float | None, typer.Option(help="Stop launching after this long")] = None,
) -> None:
    """Dump every option of the option study, for the scenarios the teacher answered."""
    from pingala_rnd.rank.dump import run_label

    chosen = ([x.strip() for x in ids.split(",") if x.strip()] if ids
              else _oracle_ids(root, split, limit))
    counts = run_label(_ws(root, source), label, chosen, workers=workers, n_options=options,
                       with_edit=with_edit, batch=batch,
                       deadline_s=None if hours is None else hours * 3600)
    typer.echo(json.dumps({"label": label, "scenarios": len(chosen), "counts": counts}))


@app.command()
def pairs(
    root: RootOpt = DEFAULT_ROOT,
    source: SourceOpt = DEFAULT_SOURCE,
    label: Annotated[str, typer.Option(help="Dump label to read")] = "opts-1",
    out: Annotated[Path | None, typer.Option(help="pairs.json (default: <root>/rank/pairs.json)")]
    = None,
) -> None:
    """Derive the preference pairs from the teacher's expectations (decisive ones and ties)."""
    from pingala_rnd.rank.pairs import build_pairs, save_pairs

    ws = _ws(root, source)
    built = build_pairs(ws, label)
    path = save_pairs(built, out or root / "rank" / "pairs.json")
    typer.echo(json.dumps(built["summary"], indent=1))
    typer.echo(f"pairs -> {path}")


@app.command()
def fit(
    root: RootOpt = DEFAULT_ROOT,
    source: SourceOpt = DEFAULT_SOURCE,
    pairs_file: Annotated[Path | None, typer.Option(help="pairs.json from `rank pairs`")] = None,
    out: Annotated[Path | None, typer.Option(help="weights.json")] = None,
) -> None:
    """Fit the default weight units on the training pairs (Bradley-Terry, held-out never read)."""
    from pingala_rnd.rank.fit import fit_weights, save_weights

    src = pairs_file or root / "rank" / "pairs.json"
    built = json.loads(src.read_text("utf-8"))
    fitted = fit_weights(built)
    path = save_weights(fitted, out or root / "rank" / "weights.json")
    typer.echo(json.dumps(fitted["units"], indent=1))
    typer.echo(json.dumps(fitted["fit"], indent=1))
    typer.echo(f"weights -> {path}")


def _predictor(root: Path, path: Path | None) -> Any:
    """A ``row -> predicted form`` function from the distilled expectation student, or ``None``.

    The student takes the rule reader's signals (kept in the pairs file) and the scenario's numeric
    site summary (kept in the scenario set) — exactly what the engine has at ranking time."""
    if path is None:
        return None
    from pingala_rnd.distil.expectation import ExpectationModel
    from pingala_rnd.rank.pairs import load_scenarios

    model = ExpectationModel.from_json(json.loads(path.read_text("utf-8")))
    sites = {sid: s.get("site") for sid, s in load_scenarios(root).items()}
    cache: dict[str, dict[str, Any]] = {}

    def predict(row: Any) -> dict[str, Any]:
        sid = str(row["id"])
        if sid not in cache:
            cache[sid] = model.predict_one(row.get("signals") or {}, sites.get(sid))
        return cache[sid]

    return predict


@app.command()
def report(
    root: RootOpt = DEFAULT_ROOT,
    source: SourceOpt = DEFAULT_SOURCE,
    label: Annotated[str, typer.Option(help="Dump label to read")] = "opts-1",
    pairs_file: Annotated[Path | None, typer.Option(help="pairs.json")] = None,
    weights_file: Annotated[Path | None, typer.Option(help="weights.json")] = None,
    out: Annotated[Path | None, typer.Option(help="rank-report.json")] = None,
    markdown: Annotated[Path | None, typer.Option(help="Also fill the evidence tables")] = None,
    expectation: Annotated[Path | None, typer.Option(
        help="The distilled expectation student, to measure the 'distance to the expected form' "
             "lever as well (a diagnostic, not a shipped ranking)")] = None,
    iterate: Annotated[Path | None, typer.Option(
        help="reports/iterate-<label>.json, to carry the harness's own before/after table too")]
    = None,
) -> None:
    """Top-option agreement, the design-side checks and the diversity measure, train vs held out."""
    from pingala_rnd.rank.report import build_report, write_markdown

    ws = _ws(root, source)
    built = json.loads((pairs_file or root / "rank" / "pairs.json").read_text("utf-8"))
    weights = json.loads((weights_file or root / "rank" / "weights.json").read_text("utf-8"))
    rep = build_report(ws, label, built, weights, _predictor(root, expectation),
                       json.loads(iterate.read_text("utf-8")) if iterate else None)
    path = out or root / "rank" / "rank-report.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rep, indent=1, default=str), encoding="utf-8")
    typer.echo(json.dumps(rep["summary"], indent=1))
    typer.echo(f"report -> {path}")
    if markdown is not None:
        write_markdown(rep, markdown)
        typer.echo(f"markdown -> {markdown}")


__all__ = ["app"]
